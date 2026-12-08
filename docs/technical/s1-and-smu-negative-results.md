# Negative results: the s1 boot image, the SAMU boot-fetch floor, and the SMU / DRAM-remap angles (PS4 firmware 14.00)

*Public technical note. Original analysis written from private research on a researcher's own
console. These are **negative / blocked** results — surfaces that were audited and found clean, or
whose decisive evidence is unreachable from software. Documenting a closed door is as useful to the
next researcher as an open one. Contains no vendor instruction bytes, no disassembly listings, no
keys, no console-unique hashes, no byte arrays, and no flash-write procedure.*

**Evidence labels** — `[code]` read/disassembled in a locally dumped image; `[data]` a value in a
dump/log; `[test]` an offline emulation/host run; `[inf]` inference; `[pub]` a public source.
Offsets `k+` are into the locally dumped 14.00 kernel (per-boot base; use base-relative offsets).

---

## 1. The s1 boot image: readable x86 parsers have no exploitable bug

**Layout.** "s1" is the APU half of the NOR, starting at a fixed NOR offset; its decrypted view is
~30 MiB. The first `0x4000` bytes hold four structures, each 512 real bytes padded with `0xFF`, with
**no MAC or signature stored beside them** `[data]`:

| Structure | NOR block |
|---|---|
| header | 0 |
| slot / bank-switch byte | 8 |
| MBR1 | `0x10` |
| MBR2 | `0x18` |

- The **header** is a text magic (the vendor's company-name string) followed by a u32 table; three
  fields (`+0x2c`, `+0x30`, `+0x38`) must each equal 1, one field names the bank-indicator start
  sector (8), and two name the MBR blocks. `[code]`
- The **slot byte's** high bit picks the active bank: one value selects MBR1 / bank A, the other
  MBR2 / bank B. On this console, bank B runs 14.00 and bank A still holds 9.00; **this single byte
  is the only difference in the region between 9.00 and 14.00** — the header and both MBRs are
  byte-identical across the two firmwares. `[data]`
- Each **MBR** carries a vendor text string and a version number; partition entries are `0x14` bytes
  each in a bounded array, each with an XTS flag. The partitions are XTS block devices (`cryptxN`):
  the secure loader, CoreOS A/B, idata, diag, etc. `[code]`

**Three readers, all audited.** `[code]` The SBL service MBR parser (runs at every cold boot,
including safe mode), the OS-partition / SLB2-directory reader, and the GEOM scheme reader (magic,
version and size-cap checks only; the scheme has no write method). The audit result is **no
memory-safety bug on 14.00 or 9.00**:

- Each header-side read is exactly one 512-byte block into a 512-byte buffer; a block number out of
  range makes the sector read **error out** rather than over-read.
- A block-to-byte offset is computed in 32 bits and *could* wrap, but with a ~30 MiB device and a
  fixed transfer size the wrap only re-selects an in-range block — no over-read.
- The MBR copy is a hard-coded 512 bytes; the partition scan is a **fixed** 16 entries at a fixed
  offset, entirely inside the buffer; no count comes from the data.
- The only data-driven count is the SLB2 directory scan, which checks magic/version/zero-padding and
  — crucially — **checks the caller's constant-size bound before the data-supplied count**, so it
  reads at most `min(count, bound)` entries. A later data copy is clamped.
- Two robustness observations are recorded as **not exploitable**: a `checkMbr` 32-bit arithmetic
  wrap (the checked fields are never used to index or size anything, so it is only a weak validator)
  and a `GetEntry` size underflow that the sole caller's constant size makes unreachable.
- The 9.00 and 14.00 parser functions are **instruction-identical** (same instruction counts; only
  relocated helper-call targets differ). `[code]`

**Why this is a negative result for *secure* boot.** `[inf]`

- The readable parsers do **no** hash/CMAC/RSA check before parsing. The only protection on the s1
  region is that it is **XTS-encrypted with a per-console key**. XTS gives confidentiality but **no
  integrity** (its tweak is just the sector number), so a flipped ciphertext bit decrypts to garbage
  rather than being rejected — but the *images* the partitions point at are signature-checked on
  load, so a bad pointer fails the load instead of running code.
- These parsers run in **x86 ring-0, after** the SAMU RSA check. A bug here would yield only x86
  ring-0 — already held in this research — so it would be a *persistence vehicle*, not a new
  privilege or a secure-boot break.
- **The consumer that actually matters for secure boot — the SAMU boot ROM reading the header and
  slot byte to choose the bank — is in no dump and was not audited.** That is where the decisive
  (and unreachable) evidence sits.

**The cryptx write path (summarised deliberately).** Flash I/O goes through a single kernel flash
worker dispatching reads/writes to a per-chip driver, with an XTS layer on top keyed per console in
SAMU; the kernel supports **transparent encrypted writes**, but the kernel does **not** rewrite the
slot byte or header itself — the system updater does, through the encrypted node. A blind write to
the header or the active MBR would **brick** the console with no software fallback, because SAMU
reads them before the x86 kernel exists. (Operational write/recovery specifics, programmer details
and backup hashes are intentionally omitted from this public note.)

## 2. The SAMU boot-fetch and kernel-auth "offline floor"

**Module fetch is strictly forward.** `[data/code]` Every capture on record is of the SAMU
module-load stream, never of the boot-ROM image fetch. Across the 9.00 pass-through traces and all
14.00 run logs, essentially every module load shows no back-seek and no overlap; the two non-zero
overlaps on record were **operator-induced** by the research's own shadow thread (an early draft
wrongly blamed a crafted segment table; an independent review corrected it). SAMU's own requests
stayed monotone — i.e. **no double-fetch / TOCTOU window was observed** on the module path. The
kernel half of the loader is byte-identical to 9.00 across dozens of functions.

