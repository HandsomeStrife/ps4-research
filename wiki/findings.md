# Findings — the confirmed bugs and facts

*Page written 5 December 2026, updated 7 December (new entries marked **7 Dec**). The things the project has established, each with the note that proves it. "Confirmed" means independently checked, usually against the kernel dump, the emulator, or the live console. A confirmed **bug** is not a working exploit — read each entry for how far it actually goes.*

## Confirmed memory bugs

### Registry "Candidate A" — a kernel heap overflow at every cold boot
The kernel's registry rebuild loop copies a registry entry's bytes into a fixed 2-kilobyte buffer without checking the length; an entry can claim ~63 KB. Confirmed by independent re-derivation from the kernel dump **and** confirmed **live** on the console (the kernel copied entry bytes past the buffer; registry files unchanged before/after). The checksums are keyless and forgeable. **Present and unchanged on 14.00.** Exploitability (turning it into code execution) is **open** — no heap grooming or info leak yet. **Resolved 5 December (evening):** the bug fires **once per planted trigger**, not every boot — 14.00 moved the 9.00 self-repair into a separate helper rather than removing it, and that helper still disarms the trigger once a successful rebuild is saved to disk. Caveat: a crash or power-loss *before* that save completes can leave the trigger live for another boot.
*Evidence:* `notes/rega-verification.md`, `notes/regmgr-audit.md`, `notes/rega-exploit-assessment.md`, `notes/regmgr-1400.md`, `notes/rega-refire-1400.md`. Route page: [Registry](route-registry.md).

### JPEG-1 — a picture-decoder heap overflow in the home screen
`libScePsm`'s scaled-JPEG decoder writes more pixel data than the destination buffer holds. **Triggered live three times** (overflows of 56, 4,368 and 116,480 bytes); the home screen survived each time and the on-screen pixel corruption matched the predicted formula. **Byte-identical on 14.00.** Blocked on locating where the overflowing bytes land in memory. Every fourth overrun byte is forced to 0xFF, limiting pointer control.
*Evidence:* `notes/jpeg1-exploit.md`, `notes/jpeg1-tile-photo.md`, `notes/jpeg1-1400.md`. Route page: [Images](route-images.md).

### EMC HDMI service 0x10 — a heap overflow on the boot chip
A count-wrap in the EMC's HDMI Read handler writes past a short buffer. Confirmed in the decrypted IPL and reproduced in a hardware-validated emulator; **byte-identical on 14.00**. Rated 45–60% to chip code execution, but **never fired on the console** (brick risk).
*Evidence:* `notes/emc-ipl-audit.md`, `notes/emc-ipl-1400.md`, `notes/emc-staged-forge.md`. Route page: [Boot chip (EMC)](route-emc.md).

### SQLite F1–F8 — memory bugs in ShellCore's old database engine
ShellCore uses SQLite 3.7.12.1 (2012). Fuzzing found eight memory bugs (F1–F8); F1 was demonstrated as an **info leak**, F3 and F8 are **unproven write** candidates. **Engine byte-identical on 14.00.**
*Evidence:* `notes/sqlite-shellcore.md`, `notes/sqlite-leak-channel.md`. Route page: [SQLite](route-sqlite.md).

