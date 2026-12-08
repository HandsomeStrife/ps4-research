"""emc2: the second-pass, higher-fidelity harness for the EMC IPL firmware.

emc.py (the first pass, "v1") is kept unchanged so its results stay
reproducible. This module subclasses it and moves every boundary between real
and replicated code as far down as the firmware allows:

  v1 stand-in                          v2 (this file)
  -----------------------------------  ---------------------------------------
  I2C driver 0x126a1c replaced by a    the REAL wrapper 0x126a1c, the REAL
  byte-level chip model                mid-layer 0x138548 and the REAL
                                       controller driver 0x10a26a..0x10a68c run;
                                       the harness models the controller's
                                       REGISTERS (0x5F241080..0x5F24109C) and
                                       delivers its interrupt into the REAL ISR
                                       0x10a35e. Error/power/gate callbacks are
                                       registered as HDMI init does.
  gate byte = a parameter              the REAL gate callback 0x105df0 reads NVS
                                       0x81 through the REAL Storage_read from the
                                       NVS RAM cache (SPM 0x5F004000), which is
                                       loaded from the NOR image you supply
                                       (EMC_NOR_PATH).
  allocator called directly on         pools created by the REAL cre_mpl 0x111618
  hand-placed control blocks           from the REAL table (.data 0x1511E4); the
                                       REAL wrapper 0x128448/0x128482 (with its
                                       mpl-table semaphore) and get/rel_mpl run.
  reply builder 0x1036ca replicated    the REAL dispatcher 0x103418 runs: message
                                       copy into pool 5, checksum, service lookup,
                                       the REAL svc 0x10 handler, the REAL reply
                                       builder, error replies, message and reply
                                       release. Only the transport send 0x126bae
                                       is recorded instead of run.
  lock / PRIMASK helpers: no-ops       stateful: PRIMASK, semaphores (count +
                                       holder), event flags, a tick; every
                                       blocking point is a recorded YIELD point.
  one thread                           an interleaving model: at chosen yield or
                                       preemption points another task's REAL
                                       allocation/release runs (context switch by
                                       register save/restore), see Interleave.
  unmapped access = fault              bus model is a parameter: 'fault' (v1) or
                                       'absorb' (unmapped reads return 0 and the
                                       walk continues), plus the chip's real
                                       regions: low SRAM 0x0-0x2800 and SPM.
  wrong fault-vector names (v1)        names from the vector table at 0x100C00.

Still stand-ins (named, and each tested): the RTOS kernel below the uITRON API
(semaphores/flags/delay are modelled at 0x127d2c/0x127900/0x127b98/0x127798/
0x1274b4/0x127524), the IRQ vector dispatch 0x100dc0->0x100ff0 (the I2C ISR is
entered directly with its controller object), the HDMI power read 0x123826
(a named parameter), the ICC transport send 0x126bae (recorded), and the
error-log TASK (0x128ae8 runs real up to its hook; the hook's ring push and the
asynchronous flush are recorded as an ERRLOG event and, when asked, the real
flush is driven separately, see measure2.py).

Offline only. No console contact, nothing sent. Sony's image stays on this
server; it is read, never written.
"""
import os
import struct

from unicorn import (UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UcError)
from unicorn.arm_const import (
    UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_CPSR,
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
    UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
    UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11,
    UC_ARM_REG_R12,
)

import emc as v1
from itfix import ItTracker, thumb_len
from emc import Emc, Fault, BASE, SENTINEL, STACK_LO, STACK_HI

# ---------------------------------------------------------------------------
# Addresses  [code, this session; see notes/emc-emu.md section 7]
# ---------------------------------------------------------------------------
# vector table at 0x100C00 [code]: 2 NMI 0x100d9e, 3 HardFault 0x100da0,
# 4 MemManage 0x100da2, 5 BusFault 0x100da4, 6 UsageFault 0x100da6,
# 12 DebugMon 0x100daa, 0x100da8/0x100dac unused spins; 11/14 SVC/PendSV
# 0x100ed4; 15 SysTick 0x100dae; every IRQ -> 0x100dc0.  No CCR/SHCSR write
# exists, so MemManage/BusFault/UsageFault are disabled and every fault
# escalates to HardFault (priority -1, 0x100da0, a `b .`).
VECTORS2 = {
    0x100d9e: "NMI", 0x100da0: "HardFault", 0x100da2: "MemManage",
    0x100da4: "BusFault", 0x100da6: "UsageFault", 0x100da8: "spin_100da8",
    0x100daa: "DebugMon", 0x100dac: "spin_100dac",
}

LOWSRAM_LO, LOWSRAM_HI = 0x0, 0x3000          # 0x0-0x2800 SRAM (DMAC map), page-rounded
SPM_LO, SPM_HI = 0x5F000000, 0x5F020000       # scratch pad; holds the NVS RAM cache
NVS_CACHE = 0x5F004000                        # [code 0x148920] cache base, 0xC000
NVS_DESC = 0x148944                           # [code] NVS storage descriptor
# The NOR flash image is NOT bundled. Supply your own via EMC_NOR_PATH; it is
# used (read-only) to seed the NVS RAM cache and the model serial-flash image
# for the v2/NVS/flash paths. When it is absent, those models degrade cleanly
# (the NVS cache stays blank and the flash model starts as all-0xFF). The
# default points at an untracked private/ directory (see .gitignore / README).
DEFAULT_NOR = os.path.join(v1.HERE, "private", "nor.bin")
NOR_DUMP = os.environ.get("EMC_NOR_PATH", DEFAULT_NOR)

