# SELF loader and SAMU header length-confusion on PS4 firmware 14.00

*Public technical note. Original analysis written from private research on a researcher's own
console. Describes the Signed-ELF (SELF) read shapes the secure processor uses at load time, the
two code paths that size that read, why the pre-verification length-confusion surface cannot be
safely probed from software, and the results of a bounded SELF-mutation ("FUZ") campaign. Contains
no vendor instruction bytes, no disassembly listings, no request byte arrays, no keys, and no
console-unique data.*

**Evidence labels** — `[code]` read/decompiled from a locally dumped kernel image at the stated
offset; `[data]` a value in a dumped structure or an experiment log; `[test]` a parse/run performed
during analysis; `[inf]` an inference. Offsets written `k+` are offsets into the locally dumped
14.00 kernel (capture base is per-boot; use base-relative offsets across reboots).

---

## 1. SELF read shapes (how SAMU pulls a module's header)

When a SELF module is loaded, the x86 kernel acts as a byte server and the secure processor (SAMU)
reads the file in a fixed sequence of requests. The shapes below are for the on-flash security
modules `[data]`.

**Read 1 — the common header, a fixed 16 bytes at offset 0** `[data]`:

| Offset | Size | Field |
|---|---|---|
| `+0x00` | u32 | SELF magic (a public constant) |
| `+0x04` | 4×u8 | version / mode / endian / attributes (constant across modules) |
| `+0x08` | u8 | content/"key type" |
| `+0x09` | u8 | program type (`0xE` security module, `0xF` secure kernel, `0xC` x86 kernel) |
| `+0x0A` | u16 | padding |
| `+0x0C` | u16 | **header_size** |
| `+0x0E` | u16 | **meta_size** |

SAMU reads exactly these 16 bytes first and checks the magic. A bad magic is refused with no second
read; the file size, segment count and segment table are **not** in these 16 bytes.

**Read 2 — header + metadata, length `header_size + meta_size − 0x10`, issued at offset `0x10`**
`[data]`. Both u16 fields size this read (confirmed by editing `header_size` and observing the read
length change `[test]`). Within read 2 lie the extended header, the segment table (entries of
`0x20` bytes: props, reserved, offset, file size, mem size), the inner ELF header and program
headers, an auth-id / version block, a digest, and an **encrypted** metadata region. The last part
of the metadata is inferred to be an RSA-2048 signature `[inf]`; its exact coverage is not
determined. `header_size` is fully predictable from the ELF geometry (checked on 10 SELFs `[test]`);
`meta_size` is not predictable from plaintext.

**Segment reads — one pass per segment-table entry** `[data]`. For each entry in table order SAMU
seeks to the entry's offset and reads its file-size bytes in pieces of at most `0xFE0`, with no seek
between pieces, then closes the handle. Each byte is fetched at most once; SAMU — not the x86 side —
decides when the module is complete. The segment table is authenticated before use: every tested
segment-table edit refused at the same point (after read 2).

**What each read is bounded against** — read 1 is a fixed `0x10`; **read 2 is bounded against
nothing the x86 side can see** (it is set by the two u16 fields); segment reads are bounded by the
authenticated table. The field-width ceiling on read 2 is therefore `0xFFFF + 0xFFFF − 0x10 =
0x1FFEE` `[code/inf]`.

## 2. Two paths size the header read — keep them apart

"`header_size + meta_size` used before verification" exists on two unrelated code paths with
different machinery, destinations and bound stories. Conflating them is the main analysis hazard.

| | **Path A — authmgr (Option-M) fn-1** | **Path B — boot-module loader (`SceIordreq`)** |
|---|---|---|
| Who parses the header | the x86 authmgr driver (`sceSblAuthMgrAuthHeader`, `k+0x642f50`) reads the two u16 fields, then hands SAMU a pointer + length | SAMU's secure kernel reads the file itself over the io protocol; x86 is a dumb byte server |
| Used by | userland SELF loading via the self-pager; and the project's Option-M tools | the real cold-boot / spawn module loads (authmgr, key_mgr, idata, pup_mgr, …) |
| Total size cap | **yes, hard: `≤0x1000`**, an x86 pre-copy bounds check (`k+0x643274`) rejects a larger total **before** any copy (error `−35`) `[code]` | **none** `[code]` |
| Only clamp present | — | a **per-reply** clamp `min(requested, 0xFE0)` (`k+0x63167d`); the offset then advances and SAMU asks again |
| Destination | the authmgr module's internal buffer inside SAMU (unreadable) | the secure-kernel loader's internal header buffer (unreadable) |

