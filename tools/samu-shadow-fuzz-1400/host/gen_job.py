#!/usr/bin/env python3
# gen_job.py -- offline generator / reader / validator for the FUZ job format (source/shadow_job.h). It NEVER
# contacts the console and NEVER touches the HDD/registry/flash: it only reads source/shadow_module.h (the
# embedded genuine 14.00 80010009, Sony data that stays on this server) and writes a small job.bin to a path you
# give. Standard library only; safe under `python3 -I`.
#
# Layout (little-endian; EXACT length 0x18 + 8N; mirror of shadow_job.h):
#   0x00 u8[4] magic 'SFUZ' | 0x04 u32 version=1 | 0x08 u32 seed | 0x0C u32 module=0x80010009 |
#   0x10 u32 N(1..8) | 0x14 N*{u32 off; u8 old; u8 mask; u16 reserved=0} | +0 u32 crc32 over all prior bytes.
#
# Usage:
#   gen_job.py gen --seed S [--region R] [--n N] [--out FILE]   deterministic valid job (default FILE in scratch)
#   gen_job.py batch --seed S --count K --outdir DIR            K valid jobs, seeds S..S+K-1
#   gen_job.py validate FILE                                    print ACCEPT/REFUSE(rule) for a job file
#   gen_job.py dump FILE                                        human-readable decode
#   gen_job.py corrupt --rule RULE --seed S [--out FILE]        a job that violates exactly one rule (for review)
# regions: magic | keytype | sig | seg | mixed (default).  No console I/O in any mode.
import argparse, os, re, struct, sys, tempfile, zlib

MAGIC = b"SFUZ"
VERSION = 1
MODULE = 0x80010009
MAX_EDITS = 8
HDR = 0x14
ENTRY = 8
CRC = 4
# allowed offset ranges (inclusive) -- MUST match shadow_job.h JOB_RANGES exactly
RANGES = {
    "magic":   (0x0,    0x3),
    "keytype": (0x8,    0x9),
    "sig":     (0x2C0,  0x3BF),
    "seg":     (0x13C0, 0x43C3),
}
# The console does not read the padding/gaps between the genuine segments. Generate only bytes covered by the
# observed read spans; RANGES above deliberately remain the wider, independently reviewed payload safety envelope.
# OC-20 (seed 0x200) edited the unread gap at 0x2804 and therefore supplied no acceptance evidence.
LIVE_SEG_RANGES = ((0x13C0, 0x2407), (0x33C0, 0x345B), (0x43C0, 0x43C3))
ERR = {0: "OK", 1: "SHORT", 2: "MAGIC", 3: "VERSION", 4: "NRANGE", 5: "LENGTH", 6: "CRC",
       7: "MODULE", 8: "RESERVED", 9: "MASK", 10: "OFFRANGE", 11: "ORDER", 12: "OLDBYTE", 13: "ARGS"}
NAME2CODE = {v: k for k, v in ERR.items()}


def job_len(n):
    return HDR + n * ENTRY + CRC


def load_genuine():
    """Load researcher-supplied genuine bytes, or a private legacy header if present.

    Set PS4_GENUINE_MODULE to a local raw module image. No firmware is bundled.
    """
    supplied = os.environ.get("PS4_GENUINE_MODULE")
    if supplied:
        with open(supplied, "rb") as f:
            return f.read()
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, "..", "source", "shadow_module.h")
    if not os.path.exists(path):
        sys.exit("gen_job: set PS4_GENUINE_MODULE to your own raw genuine module image")
    with open(path, "r") as f:
        text = f.read()
    m = re.search(r"SHADOW_MODULE\[[^\]]*\]\s*=\s*\{(.*?)\};", text, re.DOTALL)
    if not m:
        sys.exit("gen_job: could not find SHADOW_MODULE[] in shadow_module.h")
    body = m.group(1)
    data = bytes(int(tok, 16) for tok in re.findall(r"0x([0-9a-fA-F]{2})", body))
    msrc = re.search(r"SHADOW_SRC_LEN\s+0x([0-9a-fA-F]+)", text)
    if msrc and len(data) != int(msrc.group(1), 16):
        sys.exit("gen_job: SHADOW_MODULE has %d bytes but SHADOW_SRC_LEN is 0x%s" % (len(data), msrc.group(1)))
    return data


