"""sweep.py -- the boot chip's whole Hcmd dispatcher, exercised in the
validated emulator (notes/emc-sweep.md).

    python3 sweep.py [--seed N] [--iters N] [--jobs N] [--out DIR]

Requires EMC_IPL_PATH and EMC_NOR_PATH (see the README).

Offline only. Every request is bytes assembled in the emulator's own memory and
consumed by the REAL firmware (the image at EMC_IPL_PATH) through the REAL
dispatcher 0x103418 (emc2.Emc2.deliver). Nothing is sent; no console is ever
contacted. This tool finds and classifies; it builds no console request.

Phases (all reproducible from --seed):
  A  surface     every service in the table 0x150C0C (and 6 that are not),
                 msg_type 0..0x3F plus 0x40/0x7F/0x80/0xFF/0x100/0x3FFF,
                 all-zero body: which (svc, msg) pairs a handler accepts.
  B  fields      per accepted pair, the message offsets the real code READS
                 (memory read hook on the pool copy), at len 0x20 and 0x7F0.
  C  boundary    every field read: 0/1/max/wrap values; every pair of fields:
                 small value grid; message length grid.
  D  guided      coverage-guided random mutation (basic-block coverage of the
                 real code), per pair, --iters each.
  E  hdmi        svc 0x10 msg 0 sub-command scripts from a grammar
                 {c, u16 size, count, subcmd{id, size, type, num, entries}},
                 boundary and mismatched counts/sizes, plus guided mutation.
  F  header      dispatcher-level: length, flags bits, unknown services.
  G  nvs-write   svc 3 msg 0 range checks only (validator-level; excluded above).
  H  gw-variance writes outside the pools whose address moves with the request.
  I  determinism handler reads of RAM/SPM perturbed one by one (task 5).

Detectors per run (all on the real code's effects):
  oob_write    a pool write (pools 0x15CE00-0x15FE00) by non-allocator code
               outside every block live at that moment ([ptr, header.next)).
               Includes writes over a neighbour header and use-after-free.
  stack_escape a write at or above the dispatcher's entry SP.
  wild_pc      an instruction executed outside the image text.
  fault        HardFault-class (vector, unmapped non-peripheral access,
               ARM-state branch); unmapped PERIPHERAL access is reported as
               'unmodelled_hw' (a harness boundary, not a finding).
  hang         instruction budget or a forever-wait.
  overread     a pool read by non-allocator code outside every live block;
               a reply whose length field exceeds its block (the send copies
               pool bytes past the block).
  flash        any flash-driver entry, SPI-controller write, or error record.
  pool         check_pool() problems in any of pools 1-6 afterwards, or a
               failing follow-up allocation.
  gwrites      (not a finding by itself) every write to SRAM outside the pools;
               per (svc, msg) and pc, addresses that change with the request
               are listed for manual review.
"""
import argparse
import gc
import hashlib
import json
import os
import random
import signal
import struct
import sys
import tempfile
import time
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from unicorn import UC_HOOK_MEM_READ, UcError                          # noqa: E402
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1,           # noqa: E402
                               UC_ARM_REG_LR)
import emc as v1                                                       # noqa: E402
from emc import Fault                                                  # noqa: E402
import emc2                                                            # noqa: E402
from emc2 import Emc2, Hang, I2cChip                                   # noqa: E402
import measure2                                                        # noqa: E402

TEXT_LO, TEXT_HI = 0x100C00, 0x14BF78
POOL_LO, POOL_HI = 0x15CE00, 0x15FE00
SRAM_LO, SRAM_HI = 0x100000, 0x160000
SERVICES = [0x01, 0x02, 0x03, 0x04, 0x05, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x10,
            0x8C, 0x8D, 0x8E]                          # table 0x150C0C [code]
NOT_IN_TABLE = [0x00, 0x06, 0x0C, 0x11, 0x70, 0x8F, 0xFF]     # 0x70: the kernel sends 0x70/0x86
_NOR = None


def nor_bytes():
    global _NOR
    if _NOR is None:
        if not emc2.NOR_DUMP or not os.path.exists(emc2.NOR_DUMP):
            raise FileNotFoundError(
                "sweep.py needs a NOR image at %r. Supply your own via "
                "EMC_NOR_PATH (see the README)." % emc2.NOR_DUMP)
        _NOR = open(emc2.NOR_DUMP, "rb").read()
    return _NOR


class LazySpiFlash(emc2.SpiFlash):
    """emc2.SpiFlash with the model NOR image copied only on the first
    flash-controller write (the sweep makes ~10^5 runs; each eager copy of
    the 32 MiB dump made the workers swap). Behaviour is otherwise the
    parent's."""

    # PIO read model (emc2.SpiFlash models no data reads: the data register
    # read back as 0). The driver's read helper 0x10c49e [code] writes the
    # NOR address to B+0, a READ (class 0x03) with (n-1)<<14 to B+8, and then
    # loads ONE 32-bit word from B+4 and stores all 4 bytes. Bytes 0..n-1 are
    # NOR[addr..]; what the controller leaves in bytes n..3 is not known
    # (no documentation; hardware-dependent), so it is a parameter:
    #   'zero'  -> 0x00;  'next' -> the following NOR bytes;
    #   'stale' -> the same byte lanes of the previous data-register word.
    TAIL = "zero"

    def __init__(self, nb):
        self._nor = None
        self.regs, self.fifo, self.ops = {}, [], []
        self._rd = None
        self._last = 0
        self.reads = []

    def write(self, addr, val):
        super().write(addr, val)
        if addr - emc2.SPI_B == 0x08 and (val & 0x80000000) and (val & 0xFF) == 0x03:
            self._rd = (self.regs.get(emc2.SPI_B, 0), ((val >> 14) & 3) + 1)

    def read(self, addr):
        if addr - emc2.SPI_B == 0x04 and self._rd is not None:
            a, n = self._rd
            self._rd = None
            src = nor_bytes()
            w = bytearray(src[a:a + 4].ljust(4, b"\xff"))
            last = self._last.to_bytes(4, "little")
            for i in range(n, 4):
                w[i] = {"zero": 0, "next": w[i], "stale": last[i]}[self.TAIL]
            v = int.from_bytes(w, "little")
            self._last = v
            self.reads.append((a, n))
            return v
        return super().read(addr)

    @property
    def orig(self):
        return nor_bytes()

    @property
    def nor(self):
        if self._nor is None:
            self._nor = bytearray(nor_bytes())
        return self._nor


emc2.SpiFlash = LazySpiFlash

DEVPM_STATE = 0x147e38          # u16 sequencer state read by 0x119106 [code 0x112362]
BUDGET = 2_000_000

# Pairs excluded from mutation: the all-zero request already reaches
# Storage_write / the flash driver (as battery.py excludes), or the service is
# the syscon firmware-update relay (audit section 2). Filled in by phase A.
# accepted by the handler but answered uniformly in the emulator (the syscon
# relay's transport is not modelled), so phase A's "differs from the common
# reply" rule cannot see them: added at the kernel's own msg types
# (kernel-icc-commands.md: 0x8d 0x12-0x14, 0x8e 1). EMC side only.
EXTRA_PAIRS = [(0x8D, 0x12), (0x8D, 0x13), (0x8D, 0x14), (0x8E, 0x01)]
EXCLUDE_PAIR = {(0x03, 0x00): "NVS write (Storage_write by design; audit 4); its range checks are "
                               "run separately, validator-only, in nvs_write_bounds()"}
EXCLUDE_SVC = {0x8C: "syscon firmware-update relay (Hcmd_ScFupd): writes syscon flash on hardware"}


