# EMC boot-chip heap geometry and the M1/M2/M3 over-read measurements (PS4 firmware 14.00)

*Public technical note. Original analysis written from private research on a researcher's own
console. Describes the southbridge controller ("EMC") IPL heap allocator, a measured over-read, and
a staged series of bounded measurements (M1/M2/M3) built to observe it — together with two console
incidents (OC-59, OC-65). Contains no vendor instruction bytes, no message/request byte arrays, no
disassembly listings, no payload binaries, no keys, no console-unique data, and no operational
flash-write procedure. The M3 sequence is described at a field/address level only.*

> **Safety framing (read first).** The EMC is the **only component in this chain that writes the
> console's NOR flash**, and several of the states described here are **one-shot with no undo** and
> carry a real brick risk. Nothing in this note is a runnable procedure, and no console run is
> endorsed. The work it summarises stopped at an **offline, emulator-and-review** stage marked
> "conditional technical go, no run authorised". **No custom-firmware result was achieved or is
> claimed.**

**Evidence labels** — `[code]` read in a disassembly/source of a locally dumped image; `[data]` a
value from a console log/record; `[test]` an emulator or host run; `[inf]` inference.

---

## 1. The IPL, its heap, and the over-read

**The firmware.** The EMC IPL is a small ARM/Thumb image (the same image on 9.00 and 14.00; the A/B
copies differ by no security fix). Its load base is a low fixed address. `[data/code]`

**The allocator.** The IPL uses a ThreadX byte-pool allocator behind a µITRON-style `mpl` wrapper.
`[code]`

- **Six byte-pools of `0x800` bytes each**, created at init, at fixed, non-randomised bases. Pool
  index *N* in the wrapper selects the (*N*+1)-th pool. The two that matter: incoming messages use
  **pool 5**; Hcmd replies are built in **pool 6** (the pool the HDMI over-read lands in).
- Each block carries an **inline 8-byte header `{next, marker}`** with data at `block+8`. **No
  footer, no canary.** The free marker is a fixed sentinel (`0xFFFFEEEE`); an allocated block's
  marker is its owning pool's control-block pointer; the pool magic is `"BYTE"`.
- Allocation is **exact-size first-fit from the lowest block**; a block splits only if the remainder
  is ≥ `0x14` bytes. Release does **not** merge eagerly — the search pointer only moves **down**, and
  adjacent free blocks merge lazily during a later search walk.
- The "is-free" test reads the marker at `block+4`; the free extent is computed as
  `next − block − 8` **unsigned**, so a backward `next` wraps to a huge extent. This unsigned-wrap
  property is what the staged experiments exploit to redirect where the next reply is built.

**Reply construction.** A reply is allocated as `max(size, 0x20)` and the whole reply is
zero-filled before the handler writes into it, so *where* a reply is built never changes *what* it
contains. `[code]`

**The HDMI over-read (service `0x10`, sub-command "Read").** `[code/test]` The reply is sized in a
first parse pass using a u8 entry count and a u16 byte-sum; **256 entries wrap the u8 count to 0**,
so the reply is allocated at only `0x20`. A second "execute" pass then writes at a u8 running offset
with **no bound check**, reaching up to ~`0xF0` bytes past the small block — over the neighbouring
block's inline header. The overflowing bytes are partly controllable: each request triplet is
`{length, device, register}`; a device that acknowledges on the I²C bus and a readable-back register
(one specific TV-info register reads back the 8 bytes written to it, proven on the console `[data]`)
let an experiment **stage chosen header bytes** that the over-read then writes onto the neighbour's
`{next, marker}` header. Published write-primitive odds were revised down over time (from ~55–70%
to ~25–40%) as the mechanism was understood `[inf]`.

**A second, smaller over-read (service `4`, messages 6/7).** `[code]` Message 6 copies `len` bytes
into a volatile scratch window checking only `off ≤ 0xFF`, `len ≠ 0`, `off+len ≤ 0x100` — never
against the message length; message 7 reads that window back. Its reach is **pool 5 only**; it does
**not** reach the IPL-key SRAM region `[test/code]`. The service-4 table's message **2** is the
storage/NOR-writer entry on a *different* branch that the measurement tools never build.