**The EMC staging step is single-shot.** `[code]` One DMA copies the image from NOR to the
southbridge DDR3, followed by a read-back and a reset release — **no re-read loop**; the boot modes
are mutually exclusive.

**Authentication chain.** `[code/data/pub]` SAMU-ROM → secure loader uses RSA-2048 (asymmetric;
a non-SELF container with RSA header and footer signatures). Secure loader → secure kernel and
→ x86 kernel use the SELF format, with a **low-entropy plaintext header** followed by a
**high-entropy encrypted metadata region**; because the authenticator lives inside that encrypted
metadata, **whether it is RSA or a symmetric MAC is undetermined** (RSA is assumed by analogy only —
an inference, and "keys ⇒ CFW" is **not** established).

**The floor, stated precisely.** `[inf]` Every software-observable surface is negative (the module
path never re-reads; EMC stages once). The SAMU boot ROM's fetch of the staged image, and its parse
of the header/slot, are **unobservable from software** — the ROM and secure loader are encrypted
under SAMU-only keys and are in no dump. The missing measurement would be a SAMU-ROM read trace of
the boot window, which needs **readable secure code or a hardware bus tap**. The notes label this
"blocked by a missing primitive (readable secure code)" — neither confirmed nor refuted; "copy,
verify, run with no re-read" is judged likelier only by analogy. Two further questions are
unsettleable offline: whether the SAMU ROM cross-checks the slot byte against a syscon/VTRM value,
and whether the loader→kernel authenticator is symmetric or asymmetric. (If secure-side decryption
ever became available, the 9.00 and 14.00 images already on disk could answer the authenticator
question with no new pull.)

## 3. SMU: no local firmware, and the CAIL channel distinction

**What the SMU is.** The APU's power/clock/thermal management core — a **different** processor from
SAMU (the secure processor) and from the EMC (the southbridge controller).

