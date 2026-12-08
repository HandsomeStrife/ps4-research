"""measure2.py -- the second-pass (v2) measurements.

    python3 measure2.py [emcread|overflow|interleave|flush|wdt|all]
    python3 measure.py     # the first pass (v1), unchanged

Requires EMC_IPL_PATH (see the README); the `emcread` measurement additionally
needs a request-list file (EMC_EMCREAD_REQUESTS) and is skipped without it.

Offline only: nothing is sent; no console is ever contacted.
"""
import os
import sys
import struct

sys.path.insert(0, os.path.dirname(__file__))
from emc import Fault, FREE, HERE
import emc2
from emc2 import Emc2, I2cChip, Hang, Interleave

POOLS = {1: 0x15CE00, 2: 0x15D600, 3: 0x15DE00, 4: 0x15E600, 5: 0x15EE00, 6: 0x15F600}
ALLOC_PCS = [(0x141a68, 0x141c80), (0x142c18, 0x142d10), (0x13c1d2, 0x13c3e0),
             (0x141d8c, 0x141f00)]
# Optional list of svc-0x10 Read request hex lines for the `emcread` report.
# This is NOT bundled (it is derived input); supply it via EMC_EMCREAD_REQUESTS.
EMCREAD_REQ = os.environ.get("EMC_EMCREAD_REQUESTS",
                             os.path.join(HERE, "private", "emcread_requests.hex"))


def in_alloc_code(pc):
    return any(a <= pc < b for a, b in ALLOC_PCS)


def check_pool(e, mid):
    """Structural check of a pool, as ThreadX keeps it: a forward chain from
    the base to the sentinel at end-8, markers FREE or the pool CB, and the
    sentinel wrapping to the base. Returns a list of problems."""
    base, end = POOLS[mid], POOLS[mid] + 0x800
    cb = e.mpl_cb(mid)
    probs, a, hops = [], base, 0
    while a != end - 8:
        nxt, mk = e.u32(a), e.u32(a + 4)
        if mk not in (FREE, cb):
            probs.append("marker 0x%x at 0x%x" % (mk, a))
        if not (a < nxt <= end - 8):
            probs.append("next 0x%x at 0x%x" % (nxt, a))
            break
        a, hops = nxt, hops + 1
        if hops > 300:
            probs.append("loop")
            break
    if not probs and (e.u32(end - 8) != base or e.u32(end - 4) != cb):
        probs.append("sentinel")
    srch = e.u32(cb + 0x14)
    if not (base <= srch < end):
        probs.append("search ptr 0x%x" % srch)
    return probs


def write_audit(e, tag_prefix=""):
    """Every pool write during the run, judged against the allocations the
    real code made: inside a live block's data, an allocator header write, or
    OUT OF BOUNDS."""
    blocks = []                      # (lo, hi) data ranges ever allocated in this run
    for kind, p, sz in e.allocs:
        if p:
            blocks.append((p, p + ((sz + 3) & ~3)))
    oob = []
    n = 0
    for (tag, pc, a, sz, v) in e.writes:
        if not (0x15CE00 <= a < 0x15FE00):
            continue
        n += 1
        if in_alloc_code(pc):
            continue
        if any(lo <= a and a + sz <= hi for lo, hi in blocks):
            continue
        oob.append((pc, a, sz, v))
    return n, oob


def followup(e):
    """After the run: the kernel's next replies of mixed sizes, real code."""
    out = []
    for size in (0x20, 0x40, 0x100, 0x410):
        try:
            p = e.alloc_reply(size, tag="follow")
            r = e.free_reply(p, tag="follow") if p else None
            out.append("0x%x:%s" % (size, "ok" if p else "FAIL"))
        except (Fault, Hang) as x:
            out.append("0x%x:FAULT(%s)" % (size, x))
            break
    return out


def run_one(msg, chip=None, powered=True, gate=None, bus="fault", extra=None, itfix=True):
    e = Emc2(bus=bus, chip=chip, hdmi_powered=powered, itfix=itfix)
    if gate is not None:
        e.w8(emc2.NVS_CACHE + 0x81, gate)
    if extra:
        extra(e)
    res = {"fault": None}
    try:
        e.deliver(e.icc_msg(msg))
    except (Fault, Hang) as x:
        res["fault"] = str(x)
    res["allocs"] = [(k, hex(p), hex(s)) for k, p, s in e.allocs]
    res["frees"] = [(i, hex(p)) for i, p in e.frees]
    nw, oob = write_audit(e)
    res["pool_writes"], res["oob"] = nw, oob
    res["pool5"], res["pool6"] = check_pool(e, 5), check_pool(e, 6)
    res["flash_fn"] = [c[0] for c in e.flash_calls]
    res["spi_writes"] = e.spi.writes()
    res["errlog"] = [hex(c) for c in e.errlog]
    res["sends"] = [s[:0x20].hex() for s in e.sends]
    res["i2c"] = e.i2c.chip.log
    res["masked_yield"] = e.masked_yield
    res["follow"] = followup(e) if res["fault"] is None else ["(not run)"]
    res["absorbed"] = e.absorbed[:5]
    return e, res


