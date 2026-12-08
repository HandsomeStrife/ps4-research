"""diff.py -- differential mode: the emulator against the real console.

Given the exact request the kernel sent and the console's captured raw reply
(plus the I2C data bytes the chip returned, which the reply itself carries for
svc 0x10 Reads), run the REAL firmware in the emulator (emc2.Emc2, the real
dispatcher 0x103418) with the chip model fed those bytes, and compare the
emulated reply with the captured one byte for byte.

Every byte that is allowed to differ is MASKED BY NAME (a Mask lists offset,
length and the reason); a byte that differs and is not masked is a MISMATCH,
i.e. an emulator defect to explain before the emulator is trusted.

    python3 diff.py probe              # replay a saved probe capture (EMC_PROBE_LOG)
    python3 diff.py capture CAP.json   # compare one captured send against the emulator

CAP.json (one per captured send; what the battery tool will bring back):
    {"name": "...", "request_hex": "<the kernel's request, len bytes, as sent:
      byte0 0x42, tid and checksum included>", "reply_hex": "<raw reply>",
     "i2c": {"7a": "<hex bytes the device returned, in order>"},  (optional)
     "masks": [[off, len, "name"], ...]}                           (optional)

Offline only: nothing is sent; the console is never contacted.
"""
import json
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(__file__))
import emc2
from emc2 import Emc2, I2cChip
from emc import HERE

# Optional raw capture log for the `probe` replay (derived input, NOT bundled).
PROBE_LOG = os.environ.get("EMC_PROBE_LOG",
                           os.path.join(HERE, "private", "emc-probe.log"))


class Mask:
    def __init__(self, off, length, name):
        self.off, self.length, self.name = off, length, name


def compare(emu, cap, masks):
    """Byte-for-byte compare; returns (n_compared, mismatches, masked_diffs)."""
    n = max(len(emu), len(cap))
    mism, masked = [], []
    for i in range(n):
        a = emu[i] if i < len(emu) else None
        b = cap[i] if i < len(cap) else None
        m = next((mk for mk in masks if mk.off <= i < mk.off + mk.length), None)
        if a != b:
            (masked if m else mism).append((i, a, b, m.name if m else None))
    return n, mism, masked


def chip_from_reply(i2c):
    """A chip model that returns, per device, exactly the bytes the console's
    reply carried (in read order)."""
    streams = {int(k, 16): list(bytes.fromhex(v)) for k, v in (i2c or {}).items()}

    def pol(dev, ptr):
        s = streams.get(dev)
        return s.pop(0) if s else 0
    return I2cChip(policy=pol)


def run_capture(cap, setup=None):
    req = bytes.fromhex(cap["request_hex"])
    e = Emc2(chip=chip_from_reply(cap.get("i2c")))
    if setup:
        setup(e)
    e.deliver(req)
    emu = e.sends[-1] if e.sends else b""
    capb = bytes.fromhex(cap["reply_hex"])
    emu = emu[:len(capb)] if len(emu) >= len(capb) else emu
    masks = [Mask(*m) for m in cap.get("masks", [])]
    return e, emu, capb, masks


# ---------------------------------------------------------------------------
# a saved probe capture (EMC_PROBE_LOG): svc 4 R0/P1/P2/P3
# ---------------------------------------------------------------------------
def parse_probe_log(path=PROBE_LOG):
    """{label: (srv, msg, req_len, reply_bytes)} from the probe's log."""
    out, cur, buf = {}, None, []
    for line in open(path):
        m = re.match(r"(R0|P1|P2|P3) .*srv=0x(\w+) msg=(\d+) req_len=0x(\w+) .*reply_len=0x(\w+)", line)
        if m:
            if cur:
                out[cur[0]] = cur[1:] + (bytes(buf),)
            cur, buf = (m.group(1), int(m.group(2), 16), int(m.group(3)),
                        int(m.group(4), 16), int(m.group(5), 16)), []
            continue
        if cur and re.match(r"^\s+([0-9a-f]{2} )+", line):
            buf += [int(x, 16) for x in line.split()]
    if cur:
        out[cur[0]] = cur[1:] + (bytes(buf),)
    return out


def probe_request(e, label, tid):
    """The exact request tools/emc-probe built (source/probe_seq.h
    probe_build_bootmsg_get/_set), finished as icc_send does."""
    req = bytearray(0x20)
    req[1] = 4
    if label in ("R0", "P2"):
        req[2:4] = struct.pack("<H", 7)
        req[8:10] = struct.pack("<H", 0x20)
        req[0xC:0xE] = struct.pack("<H", 0)
        req[0xE:0x10] = struct.pack("<H", 0x100)
    elif label == "P1":
        req[2:4] = struct.pack("<H", 6)
        req[8:10] = struct.pack("<H", 0x20)
        req[0xE:0x10] = struct.pack("<H", 0x100)
    return e.icc_msg(bytes(req), tid=tid)