**Why Path B has "no total cap":** the `0xFE0` is a *per-message* clamp only. The total number of
header bytes delivered to SAMU equals whatever SAMU keeps requesting, and SAMU derives that total
from the **unverified** `header_size + meta_size` it read itself in read 1. The x86 staging buffers
(reply `0x1000` = `0x20` header + `0xFE0` data; a `0x4000` sector buffer; a small request queue)
bound each x86-side transfer, never SAMU's destination. `[code]`

Two facts often mis-attributed: the `0x4000` header buffer (four `0x1000` slots, GPU-registered
once) and the `0x1000` cap belong to **Path A only** and do not transfer to Path B. And the stock
x86 `CheckSelfHeader` actually *refuses* the ELF32 security modules (program types `0xE`/`0xF`)
with `−35` before SAMU is ever asked, because it assumes a 64-bit ELF header; only the x86-kernel
image (`0xC`, ELF64) passes stock. Option-M tools reach Path A for the ELF32 modules only by
building the fn-1 message themselves. `[code]`

**Refusal codes seen** (distinct layers — do not conflate): `−8` is SAMU's Path-B refusal; `−22`
is SAMU's Path-A fn-1 refusal; `−35` is the x86 over-cap / `CheckSelfHeader` rejection.

## 3. Maximum genuine header+metadata size

Over the seven on-flash SELF security modules in the 14.00 image, the **maximum genuine
`header_size + meta_size` is `0x3E0`** (the authmgr module) `[data]`. The others range `0x2B0`
(x86 kernel) … `0x3C0` (idata). The secure loader uses a different container format (no SELF common
header) and is loaded by the SAMU ROM, so it is outside this surface.

Population caveat: SELFs embedded inside the x86 kernel image reach a larger legitimate
`header_size + meta_size` of `0x4B0` (4 segments, ELF64) `[data]`. The two figures describe
**different module populations**; a reader should always state which set is meant. For the boot
module-load surface, `0x3E0` is the relevant maximum.

Why "max genuine" gives only a **lower** bound: a stock boot loads all seven modules, so SAMU's
secure-side header buffer on each path must hold at least the largest module it serves
(`≥ 0x3E0`). Nothing x86-visible gives an **upper** bound — no dump reveals whether the secure-side
buffer is self-sizing or fixed. Two secure-side implementations fit all the evidence equally: (i)
self-sizing (reads `header_size`, allocates exactly, never overflows) and (ii) a fixed buffer of
some size `B ≥ 0x3E0` (any served total `> B` overwrites secure memory). The evidence cannot tell
(i) from (ii). `[math/inf]`

## 4. The L2 length-confusion surface: UNBOUNDABLE, no safe probe

"L2" is the pre-verification length-confusion surface: SAMU sizes its header fetch from the
attacker-influenceable `header_size + meta_size` **before** it can have verified anything. It is
Path B proper (plus a hypothetical hand-built Path-A request that bypasses the `0x1000` cap — not
built). The project's verdict is **UNBOUNDABLE from software, with no safe probe**. `[code/inf]`

- The one missing fact is the capacity `B` of SAMU's secure-side header buffer (and whether SAMU
  applies any length check before/while copying). On the boot path SAMU *chooses* the read length
  and *consumes* it internally; the x86 observes only byte-serving requests and a final pass/fail
  status. `B` is therefore **categorically unobservable from x86** — a property of the mailbox
  boundary, not of how hard one looks. This is the strong "unboundable", not merely "insufficient
  evidence": more desk work cannot settle it.
- Every x86-visible quantity is either a lower bound (the max-genuine argument, §3) or a host-side
  cap on one path/field. **A host-side cap bounds only what is sent / the overflow magnitude, never
  whether the secure destination overflows.**
- There is **no reach-vs-read gap**: the act of SAMU issuing an oversized read *is* the copy into
  its buffer. So no "reachability-only" (class-≤2) measurement exists. Any informative measurement
  must serve a total `> 0x3E0`; because the genuine read 2 (`≤ 0x3D0`) is a single sub-`0xFE0`
  request, the *first* chunk of any oversized total already carries bytes past the genuine maximum
  into SAMU's buffer. Starving the copy with a short reply is itself an unmodelled protocol
  deviation (possible hang) and still would not reveal `B`.
- A within-bound measurement (total `≤ 0x3E0`) reveals nothing new — it simply refuses at signature
  verification, which the whole FUZ campaign (§6) already showed.

