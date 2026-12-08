# What we missed, open questions, and thin spots

*Page written 5 December 2026, updated 6 and 7 December. The candid page. Where the record is incomplete, where notes disagree, and what was never tried. This is deliberately unflattering — it is the most useful page for deciding what to do next.*

## The big unsolved problems

These are the walls that block the confirmed bugs from becoming working exploits:

1. **No heap grooming for the registry bug.** Candidate A overflows into a shared memory zone, but nobody has found a way to control what sits next to the buffer at boot, nor a neighbour object with a usable pointer field. Without that, the overflow corrupts random memory. *This is the single thing most worth solving.* (`notes/registry-neighbours-1400.md`)

2. **No information leak paired with a bug.** Address randomisation is strong and per-module (see [Findings](findings.md)), so every memory-corruption route needs a way to learn an address first. The SQLite F1 leak exists but has not been paired with a write bug. Until a leak feeds a corruption bug, most routes are shots in the dark.

3. **JPEG-1's decode buffer is still unlocated.** 17+ snapshot runs and hook tools could not find where the overflowing bytes land. The bug is confirmed live but cannot progress without this. (`notes/jpeg1-wholeheap-analysis-3.md`)

4. **No steerable write in the secure browser's database engine (7 Dec).** The five crashes found in SQLite 3.7.14 are all over-reads. Turning one into a controlled write is the next, separate step — the page-rebalancing bug ("D2") is the best lead — and it is exploit work that belongs to OC, not Claude. Even then the browser process is sandboxed and a kernel step would still follow. (`notes/webdb-fuzz-1400.md`)

5. **No way to see inside the boot at all.** Two attempts to read the early-boot kernel log failed for structural reasons (the log is only 64 KB; the early lines are gone before a payload can load), and the klog recorder has captured **zero lines on every job** so far. Any question that needs "what did the kernel print in the first 26 seconds?" is currently unanswerable from a GoldHEN console. (`notes/msgbuf-1400-run-1.md`, `notes/klog-capture.md`)

## Things never tried (or barely tried)