# ---------------------------------------------------------------------------
class SweepEmc(Emc2):
    """Emc2 plus the sweep's instruments (coverage, pool reads, a complete
    allocation/free timeline). Nothing in Emc2 is changed."""

    def __init__(self, devpm_state=None, **kw):
        self.cov = set()
        self.wild = []
        self.preads = []         # (pc, addr, size, t)
        self.blocks = []         # [lo, hi_actual, req, t_alloc, t_free, wrapper_id, lr]
        self.wev = []
        self.in_handler = False
        kw["nor"] = None                         # the dump comes from nor_bytes()
        super().__init__(**kw)
        self.nor_path = emc2.NOR_DUMP
        self.uc.hook_add(UC_HOOK_MEM_READ, self._on_pool_read, begin=POOL_LO, end=POOL_HI - 1)
        self.probes[emc2.F_MPL_ALLOC] = self._p_alloc
        old_free = self.probes[emc2.F_MPL_FREE]

        def p_free(e, a):
            old_free(e, a)
            p = e.uc.reg_read(UC_ARM_REG_R1)
            for b in reversed(e.blocks):
                if b[0] == p and b[4] is None:
                    b[4] = e.instr
                    break
        self.probes[emc2.F_MPL_FREE] = p_free
        self.probes[0x103570] = lambda e, a: setattr(e, "in_handler", True)    # blx handler
        self.probes[0x103572] = lambda e, a: setattr(e, "in_handler", False)   # its return
        if devpm_state is not None:
            self.w16(DEVPM_STATE, devpm_state)
        self.cov.clear(); self.wild.clear(); self.preads.clear()
        self.writes.clear(); self.events.clear(); self.wev.clear()
        self.allocs.clear(); self.frees.clear(); self.blocks.clear()
        self.instr = 0

    def _load_nvs_cache(self):
        # Emc2._load_nvs_cache, fed from the shared copy of the dump
        nor = nor_bytes()
        tab = self.u32(emc2.NVS_DESC + 4)
        n = self.u8(emc2.NVS_DESC + 8)
        for i in range(n):
            p = self.u32(tab + 4 * i)
            va, noff, size = self.u32(p + 4), self.u32(p + 8), self.u32(p + 0xC)
            if self.u32(p + 0x14) == 1:
                if not (nor[self.u32(p + 0x1C)] & 0x80):
                    noff = self.u32(p + 0x18)
            self.wr(emc2.NVS_CACHE + va, nor[noff:noff + size])

    def _p_alloc(self, e, a):
        wid, size, lr = (e.uc.reg_read(UC_ARM_REG_R0), e.uc.reg_read(UC_ARM_REG_R1),
                         e.uc.reg_read(UC_ARM_REG_LR) & ~1)
        prev = e.probes.get(lr)

        def ret(e2, a2):
            if prev is not None:
                prev(e2, a2)
                e2.probes[lr] = prev
            else:
                e2.probes.pop(lr, None)
            p = e2.uc.reg_read(UC_ARM_REG_R0)
            if p and POOL_LO <= p < POOL_HI:
                nxt = e2.u32(p - 8)
                e2.blocks.append([p, nxt, size, e2.instr, None, wid, lr])
        e.probes[lr] = ret

    def _on_code(self, uc, addr, size, _u):
        self.cov.add(addr)
        if not (TEXT_LO <= addr < TEXT_HI) and not (0x1FFF0000 <= addr < 0x1FFF2000):
            if len(self.wild) < 8:
                self.wild.append(addr)
        return super()._on_code(uc, addr, size, _u)

    def _on_pool_read(self, uc, access, addr, size, value, _u):
        if len(self.preads) < 200000:
            self.preads.append((uc.reg_read(emc2.UC_ARM_REG_PC), addr, size, self.instr, self.in_handler))

    def _on_write(self, uc, access, addr, size, value, _u):
        super()._on_write(uc, access, addr, size, value, _u)
        if self.record_writes:
            self.wev.append(self.instr)


def live_at(blocks, a, sz, t):
    for lo, hi, req, ta, tf, wid, lr in blocks:
        if lo <= a and a + sz <= hi and ta <= t and (tf is None or t < tf):
            return True
    return False


def classify_fault(s):
    if s is None:
        return None
    if s.startswith("unmapped_access"):
        try:
            addr = int(s.split("addr=")[1].split()[0], 16)
        except Exception:
            addr = 0
        if 0x5C000000 <= addr < 0x60000000 or 0xE0000000 <= addr:
            return "unmodelled_hw"
        return "mem_fault"
    if "wall-clock" in s:
        return "hang_wall"
    if s.startswith("harness error"):
        return "harness_error"
    if "budget" in s:
        return "hang_budget"
    if "forever" in s or "wai_sem" in s:
        return "hang_wait"
    return "cpu_fault"


# ---------------------------------------------------------------------------
def build(svc, cmd, body=b"", ln=0x20, flags=0):
    m = bytearray(max(ln, 0x20, 0xC + len(body)))
    m[1] = svc
    m[2:4] = struct.pack("<H", (cmd & 0x3FFF) | (flags << 14))
    m[8:10] = struct.pack("<H", ln)
    m[0xC:0xC + len(body)] = body
    return bytes(m[:max(ln, 0x20)])


def run(case):
    """case: dict(svc, cmd, ln, body(hex), flags, model{bus, devpm, fill, hdmi}).
    Returns the detector record (JSON-serialisable)."""
    md = case.get("model", {})
    LazySpiFlash.TAIL = md.get("tail", "zero")
    chip = I2cChip(fill=md.get("fill", 0))
    e = SweepEmc(devpm_state=md.get("devpm"), bus=md.get("bus", "fault"), chip=chip,
                 hdmi_powered=md.get("hdmi", True), budget=BUDGET)
    body = bytes.fromhex(case.get("body", ""))
    raw = build(case["svc"], case["cmd"], body, case.get("ln", 0x20), case.get("flags", 0))
    # the mailbox holds at most 0x7F0 request bytes (audit 2); a header may
    # still CLAIM more, which is what the dispatcher's own check must see
    msg = e.icc_msg(raw[:0x7F0])
    if case.get("badsum"):
        msg = msg[:0xA] + bytes([msg[0xA] ^ 1]) + msg[0xB:]
    r = {"fault": None}
    signal.signal(signal.SIGALRM, _wall)
    signal.alarm(WALL)
    try:
        e.deliver(msg)
    except (Fault, Hang) as x:
        r["fault"] = str(x)
    except UcError as x:
        r["fault"] = "harness error %s" % x
    except WallClock:
        r["fault"] = "wall-clock limit %ds (instr %d) pc=0x%x" % (WALL, e.instr, e.uc.reg_read(emc2.UC_ARM_REG_PC))
    finally:
        signal.alarm(0)
    r["fclass"] = classify_fault(r["fault"])
    signal.alarm(WALL)
    try:
        return analyse(e, r, len(msg))
    except WallClock:
        r["fault"] = (r["fault"] or "") + " ; analyse wall-clock"
        r["fclass"] = "hang_wall"
        return analyse_min(r)
    finally:
        signal.alarm(0)


WALL = 60


class WallClock(Exception):
    pass


def _wall(signum, frame):
    raise WallClock()


def analyse_min(r):
    for k, v in (("oob", []), ("n_oob", 0), ("stack_escape", []), ("overread", []), ("n_overread", 0),
                 ("reads", []), ("msg_overread", []), ("msg_overread_pcs", []), ("sends", []), ("send_lens", []),
                 ("reply_overread", []), ("allocs", []), ("flash", []), ("spi_writes", []),
                 ("errlog", []), ("wild_pc", []), ("pool", {}), ("follow", None), ("gw", {}),
                 ("cov", 0), ("covset", set()), ("instr", 0), ("i2c_txn", 0), ("yields", 0)):
        r.setdefault(k, v)
    return r


