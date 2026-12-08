"""Tests for reads_next.py (the next plain HDMI Reads).

    python3 -m unittest test_reads_next   (firmware-dependent tests need EMC_IPL_PATH)
"""
import json
import os
import unittest

import emc
import reads_next
from emc2 import I2cChip
from measure2 import run_one

HERE = os.path.dirname(os.path.abspath(__file__))
REGMAP = os.path.join(HERE, "regmap1400.json")

requires_ipl = unittest.skipUnless(emc.ipl_available(), "set EMC_IPL_PATH")
# regmap1400.json is a generated register-activity map; it is not bundled.
requires_regmap = unittest.skipUnless(os.path.exists(REGMAP), "regmap1400.json not present")


class TestReadsNext(unittest.TestCase):
    def test_message_shape_is_emcread_shape(self):
        # the request-byte builder's layout (pure; no firmware), {L,dev,reg} at +0x14
        m = reads_next.req_bytes(5, 0x7A, 0xB0)
        self.assertEqual(m.hex(), "001000000000000020000000040c000101080101057ab0" + "00" * 9)

    @requires_ipl
    def test_every_next_read_clean_when_device_acks(self):
        for L, dev, reg, *_ in reads_next.NEXT:
            e, r = run_one(reads_next.req_bytes(L, dev, reg), chip=I2cChip())
            self.assertEqual(reads_next.judge(r), [], "%02x:%02x L%d" % (dev, reg, L))
            rep = [a for a in r["allocs"] if a[0] == "reply"]
            self.assertEqual(int(rep[0][2], 16), L + 3 + 0x25)

    @requires_ipl
    def test_detector_teeth_nak_gives_error_record(self):
        L, dev, reg = reads_next.NEXT[0][:3]
        e, r = run_one(reads_next.req_bytes(L, dev, reg), chip=I2cChip(ack=()))
        self.assertIn("ERRLOG-RECORD", reads_next.judge(r))

    @requires_regmap
    def test_regmap_this_console_reads_present(self):
        m = json.load(open(REGMAP))
        regs = m["regs"]
        for k in ("7a:b0", "7c:00", "7c:80", "10:40", "60:04", "60:f8", "7a:84"):
            self.assertTrue(any(r["this_console"] for r in regs[k]["reads"]), k)
        # 76:E1 is read only on the Flava path (getDisplayPortEqualizerStatus), not on this console
        self.assertFalse(any(r["this_console"] for r in regs["76:e1"]["reads"]))


if __name__ == "__main__":
    unittest.main()
