# Route: the registry overflow ("Candidate A")

*Page written 5 December 2026, updated the same evening and again 6 December (the `system.eap` side-lead checked and set aside). Status: **open, confirmed bug**. The best cold-boot kernel bug the project has, and the only strong lead that both survived the 14.00 update and runs in the kernel at boot. Turning it into control is unsolved; the separate "does it re-fire every boot" question is now resolved (one-shot per successful save — see below).*

## What it is, in plain words

The PS4 keeps its settings in a small database called the **registry** (files `system.dat`, `system.idx` and friends on the disk — the same idea as the Windows registry). Early in every boot, the kernel reads these files and rebuilds the registry in memory.

The bug: when the kernel rebuilds the registry, it sets aside a fixed box of **2 kilobytes** (0x800 bytes) and then copies in however many bytes a registry entry says it has — **without checking the box is big enough**. A registry entry can claim up to about 63 kilobytes. So a crafted registry file makes the kernel write far past the end of its box, scribbling over whatever memory sits next to it. This kind of bug is a **heap overflow**: writing past the end of a block of memory into space meant for something else.

Because the registry is read at **every cold boot** — and Safe Mode loads it the same way — a planted, crafted registry could fire this bug automatically, with no user input. That is exactly the shape a self-starting jailbreak needs.

## Why the checksums do not stop us

The registry files carry checksums (short numbers meant to detect tampering). We found the checksum function is **keyless** — it uses only fixed, secret-but-discoverable constants, no per-console secret — so we can recompute a valid checksum for a crafted file. The team reproduced the function (`tools/regmgr_hash.py`) and, on 5 December, confirmed the constants are **byte-for-byte identical on 9.00 and 14.00**: the checksum seed and a 19-byte XOR key are unchanged. So forging a crafted-but-valid registry is possible on the current firmware.

## What we did

1. **Found it** (2 December): a worker reading the kernel's registry code spotted the unchecked copy in the rebuild loop (`notes/regmgr-audit.md`).
2. **Confirmed it independently** (2 December): a second worker re-derived the same finding from the kernel dump and confirmed the memory-safety bug is real (`notes/rega-verification.md`, `notes/regmgr-ufs.md`). There was a brief contradiction with another note (`regmgr-ufs.md`) about the exact mechanism; the independent verification settled it.
3. **Confirmed it live on the console** (2 December, runs 18:54–18:56): three read-only / canary probes (`rega-observe`, `rega-c1`, `rega-c2`) ran with the owner's go. They confirmed the kernel really does copy entry bytes past the 2-kilobyte box. The registry files were hashed before and after and were **unchanged**. A striking detail: the live registry already contains natural records bigger than the box (0x809 and 0x801 bytes), so even a *stock* rebuild technically overflows a little.
4. **Re-checked on 14.00** (5 December): the bug is **present and unchanged** — same box, same unchecked copy, same forgeable constants. The copy helper is byte-for-byte identical to 9.00's. Sony added **no new check** here (`notes/regmgr-1400.md`, `notes/1400-recheck-and-diff.md`).

## What we found — and the hard part

The overflow is **real, reachable at boot, and firmware-portable**. What is *not* solved is turning "we can scribble over nearby memory" into "we run our own code". That needs two things we do not have:

- **Heap grooming** — arranging memory so that a useful object sits right after our box, so the overflow overwrites something we can exploit (for example a pointer the kernel will later follow). The overflow lands in a shared, general-purpose memory zone (the "2048" zone), and no way to control its neighbours at boot has been found. The missing piece is a neighbour object with a usable pointer field at a fixed offset (`notes/registry-load-neighbours.md`, `notes/registry-neighbours-1400.md`).
- **An information leak** — a way to learn a memory address, because the console randomises addresses every boot (see the ASLR finding in [Findings](findings.md)). Without a leak, even a good overwrite is a shot in the dark.

So the status is: **confirmed primitive, exploitation open.** The notes are candid that this is weeks of work with quite possibly no result.

## The re-fire question — RESOLVED, 5 December (offline, by OC)

On 9.00, the registry loader had a little self-repair that disarmed the trigger after one rebuild, making the bug a **one-shot**. The 14.00 re-check first read as if that self-repair had gone missing from the function — which would have meant Candidate A could re-fire, and therefore persist, on every boot.

A closer trace settled it the same evening: 14.00 did not remove the repair, it **moved it into a separate helper function** (`k+0x503B40`), called once the rebuild loop completes normally. That helper does exactly what the inline 9.00 code did — bumps the write counter, stamps `"****"` and a fresh checksum over the trigger field, and writes the repaired 16-byte header back — and the kernel's own disk-writer thread then saves it to `system.dat`/`system2.dat`. So:

**Verdict: still one-shot, not every-boot persistence — but only after a successful rebuild-and-save.** The oversized record itself survives the rebuild (its bytes are kept), but the specific header value that *triggers* the overflow is overwritten once the repair is saved. A second cold boot that reads the repaired header no longer enters the vulnerable loop.