def analyse(e, r, msglen):
    blocks = e.blocks
    # oob pool writes
    oob = []
    for i, (tag, pc, a, sz, v) in enumerate(e.writes):
        if not (POOL_LO <= a < POOL_HI) or measure2.in_alloc_code(pc):
            continue
        if not live_at(blocks, a, sz, e.wev[i]):
            oob.append((pc, a, sz, v, e.wev[i]))
    r["oob"] = [[hex(pc), hex(a), sz, hex(v), i] for pc, a, sz, v, i in oob[:64]]
    r["n_oob"] = len(oob)
    # stack escape
    esc = [(pc, a) for (tag, pc, a, sz, v) in e.writes if v1.STACK_TOP <= a < v1.STACK_HI]
    r["stack_escape"] = [[hex(pc), hex(a)] for pc, a in esc[:16]]
    # pool over-reads by non-allocator code
    ovr = []
    for pc, a, sz, t, h in e.preads:
        if measure2.in_alloc_code(pc):
            continue
        if not live_at(blocks, a, sz, t):
            ovr.append((pc, a, sz))
    r["overread"] = sorted({(hex(pc), hex(a)) for pc, a, sz in ovr})[:32]
    r["n_overread"] = len(ovr)
    # msg-relative reads (field discovery) -- the msg block is the first id-4 alloc
    mb = next((b for b in blocks if b[5] == 4), None)
    offs = {}
    msg_pcs = []
    if mb:
        for pc, a, sz, t, h in e.preads:
            if h and mb[0] <= a < mb[0] + 0x800 and not measure2.in_alloc_code(pc):
                o = a - mb[0]
                offs[o] = max(offs.get(o, 0), sz)
                if o >= msglen and pc not in msg_pcs:
                    msg_pcs.append(pc)
    r["reads"] = sorted(offs.items())
    r["msg_overread"] = sorted(o for o in offs if o >= msglen)
    # Preserve an attribution PC even when the read stays inside a live block and the pool-overread detector is
    # therefore silent. Without this, known cases such as svc4/msg6 K4 (0x102494) got an untriaged blank group key.
    r["msg_overread_pcs"] = [hex(pc) for pc in msg_pcs]
    # reply over-read via the send
    rep = []
    for s in e.sends:
        pass
    rblocks = [b for b in blocks if b[5] == 5]
    r["sends"] = [s[:0x40].hex() for s in e.sends]
    r["send_lens"] = [len(s) for s in e.sends]
    r["reply_overread"] = []
    for ev in e.events:
        if ev[0] == "send":
            p, ln = ev[1], ev[2]
            b = next((b for b in reversed(rblocks) if b[0] == p), None)
            if b and max(ln, 0x20) > b[1] - b[0]:
                r["reply_overread"].append([hex(p), ln, b[1] - b[0]])
    r["allocs"] = [[b[5], hex(b[0]), b[2], b[1] - b[0]] for b in blocks]
    # flash / errlog
    r["flash"] = sorted(set(c[0] for c in e.flash_calls))
    r["flash_args"] = [[c[0], hex(c[1]), c[3], c[4], c[5]] for c in e.flash_calls][:8]
    r["spi_writes"] = [list(map(lambda x: x if isinstance(x, str) else hex(x), o[:3]))
                       for o in e.spi.writes()][:8]
    r["errlog"] = [hex(c) for c in e.errlog]
    r["wild_pc"] = [hex(a) for a in e.wild]
    # pool consistency + follow-up (only when the run completed)
    probs = {}
    for mid in range(1, 7):
        try:
            p = measure2.check_pool(e, mid)
        except Exception as x:                    # noqa: BLE001
            p = ["check error %s" % x]
        if p:
            probs[mid] = p[:4]
    r["pool"] = probs
    if r["fault"] is None:
        try:
            r["follow"] = measure2.followup(e)
            p = e.call(emc2.F_MPL_ALLOC, r0=4, r1=0x7F0, tag="follow")
            r["follow"].append("msg0x7f0:%s" % ("ok" if p else "FAIL"))
            if p:
                e.call(emc2.F_MPL_FREE, r0=4, r1=p, tag="follow")
        except (Fault, Hang) as x:
            r["follow"] = ["FAULT(%s)" % x]
    else:
        r["follow"] = None
    # global (non-pool) SRAM writes: pc -> addresses, kept compact
    g = {}
    for (tag, pc, a, sz, v) in e.writes:
        if tag == "follow":
            continue
        if (SRAM_LO <= a < SRAM_HI and not (POOL_LO <= a < POOL_HI)) or a < 0x3000 \
                or 0x5F000000 <= a < 0x5F020000:
            g.setdefault(pc, set()).add(a)
    r["gw"] = {hex(pc): sorted(s)[:64] for pc, s in g.items()}
    r["cov"] = len(e.cov)
    r["covset"] = e.cov
    r["instr"] = e.instr
    r["flash_reads"] = len(e.spi.reads)
    r["i2c_txn"] = e.i2c.chip.txn + 1
    r["yields"] = sum(1 for ev in e.events if ev[0] == "yield")
    return r


def finding_kinds(r):
    k = []
    if r["n_oob"]:
        k.append("oob_write")
    if r["stack_escape"]:
        k.append("stack_escape")
    if r["wild_pc"]:
        k.append("wild_pc")
    if r["fclass"] in ("mem_fault", "cpu_fault"):
        k.append("fault")
    if r["fclass"] in ("hang_budget", "hang_wait", "hang_wall"):
        k.append(r["fclass"])
    if r["n_overread"] or r["reply_overread"] or r["msg_overread"]:
        k.append("overread")
    if r["flash"] or r["spi_writes"] or r["errlog"]:
        k.append("flash_or_errlog")
    if any(w[0] != "write_status_reg" and not (0x1C4000 <= int(w[1], 16) < 0x1D0000)
           for w in r["spi_writes"]):              # a status write's 2nd field is the register
        k.append("FLASH_OUTSIDE_NVS")
    if r["pool"] or (r["follow"] and any("FAIL" in x or "FAULT" in x for x in r["follow"])):
        k.append("pool")
    return k


# ---------------------------------------------------------------------------
U8 = [0, 1, 2, 0x7F, 0x80, 0xFE, 0xFF]
U16 = [0, 1, 0x20, 0xFF, 0x100, 0x3FF, 0x400, 0x401, 0x7E4, 0x7F0, 0x800, 0x7FFF, 0x8000, 0xFFFF]
U32 = [0, 1, 0xFF, 0x100, 0xFFFF, 0x10000, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF]
LENS = [0x20, 0x21, 0x24, 0x28, 0x2C, 0x30, 0x40, 0x80, 0x100, 0x110, 0x200, 0x400, 0x410, 0x7E4, 0x7F0]


def put(body, off, width, val):
    b = bytearray(body)
    o = off - 0xC
    if o < 0:
        return bytes(b)
    if len(b) < o + width:
        b += bytes(o + width - len(b))
    b[o:o + width] = val.to_bytes(width, "little")
    return bytes(b)


def field_list(reads, lo=0xC):
    """Message offsets read by the handler (>= 0xC), grouped: a read of size 2
    or 4 is one field; single-byte reads also yield the u16 they start."""
    out = []
    for o, sz in reads:
        if o < lo or o >= 0x100:          # a handler that copies the whole message
            continue                      # (the 0x8D/0x8E relays) is not 2000 fields
        out.append((o, sz))
    return out[:48]


def boundary_cases(base, fields, model):
    cases = []
    for o, sz in fields:
        vals = {1: U8, 2: U16, 4: U32}.get(sz, U8)
        for v in vals:
            c = dict(base); c["model"] = model
            c["body"] = put(bytes.fromhex(base.get("body", "")), o, sz, v).hex()
            c["why"] = "field +0x%x(u%d)=0x%x" % (o, sz * 8, v)
            cases.append(c)
        if sz == 1:                               # the u16 starting here
            for v in U16:
                c = dict(base); c["model"] = model
                c["body"] = put(bytes.fromhex(base.get("body", "")), o, 2, v).hex()
                c["why"] = "field +0x%x(as u16)=0x%x" % (o, v)
                cases.append(c)
    grid = [0, 1, 0x80, 0xFF]
    fs = fields[:12]
    for i in range(len(fs)):
        for j in range(i + 1, len(fs)):
            for vi in grid:
                for vj in grid:
                    c = dict(base); c["model"] = model
                    b = bytes.fromhex(base.get("body", ""))
                    b = put(b, fs[i][0], 1, vi)
                    b = put(b, fs[j][0], 1, vj)
                    c["body"] = b.hex()
                    c["why"] = "pair +0x%x=0x%x +0x%x=0x%x" % (fs[i][0], vi, fs[j][0], vj)
                    cases.append(c)
    for ln in LENS:
        for fill in (0x00, 0xFF):
            c = dict(base); c["model"] = model
            c["ln"] = ln
            c["body"] = (bytes([fill]) * (ln - 0xC)).hex()
            c["why"] = "len 0x%x fill 0x%02x" % (ln, fill)
            cases.append(c)
    return cases


