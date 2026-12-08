"""emc-emu: an offline instrument that runs the REAL Belize EMC IPL firmware
image under the Unicorn ARM emulator and measures, for a given input, exactly
what the firmware code does to EMC SRAM and whether any path reaches a flash
write.

This is NOT the Python *model* of tools/emc-sim-rehearsal (which re-implements
the allocator and handler arithmetic in Python). Here the ARM machine code of
the EMC IPL image -- which you supply via the EMC_IPL_PATH environment variable
(see the README) -- is executed instruction-for-instruction; the harness only
supplies memory, stubs the peripherals it cannot emulate (the I2C driver, the
flash driver, debug prints, the RTOS lock), and records every memory write and
every fault.

No firmware image is distributed with this package; you must supply your own,
legally obtained. Nothing here contacts a console, emits an ICC message, or
sends a payload: a "request" is bytes assembled in the emulator's own SRAM and
consumed by the emulated handler. The image is opened read-only and is never
modified.

Sources (all [asm], base 0x100C00, re-derived with capstone against the image):

  reset handler      0x100d40  (.data copy 0x14BF78->0x150900 len 0x1894;
                                bss zero 0x152194/0xA5E8 and 0x15FE00/0x200;
                                init SP 0x160000)
  fault vectors      0x100da0..0x100dac  (NMI/HardFault/MemManage/BusFault/
                                UsageFault/DebugMon : each a `b .` spin)
  _tx_byte_pool_create 0x127100  (r0=cb, r1=name, r2=start, r3=size)
  _tx_byte_allocate    0x141a68  (r0=cb, r1=&out, r2=size, r3=wait)
  _tx_byte_release     0x141bd0  (r0=dataptr) -> _tx_byte_pool_search 0x142c18
  HDMI Read sub-handler 0x11d982 (r0=subcmd, r2=type{1,2}, r3=&acc;
                                stack: [sp]=parseflag, [sp+4]=out)
  reply builder        0x1036ca  (clamp max(size,0x20); memset; 12-byte hdr;
                                flag |0x4000; u16 length) -- REPLICATED here and
                                asserted against the disassembly in test_emc.py
  I2C read wrapper     0x126a1c  (r0=handle, r1=dev, r2=reg, r3=dst, [sp]=L)
  error-log flush      0x1207ee  -> storage update 0x126466
  flash driver         0x12560e, 0x1261bc, 0x125b14, sector replay 0x125cd8
  interrupt control    0x100e1c/0x100e24/0x100e28 (mrs/cpsid/msr PRIMASK)
"""
import os
import struct

from unicorn import (
    Uc, UC_ARCH_ARM, UC_MODE_THUMB,
    UC_HOOK_CODE, UC_HOOK_MEM_WRITE,
    UC_HOOK_MEM_READ_UNMAPPED, UC_HOOK_MEM_WRITE_UNMAPPED,
    UC_HOOK_MEM_FETCH_UNMAPPED, UcError,
)
from unicorn.arm_const import (
    UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_CPSR,
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
)
try:
    from unicorn import UC_CPU_ARM_CORTEX_M7
except Exception:  # older naming
    UC_CPU_ARM_CORTEX_M7 = None

# ---------------------------------------------------------------------------
# Image / memory layout  [asm reset handler 0x100d40]
# ---------------------------------------------------------------------------
# The EMC IPL image is NOT bundled. Supply your own via EMC_IPL_PATH; the
# default points at an untracked private/ directory (see .gitignore / README).
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_IPL = os.path.join(HERE, "private", "emc_ipl.bin")
IMG = os.environ.get("EMC_IPL_PATH", DEFAULT_IPL)


def ipl_available():
    """True if an EMC IPL image is present at the configured path."""
    return bool(IMG) and os.path.exists(IMG)


