# emc-emu — offline emulator harness for the EMC IPL firmware

`emc-emu` runs an **EMC boot-chip IPL firmware image** (ARM Cortex-M, Thumb-2,
load base `0x100C00`) under the [Unicorn](https://www.unicorn-engine.org/)
emulator and measures, for a given input, exactly what the firmware does to EMC
SRAM and whether any path reaches a flash write. The machine code is executed
instruction-for-instruction; the harness only supplies memory, stubs the
peripherals it cannot emulate, and records every write and every fault.

It is an **instrument for static/dynamic analysis**, not an exploit and not a
console tool. Nothing here contacts a console, sends a network packet, or emits
an ICC message. A "request" is bytes assembled in the emulator's own memory and
consumed by the emulated handler. Firmware images are opened **read-only**.

## No firmware is distributed

This package contains **only original host-side source** (Python/shell), its
synthetic tests, and documentation. It ships **no firmware, no NOR image, no
keys, and no captured results**. To run the firmware-dependent parts you must
supply your own, **legally obtained** EMC IPL image (and, for the higher-fidelity
paths, a NOR flash image). You point the tools at them with environment
variables; the defaults live in an untracked `private/` directory that is never
committed (see `.gitignore`).

The pure, input-free tests run without any firmware. Every firmware-dependent
test **skips cleanly** when its input is absent.

## Setup

```bash
cd tools/emc-emu
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements.txt    # Unicorn 2.x, Capstone 5.x
python3 check_env.py                           # verify deps + report inputs
```

## Inputs (environment variables)

| Variable                | Required for                          | Default (untracked)              |
|-------------------------|---------------------------------------|----------------------------------|
| `EMC_IPL_PATH`          | running the firmware at all           | `private/emc_ipl.bin`            |
| `EMC_NOR_PATH`          | v2 / NVS / flash models (`emc2`, `sweep`) | `private/nor.bin`            |
| `EMC_EMCREAD_REQUESTS`  | the `measure2 emcread` report (optional) | `private/emcread_requests.hex` |
| `EMC_PROBE_LOG`         | `diff.py probe` replay (optional)     | `private/emc-probe.log`          |
| `EMC_SWEEP_OUT`         | sweep output directory (optional)     | `$TMPDIR/emc-sweep-out`          |

```bash
export EMC_IPL_PATH=/path/to/your/emc_ipl.bin
export EMC_NOR_PATH=/path/to/your/nor.bin      # optional but needed by emc2/sweep
```

If an input is missing, the tools print a plain message explaining how to supply
it; they never fabricate data.

> The analysis constants baked into the source (function addresses, pool bases,
> offsets, NVS/flash layout) were derived from **one specific** EMC IPL. The
> firmware-dependent **tests pin facts of that image**, so they are meaningful
> only against a matching image; supplied a different build, they may legitimately
> fail. They are regression pins, not a conformance suite for arbitrary firmware.

## Running

### Unit tests

```bash
# Pure tests always run; firmware-dependent ones skip without EMC_IPL_PATH/EMC_NOR_PATH.
python3 -m unittest -v

# With inputs supplied, the full suite runs:
EMC_IPL_PATH=... EMC_NOR_PATH=... python3 -m unittest -v
```

The `emc-sim-rehearsal/hdmi_read.py` model (a pure arithmetic reference used by
`test_emc.py`) is imported from the sibling `tools/emc-sim-rehearsal/` directory;
run the tests from inside `tools/emc-emu/`.

### Measurements

```bash
python3 measure.py            # v1: fidelity / overflow / sweep report
python3 measure2.py all       # v2: higher-fidelity measurements
python3 measure2.py emcread   # svc-0x10 Read report (needs EMC_EMCREAD_REQUESTS)
python3 battery.py            # builds battery.json locally
python3 reads_next.py         # builds reads_next.json locally
python3 diff.py probe         # replay a saved capture (needs EMC_PROBE_LOG)
```

### A small sweep

The sweep exercises the whole Hcmd dispatcher. Start small:

```bash
python3 sweep.py --seed 1 --iters 50 --jobs 2 --phases ABE --out ./sweep-out
```

Increase `--iters`, `--jobs`, and the `--phases` set (`ABCDEFGHI`) for a deeper
run. Results are written under `--out` (`raw.json`, and `findings.json` with
`--findings`). Needs `EMC_IPL_PATH` and `EMC_NOR_PATH`.

### Continuous mode

`continuous.sh` runs the sweep in a loop over increasing seeds, recording newly
seen finding-groups. It uses the normal environment's `python3` (override with
`$PYTHON`), applies `ionice`/`nice` only if present, and writes to a
configurable directory:

