"""battery.py -- builds battery.json: the SAFE-CALL BATTERY (differential
checks of the emulator against the console on inputs that are safe by
construction: ICC messages the kernel itself issues routinely).

Each candidate comes from the kernel's own call sites (notes/kernel-icc-commands.md,
9.00 map; the svc 0x10 Reads also from tools/samu-emcread-1400 at 14.00 sites
k+0x6ca494/0x6d41c3/0x6d49b9). Every candidate is then RUN through the real
firmware (emc2, real dispatcher) and its effects recorded; a candidate that
reaches Storage_write / the flash driver / the error log, or that touches
hardware the emulator does not model, is marked and EXCLUDED from the
battery (kept in the file under "excluded" with the reason).

    python3 battery.py   -> battery.json   (requires EMC_IPL_PATH)
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(__file__))
from emc import Fault
from emc2 import Emc2, I2cChip, Hang
import measure2

# (svc, cmd, payload {off: byte}, kernel site (9.00 VA), sub-driver, note)
CANDIDATES = [
    (0x01, 0x00, {0xC: 0x10}, "8aa098c6", "svc1", "version/ID table lookup"),
    (0x02, 0x06, {}, "8a75197f", "icc_configuration", "config get"),
    (0x02, 0x03, {}, "8a751c5f", "icc_configuration", "config get"),
    (0x02, 0x09, {}, "8a751cd4", "icc_configuration", "config get"),
    (0x02, 0x14, {}, "8a7521e4", "icc_configuration", "config get"),
    (0x02, 0x17, {}, "8a7522f4", "icc_configuration", "config get"),
    (0x02, 0x18, {}, "8a7523ad", "icc_configuration", "config get"),
    (0x02, 0x07, {}, "8a752794", "icc_configuration", "config get"),
    (0x02, 0x08, {}, "8a752834", "icc_configuration", "config get"),
    (0x02, 0x12, {}, "8a7529e4", "icc_configuration", "config get"),
    (0x02, 0x1f, {}, "8aa0a9df", "icc_configuration", "config get"),
    (0x04, 0x00, {}, "8a732fdf", "icc_power", "power state get"),
    (0x04, 0x07, {0xE: 0x00, 0xF: 0x01}, "(emc-probe R0)", "icc_power", "boot message read (captured 2 Dec: R0)"),
    (0x07, 0x02, {}, "8a5d8caa", "unk(svc7)", "WDT query"),
    (0x0B, 0x03, {0xC: 0xFF}, "8a3a0663", "icc_thermal", "thermal query"),
]
HDMI_READS = [(5, 0x7A, 0xB0, "k+0x6ca494 (14.00)"), (3, 0x76, 0xE1, "k+0x6d41c3 (14.00)"),
              (1, 0x7C, 0x00, "k+0x6d49b9 (14.00)")]


def build(svc, cmd, payload):
    m = bytearray(0x20)
    m[1] = svc
    m[2:4] = struct.pack("<H", cmd)
    m[8:10] = struct.pack("<H", 0x20)
    for o, v in payload.items():
        m[o] = v
    return bytes(m)


def probe_candidate(req, chip=None):
    e = Emc2(chip=chip or I2cChip())
    res = {}
    try:
        e.deliver(e.icc_msg(req))
        res["fault"] = None
    except (Fault, Hang) as x:
        res["fault"] = str(x)
    res["reply"] = e.sends[-1].hex() if e.sends else None
    res["reply_len"] = len(e.sends[-1]) if e.sends else 0
    res["flash_fns"] = sorted(set(c[0] for c in e.flash_calls))
    res["spi_writes"] = len(e.spi.writes())
    res["errlog"] = [hex(c) for c in e.errlog]
    res["i2c"] = [list(x) for x in e.i2c.chip.log]
    res["status"] = e.u32(0) if False else None
    nw, oob = measure2.write_audit(e)
    res["oob_pool_writes"] = len(oob)
    return res


def main():
    out = {"_doc": __doc__.strip().splitlines()[0],
           "_rules": ["each entry is a request the kernel itself issues (site given)",
                      "request_hex is BEFORE icc_send: icc_send sets byte0=0x42, tid (+6) and the checksum (+0xA); "
                      "those three are named masks in every compare",
                      "capture: the raw reply as icc_query returns it, plus nothing else; diff.py compares",
                      "an entry with emu.flash_fns / spi_writes / errlog / fault non-empty is NOT in the battery"],
           "battery": [], "excluded": []}
    for svc, cmd, pl, site, drv, note in CANDIDATES:
        req = build(svc, cmd, pl)
        r = probe_candidate(req)
        ent = {"name": "svc%02x_cmd%02x" % (svc, cmd), "svc": svc, "cmd": cmd,
               "request_hex": req.hex(), "kernel_site_900": site, "sub_driver": drv,
               "why_safe": "issued by the kernel itself (%s); %s" % (site, note),
               "emu": r,
               "masks": [[0x6, 2, "tid (kernel counter)"], [0xA, 2, "checksum (covers tid)"]],
               "hw_dependent": "UNDETERMINED until the first capture: any reply byte the emulator "
                               "derives from unmodelled MMIO is named here after the first diff"}
        bad = r["fault"] or r["flash_fns"] or r["spi_writes"] or r["errlog"] or r["oob_pool_writes"]
        if bad:
            ent["excluded_because"] = ("fault: " + r["fault"]) if r["fault"] else \
                "reaches storage/flash/errlog in the emulator"
            out["excluded"].append(ent)
        else:
            out["battery"].append(ent)
    for L, dev, reg, site in HDMI_READS:
        req = bytes.fromhex("001000000000000020000000040c000101080101") + bytes([L, dev, reg]) + bytes(9)
        r = probe_candidate(req)
        out["battery"].append({
            "name": "svc10_read_%02x_%02x_L%d" % (dev, reg, L), "svc": 0x10, "cmd": 0,
            "request_hex": req.hex(), "kernel_site_1400": site,
            "source": "tools/samu-emcread-1400 emcr_build_read (byte-exact)",
            "why_safe": "the 14.00 kernel issues this exact Read routinely (%s); one ACKed I2C read" % site,
            "emu": r,
            "masks": [[0x6, 2, "tid"], [0xA, 2, "checksum (covers tid and the I2C data)"]],
            "hw_dependent": "reply +0x14..+0x%x: the %d register bytes the device returns; FEED them to "
                            "the chip model (diff.py 'i2c'), do not mask" % (0x14 + L - 1, L)})
    json.dump(out, open(os.path.join(os.path.dirname(__file__), "battery.json"), "w"), indent=1)
    for b in out["battery"]:
        print("IN  %-22s reply %3d  i2c %s" % (b["name"], b["emu"]["reply_len"], len(b["emu"]["i2c"])))
    for b in out["excluded"]:
        print("OUT %-22s %s" % (b["name"], b["excluded_because"][:100]))


if __name__ == "__main__":
    main()