def allowed_offsets(region):
    if region == "seg":
        regs = LIVE_SEG_RANGES
    elif region == "mixed":
        regs = [RANGES["magic"], RANGES["keytype"], RANGES["sig"], *LIVE_SEG_RANGES]
    else:
        regs = [RANGES[region]]
    offs = []
    for lo, hi in regs:
        offs.extend(range(lo, hi + 1))
    return sorted(set(offs))


# -------- a Python RNG that does NOT depend on random module internals, so the output is identical across
# -------- Python versions: SplitMix64 seeded by the job seed. Deterministic and documented in the build note.
class SM64:
    def __init__(self, seed):
        self.s = seed & 0xFFFFFFFFFFFFFFFF

    def next(self):
        self.s = (self.s + 0x9E3779B97F4A7C15) & 0xFFFFFFFFFFFFFFFF
        z = self.s
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & 0xFFFFFFFFFFFFFFFF
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & 0xFFFFFFFFFFFFFFFF
        return (z ^ (z >> 31)) & 0xFFFFFFFFFFFFFFFF

    def below(self, n):
        return self.next() % n


def build(seed, region="mixed", n=None, genuine=None):
    if genuine is None:
        genuine = load_genuine()
    rng = SM64(seed ^ 0xA5A5A5A5)
    pool = allowed_offsets(region)
    if n is None:
        n = 1 + rng.below(MAX_EDITS)          # 1..8
    n = max(1, min(MAX_EDITS, int(n)))
    if n > len(pool):
        n = len(pool)
    # pick N distinct offsets reproducibly, then sort (strictly increasing)
    chosen = set()
    guard = 0
    while len(chosen) < n and guard < 100000:
        chosen.add(pool[rng.below(len(pool))])
        guard += 1
    offs = sorted(chosen)
    entries = []
    for off in offs:
        mask = 1 + rng.below(255)             # 1..255 (never 0)
        entries.append((off, genuine[off], mask, 0))
    return pack(seed, entries)


def pack(seed, entries, *, version=VERSION, module=MODULE, magic=MAGIC, force_n=None, bad_crc=False,
         extra=b"", reserved_override=None):
    """Pack a job. The keyword args let `corrupt` build a job that breaks exactly one rule."""
    n = force_n if force_n is not None else len(entries)
    body = bytearray()
    body += magic
    body += struct.pack("<III", version & 0xFFFFFFFF, seed & 0xFFFFFFFF, module & 0xFFFFFFFF)
    body += struct.pack("<I", n & 0xFFFFFFFF)
    for (off, old, mask, rsvd) in entries:
        if reserved_override is not None:
            rsvd = reserved_override
        body += struct.pack("<IBBH", off & 0xFFFFFFFF, old & 0xFF, mask & 0xFF, rsvd & 0xFFFF)
    crc = zlib.crc32(bytes(body)) & 0xFFFFFFFF
    if bad_crc:
        crc ^= 0x00000001
    body += struct.pack("<I", crc)
    body += extra
    return bytes(body)