I2C_LO = 0x5F241000                           # controller page [code 0x10a26e]
I2C_STAT, I2C_CTL, I2C_DATA, I2C_CMD, I2C_INT = (
    0x5F241080, 0x5F241084, 0x5F241088, 0x5F241090, 0x5F241098)
F_I2C_ISR = 0x10a35e                          # r0 = controller object
I2C_CB_TABLE = 0x15AD30                       # [err, power, gate] [code 0x126a22]
F_I2C_ERRCB, F_I2C_PWRCB, F_I2C_GATECB = 0x105d6d, 0x105dd3, 0x105df1
F_HDMI_PWR_READ = 0x123826                    # b.w 0x137a1c(0x151338, 3, &out)
HDMI_GLOBAL = 0x159a80                        # handle = [[G+4]+8] [code 0x11d9ec]
I2C_VTABLE = 0x148a88                         # [+0x1c] = 0x10a26b read [code]

# uITRON layer [code]
F_WAI_SEM = 0x127d2c          # (id, tmo)  (0x1281ea = wai_sem(id, -1))
F_SIG_SEM = 0x127900          # (id)       (0x1279c6 b -> here)
F_TWAI_FLG = 0x127b98         # (id, ptn, mode, &out, [sp]=tmo) (0x127d04, 0x1281dc)
F_SET_FLG = 0x127798          # (id, bits) (0x1276e0 b.w -> here)
F_CLR_FLG = 0x1274b4          # (id, mask)
F_DLY_TSK = 0x127524          # (ticks)
F_SET_FLG2 = 0x1278e8         # flag set used by the errlog push [code 0x12092c]
F_LOC_CPU = 0x127720          # entered by 0x128ae8 (dispatch lock)
F_UNL_CPU = 0x12818c
CUR_THREAD = 0x1523a4         # _tx_thread_current_ptr

F_CRE_MPL = 0x111618
MPL_TABLE_DESC = 0x15122C     # {sem id, &table 0x1511E4} [data]; [0x15b2c8] -> it
MPL_DESC_PTR = 0x15b2c8
MPL_CB_ARRAY = 0x154930       # uITRON mpl object pointers, id-1 indexed
F_MPL_ALLOC = 0x128448        # (wrapper id, size) -> ptr
F_MPL_FREE = 0x128482         # (wrapper id, ptr)
F_REPLY_ALLOC = 0x10330a      # (size) id 5, 0x7d0 retries with dly_tsk(2)
F_REPLY_FREE = 0x103346       # (ptr)
F_DISPATCH = 0x103418         # (obj, msg)
HCMD_OBJ = 0x146600           # HcmdSys object (Hi dtq [+0], Lo dtq [+4])
F_SEND = 0x126bae             # ICC transport send (recorded)
F_ERR_NOTIFY = 0x128ae8       # (0xfffffffe, code) -> hook [0x15b2cc]

E_TMOUT = 0xFFFFFFCE          # -50


class Hang(Exception):
    """The emulated task would block forever (a wait with no timeout and no
    event that can arrive), or spun past the instruction budget."""
    def __init__(self, why, pc=None):
        self.why, self.pc = why, pc
        super().__init__("%s @pc=0x%x" % (why, pc or 0))


# ---------------------------------------------------------------------------
# The HDMI-side I2C devices, at register level
# ---------------------------------------------------------------------------
class I2cChip:
    """Devices on the EMC's HDMI I2C bus. Register CONTENT is the one thing
    that cannot be known offline (emc-probe-results.md A1), so every byte is a
    parameter: regs[dev] is a 256-byte register file read with auto-increment
    from the register pointer the master writes.

      ack       set of 8-bit (write-form) device addresses that ACK
      regs      {dev: bytes(256)}; default fill = `fill`
      inject    {txn_index: kind}, kind in 'nak_addr', 'nak_data', 'timeout',
                'arb_lost', 'stuck_bus'; txn_index counts START conditions.
    """

    def __init__(self, ack=None, fill=0x00, regs=None, inject=None,
                 policy=None):
        self.ack = set(ack if ack is not None else
                       (0x10, 0x1E, 0x60, 0x62, 0x6A, 0x6C, 0x70, 0x72, 0x74,
                        0x76, 0x7A, 0x7C, 0x7E))
        self.fill = fill
        self.regs = dict(regs or {})
        self.inject = dict(inject or {})
        self.policy = policy          # optional f(dev, ptr) -> byte
        self.ptr = {}
        self.log = []                 # ('start', dev, rw) / ('w', b) / ('r', b) / ('stop',) / ('nak', ...)
        self.txn = -1

    def byte(self, dev, ptr):
        if self.policy is not None:
            return self.policy(dev, ptr) & 0xFF
        r = self.regs.get(dev)
        return (r[ptr & 0xFF] if r is not None else self.fill) & 0xFF