**Measured on the console (an early read-only probe).** `[data]` The incoming-message pool held the
expected small allocated block followed by free blocks; stale data (old kernel HDMI-script messages)
survived across frees; a few hundred controller messages had already passed since power-on.

## 2. The M1 and M2 measurement designs

M1, M2 and M3 share a common preamble (only the 8 staged bytes differ) `[code/test]`: read the
staging register; write the staged 8 bytes; **gate-read** it back (abort if it did not take); fire
the over-read trigger; read a kernel-polled register (liveness after-check); write the original
bytes back; read the register again (restore check). The trigger request is the 256-entry
count-wrap request from §1.

**M1 — the restoring trigger.** The staged bytes reconstruct exactly the free-block header the
allocator would itself have written (a free block whose `next` is the pool end), so the pool is left
**whole**. Observable effect: none — M1 proves only that staging and the over-read work and leave
the pool unchanged. On the console, one M1 run completed **clean** (gate passed, trigger sent once,
chip answered as the emulator predicted, register restored, flash hash unchanged) — the first
controlled overflow on the boot chip, sent once with the owner at the console. `[data]`

**M2 — the "ring" image.** The staged bytes set the neighbour header to a **non-free block whose
`next` loops back**, so the allocator skips it and finds no memory: **every reply larger than the
served threshold fails cleanly** with an allocation-failure status, while small replies are still
served from the base block. It is observable and (by design) reversible, but with constraints:

- **No reply larger than the served threshold may precede the trigger**, or the trigger's overflow
  lands at the wrong offset and faults the chip — so the state cannot be verified *before* acting.
- The ring has two shapes depending on the base-block width at the first read: a **`0x30` shape**
  (small replies up to `0x30` still served; reversible) and a **`0x20` shape** (even the
  restore/after reads fail; only a power-cycle recovers).
- A refused reply is slow (the allocator retries many times with a delay), which can trip the tool's
  multi-second timeout.
- The "UNDO" (re-stage the M1 restoring header) carries the same intrusion hazard as the trigger and
  has **never been run**; the standing rule is a mandatory AC power-cycle afterwards regardless of
  the log.

Emulator sweeps of M1/M2 (including deliberate "intruder" interleavings of a second task) were clean
apart from M1's documented one-in-ten-ish intrusion fault `[test]`. **No formally-clean M2 existed
until OC-66 (§4A)** — the two earlier attempts were OC-59 (indeterminate, §3) and OC-65 (refused at
the gate, §4).

## 3. OC-59 — the ring-shaped "ret-5" false negative

A RING-only run (owner present) executed the M2 ring and an 8-step plan ending in an observation
read that should elicit the ring's allocation-failure reply. `[data]`

**What happened.** Steps 1–7 all returned success (gate passed; trigger reply matched the expected
tiling; after-check served; restore clean; restore-read equalled the original). Only the final
observation read returned kernel wrapper code **5** with an allocation-failure completion status and
the exact expected reply length — **byte-identical to the tool's own reference ring reply apart from
the transaction-id and checksum fields**. `[data/test]`

**Why the tool reported "RING NOT PRESENT".** The classifier's first guard was fail-closed on *any*
non-zero wrapper return, and the thread special-cased only the timeout code. On 14.00 the kernel's
`icc_query` returns **5** precisely when a complete, checksum-valid reply carries a **non-zero**
completion status (see the companion note `icc-return-semantics.md`). The offline model had compared
reply **bytes** but never modelled that return-code translation, so it implicitly assumed the
error reply would arrive as return 0. Return 5 therefore fell through to `NONE` → verdict
"not present" → a **false negative**. A separate reporting artefact buried the real signal in a
per-record line. `[code/test]`

**Why it is not a formal M2 result.** The tool fail-closed and did not self-certify, and there was
**no same-boot control** (a stock oversized read returning 0) to anchor the negative. The physical
evidence (everything at/below the served threshold served with status 0; the single oversized reply
failing cleanly; the exact reply match) points strongly to *ring present, `0x30` shape, clean*, but
the honest label is **indeterminate**, not a declared success. It is equally **not** evidence of
route failure — the route was one classification rule away from reading the ring correctly. `[inf]`