def mutate(rng, body, fields, ln):
    b = bytearray(body)
    n = rng.randint(1, 4)
    for _ in range(n):
        op = rng.random()
        if fields and op < 0.6:
            o, sz = rng.choice(fields)
            sz = rng.choice([sz, 1, 2, 4])
            vals = {1: U8, 2: U16, 4: U32}[sz]
            v = rng.choice(vals) if rng.random() < 0.6 else rng.getrandbits(8 * sz)
            b = bytearray(put(bytes(b), o, sz, v))
        elif op < 0.8 and len(b):
            i = rng.randrange(len(b))
            b[i] = rng.choice(U8) if rng.random() < 0.5 else rng.getrandbits(8)
        else:
            ln = rng.choice(LENS)
    ln = max(ln, 0xC + len(b)) if rng.random() < 0.3 else ln
    ln = min(ln, 0x7F0)
    b = bytes(b[:ln - 0xC])
    return b, ln


def guided(job):
    """Coverage-guided mutation for one (svc, cmd, model)."""
    base, fields, iters, seed = job["base"], job["fields"], job["iters"], job["seed"]
    rng = random.Random(seed)
    corpus = [(bytes.fromhex(base.get("body", "")), base.get("ln", 0x20))]
    for c in job.get("seeds", []):
        corpus.append((bytes.fromhex(c["body"]), c.get("ln", 0x20)))
    cov = set(job.get("cov0", []))
    flds = list(fields)
    hits, n = [], 0
    for it in range(iters):
        if it % 10 == 0:
            gc.collect()
        body, ln = rng.choice(corpus)
        body, ln = mutate(rng, body, flds, ln)
        c = dict(base); c["body"] = body.hex(); c["ln"] = ln
        c["why"] = "guided seed=%d it=%d" % (seed, it)
        r = run(c)
        n += 1
        new = r["covset"] - cov
        if new:
            cov |= new
            corpus.append((body, ln))
            for o, sz in field_list(r["reads"]):
                if (o, sz) not in flds:
                    flds.append((o, sz))
        k = finding_kinds(r)
        if k:
            r.pop("covset", None)
            hits.append({"case": c, "kinds": k, "r": slim(r)})
    return {"key": job["key"], "runs": n, "cov": len(cov), "corpus": len(corpus),
            "fields": flds, "hits": hits}


def slim(r):
    r = dict(r)
    r.pop("covset", None)
    return r


def run_many(cases):
    out = []
    for i, c in enumerate(cases):
        if i % 10 == 0:
            gc.collect()
        r = run(c)
        k = finding_kinds(r)
        out.append((c, k, r))
    return out


def gw_job(job):
    """Phase H: for one (svc, msg), every global (non-pool) SRAM write over
    the boundary cases, aggregated as pc -> {addresses}. A pc whose target
    address changes with the request is an indexed write; each is listed for
    review with the request field that moved it."""
    agg, why = {}, {}
    for i, c in enumerate(job["cases"]):
        if i % 10 == 0:
            gc.collect()
        r = run(c)
        for pc, addrs in r["gw"].items():
            st = agg.setdefault(pc, set())
            before = len(st)
            st.update(addrs)
            if len(st) > before and before:
                why.setdefault(pc, []).append(c.get("why"))
    return {"key": job["key"], "gw": {pc: sorted(v) for pc, v in agg.items()},
            "why": {pc: w[:6] for pc, w in why.items()}}


def batch_job(job):
    res = []
    for c, k, r in run_many(job["cases"]):
        cov = r.pop("covset")
        res.append({"case": c, "kinds": k, "r": r, "cov": sorted(cov) if job.get("keepcov") else None})
    return {"key": job["key"], "res": res}


# ---------------------------------------------------------------------------
# svc 0x10 msg 0 grammar  [code 0x116794, 0x11dc1a; sub-commands 1 Read,
# 2 Write (0x11d982), 3 Wait (0x11d80a), 4 Init (0x11d746), 5 Ctrl State
# (0x11d23a), 6 Ctrl CEC (0x11e432); 0 System and >= 7 rejected]
def hdmi_body(subs, c=0, count=None, size=None, ln=None):
    sc = b"".join(subs)
    body = bytes([c]) + b"\0\0" + bytes([len(subs) if count is None else count & 0xFF]) + sc
    total = 0xC + len(body)
    L = max(total, 0x20) if ln is None else ln
    sz = (L - 0xC) if size is None else size
    body = body[:1] + struct.pack("<H", sz & 0xFFFF) + body[3:]
    return body, L


def sub(id_, typ, num, entries, size=None):
    s = bytes([id_, 0, typ & 0xFF, num & 0xFF]) + bytes(entries)
    sz = len(s) if size is None else size
    return bytes([id_, sz & 0xFF]) + s[2:]


def hdmi_cases(rng):
    cases = []

    def add(subs, why, **kw):
        body, L = hdmi_body(subs, **kw)
        if L > 0x7F0:
            return
        cases.append({"svc": 0x10, "cmd": 0, "ln": L, "body": body.hex(), "why": why})

    devs = [0x70, 0x7A, 0x76, 0x7C, 0x10, 0x00, 0xFE]
    for id_ in range(0, 9):
        for typ in [0, 1, 2, 3, 4, 0x10, 0x11, 0x20, 0x80, 0xFF]:
            for num in [0, 1, 2, 0x10, 0xFF]:
                for ent in ([0, 0x70, 0x43], [1, 0x7A, 0xB0], [5, 0x7A, 0xB0, 1, 2, 3, 4, 5],
                            [0xFF, 0x70, 0], [0x20] + [0x70, 0] + [0] * 0x20):
                    if num > 2 and len(ent) > 8 and typ == 2:
                        continue
                    e = ent * (num if typ == 2 and num <= 0x10 else 1)
                    add([sub(id_, typ, num, e)], "id %d type 0x%x num %d ent %s" %
                        (id_, typ, num, bytes(ent[:4]).hex()))
    # size/count mismatches
    s1 = sub(1, 1, 1, [0, 0x70, 0x43])
    for cnt in [0, 2, 0x10, 0xFF]:
        add([s1], "count %d vs 1 subcmd" % cnt, count=cnt)
    for ssz in [0, 1, 2, 3, 4, 5, 0x7F, 0xFF]:
        add([sub(1, 1, 1, [0, 0x70, 0x43], size=ssz)] * 2, "subcmd size %d" % ssz)
        add([sub(2, 1, 1, [1, 0x70, 0x43, 0xAA], size=ssz)] * 2, "write subcmd size %d" % ssz)
    for bsz in [0, 1, 0x13, 0x14, 0x15, 0x7E4, 0xFFFF]:
        add([s1], "body size 0x%x" % bsz, size=bsz, ln=0x24)
    for c in [0, 1, 2, 3, 0xFF]:
        add([s1], "abstract c=%d" % c, c=c)
    # the known count wrap and sum wrap (detector teeth)
    add([sub(1, 1, 255, [0, 0x70, 0x43]), sub(1, 1, 1, [0, 0x70, 0x43])], "KNOWN count wrap 255+1 L=0")
    add([sub(1, 1, 254, [255, 0x70, 0x43])], "KNOWN sum wrap 254x258")
    # write sub-command lengths (writes capped at 0x20, 0x126a7e)
    for L in [0, 1, 0x1F, 0x20, 0x21, 0x40, 0x80, 0xFF]:
        data = [0x5A] * min(L, 0x60)
        add([sub(2, 2, 1, [L, 0x70, 0x10] + data)], "write L=0x%x (data %d)" % (L, len(data)))
        add([sub(2, 1, 3, [L, 0x70, 0x10] + data)], "write single num3 L=0x%x" % L)
    # wait / init / ctrl state / cec: entry bytes 0..0x10 of boundary values
    for id_ in (3, 4, 5, 6):
        for typ in range(0, 0x22):
            for fillv in (0x00, 0x01, 0x7F, 0xFF):
                add([sub(id_, typ, 1, [fillv] * 0x10)], "id %d type 0x%x fill 0x%02x" % (id_, typ, fillv))
    # random scripts
    for i in range(1500):
        subs = []
        for j in range(rng.randint(1, 6)):
            id_ = rng.choice([1, 2, 3, 4, 5, 6, rng.randrange(256)])
            typ = rng.choice([0, 1, 2, 3, 4, 0x10, 0x11, 0x20, rng.randrange(256)])
            num = rng.choice([0, 1, 2, 3, 0x10, 0x7F, 0xFF, rng.randrange(256)])
            ent = [rng.choice([0, 1, 5, 0x10, 0x20, 0xFF, rng.randrange(256)]),
                   rng.choice(devs), rng.randrange(256)] + [rng.randrange(256) for _ in range(rng.choice([0, 1, 4, 0x10]))]
            ssz = None if rng.random() < 0.8 else rng.randrange(256)
            subs.append(sub(id_, typ, num, ent, size=ssz))
        kw = {}
        if rng.random() < 0.1:
            kw["count"] = rng.randrange(256)
        if rng.random() < 0.05:
            kw["c"] = rng.randrange(4)
        add(subs, "random script %d" % i, **kw)
    return cases


