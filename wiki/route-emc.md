# Route: the boot chip (EMC) and the NOR flash

*Page written 5 December 2026, updated 7 December (emulator fuzzing; the lighter flash-check). Status: **open, confirmed bug, not fired on the console**. A confirmed heap overflow with good odds of code execution on the boot chip (45–60%) — but firing it is a real **brick risk**, and the honest endgame is limited.*

## What the EMC is (recap)

The **EMC** (Embedded Controller, a "Belize" ARM chip in the southbridge) runs its own startup code (its IPL) and is the **only chip that writes to the NOR flash**. That dual nature is the whole story of this route: the EMC is a tempting foothold *because* it writes NOR, and a dangerous one *for the same reason* — a crash could make it write bad data to NOR and brick the console.

## The bug — confirmed

An audit of the decrypted EMC IPL found a **heap overflow** in the chip's **HDMI "Read" service** (service 0x10): a count field can wrap, causing the handler to write a full word past a short buffer, corrupting the neighbouring heap header. It is reachable from the main CPU over the internal "ICC" messaging channel, needs no soldering, and is **byte-for-byte identical on 14.00** (the 14.00 NOR dump decrypts and the overflow site is instruction-for-instruction the same). Rated **~45–60%** to reach code execution on the chip (`notes/emc-ipl-audit.md`, `notes/emc-ipl-1400.md`).

This is the same **service (0x10)** and bug family as fail0verflow's 2018 Aeolia finding, but a different sub-path (ours is the Read reply / heap; theirs was a different handler). No public "Belize svc 0x10" bug exists, so our instance appears unpublished (`notes/prior-art.md`).

## What we did — all offline / on an emulator

Unlike SAMU, the EMC IPL **is** readable, so the team built a faithful **emulator** and did almost everything there:

- **`tools/emc-emu/`** runs the real EMC IPL firmware instruction-for-instruction under emulation, so a crafted input's writes and faults can be measured without touching hardware. It reproduces the real chip's memory-pool layout exactly, and was **validated against the real chip on 18 live exchanges**.
- **`tools/emc-sim/`**, **`tools/emc-forge/`**, **`tools/emc-stage/`** model the allocator and the overflow geometry, and work out exactly which crafted bytes each outcome needs.
- A **105,000-run sweep** of the chip's dispatcher found the HDMI overflow plus a second, weaker write bug (N1) and a couple of freeze bugs (`notes/emc-sweep.md`, `notes/emc-n1.md`).

The team also confirmed on the console (safely) the pieces the overflow needs: a thread of ours can **write any eight bytes to one of the chip's registers through the kernel's own path and read them back** (the staging primitive the overflow relies on), and the HDMI register staging was verified live (`notes/emc-staged-forge.md`, `notes/emc-probe-results.md`).

## The exploitation "ladder" — designed, not run

A step-by-step ladder to go from overflow to code execution on the chip was designed and rehearsed **on the emulator only**:

| Step | What it is | Worst case (emulator) |
|---|---|---|
| **M1** | The first controlled overflow that restores itself (no observation channel) | chip hangs (power cycle) or writes one error-log record |
| **M2** | An observable "ring" header — the first way to *see* the overflow's effect | big replies fail cleanly until undone |
| **M3** | A fake block inside our own request, exposing the allocator's writes | a hang at a large kernel message; one-shot by design |
| **The lever** | A forwarding header that lands eight chosen bytes on the entry of the chip's release routine → **program-counter control on the boot chip** | needs its own review; in rehearsal, 300 following messages were byte-identical to a control run, no error record, no flash write |

Across ~7,700 emulator runs, **no store reached the partition table or the flash driver** — encouraging, but the emulator is a model, not the chip.

## Why it has not fired on the console

Firing the overflow on the real chip is a **brick risk** because the EMC is the only NOR writer and some fatal paths flush an error log to NOR. The governing rule (CLAUDE.md, the "E1–E3 programme"): a trigger waits until **one specific request is proven safe on the emulator, checked against the hardware on safe calls, reviewed, and approved by the owner with its residual stated**. The first trigger ("TRIGGER-P1") needs the owner's explicit go for that run.

The real residual risk is a **timing window**: from the trigger until the chip repairs itself, a kernel message arriving in that window can fault the chip (a hang; a power cycle recovers). The kernel's own query lock keeps its requests out, and the traffic was measured to count what remains — about **1.5% per run**.