**Recovery and flash.** No tool-driven flash write occurred (no I²C-error status, so the controller's
error-log/flush path was never entered). The ring is **RAM-only** state in the reply pool and
persists until AC power is cut (a menu/warm restart may not restart the controller → possible reboot
loop), so the recovery is a **hard AC power-cycle**, which rebuilds the pool. After the owner's AC
cycle, a NOR comparison showed changes confined to the NVS band and **zero change in the boot
region**. `[data]`

**The fix (built and reviewed, offline).** Accept a new distinct class only when wrapper-return 5
coincides with the exact ring reply shape (specific length, allocation-failure status, full
reference match); keep everything else fail-closed; model the wrapper's return-code translation in
the emulator/replay and re-run the whole suite; and surface the observation's real return/status in
the summary. The fix passed its mutation suite and was subsequently re-exercised against a live
return-5 at **OC-66**, where the tool self-certified `RING_VIA_RET5` / `RING PRESENT` (§4A).

## 4. OC-65 — the clean gate refusal

A later run of the corrected binary (after an unattended overnight) used only the 5-step preamble.
Every exchange returned success, but the **staged write was acknowledged (status 0) yet the register
did not change** — the gate-read returned the original value, so the tool **correctly refused before
the trigger**, restored the register, and stopped. `[data]`

**The precondition it exposed.** The staging write to the TV-info register only *commits* when the
**HDMI output is active**; with the display in standby the write is ACK'd but not applied. (This is
a *display/output-active* gate — not, as sometimes loosely stated, a "request-active" precondition.)
The tool's host model has a matching "gate-shut" branch, and OC-65 matched it on every field; a
competing explanation (a kernel register rewrite interleaving between write and read-back) is less
likely but not excluded by the record alone. `[inf]`

**Why the gate matters (and why refusing was correct).** The gate-read confirms the staged image is
really in the register before the destructive trigger is sent. Firing the trigger with the register
still holding the original bytes would tile the *wrong* bytes onto the neighbour header and fault
the chip on the next oversized reply — the brick-adjacent hazard. **Refusing is the safe outcome,**
so OC-65 is not a route failure; it is the safety gate doing its job. A full-flash comparison before
and after was byte-identical; the reply pool was never touched. A future run must have the display
confirmed on by the owner at the console (the on-chip state cannot be read first — reading it would
itself be a probe), and must not simply retry the same binary after a refusal.

OC-65 also recorded a process lesson: the owner's presence/approval for such a run must come through
the out-of-band manager relay, not an agent's self-report.

## 4A. OC-66 — formally clean M2 on hardware

OC-66 repeated the same corrected binary only after a fresh gate-aware review, a new owner-present class-3 decision, and explicit confirmation that the display was active. Current-boot general DRY, stock-P0 and RING-dry controls passed first.

The staged gate passed, one request completed, the after-check and restoration/read-C checks were clean, and the observation returned the exact ring reply through return 5. The corrected classifier emitted `RING_VIA_RET5` and `RING PRESENT`. Full pre/post NOR images were byte-identical; AC recovery later retained the known-good critical region with ordinary NVS-only boot churn. `[data, independent controls]`

This is the first **formally clean M2** because the hardware tool self-certified the expected reply under the reviewed return-code semantics. It remains runtime-only: no cold-boot persistence, signing capability, accepted modified firmware, or M3 hardware result follows automatically. `[inf]`

## 5. M3 — the fake-block pool over-read (ten-step, descriptive)

**What M3 demonstrates.** That a request of ours can decide *where* the controller builds its next
reply: a crafted free-block header planted in the unparsed padding of our **own** message makes the
next reply land **inside the incoming-message pool (pool 5)**, after which the controller's own
stores can be read back through the service-4 over-read. It introduces **no** write primitive and
**no** code-execution step. `[code/test]`

**The ten steps, at a field/address level** (no message bytes, no staged literal values):

1. **Read A** — read the staging register (length 8), the original short TV source-name tag. Abort
   if unclean.