The important caveat, in the owner's and OC's own words: **this is a successful-path verdict only.** A crash *before* the repair is saved, a write error, or power loss before the disk write lands can leave the original trigger in place, so another boot could hit the bug again. The repair is not instant either — the disk-writer thread's first save can be deferred by its own readiness checks, so "one-shot" means "one-shot once a save has actually completed," not "disarmed the instant the overflow happens." No crafted registry was planted to reach this answer — it comes from reading the kernel's own repair code and matching it against real (unplanted) registry captures from both firmwares.

This settles the single highest-value open question from the 14.00 re-check. It does **not** change the exploitability picture (below): the overflow is still real and still has to happen in order for anything useful, and what happens *after* the overflow (heap grooming, an info leak) is still unsolved.

*Evidence:* `notes/rega-refire-1400.md` (OC, offline-only — no console contact, no registry file planted).

## A side-lead checked and set aside: `system.eap` (6 December, offline) — closed as a kernel route

The 6 December cold-boot survey ([What a cold boot reads](route-boot-survey.md)) showed the **user registry file**, `system.eap`, being read ~18 seconds into boot. It sits on the user partition (so it can be written over FTP, unlike the privileged system registry files), which made it look like a way to feed Candidate A without needing higher privilege. A kernel-code analysis the same day says **no**:

- **The cold-boot loader never reads it.** The kernel's boot-time registry loader asks for a file count that is always three (`nvs`, `dat`, `idx`). `system.eap` is the fourth entry in the kernel's table and is only loaded when the count is four or more, which the boot loader never asks for. Same as on 9.00.
- **Candidate A's overflow never touches it.** The overflowing function reads only the size from `idx` and the bytes from `dat`; the user-registry data lives in a separate buffer with a separate handler. A crafted `system.eap` cannot drive the bug.
- **Its own parser shows no equivalent bug.** Reads of it are clamped to its own 40 KB size and go through a path that passes a real destination size — the safe shape — not the "attacker-supplied size into a fixed box" shape of Candidate A.
- **It is trivially forgeable but that does not matter.** Same keyless checksum and static scrambling as the other registry files (the header checksum was reproduced exactly from real captures) — but nothing parses it unsafely, as far as the analysis found.
- **A corrupt one cannot boot-loop the console**, because the pre-home-screen kernel never reads it. Lower brick risk — and no cold-boot kernel parse to exploit either.

**Status: closed as a better-than-Candidate-A route (~0%); a low-odds chance of some unrelated userland bug at login time remains.** One small piece is unfinished: which exact code opened the file at +18 s was not pinned down; the analysis proved it is *not* the boot loader and *not* Candidate A, which is all the verdict needs. The suggested last step is a short offline trace to confirm and close it. Naming caution: this "EAP" (a file) is unrelated to the southbridge "EAP" processor on [Other closed routes](route-other-closed.md).

*Evidence:* `notes/registry-eap-1400.md` (offline only; nothing crafted, planted or sent). The survey's first reading of this lead is corrected at the end of `notes/boot-read-map-run-2.md`.

## The risk, and the standing rule

Planting a crafted `system.dat`/`system.idx` can still **panic the kernel at cold boot**, before the home screen — and Safe Mode loads the registry the same way, so a bad registry can loop Safe Mode too. Recovery is disk-level: attach the drive to the server and wipe/reinstall ([Safety & recovery](safety.md)).

**The project rule stands: never plant crafted registry files without the owner's explicit go for that run.** A reviewed in-memory probe tool exists (`tools/samu-regprobe-1400`) that measures the overflow safely without planting anything. Now that the re-fire question is settled by code reading alone, a planted-trigger boot test is no longer needed to understand the bug's shape — only heap-grooming and info-leak work (above) would still benefit from a real console run, and that is a different, exploitation-stage experiment, not a re-fire check.

## Prior art

No public work describes a registry memory bug or the rebuild path (only format documentation and editors, by oct0xor and others). Candidate A appears to be **unpublished** and therefore probably unpatched by Sony silently — consistent with it still being live on 14.00. See [Findings](findings.md) and `notes/prior-art.md`.

## Key notes in the repository

- `notes/regmgr-audit.md` — the original find.
- `notes/rega-verification.md`, `notes/regmgr-ufs.md` — independent confirmation.
- `notes/rega-exploit-assessment.md`, `notes/rega-runtime-plan.md` — exploitation thinking and the runtime study plan.
- `notes/regmgr-1400.md`, `notes/1400-recheck-and-diff.md` — the 14.00 re-check that first raised the re-fire question.
- `notes/rega-refire-1400.md` — the re-fire question resolved (one-shot per successful save).
- `notes/registry-neighbours-1400.md` — the heap-neighbour problem.
- `notes/registry-eap-1400.md` — the user-registry `system.eap` lead, checked and set aside (6 December).
- `tools/regcraft/`, `tools/rega-probe/`, `tools/samu-regprobe-1400/` — the tools.
