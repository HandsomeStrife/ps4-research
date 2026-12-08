#!/usr/bin/env python3
"""check_env.py -- verify the emc-emu environment before running anything.

Reports the Python version, whether Unicorn (2.x) and Capstone (5.x) import and
at what versions, and whether the firmware inputs are configured. It never
contacts a console or a network, and never opens a firmware image.

    python3 check_env.py

Exit status is 0 when the Python dependencies are satisfied (firmware inputs are
only reported, since the pure tests run without them), 1 otherwise.
"""
import os
import sys

OK, WARN, BAD = "  ok ", " warn", " MISS"


def _ver_tuple(s):
    out = []
    for part in str(s).split(".")[:3]:
        num = "".join(c for c in part if c.isdigit())
        out.append(int(num) if num else 0)
    return tuple(out)


def main():
    problems = 0

    print("Python:")
    print("  %s %s" % (OK if sys.version_info >= (3, 8) else WARN,
                       sys.version.split()[0]))
    if sys.version_info < (3, 8):
        print("       (Python 3.8+ recommended)")

    print("Dependencies:")
    for mod, want_major, label in (("unicorn", 2, "Unicorn 2.x"),
                                   ("capstone", 5, "Capstone 5.x")):
        try:
            m = __import__(mod)
            ver = getattr(m, "__version__", "?")
            major = _ver_tuple(ver)[0] if ver != "?" else None
            tag = OK if (major == want_major) else WARN
            if major is not None and major != want_major:
                problems += 0  # a different major may still work; warn only
            print("  %s %-10s %s  (want %s)" % (tag, mod, ver, label))
        except Exception as x:  # noqa: BLE001
            problems += 1
            print("  %s %-10s not importable: %s" % (BAD, mod, x))
            print("       install with:  python3 -m pip install -r requirements.txt")

    print("Firmware inputs (not bundled; supply your own, legally obtained):")
    inputs = [
        ("EMC_IPL_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                      "private", "emc_ipl.bin"),
         "EMC IPL image (required to run the firmware)"),
        ("EMC_NOR_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                      "private", "nor.bin"),
         "NOR flash image (for v2 / NVS / flash models)"),
        ("EMC_EMCREAD_REQUESTS", None, "optional svc-0x10 Read request list"),
        ("EMC_PROBE_LOG", None, "optional saved capture for diff.py probe"),
    ]
    for var, default, desc in inputs:
        path = os.environ.get(var, default)
        src = "$%s" % var if os.environ.get(var) else ("default" if default else "unset")
        if path and os.path.exists(path):
            size = os.path.getsize(path)
            print("  %s %-20s %s  (%d bytes, %s)" % (OK, var, path, size, src))
        else:
            print("  %s %-20s %s  (%s)" % (WARN, var, path or "-", src))
        print("       %s" % desc)

    print()
    if problems:
        print("Dependencies MISSING. Install requirements.txt, then re-run.")
        return 1
    print("Dependencies OK. Firmware inputs above with 'warn' are absent:")
    print("the pure tests still run; firmware-dependent work needs EMC_IPL_PATH.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