class I2cController:
    """Register-level model of the controller at 0x5F241000, written from the
    driver's own use [code 0x10a136..0x10a68c, ISR 0x10a35e]:

      +0x80 STAT   bit0 bus idle, bit1 ready (polled 0x10a27c/0x10a2a2)
      +0x84 CTL    bus-clear control (0x10a3b2)
      +0x88 DATA   tx byte (address or data) / rx byte
      +0x90 CMD    bit0 START, bit1 STOP, bit2 NACK-last (rx), bit9 rx-ACK;
                   bits 17/18/8/10 cleared on error exits (0xfff9faff)
      +0x98 INT    W1C status: bit6 tx/addr ACKed (flag 0x10), bit7 rx byte
                   (0x20), bit12 stop done / bus released (0x40), bit10
                   NAK/error (0x02), bit13 (0x08)  [ISR 0x10a35e]

    The controller executes the operation the driver programmed when the
    driver waits for it (each driver phase writes DATA/CMD then waits once on
    the controller's event flag).  Direction comes from the address byte's
    R/W bit, as on the wire."""

    def __init__(self, chip):
        self.chip = chip
        self.stat = 0x3
        self.data = 0
        self.cmd = 0
        self.int = 0
        self.rx = False
        self.dev = None
        self.armed = False
        self.ops = []

    def mmio_read(self, addr):
        if addr == I2C_STAT:
            return self.stat
        if addr == I2C_DATA:
            return self.data
        if addr == I2C_CMD:
            return self.cmd
        if addr == I2C_INT:
            return self.int
        return 0

    def mmio_write(self, addr, val):
        if addr == I2C_DATA:
            self.data = val & 0xFF
        elif addr == I2C_CMD:
            self.cmd = val
            self.armed = True
        elif addr == I2C_INT:
            self.int &= ~val             # W1C
        elif addr == I2C_CTL:
            pass

    def execute(self):
        """Run the programmed operation; set INT bits. Returns True if an
        interrupt is raised (False = the device never answers: timeout)."""
        if not self.armed:
            return False
        self.armed = False
        c, ch = self.cmd, self.chip
        if c & 1:                                    # START + address
            ch.txn += 1
            inj = ch.inject.get(ch.txn)
            addr = self.data
            dev, rw = addr & 0xFE, addr & 1
            self.ops.append(("start", dev, rw))
            ch.log.append(("start", dev, rw))
            if inj == "timeout":
                return False
            if inj == "arb_lost":
                self.int |= 1 << 12
                return True
            if inj == "nak_addr" or dev not in ch.ack:
                ch.log.append(("nak_addr", dev))
                self.int |= 1 << 10
                return True
            self.dev, self.rx = dev, bool(rw)
            if not rw and ch.ptr.get(("pending", dev)):
                ch.ptr.pop(("pending", dev))
            self._first_w = not rw
            self.int |= 1 << 6
            return True
        inj = ch.inject.get(ch.txn)
        if self.rx:                                  # receiver
            b = ch.byte(self.dev, ch.ptr.get(self.dev, 0))
            ch.ptr[self.dev] = (ch.ptr.get(self.dev, 0) + 1) & 0xFF
            self.data = b
            ch.log.append(("r", b))
            if c & 4:                                # last byte: NACK + STOP
                self.int |= (1 << 12) | (1 << 7)
                ch.log.append(("stop",))
            else:
                self.int |= 1 << 7
            return True
        # transmitter
        if inj == "nak_data":
            ch.log.append(("nak_data", self.dev))
            self.int |= 1 << 10
            return True
        b = self.data
        if self._first_w:                            # first data byte = reg pointer
            ch.ptr[self.dev] = b
            self._first_w = False
        ch.log.append(("w", b))
        if c & 2:                                    # last write + STOP
            self.int |= 1 << 12
            ch.log.append(("stop",))
        else:
            self.int |= 1 << 6
        return True


# ---------------------------------------------------------------------------
SPI_B = 0x5F2C2800            # serial-flash controller [code 0x10d040.., fork A]
SPI_ARB = 0x5F2C3000          # bus arbiter (+0 grant bit0, +0xC request)
SPI_PAGE_LO, SPI_PAGE_HI = 0x5F2C2000, 0x5F2C4000
F_FLASH_SIZE = 0x146358       # size from B+0x50 code (encoding unresolved)


class SpiFlash:
    """Register-level model of the serial-flash controller, decoding every
    'go' write (B+0x08 bit31) into an operation on a model NOR image that
    starts as the supplied NOR image (EMC_NOR_PATH), or all-0xFF when none is
    given. Erase = 0xFF fill of 4 KiB, program = AND."""

    def __init__(self, nor_bytes):
        self.nor = bytearray(nor_bytes) if nor_bytes else bytearray(b"\xff" * 0x2000000)
        self.orig = bytes(self.nor)
        self.regs = {}
        self.fifo = []
        self.ops = []            # (op, addr, length, extra)

    def read(self, addr):
        off = addr - SPI_B
        if addr == SPI_ARB:
            return 1                                    # grant
        if off == 0x40:
            return 0                                    # not busy; status reg = 0 (WIP clear)
        if off == 0x10:
            return 0                                    # FIFO idle
        if off == 0x20:
            return 0xC2                                 # JEDEC: Macronix (the chip's vendor)
        return self.regs.get(addr, 0)

    def write(self, addr, val):
        self.regs[addr] = val
        off = addr - SPI_B
        if off == 0x14:
            self.fifo.append(val & 0xFFFFFFFF)
        elif off == 0x08 and (val & 0x80000000):
            cls = val & 0xFF
            a = self.regs.get(SPI_B + 0, 0)
            if cls == 0x20:
                self.ops.append(("erase4k", a, 0x1000, val))
                a0 = a & ~0xFFF
                self.nor[a0:a0 + 0x1000] = b"\xff" * 0x1000
            elif cls == 0x60:
                self.ops.append(("CHIP_ERASE", 0, len(self.nor), val))
                self.nor[:] = b"\xff" * len(self.nor)
            elif cls == 0x02:
                if ((val >> 16) & 0xFF) == 0xC0:
                    d = struct.pack("<I", self.regs.get(SPI_B + 4, 0))
                    self.ops.append(("program_short", a, 4, val))
                else:
                    n = ((self.regs.get(SPI_B + 0x0C, 0) >> 8) & 0xFF) + 1
                    d = b"".join(struct.pack("<I", w) for w in self.fifo)[:n]
                    self.ops.append(("program", a, n, val))
                for i, b in enumerate(d):
                    if a + i < len(self.nor):
                        self.nor[a + i] &= b
                self.fifo = []
            elif cls == 0x01:
                self.ops.append(("write_status_reg", self.regs.get(SPI_B + 0x30, 0),
                                 self.regs.get(SPI_B + 4, 0), val))
            elif cls == 0x06:
                op = (self.regs.get(SPI_B + 0x2C, 0) >> 8) & 0xFF
                self.ops.append(("cmd", op, 0, val))
            else:
                self.ops.append(("other_0x%02x" % cls, a, 0, val))

    def writes(self):
        return [o for o in self.ops if o[0] in ("erase4k", "CHIP_ERASE", "program",
                                                "program_short", "write_status_reg")]

    def changed_ranges(self):
        out, i, n = [], 0, len(self.nor)
        while i < n:
            if self.nor[i] != self.orig[i]:
                j = i
                while j < n and self.nor[j] != self.orig[j]:
                    j += 1
                out.append((i, j))
                i = j
            else:
                i += 1
        return out


