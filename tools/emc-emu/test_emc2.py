"""Tests for the second-pass harness (emc2.py, itfix.py, diff.py, measure2.py).

    python3 -m unittest test_emc2 -v   (firmware-dependent tests need EMC_IPL_PATH/EMC_NOR_PATH)

Offline only: no console contact, no payload.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_MEM_WRITE, UcError
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1

import emc
from emc import Fault, FREE, MAGIC
import emc2
from emc2 import Emc2, I2cChip, Interleave, VECTORS2
import measure2
import diff

IMG = emc.IMG
REQS = [bytes.fromhex(l.strip()) for l in open(measure2.EMCREAD_REQ) if l.strip()] \
    if os.path.exists(measure2.EMCREAD_REQ) else []

# Firmware-dependent tests pin facts of one specific EMC IPL image (and, for the
# NVS/flash paths, one NOR image). Supply them via EMC_IPL_PATH / EMC_NOR_PATH;
# without them these tests skip cleanly. Pure tests (byte-level helpers) run
# regardless.
HAVE_IPL = emc.ipl_available()
HAVE_NOR = bool(emc2.NOR_DUMP) and os.path.exists(emc2.NOR_DUMP)
HAVE_PROBE = os.path.exists(diff.PROBE_LOG)
requires_ipl = unittest.skipUnless(HAVE_IPL, "set EMC_IPL_PATH")
requires_nor = unittest.skipUnless(HAVE_NOR, "set EMC_NOR_PATH")
requires_probe = unittest.skipUnless(HAVE_PROBE, "set EMC_PROBE_LOG")


@requires_ipl
class TestUnicornItDefect(unittest.TestCase):
    def _raw_memclr(self, n, hook):
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        uc.mem_map(0x100000, 0x60000)
        uc.mem_write(0x100C00, open(IMG, "rb").read())
        uc.mem_map(0x200000, 0x40000)
        uc.mem_write(0x15F600, b"\x11" * 0x80)
        if hook:
            uc.hook_add(UC_HOOK_MEM_WRITE, lambda *a: None)
        uc.reg_write(UC_ARM_REG_SP, 0x23FF00)
        uc.reg_write(UC_ARM_REG_LR, 0x1FFF0001)
        uc.reg_write(UC_ARM_REG_R0, 0x15F608)
        uc.reg_write(UC_ARM_REG_R1, n)
        try:
            uc.emu_start(0x1460E1, 0x1FFF0000, count=10000)
        except UcError:
            pass
        return sum(1 for b in uc.mem_read(0x15F608, 0x60) if b == 0)

    def test_defect_exists_in_raw_unicorn(self):
        """Pins the defect: a write hook makes the firmware's memclr clear 47
        bytes for n = 0x20 (without the hook: 32)."""
        self.assertEqual(self._raw_memclr(0x20, hook=False), 0x20)
        self.assertEqual(self._raw_memclr(0x20, hook=True), 47)

    def test_itfix_restores_exact_memclr(self):
        for n in (0x20, 0x21, 0x2B, 0x2D, 0x41, 0x103):
            e = Emc2()
            e.wr(0x15C000, b"\x11" * 0x200)
            e.call(0x1460E0, r0=0x15C008, r1=n)
            self.assertEqual(sum(1 for b in e.rd(0x15C000, 0x200) if b == 0), n)

    def test_without_itfix_harness_is_wrong(self):
        """Teeth: the same harness with the correction disabled is wrong."""
        e = Emc2(itfix=False)
        e.wr(0x15C000, b"\x11" * 0x200)
        e.call(0x1460E0, r0=0x15C008, r1=0x20)
        self.assertNotEqual(sum(1 for b in e.rd(0x15C000, 0x200) if b == 0), 0x20)


@requires_ipl
class TestRealInit(unittest.TestCase):
    def test_pools_created_by_real_cre_mpl(self):
        e = Emc2()
        for i, base in measure2.POOLS.items():
            cb = e.mpl_cb(i)
            self.assertTrue(0x154700 <= cb < 0x154930, hex(cb))
            self.assertEqual(e.u32(cb), MAGIC)
            self.assertEqual(e.u32(base + 4), FREE)
            self.assertEqual(measure2.check_pool(e, i), [])

    @requires_nor
    def test_nvs_cache_loaded_from_nor(self):
        """With a NOR image supplied, the real storage loader fills the NVS RAM
        cache from it (so the gate byte at 0x81 is readable and the cache is
        not blank). The exact byte values depend on the supplied image, so this
        checks the mechanism, not a specific console's value."""
        e = Emc2()
        gate = e.u8(emc2.NVS_CACHE + 0x81)
        self.assertTrue(0 <= gate <= 0xFF)
        cache = e.rd(emc2.NVS_CACHE, 0xC000)
        self.assertTrue(any(cache), "NVS cache is blank: loader did not run")
        # teeth: with no NOR image the cache stays blank
        e0 = Emc2(nor=None)
        self.assertEqual(e0.u8(emc2.NVS_CACHE + 0x81), 0)

    def test_vector_names_from_table(self):
        self.assertEqual(VECTORS2[0x100da0], "HardFault")
        self.assertEqual(VECTORS2[0x100da4], "BusFault")
        self.assertEqual(VECTORS2[0x100d9e], "NMI")


