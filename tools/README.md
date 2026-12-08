# Public host-side tools

These tools perform offline parsing, modelling, emulation, and log scoring. They do not contact a console and do not include firmware or payload binaries.

## `emc-emu/`

The complete Unicorn/Capstone EMC firmware emulator, including v1/v2 harnesses, measurement tools, mutation/coverage sweep, continuous driver, and tests. See its README for setup. You provide `EMC_IPL_PATH` and, for v2/sweep work, `EMC_NOR_PATH`; missing proprietary inputs cause clear skips/errors.

## `emc-sim-rehearsal/hdmi_read.py`

The small original arithmetic reference model used by the emulator's v1 regression tests. It is not firmware and does not require private inputs.

## `parse_s1.py`

Read-only parser for a directory of researcher-supplied, XTS-decrypted s1 views. It prints SLB2 directories, secure-loader header facts, and plaintext SELF/ELF metadata needed to compare firmware layouts.

```bash
python3 tools/parse_s1.py /path/to/your/private-s1-directory
```

The input directory and its contents must stay outside the repository.

## `samu-shadow-fuzz-1400/host/`

- `gen_job.py` — deterministic job generation, packing, decoding, and validation for the content-only mutation format. Set `PS4_GENUINE_MODULE` to your own raw genuine module image. The deterministic algorithm is unchanged for identical input bytes.
- `fuzz_score.py` — fail-closed scorer for a sanitised log in the documented FUZ format. It stops on acceptance, missing completion, bad controls, restoration mismatch, kernel-text changes, torn responses, or anomalous status instead of converting them into a fitness score.

```bash
export PS4_GENUINE_MODULE=/path/to/your/private-genuine-module
python3 tools/samu-shadow-fuzz-1400/host/gen_job.py gen --seed 0x500 --region mixed --out /tmp/job.bin
python3 tools/samu-shadow-fuzz-1400/host/gen_job.py validate /tmp/job.bin
python3 tools/samu-shadow-fuzz-1400/host/fuzz_score.py /path/to/sanitised.log --json
```

No console sender, payload builder, embedded genuine image, or operational NOR-write tool is included.
