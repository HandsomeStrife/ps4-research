# Contributing

Contributions that reproduce, contradict, or extend the research are welcome. Negative results and corrections are as valuable as new leads.

## Useful contributions

- Reproduce a host-side model or emulator result using your own legally obtained firmware.
- Re-derive a parser, field layout, or return-code path and show where the public note is wrong.
- Add synthetic regression tests for a safety or classification invariant.
- Add sanitised experiment outcomes, including refusals and inconclusive runs.
- Improve explanations, diagrams, schemas, or links between findings.
- Review the difference between exact-case evidence and a claimed universal closure.

## Evidence standards

Label claims clearly:

| Label | Meaning |
|---|---|
| `[code]` | Read from code or an image; give enough location/context for another researcher to find it. |
| `[data]` | Observed in a sanitised log, dump-derived value, or experiment record. |
| `[test]` | Produced by a host test or emulator; identify the model and its limits. |
| `[inf]` | Interpretation or probability judgement, not a direct measurement. |

Do not write “proved on hardware” for an emulator result. Do not turn a set of refused mutations into “the whole route is impossible.” Record the firmware, hardware model where relevant, exact input class, outcome, and coverage limits.

## Never submit proprietary or private material

Pull requests and issues must not contain:

- Sony firmware, decrypted/encrypted images, copied code, or disassembly listings;
- cryptographic keys, key dumps, or console-unique NOR/NVS/registry material;
- raw payload binaries or copied third-party source/wiki mirrors;
- private IP addresses, account details, tokens, chat IDs, or session transcripts;
- copyrighted logs or firmware excerpts beyond the minimum factual values needed to explain a result.

Use synthetic fixtures. If a tool needs firmware, make it accept a local path supplied by the researcher and skip cleanly when that path is absent.

## Development workflow

1. Open an issue describing the claim you intend to validate or change.
2. Keep changes scoped and cite the public note or experiment row affected.
3. Add or update tests for host-side code.
4. Run the documented offline test suite.
5. Explain any result that differs from the published record.
6. Submit a pull request with a sanitisation check completed.

## Hardware experiments

This repository does not accept operational instructions to write boot flash, change syscon/NVS state, or perform risky updates. Emulator safety does not make a hardware run safe. Do not ask maintainers to run unreviewed payloads on a console.

## Licence

By contributing, you agree that your original public contribution is distributed under the repository's MIT Licence. You must have the right to contribute it.