def _missing_ipl_message():
    return (
        "EMC IPL image not found at %r.\n"
        "This package does not distribute any firmware. Supply your own,\n"
        "legally obtained EMC IPL image (ARM Cortex-M Thumb-2, load base\n"
        "0x100C00) and point EMC_IPL_PATH at it, e.g.:\n"
        "    export EMC_IPL_PATH=/path/to/emc_ipl.bin\n"
        "or place it at the default location %r.\n"
        "See the README for how to obtain and identify the image."
        % (IMG, DEFAULT_IPL)
    )


BASE = 0x100C00                 # load base (audit s1; reset 0x100D41 -> file 0x140)

SRAM_LO, SRAM_HI = 0x100000, 0x160000       # EMC SRAM window
DATA_SRC, DATA_DST, DATA_LEN = 0x14BF78, 0x150900, 0x1894
BSS1, BSS1_LEN = 0x152194, 0xA5E8
BSS2, BSS2_LEN = 0x15FE00, 0x200
INIT_SP = 0x160000

STACK_LO, STACK_HI = 0x200000, 0x240000     # harness stack, away from SRAM
STACK_TOP = STACK_HI - 0x40

SENTINEL = 0x1FFF0000           # a call returns here; emu stops (never executed)

# pool geometry  [asm table 0x1511E4; probe/rehearsal: mpl5=msg, mpl6=reply]
MPL5_BASE = 0x15EE00            # incoming message pool (id 4)
MPL6_BASE = 0x15F600            # Hcmd reply pool (id 5) -- the overflow pool
POOL_SIZE = 0x800
# Control-block addresses: the firmware's live CBs sit in the uITRON object
# array (~0x154930, bss1). We place ours in free bss1 space; the allocator is
# CB-address agnostic (it takes a CB pointer), so this is faithful for the
# allocator core.  [asm 0x1115b0 computes a static CB slot; we bypass only that
# uITRON indirection, not the allocator.]
MPL5_CB = 0x153800
MPL6_CB = 0x153900

# function addresses  [asm, this session]
F_CREATE = 0x127100
F_ALLOC = 0x141a68
F_RELEASE = 0x141bd0
F_SEARCH = 0x142c18
F_READSUB = 0x11d982
F_ERRLOG_FLUSH = 0x1207ee
F_STORAGE_UPDATE = 0x126466
F_I2C = 0x126a1c
F_LOCK = 0x126798
F_UNLOCK = 0x12679e
F_PRINT1 = 0x10d566
F_PRINT2 = 0x10d5a2
F_IC_SAVE = 0x100e1c            # mrs r0, PRIMASK ; bx lr
F_IC_DISABLE = 0x100e22        # cpsid i ; bx lr
F_IC_RESTORE = 0x100e28        # msr PRIMASK, r0 ; bx lr
# flash-driver entry points -- hooked as *recorders* (never performs flash I/O).
# storage_update 0x126466 is deliberately NOT here: it runs as real firmware code
# so that its decision to call the flash driver is measured, not assumed.
FLASH_FUNCS = {
    0x12560e: "flash_12560e(begin/erase)",
    0x1261bc: "flash_1261bc(write)",
    0x125b14: "flash_125b14(erase+program)",
    0x125cd8: "sector_replay_125cd8",
    0x12632c: "Storage_write_12632c",
}

HDMI_CTX_GLOBAL = 0x159a80      # [asm 0x11d9ec] execute pass derefs [[G+4]+8]

FREE = 0xFFFFEEEE               # [asm 0x141cac]
MAGIC = 0x42595445             # "BYTE" [asm 0x141cb0]
HDR = 8

# I2C result codes used by the chip model
E_NOPWR = 0xB4000006           # [asm 0x126a78, emc-probe-results A3]
E_NAK = 0xB4000002             # model code for a NAK (abstract; emc-rehearsal)

# fault-vector names  [asm 0x100da0..]
VECTORS = {
    0x100da0: "NMI", 0x100da2: "HardFault", 0x100da4: "MemManage",
    0x100da6: "BusFault", 0x100da8: "UsageFault", 0x100daa: "DebugMon",
    0x100dac: "vector_0x100dac", 0x100d9e: "main_returned_spin",
}


