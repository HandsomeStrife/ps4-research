# Validating and extending the research

You do not need access to the original console or private archive to review the models, algorithms, and many negative results. Hardware reproduction is optional and should only be done on your own equipment with a suitable recovery plan.

## Evidence ladder

From weakest to strongest for a hardware claim:

1. **Static code reading** — establishes what the visible main-CPU or EMC code does; it cannot describe unreadable SAMU internals.
2. **Host model** — checks algorithms and failure branches; useful only if the model includes the behaviour under test.
3. **Real-firmware emulation** — executes a legally obtained firmware image in an instrumented model; still does not prove physical-device timing or interleaving.
4. **Console observation** — a reviewed, bounded hardware measurement with controls and restoration checks.
5. **Independent reproduction** — another researcher derives or runs the same result without trusting the original author's scripts.

Several project lessons came from gaps between these levels. In particular, an EMC reply model initially omitted the x86 wrapper's return-code translation and produced a false negative on hardware.

## Bring your own proprietary inputs

No firmware is supplied. For tools that accept an image:

- obtain it lawfully from your own console or another source you are authorised to use;
- keep it outside the repository;
- pass its local path explicitly;
- never commit it, its keys, or console-unique derivatives;
- remove private paths before sharing logs.

A missing private input should cause a clear skip, not a fabricated pass.

## Reproduction checklist

For each claim:

- [ ] Identify the exact firmware and component.
- [ ] Read the stated offset/field/algorithm independently.
- [ ] Check whether the original result is `[code]`, `[data]`, `[test]`, or `[inf]`.
- [ ] Run host tests with synthetic fixtures.
- [ ] If using emulation, record the emulator version and input image hash privately.
- [ ] Compare the exact input class and coverage, not just the headline status.
- [ ] Look for missing return-code, timing, concurrency, and device-state behaviour.
- [ ] Report both agreements and disagreements with a minimal reproducible case.

## Submitting a correction

A good correction includes:

- the public file and claim affected;
- your independent derivation or test;
- whether the error changes the route ranking or only the explanation;
- a proposed wording fix that preserves the remaining uncertainty.

See `data/README.md` for the experiment-record schema and `CONTRIBUTING.md` for review rules.