**No SMU firmware in any local image.** `[code/data]` A magic/entropy sweep across the kernel dump,
the decrypted NOR view, both CoreOS banks, the secure-loader container, the EMC IPL, and the full
decrypted userland set (9.00 and 14.00) found **no SMU/AGESA image, no AtomBIOS ROM, no firmware
container, no soft-core blob**; ASCII `"SMU"` hits are inside ciphertext or are GPU IP-block labels.
CoreOS is a directory of seven signed modules with encrypted bodies. FreeBSD's firmware subsystem is
present but has **zero direct callers**; the only microcode-load path is the GPU's system-DMA engine,
a different block. The SMU firmware is most likely on-die ROM/fuses that cannot be dumped, or inside
the encrypted secure-loader container.

**The CAIL channel, and how it differs.** `[code]` CAIL (AMD's "Core ASIC Interface Library") driver
layer reaches the SMU through an **indirect-register (index/data) mailbox** in a device BAR window.
The only x86→SMU entry points are a read and a write primitive; **each call moves one 32-bit value
to/from one index** — there is **no bulk firmware upload and no reset index**, and the primitive's
acknowledge poll is an unbounded spin. The channel also carries an SMU **command-dispatch** path (a
command word to one index, completion polled on another). This is a **different channel** from the
SAMU service mailbox and from the CCP, which talk to the secure processor, not the SMU — an earlier
"no x86-reachable SMU command interface" phrasing was corrected: a command channel **does** exist and
ring-0 can drive it arbitrarily.

**Why it is nonetheless blocked.** `[inf]` Because the SMU firmware is absent from every local dump,
the public SMU bug claims (an HMAC-cover gap; a bounds-check error in the request handler) **cannot
be located or confirmed** on this console's firmware offline; there is **no replace/persist path**;
and even SMU code-execution would be **transient and decryption-only** (no RSA forgery of the
asymmetric boot anchor, no survival across AC). Estimated odds of this line reaching persistent CFW:
**~1% or less**, gated entirely on readable SMU firmware. (A further caveat: the SMU meanings of the
mailbox indices are not public and live in firmware this dump does not contain.)

## 4. The "Domas" DRAM-remap angle: no CPU-side decode to leverage; the SAMU-buffer sliver is closed

**The claim.** `[pub]` C. Domas's "spaghettifying DRAM" result describes a programmable final
memory-mapping stage in the AMD Family-16h DRAM controller said to bypass memory boundaries without
a software bug. The PS4 Pro APU is a Jaguar part (Family 16h), so applicability is *plausible*, but
whether the exact remap registers survive on Sony's semi-custom silicon is **unproven**. (Note: the
private notes contain **no** hidden-x86-instruction / microcode-decode analysis; this angle is about
memory remap, not instruction decoding.)

**No CPU-side decode programming to leverage.** `[code]` The 14.00 kernel only **reads** the
top-of-memory registers (TOM/TOM2) and **never writes** them; it programs **no** DRAM base/limit/hole
register. The northbridge config it does touch is a DCT-frequency / P-state driver. The only
remappable stage the kernel itself owns is the GPU memory controller, which maps into the **same**
unified DRAM.

**What a remap could and could not reach.** `[code/inf]` Even if the capability were present it would
reach **at most ordinary unified DRAM, which ring-0 already owns** via the direct map. It would
**not** reach: the southbridge DDR3 (a separate chip on PCIe, already dumpable); SAMU-internal SRAM
(not DRAM-backed); or the boot window (long past, and verified inside SAMU, by the time x86 runs). It
**cannot** forge RSA, de-blind the in-SAMU boot verification, or persist across AC.

