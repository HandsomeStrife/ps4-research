"""Tests for the emc-emu instrument. These pin the facts the harness measures
against the firmware, the Python model (tools/emc-sim), and the 2-Dec console
probe, and prove the fault/flash detectors have teeth (a clean run must NOT
report a fault, a corrupted pointer MUST).

    python3 -m unittest -v   (from this dir; firmware-dependent tests need EMC_IPL_PATH)

Offline only: no console contact, no payload.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "emc-sim-rehearsal"))

import emc
from emc import (Emc, ChipModel, MPL5_CB, MPL6_CB, MPL5_BASE, MPL6_BASE,
                 POOL_SIZE, FREE, MAGIC, F_ERRLOG_FLUSH, Fault)
import hdmi_read as model

# These tests execute the real firmware image, so they pin facts of one
# specific EMC IPL. Supply it via EMC_IPL_PATH; without it they skip cleanly.
requires_ipl = unittest.skipUnless(
    emc.ipl_available(), "set EMC_IPL_PATH to run firmware-dependent tests")

SUB = 0x15B000


def fresh():
    e = Emc()
    e.create_pool(MPL6_CB, MPL6_BASE, POOL_SIZE)
    return e


def run_overflow_L0(e, dev=0x70, reg=0x43):
    subs = [(1, [(0, dev, reg)] * 255), (1, [(0, dev, reg)])]
    e.reset_acc()
    a = SUB
    addrs = []
    for (t, ents) in subs:
        e.build_subcmd(a, t, ents); addrs.append(a); e.parse_subcmd(a, t); a += 0x400
    size, want = e.reply_size(e.acc_count, e.acc_sum)
    e.wr(0x15B900, bytes(12))
    reply = e.reply_build(MPL6_CB, 0x15B900, size)
    for (t, ents), a in zip(subs, addrs):
        e.exec_subcmd(a, t, reply + 0x11)
    return size, reply


@requires_ipl
class TestFirmwareAllocator(unittest.TestCase):
    def test_pool_create_layout_is_firmware_not_model(self):
        """_tx_byte_pool_create 0x127100: fragments=2, available=size-8, a
        circular ALLOCATED end sentinel. (The Python model used a self-pointing
        FREE sentinel + fragments=1; this test pins the firmware's real shape.)"""
        e = fresh()
        f = e.cb_fields(MPL6_CB)
        self.assertEqual(f["magic"], MAGIC)
        self.assertEqual(f["available"], POOL_SIZE - 8)
        self.assertEqual(f["fragments"], 2)
        self.assertEqual(f["search"], MPL6_BASE)
        ch = e.chain(MPL6_BASE, POOL_SIZE)
        self.assertEqual(ch[0], (MPL6_BASE, MPL6_BASE + POOL_SIZE - 8, FREE))
        sentinel = MPL6_BASE + POOL_SIZE - 8
        self.assertEqual(e.u32(sentinel), MPL6_BASE)            # next wraps to base
        self.assertEqual(e.u32(sentinel + 4), MPL6_CB)          # marker = CB (owned)

    def test_alloc_split_and_neighbour_position(self):
        """A 0x20 request is a 0x28 block; the neighbour header lands at
        reply+0x20 (audit s9's reply+0x18 was an off-by-8)."""
        e = fresh()
        p = e.alloc(MPL6_CB, 0x20)
        self.assertEqual(p, MPL6_BASE + 8)                      # data ptr
        self.assertEqual(e.u32(p - 8 + 4), MPL6_CB)             # reply marker = CB
        self.assertEqual(e.u32(p + 0x20 + 4), FREE)             # neighbour is FREE

    def test_pool5_reproduces_console_probe(self):
        """The real allocator reproduces the 2-Dec probe's pool-5 chain exactly
        (emc-probe-results.md s1/s3)."""
        e = Emc()
        e.create_pool(MPL5_CB, MPL5_BASE, POOL_SIZE)
        ptrs = [e.alloc(MPL5_CB, s) for s in (0x20, 0x14, 0x64, 0x64)]
        for p in ptrs[1:]:
            e.release(p)
        got = [a for a, n, m in e.chain(MPL5_BASE, POOL_SIZE)][:5]
        self.assertEqual(got, [0x15EE00, 0x15EE28, 0x15EE44, 0x15EEB0, 0x15EF1C])


@requires_ipl
class TestHandlerFidelity(unittest.TestCase):
    def _size(self, subs):
        e = fresh()
        e.reset_acc()
        a = SUB
        for (t, ents) in subs:
            e.build_subcmd(a, t, ents); e.parse_subcmd(a, t); a += 0x400
        return e.acc_count, e.acc_sum, e.reply_size(e.acc_count, e.acc_sum)[0]

    def test_reply_size_matches_model(self):
        for subs, flat in [([(1, [(5, 0x7A, 0xB0)])], [5]),
                           ([(1, [(3, 0x76, 0xE1)])], [3]),
                           ([(2, [(5, 0x70, i) for i in range(16)])], [5] * 16)]:
            c, s, sz = self._size(subs)
            mc, ms, msz, _ = model.run_read(flat)
            self.assertEqual((c, s, sz), (mc & 0xFF, ms, msz))

    def test_reply_builder_replication_matches_spec(self):
        """The replicated reply builder reproduces 0x1036ca's effects: a block of
        max(size,0x20) from the REAL allocator, memset to `size`, the 12-byte
        header copied, the 0x4000 response flag set in the u16 at +2, and the u16
        length at +8 = size. [asm 0x1036ca]"""
        e = fresh()
        hdr = bytes(range(0x10, 0x1C))              # distinctive 12-byte header
        e.wr(0x15B900, hdr)
        size = 0x2D
        reply = e.reply_build(MPL6_CB, 0x15B900, size)
        self.assertEqual(e.u32(reply - 8 + 4), MPL6_CB)         # real allocation
        self.assertEqual(e.rd(reply, 2), hdr[0:2])              # header copied
        self.assertEqual(e.u16(reply + 2) & 0x4000, 0x4000)     # response flag
        self.assertEqual(e.u16(reply + 8), size)                # length field
        self.assertEqual(e.rd(reply + 0xC, size - 0xC), b"\x00" * (size - 0xC))

    def test_count_wrap_underallocates(self):
        c, s, sz = self._size([(1, [(0, 0x70, 0x43)] * 255),
                               (1, [(0, 0x70, 0x43)])])
        self.assertEqual(c, 0)              # 256 -> u8 wrap
        self.assertEqual(sz, 0x20)          # count==0 -> 0x20


@requires_ipl
class TestOverflowAndFlash(unittest.TestCase):
    def test_overflow_forged_header_matches_model(self):
        """The execute pass (real code) leaves the exact header the rehearsal
        model predicted for the L=0 form: next=0x43700043, marker=0x00437000."""
        e = fresh()
        size, reply = run_overflow_L0(e)
        self.assertEqual(size, 0x20)
        self.assertEqual(e.u32(reply + 0x20), 0x43700043)
        self.assertEqual(e.u32(reply + 0x24), 0x00437000)
        # the write span is exactly reply+0x11 .. reply+0x112
        span = [a for (tg, pc, a, sz, v) in e.writes
                if tg == "execute" and MPL6_BASE <= a < MPL6_BASE + POOL_SIZE]
        self.assertEqual(min(span), reply + 0x11)
        self.assertEqual(max(span), reply + 0x112)

    def test_next_alloc_faults_and_writes_no_flash(self):
        e = fresh()
        run_overflow_L0(e)
        n_flash_before = len(e.flash_calls)
        with self.assertRaises(Fault):
            e.alloc(MPL6_CB, 0x20, tag="next_alloc")
        self.assertEqual(len(e.flash_calls), n_flash_before)    # no flash on fault

    def test_errlog_flush_reaches_flash(self):
        """The error-log flush 0x1207ee -> 0x126466 (real) DOES call the flash
        driver -- the other side of the asymmetry."""
        e = Emc()
        ctx, desc = 0x15B000, 0x15B200
        e.w32(ctx + 0xC, desc)
        e.w8(desc + 0x10, 2)
        e.w32(desc + 0, 0x15B400)
        e.call(F_ERRLOG_FLUSH, r0=ctx, tag="errlog")
        names = [c[0] for c in e.flash_calls]
        self.assertIn("flash_12560e(begin/erase)", names)
        self.assertEqual(names.count("sector_replay_125cd8"), 2)

    def test_unpowered_disables_trigger(self):
        """HDMI asleep: the handler aborts at entry 0; no overflow."""
        e = Emc()
        e.chip = ChipModel(powered=False)
        e.create_pool(MPL6_CB, MPL6_BASE, POOL_SIZE)
        size, reply = run_overflow_L0(e)
        self.assertEqual(e.u32(reply + 0x20), MPL6_BASE + POOL_SIZE - 8)  # pristine
        self.assertEqual(e.u32(reply + 0x24), FREE)


@requires_ipl
class TestDetectorsHaveTeeth(unittest.TestCase):
    """Per CLAUDE.md: a 'no flash / no fault' result is worthless unless the
    detectors actually fire. Prove both directions."""

    def test_clean_alloc_raises_no_fault(self):
        e = fresh()
        e.alloc(MPL6_CB, 0x40)          # must NOT raise
        self.assertIsNone(e.fault)

    def test_corrupt_pointer_is_detected(self):
        e = fresh()
        e.alloc(MPL6_CB, 0x20)                      # search ptr now at 0x15F628
        sp = e.cb_fields(MPL6_CB)["search"]
        # make the block at the search pointer look ALLOCATED (marker != FREE)
        # with an unmapped `next`: the search walk follows it and derefs it,
        # exactly as the real overflow does.
        e.w32(sp + 4, MPL6_CB)                       # non-FREE marker -> follow next
        e.w32(sp + 0, 0x43700043)                    # unmapped next
        with self.assertRaises(Fault) as cm:
            e.alloc(MPL6_CB, 0x20, tag="probe")
        self.assertEqual(cm.exception.kind, "unmapped_access")

    def test_flash_recorder_fires_when_flash_called(self):
        e = Emc()
        # calling a flash leaf directly must be recorded
        e.call(0x12560e, r0=0x15B200, tag="direct")
        self.assertEqual(len(e.flash_calls), 1)
        self.assertEqual(e.flash_calls[0][0], "flash_12560e(begin/erase)")


if __name__ == "__main__":
    unittest.main()
