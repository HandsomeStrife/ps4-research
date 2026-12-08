"""itfix: a correction for a Unicorn 2.1.4 defect found in this pass.

Defect [test]: when a store inside a Thumb IT block is observed by a
UC_HOOK_MEM_WRITE hook, Unicorn does not advance the IT state for that
instruction. Later instructions in the block run under the wrong condition,
and the instruction after the block's end still runs as if conditional.
Example: the firmware's memclr 0x146124 (ittt hs / stm / stm / subs). With
any write hook on the target, bzero(p, 0x20) clears 47 bytes instead of 32
(test_emc2.TestUnicornItDefect). The first-pass harness emc.py has a global
write hook, so the defect can touch any IT block it executed (see measure2
'v1 under itfix').

Fix: track ITSTATE architecturally. When an IT instruction (0xBFxy, y != 0)
executes, compute the state for each instruction it covers, as ARMv7-M
specifies (state = firstcond:mask; advance = shift IT[4:0] left, zero when
IT[2:0] == 0). At every instruction the code hook compares CPSR's IT bits
(bits 26:25 = IT[1:0], 15:10 = IT[7:2]) with the expected value (0 outside a
block) and, if they differ, writes the expected value and re-dispatches the
same PC so the translation picks it up. A block is left early by any branch:
the plan only applies while execution follows it address by address.
"""
from unicorn.arm_const import UC_ARM_REG_CPSR, UC_ARM_REG_PC


def it_advance(s):
    if s & 0x7 == 0:
        return 0
    return (s & 0xE0) | ((s << 1) & 0x1F)


def cpsr_it(cpsr):
    return ((cpsr >> 25) & 0x3) | (((cpsr >> 10) & 0x3F) << 2)


def cpsr_with_it(cpsr, s):
    cpsr &= ~((0x3 << 25) | (0x3F << 10))
    return cpsr | ((s & 0x3) << 25) | (((s >> 2) & 0x3F) << 10)


class ItTracker:
    def __init__(self, uc, insn_len):
        self.uc = uc
        self.insn_len = insn_len        # f(addr) -> 2 or 4
        self.plan = {}                  # addr -> expected state before executing it
        self.fixes = 0
        self._just_fixed = None

    def on_code(self, addr, size):
        """Call first in the code hook. Returns True if it re-dispatched (the
        caller must return immediately)."""
        uc = self.uc
        if self._just_fixed == addr:
            self._just_fixed = None
            exp = self.plan.get(addr, 0)
        else:
            exp = self.plan.get(addr, 0)
            cpsr = uc.reg_read(UC_ARM_REG_CPSR)
            cur = cpsr_it(cpsr)
            if cur != exp and not (exp != 0 and cur == 0):
                # cur == 0 inside a block is how TCG reports a state it holds
                # internally (not synced); only a NONZERO stale state, or a
                # different nonzero state, is a defect to correct.
                uc.reg_write(UC_ARM_REG_CPSR, cpsr_with_it(cpsr, exp))
                uc.reg_write(UC_ARM_REG_PC, addr | 1)
                self.fixes += 1
                self._just_fixed = addr
                return True
        # leaving the planned block: forget entries at and before addr
        if addr not in self.plan and self.plan:
            self.plan.clear()
        # an IT instruction: plan the block
        hw = int.from_bytes(uc.mem_read(addr, 2), "little")
        if (hw & 0xFF00) == 0xBF00 and (hw & 0xF) != 0:
            s = hw & 0xFF
            a = addr + 2
            plan = {}
            while s:
                plan[a] = s
                a += self.insn_len(a)
                s = it_advance(s)
            self.plan = plan
        return False


def thumb_len(uc):
    def f(a):
        hw = int.from_bytes(uc.mem_read(a, 2), "little")
        return 4 if (hw >> 11) in (0x1D, 0x1E, 0x1F) else 2
    return f