### SQLite 3.7.14 in the hidden secure browser — five crashing bugs, confirmed first-hand (7 Dec)
The hidden "secure web" browser pair opens two writable SQLite databases at every cold boot (a cookie jar and a cache index). Fuzzing the **real** 3.7.14 build — identical to the console's, with the console's own compile options and the **exact SQL boot runs** — found crashes within minutes: about 157 crashing files out of roughly 50 million runs, boiled down to **5 distinct bugs**, all reproducing every time. The strongest fires the moment the database is *opened* (the boot's first step forces SQLite to read the table list, and a crafted table-list page makes it read tens of bytes past a buffer). All five are **over-reads** (a crash, not a steerable write); the nearest thing to a write lead is a bug in SQLite's page-rebalancing code, but even there the checker saw a read. The crash-recovery file (the "WAL") could not be fuzzed meaningfully because it is checksum-gated. **Status: confirmed crash, no write primitive — odds unchanged, ~2–4%.** Recovery is cheap: a crash only restarts that browser process.
*Evidence:* `notes/webdb-fuzz-1400.md` (offline only; nothing planted). Route page: [Web view](route-web.md).

### RNPS fsck — unpatched FreeBSD disk-checker bugs
The boot-time disk checker is a FreeBSD 9.0 `fsck_ffs` port missing several upstream fixes; fuzzing found real bugs. Runs on an owner-writable image at boot. **Byte-identical on 14.00** — the exact faulty instructions were compared one by one against 9.00 and are unchanged, just shifted in memory by the recompile. **Confirmed 6 December: Sony's 14.00 filesystem fix does not protect this route**, because that fix runs inside the kernel, which only sees the file *after* this userland check has already run on it — the fix closed a different, cleaner route (see "What 14.00 fixed" below), not this one. Rated 3–5%, unchanged.
A 6 December line-by-line read of Sony's own extra repair code found one more bug ("F8": a stack over-read feeding disk writes) — crash-grade, no code-execution gain.
**7 Dec:** the checker is **not running** on normal boots, nor after a hard power-off (details under "What we know about the checker" below). The bugs are unchanged; what changed is how the route would be triggered — plant a crafted "dirty" image once, rather than hoping every boot runs it.
*Evidence:* `notes/n1-rnps-fsck.md`, `notes/ufs-fsck-upstream-audit.md`, `notes/rnps-fsck-1400.md`, `notes/rnps-fsck-1400-deep.md`. Route page: [Filesystems](route-filesystems.md).

### What a cold boot reads — the first real map (6 December)
Run on the console, read-only: 16,751 files and folders mapped; the system registry files, the user registry file and the hidden browser pair's two SQLite databases are all opened by boot itself, before anyone touches the console. It also taught a lesson: "read at boot" does not mean "parsed by the buggy code" — the user registry file turned out **not** to be on Candidate A's path (`notes/registry-eap-1400.md`). *Evidence:* `notes/boot-read-map-run-2.md`. Page: [What a cold boot reads](route-boot-survey.md).

### Thumbnail library — a real but non-boot overflow
`libSceImageUtil` has a heap overflow (up to ~263 KB, every 4th byte 0xFF), rated 5–10% for control — **but not reachable at boot** (needs a user action). Parked.
*Evidence:* `notes/fuzz-farm-1400.md`, `notes/imageutil-reach-1400.md`.

## Confirmed facts about the console and the chain of trust

### The secure loader is RSA-2048 signed with a key inside SAMU
The signature uses Sony's public key in SAMU; the private key is not on the console. So even with every on-console key you can read but not forge boot code. This is *why* the custom-firmware goal is a long shot.
*Evidence:* `notes/explained-nor-header-and-keys.txt`, `notes/boot-chain-x86-audit.md`.

### SAMU's module loader reads strictly forward — no double-fetch bug
A rest-mode trace found every module load reads each value once, in order, with no re-read — refuting the "double-fetch/TOCTOU" idea.
*Evidence:* `notes/samu-trace-results.md`.

### SAMU enforces a version floor
The 9.00 copy of a module is refused after its header/metadata; you cannot simply feed an old module.
*Evidence:* morning brief `notes/morning-brief-5dec.md`, run 46.

### Address randomisation (ASLR) is strong and independent per module
Across three cold boots, **every module and every anonymous memory region** in ShellCore, ShellUI and SysCore moved on every boot, and all **285 modules slide independently** (no shared offset). So one leaked module address only reveals that one module. This is a major obstacle for every memory-corruption route and explains why an **info leak** is so valuable.
*Evidence:* `dumps/aslr/compare-3boots.txt`, `notes/aslr-snap-review-2.md`.

### 7 Dec: the hidden browser processes are always running, sandboxed, and hold no ready-made "write and run" memory
A read-only snapshot tool (three runs; the first crashed on its own size, the second was half-blind, the third complete) listed every memory region of four processes: the hidden browser's web process (`SecureWebProcess`), its root-level UI process, its JavaScript compiler and a web-RTC helper. Findings: (1) **all four are resident when the console is simply idle**, not throwaway boot-time processes; (2) the web process — the one that opens the two boot databases — runs as an **ordinary sandboxed user (uid 1), not root** (the UI process next to it is root); (3) **none has memory that is writable and executable at once** — strict "write XOR execute" holds live. Two small regions in the web process are one `mprotect` call away from becoming write-and-execute (the browser's own heap and a small shared system region), which is the normal next step a browser exploit takes — expected, not a surprise. So a boot-database bug would land in a sandbox and still need the usual extra steps. The code evidence (not an open-file check) says the web process is the one that opens the databases; that last link is not yet proven at the file-handle level. A tool review also caught that the snapshot payload does run the standard GoldHEN self-jailbreak in ring 0 (briefly raising its *own* process's privileges, nothing persistent) even though its docs said it ran no ring-0 code — the wording was corrected, and the behaviour was as safe as the sibling tool that had already run.
*Evidence:* `notes/webproc-snap-1400-run1-result.md` (runs 1–3), `notes/webproc-snap-1400-review.md`. Route page: [Web view](route-web.md).

### 7 Dec: what we know about the fsck checker's trigger
The checker only runs if the disk image is marked "dirty". The read-only evidence is a copy of the image taken over FTP before and after boots: the checker, when it *finishes*, stamps four backup copies of the image's header, and nothing else ever touches them. Those backups still carried the same near-empty summary in the 4 Dec copy, a 09:04 copy after a normal power-off, and an 11:55 copy after a hard power-button reboot that showed the improper-shutdown notice — and between the last two, not one byte of them changed. So the checker **did not complete on any of those boots**. Leading reading: the image was still marked clean, so it was skipped — and an improper shutdown does *not* reliably arm it. Why a hard reboot left the image clean is **not proven**; a checker that started but crashed before finishing could also leave the backups unchanged (the console came up healthy, which argues against that). The earlier plan to answer this from the kernel's message log was tried three times and **retired**: the log is only 64 KB and the early-boot lines are overwritten before any payload can be loaded.
*Evidence:* `notes/rnps-fsck-when-1400.md`, `notes/rnps-fsck-evidence-1400.md` (sections 8–9), `notes/msgbuf-1400-run-1.md` (runs 1–3). Route page: [Filesystems](route-filesystems.md).

### 7 Dec: the byte-flip fuzzer and its siblings — every request refused, and now we know where the checks sit
About **290 single-job runs** of the secure-processor byte-flip fuzzer (changing 1 to 8 content bytes of a genuine signed module) were all refused with the same clean error, with the console's code and flash unchanged each time. Two hand-picked single-byte jobs also showed that the secure loader **reads the whole image — up to the last segment — before it rejects**, so a change anywhere is consumed and checked; which refusal "shape" you get depends on which region was changed (a changed magic number is refused after the first read, a changed key or signature after the second, segment contents after the fourth or later). A five-run series that told the chip the header was a *different length* than it really was (0, 16 bytes, 8 over, the full 4 KB slot) all got the identical refusal. Five probes that answered the chip's data requests with *more* bytes than it asked for (four on the first read, sizes from 64 bytes to just under 4 KB, and one on the second) were all rejected without a freeze. A snapshot of the chip's registered-content-ID list found it **empty** on that boot. **Net: no acceptance, no plaintext, no crash — and no route closed** (each refusal is recorded for the exact case tried only).
*Evidence:* `notes/glm-updates.md` OC updates 413–460 (read-only), `dumps/samu-runs-1400/`. Route page: [Secure processor](route-secure-processor.md).

### 7 Dec: a disc-game launch recorded — a little more licence work, no new secure module
A passive recording of what the main CPU asks the secure processor to do while a game is launched from an old **disc** was compared with the installed-game recording from 6 Dec. A disc launch spawns **no new secure program** (the disc-authentication module idea is false); it does roughly **twice** the keyed crypto of the installed title (24 vs 12 keyed calls in the clean capture) and uses two extra authmgr calls (0xB and 0x15). Every call returned a clean "OK" and carried only handles, sizes and addresses — **no key and no code crossed to the main CPU**. The first disc capture had been muddied (the disc was opened twice) and had over-counted: a later clean 60-second capture showed two other calls (0xE and two key-manager calls) belonged only to the reopen. Call 0xB turned out to be a numbered "property" dispatch that comes from a real device driver, `/dev/driveauth`, which is **privilege-gated** — not a free lever for ordinary programs. Reading the kernel code **reversed** the first draft's guess about which fields mean "read" and which "write". Nothing here is a bug or a door.
*Evidence:* `notes/samu-sendobs-1400-disc-run-1.md`, `notes/samu-sendobs-1400-disc-long-run-1.md`, `notes/samu-authm-0b-1400-map.md`.

### 7 Dec: the "second-format module" idea is not a usable probe
Calling the stock header-checker on a genuine 32-bit-format system module (after getting past an earlier gate) would make the kernel look up a key in memory it does not own, about 0x38000 bytes past a 0x4000-byte buffer. The address is fixed per boot and **cannot be chosen by the request** (the image's content is capped at 0x1000 bytes), and nothing from the lookup comes back to the caller. It is at best a crash or a silent no-op. Because that is settled by the code, no console experiment is justified; the note says plainly not to probe it.
*Evidence:* `notes/samu-smverify-oob-1400-analysis.md`.

### 7 Dec: what wears out GoldHEN during long fuzz campaigns
Twice (job 0x39A at 11:20 and job 0x418 at 14:27) a long unbroken campaign stopped itself because GoldHEN's FTP server stopped completing connections and the flash could no longer be read. Both times the job's own armed request had been refused normally, a reboot fixed it, and a later flash comparison found only ~25 and ~9 bytes of **error-log housekeeping** changed (boot code identical). So it is **not** a jailbreak break and **not** a flash write: the stop was an unreadable flash, not a changed one. The leading explanation is a slow resource leak in GoldHEN's service from ~6 FTP logins and two full 32 MiB flash reads per job (a 64-job run once passed clean in between, so it is not a fixed job count). It is **not proven** whether the FTP server or the flash-read path is at fault. A lighter flash-check (one baseline, then one read per job, region-aware so harmless error-log changes do not lock the campaign) was built, passed independent review and then ran 10 jobs attended with no problem.
*Evidence:* `notes/fuz-incidents-1400.md`, `notes/nor-redesign-1400-review.md`, `notes/nor-fatigue-1400-review.md`.

### The first live recording of the main CPU talking to the secure processor
A passive, read-only recorder was planted in spare, never-executed padding inside the kernel's own code (not a new allocation reachable by address-layout randomisation) and watched, without altering a single message, for two minutes of ordinary use. It logged **22,058 calls** in that window (the console is far busier talking to SAMU than any static code-reading had suggested); the tool keeps a rolling window of the most recent 2,048. Of those: 1,188 were named "mailbox" function calls (dominated by function id `0x0006`, which was not even on the project's earlier, code-derived list of candidate functions), 860 were calls to the crypto engine, and none were a request to load a new secure module. Everything was restored byte-for-byte afterwards (the kernel's code measured identical before and after) and nothing was written to flash. A first attempt the same evening (**v1**) found no problem to fix — it correctly refused to install at all, because the scratch memory it was given happened to land too far from the target code for the jump instruction it needed to use; a fixed version (**v2**) used a short "stepping stone" trick to reach anyway, and is what produced the recording above. A follow-up (**v2w20**) then caught one **complete** game launch (The Playroom) — **4,419 calls with nothing lost** — in a 20-second window.
*Evidence:* `notes/samu-sendobs-1400-run-1.md` (v1), `notes/samu-sendobs-1400-v2-run-1.md` (v2), `notes/samu-sendobs-1400-v2w20-run-1.md` (v2w20). Route page: [Secure processor](route-secure-processor.md).

### What the secure-processor recordings actually show (decoded)
Decoding the two captures (offline, no new console run) settled what the traffic is. **About 99% of the main CPU's crypto-engine calls are keyless unzipping of 16 KiB blocks** — the real decryption happens inside the secure processor and the keys never cross to the main CPU, so tapping the engine to read keys is a confirmed dead end. A **complete game launch** is ordinary program authentication: **222 signed files** verified and page-decrypted, and **no** new secure module spawned. The last three unnamed message types were named — routine setup and licence plumbing — and this **confirmed** that the "second module" in the traffic is the **key manager** (previously a guess). The only real keyed crypto on the main CPU during a launch is a short **licence check** by the system UI, using a key *handle* it never sees the bytes of. Net: the map is complete and tightened, a guess removed, **but no new way in**.

**Correction, 6 December.** An independent review re-checked this analysis's claim that every ordinary file verified during the launch carries **no** registered "content identifier" — against the capture data itself, not just the reasoning. The claim was **partly wrong**: the complete-launch capture shows **7 of its 222 verified files do carry one** (the title being launched, matched to itself). The practical conclusion the project needed — that a particular test request does not need to carry one either — still holds, but for a different, better-supported reason found in the kernel code: that one system file's own identity is simply never placed on the registered list by any normal path, regardless of what else is on it. This is a good example of the project's working rule that a conclusion should be checked against the actual data before anything is built on it.
*Evidence:* `notes/samu-sendobs-1400-v2-analysis.md`, `notes/samu-sendobs-1400-v2w20-analysis.md`, `notes/samu-authm-contentid-1400-review.md`. Route page: [Secure processor](route-secure-processor.md).

### The secure processor's full "menu" of functions is now catalogued
A reference catalogue lists every service function the main CPU can ask the secure processor to perform on 14.00 — what each one does, how it is reached, and whether it has ever been seen running live or been sent a deliberately modified request. It adds nothing new on its own (it is built entirely from existing analysis and the two recordings above), but it replaces scattered notes with one map to plan future probes from, and confirms that almost nothing on this "menu" has ever been sent a modified request — only the module-loader and crypto-engine probes described on the [Secure processor](route-secure-processor.md) page.
*Evidence:* `notes/samu-sm-function-catalogue-1400.md`.

### GoldHEN and FTP survive a home-screen (ShellUI) restart
Killing ShellUI is recovered by ShellCore within ~1 second, and GoldHEN's FTP keeps working. So userland crash-loops are recoverable over FTP while GoldHEN is loaded — which makes userland routes (JPEG-1, SQLite) safe to experiment with.
*Evidence:* `notes/shellui-restart-build.md`, glm-updates runs 63–64.

### The 14.00 update flipped the boot bank, not the disk partitions
14.00 runs from bank B; bank A still holds dormant 9.00; a firmware update does not repartition the HDD. There is no software way back to 9.00.
*Evidence:* `notes/flash-state-1400.md`, `notes/update-to-1400-plan.md`.

## What 14.00 fixed (bugs that died)

| Bug | Fixed how | Evidence |
|---|---|---|
| UFS "Celsius" overflow | New `validate_sblock` + 64-bit sizing (matches public "fixed 13.50") | `notes/ufs-fix-audit-1400.md` |
| exFAT up-case overflow (pOOBs4 / CVE-2022-3349) | New up-case-table length check | `notes/1400-recheck-and-diff.md` |
| expat XML bugs | Upgraded 2.2.0 → 2.6.2 | `notes/1400-recheck-and-diff.md` |

The 14.00 patch-diff found these were the **only** new filesystem/parser guards in the whole update — the registry got none, confirming Candidate A is untouched.

## Prior-art summary (what is new vs public)

- **New ground (no public prior art):** registry Candidate A, the SQLite F1–F8 crashes, the Belize EMC svc 0x10 instance, cold-boot persistence itself.
- **Known bug, our instance:** UFS "Celsius" (public, now patched here), exFAT-at-boot (public hazard, now patched here).
- **Refuted public ideas for us:** SAMU double-fetch (none exists), SAMU module rollback (nobody has shown it works — only hardware/syscon downgrades are public).

*Evidence:* `notes/prior-art.md`, `notes/consolemods-extract.md`.