# history of mpl 5 before P1 (emc-probe-results.md s3; reproduced by the real
# allocator in v1 [2b]): request sizes 0x20, 0x14, 0x64, 0x64, the last three
# released. Their CONTENT is the stale part of the leak.
HISTORY = (0x20, 0x14, 0x64, 0x64)


def seed_pool5(e, stale=None):
    """Bring mpl 5 into the measured pre-P1 state with the REAL wrapper
    (0x128448 id 4 / 0x128482) under the HcmdSys thread pointer. `stale`
    (optional) = {data_ptr: bytes} written into the blocks before release:
    declared INPUT taken from the capture, never compared."""
    ptrs = [e.call(emc2.F_MPL_ALLOC, r0=4, r1=s, tag="history") for s in HISTORY]
    for p, b in (stale or {}).items():
        e.wr(p, b)
    for p in ptrs[1:]:
        e.call(emc2.F_MPL_FREE, r0=4, r1=p, tag="history")
    e.call(emc2.F_MPL_FREE, r0=4, r1=ptrs[0], tag="history")
    return ptrs


def probe_diff(seed_stale):
    cap = parse_probe_log()
    e = Emc2()
    p2 = cap["P2"][4]
    stale = None
    if seed_stale:
        # stale bytes = the capture's bytes INSIDE free blocks (not headers):
        # reply data +0xE..: SPM 0x00.. = EMC 0x15EE18..
        base = 0x15EE18
        data = p2[0xE:0xE + 0x100]
        hdrs = (0x15EE28, 0x15EE44, 0x15EEB0, 0x15EF1C)
        stale = {}
        for lo, hi in ((0x15EE30, 0x15EE44), (0x15EE4C, 0x15EEB0), (0x15EEB8, 0x15EF18)):
            stale[lo] = data[lo - base: hi - base]
    seed_pool5(e, None)
    if stale:
        for p, b in stale.items():
            e.wr(p, b)
    results = []
    for label, tid in (("R0", 0x0449), ("P1", 0x044A), ("P2", 0x044B)):
        srv, msg, req_len, rlen, rep = cap[label]
        req = probe_request(e, label, tid)
        n0 = len(e.sends)
        e.deliver(req)
        emu = e.sends[-1] if len(e.sends) > n0 else b""
        masks = []
        if label == "P2" and not seed_stale:
            # bytes inside FREE blocks = earlier kernel messages' leftovers
            for lo, hi, name in ((0x15EE30, 0x15EE44, "stale data in free block 0x15EE28 (history)"),
                                 (0x15EE4C, 0x15EEB0, "stale kernel HDMI script in free block 0x15EE44 (history)"),
                                 (0x15EEB8, 0x15EF18, "stale data in free block 0x15EEB0 (history)")):
                masks.append(Mask(0xE + lo - 0x15EE18, hi - lo, name))
            masks.append(Mask(0xA, 2, "checksum (covers the masked history bytes)"))
        n, mism, masked = compare(emu[:len(rep)], rep, masks)
        results.append((label, len(rep), len(emu), n, mism, masked, masks))
    return results


def print_probe(results, title):
    print("=" * 78)
    print(title)
    print("=" * 78)
    for label, lrep, lemu, n, mism, masked, masks in results:
        print("%s: captured %d bytes, emulated %d; compared %d; MISMATCH %d; masked-and-different %d"
              % (label, lrep, lemu, n, len(mism), len(masked)))
        for mk in masks:
            print("   mask +0x%03x len 0x%02x  %s" % (mk.off, mk.length, mk.name))
        for i, a, b, _ in mism[:12]:
            print("   MISMATCH +0x%03x emu=%s cap=%s" % (i, "--" if a is None else "%02x" % a,
                                                        "--" if b is None else "%02x" % b))


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "probe"
    if what == "probe" and not os.path.exists(PROBE_LOG):
        print("skipping probe replay: capture log not found at %r.\n"
              "Set EMC_PROBE_LOG to a saved capture to replay it. This file is\n"
              "derived input and is not bundled." % PROBE_LOG)
        sys.exit(0)
    if what == "probe":
        print_probe(probe_diff(False), "emc-probe capture: history bytes MASKED by name")
        print()
        print_probe(probe_diff(True), "emc-probe capture: history bytes SEEDED as input (all else, checksum included, compared)")
    elif what == "capture":
        cap = json.load(open(sys.argv[2]))
        e, emu, capb, masks = run_capture(cap)
        n, mism, masked = compare(emu, capb, masks)
        print("%s: compared %d, MISMATCH %d, masked %d" % (cap.get("name", "?"), n, len(mism), len(masked)))
        for i, a, b, _ in mism:
            print("   MISMATCH +0x%03x emu=%s cap=%s" % (i, a, b))
        sys.exit(1 if mism else 0)