def validate(buf, genuine=None):
    """Return (code, detail). Mirrors shadow_job.h job_validate byte-for-byte."""
    if genuine is None:
        genuine = load_genuine()
    if not isinstance(buf, (bytes, bytearray)):
        return 13, "args"
    if len(buf) < job_len(1):
        return 1, "len=%d < min=%d" % (len(buf), job_len(1))
    if buf[0:4] != MAGIC:
        return 2, "magic=%r" % bytes(buf[0:4])
    version, seed, module = struct.unpack_from("<III", buf, 0x04)
    (n,) = struct.unpack_from("<I", buf, 0x10)
    if version != VERSION:
        return 3, "version=%d" % version
    if n < 1 or n > MAX_EDITS:
        return 4, "N=%d" % n
    total = job_len(n)
    crc_pos = HDR + n * ENTRY
    if len(buf) != total:
        return 5, "len=%d expected=%d" % (len(buf), total)
    want = zlib.crc32(bytes(buf[:crc_pos])) & 0xFFFFFFFF
    (got,) = struct.unpack_from("<I", buf, crc_pos)
    if want != got:
        return 6, "crc got=0x%08x want=0x%08x" % (got, want)
    if module != MODULE:
        return 7, "module=0x%08x" % module
    prev = None
    for i in range(n):
        off, old, mask, rsvd = struct.unpack_from("<IBBH", buf, HDR + i * ENTRY)
        if rsvd != 0:
            return 8, "entry %d reserved=0x%x" % (i, rsvd)
        if mask == 0:
            return 9, "entry %d mask=0" % i
        if not any(lo <= off <= hi for lo, hi in RANGES.values()):
            return 10, "entry %d off=0x%x" % (i, off)
        if prev is not None and off <= prev:
            return 11, "entry %d off=0x%x <= prev=0x%x" % (i, off, prev)
        if off >= len(genuine) or genuine[off] != old:
            return 12, "entry %d off=0x%x old=0x%02x genuine=0x%02x" % (
                i, off, old, genuine[off] if off < len(genuine) else -1)
        prev = off
    return 0, "seed=0x%08x crc=0x%08x N=%d" % (seed, got, n)


def decode(buf):
    out = []
    out.append("magic=%r" % bytes(buf[0:4]))
    version, seed, module, n = struct.unpack_from("<IIII", buf, 0x04)
    out.append("version=%d seed=0x%08x module=0x%08x N=%d total=%d" % (version, seed, module, n, len(buf)))
    for i in range(min(n, MAX_EDITS)):
        if HDR + i * ENTRY + ENTRY > len(buf):
            break
        off, old, mask, rsvd = struct.unpack_from("<IBBH", buf, HDR + i * ENTRY)
        out.append("  edit[%d] off=0x%05x old=0x%02x mask=0x%02x -> 0x%02x reserved=0x%x"
                   % (i, off, old, mask, (old ^ mask) & 0xFF, rsvd))
    if len(buf) >= job_len(n):
        (crc,) = struct.unpack_from("<I", buf, HDR + n * ENTRY)
        out.append("crc=0x%08x" % crc)
    return "\n".join(out)


def corrupt(rule, seed, genuine):
    """Return a job that violates EXACTLY the named rule (valid otherwise, CRC recomputed unless rule==CRC)."""
    rule = rule.upper()
    # a clean 1-edit base in the signature region
    off = 0x2C0
    base = [(off, genuine[off], 0x5A, 0)]
    if rule == "MAGIC":
        return pack(seed, base, magic=b"XFUZ")
    if rule == "VERSION":
        return pack(seed, base, version=2)
    if rule == "NRANGE":
        # N=9 (> max 8) with a 1-entry body: length is >= the 32-byte minimum, so SHORT passes and the NRANGE
        # check is actually reached (an N=0 job would be 24 bytes and be caught earlier by SHORT).
        return pack(seed, base, force_n=9)
    if rule == "LENGTH":
        return pack(seed, base, extra=b"\x00")                # one trailing byte past a valid job
    if rule == "CRC":
        return pack(seed, base, bad_crc=True)
    if rule == "MODULE":
        return pack(seed, base, module=0x80010006)            # pup_mgr: must be refused
    if rule == "RESERVED":
        return pack(seed, base, reserved_override=1)
    if rule == "MASK":
        return pack(seed, [(off, genuine[off], 0x00, 0)])     # zero mask
    if rule == "OFFRANGE":
        bad = 0x3C0                                           # just past the signature range (hi 0x3BF)
        return pack(seed, [(bad, genuine[bad], 0x5A, 0)])
    if rule == "ORDER":
        return pack(seed, [(0x2C1, genuine[0x2C1], 0x5A, 0), (0x2C0, genuine[0x2C0], 0x5A, 0)])  # decreasing
    if rule == "DUP":
        return pack(seed, [(0x2C0, genuine[0x2C0], 0x5A, 0), (0x2C0, genuine[0x2C0], 0x11, 0)])  # duplicate
    if rule == "OLDBYTE":
        return pack(seed, [(off, genuine[off] ^ 0xFF, 0x5A, 0)])  # wrong expected_old
    if rule == "SHORT":
        return MAGIC + b"\x01\x00\x00\x00"                    # 8 bytes: far below the minimum
    sys.exit("corrupt: unknown rule %r" % rule)