2. **Stage write** — write the 8-byte staged image to that register once. The staged image is a
   crafted free-block header whose `next` points a fixed distance into pool 5 (into where the next
   request's copy will sit) with a non-free marker.
3. **Gate read** — read the register back; it must equal the staged bytes with status 0, else
   restore and stop **before any trigger** (the OC-65 gate).
4. **Trigger** — send the 256-entry count-wrap over-read request (the M1/M2 trigger), which lays the
   staged header onto the pool-6 neighbour block.
5. **After-check** — read a register the kernel itself polls (length 1) to confirm the chip still
   answers.
6. **Restore write** — write the original tag back (restores the register only; the pool is **not**
   restored).
7. **Read C** — read the register back; it must equal the original.
8. **Fake-header read** — send a service-`0x10` "Read" in an over-long message with a **fake
   free-block header planted in its padding**. The allocator walks base → (non-free) neighbour →
   the fake header, treats it as free, and **builds the reply inside our own message in pool 5**; on
   release, pool 6's search pointer drops into pool 5 permanently.
9. **SET** — service-4 message 6 copies a window of pool 5 into the volatile scratch area.
10. **LEAK** — service-4 message 7 reads that window back; the tool then classifies the result.

**Ordering invariant** `[test]`: no reply larger than the served threshold may precede step 8 (all
preamble reads are small), or the fake-header placement is wrong.

**Classifier (fail-closed)** `[test]`: "FIRED" requires a served reply (return 0, status 0, length
at least a fixed minimum) whose fields show the planted free marker and a `next` pointer landing
**inside pool 5's range and not equal to the planted pool-6 value** (matched as a range because the
value is console-variable), plus a stale reply-header signature at the expected offset. The control
(the M1 restoring image) shows the pool-6 value instead → "NOT FIRED". Anything short, unserved,
return-5 or non-zero-status fails closed.