class SpuriousRx(emc2.I2cController):
    """'Longer data than expected': the controller keeps raising rx-ready on
    every operation (a device that keeps clocking data out)."""
    def execute(self):
        r = super().execute()
        self.int |= (1 << 7)
        return r


def emcread_states():
    regs_ff = {d: bytes([0xFF]) * 256 for d in (0x7A, 0x76, 0x7C)}
    stream = lambda dev, ptr: (0x5A + ptr) & 0xFF
    return [
        ("ACK, regs 0x00", dict(chip=I2cChip())),
        ("ACK, regs 0xFF", dict(chip=I2cChip(regs=regs_ff))),
        ("ACK, streaming bytes", dict(chip=I2cChip(policy=stream))),
        ("ACK + spurious rx irqs (longer data)", dict(chip=I2cChip(), extra="spurious")),
        ("device does NOT ACK (addr NAK)", dict(chip=I2cChip(ack=()))),
        ("NAK on register byte", dict(chip=I2cChip(inject={0: "nak_data"}))),
        ("NAK on read address (2nd START)", dict(chip=I2cChip(inject={1: "nak_addr"}))),
        ("timeout (no answer)", dict(chip=I2cChip(inject={0: "timeout"}))),
        ("arbitration lost / bus error", dict(chip=I2cChip(inject={0: "arb_lost"}))),
        ("bus stuck low (recovery fails)", dict(chip=I2cChip(), extra="stuck")),
        ("HDMI unpowered", dict(chip=I2cChip(), powered=False)),
        ("gate byte 0x81 = 0 (I2C off)", dict(chip=I2cChip(), gate=0)),
        ("ACK, bus='absorb'", dict(chip=I2cChip(), bus="absorb")),
    ]


def emcread():
    if not os.path.exists(EMCREAD_REQ):
        raise FileNotFoundError(
            "emcread request list not found at %r.\n"
            "Supply a file of svc-0x10 Read request hex lines (one per line)\n"
            "and point EMC_EMCREAD_REQUESTS at it. This file is derived input\n"
            "and is not bundled." % EMCREAD_REQ)
    reqs = [bytes.fromhex(l.strip()) for l in open(EMCREAD_REQ) if l.strip()]
    rows = []
    for msg in reqs:
        L, dev, reg = msg[0x14], msg[0x15], msg[0x16]
        for name, kw in emcread_states():
            kw = dict(kw)
            ex = kw.pop("extra", None)

            def extra(e, ex=ex):
                if ex == "spurious":
                    c = SpuriousRx(e.i2c.chip)
                    e.i2c = c
                elif ex == "stuck":
                    e.i2c.stat = 0x2           # ready, bus NOT idle
            e, r = run_one(msg, extra=extra, **kw)
            rows.append(((L, dev, reg), name, r))
    return rows


def print_emcread(rows):
    print("=" * 78)
    print("EMCREAD: the three exact tools/samu-emcread-1400 requests, real dispatcher")
    print("=" * 78)
    bad = []
    for (L, dev, reg), name, r in rows:
        rep = [a for a in r["allocs"] if a[0] == "reply"]
        flag = []
        if r["fault"]: flag.append("FAULT")
        if r["oob"]: flag.append("OOB-WRITE")
        if r["pool5"] or r["pool6"]: flag.append("POOL-INCONSISTENT")
        if r["flash_fn"] or r["spi_writes"]: flag.append("FLASH")
        if r["errlog"]: flag.append("ERRLOG-RECORD")
        if r["masked_yield"]: flag.append("MASKED-YIELD")
        if any("FAULT" in f or "FAIL" in f for f in r["follow"]): flag.append("FOLLOWUP-FAIL")
        print("%02x:%02x L%d | %-38s | reply %s | pool writes %d, oob %d | i2c %s | errlog %s | flash %s | fault %s | follow %s | %s"
              % (dev, reg, L, name, ",".join("%s/%s" % (p, s) for _, p, s in rep) or "-",
                 r["pool_writes"], len(r["oob"]),
                 " ".join(x[0] if len(x) == 1 else "%s%s" % (x[0], "" if x[0] != "r" else "") for x in r["i2c"]) or "-",
                 r["errlog"] or "-", (r["flash_fn"] or "-"), r["fault"] or "-",
                 " ".join(r["follow"]), " ".join(flag) or "clean"))
        if flag:
            bad.append(((dev, reg, L), name, flag, r))
    return bad


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what in ("emcread", "all"):
        try:
            print_emcread(emcread())
        except FileNotFoundError as x:
            print("skipping emcread: %s" % x)


