# Tools

*Page written 5 December 2026, updated through 7 December and made public-safe on 8 December. One line per important private research tool, grouped by purpose, with whether it ran on the console. The full private tool inventory is not distributed. Public, runnable host-side code begins with the [EMC emulator](https://github.com/HandsomeStrife/ps4-research/tree/main/tools/emc-emu). A **payload** is a program sent to run on the console; most payloads were built only for review unless noted.*

Key: **[ran]** = has run on the console; **[offline]** = host/emulator only, never contacted the console; **[built]** = built and reviewed but not sent.

## Registry (Candidate A)

- **regcraft** `[offline]` — builds and verifies crafted registry file pairs that would trigger the overflow; never used against the console.
- **regmgr_hash.py** `[offline]` — reproduces the registry's keyless checksum so crafted files pass the integrity check.
- **rega-probe** `[ran]` — read-only observe + two canary stages; ran clean on the console (all PASS), confirming the overflow is live.
- **rega-observe2 / rega-observe3** `[built]` — richer read-only dumps of the memory zone around the overflow target; observe3 is the current, reviewed successor.
- **samu-regprobe-1400** `[built]` — in-memory-only check that the overflow is still live on 14.00, without planting any file.

## SQLite (app.db)

- **sqlite-fuzz** `[offline]` — the fuzzing harness and corpus that found F1–F8.
- **sqlite-f3 … f3d** `[offline]` — successive models of Sony's exact allocator, chasing the F3 write bug.
- **sqlite-leak** `[offline]` — tooling for the F1 information-leak channel.
- **sqlheap-observe** `[ran]` — read-only capture of ShellCore's live SQLite memory area (captured 24 MB heap).
- **heapreq** `[offline]` — turns a heap capture into targeted memory-read requests for the mdbg reader.
- **webdb-fuzz** `[offline]` (7 Dec) — fuzzing harnesses for the **hidden browser's SQLite 3.7.14**, built with the console's own compile options and replaying the exact boot SQL; found the five crashing bugs (reproducers kept locally, never published). Console never contacted.

## Images and fonts (JPEG-1)

- **jpeg1** `[offline]` — reproduces Sony's scaled-JPEG decode and derives the overrun formula.
- **jpeg1-gen** `[offline]` — generates the crafted test icons with predicted overrun amounts.
- **jpeg1-runtime** `[ran]` — the first live JPEG-1 trigger experiment (crafted icon + home-screen restart).
- **jpeg1-heapdump / jpeg1-hook** `[built]` — tools to find where the overflow lands (the still-unsolved hunt).
- **img-fuzz / freetype-fuzz / expat-fuzz / fuzz-farm-1400** `[offline]` — fuzzing harnesses for image, font and XML decoders; the farm found the thumbnail-library overflow.

## Web view (Manx)

- **manx-exploit** `[built]` — staged test pages S1–S5 porting the public WebKit exploit; reviewed GO, run through the rig not yet completed.
- **manx-rig** `[built]` — the page server that serves test pages to the boot view and logs reports.
- **host-webkitty** `[ran]` — LAN mirror of the public browser jailbreak host; this is how GoldHEN is loaded on 14.00.
- **web-forge / web-tracer** — plant/trace pages in the offline web cache to find which page the boot view loads.
- **webproc-snap-1400** `[ran, 3 runs, 7 Dec]` — read-only snapshot of the hidden browser's processes: who they run as and every memory region (any write-and-run memory?). Run 1 crashed (it was too big for the loader slot; fixed by moving its buffer to the heap); run 2 got identities but no regions; run 3 worked fully. Its reviewer caught that the payload runs the standard GoldHEN self-jailbreak in ring 0 although its docs claimed no ring-0 code — wording fixed. Writes only its own log under `/data`.

## Secure processor (SAMU) — many; the main ones

- **samu-trace** `[ran]` — logged SAMU's module-read traffic; refuted the double-fetch idea.
- **samu-obs** `[ran]` — passive observer of the SAMU↔CPU message traffic on the module-load side. Dry and idata modes ran clean. The **rest-mode** build (`-rest`) ran once (OC-18) and **failed**: the console powered off instead of resting and a system process crashed; no capture. **Do not rerun without a redesign and a new review.** See [Secure processor](route-secure-processor.md).
- **samu-sendobs-1400** `[ran]` — the send-side passive recorder for the *other* SAMU conversation (ordinary-use mailbox/crypto calls). v1's first armed run landed its code out of jump range and captured nothing — a known, designed-for limitation, not a failure. v2 (same evening, a "stepping-stone" fix) installed successfully and produced the project's first live recording: 22,058 calls in a 120-second window. **v2w20** then caught one complete game launch (The Playroom) — 4,419 calls, nothing lost — in a 20-second window. Offline decoding of both captures is written up in `notes/samu-sendobs-1400-v2-analysis.md` and `notes/samu-sendobs-1400-v2w20-analysis.md` (≈99% of crypto-engine calls are keyless unzip; 222 signed files per launch; the key-manager module confirmed; no new way in — though see `notes/samu-authm-contentid-1400-review.md` for a correction to one claim drawn from the v2w20 capture). **v2w20b** `[built, not sent]` is v2w20 with a userland-only fix (independently reviewed GO) so the on-console log can never be cut short of its summary lines. A one-off run of it to record a launch from an old retail disc is planned (`notes/samu-sendobs-1400-disc-run-plan.md`) and waits for the owner's go.
- **samu-shadow-fuzz-1400** `[ran, ~290 jobs]` — reads a small job file and flips 1 to 8 bytes (in four content-only areas; never a length field) of one genuine module before the secure processor sees it. Independently reviewed GO-with-conditions. **Update 7 Dec:** the automatic multi-job runner was independently re-reviewed (GO-with-conditions), the owner watched the first campaign, and it then ran batches of 8, 16 and 64; every job was refused. It stops itself and keeps the console lock on any anomaly, which is exactly what it did at the two service stalls (see [Safety & recovery](safety.md)).
- **samu-authmgr-1400 header-size build** `[ran, 7 Dec]` — the armed "declared header size" probe (five runs, all refused). **samu-shadow-r1400 R3b/R4** `[ran, 7 Dec]` — the over-long-answer probes (five runs, all rejected), each run needing the owner's explicit go. **samu-cidsnap-1400** `[ran, 7 Dec]` — read-only walk of the kernel's registered-content-ID list (found empty).
- **samu-sendobs-1400 v2w20b / v2w20c** `[ran, 7 Dec]` — the passive send-side recorder, 20 s and 60 s windows, used for the disc-game launch captures. Changed nothing; before/after kernel code identical each time.
- **NOR wrapper v2 (nor2, health, run_bin2, campaign)** `[ran attended, 7 Dec]` — the lighter flash-check for the fuzzer: one baseline, one read per job, critical region versus error-log band, a service-health ladder that never touches port 9090. Reviewed conditional GO; 10 attended jobs clean.
- **samu-shadow / samu-shadow-r1400** `[ran]` — serve SAMU altered module bytes one mutation at a time; the protocol and underflow probes (R9/R12/R1x, U2/U3) ran clean on the console. **samu-shadow-r1400-u5stop** `[built, not sent]` — a copy of this tool with the one aggressive probe (U5)'s safety stop moved from "the operator must watch and power off in time" to something the code itself enforces; independently reviewed GO; still needs the owner's per-run go to send.
- **samu-authm-1400 / samu-authmgr-1400** `[ran]` — the "Option M" direct-load probes; refused for the zero-content-id case. **samu-authm-1400-f01** `[built, not sent]` — the same probe pointed at a different genuine system module (the secure kernel image) instead of the key manager; independently reviewed GO; not sent.
- **samu-sm-function-catalogue** `[offline, reference only]` — not a tool but a written catalogue (`notes/samu-sm-function-catalogue-1400.md`) of every secure-processor service function on 14.00, what it is for, and whether it has ever been seen live or sent modified.
- **samu-ccpsweep-1400** `[ran]` — the crypto-engine key-slot sweep (HMAC across 326 slots, a tier of decrypts).
- **samu-rollback / samu-base-1400** `[built]` — module-rollback tests; need the owner's go and a NOR restore.
- **samu-diag / samu-gate / samu-regscan / samu-zonedump** `[built]` — register, gate and memory-zone probes.
- **samu-kthread-1400** `[built]` — creates a real kernel thread for SAMU work (kexec'd calls had hung).

## Boot chip (EMC) and NOR

- **emc-emu** `[offline]` — runs the real EMC firmware under emulation; validated against the chip on 18 live exchanges.
- **emc-sim / emc-forge / emc-stage** `[offline]` — model the chip's allocator and the overflow geometry.
- **emc-probe** `[ran]` — brick-safe ICC probes of the chip (NOR-writing path removed after review).
- **decrypt_emc_ipl.py / ghidra-emc** `[offline]` — decrypt and reverse-engineer the EMC firmware.
- **pico-serprog** `[built]` — the Raspberry Pi Pico NOR programmer firmware and runbook (the hardware "undo button"); no write performed yet.

## Kernel / payload infrastructure

- **ps4-payload-sdk / ps4-kernel-dumper** `[ran]` — the upstream SDK and kernel dumper (used to dump both the 9.00 and 14.00 kernels).
- **payload-kit-1400** `[ran]` — the shared kit (fixes the argument-convention bug) plus "the send gate" every 14.00 payload must pass.
- **kexec-conv** `[offline]` — scans every built payload for the argument-convention bug that was hanging the console.
- **mdbg-reader / mdbg-selftest** `[built]` — read-only cross-process kernel memory reader.
- **aslr-snap** `[ran]` — read-only process-layout snapshots across cold boots; produced the ASLR finding.
- **shellui-restart** `[ran]` — confirmed GoldHEN/FTP survive a home-screen restart.
- **klog-capture / klog-recorder** `[ran]` — read-only capture of the console's kernel log.
- **msgbuf-1400** `[ran, 3 runs, retired 7 Dec]` — read-only copy of the kernel's 64 KB message log. Works perfectly, but the log's early-boot lines are overwritten before any payload can load, so it cannot answer the fsck question. **Retired**; the fsck answer came from comparing read-only FTP copies of the disk image instead (no payload).
- **boot-read-map** `[ran]` — a read-only userland walk that records every writable file's "last read" and "last written" timestamp after one cold boot, to build a time-ordered list of what boot touches. **Run 1 (6 Dec) came back nearly empty** (a directory-layout bug in the tool; its "COMPLETE" headline was also wrong); **run 2, after a fix and re-review, mapped 16,751 files** cleanly. Only write: its own log under `/data`. `analyse.py` (PC-side) turns the log into the ranked list. See [What a cold boot reads](route-boot-survey.md).

## Recovery, safety and coordination

- **hdd-recovery** `[offline]` — recovers a console that panics mounting `/system`, and a last-resort wipe-as-new (reviewed safe).
- **update-guard** `[ran]` — deletes any new file staged under `/update` once a minute, so the 14.04 update can never activate.
- **post-update** `[ran]` — read-only first-hour scripts for the 9.00→14.00 move.
- **autopilot** `[offline]` — a reviewed pipeline runner with the owner's run-protocol gates built in; tested only against a mock console.
- **telegram-notify** `[ran]` — the one approved helper for messaging the owner (send-only).
- **glm-watch / ccm-watch** `[ran]` — watch the coordination log and the sessions, waking the lead when needed.
- **map** `[offline]` — builds the offline coverage grid of all notes (`map.html`).

## Finding things in the repository

This page lists the important tools only. The repository keeps its own indexes, which are the better starting point when searching for something specific:

- `INDEX.md` — the private research archive's topic map.
- `tools/INDEX.md` — the private tool inventory.
- `dumps/INDEX.md` — the private evidence inventory; the dumps themselves are not distributed.
- For public, runnable host-side code, start with the [EMC emulator](https://github.com/HandsomeStrife/ps4-research/tree/main/tools/emc-emu).

## A note on "built for review, never sent"

Most SAMU and EMC payloads are deliberately **built and reviewed but not sent**. The project rule: every payload gets an independent review by a session that did not build it, a NOR read before and after any run, and (for anything that could brick) the owner's explicit go. The lead is the only session that contacts the console. See [Safety & recovery](safety.md).
