"""reads_next.py -- the next plain HDMI Reads (svc 0x10 msg 0, one Read
sub-command, count one, num one, small L: exactly the message shape of
tools/samu-emcread-1400 emcr_build_read), each chosen from the 14.00 kernel's
own register activity (regmap1400.json) and each RUN through the real EMC
firmware first, in the 13 chip states of measure2.emcread_states().

    python3 reads_next.py   -> reads-next.json   (requires EMC_IPL_PATH)

Offline only. Nothing here contacts the console or builds anything for it.
A Read passes when, in every ACKing state: no fault, no out-of-block pool
write, both pools consistent, no flash-driver call, no SPI write, no error
record, follow-up allocations clean. The non-ACK states are reported (they
are the chip's own error-log path, the same for every Read) but do not pass
or fail a Read: they describe what a missing device would cost.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import measure2
from measure2 import run_one, emcread_states

HERE = os.path.dirname(os.path.abspath(__file__))

# (L, dev, reg, why, kernel sites (14.00 k+), device evidence, what varies)
NEXT = [
    (2, 0x7C, 0x80,
     "the 14.00 kernel issues this exact Read (isCeaExtension: Read 7C:80 L2); "
     "readEdidRequest reads 7C:80 with L=0x80",
     ["k+0x6d3de0 (isCeaExtension, R 7C:80 L2)", "k+0x6d35d0 (readEdidRequest, R 7C:80 L0x80)"],
     "device 0x7C ACKed on this console in run 33 (7C:00 = 6d) [data]",
     "both bytes: the transmitter's copy of the display's EDID block 1 (display-dependent) [inf]"),
    (1, 0x7A, 0x84,
     "the kernel's scripts read this register as a one-byte poll (Wait type 2/3: the same "
     "0x126a1c call, L=1, as a Read) in 15 scripts, including the boot-time EDID and HDCP "
     "sequences, on this console's chip type",
     ["k+0x6d5016 (boot/resume)", "k+0x6d328c seq 4-6 (stored at boot)", "k+0x6d48c1", "k+0x6d51e5", "k+0x6cd311"],
     "device 0x7A ACKed on this console in run 33 (7A:B0..B4) [data]",
     "the status byte (DDC-master busy/done bits a0/01 per the kernel's masks) [inf]"),
    (8, 0x7A, 0xB8,
     "the EMC itself reads 7A:B8 L8 from the read-slot table the kernel uploads at boot "
     "(Init type 2, slot 0x31); not a kernel Read sub-command",
     ["k+0x6d4ee6 (slot table upload, boot/resume)"],
     "device 0x7A ACKed in run 33 [data]",
     "all 8 bytes: transmitter register content (HDCP block next to the Aksv) [inf]"),
    (5, 0x7A, 0xA0,
     "the EMC itself reads 7A:A0 L5 (read-slot 0x33, uploaded by the kernel at boot)",
     ["k+0x6d4ee6"],
     "device 0x7A ACKed in run 33 [data]",
     "all 5 bytes; with a display that did HDCP, likely the receiver's Bksv (display-dependent) [inf]"),
    (1, 0x10, 0x40,
     "the 14.00 kernel issues this exact Read on THIS console's chip type (isHPD: Flava2 -> "
     "10:40, Flava -> 70:08; the dump's chip-type word k+0x275ded0 = 1)",
     ["k+0x6d4350 (isHPD; callers: controlHDCPforFlava2, ioctl)"],
     "device 0x10 NOT yet measured by us; inferred present because the Flava2 kernel path "
     "writes and polls 0x10 at every boot and mode set and the console has video [inf]",
     "the hot-plug status byte (display-dependent) [inf]"),
    (1, 0x60, 0x04,
     "the 14.00 kernel issues this exact Read on this console's chip type (readDpResetStatus, "
     "inside setInitAdditional, Flava2 only)",
     ["k+0x6d4b46 (readDpResetStatus)"],
     "device 0x60 NOT yet measured by us; inferred present (Flava2 init writes 57 registers "
     "of 0x60/0x6a/0x6c/0x10 at k+0x6cd6da) [inf]",
     "the DP reset status byte [inf]"),
    (2, 0x60, 0xF8,
     "the 14.00 kernel issues this exact Read on this console's chip type (getHdmiDpLinkStatus)",
     ["k+0x6d4c79 (getHdmiDpLinkStatus)", "k+0x6cc5c6 polls 60:F8 (setHdmiBasicVideoConfigFlava2)"],
     "device 0x60 NOT yet measured by us [inf as above]",
     "the DP link status bytes [inf]"),
]


def req_bytes(L, dev, reg):
    m = bytearray(0x20)
    m[1] = 0x10
    m[8] = 0x20
    m[0xC] = 0x04
    m[0xD] = 0x0C
    m[0xF] = 0x01
    m[0x10:0x14] = bytes([0x01, 0x08, 0x01, 0x01])
    m[0x14:0x17] = bytes([L, dev, reg])
    return bytes(m)


def judge(r):
    flag = []
    if r["fault"]: flag.append("FAULT")
    if r["oob"]: flag.append("OOB-WRITE")
    if r["pool5"] or r["pool6"]: flag.append("POOL-INCONSISTENT")
    if r["flash_fn"] or r["spi_writes"]: flag.append("FLASH")
    if r["errlog"]: flag.append("ERRLOG-RECORD")
    if r["masked_yield"]: flag.append("MASKED-YIELD")
    if any("FAULT" in f or "FAIL" in f for f in r["follow"]): flag.append("FOLLOWUP-FAIL")
    return flag


ACK_STATES = ("ACK, regs 0x00", "ACK, regs 0xFF", "ACK, streaming bytes",
              "ACK + spurious rx irqs (longer data)", "ACK, bus='absorb'",
              "HDMI unpowered", "gate byte 0x81 = 0 (I2C off)")


def run_states(msg):
    rows = []
    for name, kw in emcread_states():
        kw = dict(kw)
        ex = kw.pop("extra", None)

        def extra(e, ex=ex):
            if ex == "spurious":
                e.i2c = measure2.SpuriousRx(e.i2c.chip)
            elif ex == "stuck":
                e.i2c.stat = 0x2
        e, r = run_one(msg, extra=extra, **kw)
        rep = [a for a in r["allocs"] if a[0] == "reply"]
        rows.append({"state": name, "flags": judge(r), "reply_alloc": rep,
                     "pool_writes": r["pool_writes"], "oob": [list(map(hex, o)) for o in r["oob"]],
                     "errlog": r["errlog"], "flash_fn": [hex(x) if isinstance(x, int) else x for x in r["flash_fn"]],
                     "spi_writes": len(r["spi_writes"]), "fault": r["fault"],
                     "i2c": [list(x) for x in r["i2c"]], "follow": r["follow"],
                     "reply": r["sends"][-1] if r["sends"] else None})
    return rows


def main():
    out = {"_doc": __doc__.strip().splitlines()[0],
           "_rules": ["same format as battery.json entries; request_hex is BEFORE icc_send "
                      "(icc_send sets byte0=0x42, tid +6, checksum +0xA)",
                      "a builder must check every cited kernel site's signature on the LIVE kernel before sending",
                      "pass = clean in every ACKing state; non-ACK states describe the cost of a missing device",
                      "order = recommended order; stop the series at the first non-zero icc_query return"],
           "reads": [], "failed": []}
    for L, dev, reg, why, sites, dev_ev, hw in NEXT:
        msg = req_bytes(L, dev, reg)
        rows = run_states(msg)
        ack_bad = [(x["state"], x["flags"]) for x in rows if x["state"] in ACK_STATES and x["flags"]]
        nak = [(x["state"], x["flags"]) for x in rows if x["state"] not in ACK_STATES]
        ent = {"name": "svc10_read_%02x_%02x_L%d" % (dev, reg, L), "svc": 0x10, "cmd": 0,
               "request_hex": msg.hex(), "kernel_sites_1400": sites, "why_safe": why,
               "device_evidence": dev_ev,
               "reply_len_expected": hex(L + 3 + 0x25),
               "masks": [[0x6, 2, "tid"], [0xA, 2, "checksum (covers tid and the I2C data)"]],
               "hw_dependent": "reply +0x14..+0x%x: %s; FEED them to the chip model (diff.py 'i2c'), "
                               "do not mask" % (0x14 + L - 1, hw),
               "emu_ack_states": "clean" if not ack_bad else ack_bad,
               "emu_nonack_states": nak,
               "emu": rows}
        (out["reads"] if not ack_bad else out["failed"]).append(ent)
    json.dump(out, open(os.path.join(HERE, "reads-next.json"), "w"), indent=1)
    for e in out["reads"] + out["failed"]:
        print("%-24s reply %s  ACK states: %s" % (e["name"], e["reply_len_expected"],
                                                 "clean" if e["emu_ack_states"] == "clean" else e["emu_ack_states"]))
        for st, fl in e["emu_nonack_states"]:
            print("      %-38s %s" % (st, " ".join(fl) or "clean"))


if __name__ == "__main__":
    main()