**One boundable sub-region exists and is already closed:** Path A with a declared total `≤ 0x1000`,
because the x86 driver rejects anything larger before the copy and the DMA source is one
pre-registered, zeroed `0x1000` slot. This is where five "hdrsize" measurements sit — declared totals
in `{0, 0x10, 0x2F0, 0x2F8, 0x1000}`, with the actual copy held at the genuine `0x2F0`, all
returning `−22` `[test]`. Those results bound **only** Path A `≤ 0x1000` with the source confined to
one zeroed slot; they say nothing about Path B, about totals `> 0x1000`, or about the secure-side
buffer size. A `−22` is a *partial* (zero-content-id) refusal.

**Even a "successful" L2 overflow would be low-value:** the module-load / fn-1 replies carry only a
status/id — there is no disclosure channel back to x86. An L2 overflow would be a *blind* write into
secure memory with no read-back; converting it to readable secure code would need further controlled
corruption → secure-side code-exec → a self-built exfiltration path, all inside the unreadable
processor, at brick-adjacent risk. Estimated odds of L2 → readable secure code: low single-digit
percent at most `[inf]`. The surface is therefore both unboundable for a safe probe and low-ceiling
even if forced.

## 5. Why a genuine-image-only out-of-bounds read is not useful

A separate, stock out-of-bounds read exists on the `_SmVerifyHeader` path when it is fed a genuine
ELF32 image, but it is not an exploitation primitive `[code/inf]`:

- **It cannot be steered.** The code reads a u16 at a fixed inner-ELF offset as a program-header
  count; for these images that field is actually a fixed value, pinning the read at a fixed distance
  (~`0x38000`) past the `0x4000` slot buffer. The slot id shifts it by at most 3·`0x1000`. The bytes
  read are foreign kernel-heap memory at a per-boot-fixed address that a genuine image cannot place
  content into (its content is capped `≤ 0x1000`).
- **Nothing is returned to the caller.** The read bytes feed only the outbound SAMU message; a match
  would be a ~2⁻¹⁶⁰ accident, and the caller/userland see only a mailbox status and reply id. So it
  is neither an info-leak nor an arbitrary-read primitive.
- **It is reachable only after defeating the stock `CheckSelfHeader`**, which refuses ELF32 images
  with `−35` first. The only way to gain any control is a *fabricated* header with a small
  program-header count aiming the read back into the attacker's own `≤ 0x1000` copy — which controls
  only SAMU's inputs, not a disclosure, and is out of scope.
- **No reachability-only probe exists** (same structural wall as §4): once the gate is bypassed the
  dereference is unconditional, so a live test *is* the OOB read. Net effect is a crash primitive
  (panic if unmapped) or a silent no-op.

## 6. The FUZ campaign: exact-case mutation results through case `0x44A`

A bounded SELF-mutation campaign fed single- and multi-byte edits to one stock caller — the
shadow-served `/dev/idata` ioctl path (module `80010009`, Path B) — and recorded where in the read
sequence the loader refused. Each job: stock control → one armed load → stock control, with controls
and kernel-text checked and the NOR flash hashed before and after. Edits were confined to editable
regions (magic, key/program-type, signature, segment contents); length fields and the segment-table
fields were not editable, so **no length edit was reachable** by the campaign. `[data/test]`

**Refusal ordering (the read-shape signature)** `[test]`:

| Edited region | Refuses after | Meaning |
|---|---|---|
| magic | read 1 | magic checked before the rest of the header |
| key/program type, signature | read 2 | header/metadata authenticated as a unit |
| first segment | read 4 | first segment genuinely consumed, then refused |
| second segment | read 5 | second segment consumed, then refused |
| final segment | read 6 | **the entire modified image is fetched, then refused** |

**Every armed load refused** (status `−8`, zero output); both controls returned success each time.
No modified module was accepted and no secure plaintext, kernel-text change or CFW primitive
appeared. `[data]`

**Coverage and the final batch.** The campaign covered seeds `0x300`–`0x44A` (plus manual probes
`0x200`–`0x20C`). One early manual run that returned a success status was traced to an edit landing
in an **unread gap** of the file (not acceptance evidence); the generator was corrected to exclude
gaps and the scorer now halts on that historical log. Two seeds (`0x39A`, `0x418`) are permanent
"never-repeat" after service incidents (below). The campaign's final, separately approved batch ran
40 jobs over seeds `0x423`–`0x44A`:

- **40/40 clean**, all armed loads refused `−8` with zero output; both controls succeeded.
- **Read-count distribution 34 / 5 / 1** — i.e. **34** jobs refused after **read 4** (first-segment
  edits), **5** after **read 2** (an edit in the key/signature region masking later edits), and
  **1** after **read 5** (a second-segment edit, seed `0x43F`). This is a split of the 40 jobs by
  *how many reads completed before refusal* — **not** a pass/fail/error split.
