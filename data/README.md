# Experiment data

`experiments.csv` is a sanitised index of representative experiments and analysis milestones. It is intended for filtering and independent review, not as a replacement for the technical notes.

## Schema

| Column | Meaning |
|---|---|
| `entry_id` | Stable public identifier for the experiment or grouped campaign. |
| `date` | UTC calendar date of the main result. |
| `firmware` | Firmware to which the result applies; `model` means host/emulator-only work. |
| `area` | Component or research route. |
| `experiment` | Short description of the action or analysis. |
| `observation` | Sanitised outcome; no proprietary bytes or console-unique data. |
| `scope` | What the result does and does not establish. |
| `evidence` | `static`, `host`, `emulator`, `hardware`, or a combination. |
| `review` | Whether an independent review/re-derivation is recorded. |
| `public_reference` | Public page with more context. |

## Adding rows

- Group long repetitive campaigns when their input generator, safety contract, and outcome class are the same.
- Preserve incident and false-negative rows; they document important model limitations.
- Never add keys, firmware bytes, full private logs, NOR/NVS hashes, network details, or console identifiers.
- Use “exact cases” rather than “route closed” unless a code proof supports the broader claim.
- Update the referenced public page in the same pull request.
