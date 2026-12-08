# Route: the secure processor (SAMU)

*Page written 5 December 2026, updated the same evening and again 6 December (overnight results; then the rest-mode observer's failed run, the byte-flip fuzzer and the disc-launch plan) and 7 December (the fuzzer's results, the disc launch recorded, a pile of refusals). Status: **open** — this is the route to **true custom firmware**, the harder goal. Honest odds: about **1–3% over months** for a full break; a code-execution foothold on SAMU is the first milestone worth chasing, at ~5–10%. By far the most-worked route in the project.*

## What SAMU is (recap)

SAMU (Secure Asset Management Unit) is a small, walled-off security processor inside the main chip. It holds the console's cryptographic keys, and it is the thing that **checks Sony's signatures** before any startup software runs. The main CPU — even with full GoldHEN kernel control — cannot read inside SAMU or see its keys; it can only **send SAMU requests and read the answers**. See [How the PS4 boots](how-ps4-boots.md).

Because we cannot read SAMU's code or keys, and cannot forge Sony's signature, the only software way in is a **bug in SAMU's own code**, reached through the requests it accepts. Everything on this page is about probing those requests to find such a bug.

## Why it is the route that matters

A self-starting jailbreak (the registry, web view, etc.) gives another jailbreak — useful, but the owner already has one. Only breaking the signature chain gives **true custom firmware**. The project's "goal gate" (5 December) says every package must state how it changes the odds of that goal; the two things that can move it are (1) SAMU's module loader, whose every input byte we control, and (2) the boot chain's other runtime parts (the EMC chip first). See `notes/work-allocation-5dec.md`.

## What we can and cannot observe

There is **no emulator** for SAMU — its code has never been read. So we work differently from the EMC chip (which does have an emulator). For SAMU we can only observe:

- the **module bytes** the main CPU serves to SAMU when it loads a signed module,
- SAMU's **read requests and status replies**, and
- (new, 5 December evening) the main CPU's **own outgoing requests** to SAMU during ordinary use, not just during a module load — see "the send-side recorder" below.

From traces of those, the team built a **host model**: for each module, what the loader asks for and when, so a ladder of experiments can be predicted before any console run.

### The send-side recorder — the first live recording of the SAMU "conversation"

Everything above is about one specific conversation: the main CPU loading a signed module. There is a second, much busier conversation running throughout ordinary use — the main CPU asking SAMU to run named functions and crypto jobs — that no tool had ever passively recorded. On 5 December evening, Claude built and ran a passive, read-only recorder for it:

- **v1 (first attempt): failed closed, safely.** Before writing anything, the tool checks that the small patch it needs to plant is close enough, in memory, to jump to from the code it is watching. This time it was not — about 508 GiB away, far outside the ±2 GiB a single jump instruction can reach — so the tool refused and installed nothing, exactly as designed. Nothing was learned, but nothing was risked either (`notes/samu-sendobs-1400-run-1.md`).
- **v2 (fixed, same evening): worked.** A small change ("stepping-stone" code placed in dormant, never-executed padding already inside the kernel) let the patch reach regardless of where its scratch memory landed. It ran a 120-second passive window, recorded **22,058** main-CPU-to-SAMU calls (keeping the most recent 2,048 — the window is short relative to how busy this channel is, which is new information in itself), and restored every byte it had touched. Nothing was written to flash; the kernel's code measured identical before and after (`notes/samu-sendobs-1400-v2-run-1.md`).
- **v2w20 (6 December): the first complete recording of one game launch.** the owner asked for a shorter window and a bigger buffer so nothing rotates out — "record for 20 seconds, and I load The Playroom." With an 8,192-slot buffer and a 20-second window it caught the **entire** launch: **4,419 calls, nothing lost, nothing dropped**, over an active burst of about 9.5 seconds. Clean install and byte-exact restore, as before (`notes/samu-sendobs-1400-v2w20-run-1.md`). One rough edge: the on-console log file this run wrote was cut short by a size limit partway through its human-readable dump — not a problem with the run itself (the real capture file was complete and whole), just an inconvenience for reading the log directly. A follow-up build, **v2w20b**, fixes exactly that (a userland-only change to how the summary is written out; nothing about the install, the capture or the restore changes) and has been independently reviewed GO, but has **not** been sent — the existing v2w20 binary already did its job.

**What the recordings mean (offline analysis, no new console run).** Working out exactly what each recorded call did turned a wall of numbers into a plain, and reassuring, picture:

- **The main CPU's crypto engine is almost entirely doing one keyless job: unzipping.** Of the crypto-engine calls, about **99%** are zlib *decompression* of 16 KiB blocks — not encryption or key work. The reason matters: **the actual decryption happens inside the secure processor, where we cannot see it, and the keys never cross onto the main CPU.** So the idea of "watch the keys by tapping the main CPU's crypto engine" is a dead end — now confirmed from real data, not just from reading the code (`notes/samu-sendobs-1400-v2-analysis.md`).
- **A game launch is ordinary program authentication.** In the complete Playroom capture the system authenticated **222 signed files** (one "verify header" and one "finalise" each), decrypted their pages block by block, and spawned **no** new secure module — launching a built-in app is steady-state traffic, not anything exotic (`notes/samu-sendobs-1400-v2w20-analysis.md`).
- **The last unnamed message types are now named, and the second secure module is confirmed.** Three low-frequency message types we had not identified turned out to be routine setup and licence plumbing: one is the authentication module announcing, at the start, the functions it is about to use; the other two belong to the **key manager** module — one sent by the system UI, one issued by the kernel itself. Matching these against the kernel code also **confirmed** that the "second module" seen talking in these traces is the key manager (previously an educated guess). None of it is a new way in: the replies are clean, and the messages carry pointers and handles, not keys.
- **The one spot of real keyed crypto in a launch is a licence check.** About four seconds into the Playroom launch the system UI ran a short burst of keyed hashing and encryption over tiny buffers while talking to the key manager — a content/licence verification, separate from loading the game's code, and the encryption uses a key *handle* whose bytes the main CPU never sees.

The honest bottom line: these recordings **complete and tighten the map and remove a guess, but open no new door.** They also surface a part of the conversation the "ladder" below has never touched — what the two resident secure modules (authentication and key manager) are *asked to do* at runtime — but on the main-CPU side that surface carries clean statuses and handles, not key material.

This is a different, complementary line of work to the "ladder" below: the ladder **asks** SAMU specific questions during one module's load; the recorder **listens** to what the system asks it anyway, during ordinary use.

## The experiments (the "SAMU ladder")

The work is organised as a ranked ladder of experiments, each a small, reviewed probe. The main lines:

### Module loader — how SAMU reads a module

The most promising surface: the back-and-forth as SAMU reads a module to verify it. A kernel thread of ours can **serve SAMU every byte it parses** and the loader accepts it as stock. Findings so far (overnight into 5 December, all clean, NOR unchanged):

