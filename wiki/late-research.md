# Late research: 7–8 December 2026

*Page written 8 December 2026. It continues the [Timeline](timeline.md) past the 7 December entries, covering the late-7-December work and everything through the morning of 8 December. As with the rest of this wiki, it repeats none of Sony's code, no request or reply byte sequences, no keys, no disassembly, no raw flash fingerprints, nothing unique to the owner's console, and no payload binaries — it describes what was done and what was learned, in plain but technically useful terms. Throughout, results are tagged by where they come from: **(console)** = measured on the real hardware, **(emulator)** = produced by the hardware-validated boot-chip emulator, **(offline)** = static analysis of dumps already on the server, **(inference)** = reasoning from those.*

This was a dense two days. Two confirmed bugs were pushed hard — the secure-processor module loader (via a long fuzz run) and the boot chip's HDMI overflow (via the "ring" ladder) — and both produced clean, well-characterised results rather than a break. The headline events were a 40-job fuzz campaign that refused every job, a boot-chip "ring" test that almost certainly worked but was mis-read by its own tool, a repeat run that refused at the safety gate and left the console provably unharmed, and a pile of offline analysis that closed one more hardware sliver and firmed up the odds without moving them.

If a term here is unfamiliar, see the [Glossary](glossary.md), [Boot chip (EMC)](route-emc.md) (for the "ring" and the M1/M2/M3 ladder), and [Secure processor](route-secure-processor.md) (for the module loader).

---

## 1. The NOR-v2 fuzz campaign — one bounded batch, every job refused

The secure processor's **module loader** is the surface where every input byte is ours to choose (see [Secure processor](route-secure-processor.md)). The "NOR-v2" fuzzer feeds the loader a copy of a genuine signed module with a few bytes flipped, one job at a time, and watches for anything other than a clean refusal — all while continuously re-reading the flash to prove nothing was written. "NOR-v2" is the hardened, read-after-only version of the earlier fuzzer whose long runs had twice worn out GoldHEN's FTP service on 7 December (the two "service stalls" on the [Timeline](timeline.md)).

**The final review and the written go (offline).** An independent reviewer re-hashed the tool, re-ran its full suite — **97/97 tests passed** — and independently mutation-proved the two safety-critical checks (the critical-region and lock-coupling guards) and confirmed the failure-path guard intact. The verdict was a **conditional** go, hash-bound to exact builds ("any change voids it"), for **exactly one** unattended batch and no more.

**The scope was deliberately tiny.** One campaign, **40 new seeds, 0x423 through 0x44A**, with both a count limit and a hard cap of 40 so a 41st job could not run. Historical incident seeds and every seed at or below 0x422 were forbidden (the tool does not itself skip already-run seeds, so pinning the start seed was the sole no-repeat guard). Mandatory preconditions, re-checked on the actual boot the batch would run on: a fresh restart with GoldHEN reloaded, then a this-boot dry run, a stock "P0" control load, and a full baseline flash read — only then the batch.

