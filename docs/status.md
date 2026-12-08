# Current research status

_Last updated: 8 December 2026._

## Bottom line

No self-starting jailbreak, persistent custom firmware, accepted modified secure module, or secure-boot verification bypass has been achieved. The project has produced a detailed surface map, reusable models, many independently checked negative results, and an EMC experiment ladder that reached **formally clean M2 at OC-66 and hardware-verified M3 FIRED at OC-67**. These are runtime milestones, not persistent CFW.

## Established results

| Area | Current result | Evidence limit |
|---|---|---|
| Registry manager | A real memory-safety bug was independently derived and demonstrated on hardware. Successful processing repairs/disarms the trigger, so it is not a persistent re-firing primitive. | Turning corruption into control remains unsolved; do not equate a crash with code execution. |
| SAMU module loading | Hundreds of consumed mutations were rejected. Read counts locate rejection after magic, header/signature, or segment reads; even a final-segment mutation was fully fetched and rejected. | Exact tested inputs only. Other callers/modules and unreadable secure-side internals remain distinct questions. |
| Ordinary SAMU traffic | Complete application/disc-launch captures show ordinary authentication, paging, decompression and licence handling. No key or secure code crossed into main-CPU observations. | Passive capture covers the observed windows and buffers, not every secure-side effect. |
| Boot metadata | The s1 header/slot/MBR structures and their x86 consumers are mapped. The readable MBR parser has no identified memory-safety bug. | The decisive pre-boot SAMU consumer remains unreadable; no write path is offered as an experiment here. |
| EMC M1 | The restoring trigger and measurement path were validated on hardware. | Runtime only. |
| EMC M2 / OC-59 | The observation was byte-identical to the expected ring reply apart from transaction/checksum fields, and all smaller replies succeeded. | The original tool returned a false negative because it rejected x86 return code 5. No same-boot stock 0x31 control and no tool self-certification, so this is **not** claimed as a formally clean M2. |
| Corrected RING tool | The return-5 classifier/model fix passed reproducible builds, host tests, 59/59 mutations, real-firmware replay and independent review. OC-66 then produced a self-certified `RING_VIA_RET5` / `RING PRESENT` result with clean controls and unchanged NOR. | **OC-66 is the first formally clean M2.** It remains runtime-only and does not provide persistence, a signing key, or a secure-loader bypass. |
| EMC M3 | The fake-block/pool-over-read package was built and independently reviewed. OC-67 then completed all ten exchanges on hardware and the fail-closed classifier reported M3 FIRED with unchanged NOR. | Hardware-validated relocation/readback, but one-shot runtime state with no undo. No code execution, persistence, signing capability or CFW follows automatically. |
| SAMU L2 length confusion | The informative oversized-read surface cannot be bounded from x86 because the secure destination capacity and checks are unreadable. | No safe probe is proposed. |
| Kernel authentication type | The secure-loader anchor is RSA; the loader-to-kernel authenticator lies in encrypted SELF metadata. | Symmetric versus asymmetric remains undetermined; “keys equal CFW” is not established. |
| AMD SMU / Domas | No SMU firmware image exists in the local public-analysis source set. Domas-style remapping adds no access beyond ordinary DRAM already visible to ring 0 in the analysed paths. | SMU firmware absence is scoped to the inventoried local images; this is not proof that the public SMU claim is false. |

## OC-65, OC-66 and OC-67 hardware results

OC-65 used the independently reviewed corrected RING binary. The staged register write was acknowledged but did not read back, so the gate correctly refused to send the overflow request. The register was restored, no ring was created, and full pre/post NOR images were identical. Analysis favours an inactive HDMI output/display standby state. AC recovery completed cleanly.

OC-66 added the display-active precondition and a fresh owner-present decision. The gate passed, one request completed, the corrected tool self-certified `RING_VIA_RET5` / `RING PRESENT`, and the full pre/post NOR images were again identical. AC recovery was clean. This is a runtime M2 milestone—not persistent CFW.

OC-67 subsequently ran the reviewed M3 sequence once. All ten exchanges completed, the over-read met the exact M3 FIRED classifier, and full pre/post NOR images were identical. The M3 mechanism therefore works on hardware. AC recovery then completed with the critical region intact and ordinary boot differences confined to NVS. Its one-shot runtime result gives no persistence by itself.

Any future experiment still needs its own owner-present decision and exact reviewed scope. Display activity is an environmental precondition, not a safety guarantee.

## Next meaningful work

1. Preserve OC-66/OC-67 as the clean M2 and M3 hardware evidence; do not rerun them merely for repetition.
2. Any later code-execution lever or SRAM readout needs a new design, independent review, owner-present decision and recovery plan; M3 success does not authorise it.
3. Independently reproduce the `icc_query` return-code map and the EMC M1–M3 emulator sequences.
4. Examine untested module/caller classes without repeating completed FUZ seeds or claiming that prior exact-case refusals are universal.
5. Look for a legitimate route to readable secure code; many seemingly different CFW routes converge on this missing capability.

## High-value contributions for new researchers

- Check the public algorithms against your own firmware and report version differences.
- Run the EMC emulator with your own IPL/NOR inputs and publish synthetic comparisons, not firmware.
- Review intruder/interleaving coverage and identify states the model omitted.
- Challenge the L2 unboundability proof with a concrete secure-side containment fact.
- Improve the public experiment dataset or correct an overstatement.

See `docs/technical/`, `data/experiments.csv`, and the project wiki.