```bash
EMC_CONT_BASE=./cont-out EMC_CONT_JOBS=2 EMC_CONT_ITERS=25 ./continuous.sh
# stop it by creating a STOP file in EMC_CONT_BASE, or Ctrl-C.
```

## Files

- `emc.py` — v1 harness (`Emc`): maps SRAM + stack, loads the image, performs the
  reset handler's `.data` copy, and offers `call()`, a memory-write journal,
  fault detection, peripheral/RTOS stubs, and the real byte-pool allocator calls.
- `emc2.py` — v2 harness (`Emc2`): the real dispatcher end to end, pools created
  by the real `cre_mpl`, a register-level I2C controller + device model, the real
  I2C ISR, the NVS cache loaded from the supplied NOR image, the flash path run
  down to a register-level serial-flash model, a stateful µITRON model, and an
  interleaving model.
- `itfix.py` — correction for a Unicorn 2.1.4 Thumb IT-state defect (see below).
- `v1fix.py` — v1 harness with only the IT correction applied.
- `measure.py`, `measure2.py` — the v1 / v2 measurement reports.
- `diff.py` — differential mode: emulator reply vs a captured reply, byte for
  byte, with named masks.
- `battery.py`, `reads_next.py` — build the safe-call battery and the next-Reads
  lists locally (their JSON outputs are **not** committed).
- `sweep.py`, `continuous.sh` — the dispatcher sweep and its continuous driver.
- `test_emc.py`, `test_emc2.py`, `test_reads_next.py` — the test suite.
- `../emc-sim-rehearsal/hdmi_read.py` — the pure Read-handler arithmetic model.

## What is run as real firmware code vs replicated

Executed as real firmware: the byte-pool allocator (`_tx_byte_pool_create`,
`_tx_byte_allocate`, `_tx_byte_release`, `_tx_byte_pool_search`), the HDMI svc
0x10 Read handler, the error-log flush path, and — in `emc2` — the full Hcmd
dispatcher, `cre_mpl`, the I2C wrapper/mid-layer/controller driver and ISR, and
the serial-flash driver.

Replicated (and asserted against the disassembly in the tests): the thin reply
builder (`max(size,0x20)` clamp, memset, 12-byte header copy, response flag, u16
length). The µITRON id→control-block table lookups are bypassed so the real
allocator runs directly on the real pool geometry.

## Model limitations (what the emulator cannot know or does not model)

These are **inherent boundaries**, not bugs. Results that depend on them are
labelled as such in the output.

- **I2C device register content.** The bytes an HDMI transmitter returns are not
  knowable offline (no public register map). Every register value is a parameter
  of the chip model; the emulator never fabricates device content. Any reply byte
  derived from device content is flagged hardware-dependent.
- **RTOS below the µITRON API.** Semaphores, event flags, and the delay tick are
  modelled at the API boundary; the real scheduler's task interleavings are
  approximated by an explicit interleaving model, not reproduced.
- **IRQ vector dispatch** is entered directly (the I2C ISR is invoked with its
  controller object) rather than through the real interrupt controller.
- **Serial-flash controller specifics.** Erase/program are applied to a model
  image (the supplied NOR, or all-`0xFF` if none); status/JEDEC reads and the
  flash-size encoding are stand-ins. Data reads from the controller are a
  configurable tail model in the sweep (`zero`/`next`/`stale`).
- **ICC transport send** is recorded, not transmitted (there is nowhere to send).
- **Mask ROM, I2C bus timing vs the kernel's `icc_query` timeout, low-SRAM
  content, and the error-log task scheduling** are not modelled; the error-log
  record/flush is driven explicitly by the measurement helpers.
- **Unicorn 2.1.4 Thumb IT-state defect.** When a store inside a Thumb IT block
  is observed by a memory-write hook, Unicorn 2.1.4 does not advance the IT
  state, so a following conditional store runs under the wrong condition. `emc2`
  corrects this architecturally (`itfix.py`), and the tests prove both that the
  defect exists in raw Unicorn and that the correction restores exact behaviour.
  If you run on a Unicorn version where this is fixed, the correction is a no-op.

## Safety

Offline only. The firmware image and any NOR image are opened read-only and
never written. No console, network, or hardware is touched by any script here.