**The one open "sliver", and why it is closed.** The remaining question was: does SAMU's *runtime*
crypto staging use a **protected** unified-DRAM carveout that a remap could alias into CPU-readable
space (which would de-blind runtime keys/plaintext in flight — still decryption-only, no forgery, no
persistence)? Answer from the 14.00 code: **every SAMU-visible buffer is ordinary, CPU-visible
`contigmalloc` kernel memory** `[code]` — the PFS inflate pools, the module-loader sector buffer, and
the SELF/CCP request buffers are all mapped to SAMU as **device virtual addresses aliasing pages the
CPU already maps** (via the kernel's own page tables and the SAMU map helper, which requires a
specific VM context). **Nothing is hidden** that the CPU cannot already read, so a Domas-class remap
would buy nothing beyond the ring-0 RW already held — **the sliver is closed.** The genuinely hidden
material (keys/plaintext in flight) lives in SAMU-internal SRAM, which no DRAM remap touches; and
SAMU pulls its modules through the x86 kernel in ≤`0xFE0`-byte pieces, which a shared protected
carveout would make unnecessary. (Review carry-overs to note: one map-helper symbol cited in an early
draft is not a literal 14.00 symbol — the argument rests on the IOMMU map call and the SAMU map
helper that are present; and a "no residue" cold-boot southbridge result was a 9.00 fact, while the
*separate-chip* architecture is confirmed on 14.00 from kernel device strings.)

## 5. No NOR-write guide (explicit)

None of the source notes behind this document contains a flash-write guide or command sequence; each
states that no flash write, write-tool design or crafted image was produced, and the project's
no-NOR-write rule remained in force. The cryptx note describes the kernel's own encrypted write path
only at a conceptual flow level and records that a blind write to the header or active MBR would
brick the console with no software fallback. **This public note reproduces none of the operational,
programmer, or recovery specifics.**

## 6. Scope — exact-case vs universal; hardware vs emulator

- **Exact case.** Everything is for one console (a PS4 Pro, FW 14.00 with 9.00 in the other bank).
  Kernel-dump hashes and capture bases are per-boot; use base-relative offsets across reboots. The
  XTS key is per-console (in SAMU), so "restoring ciphertext decrypts again" holds for this console
  only; the ciphertext is non-portable.
- **Partially universal.** The parser-audit result carries across the **two firmwares checked**
  because the code is instruction-identical; it does **not** extend to other firmwares or consoles.
  The "no SMU firmware present" finding holds for the **images held locally**, not as a claim about
  the silicon.
- **Offline, not hardware.** The SAMU-ROM and secure-loader questions are explicitly undeterminable
  offline. The EMC image was analysed by static disassembly; one CCP "main CPU never checks the slot"
  claim came from an offline CPU-emulation of the vendor's sender code `[test]`; fuzz/shadow runs
  were live-console `[data]`.
- **Corrections on record** (so a reader does not over-trust a single note): the two SAMU-trace
  overlaps were operator-induced, not a crafted segment table; one map-helper symbol was carried from
  another note; the "no SMU command interface" wording was corrected to "a ring-0-drivable command
  channel exists, but the firmware to attack is absent".

**No CFW success is claimed anywhere in this document.** Every line above is a closed or blocked
route; the persistent-CFW question remains gated on readable secure code that no software measurement
here reaches.

## 7. Validation questions for independent researchers

1. Do the s1 header/slot/MBR field layouts and the fixed-count partition scan reproduce on your
   image, and do your readers error-out (not over-read) on an out-of-range block?
2. Are your 9.00 and 14.00 readable-parser functions instruction-identical apart from relocated
   call targets?
3. Can you observe **any** back-seek / double-fetch on the SAMU module path, or do you also find a
   strictly forward fetch and a single-shot EMC staging DMA?
4. Does your firmware inventory find an SMU/AGESA image anywhere decrypted, or do you also conclude
   it is on-die/encrypted-only?
5. Does the CAIL mailbox expose only per-index 32-bit moves (no bulk upload / reset) on your image,
   and is it clearly distinct from the SAMU service mailbox and the CCP?
6. Does the 14.00 kernel write **any** DRAM base/limit/hole register, and are the SAMU-visible DMA
   buffers ordinary CPU-visible memory on your image (which would independently close the DRAM-remap
   sliver)?

---

*Provenance (private source notes): `s1mbr-parser-audit-1400.md`, `cryptx-path-1400.md`,
`samu-boot-fetch-and-kernel-auth-1400.md`, `smu-domas-1400-analysis.md`,
`smu-domas-static-followup-1400.md`, `smu-regmap.md`.*