# NOR address regions for the 14.00 flash layout (offsets from static analysis;
# used only to LABEL an address in output, never to read bundled data).
def nor_region(a):
    if 0x1C4000 <= a < 0x1D0000:
        return "NVS (0x1C4000-0x1CFFFF)"
    if 0x1D0000 <= a < 0x200000:
        return "blank above NVS"
    if 0x200000 <= a < 0x2C4000:
        return "SECURE LOADER / boot (brick)"
    return "other"


class Interleave:
    """Another task's action injected at a yield or preemption point.

    `when(e, kind, pc)` -> bool decides; `action` is ('alloc', size) or
    ('free', ptr-or-'last') executed as REAL firmware code (0x10330a /
    0x103346, i.e. exactly what the other Hcmd dispatcher task does for a
    reply) under its own thread pointer. One-shot unless repeat=True."""

    def __init__(self, when, action, repeat=False, tcb=None):
        self.when, self.action, self.repeat = when, action, repeat
        self.tcb = tcb
        self.fired = []


class Emc2(Emc):
    TCB_A = 0x240000             # the victim task (HcmdSysLo)  -- harness area
    TCB_B = 0x240400             # the intruder (HcmdSysHi / another task)
    ISR_RET = 0x1FFF1000
    TASK_RET = 0x1FFF1100
    SENT_PAGE = 0x1FFF0000

    def __init__(self, bus="fault", chip=None, hdmi_powered=True,
                 nor=NOR_DUMP, verbose=False, budget=20_000_000, itfix=True):
        self.bus = bus
        self.i2c = I2cController(chip or I2cChip())
        self.hdmi_powered = hdmi_powered
        self.nor_path = nor
        self.budget = budget
        self.events = []         # ordered event log (kind, details...)
        self.primask = 0
        self.masked_yield = []   # yield attempted with PRIMASK=1 (a finding if any)
        self.sems = {}           # id -> [count, holder]
        self.flags = {}          # id -> bits
        self.tick = 0
        self.ctx_stack = []      # saved contexts (ISR / task switch)
        self.in_isr = False
        self.interleave = []
        self.cur_tcb = self.TCB_A
        self.sends = []
        self.errlog = []
        self.absorbed = []
        self.mmio_unmodelled = []
        self.instr = 0
        self._intruder_active = None
        self.probes = {}
        nb = open(nor, "rb").read() if nor and os.path.exists(nor) else None
        self.spi = SpiFlash(nb)
        self.itfix = itfix
        super().__init__(verbose=verbose)
        self.it = ItTracker(self.uc, thumb_len(self.uc))
        self._fidelity_init()

    # ---------------- memory ----------------
    def _map_memory(self):
        super()._map_memory()
        uc = self.uc
        uc.mem_map(LOWSRAM_LO, LOWSRAM_HI - LOWSRAM_LO)          # low SRAM (content unknown: 0)
        uc.mem_map(SPM_LO, SPM_HI - SPM_LO)                      # SPM incl. NVS cache
        uc.mem_map(I2C_LO, 0x1000)                               # I2C controller page
        uc.mem_map(0xE000E000, 0x1000)                           # Cortex-M SCS (NVIC/SCB): plain, recorded
        uc.hook_add(UC_HOOK_MEM_WRITE, lambda uc, acc, a, sz, v, u: self.events.append(
            ("scs_write", a, v)), begin=0xE000E000, end=0xE000EFFF)
        uc.mem_map(SPI_PAGE_LO, SPI_PAGE_HI - SPI_PAGE_LO)       # flash controller + arbiter
        uc.hook_add(UC_HOOK_MEM_READ, self._on_spi_read, begin=SPI_PAGE_LO, end=SPI_PAGE_HI - 1)
        uc.hook_add(UC_HOOK_MEM_WRITE, self._on_spi_write, begin=SPI_PAGE_LO, end=SPI_PAGE_HI - 1)
        uc.mem_map(self.SENT_PAGE, 0x2000)                       # return sentinels
        uc.mem_write(self.SENT_PAGE, b"\x00\xbf" * 0x1000)       # nops (fetchable)
        uc.mem_map(0x240000, 0x10000)                            # fake TCBs, scratch
        uc.hook_add(UC_HOOK_MEM_READ, self._on_i2c_read, begin=I2C_LO, end=I2C_LO + 0xFFF)
        uc.hook_add(UC_HOOK_MEM_WRITE, self._on_i2c_write, begin=I2C_LO, end=I2C_LO + 0xFFF)

    def _on_i2c_read(self, uc, access, addr, size, value, _u):
        v = self.i2c.mmio_read(addr & ~3)
        uc.mem_write(addr & ~3, struct.pack("<I", v & 0xFFFFFFFF))

    def _on_i2c_write(self, uc, access, addr, size, value, _u):
        self.i2c.mmio_write(addr & ~3, value)

    def _on_spi_read(self, uc, access, addr, size, value, _u):
        v = self.spi.read(addr & ~3)
        uc.mem_write(addr & ~3, struct.pack("<I", v & 0xFFFFFFFF))

    def _on_spi_write(self, uc, access, addr, size, value, _u):
        self.spi.write(addr & ~3, value)
        if (addr & ~3) == SPI_B + 8 and (value & 0x80000000):
            op = self.spi.ops[-1] if self.spi.ops else None
            if op and op[0] not in ("cmd",) and not op[0].startswith("other"):
                self.events.append(("SPI", op[0], op[1], op[2], uc.reg_read(UC_ARM_REG_PC)))

    def _on_unmapped(self, uc, access, addr, size, value, _u):
        pc = uc.reg_read(UC_ARM_REG_PC)
        if self.bus == "absorb":
            page = addr & ~0xFFF
            try:
                uc.mem_map(page, 0x1000)
            except UcError:
                pass
            self.absorbed.append((pc, addr, access))
            self.events.append(("absorbed_access", pc, addr))
            return True                                   # retry: reads 0
        self.fault = Fault("unmapped_access", addr, pc)
        uc.emu_stop()
        return False

    def _load_nvs_cache(self):
        """Fill the NVS RAM cache as the storage loader would, from the
        supplied NOR image, using the descriptor's own partition table [code 0x148944 ->
        .data 0x1513e4: {id, VA, NOR, size, ?, A/B}]."""
        if not self.nor_path or not os.path.exists(self.nor_path):
            return
        nor = open(self.nor_path, "rb").read()
        tab = self.u32(NVS_DESC + 4)
        n = self.u8(NVS_DESC + 8)
        for i in range(n):
            p = self.u32(tab + 4 * i)
            va, noff, size = self.u32(p + 4), self.u32(p + 8), self.u32(p + 0xC)
            if self.u32(p + 0x14) == 1:
                # A/B: bank flag byte at +0x1C; bit7 clear -> bank B (PA_B at
                # +0x18) is the live copy [code 0x12555c, 0x1257f8-0x12580c]
                if not (nor[self.u32(p + 0x1C)] & 0x80):
                    noff = self.u32(p + 0x18)
            self.wr(NVS_CACHE + va, nor[noff:noff + size])

    # ---------------- init done as the firmware does it ----------------
    def _fidelity_init(self):
        # undo v1's write into .data at HDMI_CTX_GLOBAL+4 (it rewired a real
        # global); restore the image's .data value
        self.w32(v1.HDMI_CTX_GLOBAL + 4, self._data_init(v1.HDMI_CTX_GLOBAL + 4))
        self.w32(CUR_THREAD, self.TCB_A)
        self._load_nvs_cache()
        # the pools, created by the REAL cre_mpl from the REAL table, in the
        # order of the init 0x1285ec loop / 0x10215c (ids 1..6)
        self.w32(MPL_DESC_PTR, MPL_TABLE_DESC)           # what 0x128440 stores
        tab = self.u32(MPL_TABLE_DESC + 4)
        sp = STACK_LO + 0x3000
        for i in range(6):
            mid, size, base = (self.u32(tab + 12 * i), self.u32(tab + 12 * i + 4),
                               self.u32(tab + 12 * i + 8))
            self.w32(sp, 0); self.w32(sp + 4, size); self.w32(sp + 8, base)
            rc = self.call(F_CRE_MPL, r0=mid, r1=sp, tag="cre_mpl")
            assert rc == 0, "cre_mpl %d -> 0x%x" % (mid, rc)
        # I2C callbacks, as HDMI init registers them (0x1269e6/f8/0x126a0a)
        self.w32(I2C_CB_TABLE + 0, F_I2C_ERRCB)
        self.w32(I2C_CB_TABLE + 4, F_I2C_PWRCB)
        self.w32(I2C_CB_TABLE + 8, F_I2C_GATECB)
        # the I2C handle chain [[G+4]+8] -> h; [h] = obj{ctrl, vtable, sem}
        # (field offsets [code 0x11d9ec, 0x138548, 0x10a26a]; the objects are
        # built here, not by HDMI init: a named boundary)
        H = 0x248000
        hctx, h, obj, ctrl, st = H, H + 0x40, H + 0x80, H + 0xC0, H + 0x100
        self.w32(HDMI_GLOBAL + 4, hctx)
        self.w32(hctx + 8, h)
        self.w32(h, obj)
        self.w32(obj + 0, ctrl); self.w32(obj + 4, I2C_VTABLE); self.w32(obj + 8, 0x30)
        self.w32(ctrl + 4, 0x31); self.w32(ctrl + 0x20, st)
        self.i2c_ctrl = ctrl
        self.I2C_FLAG = 0x31
        self.stub(F_HDMI_PWR_READ, self._stub_hdmi_power)
        self.allocs = []         # ('reply'|'msg', ptr, size)
        self.frees = []          # (wrapper id, ptr)
        self.probes[0x10331e] = lambda e, a: e.allocs.append(
            ("reply", e.uc.reg_read(UC_ARM_REG_R0), e.uc.reg_read(UC_ARM_REG_R6)))
        self.probes[0x103466] = lambda e, a: e.allocs.append(
            ("msg", e.uc.reg_read(UC_ARM_REG_R0), e.uc.reg_read(UC_ARM_REG_R7)))
        self.probes[0x1208f0] = lambda e, a: (e.errlog.append(e.uc.reg_read(UC_ARM_REG_R1)),
                                              e.events.append(("ERRLOG_PUSH", e.uc.reg_read(UC_ARM_REG_R1))))
        self.probes[F_MPL_FREE] = lambda e, a: e.frees.append(
            (e.uc.reg_read(UC_ARM_REG_R0), e.uc.reg_read(UC_ARM_REG_R1)))
        self.record_writes = True
        self.writes.clear()
        self.events.clear()

    def _data_init(self, va):
        if not (v1.DATA_DST <= va < v1.DATA_DST + v1.DATA_LEN):
            return 0                                     # bss: zero at reset
        off = v1.DATA_SRC - BASE + (va - v1.DATA_DST)
        return struct.unpack_from("<I", self.img, off)[0]

    # ---------------- hooks ----------------
    def _install_hooks(self):
        super()._install_hooks()
        for a in (v1.F_I2C, v1.F_LOCK, v1.F_UNLOCK):     # v1 stand-ins removed
            self._stubs.pop(a, None)
        for a in v1.FLASH_FUNCS:                          # flash path runs REAL now
            self._stubs.pop(a, None)
        self.stub(F_FLASH_SIZE, lambda e: 0x2000000)      # 32 MiB part (encoding unresolved)
        self.stub(v1.F_IC_SAVE, lambda e: e.primask)
        self.stub(v1.F_IC_DISABLE, self._stub_cpsid)
        self.stub(v1.F_IC_RESTORE, self._stub_msr)
        self.stub(F_WAI_SEM, self._stub_wai_sem)
        self.stub(F_SIG_SEM, self._stub_sig_sem)
        self.stub(F_TWAI_FLG, self._stub_twai_flg)
        self.stub(F_SET_FLG, self._stub_set_flg)
        self.stub(F_SET_FLG2, self._stub_set_flg)
        self.stub(F_CLR_FLG, self._stub_clr_flg)
        self.stub(F_DLY_TSK, self._stub_dly_tsk)
        self.stub(F_LOC_CPU, lambda e: 0)
        self.stub(F_UNL_CPU, lambda e: 0)
        self.stub(F_SEND, self._stub_send)
        self.stub(0x103308, lambda e: 0)                 # dispatcher trace print
        self.stub(F_ERR_NOTIFY, self._stub_err_notify)

    def _stub_cpsid(self, e):
        e.primask = 1

    def _stub_msr(self, e):
        e.primask = e.uc.reg_read(UC_ARM_REG_R0) & 1

    def _stub_hdmi_power(self, e):
        out = e.uc.reg_read(UC_ARM_REG_R2)
        e.w8(out, 1 if e.hdmi_powered else 0)
        return 0

    def _stub_send(self, e):
        r0 = e.uc.reg_read(UC_ARM_REG_R0)
        ln = e.u16(r0 + 8)
        e.sends.append(e.rd(r0, min(max(ln, 0x20), 0x7F0)))
        e.events.append(("send", r0, ln))
        return 0

    def _stub_err_notify(self, e):
        code = e.uc.reg_read(UC_ARM_REG_R1)
        e.errlog.append(code)
        e.events.append(("ERRLOG_NOTIFY", code, e.uc.reg_read(UC_ARM_REG_LR)))
        return 0

    def _yield(self, kind):
        pc = self.uc.reg_read(UC_ARM_REG_LR)
        self.events.append(("yield", kind, pc, self.tick))
        if self.primask:
            self.masked_yield.append((kind, pc))
        return self._maybe_interleave(kind, pc)

    def _stub_wai_sem(self, e):
        sid = e.uc.reg_read(UC_ARM_REG_R0)
        s = e.sems.setdefault(sid, [1, None])
        if s[0] > 0:
            s[0] -= 1
            s[1] = e.cur_tcb
            return 0
        if e._intruder_active is not None:
            # the intruder blocks on a semaphore the victim holds: it runs
            # when the victim releases it (priority: the intruder is higher)
            raise _IntruderBlocked(sid)
        raise Hang("wai_sem(%d) held by 0x%x" % (sid, s[1] or 0),
                   e.uc.reg_read(UC_ARM_REG_LR))

    def _stub_sig_sem(self, e):
        sid = e.uc.reg_read(UC_ARM_REG_R0)
        s = e.sems.setdefault(sid, [1, None])
        s[0] += 1
        s[1] = None
        e._deferred_after_sig = sid
        return 0

    def _stub_set_flg(self, e):
        fid, bits = e.uc.reg_read(UC_ARM_REG_R0), e.uc.reg_read(UC_ARM_REG_R1)
        e.flags[fid] = e.flags.get(fid, 0) | bits
        return 0

    def _stub_clr_flg(self, e):
        fid, mask = e.uc.reg_read(UC_ARM_REG_R0), e.uc.reg_read(UC_ARM_REG_R1)
        e.flags[fid] = e.flags.get(fid, 0) & mask
        return 0

    def _stub_dly_tsk(self, e):
        e.tick += e.uc.reg_read(UC_ARM_REG_R0)
        e._yield("dly_tsk")
        return 0

    def _stub_twai_flg(self, e):
        uc = e.uc
        fid, ptn, mode, outp = (uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
                                uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3))
        tmo = e.u32(uc.reg_read(UC_ARM_REG_SP))
        cur = e.flags.get(fid, 0)
        hit = (cur & ptn) == ptn if (mode & 1) == 0 and mode != 1 else (cur & ptn)
        if mode == 1:
            hit = cur & ptn
        if not hit and fid == e.I2C_FLAG and e.i2c.armed:
            e._yield("i2c_wait")
            if e.i2c.execute():
                return _DeliverIrq(F_I2C_ISR, e.i2c_ctrl)
        cur = e.flags.get(fid, 0)
        if cur & ptn:
            e.w32(outp, cur)
            return 0
        if tmo == 0xFFFFFFFF:
            raise Hang("wai_flg(%d, 0x%x) forever" % (fid, ptn), uc.reg_read(UC_ARM_REG_LR))
        e.tick += tmo
        e.events.append(("flag_timeout", fid, ptn, tmo))
        return E_TMOUT

    # ---------------- interleaving ----------------
    def _maybe_interleave(self, kind, pc):
        for il in self.interleave:
            if (il.repeat or not il.fired) and il.when(self, kind, pc):
                il.fired.append((kind, pc, self.tick))
                self._pending_switch = il
                return True
        return False

    def _run_intruder(self, il):
        """Context-switch to another task, run its REAL reply allocation or
        release to completion, switch back. Nested emu_start is avoided: the
        harness saves all registers, runs, restores."""
        saved = self._save_ctx()
        prev_tcb = self.cur_tcb
        self.cur_tcb = il.tcb or self.TCB_B
        self.w32(CUR_THREAD, self.cur_tcb)
        prev_pm = self.primask
        self.primask = 0
        self._intruder_active = il
        res = None
        try:
            if il.action[0] == "alloc":
                res = self._call_nested(F_REPLY_ALLOC, il.action[1])
                il.last_ptr = res
                self.events.append(("intruder_alloc", il.action[1], res))
            elif il.action[0] == "cycle":
                # one complete HcmdSysHi request/reply: alloc, then release
                res = self._call_nested(F_REPLY_ALLOC, il.action[1])
                self.events.append(("intruder_alloc", il.action[1], res))
                if res:
                    r2 = self._call_nested(F_REPLY_FREE, res)
                    self.events.append(("intruder_free", res, r2))
            elif il.action[0] == "free":
                p = il.action[1]
                res = self._call_nested(F_REPLY_FREE, p)
                self.events.append(("intruder_free", p, res))
        except _IntruderBlocked as b:
            self.events.append(("intruder_blocked_on_sem", b.sid))
        finally:
            self._intruder_active = None
            self.primask = prev_pm
            self.cur_tcb = prev_tcb
            self.w32(CUR_THREAD, prev_tcb)
            self._restore_ctx(saved)
        return res

    REGS = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
            UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
            UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11,
            UC_ARM_REG_R12, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
            UC_ARM_REG_CPSR)

    def _save_ctx(self):
        return [self.uc.reg_read(r) for r in self.REGS]

    def _restore_ctx(self, vals):
        for r, v in zip(self.REGS, vals):
            self.uc.reg_write(r, v)

    # ---------------- the code hook ----------------
    def _on_code(self, uc, addr, size, _u):
        if self.itfix and self.it.on_code(addr, size):
            return
        self.instr += 1
        if self.instr > self.budget:
            self.fault = Hang("instruction budget", addr)
            uc.emu_stop()
            return
        if addr in VECTORS2:
            self.fault = Fault("vector:" + VECTORS2[addr], addr, addr)
            uc.emu_stop()
            return
        if not (uc.reg_read(UC_ARM_REG_CPSR) & 0x20):
            # Cortex-M has no ARM state: a BX/BLX/POP to an even address is an
            # INVSTATE UsageFault -> HardFault. Unicorn would decode ARM code.
            self.fault = Fault("invstate(ARM-mode branch)->HardFault", addr, addr)
            uc.emu_stop()
            return
        if addr == self.ISR_RET:
            self._restore_ctx(self.ctx_stack.pop())
            self.in_isr = False
            return
        if self._stop_at is not None and addr == self._stop_at:
            uc.emu_stop()
            return
        pr = self.probes.get(addr)
        if pr is not None:
            pr(self, addr)
        if addr in v1.FLASH_FUNCS and self._intruder_active is None:
            self.flash_calls.append((v1.FLASH_FUNCS[addr], addr,
                                     uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
                                     uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3), 0))
            self.events.append(("FLASH_FN", v1.FLASH_FUNCS[addr], uc.reg_read(UC_ARM_REG_LR)))
        fn = self._stubs.get(addr)
        if fn is None:
            if self._preempt is not None and not self.primask and not self.in_isr \
                    and self._intruder_active is None:
                self._preempt(self, addr)
            return
        self._deferred_after_sig = None
        self._pending_switch = None
        try:
            ret = fn(self)
        except _IntruderBlocked:
            raise
        except Hang as h:
            self.fault = h
            uc.emu_stop()
            return
        if isinstance(ret, _DeliverIrq):
            # interrupt entry: save the context (PC stays on this stub so the
            # wait is re-evaluated after the ISR), enter the REAL ISR.
            if self.primask:
                self.masked_yield.append(("irq_while_masked", addr))
            self.ctx_stack.append(self._save_ctx())
            self.in_isr = True
            uc.reg_write(UC_ARM_REG_R0, ret.arg)
            uc.reg_write(UC_ARM_REG_LR, self.ISR_RET | 1)
            uc.reg_write(UC_ARM_REG_SP, uc.reg_read(UC_ARM_REG_SP) - 0x200)
            uc.reg_write(UC_ARM_REG_PC, ret.fn | 1)
            il = self._pending_switch
            if il is not None:            # the other task runs while this one is blocked
                self._pending_switch = None
                self._switch_to(il)
            return
        lr = uc.reg_read(UC_ARM_REG_LR)
        if ret is not None:
            uc.reg_write(UC_ARM_REG_R0, ret & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, lr | 1)
        il = self._pending_switch
        if il is not None:
            self._pending_switch = None
            self._switch_to(il)

    def _switch_to(self, il):
        # perform the intruder inline: the victim's context (already pointing
        # at its return address) is saved and restored around a nested run.
        self._queued.append(il)
        self.uc.emu_stop()

    # nested execution support: emu_stop + resume loop in call()
    _stop_at = None
    _preempt = None
    _pending_switch = None
    _deferred_after_sig = None

    def call(self, addr, r0=0, r1=0, r2=0, r3=0, stack=(), tag=None,
             count=None):
        if tag:
            self.tag = tag
        uc = self.uc
        self.fault = None
        self._queued = []
        sp = v1.STACK_TOP - 0x8000 * len(getattr(self, "_depth", []))
        for i, v in enumerate(stack):
            self.w32(sp + 4 * i, v)
        uc.reg_write(UC_ARM_REG_SP, sp)
        uc.reg_write(UC_ARM_REG_LR, SENTINEL | 1)
        for r, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3),
                        (r0, r1, r2, r3)):
            uc.reg_write(r, v & 0xFFFFFFFF)
        start = (addr & ~1) | 1
        while True:
            try:
                uc.emu_start(start, SENTINEL)
            except UcError as ex:
                if self.fault is None:
                    pc = uc.reg_read(UC_ARM_REG_PC)
                    self.fault = Fault("ucerror:%s" % ex, pc, pc)
            if self.fault is not None:
                raise self.fault
            if self._queued:
                il = self._queued.pop(0)
                self._run_intruder(il)
                start = uc.reg_read(UC_ARM_REG_PC) | 1
                continue
            if (uc.reg_read(UC_ARM_REG_PC) & ~1) != SENTINEL:
                start = uc.reg_read(UC_ARM_REG_PC) | 1   # stopped by a hook; resume
                if self.fault is not None:
                    raise self.fault
                continue
            return uc.reg_read(UC_ARM_REG_R0)

    def _call_nested(self, addr, r0=0, r1=0):
        """Run a firmware function to completion from inside a switched-out
        context (used for the intruder). Uses its own stack region."""
        uc = self.uc
        self._depth = getattr(self, "_depth", []) + [1]
        saved_q = self._queued
        try:
            sp = v1.STACK_TOP - 0x8000 * len(self._depth)
            uc.reg_write(UC_ARM_REG_SP, sp)
            uc.reg_write(UC_ARM_REG_LR, self.TASK_RET | 1)
            uc.reg_write(UC_ARM_REG_R0, r0 & 0xFFFFFFFF)
            uc.reg_write(UC_ARM_REG_R1, r1 & 0xFFFFFFFF)
            start = (addr & ~1) | 1
            while True:
                self._queued = []
                try:
                    uc.emu_start(start, self.TASK_RET)
                except UcError as ex:
                    if self.fault is None:
                        pc = uc.reg_read(UC_ARM_REG_PC)
                        self.fault = Fault("ucerror:%s" % ex, pc, pc)
                if self.fault is not None:
                    f = self.fault
                    raise f
                if (uc.reg_read(UC_ARM_REG_PC) & ~1) != self.TASK_RET:
                    start = uc.reg_read(UC_ARM_REG_PC) | 1
                    continue
                return uc.reg_read(UC_ARM_REG_R0)
        finally:
            self._depth.pop()
            self._queued = saved_q

    # ---------------- convenience: the real paths ----------------
    def mpl_cb(self, mpl_id):
        """The ThreadX byte-pool CB inside the uITRON mpl object."""
        return self.u32(MPL_CB_ARRAY + 4 * (mpl_id - 1))

    def alloc_reply(self, size, tag="reply_alloc"):
        return self.call(F_REPLY_ALLOC, r0=size, tag=tag)

    def free_reply(self, ptr, tag="reply_free"):
        return self.call(F_REPLY_FREE, r0=ptr, tag=tag)

    def icc_msg(self, body, tid=0x0449):
        """Finish a request exactly as the kernel's icc_send does
        (notes/kernel-icc-commands.md): byte0 = 0x42, tid overwritten, u16
        checksum at +0xA = sum of all len bytes with the field zeroed."""
        m = bytearray(body)
        m[0] = 0x42
        m[6:8] = struct.pack("<H", tid)
        ln = struct.unpack_from("<H", m, 8)[0]
        m[0xA:0xC] = b"\0\0"
        m[0xA:0xC] = struct.pack("<H", sum(m[:ln]) & 0xFFFF)
        return bytes(m[:ln])

    MSG_IN = 0x249000            # the received message as CcomRecv hands it over

    def deliver(self, msg, tag="dispatch"):
        """Run the REAL Hcmd dispatcher 0x103418 on one received message, as
        the HcmdSys task loop does (0x1036c0: r0 = 0x146600, r1 = msg)."""
        self.wr(self.MSG_IN, msg + bytes(0x800 - len(msg)))
        return self.call(F_DISPATCH, r0=HCMD_OBJ, r1=self.MSG_IN, tag=tag)

    def pool_chain(self, mpl_id, limit=64):
        cb = self.mpl_cb(mpl_id)
        start = self.u32(cb + 0x10) if False else None
        base = [0x15CE00, 0x15D600, 0x15DE00, 0x15E600, 0x15EE00, 0x15F600][mpl_id - 1]
        return self.chain(base, 0x800)

    def flash_events(self):
        return list(self.flash_calls)


class _DeliverIrq:
    def __init__(self, fn, arg):
        self.fn, self.arg = fn, arg


class _IntruderBlocked(Exception):
    def __init__(self, sid):
        self.sid = sid
