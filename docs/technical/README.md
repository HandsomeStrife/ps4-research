# PS4 firmware 14.00 — technical notes

Public technical notes from independent security research on a **PS4 Pro that the researcher owns**,
kept off PlayStation Network. The goal of the research is boot-time persistence of an
already-working jailbreak on that console — i.e. custom firmware for the owner's own device.

**These notes do not describe a working custom-firmware method. No CFW success is claimed.** They
are a sanitised, reproducible account of what was examined, what was ruled out, and where the
decisive evidence turned out to be unreachable from software — so that other researchers, using
their **own legally obtained firmware**, can validate the findings and take the open questions
further without repeating the dead ends.

## What this is not

To keep the material safe to publish, these notes **exclude**: vendor instruction bytes and
disassembly listings; request/message byte arrays and payload binaries; cryptographic keys and
console-unique data (per-console keys, flash hashes, serials); and any operational NOR-flash-write
or recovery procedure. They **do** include factual structure offsets, field sizes, addresses, and
algorithm descriptions, because those are what another researcher needs to reproduce the analysis
and because they carry no exploit-ready payload on their own.

Nothing here targets anyone else's equipment, online services, or licensed content.

## The four notes

1. **[`self-loader.md`](./self-loader.md)** — How the secure processor (SAMU) reads a Signed-ELF
   module's header, metadata and segments at load time; the two code paths that size that read (an
   x86-capped authmgr path vs an uncapped boot-loader path); why the pre-verification
   length-confusion surface is **unboundable from software with no safe probe**; why a genuine-image
   out-of-bounds read is not a useful primitive; and the exact-case results of a bounded SELF-mutation
   ("FUZ") campaign that refused every mutation it tested.

2. **[`emc-m1-m3.md`](./emc-m1-m3.md)** — The southbridge controller (EMC) IPL heap allocator and its
   measured geometry; an HDMI over-read and what controls it; a staged series of **bounded
   measurements (M1/M2/M3)** built to observe where the controller places its next reply; and two
   console incidents (OC-59, a classifier false negative; OC-65, a clean safety-gate refusal). The
   EMC is the only component that writes NOR flash, and several states here are one-shot with a real
   brick risk — the note is descriptive, not a procedure.

3. **[`icc-return-semantics.md`](./icc-return-semantics.md)** — The kernel `icc_query` interface to
   the EMC on 14.00: the meaning of each return code (especially `0` vs `5`), the reply-structure
   field layout, exactly how a missing model of the `5` return caused the OC-59 false negative, and
   the validation/mutation requirements that follow for any future capture tool.

4. **[`s1-and-smu-negative-results.md`](./s1-and-smu-negative-results.md)** — Negative/blocked
   results: the s1 boot image (header/slot/MBR/cryptx) whose readable x86 parsers have **no
   exploitable bug**; the SAMU boot-fetch/auth **offline floor** (forward-only fetch, single-shot
   staging, and an authenticator hidden in encrypted metadata); the SMU (no local firmware; the CAIL
   command channel exists but the firmware to attack is absent); and the Domas DRAM-remap angle
   (no CPU-side decode to leverage; the SAMU-buffer "sliver" is closed because those buffers are
   ordinary CPU-visible memory).

The EMC/ICC notes (2 and 3) are companions — read them together, as the OC-59 incident is the point
where they meet.

## Evidence levels

Every factual claim in these notes carries a label so a reader can weigh it:

| Label | Meaning |
|---|---|
| `[code]` | read or disassembled directly from a locally dumped firmware image, at a stated offset |
| `[data]` | a value recorded in a dump or an experiment log |
| `[test]` | the result of an analysis run — a parse, a host test, or an emulator run |
| `[inf]` | an inference drawn from the above, not a direct observation |
| `[pub]` | a public, external source |

Two distinctions are drawn consistently throughout, because they are where this kind of work most
often over-claims:

- **Exact-case vs universal.** A clean or negative result almost always closes only the *specific
  cases tested*, not the whole route. Where a result is exact-case, the notes say so explicitly.
- **Hardware vs emulator.** Results from an emulator running the real firmware are labelled as such
  and are **not** treated as hardware facts; the notes record where the emulator and hardware agreed,
  and (in OC-59) where a model gap made them disagree.

## Firmware context

All analysis is on firmware **14.00** (with a dormant 9.00 copy in the other boot bank). Addresses
given as `k+` are offsets into a locally dumped kernel whose capture base is per-boot; convert to
base-relative offsets (virtual address minus base) to compare across reboots or against your own
image.