def default_scratch():
    return os.environ.get("SHADOWFUZZ_SCRATCH", os.path.join(tempfile.gettempdir(), "ps4-shadowfuzz"))


def main(argv):
    ap = argparse.ArgumentParser(description="offline FUZ job generator/validator (no console I/O)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("gen")
    g.add_argument("--seed", type=lambda s: int(s, 0), required=True)
    g.add_argument("--region", choices=list(RANGES.keys()) + ["mixed"], default="mixed")
    g.add_argument("--n", type=int, default=None)
    g.add_argument("--out", default=None)

    b = sub.add_parser("batch")
    b.add_argument("--seed", type=lambda s: int(s, 0), required=True)
    b.add_argument("--count", type=int, required=True)
    b.add_argument("--region", choices=list(RANGES.keys()) + ["mixed"], default="mixed")
    b.add_argument("--outdir", default=None)

    v = sub.add_parser("validate")
    v.add_argument("file")

    d = sub.add_parser("dump")
    d.add_argument("file")

    c = sub.add_parser("corrupt")
    c.add_argument("--rule", required=True)
    c.add_argument("--seed", type=lambda s: int(s, 0), default=0)
    c.add_argument("--out", default=None)

    args = ap.parse_args(argv)
    genuine = load_genuine()

    if args.cmd == "gen":
        buf = build(args.seed, args.region, args.n, genuine)
        out = args.out or os.path.join(default_scratch(), "job-seed-0x%08x.bin" % (args.seed & 0xFFFFFFFF))
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        with open(out, "wb") as f:
            f.write(buf)
        code, detail = validate(buf, genuine)
        print("wrote %s (%d bytes): %s %s" % (out, len(buf), ERR[code], detail))
        return 0 if code == 0 else 1

    if args.cmd == "batch":
        outdir = args.outdir or os.path.join(default_scratch(), "batch")
        os.makedirs(outdir, exist_ok=True)
        ok = 0
        for s in range(args.seed, args.seed + args.count):
            buf = build(s, args.region, None, genuine)
            p = os.path.join(outdir, "job-seed-0x%08x.bin" % (s & 0xFFFFFFFF))
            with open(p, "wb") as f:
                f.write(buf)
            code, _ = validate(buf, genuine)
            ok += 1 if code == 0 else 0
        print("wrote %d jobs to %s (%d valid)" % (args.count, outdir, ok))
        return 0 if ok == args.count else 1

    if args.cmd == "validate":
        with open(args.file, "rb") as f:
            buf = f.read()
        code, detail = validate(buf, genuine)
        print("%s: %s %s" % (args.file, ERR[code], detail))
        return 0 if code == 0 else 1

    if args.cmd == "dump":
        with open(args.file, "rb") as f:
            buf = f.read()
        print(decode(buf))
        code, detail = validate(buf, genuine)
        print("validate: %s %s" % (ERR[code], detail))
        return 0

    if args.cmd == "corrupt":
        buf = corrupt(args.rule, args.seed, genuine)
        out = args.out or os.path.join(default_scratch(), "bad-%s.bin" % args.rule.lower())
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        with open(out, "wb") as f:
            f.write(buf)
        code, detail = validate(buf, genuine)
        print("wrote %s (%d bytes): %s %s" % (out, len(buf), ERR[code], detail))
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