# ---------------------------------------------------------------------------
def header_cases():
    cases = []
    for svc in NOT_IN_TABLE:
        for cmd in (0, 1, 0x86, 0x3FFF):
            cases.append({"svc": svc, "cmd": cmd, "why": "service not in table"})
    for svc in SERVICES:
        for flags in (1, 2, 3):
            cases.append({"svc": svc, "cmd": 0, "flags": flags, "why": "flags bits 0x%x" % flags})
        for ln in (0, 1, 0xB, 0xC, 0xD, 0x1F, 0x7F0, 0x7F1, 0x7FF, 0x800, 0xFFFF):
            cases.append({"svc": svc, "cmd": 0, "ln": ln, "why": "header len 0x%x" % ln})
        cases.append({"svc": svc, "cmd": 0, "badsum": True, "why": "bad checksum"})
    return cases


# NVS partitions as the service hardcodes them (audit 4; NVS VA space)
NVS_PARTS = {0: (0x0000, 0x3000), 1: (0x3000, 0x1000), 2: (0x4000, 0x800), 3: (0x4800, 0x800),
             4: (0x5000, 0x2000)}


def nvs_write_bounds():
    """Phase G (audit 4 'NVS service clean', write half): svc 3 msg 0 over a
    boundary grid of {at, partition, offset, length, message length}. For
    each run: did the REAL validators let it reach Storage_write 0x12632c, and
    if so with which (VA offset, length); is that inside the partition; did any
    flash-controller write land outside NVS. Offline; the 'flash' is the model
    copy of the dump."""
    out = []
    for at in (0, 1, 2):
        for blk in (0, 1, 2, 3, 4, 5, 0xFF):
            size = NVS_PARTS.get(blk, (0, 0x800))[1]
            for off in sorted({0, 1, size - 1, size, size + 1, 0x7FFF, 0xFFFF}):
                for ln in sorted({0, 1, 4, max(size - off, 0), size - off + 1, 0x3FF, 0x400, 0x401, 0xFFFF}):
                    if ln < 0 or ln > 0xFFFF:
                        continue
                    for mlen in sorted({max(min(ln + 0x12, 0x7F0), 0x20), 0x20}):
                        data = bytes([0xA5]) * max(0, mlen - 0x12)
                        body = bytes([at, blk]) + struct.pack("<HH", off & 0xFFFF, ln) + data
                        c = {"svc": 3, "cmd": 0, "ln": max(mlen, 0x20), "body": body.hex(), "model": {},
                             "why": "nvs write at=%d blk=%d off=0x%x len=0x%x msglen=0x%x" % (at, blk, off, ln, mlen)}
                        r = run(c)
                        sw = [f for f in r.get("flash_args", []) if f[0] == "Storage_write_12632c"]
                        ok = None
                        if sw:
                            va, n = sw[0][2], sw[0][4]
                            lo, sz = NVS_PARTS.get(blk, (None, None))
                            ok = lo is not None and lo <= va and va + n <= lo + sz
                        out.append({"at": at, "blk": blk, "off": off, "len": ln, "msglen": mlen,
                                    "status": r["sends"][-1][24:28] if r["sends"] else None,
                                    "storage_write": sw[:1], "inside_partition": ok,
                                    "spi_outside_nvs": "FLASH_OUTSIDE_NVS" in finding_kinds(r),
                                    "kinds": [k for k in finding_kinds(r) if k != "flash_or_errlog"]})
    return out


class GReadEmc(SweepEmc):
    """SweepEmc that also records the handler's reads of RAM globals
    (.data/bss outside the pools; the image's writable objects) and of SPM."""

    def __init__(self, **kw):
        self.greads = {}
        super().__init__(**kw)
        self.uc.hook_add(UC_HOOK_MEM_READ, self._on_gread, begin=0x140000, end=POOL_LO - 1)
        self.uc.hook_add(UC_HOOK_MEM_READ, self._on_gread, begin=POOL_HI, end=SRAM_HI - 1)
        self.uc.hook_add(UC_HOOK_MEM_READ, self._on_gread, begin=emc2.SPM_LO, end=emc2.SPM_HI - 1)
        self.greads.clear()

    def _on_gread(self, uc, access, addr, size, value, _u):
        if self.in_handler:
            self.greads.setdefault(addr & ~3, uc.reg_read(emc2.UC_ARM_REG_PC))


# the battery's requests (battery.py CANDIDATES/HDMI_READS) and the rejection
# replies of the dispatcher and of two validators
DET_CANDIDATES = [
    ("svc01_cmd00 (battery)", 1, 0, "10"), ("svc02_cmd06 (battery)", 2, 6, ""),
    ("svc02_cmd09 (battery)", 2, 9, ""), ("svc02_cmd14 (battery)", 2, 0x14, ""),
    ("svc02_cmd17 (battery)", 2, 0x17, ""), ("svc02_cmd18 (battery)", 2, 0x18, ""),
    ("svc02_cmd07 (battery)", 2, 7, ""), ("svc02_cmd12 (battery)", 2, 0x12, ""),
    ("svc02_cmd1f (battery)", 2, 0x1F, ""), ("svc04_cmd00 (battery)", 4, 0, ""),
    ("svc04_cmd07 (battery)", 4, 7, "00000001"), ("svc07_cmd02 (battery)", 7, 2, ""),
    ("svc0b_cmd03 (battery)", 0xB, 3, "ff"),
    ("svc10 read 7A:B0 L5 (battery)", 0x10, 0, "040c000101080101057ab0"),
    ("REJECT unknown msg_type svc01/0x3f", 1, 0x3F, ""),
    ("REJECT unknown msg_type svc0b/0x3f", 0xB, 0x3F, ""),
    ("REJECT NVS read partition 5", 3, 1, "000500000400"),
    ("REJECT NVS read len 0", 3, 1, "000100000000"),
    ("REJECT svc10 msg0 subcmd id 0", 0x10, 0, "040c000100080101037000"),
]


def determinism():
    """Phase I (task 5)."""
    out = []
    for name, svc, cmd, body in DET_CANDIDATES:
        c = {"svc": svc, "cmd": cmd, "body": body}
        raw = build(svc, cmd, bytes.fromhex(body))
        e = GReadEmc(budget=BUDGET)
        e.deliver(e.icc_msg(raw))
        base = e.sends[-1] if e.sends else b""
        greads = dict(e.greads)
        dev = {"i2c_bytes_read": sum(1 for x in e.i2c.chip.log if x[0] == "r"),
               "flash_reads": len(e.spi.reads)}
        moved, structural = {}, 0
        for a, pc in sorted(greads.items()):
            if emc2.NVS_CACHE <= a < emc2.NVS_CACHE + 0xC000:
                continue                                   # NVS cache: = the dump, compared separately
            e2 = GReadEmc(budget=BUDGET)
            try:
                e2.w32(a, e2.u32(a) ^ 0x5A5A5A5A)
                e2.deliver(e2.icc_msg(raw))
                rep2 = e2.sends[-1] if e2.sends else b""
            except Exception as x:                      # noqa: BLE001
                rep2 = ("ERR %s" % x).encode()
            if rep2 != base:
                diff = [i for i in range(max(len(base), len(rep2)))
                        if i >= len(base) or i >= len(rep2) or base[i] != rep2[i]]
                diff = [i for i in diff if i not in (0xA, 0xB)]      # checksum
                if not diff:
                    continue
                if len(rep2) != len(base) or min(diff) < 0xC or len(diff) > 16:
                    structural += 1                    # a pointer / RTOS word: the run broke
                    continue
                kind = "image (constant table)" if a < TEXT_HI else "RAM state"
                moved[hex(a)] = {"pc": hex(pc), "where": kind, "reply_bytes": [hex(i) for i in diff]}
        nvs = sorted(hex(a) for a in greads if emc2.NVS_CACHE <= a < emc2.NVS_CACHE + 0xC000)
        out.append({"name": name, "svc": svc, "cmd": cmd, "body": body, "reply_len": len(base),
                    "reply_head": base[:0x20].hex(), "globals_read": len(greads),
                    "runtime_dependent": moved, "structural_words": structural,
                    "nvs_cache_words_read": nvs[:16], "device": dev})
    return out