- **SQLite "Query-Oriented Programming" (QOP).** A published, general technique to get code execution from SQLite via malicious views/triggers in the database. The prior-art note flags it as *the* obvious unexplored angle for `app.db`, *if* ShellCore's boot queries use views and trust the schema table (`sqlite_master`). **Nobody has checked whether they do.** (`notes/prior-art.md` §4)
- **The ~49 other SQLite databases.** Only `app.db` has been studied in depth. `entitlement.db` and the rest use the same vulnerable engine but are uncatalogued. (`notes/sqlite-other-dbs.md`)
- **`sce::np::JsonParser` and the BMP RLE decoder.** Never fully examined on either firmware; crash-only on 9.00. (`notes/1400-recheck-and-diff.md`)
- **WebKit's own SQLite (3.7.14) WAL-recovery-on-open path — now investigated, not fully settled (6 December).** This turned out to be a hidden *second* pair of web-browser processes (separate from the Manx boot view), opening a cookie database with extra features at every boot. The route is real but narrower than it first looked: the specific attack trick those extra features enable is absent from this copy, and the exciting "runs a whole cached web app as the boot page" idea was largely negated once the actual boot web address was traced (it defaults to Sony's online Store page, not the cache). See [Web view](route-web.md). **The live look was done on 6 December and settled the main open items:** the cold-boot survey showed the pair *does* open both databases at boot (see [What a cold boot reads](route-boot-survey.md)), and a follow-up found both files run on the same richer engine — more surface, same ~2–4% odds. Still open: the exact web address the pair loads at boot was not separately captured. (`notes/boot-parsers-1400.md` #9, `notes/secure-web-boot-1400.md`, `notes/secure-webdb-boot-1400.md`)
- **Checksum-aware fuzzing of the secure browser's crash-recovery (WAL) file (7 Dec).** The fuzzing found nothing in this path, but only because a blind byte-flipper almost never produces the checksums the file demands — the path was not *cleared*, just out of reach. Needs a generator that writes valid checksums. (`notes/webdb-fuzz-1400.md`)
- **Whether Sony patched anything in its 3.7.14 copy (7 Dec).** The engine was confirmed byte-exact to the public source by version and compile options, not by a full byte-diff of every function. (`notes/webdb-fuzz-1400.md`)
- **FreeType fonts.** Fuzzed offline but never tested on the console, because the fonts sit on a read-only partition that is hard to feed. (`notes/freetype-boot.md`)
- **The fsck `getdatablk` size source.** The route is open but this specific sub-part was never fully traced. (`notes/n1-rnps-fsck.md`) **A deeper audit of this route, including fuzzing the real `rnps_apps.img` file pulled off the console, was in progress at the time of writing** (worker `ps4-fsck-deep`) — not yet written up; treat the fsck route's odds (3–5%) as current but this specific follow-up as open.
- **A full function-by-function BinDiff of the kernels/ShellCore.** The 14.00 re-check used a pragmatic "new guard string" diff instead, judged good enough for *added checks* but not a complete function comparison. An exhaustive BinDiff of a specific module is a separate, larger job if ever wanted. (`notes/1400-recheck-and-diff.md`)

## Open questions worth settling

- **Can the Manx boot view load a page from a disk file alone (no server)?** This decides whether the best self-start route respects the owner's "no external device" rule. The first rig session answers it. (`notes/manx-exploit-plan.md`)
- **Which page does the boot web view actually load?** The web-cache forge planted marker pages to find out; not yet conclusively pinned. (`notes/web-forge-2.md`)
- **Is there a readable boot key via the SAMU crypto engine?** The sweep has tried HMAC on all slots and one tier of decrypts; many operations, request shapes and callers remain untried under the exhaustion rule. (`notes/samu-ccpsweep-1400-build.md`)
- **Which files does a cold boot actually read, across the board? — answered 6 December, with caveats.** Run 1 wasted a cold boot on a tool bug; run 2 produced a clean map of 16,751 entries. It surfaced two leads, one of which (the user registry `system.eap`) was **checked and set aside the same day**; the other (the secure web databases) stands at ~2–4%. Still unmeasured: whether files carry the "compressed" flag (the tool does not record it), and exactly which code read `system.eap` at +18 s. OC's earlier pfs-peek file listing is **invalid / inconclusive**, not a negative result — do not cite it. (`notes/boot-read-map-run-2.md`; see [What a cold boot reads](route-boot-survey.md))

## Settled or narrowed on 7 December

- **"Does a normal power-off leave the fsck image clean?" — answered by evidence, not proven by mechanism.** The checker's backup records were unchanged (in content, and byte-for-byte between the last two copies) across a normal boot *and* a hard-power-off boot, so it did not complete on either. Still unknown: *why* a hard reboot left the image clean (clean unmount, never left dirty, or 14.00 lifecycle), and whether a checker that started and crashed mid-run could look the same. The "plant a crafted dirty image once" reading is the working one. (`notes/rnps-fsck-evidence-1400.md` §8–9)
- **"Which process opens the two boot databases?" — answered from code, not yet from the open-file table.** The sandboxed web process (uid 1), not the root UI process. The last link, proof of which process holds the open file handle, needs 14.00 file-table offsets the snapshot tool does not yet have. (`notes/webproc-snap-1400-run1-result.md`)
- **"Is the boot browser process resident, or a boot-only throwaway?" — resident.** Seen alive at idle in two independent ways. Still unconfirmed: that its live state *during* the boot window matches, which needs a run timed to a cold boot.
- **"Does a disc launch wake a new secure module?" — no.** Settled by two recordings.

## Where the notes disagree (contradictions, resolved and open)

- **7 Dec — "read the kernel log to answer the fsck question" (withdrawn).** The 6 Dec fsck note named the message-buffer read as the cheapest safe step. It was tried three times and cannot work structurally; the superblock-backup comparison replaced it. Both notes are kept. (`notes/rnps-fsck-when-1400.md` §6 vs `notes/rnps-fsck-evidence-1400.md`)
- **7 Dec — the snapshot tool's summary once said "strict W^X" when it had measured nothing.** Run 2 recorded zero memory regions (it refused to guess) but the auto-summary printed a positive W^X line. Fixed: a run that measured nothing now says "UNKNOWN". Run 3, which measured everything, is the real answer.
- **7 Dec — the first disc-launch note over-counted the disc's extra work.** It listed authmgr 0xE and two key-manager calls as disc-launch traffic; the clean 60-second capture showed they only appeared because the disc had been opened twice. The long-capture note corrects it.
- **7 Dec — the first read/write reading of the `/dev/driveauth` calls was backwards.** Reading the kernel code showed which size field is "bytes sent to the chip" and which is "bytes sent back"; the table was corrected.
- **7 Dec — a "stale hash" in a build record.** The review of the lighter flash-check found the build note quoted an out-of-date hash for one script; the actual reviewed bytes were bound instead and the note was corrected. No tampering.

- **regmgr-audit vs regmgr-ufs (resolved).** An early note (`regmgr-ufs.md`) described the overflow mechanism differently from the find (`regmgr-audit.md`). The independent verification (`rega-verification.md`) settled it in favour of the audit's reading; both are kept.
- **"The secure processor never answers / kexec always hangs" (withdrawn).** For a time the record said 14.00 SAMU calls always hang. This was traced to a bug in **our own tools** (reading an argument from the wrong slot), fixed and proven in run 8 on 4 December; ring-0 runs have been routine since. The old reading is explicitly withdrawn. (`notes/kexec-argfix.md`, `notes/1400-recheck-and-diff.md`)
- **The 4 December highlights digest had an over-optimistic SAMU line** ("every call hung, all payloads on hold") that the manager corrected after a spot-check. The corrected version is in `notes/highlights-20261204.md`.
- **"Does the registry trigger re-fire every boot?" (resolved, 5 December evening).** The 14.00 re-check had first read as if 9.00's self-repair had been removed, which would have meant persistence. A closer trace found the repair had only been **moved** into a separate helper function, called the same way; the bug is still one-shot, not every-boot — but only after a successful rebuild-and-save completes (a crash or power-loss before that save could leave the trigger live for another boot). Settled entirely offline, no console contact, nothing planted. See [Registry](route-registry.md) and `notes/rega-refire-1400.md`.
- **libjpeg version 9b vs 9c (resolved).** An early note said 9b; binary pinning corrected it to 9c. (`notes/libjpeg-version-pin.md`)
- **A once-closed route re-opened.** A route was once recorded "closed" on a kernel-log refusal whose origin had not been traced; this prompted the owner's **attribution rule** (no closure on an untraced refusal) and **exhaustion rule** (no closure until the whole input surface is tried). Several earlier closures/parks are being re-examined against these. (`notes/work-allocation-5dec.md`, `notes/verdict-audit-5dec.md`)

## Where the record is thin

- **Odds figures are judgement calls, not measurements.** Every per-cent in this wiki is a researcher's estimate. Treat them as rough.
- **A "read at boot" timestamp tells you a file was opened, not which code parsed it.** The survey's first reading of `system.eap` as the Candidate A path was wrong and had to be corrected from the kernel code. Read-times are also recorded lazily (good to tens of seconds).
- **Entropy/ASLR figures come from only 3 boots** — the independence of the slides is solid, but the exact entropy numbers are extrapolated.
- **Some recovery runbooks were written on 9.00 and not re-verified on 14.00** — notably the HDD wipe-as-new bank labels (`notes/IF-STUCK-1400.md` says to run `inspect` and trust the tool's type-GUID checks rather than the 9.00 labels). The 9.00 Sony backup has **not** been tested restoring onto 14.00. See [Safety & recovery](safety.md).
- **The console's `/user/appmeta` on 14.00 was not re-verified against the 9.00 icon copies** — so recovery prefers *deleting* a planted test file over trusting a 9.00 copy.

## Smaller open threads from 7 December

- **The lighter flash-check has two non-blocking conditions still open for unattended use:** a missing test that the wrapper itself keeps the lock when run on its own (a guard whose removal would not crash, so the suite cannot see it), and a lock-path coupling that should be fixed and reviewed. Attended use is approved; unattended is not. (`notes/nor-redesign-1400-review.md`)
- **Which part of GoldHEN wears out?** The long-run stalls point at GoldHEN's FTP service, but the flash-read path itself cannot be excluded from the logs alone. The lighter check halves flash reading; whether that fixes the stall is unproven.
- **The disc recorder missed twice** because the game was not actually launched (and then was being reinstalled) — a timing problem, not a tool problem. The clean capture is in hand.
- **The armed "declared header size" series and the "over-long answer" probes are exhausted for the exact shapes tried only** — not a closure of the secure-processor route.
- **The chip's registered-content-ID list is empty on the boot measured**, so there is no needle to search for on that boot; whether it is the same on other boots is not known.

## Routes not fully exhausted (per the owner's rule)

Under the exhaustion rule, these are **not closed**, only "refused for the case tested":
- **authmgr / Option M** — refused for the zero-content-id request only; content-id-filled requests, the second function step, and F01/other modules remain.
- **The crypto-engine sweep** — HMAC exhausted across slots, but other operations (CBC/ECB, CMAC, multi-chunk), request shapes and callers remain.
- **The module loader protocol probes** — class-2 probes done; the most aggressive underflow (U5) is held pending a code-level safeguard.