class Fault(Exception):
    """Execution reached a CPU fault: an unmapped access (= bus fault on the
    real EMC, which vectors to HardFault, a `b .` spin) or a fault vector."""
    def __init__(self, kind, addr, pc=None):
        self.kind, self.addr, self.pc = kind, addr, pc
        super().__init__("%s @ addr=0x%x pc=0x%x" % (kind, addr or 0, pc or 0))


class ChipModel:
    """Model of the HDMI transmitter on the EMC I2C bus. Register byte CONTENT
    is model data, never measured; this is exactly what the emulator cannot
    know (emc-probe-results.md A1: no public register map). Every value is a
    parameter so the sweep (task 4) can drive the whole space.

    policy(dev, reg, L) -> bytes of length L, or None to NAK that address."""

    def __init__(self, gate=True, powered=True, ack=None, policy=None):
        # kernel-proven ACKing addresses [kern, emc-probe-results A1]
        self.ack = set(ack if ack is not None else
                       (0x10, 0x1E, 0x60, 0x62, 0x6A, 0x6C, 0x70,
                        0x72, 0x74, 0x76, 0x7A, 0x7C, 0x7E))
        self.gate = gate
        self.powered = powered
        self.policy = policy
        self.reads = []          # (dev, reg, L)
        self.naks = []           # (dev, reg, L)

    def read(self, dev, reg, L):
        """Return (status, data_or_None). Mirrors the wrapper 0x126a1c."""
        if not self.gate:                       # [asm 0x126a36] bus untouched
            return 0, b""
        if not self.powered:                    # [asm 0x126a3e]
            return E_NOPWR, None
        if dev not in self.ack:                 # NAK -> error callback path
            self.naks.append((dev, reg, L))
            return E_NAK, None
        self.reads.append((dev, reg, L))
        if self.policy is not None:
            data = self.policy(dev, reg, L)
            if data is None:
                self.naks.append((dev, reg, L))
                return E_NAK, None
            return 0, (bytes(data) + b"\x00" * L)[:L]
        return 0, b"\x00" * L                   # default: zero register content


