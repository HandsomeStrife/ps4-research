# Safety and recovery

_Last updated 8 December 2026._

This page summarises the project's safety method. It is not a hardware runbook and does not distribute firmware, recovery images, or operational flash-writing tools.

## Core rules

- Experiment only on owner-authorised hardware and keep modified consoles off PSN.
- Keep proprietary firmware and console-unique dumps in a private evidence store.
- Serialise console operations. An experiment needs an exact reviewed artifact, an advance record, and a mutual-exclusion lock.
- Never probe the payload-listener port with a bare connection; use non-loader health checks.
- Use controls before and after an experiment, verify restoration, and compare persistent storage.
- Stop on the first unexpected result. Do not blindly retry a failed, timed-out, or anomalous job.
- A host/emulator review is not a hardware authorisation. High-risk runs require the owner present and a fresh explicit decision.
- Do not attempt boot-flash, NVS, syscon, firmware-update, or boot-input changes without a separate design, recovery analysis, and specific approval.

## Lessons from incidents

### Payload listener consumed by a health check

An empty connection to the one-shot payload listener could consume it without running anything. Later health checks used only the file/log services; the loader port was touched only by a real sender.

### Long FUZ service degradation

Two long campaigns stopped when GoldHEN's file service stopped completing flash reads. Both times the runner halted without resending. Recovery checks found boot images unchanged and only ordinary NVS bookkeeping differences. The redesigned runner reduced read load, retained locks on failure, logged latency, and enforced a bounded batch/cooldown. This did **not** prove the underlying fatigue mechanism was fixed.

### Failed rest-mode observation

A rest-mode observer caused a power-off instead of producing a capture. The console recovered, and its own error logging wrote ordinary NVS bookkeeping. The failed design was retired rather than repeated.

### OC-59: hardware response outside the model

The first armed RING run passed its gate and sent one request. The observation carried the exact expected ring error reply, but the x86 wrapper returned 5 because the EMC status was nonzero. The payload treated every nonzero return as unclassifiable and reported `RING NOT PRESENT`.

The run was handled conservatively as an incident and recovered by AC power loss. Offline disassembly later proved that return 5 is the normal wrapper result for a complete, checksum-valid reply with nonzero status. The fix was to recognise return 5 only with the exact expected ring reply—not to whitelist it generally.

### OC-65: the gate prevented an unnecessary overflow

The corrected RING binary later encountered a staged write that returned status 0 but did not change the register. The gate refused before sending any request; the register read back in its original state and pre/post NOR images were byte-identical. Analysis favours an inactive HDMI output/display standby state.

The safety lesson is twofold: the gate prevented a bad request, and future experiments need the display visibly active as an environmental precondition. This refusal did not test the ring or the corrected return-5 classifier.

## What persistent changes were observed

No project tool intentionally wrote boot NOR, NVS, or syscon state. Normal console bookkeeping and error records did change NVS across crashes and power cycles. Every recovery assessment distinguished those expected settings/log changes from boot/CoreOS modifications.

The EMC M1/M2 experiments modify runtime register/pool state under controlled conditions. OC-59's request reached the chip and required AC recovery. OC-65 sent no request. M3 has never run on hardware; its design deliberately ends in an AC power-cycle because there is no pool undo.

## Why recovery hardware matters

A NOR backup is useful only if there is a way to restore it when the console cannot boot. A suitable hardware programmer can provide that path, but the package requires correct fitting and verification. Until such a recovery path exists, a write that damages early boot state can be unrecoverable in software.

## Public-research safety

The public emulator executes a user-supplied firmware image on the host only. It contains no console network path. When publishing new results:

- use synthetic fixtures;
- keep user-supplied images outside the repository;
- report the model's stand-ins and untested interleavings;
- never claim that a bounded emulator sweep eliminates a hardware trap;
- do not post proprietary recovery packages or console-private images.

For the public contribution rules, see the repository's `SECURITY.md`, publication policy, and validation guide.
