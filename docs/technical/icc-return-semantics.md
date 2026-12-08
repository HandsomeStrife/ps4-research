# ICC query return-value semantics on PS4 firmware 14.00

*Public technical note. Original analysis written from private research on a researcher's own
console. Describes return-code meanings, reply-structure field layout, and one concrete
measurement error they caused. Contains no vendor instruction bytes, no message byte arrays, no
keys, and no console-unique data.*

**Evidence labels** — `[code]` read/disassembled from a locally dumped kernel image;
`[data]` a value recorded in an experiment log; `[test]` the result of a parse/run performed
during analysis; `[inf]` an inference from the above.

---

## 1. Why the return value matters

`icc_query` is the kernel-side function that sends one request to the PS4's companion
microcontroller (the EMC / "southbridge" integrated controller, reached over an on-chip mailbox)
and returns its reply to the caller. Anything that measures that controller from a loaded payload
reads the chip **through** `icc_query`, so the meaning of its return value is part of the chip's
observable interface, not an implementation detail.

The central lesson of this note is narrow and practical: **a tool that models only the device's
reply *bytes*, but not the kernel wrapper's translation of those bytes into a return code, can read
a correct, expected device reply as a failure.** This happened once (incident "OC-59", §4) and
produced a false negative.

## 2. The `icc_query` return map (14.00)

Derived from the locally dumped 14.00 kernel and independently re-derived by a second reviewer.
`[code]`

| Return | Meaning |
|---|---|
| `0` | A complete reply arrived; length and checksum validated; the reply's **completion-status word is zero**. Success. |
| `5` | A complete reply arrived; length and checksum validated; but the reply's **completion-status word is non-zero**. This is a *valid device error reply*, not a transport failure. The kernel additionally logs the service/command/status. |
| `6` | ICC not ready (the ready flag is still clear), or a no-wait variant refused a non-service-4 request. |
| `0x10` | A query is already in flight, or the busy/critical flag is set. |
| `0x16` | Request length exceeds the `0x7F0` maximum (raised by the send path). |
| `0x23` | Timeout (a multi-second wait in the sleep path). |
| `0x59` | Reply length above `0x7F0`, bad checksum, or a receive-side abort. |
| *(other)* | Whatever the send primitive returned. A mailbox handshake failure is **not** returned as a code — it deliberately panics the kernel. |

The key distinction is between `0` and `5`. Both mean *"a complete, checksum-valid reply was
received."* They differ **only** in whether the reply's completion-status word is zero. A tool that
expects "a valid reply ⇒ return 0" is wrong whenever the device answers with a valid reply that
reports a non-zero status.

### Status words observed
Only two completion-status values were seen in practice `[data]`:
- `0` — success.
- `0x1000` — a device-side "reply allocation failed" status, returned by the controller when a
  requested reply is larger than it can serve. This is a *clean* refusal: the controller rejects
  the oversized reply and reports a status; it is not a bus error.

A separate class of status (an I²C-error status associated with the controller's own error-log /
non-volatile flush path) is documented from code but was **never observed** in any run `[inf]`.
The full catalogue of non-zero statuses is **not** mapped — only `0` and `0x1000` are confirmed
empirically.

## 3. Reply-structure field layout

The validated reply is copied into the caller's buffer, so the caller can read the same fields the
kernel checked. Offsets are into the reply header `[code]`:

| Offset | Field | Notes |
|---|---|---|
| `+0x02` | command | the reply flag `0x4000` is OR'd into the command on replies |
| `+0x06` | transaction id | overwritten by the send path with a global counter |
| `+0x08` | total length | minimum `0x20`, rejected above `0x7F0` |
| `+0x0A` | checksum | 16-bit byte sum computed with this field treated as zero |
| `+0x0C` | **completion-status word** | the field that selects return `0` vs `5` |
| `+0x0E` | reply data | start of payload |

So a caller reading the copied reply finds the **length at buffer `+0x08`** and the
**completion-status at buffer `+0x0C`** — exactly the two fields a measurement tool must record and
classify.

### How the kernel separates classes `[code]`
The kernel validates in a fixed order:
1. Match the reply's tag/command/transaction-id against the expected values held in the driver
   state block. A mismatch is logged as an unexpected message and dumped.
2. Validate the checksum and length. Failure here takes the `0x59` path.
3. **Only then** examine the completion-status word: zero ⇒ return `0`, non-zero ⇒ return `5`.

### Driver state-block fields used by the reply path `[code]`
The newbus driver state block is `0x1088` bytes, allocated from an 8 KiB zone. Relevant offsets:
- `+0x878` — reply buffer (`0x7F0` bytes); `+0x88` — notification buffer (`0x7F0`).
- `+0x1068/+0x106A/+0x106C` — expected service / command / transaction-id for the in-flight query.
- `+0x1080` busy, `+0x1081` poll-mode, `+0x1082` refuse, `+0x1083` dump-mode, `+0x1084` an
  in-flight-message counter (confirmed to count *in-flight* messages, not a running total).

The transport is a **single-slot** memory-mapped mailbox (not a ring): request at the start, reply
or device-originated message at a fixed offset with its own length word, and handshake flags around
those. Only one request is in flight at a time; a second query waits or receives `0x10`. Only
device-originated notifications can interleave. The validated reply is copied to the caller capped
at `0x7F0`, and surveyed callers pass `0x7F0`-byte buffers. `[code]`

> **Robustness note (out of scope, flagged for completeness).** The reply-drain path reads the
> mailbox length word more than once; the first read is clamped, a later read is not. A *misbehaving
> or tampered controller* could therefore drive an oversized copy into driver memory. The copy to
> the caller is correctly capped. The private notes rate this low severity (it needs a faulty/hostile
> chip, not attacker input) and unchanged across 9.00→14.00. It is mentioned only because it lives in
> the same reply path; it is not part of the return-code model.