**The run (console).** After the preconditions passed on a fresh boot, the batch ran in about nineteen minutes. **All 40 jobs were clean.** Every armed trigger was **refused** (the loader's "no" status, zero bytes returned); both stock control loads succeeded normally; no modified module was ever accepted, no plaintext appeared, no custom-firmware primitive emerged.

**The read distribution is the one genuinely new measurement.** The 40 refusals split **34 / 5 / 1** across three refusal points — 34 jobs refused after the loader's fourth read, 5 after the second, and 1 (at seed 0x43F) after the fifth. That is consistent with the 7-December finding that **the loader takes in the entire image before saying no**: where the refusal lands simply tracks how deep the changed byte sits in the module. It maps the loader's reading behaviour precisely; it is not a route closure.

**Integrity (console).** Every job ended with a full 32-MiB flash read. The **boot-chain region's fingerprint was identical on all 40 jobs** (and identical to the known-good baseline); the settings-store (NVS) region was identical too; flash read latency stayed flat with no upward creep, and the FTP/kernel-log services stayed healthy throughout. Nothing was written to flash.

**Independent result review (offline): PASS.** A second reviewer regenerated all 40 jobs and matched their identities three independent ways (**40/40**), re-ran the approved scorer on every job log, and reproduced every status, control, restoration and integrity claim with zero surviving discrepancy. One honest caveat was recorded: the kernel-log captures for the run came back **empty**, so the positive "clean" finding rests on the payload's own end-of-run lines plus the flash and service health, not on log content.

**The approval is now exhausted.** All seeds through 0x44A are forbidden for any future fuzz start; any further batch needs a fresh attended cooldown, a GoldHEN reload, fresh preconditions, a fresh independent review, and an explicit new decision from the owner.

---

## 2. The boot-chip "ring" (OC-59) — strong evidence it worked, mis-read by its own tool

The boot chip (EMC) carries a confirmed heap overflow (see [Boot chip (EMC)](route-emc.md)). The agreed ladder to go from overflow to something observable is **M1 → M2 → M3**, and **M2** is "a 'ring': an observable header change that makes large replies fail cleanly until undone." The OC-59 run (console, 7 December, the owner present, display on) was the first armed attempt to place and read that ring on the real chip.

**What the physical evidence says (console + inference).** The run placed the ring and then read a graded series of replies back. Everything the ring model predicts happened: the staged register held the ring image at request time; the request reply matched the overflow-geometry model exactly; **every reply up to the ring's size limit was served normally**; and the **first and only** reply over that limit failed cleanly with exactly the status and the exact reply shape the ring is defined to produce. No fault, no timeout, no flash write. This is the usable "0x30 shape" of the ring, and the chip behaved as designed.

**But the tool reported "ring not present."** This was a **false negative**, and the cause is worth stating precisely because it is a lesson, not a defect in the chip. The observation read came back through the kernel's messaging query, which returned a code of **5**. Independent offline disassembly of the 14.00 kernel confirmed what 5 means: *a complete reply arrived, its length and checksum validated, but the reply carried a non-zero completion status* — here, the ring's own "reply too large" status. That is categorically different from a timeout, a transport error, or a corruption. The tool's **fail-closed rule** treated any non-zero query return other than the timeout code as a generic error and classified the read as "nothing there," so it declined to read a reply that in fact matched the ring byte-for-byte.

**Why the model had not anticipated it (inference).** The boot-chip emulator models the chip's *firmware* reply generation — it produces the right reply bytes — but it did **not** model the kernel wrapper's translation of a non-zero reply status into a non-zero function return. So the offline model had implicitly assumed the query would hand that reply up with a return of 0. The real kernel returns 5. The gap was in the host model's coverage, not in the hardware.

**Honest status.** This is **not** promoted to a declared "clean M2 success." The tool fail-closed and did not self-certify, and this particular run lacked a same-boot control of the larger read to anchor the negative. Equally, it is **not** a route failure: the route produced exactly the designed ring behaviour and sits one classification rule away from reading it correctly. Recovery was the AC power-cycle that had already been planned — the ring is RAM-only and was left in place by design (no undo was run), so a menu restart would have been the wrong move; cutting AC power rebuilds the chip's reply pool. No flash write was indicated.

---

## 3. The corrected classifier — independently reviewed, then validated at OC-66

The fix for the OC-59 mis-read is small and lives entirely in the tool's **classification and observation**, never in the hardware or the overflow geometry. The corrected tool recognises the "return 5 + the exact ring reply shape" combination as a valid completion — a distinct ring class — while keeping **fail-closed for everything else** (timeouts, not-ready, busy, transport and checksum failures all still stop). The emulator and replay models were updated to represent the return-code translation that OC-59 exposed.

**Independent review (offline): technically sound → conditional technical go.** A reviewer rebuilt the tool byte-for-byte from a clean copy, confirmed the parts that actually talk to the chip are **byte-identical** to the retired original (only the classification differs), re-derived the kernel return map from the dump independently, and re-ran the suites clean: the host tests in both modes, a replay check, a **59/59** mutation sweep (0 missed), and the reviewer's own adversarial classifier harness confirming the fail-closed whitelist. The emulator's "intruder" tallies were unchanged from the original. A conditional **go** was recorded — **but no run was announced or authorised**, and the undo and ladder steps stayed excluded.

---

## 4. OC-65 — the re-run refused at the safety gate, and the console is provably unharmed

On the morning of 8 December, with fresh controls and an explicit class-3 decision, the corrected ring experiment was run as **OC-65**. Its important result was a clean refusal before the overflow request.

**The technical finding (a clean refusal).** The armed ring ran **once** and **refused cleanly at the staging gate**: the tool staged a value into a register, read it back, saw the **original** value rather than the staged one, and therefore **stopped before issuing any ring request** — exactly as the gate is designed to do. No ring was placed, no overflow occurred, no M2 was reached.

**The favoured cause (console + inference).** OC-59 and OC-65 sent bit-for-bit the same staged message; they differ only in whether the register *committed*. The evidence favours the staged write being **gated off because the HDMI output was in standby overnight** — the register in question is only committed while the HDMI output is active. OC-59 ran with the display on (committed); OC-65 ran after an overnight idle (not committed). A kernel-side timing interleave is a less-likely, not-fully-excluded alternative; a wrong register map or a transient bus error were rejected (the statuses were clean and the reads were correct). The practical lesson added to the gate conditions: **the display must be active for the staged write to commit**, or a class-3 run is spent on a guaranteed refusal.

**Integrity (console, offline-verified).** An independent diff of the flash before and after the run found it **byte-identical across the full 32 MiB**. After the recovery AC cycle, the flash showed ordinary boot-cycle changes confined to the NVS housekeeping range, with the critical boot-chain fingerprint still known-good. The AC cycle was hygiene, not a recovery need. No automatic retry was permitted; the later OC-66 attempt required a display-active precondition, a fresh gate-aware review and a new owner-present decision.

---

## 4A. OC-66 — the first formally clean M2

With the display visibly active, a fresh gate-aware review and a new owner-present class-3 decision, the same corrected RING binary was run once as **OC-66**. This time the staged write committed and the gate passed. One request was sent; the request reply matched the geometry model, the after-check and all smaller replies succeeded, and the observation produced the exact ring reply through the kernel's expected return-5 path.

The corrected classifier reported **`RING_VIA_RET5` and `RING PRESENT`**. The register was restored and verified, and full pre/post flash images were byte-identical. AC recovery then completed with boot/CoreOS intact and ordinary boot differences confined to NVS.

This is the project's **first formally clean M2**: the chip's allocator obeyed the staged neighbour header and the corrected tool recognised the result on hardware. It remains a **runtime** measurement, not persistent CFW, not a signing capability, and not evidence that modified firmware would survive a cold boot. OC-66 also does not authorise M3 by itself; M3 still required its own owner-present decision and fresh dry run.

---

## 5. M3 — from emulator package to hardware FIRED

M3 is the third rung of the ladder: a **fake block planted inside our own request** that exposes where the allocator wrote, read back through a large kernel message. It is **one-shot by design** — no undo, no pool restore, and a **mandatory AC power-cycle** afterward is part of the design, not an afterthought. By construction it writes no flash, no NVS, no syscon and no code memory, and it carries no code-execution, memory-scan or update-path step.

**Built entirely offline; the console was never contacted.**

**Proven on the real-firmware emulator (emulator).** The sequence **fired** after seven pool histories with the exact expected signature; its control case did **not** fire; a 196-run intruder/interleaving sweep all fired cleanly; ten late-message runs were served or error-replied; and across all of it there were **zero** flash, SPI, error-record or boot-region writes. The host build passed under the memory and undefined-behaviour sanitisers; the mutation suite caught **38/38** (0 missed); a whole-run replay reproduced byte-for-byte; and the kernel-level closure is minimal (a query plus thread create/exit, nothing exotic).

**Independent review (offline): technically sound → conditional technical go.** The reviewer reproduced the binaries byte-identically, re-derived the kernel return semantics and the chip-side call sites from the dumps, and re-ran everything clean, adding their own adversarial mutations (including a deliberately "return-5-accepted" mutant and a "missing-AC-line" mutant — both caught). Two honest caveats were kept front and centre: the emulator's M2/leak contents are **host-model stand-ins, not firmware-replayed**, and the bounded sweep **did not land on the larger-reply HardFault trap and does not claim to eliminate it** — so the unconditional AC cycle stands. At this point the package was still unrun.

**The gates for any M3 hardware run** are the strictest in the project: M1 plus a **formally clean M2** (now supplied by OC-66, not by OC-59 or OC-65), the owner present with a new M3-specific class-3 go, the **HDMI output active**, a fresh dry run then exactly one armed send, no other boot-chip traffic, a mandatory AC cycle after any outcome, and a full log/record/flash capture. The residual unknowns that can only be settled on hardware are stated plainly: the one-shot/no-undo nature, the register restore being cosmetic, and the pool-to-kernel integrity, the window length and the task interleaving.

---

## 5A. OC-67 — the M3 mechanism works on hardware

After OC-66 supplied clean M2, OC-67 ran the reviewed M3 sequence once with fresh controls, an exact dry plan, the display active and a new owner-present class-3 decision. All ten exchanges completed without a timeout. The gate, trigger, after-check and register restoration were clean; the fake-header request and over-read pair each ran once.

The over-read showed the required pool-5 split pointer, FREE marker and stale reply header. The fail-closed classifier therefore reported **M3 FIRED**: a request had chosen where the chip built its reply, and the allocator's own stores were visible outside the reply pool. Full pre/post flash images were byte-identical.

This moves M3 from emulator evidence to a **hardware-validated mechanism**. AC recovery subsequently completed with the critical flash region intact and ordinary boot differences confined to NVS. It remains a one-shot runtime state with no undo, and provides no chip code execution, signing key, persistent modification or secure-loader bypass by itself. The next lever/readout stage would need a separate design, review and owner decision.

---

## 6. The unverified third-party persistent-CFW claim, and the route reassessment

the owner passed on a private tip that a **working, self-starting, power-off-surviving custom firmware** exists for the PS4. The late-7/8-December work took that seriously and tested it two ways.

**A read-only public survey (offline web).** No credible public trace of such a thing exists. The only matches were either PS5-only or search-engine filler, or a repository whose "persistent read/write" turns out to mean a **runtime browser primitive, not boot persistence** — and whose own text admits the 14.00 kernel exploit it would need does not exist. The authoritative community baseline is unchanged: **no persistent PS4 custom firmware is public**, and scams in this space are explicitly warned about. The 14.00 public toolset is runtime-only, unstable and largely unreleased; stable public jailbreaks still trail well behind 14.00. The claim is **not disproved** — but it has zero public footprint, so if it is real, no-device, and survives a full power-off, it is ahead of the entire public scene. The right way to interrogate the tip is one falsifiable question: *does it survive a full power-off, with nothing plugged in and no button pressed?*

**An offline re-verification of the project's own route reassessment.** The core picture held up under an independent re-check against the dumps: the boot chain's trust anchor is an **asymmetric (RSA-2048) signature**, so extracting a verify key cannot forge firmware; and the parts of the early boot data that the **readable** x86 kernel parses (the s1 partition tables, the disk-partition read path) are all **downstream of that signature check** — a bug in any of them would be reached with the x86 ring-0 we already hold, making it a *persistence vehicle*, not a *new* break. An audit of the readable partition-table parser specifically found **no memory-safety bug** on either 9.00 or 14.00. The decisive step — the part of the boot ROM that reads the header and bank selector *before* the signature check — stays **blocked by a missing primitive**: that code is unreadable without hardware access. One newly-noted datum cuts both ways: the 9.00→14.00 update itself wrote a signature-uncovered plaintext bank selector through the console's own path, which is direct proof that a "write a selector the chain doesn't sign" ingredient exists — but it still only reaches post-signature code.

The standing conclusion is unchanged and the unverified claim **does not lower the bar** for what counts as a real primitive.

---

## 7. The secure processor at its offline floor

Two offline re-verifications confirmed that the most-worked secure-processor questions have reached the limit of what dumps alone can answer:

- **Boot-fetch and kernel authentication.** The two open sub-questions are at their **offline floor**: the boot-image "read it twice and swap it" (TOCTOU) idea cannot be closed to a definitive negative from the plaintext, and the "is the loader→kernel signature check symmetric or asymmetric?" question resolves into **encrypted metadata** — it is not determinable from the plaintext header. Both reduce to the same fallback: *re-ask the instant any secure code or metadata becomes readable.* Until then they are neither open leads nor closable.

- **L2, the length-confusion bound (offline, confirmed).** One path through the loader has a hard cap on how much it will take; a second path **clamps each individual reply but has no total cap**. The honest verdict is therefore **"unboundable"** — it cannot be proven safe from the dumps, and that conservative label is sound rather than an overclaim. Consistent with it, the five "declared header size" probes from 7 December all refused the same way, matching the raw status logs, and the genuine module's header+metadata size is small. **No probe was designed or built** for L2; it is recorded as an open offline question, not a console action.

---

## 8. SMU and the Domas sliver — closed as an offline route

A late line of offline analysis chased whether the AMD **System Management Unit (SMU)** or a Family-16h **DRAM-remap** trick (associated with the researcher Domas) could reach secure material. The work corrected one earlier phrasing and then **closed the line**:

- **SMU.** The mailbox the kernel uses really is the SMU **command channel** — a single-value command is deliverable from ring-0 — which corrects the earlier "no command interface" wording. **But the SMU's own firmware is absent from every local dump** (an exhaustive carve found no SMU, AGESA, VBIOS or related image anywhere), so any firmware-bounds bug is **undeterminable offline**; SMU execution is transient and decryption-only, with no replace-or-persist path. Parked as **blocked by a missing primitive**, roughly **1%** toward custom firmware.

- **The Domas DRAM-remap sliver (offline): closed.** The top-of-memory registers are read-only to the kernel; the kernel programs no CPU DRAM address decode of its own; and — the decisive point — **every buffer the secure processor can see is ordinary, CPU-visible wired DRAM**, not a hidden protected carveout, while the keys and in-flight plaintext live in the secure processor's **internal SRAM**, not in DRAM at all. So a Domas-class remap would reach only memory the ring-0 we already hold can read, and could not de-blind in-chip crypto. **Decision: the sliver is closed**, with no runtime remap probe designed. It changes no ranking.

---

## 9. The continuous boot-chip fuzzer — parts 1 through 7, all known

Alongside everything above, the boot-chip emulator ran a **continuous novelty fuzzer**, and each fresh crop of "novel" crash groups was triaged offline in a numbered series (**parts 1–7**). The uniform result across all seven: **every group is a known class, and none is a new primitive.** They sort into three buckets:

- **K1** — the large-length HDMI over-read storm. Its out-of-bounds writes carry **device bytes (zeros), are only partly request-controlled, and leave the pool torn**, so they fail the project's bar of "fully request-controlled *and* pool-consistent." New group keys, not new behaviour.
- **The long-poll / NAK classes** — a sub-command polling a non-answering bus. Most are **host-side 60-second watchdog artifacts** (a CPU-starvation effect of emulation, not a firmware state); one was a genuine **finite** firmware long-poll that parks in a known wait loop. A couple of flagged "unusual program-counter" values were shown to be **sampling artifacts** of where the watchdog happened to stop, not real control flow.
- **D2** — a read-only HardFault that walks off the end of a buffer and stops the chip until AC power is pulled. Genuine, but read-only.

Crucially, across all seven parts there was **no fully request-controlled, pool-consistent out-of-bounds write primitive, no reply leak, no stack escape, no wild jump, and no actual flash/SPI/NOR write** — the "error-log" tags that appear are **in-RAM NAK records only**, which never reach the flash and never touch the secure boot chain. The unverified persistent-CFW claim does **not** lower this bar. Nothing here produced a safe console candidate or justified any change to the campaign.

---

## 10. Where it stands, and the next gates

No self-starting jailbreak and no custom firmware exists. The honest state after these two days: the two best-worked hardware bugs produced **clean, well-understood results**, one offline hardware sliver (Domas) was **closed**, the secure-processor questions reached their **offline floor**, and an outside "it already exists" claim was found to have **no public footprint**. Odds did not move.

The **next gates** are explicit:

- **M2 is established on hardware by OC-66 and M3 by OC-67.** These are controlled runtime milestones, not persistent CFW.
- Any later code-execution lever or SRAM readout needs a separate design, independent review, owner-present decision and recovery plan. Neither M2 nor M3 authorises it.
- No result here supplies persistence across a cold boot, a signing key, or a secure-loader bypass. The central missing capability remains readable secure code or another way to de-blind the decisive verification step.

---

## 11. How a reader can validate or extend this

Everything below can be done **without the owner's console** — on your own hardware, your own dumps, or purely in software — and each would independently check or push one of the findings above:

1. **Reproduce the boot-browser database fuzzing.** Build the exact older SQLite version the hidden boot browser embeds and fuzz it with the specific statements it runs at boot. This is pure software and needs no console; it independently tests the "a planted database can crash the boot browser" result (over-reads, no steerable write so far).
2. **Re-derive the kernel query's return semantics.** On a 14.00 kernel you dump from your *own* console, disassemble the internal-messaging query and confirm that its return value of 5 means "valid reply received, length and checksum good, but non-zero completion status." That is the whole explanation for the OC-59 false negative, and it is checkable by anyone with a 14.00 kernel and a disassembler.
3. **Model the boot chip and the ring/M2/M3 geometry in an emulator.** From an EMC IPL you obtain yourself, rebuild the allocator and overflow-geometry model and confirm the ring's "every reply over the limit fails cleanly" behaviour — and, importantly, extend the model to represent the kernel wrapper's return-code translation, the gap that mis-read OC-59.
4. **Adopt the boot-chain integrity check.** Define the boundary between the boot/CoreOS region and the NVS housekeeping region in the flash, then confirm across several boots that the boot region's fingerprint is invariant while only NVS churns. This is the cheap, decisive "did anything touch the boot chain?" test used throughout these runs.
5. **Attack the open length-confusion question (L2).** The unresolved part is whether the per-reply-clamped path has *any* enforceable total bound. Establishing a real cap (or a concrete counter-example) on your own firmware would convert the conservative "unboundable" verdict into something firmer.
6. **Settle the secure-processor buffer question.** On your own dumps, classify whether any buffer the secure processor can see is a hidden protected carveout versus ordinary wired DRAM. Our analysis found only ordinary DRAM (closing the Domas sliver); an independent check either corroborates or reopens it.
7. **Interrogate any "persistent PS4 CFW" claim with one question.** Does it survive a **full power-off, nothing plugged in, no button pressed**? That single falsifiable test separates genuine cold-boot persistence from the runtime, tethered or disc-assisted jailbreaks that dominate the public 14.00 scene.
8. **Re-check the asymmetry argument.** Confirm from public secure-loader header documentation that the trust anchor is an asymmetric signature, so that a readable *verify* key cannot forge firmware — the fact that keeps the software route blocked and points the hard version of the problem at hardware access rather than cryptography.

---

*This page summarises work recorded in the project's private notes. The per-cent figures are the researchers' own judgement calls, not measurements; where a note gives a range, this page repeats it. See the [Timeline](timeline.md) for the day-by-day story, [Boot chip (EMC)](route-emc.md) and [Secure processor](route-secure-processor.md) for the two routes worked hardest here, and [Safety & recovery](safety.md) for the rules that governed every console run.*
