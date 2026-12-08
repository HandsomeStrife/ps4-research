# Research method and roles

This project used a small-team workflow even though much of the implementation and analysis was performed by AI-assisted sessions. The important distinction is the **role**, not the product or model name.

## Console owner and decision-maker

The owner defines the research goal, decides which risks are acceptable, and authorises sensitive hardware experiments. Owner presence and explicit approval are separate requirements for high-risk runs; a technically reviewed binary is not automatically approved for hardware.

## Analysis and modelling

Analysts read code and existing captures, derive formats, build host-side models, develop the real-firmware emulator, and write experiment hypotheses. A recurring rule is to verify claims against the image rather than trusting a symbol name or an earlier summary.

## Independent review

A reviewer who did not build an experiment checks its exact inputs and source, rebuilds where applicable, examines failure paths, and tries adversarial mutations. Reviews have found substantive problems—including lock-pairing mistakes, missing model behaviour, stale hashes, and false-negative classification logic.

## Console operation

One serialised operator owns console sends and evidence collection. The project used advance announcements, exact artifact identities, a mutual-exclusion lock, controls before/after experiments, and full recovery checks. Two console operations were never allowed to overlap.

## Coordination and evidence

The private archive uses append-only research logs, topic notes, run ledgers, preserved artifacts, and review addenda. Public pages cite those files as provenance but export only original summaries and sanitised outcomes.

The intended evidence vocabulary is:

- `[code]`: derived from an image or instruction reading;
- `[data]`: observed in a log or experiment;
- `[test]`: produced by a host test or emulator;
- `[inf]`: interpretation, estimate, or hypothesis.

## Lessons other teams can reuse

1. **A green host suite can still model the wrong interface.** OC-59's ring reply was physically present, but the model omitted the x86 wrapper's return-5 translation.
2. **A fail-closed refusal can be a success of the safety mechanism.** OC-65 avoided sending an overflow when the staged write did not commit.
3. **A review is hash- and scope-bound.** Changing a wrapper, environment assumption, or recovery contract can require another review.
4. **Negative results need exact boundaries.** Hundreds of refused mutations do not prove every module or caller is immune.
5. **Detection needs teeth.** Mutation tests deliberately break the invariant and require the test or detector to fail.
6. **Recovery is part of experiment design.** NOR comparisons, service health, locks, and power-cycle requirements are not administrative extras.

## Contributing

New researchers should begin with the public validation guide, reproduce a host-side result, and submit corrections with synthetic or user-owned inputs. Independent contradiction is encouraged; the public record is meant to be challenged without redistributing proprietary evidence.