## 4. How the model omission produced a false negative (OC-59)

An EMC-measurement experiment performed an "observation" read expected to elicit a specific device
reply shape. The causal chain `[data/code/inf]`:

1. The controller answered with a **valid, checksum-correct reply carrying completion-status
   `0x1000`** — the designed, expected outcome of the experiment. Every reply field matched the
   expected reply apart from the transaction id and checksum.
2. On 14.00, `icc_query` translates any non-zero completion-status into **return `5`** (§2).
3. The **offline model never represented that translation.** The emulator and replay tooling
   modelled the *device's reply bytes*, and the host tests fed the expected reply paired with
   return `0`. No model said "return `5` together with a valid `0x1000`-status reply is the expected
   success shape."
4. The tool's first classifier guard was, in effect, *"if the result was not used or the return code
   is non-zero, classify as NONE."* The tool additionally special-cased only the timeout code
   (`0x23`). Return `5` therefore fell through to the fail-closed `NONE`, the verdict became "not
   present," and the run reported a **false negative**.
5. A summary line reading "step 0 / detail 0" was a separate reporting artefact: the send routine
   recorded the real stop (the observation step, detail `5`), but a later finish routine overwrote
   the stop reason. The genuine signal survived only in the per-record line showing `return = 5`.

**The physical evidence pointed the other way.** Every reply at or below the served-size threshold
returned status `0`; the single oversized reply failed cleanly with `0x1000`; the reply matched the
expected shape byte-for-byte apart from id/checksum. That size-ordered pattern is the *positive*
signature the experiment was looking for. The tool did not *mis*-read the chip — it **declined** to
read it, exactly as a conservative fail-closed design should when a return code falls outside its
reviewed success set. The correct label for the run is therefore **indeterminate**, not "not
present"; the private analysis concluded the target state was very probably present and the run was
clean (no timeout, no error-log status, state restored).

This is the whole point: the route was **one classification rule away** from reading the result
correctly. The gap was in the host-side model of the kernel wrapper, not in the hardware or the
device firmware.

## 5. Validation and mutation requirements this implies

For any future tool that classifies ICC replies:

1. **Classify every return code explicitly.** Keep `0x23`, `6`, `0x10`, `0x59`, send errors and
   checksum/length failures fail-closed. Do not let "any non-zero return" collapse into one bucket.
2. **Accept return `5` only in combination with an exact expected reply shape** (specific length,
   specific status word, full field match) — as a distinct named class, never as a blanket
   whitelist of `5`.
3. **Keep return code and bytes independent discriminators.** The baseline ("stock") case and the
   experimental case should differ in *both* return code and reply bytes, so neither alone decides
   the verdict. Include a **same-boot baseline/control** reply.
4. **Model the kernel wrapper's return-code translation, not just the device's reply bytes.** The
   emulator, the log→capture replay, and the pre-check must reproduce "non-zero completion-status ⇒
   non-zero return"; then re-run the whole host + mutation suite end-to-end so the case is covered on
   both axes.
5. **Surface the raw return code and status at every step** in the summary, and never let a later
   finish routine overwrite the first anomaly it recorded.
6. **Re-derive the return map from the kernel image independently** of any author's note.

The fix built after OC-59 was reported to pass its mutation suite (every whitelist mutant caught,
including one that accepted return `5` without the exact reply shape). A separate later experiment
("OC-65") failed at an earlier gate with all returns `0`, so the return-`5` classifier was never
exercised there. OC-66 subsequently exercised it live and self-certified `RING_VIA_RET5` / `RING
PRESENT`, providing the formally clean M2 result.

## 6. Scope — exact-case vs universal

- **Returns `0` and `5` on 14.00:** treated as proven — derived from the kernel disassembly and
  re-derived independently. `[code]`
- **Status-word catalogue:** only partially mapped. Only `0` and `0x1000` are empirically observed;
  the I²C-error status is inferred from code, not seen.
- **Timeout / not-ready / busy:** mapped from code; the exact placement of the timeout branch
  relative to the receive-side wait/abort paths was not independently re-verified.
- **Other firmware versions:** the reply-path structure is reported identical on 9.00; nothing is
  claimed for versions after 14.00.
- **Not determined:** mailbox behaviour under concurrent writes; the mailbox window size; runtime
  heap layout after the driver state block; notification-handler parsing; and the exact stock
  behaviour at the boundary between a served and an over-size reply. The OC-59 "present" reading
  rests on inference plus the return-`5` semantics, **not** on a formal in-boot control.

## 7. Validation questions for independent researchers

With your own legally obtained 14.00 image and your own tooling:

1. Re-derive the `icc_query` return epilogue. Do you find exactly two success-path outcomes
   (status-zero ⇒ `0`, status-non-zero ⇒ `5`) after the checksum/length gate?
2. Do the reply-header field offsets in §3 reproduce against your image?
3. Does your model reproduce the wrapper's return-code translation, and does a mutation that drops
   it get caught by your suite?
4. Can you enumerate any non-zero completion-status values beyond `0` and `0x1000`, and classify
   each as clean-refusal vs error-log/flush class?
5. Does the reply-path double-length-read described in §3's robustness note reproduce, and is the
   caller-side copy still correctly capped on your image?

---

*Provenance (private source notes): `samu-emcring-1400-oc59-analysis.md`,
`samu-emcring-1400-ret5-fix-review.md`, `icc-reply-path-1400.md`, `kernel-icc-commands.md`,
`icc-softc-neighbours-1400.md`, `samu-icccount-1400-build.md`.*
