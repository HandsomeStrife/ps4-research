#!/usr/bin/env python3
"""Synthetic public tests for gen_job.py; no proprietary module is used."""
import importlib.util
import os
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("gen_job", HERE / "gen_job.py")
gen_job = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gen_job)


def main() -> None:
    genuine = bytes((i * 37 + 11) & 0xFF for i in range(0x43C4))
    with tempfile.TemporaryDirectory() as tmp:
        image = Path(tmp) / "synthetic-genuine.bin"
        image.write_bytes(genuine)
        os.environ["PS4_GENUINE_MODULE"] = str(image)
        assert len(gen_job.load_genuine()) == len(genuine)
        for region in ("magic", "keytype", "sig", "seg", "mixed"):
            for seed in (0, 1, 0x423, 0x500, 0xFFFFFFFF):
                first = gen_job.build(seed, region, genuine=genuine)
                second = gen_job.build(seed, region, genuine=genuine)
                assert first == second
                assert gen_job.validate(first, genuine=genuine)[0] == 0
                path = Path(tmp) / "job.bin"
                path.write_bytes(first)
                loaded = path.read_bytes()
                assert gen_job.validate(loaded, genuine=genuine)[0] == 0
        valid = gen_job.build(7, "mixed", genuine=genuine)
        bad_crc = bytearray(valid)
        bad_crc[-1] ^= 1
        assert gen_job.validate(bad_crc, genuine=genuine)[0] == 6
        bad_magic = b"XFUZ" + valid[4:]
        assert gen_job.validate(bad_magic, genuine=genuine)[0] == 2
    print("Synthetic gen_job public tests passed")


if __name__ == "__main__":
    main()