- The full flash image was identical at every audit anchor before and after; health stayed up
  throughout. An independent reviewer reproduced the distribution and the ledger.

The one-batch approval is exhausted; every seed through `0x44A` is never-repeat. Any further batch
requires a console cooldown, a fresh dry run and baseline, and a fresh independent review + the
owner's explicit decision.

**Service incidents (not loader behaviour)** `[data]`: twice (after 49 and 47 clean jobs) the armed
load itself refused normally (`−8`, clean controls) but the **post-run full-flash read failed** —
the on-console FTP/flash-read service stopped responding. The console was recovered by a manual
reboot (one showed a transient error code, cleared on a second restart). Each post-recovery flash
comparison found only a small number of changed bytes, all confined to the NVS / error-log band,
with the boot images and CoreOS byte-identical. The leading (unproven) hypothesis is service fatigue
in the FTP/flash-read layer — each job pulled the full flash twice and made several logins — not any
loader or SAMU degradation (none seen across 168 armed loads). On-console kernel-log captures were
empty throughout (a known capture issue), so the no-incident conclusion rests on payload telemetry,
controls, flash hashes and a service-health ladder, not on those logs.

## 7. Other modules, callers, and residuals

- **Direct callers of the module-spawn path** `[code]`: key_mgr (`8001000B`), pup_mgr/update
  (`80010006`), authmgr (`80010008`, spawned at boot/resume and on demand), and idata (`80010009`,
  spawned per `/dev/idata` ioctl). Kernel init spawns authmgr then key_mgr; rest-mode resume repeats
  the pair. The campaign's job validator rejected every module except `80010009`.
- **Not covered by the FUZ results** (stated explicitly in the notes): every possible byte value;
  other modules/callers/request functions; accepted malicious signatures (no cryptographic brute
  force); any generic CFW route. The recommended next work is different evidence (offline EMC search,
  content-id analysis), not repetition of the same signed-byte refusal.
- **Residuals ("R3" etc.)** — the notes use short residual tags; the load-bearing unexplored items
  are: the behaviour of the loader's userland hooks (a jailbreak tool hooks the self-info path and
  can itself read out of bounds on ELF32 images and mis-classify them); whether SAMU's later
  functions accept certain flag combinations; whether authmgr holds keys for program types
  `0xC`/`0xE`/`0xF`; and — the standing residual on every item — **everything inside the secure
  processor**, which no software measurement reaches.

## 8. Scope — exact-case vs universal

Every result here is **exact-case**, repeatedly stated as such in the source notes: the FUZ
refusals are "exact-case results, not a claim that every possible parser/loader route is closed";
the five Path-A `−22` results are "a completed bounded size series, not a universal route closure
and not a CFW break"; and the L2 verdict closes a *safe probe*, not the surface. **No CFW success is
claimed.** The one firmware-portable result is the parser-code equality between 9.00 and 14.00 on
the readable x86 side; nothing is claimed for other consoles or later firmware.

## 9. Validation questions for independent researchers

With your own legally obtained 14.00 image and tooling:

1. Do the read-1 common-header field offsets (§1) reproduce on your image, and does editing
   `header_size`/`meta_size` change the read-2 length as predicted (both u16 fields contribute)?
2. Can you confirm the Path-A pre-copy total cap at `≤0x1000` and the **absence** of any total cap on
   Path B (only a per-reply `0xFE0` clamp)?
3. Does your module set reproduce a maximum genuine `header_size + meta_size` of `0x3E0` over the
   on-flash security modules — and `0x4B0` over kernel-embedded SELFs? State which population.
4. Can you find **any** x86-observable quantity that would upper-bound SAMU's secure-side header
   buffer, or do you also conclude the L2 surface is unboundable from software?
5. Does the genuine-ELF32 OOB read reproduce as un-steerable with no caller-visible disclosure?
6. Does your own mutation campaign reproduce the read-ordering signature (magic→1, key/sig→2,
   seg1→4, seg2→5, final→6) and uniform refusal, and does a final-segment edit fetch the whole image
   before refusal?

---

*Provenance (private source notes): `samu-length-confusion-bound-1400.md`, `samu-length-ladder.md`,
`samu-authmgr-1400-fields.md`, `samu-verifier-1400.md`, `samu-smverify-oob-1400-analysis.md`,
`samu-authm-hdrsize-1400-{build,review,results}.md`, `samu-shadow-fuzz-1400-{build,results,review}.md`,
`samu-shadow-fuzz-1400-0423-review.md`, `fuz-incidents-1400.md`, `fuz-39a-incident.md`,
`fuz-418-incident.md`.*