**Emulator results** (the project's emulator running the real EMC firmware) `[test]`: across seven
prior-pool histories the trigger lands the staged header, the fake-header reply is built inside pool
5, the search pointer drops as modelled, the register is restored, and the over-read classifies
FIRED; the control classifies NOT FIRED. **Zero** flash / SPI / error-record / boot-region writes
occurred in any served run. A 196-run "intruder" sweep (a second task's reply cycle injected at task
yields) all classified clean-fired; 10 late-message runs after the over-read were all served/error
without fault — but the reviewer flags this "no-fault" result as a **timing artefact of a bounded
sweep**, explicitly **not** evidence that the real ≥`0x41`-byte hazard is eliminated.

**Host / build integrity** `[test]`: reproducible byte-identical builds; a builder mutation suite
with no misses; a ring-0 closure check (no vector/FP instructions; exactly three indirect transfers
— the query send, a thread spawn, a thread exit); all live kernel signatures matched; the send gate
passed. An independent reviewer's own adversarial mutations were caught except two that were an
*equivalent* clause and a *test-coverage* gap over a case the shipped code already handles correctly.

**Intruder / replay caveat** `[inf]`: the intruder model is one complete reply cycle injected at a
yield (not a reply held live across the overflow, and no instruction-level preemption); real-chip
interleaving of the two dispatcher tasks is a hardware unknown. In the synthetic replay the fake-
header and leak reply contents are host-model stand-ins, not firmware-replayed bytes.

### One-shot hazards and the NOR reasoning

- **No undo.** From step 8 the pool-6 search pointer sits inside pool 5 and every later reply is
  built there; the pointer only moves down. **The next kernel message of ≥`0x41` bytes overwrites
  the fake header**, after which the allocator follows corrupted bytes as a pointer → HardFault /
  hang. A large stock reply does the same. **End of run = a mandatory AC power-cycle, whatever the
  log says.** `[test/inf]`
- The over-read leaves the volatile scratch window dirty (cleared on controller restart); the
  register restore is cosmetic (the kernel rewrites the field at the next hot-plug/reboot).
- **Brick / NOR bound** `[test/code]`: no modelled allocator-driven write reaches the storage
  descriptors, the partition-pointer table or the dirty-map — forward-only zero-fills die well below
  the descriptors, and chosen bytes land within a small window of a read's start. Even deliberately
  corrupted descriptors made the error-log flush write nothing or fault before writing; with intact
  descriptors the flush stayed inside the NVS band. The **only** flash path found is the controller's
  own error log after an I²C error (two NVS offsets, A/B-recoverable). This is a **"no modelled
  boot-region write"** bound — **not** a proof of absence on hardware.
- **Excluded by design**: a "forwarding-header" variant that would land a reply on the release
  function's entry would execute the reply as code — a code-execution lever that is **explicitly not
  part of M3 or any milestone**.

**Status.** M3 was built and reviewed offline under a "conditional technical go". OC-66 later
supplied the required formally clean M2, and OC-67 subsequently demonstrated M3 on hardware (see the
hardware result below). Any further run remains gated on: clean M1 **and** M2 evidence, owner present
with a fresh explicit per-run go, display confirmed on, fresh dry validation, one armed send, no
other controller traffic, and mandatory AC power-cycle plus NOR comparison afterward. UNDO, an M2
re-run, the code-execution lever, any SRAM scan and any retry of a refused run are excluded.

## 5A. OC-67 — M3 demonstrated on hardware

After OC-66's clean M2, fresh controls, an exact M3 dry plan, and a new owner-present class-3 decision, OC-67 sent the reviewed M3 sequence once. All ten exchanges completed: gate, trigger, after-check and register restoration were clean; the fake-header request and over-read pair ran once each. `[data]`

The over-read showed the pool-5 split pointer, FREE marker and stale reply header required by the fail-closed classifier, so the tool reported **M3 FIRED**. A request had therefore chosen where the chip built its reply, and the allocator's own stores were observable outside the reply pool. Full pre/post NOR images were byte-identical. AC recovery later completed with the critical region unchanged and ordinary boot differences confined to NVS. `[data]`

This validates the M3 mechanism on hardware, not only in the emulator. It remains a one-shot runtime result: the pool search state is intentionally unrecoverable in-place and AC power loss is mandatory. It is not persistent CFW, code execution on the chip, a signing key, or a secure-loader bypass. `[inf]`

## 6. Emulator vs hardware, and exact-case vs universal

- **Emulator stand-ins** `[inf]`: the staging register modelled as reading back what was written
  (proven on hardware only for 8 bytes, once); never-written registers and low SRAM modelled as
  zero; interleaving modelled as a whole reply cycle at a yield; I²C timing, the RTOS below the
  µITRON API, caches and pipeline not modelled. OC-59 exposed a concrete model gap (the `icc_query`
  return-code translation) that matching reply bytes alone did not catch.
- **Agreement** `[test/data]`: every exchange that actually ran on the console reproduces
  byte-for-byte in the emulator.
- **Emulator-only** (not hardware): all intruder sweeps, M3's FIRED classification, the pool
  histories, and the brick-reach tests. **Hardware-only**: the one clean M1 run; the OC-59 ring
  replies (strong but indeterminate); the OC-65 gate refusal.
- **Exact-case language** is standing in the source notes: a clean run closes only that exact case;
  OC-59 is "not a universal route failure"; OC-65 "gives no evidence for or against the ring"; M3's
  reviewer states the emulator "did not reach" the boot region and makes "no claim that it is
  reachable". **No CFW success is claimed.**

## 7. Validation questions for independent researchers

1. Does the six-pool `0x800` ThreadX byte-pool geometry, the inline `{next, marker}` header, and the
   `next − block − 8` **unsigned** free-extent computation reproduce in your EMC IPL dump?
2. Does the service-`0x10` "Read" path wrap its u8 entry count at 256 entries (reply sized `0x20`)
   and then write unbounded in the execute pass?
3. Does a staged crafted neighbour header redirect where the **next** reply is built, as M1/M2/M3
   predict, in your own emulator against the real firmware?
4. Can you reproduce the `icc_query` return-5 semantics that caused OC-59, and does your classifier
   distinguish ring-present from stock on **both** return code and reply bytes with a same-boot
   control?
5. Can you confirm the service-4 over-read reaches **only** pool 5 (not the IPL-key SRAM), and that
   the storage/NOR-writer message is a distinct branch not on the over-read path?
6. In your model, is there any **accidental** (non-deliberate) allocator-driven write that reaches
   the boot region, or do you also find only the I²C-error NVS log?

---

*Provenance (private source notes): `emc-measure-a.md`, `emc-ipl-1400.md`, `emc-ipl-audit.md`,
`emc-sim-model.md`, `emc-probe-results.md`, `samu-emcring-1400-build.md`,
`samu-emcring-1400-oc59-analysis.md`, `samu-emcring-1400-ret5-fix-review.md`,
`samu-emcring-1400-oc65-gate-analysis.md`, `samu-emc-m3-1400-build.md`, `samu-emc-m3-1400-review.md`.*