def errlog_flush(code=0x87000025, chip=None):
    """Drive the error-log TASK's real record+flush (vtable 0x146734 +8 =
    0x12073c, ctx 0x150d44) after a run that raised `code`, down to the
    serial-flash controller model. Returns (spi write ops, changed NOR ranges)."""
    e = Emc2(chip=chip)
    rec = 0x24a000
    e.wr(rec, bytes(0x18))
    e.w32(rec, 0xC0000000 | code)
    e.call(0x12073c, r0=0x150d44, r1=rec, tag="errlog_task")
    return e, e.spi.writes(), e.spi.changed_ranges()


def hdmi_read_msg(subs, abstract=0):
    """An svc 0x10 msg 0 Read request built like the kernel's scripts:
    subs = [(type, num, (L, dev, reg)), ...] (type 1 = one entry repeated)."""
    body = bytearray()
    for t, num, (L, dev, reg) in subs:
        sc = bytes([1, 7, t, num, L, dev, reg])
        body += sc
    m = bytearray(0x10) + body
    ln = max(0x20, len(m))
    m += bytes(ln - len(m))
    m[1] = 0x10
    m[8:10] = struct.pack("<H", ln)
    m[0xC] = abstract
    m[0xD:0xF] = struct.pack("<H", ln - 0xC)
    m[0xF] = len(subs)
    return bytes(m)


L0_WRAP = [(1, 255, (0, 0x70, 0x43)), (1, 1, (0, 0x70, 0x43))]


def overflow_run(subs=L0_WRAP, chip=None, bus="fault", interleave=None, follow=True):
    e = Emc2(bus=bus, chip=chip)
    if interleave:
        e.interleave.append(interleave)
    out = {"fault": None}
    try:
        e.deliver(e.icc_msg(hdmi_read_msg(subs)))
    except (Fault, Hang) as x:
        out["fault"] = "dispatch: %s" % x
    out["allocs"] = [(k, hex(p), hex(s)) for k, p, s in e.allocs]
    out["nb"] = (e.u32(0x15F628), e.u32(0x15F62C))
    out["errlog"] = [hex(c) for c in e.errlog]
    out["spi"] = e.spi.writes()
    out["flash_fn"] = [c[0] for c in e.flash_calls]
    out["sends"] = len(e.sends)
    out["yields"] = sum(1 for x in e.events if x[0] == "yield")
    out["intr"] = [x for x in e.events if x[0].startswith("intruder")]
    out["absorbed"] = e.absorbed[:4]
    if follow and out["fault"] is None:
        out["follow"] = followup(e)
        out["absorbed"] = e.absorbed[:4]
    return e, out


def at_yield(k):
    st = {"n": -1}
    def when(e, kind, pc):
        st["n"] += 1
        return st["n"] == k
    return when


def interleave_sweep(sizes=(0x20, 0x30, 0x110), step=8, subs=L0_WRAP, chip=None, action="cycle"):
    rows = []
    for size in sizes:
        for k in range(0, 512, step):
            il = Interleave(at_yield(k), (action, size))
            e, o = overflow_run(subs=subs, chip=chip, interleave=il, follow=True)
            intr = o["intr"]
            ia = [x for x in intr if x[0] == "intruder_alloc"]
            cls = ("FAULT" if o["fault"] else
                   "FLASH" if (o["spi"] or o["flash_fn"]) else
                   "ERRLOG" if o["errlog"] else "ran")
            fol = o.get("follow", [])
            rows.append((size, k, cls, o["fault"], ia, fol))
    return rows


def wdt_drive(action, obj=0x151764):
    """Drive the REAL SoceapWdt cyclic handler 0x120318 into a timeout with
    `action` (0..5), errlog object installed as init does ([0x15a2b4] =
    0x150d68), then run the error-log task's real record+flush. Returns the
    events: ERRLOG notifications, flash-function calls, SPI writes."""
    e = Emc2()
    e.w8(obj + 1, 3); e.w8(obj + 2, action); e.w8(obj + 3, 4)
    e.w32(0x15a2b4, 0x150d68)
    out = {"fault": None}
    try:
        e.call(0x120318, r0=obj, tag="wdt")
    except (Fault, Hang) as x:
        out["fault"] = str(x)
    out["errlog"] = [hex(c) for c in e.errlog]
    out["flash_fns"] = sorted(set(c[0] for c in e.flash_calls))
    out["spi"] = [(o[0], hex(o[1])) for o in e.spi.writes()]
    out["events"] = [x for x in e.events if x[0] not in ("yield", "scs_write")][:8]
    return e, out