def accepted_from_surface(res):
    """(svc, cmd) pairs whose reply differs from that service's 'unknown
    msg_type' reply (the most common reply status for the service)."""
    by = {}
    for x in res:
        c, r = x["case"], x["r"]
        st = r["sends"][-1][24:32] if r["sends"] else "none"
        by.setdefault(c["svc"], []).append((c["cmd"], st, r, x["kinds"]))
    acc = []
    for svc, lst in by.items():
        cnt = {}
        for cmd, st, r, k in lst:
            cnt[st] = cnt.get(st, 0) + 1
        common = max(cnt, key=cnt.get)
        for cmd, st, r, k in lst:
            if st != common or r["fault"] or k:
                acc.append((svc, cmd, st, r, k))
    return acc


def checkpoint(path, **kw):
    try:
        json.dump(kw, open(path, "w"), default=str)
    except Exception:                                           # noqa: BLE001
        pass


def pmap(pool, fn, jobs, say, ph):
    out, t = [], time.time()
    for i, r in enumerate(pool.imap_unordered(fn, jobs)):
        out.append(r)
        if (i + 1) % max(1, len(jobs) // 10) == 0 or i + 1 == len(jobs):
            say("  [%s] %d/%d jobs, %ds" % (ph, i + 1, len(jobs), time.time() - t))
    return out


# Triage verdicts (notes/emc-sweep.md section 4), keyed by the start of a
# finding-group key "svc/msg kinds pc". A group matching no entry is written
# with verdict "UNTRIAGED" so a new behaviour can never be filed silently.
TRIAGE = [
    # (svc/msg, kind substring, pc substring, id, verdict)  -- first match wins
    ("03/01", "oob_write", "0x10c4d4", "N1", "NEW WRITE: NVS read with at=1 and len%4 in {1,2}: the PIO helper "
     "0x10c49e stores a whole word (0x10c4d4); 2 bytes land on the low half of the next block's 'next'"),
    ("10/00", "oob_write", "0x11da0a", "K1", "KNOWN audit 3 #1 (Read count/sum wrap): header bytes; detector teeth"),
    ("10/00", "oob_write", "0x10a5f6", "K1", "KNOWN audit 3 #1, large-L form: the I2C driver stores device bytes"),
    ("10/00", "oob_write", "0x10a676", "K1", "KNOWN audit 3 #1, large-L form: the I2C driver stores device bytes"),
    ("8c/01", "fault", "0x11ec8a", "D1", "NEW READ-ONLY HANG: 0x8C transfer len 0/4/8: (u16)(len-0xC) checksum "
     "loop reads past SRAM end -> HardFault; no write"),
    ("10/00", "fault", "0x11d83e", "D2", "NEW READ-ONLY HANG: HDMI Wait type 1 walks num*(size+4) bytes with no "
     "message bound (0x11d83a-0x11d852) -> past SRAM end -> HardFault; no write"),
    ("04/06", "overread", "0x102494", "K4", "KNOWN audit 3 #4 (boot-message over-read)"),
    ("", "overread", "0x10da2c", "M1", "MINOR: header length < 0x20: fixed 0x20-byte header parse reads past "
     "the short copy; refused, nothing returned"),
    ("", "overread", "0x10da38", "M1", "MINOR: as M1"),
    ("", "overread", "0x146074", "M1", "MINOR: as M1 (header copy into the error reply)"),
    ("", "overread", "0x146090", "M1", "MINOR: as M1 (header copy into the error reply)"),
    ("10/00", "overread", "0x11d", "M2", "READ: HDMI script parser/sub-handlers trust count/num/size and read "
     "stale pool bytes past the message; stop at the first invalid sub-command"),
    ("10/00", "overread", "0x126ac4", "M2", "READ: as M2; Write sub-command sends stale pool bytes to the I2C bus"),
    ("10/00", "overread", "", "M2", "READ: as M2 (a handler reads byte +len)"),
    ("10/00", "hang_wait", "", "H", "HARNESS: wait on a semaphore/flag of an HDMI/CEC object HDMI init "
     "creates (id 0 in the emulator); not a finding"),
    ("10/00", "hang_budget", "", "P", "LONG POLL: Wait types 2/3 / many I2C transactions with NAK error "
     "records; finite on the chip [inf]; I2C errors -> error log (emc-emu.md 10)"),
    ("10/00", "flash_or_errlog", "", "E", "EXPECTED: an I2C NAK on an unACKed device raises an error record "
     "(emc-emu.md 10); not a memory-safety finding"),
    ("04/01", "flash_or_errlog", "", "E", "EXPECTED: power-off/reboot ('howto', kernel nowait) with a cause "
     "pushes an error record"),
    ("05/", "flash_or_errlog", "", "E", "EXPECTED (model): DevPm power steps touch unmodelled hardware and "
     "push 0x80810001; excluded pairs or devpm6 model"),
    ("", "flash_or_errlog", "", "X", "EXCLUDED PAIR (surface only): storage / flash by design"),
]


def triage(key):
    for sc, kind, pc, fid, verdict in TRIAGE:
        if key.startswith(sc) and kind in key and pc in key:
            return fid, verdict
    return None, "UNTRIAGED"


def write_findings(out, path):
    groups = []
    regrouped = {}
    for key, g in out["groups"].items():           # kinds recomputed by this version's rules
        r0 = g["examples"][0]["r"]
        parts = key.split(" ")
        k2 = "%s %s %s" % (parts[0], "+".join(finding_kinds(r0)), parts[-1] if len(parts) > 2 else "")
        m = regrouped.setdefault(k2.strip(), {"n": 0, "examples": []})
        m["n"] += g["n"]
        m["examples"] += g["examples"][:3 - len(m["examples"])]
    for key, g in sorted(regrouped.items()):
        fid, verdict = triage(key)
        ex = g["examples"][0]
        r = ex["r"]
        groups.append({"key": key, "id": fid, "verdict": verdict, "n_runs": g["n"],
                       "phase": ex["phase"], "why": ex["case"].get("why"),
                       "request_fields": {"svc": ex["case"]["svc"], "msg": ex["case"]["cmd"],
                                          "len": ex["case"].get("ln", 0x20),
                                          "flags": ex["case"].get("flags", 0),
                                          "body_from_0xC": ex["case"].get("body", "")[:160],
                                          "model": ex["case"].get("model", {})},
                       "fault": r.get("fault"), "oob_writes": r.get("oob", [])[:8],
                       "n_oob": r.get("n_oob"), "overread": r.get("overread", [])[:4],
                       "n_overread": r.get("n_overread"), "msg_overread": r.get("msg_overread", [])[:8],
                       "msg_overread_pcs": r.get("msg_overread_pcs", [])[:8],
                       "allocs": r.get("allocs"), "pool": r.get("pool"), "follow": r.get("follow"),
                       "flash": r.get("flash"), "spi_writes": r.get("spi_writes"),
                       "errlog": r.get("errlog"), "yields": r.get("yields"),
                       "i2c_txn": r.get("i2c_txn")})
    doc = {"_doc": "tools/emc-emu/sweep.py output (notes/emc-sweep.md). Offline emulator results; "
                   "request_fields describe a run, they are not console requests.",
           "seed": out["seed"], "iters": out["iters"], "runs": out["runs"],
           "image": os.path.basename(v1.IMG),
           "surface": out["surface"], "guided": out["guided"], "finding_groups": groups,
           "nvs_write_bounds_summary": None if not out.get("nvs_write_bounds") else {
               "runs": len(out["nvs_write_bounds"]),
               "reached_storage_write": sum(1 for x in out["nvs_write_bounds"] if x["storage_write"]),
               "outside_partition": [x for x in out["nvs_write_bounds"]
                                     if x["storage_write"] and not x["inside_partition"]],
               "spi_outside_nvs": [x for x in out["nvs_write_bounds"] if x["spi_outside_nvs"]]},
           "gw_variance": out.get("gw_variance"), "determinism": out.get("determinism")}
    json.dump(doc, open(path, "w"), indent=1, default=str)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=20261204)
    ap.add_argument("--iters", type=int, default=600)
    ap.add_argument("--jobs", type=int, default=14)
    ap.add_argument("--out", default=os.environ.get(
        "EMC_SWEEP_OUT", os.path.join(tempfile.gettempdir(), "emc-sweep-out")))
    ap.add_argument("--phases", default="ABCDEFGHI")
    ap.add_argument("--pairs", default="", help="comma list svc/cmd in hex, e.g. 8d/12,8e/01")
    ap.add_argument("--findings", default="", help="also write the findings JSON here")
    ap.add_argument("--from-raw", default="", help="only rebuild --findings from an earlier raw.json")
    a = ap.parse_args()
    if a.from_raw:
        write_findings(json.load(open(a.from_raw)), a.findings)
        return
    os.makedirs(a.out, exist_ok=True)
    rng = random.Random(a.seed)
    t0 = time.time()
    pool = Pool(a.jobs)
    log = open(os.path.join(a.out, "log.txt"), "w")

    def say(*x):
        s = " ".join(str(y) for y in x)
        print(s); log.write(s + "\n"); log.flush()

    if not v1.ipl_available():
        raise FileNotFoundError(v1._missing_ipl_message())
    img = open(v1.IMG, "rb").read()
    say("sweep seed=%d iters=%d image sha256=%s" % (a.seed, a.iters, hashlib.sha256(img).hexdigest()))
    models = {"base": {}, "devpm6": {"devpm": 6}, "devpm5": {"devpm": 5}, "absorb": {"bus": "absorb"}}
    all_hits = []
    totals = {"runs": 0}

    # ---- A: surface
    cmds = list(range(0x40)) + [0x40, 0x7F, 0x80, 0xFF, 0x100, 0x3FFF]
    jobs = []
    for svc in SERVICES:
        for mname in (["base", "devpm6"] if svc == 5 else ["base"]):
            cs = [{"svc": svc, "cmd": c, "model": models[mname], "why": "surface %s" % mname} for c in cmds]
            jobs.append({"key": "A:%02x:%s" % (svc, mname), "cases": cs, "keepcov": True})
    resA = pmap(pool, batch_job, jobs, say, "A")
    surface = [x for j in resA for x in j["res"]]
    totals["runs"] += len(surface)
    acc = accepted_from_surface(surface)
    acc_pairs = {}
    for svc, cmd, st, r, k in acc:
        if svc == 0x05 and st.startswith("0105") and not r["fault"] and not k:
            continue        # svc 5 'unknown msg_type' under the devpm model (same reply as msg 2)
        acc_pairs.setdefault((svc, cmd), (st, r, k))
    for svc, cmd in EXTRA_PAIRS:
        x = next(x for x in surface if x["case"]["svc"] == svc and x["case"]["cmd"] == cmd)
        r = x["r"]
        acc_pairs.setdefault((svc, cmd), (r["sends"][-1][24:32] if r["sends"] else "none", r, x["kinds"]))
    excluded = {}
    for (svc, cmd), (st, r, k) in acc_pairs.items():
        if svc in EXCLUDE_SVC:
            excluded[(svc, cmd)] = EXCLUDE_SVC[svc]
        elif r["flash"] or r["spi_writes"] or r["errlog"]:
            excluded[(svc, cmd)] = "all-zero request reaches %s" % ",".join(
                r["flash"] or (["SPI write"] if r["spi_writes"] else []) or ["error record " + ",".join(r["errlog"])])
        elif (svc, cmd) in EXCLUDE_PAIR:
            excluded[(svc, cmd)] = EXCLUDE_PAIR[(svc, cmd)]
    say("A: %d runs; accepted pairs %d; excluded %d" % (len(surface), len(acc_pairs), len(excluded)))
    surf_out = []
    for (svc, cmd), (st, r, k) in sorted(acc_pairs.items()):
        surf_out.append({"svc": svc, "cmd": cmd, "status": st, "fault": r["fault"], "fclass": r["fclass"],
                         "allocs": r["allocs"], "send_lens": r["send_lens"], "flash": r["flash"],
                         "errlog": r["errlog"], "kinds": k, "excluded": excluded.get((svc, cmd))})
        say("  %02x/%02x st=%s allocs=%s send=%s fault=%s kinds=%s %s" % (
            svc, cmd, st, r["allocs"], r["send_lens"], r["fclass"], k,
            ("EXCLUDED: " + excluded[(svc, cmd)]) if (svc, cmd) in excluded else ""))
    for x in surface:
        if x["kinds"]:
            all_hits.append({"phase": "A", "case": x["case"], "kinds": x["kinds"], "r": x["r"]})

    sweep_pairs = [p for p in sorted(acc_pairs) if p not in excluded]
    if a.pairs:
        want = {tuple(int(v, 16) for v in x.split("/")) for x in a.pairs.split(",")}
        sweep_pairs = [p for p in sweep_pairs if p in want]
        say("restricted to pairs %s" % ["%02x/%02x" % p for p in sweep_pairs])

    def model_for(svc, cmd):
        r = acc_pairs[(svc, cmd)][1]
        if svc == 5:
            return models["devpm6"]
        if r["fclass"] == "unmodelled_hw":
            return models["absorb"]
        return models["base"]

    # ---- B: fields
    jobs = []
    for svc, cmd in sweep_pairs:
        m = model_for(svc, cmd)
        cs = [{"svc": svc, "cmd": cmd, "ln": 0x20, "body": "", "model": m, "why": "fields len 0x20"},
              {"svc": svc, "cmd": cmd, "ln": 0x7F0, "body": "00" * (0x7F0 - 0xC), "model": m, "why": "fields len 0x7f0"},
              {"svc": svc, "cmd": cmd, "ln": 0x7F0, "body": "ff" * (0x7F0 - 0xC), "model": m, "why": "fields len 0x7f0 ff"},
              {"svc": svc, "cmd": cmd, "ln": 0x20, "body": "01" * 0x14, "model": m, "why": "fields len 0x20 01"}]
        jobs.append({"key": "B:%02x:%02x" % (svc, cmd), "cases": cs, "keepcov": True})
    resB = pmap(pool, batch_job, jobs, say, "B")
    fields, cov0 = {}, {}
    for j in resB:
        svc, cmd = int(j["key"].split(":")[1], 16), int(j["key"].split(":")[2], 16)
        f, cv = set(), set()
        for x in j["res"]:
            totals["runs"] += 1
            f |= set(field_list(x["r"]["reads"]))
            cv |= set(x["cov"] or [])
            if x["kinds"]:
                all_hits.append({"phase": "B", "case": x["case"], "kinds": x["kinds"], "r": x["r"]})
        fields[(svc, cmd)] = sorted(f)
        cov0[(svc, cmd)] = cv
        say("B: %02x/%02x fields %s" % (svc, cmd, " ".join("+%x/%d" % (o, s) for o, s in sorted(f))))

    # ---- C: boundary
    if "C" in a.phases:
        jobs = []
        for svc, cmd in sweep_pairs:
            base = {"svc": svc, "cmd": cmd, "ln": 0x20, "body": ""}
            cs = boundary_cases(base, fields[(svc, cmd)], model_for(svc, cmd))
            for i in range(0, len(cs), 400):
                jobs.append({"key": "C:%02x:%02x:%d" % (svc, cmd, i), "cases": cs[i:i + 400]})
        resC = pmap(pool, batch_job, jobs, say, "C")
        nC = 0
        for j in resC:
            for x in j["res"]:
                nC += 1
                if x["kinds"]:
                    all_hits.append({"phase": "C", "case": x["case"], "kinds": x["kinds"], "r": x["r"]})
        totals["runs"] += nC
        say("C: %d runs, hits so far %d" % (nC, len(all_hits)))
        checkpoint(os.path.join(a.out, "ckpt-C.json"), hits=all_hits)

    # ---- D: guided
    gstats = []
    if "D" in a.phases:
        jobs = []
        for i, (svc, cmd) in enumerate(sweep_pairs):
            base = {"svc": svc, "cmd": cmd, "ln": 0x20, "body": "", "model": model_for(svc, cmd)}
            jobs.append({"key": "D:%02x:%02x" % (svc, cmd), "base": base, "fields": fields[(svc, cmd)],
                         "iters": a.iters, "seed": a.seed * 1000 + i, "cov0": sorted(cov0[(svc, cmd)])})
        resD = pmap(pool, guided, jobs, say, "D")
        for j in resD:
            totals["runs"] += j["runs"]
            gstats.append({"key": j["key"], "runs": j["runs"], "cov": j["cov"], "corpus": j["corpus"],
                           "fields": len(j["fields"]), "hits": len(j["hits"])})
            for h in j["hits"]:
                h["phase"] = "D"
                all_hits.append(h)
            say("D: %s runs %d cov %d corpus %d fields %d hits %d" % (
                j["key"], j["runs"], j["cov"], j["corpus"], len(j["fields"]), len(j["hits"])))
        checkpoint(os.path.join(a.out, "ckpt-D.json"), hits=all_hits, guided=gstats)

    # ---- E: hdmi grammar
    if "E" in a.phases:
        hc = hdmi_cases(rng)
        for c in hc:
            c["model"] = {}
        jobs = [{"key": "E:%d" % i, "cases": hc[i:i + 200]} for i in range(0, len(hc), 200)]
        resE = pmap(pool, batch_job, jobs, say, "E")
        nE = 0
        for j in resE:
            for x in j["res"]:
                nE += 1
                if x["kinds"]:
                    all_hits.append({"phase": "E", "case": x["case"], "kinds": x["kinds"], "r": x["r"]})
        totals["runs"] += nE
        # guided on top of the grammar corpus
        seeds = [c for c in hc if "random" not in c["why"]][::7]
        base = {"svc": 0x10, "cmd": 0, "ln": 0x20, "body": "", "model": {}}
        gj = [{"key": "E-guided:%d" % k, "base": base, "fields": [(o, 1) for o in range(0xC, 0x40)],
               "iters": a.iters * 2, "seed": a.seed * 7 + k, "seeds": seeds[k::a.jobs]} for k in range(a.jobs)]
        for j in pmap(pool, guided, gj, say, "E-guided"):
            totals["runs"] += j["runs"]
            gstats.append({"key": j["key"], "runs": j["runs"], "cov": j["cov"], "corpus": j["corpus"],
                           "fields": len(j["fields"]), "hits": len(j["hits"])})
            for h in j["hits"]:
                h["phase"] = "E"
                all_hits.append(h)
        say("E: %d grammar runs + guided; hits so far %d" % (nE, len(all_hits)))
        checkpoint(os.path.join(a.out, "ckpt-E.json"), hits=all_hits, guided=gstats)

    # ---- F: header
    if "F" in a.phases:
        hc = header_cases()
        for c in hc:
            c["model"] = models["devpm6"] if c["svc"] == 5 else {}
        resF = pmap(pool, batch_job, [{"key": "F", "cases": hc}], say, "F")
        for x in resF[0]["res"]:
            totals["runs"] += 1
            if x["kinds"]:
                all_hits.append({"phase": "F", "case": x["case"], "kinds": x["kinds"], "r": x["r"]})
        say("F: %d header runs; hits so far %d" % (len(hc), len(all_hits)))

    gwv = {}
    if "H" in a.phases:
        jobs = []
        for svc, cmd in sweep_pairs:
            base = {"svc": svc, "cmd": cmd, "ln": 0x20, "body": ""}
            cs = boundary_cases(base, fields[(svc, cmd)], model_for(svc, cmd))
            jobs.append({"key": "%02x/%02x" % (svc, cmd), "cases": cs})
        if "E" in a.phases or True:
            hc = hdmi_cases(random.Random(a.seed))
            for c in hc:
                c["model"] = {}
            for i in range(0, len(hc), 300):
                jobs.append({"key": "10/00-grammar-%d" % i, "cases": hc[i:i + 300]})
        merged = {}
        for j in pmap(pool, gw_job, jobs, say, "H"):
            k = j["key"].split("-")[0]
            m = merged.setdefault(k, {"gw": {}, "why": {}})
            for pc, v in j["gw"].items():
                m["gw"].setdefault(pc, set()).update(v)
            for pc, w in j["why"].items():
                m["why"].setdefault(pc, []).extend(w)
        for k, m in merged.items():
            var = {pc: v for pc, v in m["gw"].items() if len(v) > 1}
            if var:
                gwv[k] = {pc: {"n_addr": len(v), "lo": hex(min(v)), "hi": hex(max(v)),
                               "why": m["why"].get(pc, [])[:6]} for pc, v in var.items()}
        say("H: %d pairs with request-dependent global write addresses" % len(gwv))
        for k, d in sorted(gwv.items()):
            for pc, x in sorted(d.items()):
                say("  H %s pc=%s n=%d %s..%s" % (k, pc, x["n_addr"], x["lo"], x["hi"]))
    det = None
    if "I" in a.phases:
        det = determinism()
        totals["runs"] += sum(1 + len(d["runtime_dependent"]) for d in det)
        for d in det:
            say("I: %-38s len %3d globals %2d runtime-dependent %s nvs %d dev %s" % (
                d["name"], d["reply_len"], d["globals_read"],
                {k: v["reply_bytes"] for k, v in d["runtime_dependent"].items()},
                len(d["nvs_cache_words_read"]), d["device"]))
    nvsw = None
    if "G" in a.phases:
        nvsw = nvs_write_bounds()
        totals["runs"] += len(nvsw)
        bad = [x for x in nvsw if x["storage_write"] and not x["inside_partition"]]
        say("G: %d NVS-write runs; reached Storage_write %d; outside partition %d; spi outside NVS %d; "
            "other findings %d" % (len(nvsw), sum(1 for x in nvsw if x["storage_write"]), len(bad),
                                   sum(1 for x in nvsw if x["spi_outside_nvs"]),
                                   sum(1 for x in nvsw if x["kinds"])))
    pool.close()
    # ---- aggregate
    groups = {}
    for h in all_hits:
        r = h["r"]
        sig_pc = (r["oob"][0][0] if r.get("oob") else
                  (r["fault"] or "").split("pc=")[-1][:10] if r.get("fault") else
                  (r["overread"][0][0] if r.get("overread") else
                   (r["msg_overread_pcs"][0] if r.get("msg_overread_pcs") else "")))
        key = "%02x/%02x %s %s" % (h["case"]["svc"], h["case"]["cmd"], "+".join(h["kinds"]), sig_pc)
        g = groups.setdefault(key, {"n": 0, "examples": []})
        g["n"] += 1
        if len(g["examples"]) < 3:
            r2 = {k: v for k, v in r.items() if k not in ("gw", "covset")}
            g["examples"].append({"phase": h["phase"], "case": h["case"], "r": r2})
    out = {"seed": a.seed, "iters": a.iters, "runs": totals["runs"], "secs": round(time.time() - t0),
           "surface": surf_out, "fields": {"%02x/%02x" % k: v for k, v in fields.items()},
           "guided": gstats, "groups": groups, "nvs_write_bounds": nvsw, "gw_variance": gwv,
           "determinism": det}
    json.dump(out, open(os.path.join(a.out, "raw.json"), "w"), indent=1, default=str)
    if a.findings:
        write_findings(out, a.findings)
    say("TOTAL runs %d in %ds; finding groups %d" % (totals["runs"], time.time() - t0, len(groups)))
    for k, g in sorted(groups.items()):
        say("  %-70s n=%d" % (k, g["n"]))


if __name__ == "__main__":
    main()