## The honest endgame — limited

This is the candid part. Even full **code execution on the boot chip does not give custom firmware**:

- It does not re-sign the chip's own firmware (that key is not public).
- Nothing the chip owns gets past **SAMU's** signature check.

So the chip's value is as a **test bed for the secure processor** and as a **capability** (a memory read-out and a flash-write primitive, useful *after* something else breaks the signatures). On 5 December the chip line was formally **parked for the custom-firmware goal**: its tooling is kept as later infrastructure, but no chip run is sent, because the only chain from chip code to true firmware is about **1%** (`notes/work-allocation-5dec.md`, `notes/emc-cfw-options.md`). The Manx web route is the one that leads to a jailbreak; the EMC is a long-term capability play.

## The NOR round-trip write test

Separately, the owner approved **in principle** one carefully-designed test that writes to NOR: write the **same bytes back** to a non-critical region and read them to prove the write path. It has gone through four design iterations; design 3 was found **not sound** (the kernel's flash read path itself issues write-enables, so no step is purely read-only), and design 4 needs a kernel flag flipped first. It waits on a sound design, an independent review, and the owner seeing exactly which bytes go where (`notes/nor-roundtrip-design-4.md`, `notes/nor-roundtrip-review-3.md`).

## 7 December: emulator fuzzing and a lighter flash check

- **Continuous emulator fuzzing kept turning up only known shapes.** OC's overnight/daytime sweeps of the boot chip's code in the hardware-validated emulator produced a stream of "novel" groups; each one was reviewed offline (updates 412, 417, 422, 441, 462 and Claude's own review) and found to be a **known variant** of the HDMI overflow (K1, with zero-valued out-of-bounds writes) or of the "stale-message-byte" over-reads (M2/K4). **No new primitive, no leak, no stack escape, no wild jump**; the in-RAM "error record" tags remain barred from hardware because the error-log path is exactly the brick risk. Nothing here makes a hardware trigger acceptable.
- **A conditional pass on the chip's key residency.** An independent trace found no overwrite of the region where the boot chip's loader key sits before the chip's own services start, and showed some leftover ROM material can survive and be read by tasks. It is a **conditional pass, not proof** that the key is resident — the chip's own key-wipe extent is unknown.
- **The flash-reading check was redesigned.** The fuzzer's wrapper had read the whole 32 MiB flash twice per job. The redesign reads once at the start of a campaign and once after each job (the "before" of the next job is provably the "after" of the last), and splits the flash into a **critical region** (boot code, any change or unreadable read stops the campaign) and the **error-log band** (changes logged, never locked, since the console writes harmless housekeeping there). Independent review: **conditional GO for attended use** — not a claim that the stalls are fixed. It then **ran attended, 10 jobs, clean**, halving flash reads. See [Safety & recovery](safety.md).
- **The NOR round-trip write test is unchanged** — still waiting on a sound design, a review and the owner's go. This work only improved how flash is *read*.

## Recovery and the programmer

The real "undo button" for NOR is a **hardware programmer** — a Raspberry Pi Pico wired to the flash chip — which can restore the backup even on a dead console. The chip is a WSON-8 package (no legs), so it needs **soldering** (a clip will not work); the owner is arranging a repair shop. Until that is fitted, NOR writes are not done. The plain-English rationale for the owner is in `notes/explained-nor-header-and-keys.txt`; the technical guide is `notes/pico-soldering-guide.md`. See [Safety & recovery](safety.md).

## Key notes in the repository

- `notes/emc-ipl-audit.md`, `notes/emc-ipl-1400.md` — the bug and its 14.00 status.
- `notes/emc-staged-forge.md`, `notes/emc-probe-results.md` — the live-confirmed staging pieces.
- `notes/emc-stage2.md`, `notes/emc-lever.md` — the ladder and the lever.
- `notes/emc-cfw-options.md`, `notes/route-a-southbridge.md` — the honest endgame.
- `notes/nor-roundtrip-design-4.md`, `notes/pico-soldering-guide.md` — the NOR write test and programmer.
- `tools/emc-emu/`, `tools/emc-sim/`, `tools/emc-forge/`, `tools/emc-stage/`, `tools/pico-serprog/` — the tools.