- A module with a **bad magic number** is refused after SAMU's first 16-byte read.
- The **9.00 copy** of a module is refused after the header and metadata — there is a **version floor** (you cannot simply feed an old module).
- **No "double-fetch" bug exists.** A double-fetch is a timing bug where a value is read twice with a chance to swap it in between; a rest-mode trace of the loader found every module load reads strictly forward, never re-reading — so that idea is **refuted** (`notes/samu-trace-results.md`).
- **Protocol and underflow probes (R9, R12, R1A/B/C, U2, U3).** These feed the loader odd replies — a wrong tag, a failed seek, delayed reads (200 ms, 2 s, 20 s), and underflowing lengths — to see if any confuses it. Run on the console 5 December with the owner present (OC's runs OC-03 through OC-10, logged as OC updates 346–361 in `notes/glm-updates.md`): all were **tolerated or cleanly refused**; none produced corruption. One probe (U5, the most aggressive underflow) was **held back** because its "stop at the first oversized read" safeguard was operator-only, not enforced in code. **Fixed and re-reviewed 6 December:** the stop is now something the code itself does — on the first oversized read it hands back an empty, well-formed answer and ends the run tidily, instead of relying on a person watching the screen and powering off in time. Only the one changed probe's binary differs from the original tool (confirmed byte-for-byte for the other 53); independently reviewed GO. Still **class 3**: built, reviewed, **not sent** — it needs the owner's explicit per-run go and him at the console, as before (`notes/samu-shadow-r1400-build.md`, `notes/samu-shadow-r1400-u5stop-build.md`, `notes/samu-shadow-r1400-u5stop-review.md`).

### authmgr / "Option M" — asking SAMU to load a genuine module directly

This asks SAMU's authentication path to load a **genuine, signed** boot module directly, bypassing the main CPU's own header check, to measure what SAMU accepts. Run on the console 5 December (OC's run OC-02, OC updates 344–345), against the **key-manager** module: a zero-content-id request was **refused** (`fn1_status = -22`). Importantly, under the project's "exhaustion" rule this is recorded as **refused for that one case, not the route closed** — content-id-filled requests, a second function step, and other module classes remain untried (`notes/samu-authm-1400-build.md`, `notes/samu-authm-1400-review-2.md`).

**Why that refusal is believed to be faithful to how a genuine request would behave (checked 6 December).** An offline analysis first argued the refusal was faithful because no request had ever been seen carrying a "content identifier" field at all. A review checking that argument against the complete-launch recording (above) found the supporting claim **partly wrong** — 7 of the 222 files verified in that recording *do* carry one. The actual, better reason the refusal is still faithful: the kernel code shows a content identifier is only ever attached to a request if that image's own identity has separately been **registered** first, through one specific, distinct command — and the key-manager module (a system component, not purchased content) is never registered by any normal path. So building a version of this request with a content identifier filled in would be artificial, not more faithful, and was correctly **not built**. (`notes/samu-authm-contentid-1400.md`, `notes/samu-authm-contentid-1400-review.md`.)

**A second genuine module, built for the same question (6 December, not sent).** A new copy of the OC-02 tool was built pointed at a **different** genuine, signed system module (the secure kernel image) instead of the key manager — the one other question on this surface that had not been asked. It is expected to be refused the same way (the note puts it at roughly 99.7% likely refused, ~0.3% an unexpected accept), and if it is accepted the tool deliberately **stops and reports** rather than going on to ask for anything further. Built, independently reviewed, **not sent** — OC owns sending it with the owner's go (`notes/samu-authm-1400-f01-build.md`, `notes/samu-authm-1400-f01-review.md`).

### Module rollback — serving an older signed module

The idea: for one load, point the loader at **bank B's genuinely-signed firmware 8.00 copy** of a module, to test whether SAMU will accept an older-but-validly-signed module (a "version floor" probe). Rated **10–20%** for acceptance before it was paused. The tool is built and reviewed but needs the owner's go and a verified NOR restore first (`tools/samu-rollback/`, `notes/samu-base-1400-build.md`).

### Crypto-engine key-slot sweep (CCP)

SAMU's crypto engine (CCP) has many **key slots**. The sweep asks the engine to do operations (HMAC, AES, XTS) against each slot, to learn which keys are reachable and whether any boot key can be read or misused. Rated **5–8%** for finding a readable boot key. Run extensively on the console 5 December:

- An HMAC sweep covered **326 slots**: 258 answered, 83 refused, one odd status. HMAC is **refused on the boot/master slots and the flash slot** but works on many main-CPU-managed slots. Several groups of slots share results (key aliases, not boot keys).
- A tier-4 decrypt run (AES/XTS on specific slots including boot slots), run 5 December as OC's run OC-12 (OC updates 364–365), all returned "refused" (`-13`). Recorded as **measured cells, not a route closure** — other operations, request shapes and callers remain untried under the exhaustion rule.
- A twelfth-run dry rehearsal of the sweep (OC-11, OC updates 362–363) and a first "clean room" rehearsal of Option M (OC-01, OC updates 342–343) both ran clean beforehand, as did a loader-probe rehearsal (OC-03, OC updates 346–347) — each confirming the live request shape and plan before the armed run that followed it.

### /dev/diag and register probes

Smaller probes of a diagnostic gate and SAMU's registers, to find an observation channel. Various builds exist; some hung the console early (traced to our own argument bug, since fixed) and were redesigned with bounded waits (`notes/samu-diag-1400-v2-build-2.md`, `notes/samu-gate-1400-build.md`).

## 6 December, later: three more tools, one failed run, one prepared plan

**1. The module-I/O observer, tested through rest mode — a failed run (OC-18), honestly reported.** The passive observer for the module-loading conversation (`samu-obs`) had run cleanly in its ordinary modes. A new "rest" version was meant to watch what the secure processor is asked to reload when the console goes into rest mode and wakes again.

- **Review (offline, Claude): GO with conditions.** The rest-specific code was found sound, bounded and passive. It named one risk that could not be settled offline: how 14.00's suspend path treats a sleeping kernel thread belonging to a user process. Worst case stated up front: a failed suspend or a panic at suspend/resume — a reboot; nothing written to flash; a cold boot comes up stock. Also noted: a possible "captures nothing" result was acceptable.
- **The runs (OC, the owner at the console).** The dry and idata (three stock module loads) versions ran clean first. Then the armed rest version loaded cleanly — and then **it went wrong in exactly the way the review's residual risk described**: the owner saw a long "please wait", a full power-off instead of rest, and GoldHEN inactive. After a normal power-on the console reached the home screen on its own. **No final capture exists** — only the initial armed log.
- **What we know about the damage:** error history shows a generic crash; the console's crash reporter cleaned up records for a system-core process, so a **crash of a system process is associated with the failed resume**, but no fault address survives. The "best explanation" is 14.00's suspend handling of our sleeping thread; the exact fault is **unproven**.
- **What it wrote:** the tool itself was RAM-only. But the console's *own* error logger wrote 153 differences (as measured against the known image) in the flash's **settings-store (NVS) error-log area** — all inside the normal bookkeeping region, with the boot images, selectors and core OS untouched. See [Safety & recovery](safety.md) for how this changes the "never written" statement.
- **Status: closed for this version — "do not rerun without redesign and a new review."** The rest-mode observation question itself is still open.

**2. The byte-flip fuzzer (`samu-shadow-fuzz-1400`) — reviewed, then started.** Where earlier probes needed a rebuild per mutation, this one reads a tiny job file from the hard drive and flips **1 to 8 bytes** of a copy of one genuine signed module before feeding it to the secure processor.

- **Review (offline, Claude): GO with conditions, no blocking defect.** Rebuilt byte-for-byte from an independent tree; the part that actually talks to the chip is the *identical* code already reviewed; every job is checked in software before anything is spawned (14 deliberately broken jobs all caught). The job can only touch four *content* areas (magic, key/program type, signature, segment contents) — never a length or table field — which was proven by 39 adversarial cases, so it cannot make the chip read off the end of a buffer.
- **Worst case is unchanged from the probes the owner already approved:** a reply the chip dislikes could freeze it — a full power-off — and that job must not be repeated. The conditions are about process, not code: the owner's explicit go and presence per run, each run's exact job announced, `payload.lock` held; and the automatic multi-job "runner" is design-only and **must not be used** until separately reviewed.
- **Where it stands:** OC ran the dry version clean (all 27 checks passed, no job read) and then **announced one armed run with one specific job** — a single byte changed in the signature-covered segment area. **No result for that armed run was in the record when this page was written.** (Update 7 Dec: it was refused like every job since; see the 7 December section below.)
- **A caveat tied to the rest run:** a rejected job could, if it crashed a system process, make the console's own logger write the same kind of harmless NVS bookkeeping seen in OC-18. The tool itself writes no NVS.

**3. The send-side recorder, v2w20b — reviewed, and a disc-launch run planned (not run).** The v2w20 recorder's only weakness was a log that could be cut off before its summary lines. v2w20b changes **only** the userland report (bounded to ~480 event lines, summary printed last); an independent delta review found **GO, zero critical/high/medium findings** — the ring-0 code, installer, record layout and before/after kernel check are byte-identical to the version that already ran cleanly. A plan now exists to use it once, **with the owner's go**, to record what the send side does while launching a game from an **old retail disc** (installed fully first, so only the launch is recorded), for comparison with the installed-title launch already captured. This is a passive observation of a normal disc-game launch — unrelated to the closed "disc as a boot trigger" route ([Disc](route-disc.md)). **Status: prepared, nothing sent, awaiting the owner's go** (no output folder exists yet).

## 7 December: ~290 refusals, a disc launch recorded, and two ideas ruled out

**The byte-flip fuzzer ran at scale — and every job was refused.** After the first attended campaign (the owner watching, 09:22, clean) and the owner's "continue", OC ran batches of 8, 16 and then 64 jobs, serialized, each with a fresh dry run, upload and read-back, two stock-module control loads, a kernel-code before/after check and a flash check. About **290 jobs** in all (plus two hand-picked single-byte jobs) were refused with the same clean error, and every control, restoration, kernel-code and flash check passed each time. No mutation was accepted; no plaintext appeared. The refusal comes in a few "shapes" that depend on what was changed: a changed **magic number** is refused after the first read, a changed **key/program type or signature** after the second, a changed **segment** after the fourth, and the two hand-picked edits in the *second* and *final* segments were refused after the fifth and sixth reads — which **maps how far the loader reads before saying no: it takes in the entire image first**, so a change anywhere is consumed and checked. This is a useful measurement, not a route closure: each refusal covers the exact mutation tried.

**The "declared header size" series (OC-31 to OC-35, the owner at the console) — all refused the same way.** The main CPU tells the chip how many header bytes to look at. The series sent the genuine header (0x2F0 bytes) but declared 0x2F0 (the genuine control), 0, 0x10, 0x2F8 (8 over) and 0x1000 (the full slot). All five got the identical refusal, with a clean release of everything borrowed and no plaintext. These exact shapes are measured; the route stays open for other shapes.

**The "over-long answer" probes (R3b and R4, the owner's explicit go at 10:18) — all rejected.** Here the tool serves the chip's own requests for module data with *more* bytes than it asked for, ending in marker bytes so any overflow would show. Four probes on the first read (0x40, 0x100, 0x400, 0xFE0 bytes) and one on the second read (0x3C0 bytes) were each rejected right after that read, with no freeze, no crash and everything restored. No silent overflow is claimed. This exhausts the reviewed read-1 sizes, not every conceivable shape.

**Registered-content-ID snapshot — an empty list.** A read-only snapshot of the kernel's list of registered content IDs found it **empty** on that boot (so there is no "needle" to compare against on that boot). The earlier-corrected model stands: the list's keys are packed content IDs, not per-segment digests. This measures one idle boot only.

**The disc-game launch, recorded (OC-47, then OC-53).** A passive, nothing-changed recording of what the main CPU asks the chip to do while a game is launched from an old **disc**, compared with the installed-game recording (The Playroom):

- **No new secure module is spawned**, exactly as for the installed game — authmgr (signatures) and key manager (licences) were already running. The idea of "a disc-auth module we could attack" is **false**.
- The first capture (20 s) had been muddied: the disc was opened once before the recorder started and again inside the window, and the last event was cut off. Two retries (OC-49, OC-50) captured nothing because the game was not actually launched (the second time it was being reinstalled). The fourth, a clean single 60-second launch (OC-53, 3,902 events, none dropped), settled it.
- **A disc launch does about twice the keyed crypto** (24 vs 12 calls) and uses two extra authmgr calls, **0xB** and **0x15**. The earlier note had also counted authmgr 0xE and two key-manager calls as disc traffic; the clean capture shows those came only from the close-and-reopen. The announce at the start lists authmgr functions 1–6, but 3 and 4 never fire — a capability list, not a promise.
- **0xB is a numbered "property" dispatch** (eight selectors, each with a fixed set of field sizes, identical across two runs). Kernel code shows it comes from a real device driver, **`/dev/driveauth`**, the disc-authentication path, and that the driver **checks the caller's privileges first** — so it is **not** a free lever for ordinary programs. The first draft's reading of which fields mean "bytes in" and which "bytes out" was **exactly backwards** and has been corrected.
- Every call returned a clean OK and carried only handles, sizes and addresses. **No key and no code crossed to the main CPU. No bug, no lever** — and no console action is recommended, not even a "safe read" of the write-shaped selectors.

**An idea ruled out by the code: feeding a genuine second-format module to the stock header checker.** After getting past an earlier gate, the kernel would look up a key at a fixed address ~0x38000 bytes past a 0x4000 buffer — foreign memory, not bytes the request supplies (the image content is capped at 0x1000). The request cannot choose the key, nothing returns to the caller, and the worst realistic outcome is a crash or a silent no-op identical to the zero-content-ID case we already measured. A probe would only reveal per-boot heap luck at brick risk, so **the note says plainly: do not probe it.** (Faking a small header that aims the read back at controlled bytes would be a different, separate path, and would still only control the chip's *inputs*.)

**What did not change:** no SAMU memory-corruption bug has been found; nothing is closed outright; the full-custom-firmware odds stay at **~1–3% over months**, and a SAMU code-execution foothold at ~5–10% is still the milestone worth chasing. See [Findings](findings.md) for the same results in short form and [Safety & recovery](safety.md) for the two service stalls that interrupted the long campaigns.

## What we found, honestly

- **SAMU answers our requests reliably** (once our own tool bugs were fixed) — the channel works, runs are routine, and nothing has bricked. Even ~290 fuzz jobs, a header-size series and five over-long-answer probes on 7 December produced only clean refusals.
- **Every genuine attempt to confuse the loader has been refused or tolerated cleanly.** No memory-corruption bug in SAMU has been found yet.
- **Two ideas refuted:** the double-fetch/TOCTOU bug (loader reads strictly forward) and the zero-content-id authmgr request (refused by SAMU itself).
- **Nothing closed outright.** Under the owner's "exhaustion" rule (5 December), a route is only closed when its whole input surface is tried; refusals so far are recorded as "refused for this case; remaining variants: …". So authmgr, the crypto sweep and the loader are all still formally open with named untried variants.

## The honest endgame

Even code execution on SAMU would not by itself re-sign firmware (the signing key is not on the console). The value of a SAMU foothold is as a capability and a stepping stone. The full custom-firmware odds stay at **~1–3% over months**; a runtime code-execution primitive on SAMU (~5–10%) is the first real milestone. The notes are candid that this is the hardest part of the hardest goal.

## The attribution and exhaustion rules (important)

Two rules from the owner govern how this route is recorded, both learned from a mistake (a route was once marked closed on a refusal whose origin had not been traced):

1. **Attribution:** no route is recorded closed on a refusal unless we can say **which check produced it** (the main CPU, a GoldHEN hook, or SAMU itself). "Unknown origin" is written as such, with the next test named.
2. **Exhaustion:** a route is closed only when its complete input surface has been tried, or a proof covers every remaining case. An estimate is not exhaustion.

These make the SAMU record deliberately conservative. See `notes/work-allocation-5dec.md`.

## Key notes in the repository

- `notes/samu-protocol.md`, `notes/samu-ladder-map.md`, `notes/samu-surface-1400.md` — the protocol, the ladder, the 14.00 surface.
- `notes/samu-trace-results.md` — the refuted double-fetch idea.
- `notes/samu-authm-1400-build.md`, `notes/oc-handover-20261205.md` — authmgr / Option M.
- `notes/samu-ccpsweep-1400-build.md` and its reviews — the crypto sweep.
- `notes/samu-sendobs-1400-run-1.md`, `notes/samu-sendobs-1400-v2-run-1.md`, `notes/samu-sendobs-1400-v2w20-run-1.md` — the send-side recorder (v1 refused safely, v2 the first live recording, v2w20 the complete game-launch recording).
- `notes/samu-sendobs-1400-v2-analysis.md`, `notes/samu-sendobs-1400-v2w20-analysis.md` — the offline decode of those captures (what each call really did; the launch timeline; the three newly-named message types).
- `notes/samu-authm-contentid-1400.md`, `notes/samu-authm-contentid-1400-review.md` — the content-identifier claim and its 6 December correction.
- `notes/samu-authm-1400-f01-build.md`, `notes/samu-authm-1400-f01-review.md` — the second genuine-module Option-M build (not sent).
- `notes/samu-obs-1400-rest-review.md` and `dumps/samu-obs-1400/oc18/` — the rest-mode observer review and the failed OC-18 run (see `notes/glm-updates.md` updates 375–383; read-only here).
- `notes/samu-shadow-fuzz-1400-review.md` — the byte-flip fuzzer review (OC updates 384–388).
- `notes/samu-sendobs-1400-v2w20b-review-1.md`, `notes/samu-sendobs-1400-disc-run-plan.md` — the v2w20b delta review and the disc-launch run plan.
- `notes/samu-shadow-r1400-u5stop-build.md`, `notes/samu-shadow-r1400-u5stop-review.md` — the U5 code-enforced stop (not sent).
- `notes/samu-sm-function-catalogue-1400.md` — the full reference catalogue of every secure-processor service function, what has been seen live, and what has ever been sent modified.
- `notes/glm-updates.md` OC updates 342–365 — the night's twelve numbered runs (OC-01 … OC-12) with their individual outcomes.
- `notes/glm-updates.md` OC updates 411–480 (7 Dec; read-only) — the fuzz batches and campaigns, the header-size series (OC-31..35), the over-long-answer probes (OC-38..43), the two service stalls and the disc captures (OC-47, OC-53).
- `notes/samu-sendobs-1400-disc-run-1.md`, `notes/samu-sendobs-1400-disc-long-run-1.md` — the two disc-launch analyses (the second corrects the first).
- `notes/samu-authm-0b-1400-map.md` — the `/dev/driveauth` call map.
- `notes/samu-smverify-oob-1400-analysis.md` — why the second-format-module idea is not a probe.
- `notes/fuz-incidents-1400.md`, `notes/nor-redesign-1400-review.md` — the service stalls and the lighter flash-check.
- `notes/cfw-verifier-analysis.md` — the boot-chain verifier analysis and the overall odds.
- `tools/samu-*` — the many SAMU tools (see [Tools](tools.md)).