@requires_ipl
@unittest.skipUnless(REQS, "emcread requests not supplied (EMC_EMCREAD_REQUESTS)")
class TestEmcread(unittest.TestCase):
    def test_three_reads_clean_when_acked(self):
        for msg in REQS:
            e, r = measure2.run_one(msg, chip=I2cChip())
            self.assertIsNone(r["fault"])
            self.assertEqual(r["oob"], [])
            self.assertEqual(r["pool6"], [])
            self.assertEqual(r["flash_fn"], [])
            self.assertEqual(r["errlog"], [])
            L = msg[0x14]
            self.assertEqual(len([x for x in r["i2c"] if x[0] == "r"]), L)

    def test_write_audit_has_teeth(self):
        """Without the IT correction the 76:E1 reply's memclr overruns into the
        neighbour header: the audit and the pool check MUST report it."""
        e, r = measure2.run_one(REQS[1], chip=I2cChip(), itfix=False)
        self.assertTrue(r["oob"])
        self.assertTrue(r["pool6"])

    def test_nak_raises_errlog_record_not_flash_in_dispatcher(self):
        e, r = measure2.run_one(REQS[0], chip=I2cChip(ack=()))
        self.assertEqual(r["errlog"], ["0x87000025"])
        self.assertEqual(r["flash_fn"], [])
        self.assertIsNone(r["fault"])

    def test_gate_off_means_no_bus_traffic(self):
        e, r = measure2.run_one(REQS[0], chip=I2cChip(), gate=0)
        self.assertEqual(r["i2c"], [])


@requires_ipl
class TestOverflowV2(unittest.TestCase):
    def test_l0_wrap_real_dispatcher(self):
        e, o = measure2.overflow_run()
        self.assertEqual(o["nb"], (0x43700043, 0x00437000))
        self.assertIsNone(o["fault"])
        self.assertEqual(o["follow"][0], "0x20:ok")
        self.assertIn("FAULT", o["follow"][1])
        self.assertEqual(o["flash_fn"], [])

    def test_l0_wrap_absorb_bus_fails_instead_of_faulting(self):
        e, o = measure2.overflow_run(bus="absorb")
        self.assertEqual(o["follow"][1], "0x40:FAIL")

    def test_interleave_injection_has_teeth(self):
        il = Interleave(measure2.at_yield(0), ("cycle", 0x20))
        e, o = measure2.overflow_run(interleave=il, follow=False)
        self.assertTrue(any(x[0] == "intruder_alloc" for x in o["intr"]))


@requires_ipl
class TestFlashPath(unittest.TestCase):
    def test_errlog_flush_writes_only_nvs(self):
        e, w, ch = measure2.errlog_flush()
        addrs = [o[1] for o in w if o[0] in ("erase4k", "program")]
        self.assertTrue(addrs)
        self.assertTrue(all(0x1C4000 <= a < 0x1D0000 for a in addrs))
        self.assertIn(0x1C5000, addrs)

    def test_out_of_partition_dirty_bits_are_inert(self):
        """[code 0x125d64/0x125dae] the replay writes a dirty sector only if a
        partition overlaps it: bits for 0x1D0000.. / 0x200000.. write nothing."""
        for idx in (0xC, 0x3C, 0x80, 0xFF):
            e = Emc2()
            e.w8(0x15AD10 + (idx >> 3), 1 << (idx & 7))
            e.call(0x126466, r0=0x148944, tag="flush")
            self.assertEqual(e.spi.writes(), [], hex(idx))

    def test_detector_sees_secure_loader_erase(self):
        """Teeth: a corrupted partition entry (partition 2 PA_A -> 0x200000)
        plus its dirty bit is resolved by the real flush to an erase+program
        in the secure-loader region."""
        e = Emc2()
        e.w32(0x148880 + 8, 0x200000)
        idx = (0x200000 - 0x1C4000) >> 12
        e.w8(0x15AD10 + (idx >> 3), 1 << (idx & 7))
        e.call(0x126466, r0=0x148944, tag="flush")
        regions = {emc2.nor_region(o[1]) for o in e.spi.writes() if o[0] == "erase4k"}
        self.assertIn("SECURE LOADER / boot (brick)", regions)


class TestDifferential(unittest.TestCase):
    @requires_ipl
    @requires_probe
    def test_probe_capture_matches_byte_for_byte(self):
        for seeded in (False, True):
            for label, lrep, lemu, n, mism, masked, masks in diff.probe_diff(seeded):
                self.assertEqual(mism, [], "%s seeded=%s" % (label, seeded))
                self.assertEqual(lrep, lemu)

    def test_compare_flags_unmasked_difference(self):
        n, mism, masked = diff.compare(b"\x00\x01\x02", b"\x00\x09\x02", [])
        self.assertEqual(len(mism), 1)
        n, mism, masked = diff.compare(b"\x00\x01\x02", b"\x00\x09\x02", [diff.Mask(1, 1, "x")])
        self.assertEqual((len(mism), len(masked)), (0, 1))


if __name__ == "__main__":
    unittest.main()