class Emc:
    def __init__(self, verbose=False):
        self.verbose = verbose
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        if UC_CPU_ARM_CORTEX_M7 is not None:
            try:
                self.uc.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
            except Exception:
                pass
        self.writes = []            # (tag, pc, addr, size, value)
        self.tag = "init"
        self.record_writes = True
        self.chip = ChipModel()
        self.flash_calls = []       # (name, pc, r0, r1, r2, r3, stack0)
        self.fault = None
        self._stubs = {}
        self._map_memory()
        self._load_image()
        self._install_hooks()

    # ---- memory -----------------------------------------------------------
    def _map_memory(self):
        self.uc.mem_map(SRAM_LO, SRAM_HI - SRAM_LO)             # EMC SRAM
        self.uc.mem_map(STACK_LO, STACK_HI - STACK_LO)          # harness stack

    def _load_image(self):
        if not ipl_available():
            raise FileNotFoundError(_missing_ipl_message())
        with open(os.path.normpath(IMG), "rb") as fh:
            img = fh.read()
        self.img = img
        self.uc.mem_write(BASE, img)
        # emulate the reset handler's init of RAM (the one part of boot we need):
        #   .data copy  [asm 0x100d68-0x100d82]
        self.uc.mem_write(DATA_DST, img[DATA_SRC - BASE: DATA_SRC - BASE + DATA_LEN])
        #   bss is already zero in a fresh Unicorn mapping (loops 0x100d52/0x100d84)
        # HDMI ctx global chain so the execute pass deref [[G+4]+8] stays mapped
        self.w32(HDMI_CTX_GLOBAL + 4, HDMI_CTX_GLOBAL)

    def u8(self, a): return self.uc.mem_read(a, 1)[0]
    def u16(self, a): return struct.unpack("<H", self.uc.mem_read(a, 2))[0]
    def u32(self, a): return struct.unpack("<I", self.uc.mem_read(a, 4))[0]
    def rd(self, a, n): return bytes(self.uc.mem_read(a, n))

    def w8(self, a, v): self.uc.mem_write(a, bytes([v & 0xFF]))
    def w16(self, a, v): self.uc.mem_write(a, struct.pack("<H", v & 0xFFFF))
    def w32(self, a, v): self.uc.mem_write(a, struct.pack("<I", v & 0xFFFFFFFF))
    def wr(self, a, bs): self.uc.mem_write(a, bytes(bs))

    # ---- hooks ------------------------------------------------------------
    def _install_hooks(self):
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._on_write)
        self.uc.hook_add(UC_HOOK_CODE, self._on_code)
        for ev in (UC_HOOK_MEM_READ_UNMAPPED, UC_HOOK_MEM_WRITE_UNMAPPED,
                   UC_HOOK_MEM_FETCH_UNMAPPED):
            self.uc.hook_add(ev, self._on_unmapped)
        # interrupt-control helpers (mrs/cpsid/msr PRIMASK) -- side-effect-free
        # in a single-threaded run; stubbed so no Cortex-M system-register
        # support is needed. [asm 0x100e1c save, 0x100e22 disable, 0x100e28 restore]
        self.stub(F_IC_SAVE, lambda e: 0)       # returns old PRIMASK (0)
        self.stub(F_IC_DISABLE, lambda e: None)
        self.stub(F_IC_RESTORE, lambda e: None)
        # peripheral / RTOS stubs
        self.stub(F_I2C, self._stub_i2c)
        self.stub(F_LOCK, lambda e: 0)          # lock -> success
        self.stub(F_UNLOCK, lambda e: 0)        # unlock -> success
        self.stub(F_PRINT1, lambda e: 0)        # debug print -> discard
        self.stub(F_PRINT2, lambda e: 0)        # debug print -> discard
        for addr, name in FLASH_FUNCS.items():
            self.stub(addr, self._make_flash_recorder(name))

    def stub(self, addr, fn):
        """Replace the firmware function at `addr` with a Python handler
        fn(emc)->return_value. On entry the handler reads args, returns r0, and
        the harness makes the call return to LR without running the body."""
        self._stubs[addr] = fn

    def _on_code(self, uc, addr, size, _u):
        if addr in VECTORS:
            self.fault = Fault("vector:" + VECTORS[addr], addr, addr)
            uc.emu_stop()
            return
        fn = self._stubs.get(addr)
        if fn is not None:
            ret = fn(self)
            lr = uc.reg_read(UC_ARM_REG_LR)
            if ret is not None:
                uc.reg_write(UC_ARM_REG_R0, ret & 0xFFFFFFFF)
            # return to LR; keep bit0 set so Unicorn stays in Thumb state.
            uc.reg_write(UC_ARM_REG_PC, lr | 1)

    def _on_write(self, uc, access, addr, size, value, _u):
        if self.record_writes:
            self.writes.append((self.tag, uc.reg_read(UC_ARM_REG_PC),
                                addr, size, value & ((1 << (size * 8)) - 1)))

    def _on_unmapped(self, uc, access, addr, size, value, _u):
        # an access outside mapped SRAM/stack == a bus fault on the EMC ->
        # HardFault vector (a `b .` spin). Record and stop.
        self.fault = Fault("unmapped_access", addr, uc.reg_read(UC_ARM_REG_PC))
        uc.emu_stop()
        return False                            # do not retry; abort

    # ---- the I2C peripheral stub (0x126a1c) -------------------------------
    def _stub_i2c(self, e):
        uc = e.uc
        r1 = uc.reg_read(UC_ARM_REG_R1)
        r2 = uc.reg_read(UC_ARM_REG_R2)
        r3 = uc.reg_read(UC_ARM_REG_R3)
        sp = uc.reg_read(UC_ARM_REG_SP)
        L = e.u32(sp) & 0xFF                    # 5th arg on the stack [asm]
        dev, reg, dst = r1 & 0xFF, r2 & 0xFF, r3
        status, data = e.chip.read(dev, reg, L)
        if status == 0 and data:
            e.wr(dst, data[:L])                 # the only bytes the chip writes
        return status

    def _make_flash_recorder(self, name):
        def rec(e):
            uc = e.uc
            sp = uc.reg_read(UC_ARM_REG_SP)
            e.flash_calls.append((
                name, uc.reg_read(UC_ARM_REG_PC),
                uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
                uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3),
                e.u32(sp)))
            return 0                            # report success, perform nothing
        return rec

    # ---- the call API -----------------------------------------------------
    def call(self, addr, r0=0, r1=0, r2=0, r3=0, stack=(), tag=None,
             count=2_000_000):
        """Start the firmware function at `addr` with the given registers and
        stack arguments, and run to its return. Returns r0. Raises Fault if a
        fault vector or an unmapped access is reached."""
        if tag:
            self.tag = tag
        uc = self.uc
        self.fault = None
        sp = STACK_TOP
        for i, v in enumerate(stack):
            self.w32(sp + 4 * i, v)
        uc.reg_write(UC_ARM_REG_SP, sp)
        uc.reg_write(UC_ARM_REG_LR, SENTINEL | 1)
        uc.reg_write(UC_ARM_REG_R0, r0 & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_R1, r1 & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_R2, r2 & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_R3, r3 & 0xFFFFFFFF)
        try:
            uc.emu_start((addr & ~1) | 1, SENTINEL, count=count)
        except UcError as ex:
            if self.fault is None:
                self.fault = Fault("ucerror:%s" % ex,
                                   uc.reg_read(UC_ARM_REG_PC),
                                   uc.reg_read(UC_ARM_REG_PC))
        if self.fault is not None:
            raise self.fault
        return uc.reg_read(UC_ARM_REG_R0)

    # ---- pool helpers (real firmware code) --------------------------------
    def create_pool(self, cb, base, size, tag="create"):
        self.call(F_CREATE, r0=cb, r1=0, r2=base, r3=size, tag=tag)

    def alloc(self, cb, size, tag="alloc"):
        """Real _tx_byte_allocate. Returns the data pointer, or 0 on failure."""
        out = STACK_LO + 0x100          # a scratch word in the stack region
        self.w32(out, 0)
        rc = self.call(F_ALLOC, r0=cb, r1=out, r2=size, r3=0, tag=tag)
        return self.u32(out) if rc == 0 else 0

    def release(self, ptr, tag="release"):
        """Real _tx_byte_release. Returns the TX status (0 == released)."""
        return self.call(F_RELEASE, r0=ptr, tag=tag)

    # ---- pool introspection (read-only; does not run firmware) ------------
    def cb_fields(self, cb):
        return dict(magic=self.u32(cb), available=self.u32(cb + 8),
                    fragments=self.u32(cb + 0xC), search=self.u32(cb + 0x14),
                    stamp=self.u32(cb + 0x20))

    def chain(self, base, size):
        """Follow the inline {next, marker} header chain from a pool base."""
        out, a, hops = [], base, 0
        end = base + size
        while a < end and hops < 64:
            nxt, mk = self.u32(a), self.u32(a + 4)
            out.append((a, nxt, mk))
            if nxt <= a or nxt > end:
                break
            a = nxt
            hops += 1
        return out

    # ---- HDMI svc 0x10 Read passes (real handler code 0x11d982) -----------
    # A "sub-command" is {id=1(Read), size, type(1 single/2 multi), num, entries}
    # Read entry = {L, dev, reg}.  We run the REAL per-sub-command handler for
    # each sub-command, sharing one acc, exactly as the dispatcher loop does.
    ACC = STACK_LO + 0x200              # the shared acc {u8 count, u8 off, u16 sum}

    def build_subcmd(self, addr, type_, entries):
        """Write a Read sub-command at `addr`. For type 1 (single) `entries` is
        a single (L,dev,reg) repeated `num` times via the firmware loop; `num`
        is len(entries). For type 2 (multi) the entries are laid out in order.
        Returns num."""
        num = len(entries)
        assert 0 <= num <= 255
        self.w8(addr + 0, 1)            # id = Read
        self.w8(addr + 2, type_)
        self.w8(addr + 3, num)
        off = addr + 4
        if type_ == 1:                           # single: one entry, repeated
            L, dev, reg = entries[0]
            self.w8(off, L); self.w8(off + 1, dev); self.w8(off + 2, reg)
            body = 4 + 3
        else:                                    # multi: handler steps L+3 [A1]
            total = 0
            for (L, dev, reg) in entries:
                self.w8(off, L); self.w8(off + 1, dev); self.w8(off + 2, reg)
                off += L + 3
                total += L + 3
            body = 4 + total
        self.w8(addr + 1, body & 0xFF)  # sub-command size (incl. 4-byte header)
        return num

    def reset_acc(self):
        self.w32(self.ACC, 0)

    # 0x11d982 arg r2 is the sub-command *opcode* (1 = Read entry); the
    # single(1)/multi(2) selector is the sub-command byte [subcmd+2] (r8).
    # [asm 0x11d99c cmp r2,#1 ; 0x11d9ac cmp r8,#1/#2]
    READ_OPCODE = 1

    def parse_subcmd(self, subaddr, type_, tag="parse"):
        """Run the REAL Read handler in parse mode over one sub-command,
        accumulating count/sum in the shared acc."""
        self.call(F_READSUB, r0=subaddr, r1=0, r2=self.READ_OPCODE, r3=self.ACC,
                  stack=(1, 0), tag=tag)        # [sp]=parseflag=1, [sp+4]=out=0

    def exec_subcmd(self, subaddr, type_, out, tag="execute"):
        """Run the REAL Read handler in execute mode over one sub-command,
        writing into `out` (= reply+0x11)."""
        self.call(F_READSUB, r0=subaddr, r1=0, r2=self.READ_OPCODE, r3=self.ACC,
                  stack=(0, out), tag=tag)      # [sp]=parseflag=0, [sp+4]=out

    @property
    def acc_count(self): return self.u8(self.ACC)

    @property
    def acc_off(self): return self.u8(self.ACC + 1)

    @property
    def acc_sum(self): return self.u16(self.ACC + 2)

    def reply_size(self, count, sum_):
        """The reply-size rule [asm 0x1167fc-0x11680e] + clamp [asm 0x1036d2]."""
        size = 0x20 if (count & 0xFF) == 0 else (sum_ + 0x25) & 0xFFFF
        return size, max(size, 0x20)

    def reply_build(self, cb, msg_hdr_src, size, tag="reply_build"):
        """Replicate reply builder 0x1036ca EXACTLY (asserted vs disassembly in
        test_emc.py): alloc max(size,0x20) with the REAL allocator, then
        memset `size` bytes, copy the 12-byte header, set the 0x4000 response
        flag and the u16 length. Returns the reply data pointer or 0."""
        want = max(size, 0x20)                          # clamp [asm 0x1036d2]
        ptr = self.alloc(cb, want, tag="reply_alloc")
        if ptr == 0:
            return 0
        self.tag = tag
        self.wr(ptr, b"\x00" * size)                    # memset size bytes
        self.wr(ptr, self.rd(msg_hdr_src, 12))          # 12-byte header copy
        self.w16(ptr + 2, self.u16(ptr + 2) & 0x3FFF | 0x4000)   # response flag
        self.w16(ptr + 8, size & 0xFFFF)                # length
        return ptr
