# PS4 boot-persistence research wiki

_Last updated 8 December 2026._

This wiki explains an owner-authorised research project on a PlayStation 4 Pro, beginning on firmware 9.00 and continuing on 14.00. It is a sanitised public record: no Sony firmware, copied code, keys, console-unique dumps, or payload binaries are distributed.

## Goal and current result

The project investigates two related outcomes:

- **Boot persistence:** automatically recovering a jailbreak after power-on without user interaction or an attached device.
- **True custom firmware:** changing trusted boot software in a way the console accepts after a complete power loss.

Neither has been achieved. GoldHEN and other runtime modifications remain volatile. The work has nevertheless produced reusable emulators, detailed protocol maps, confirmed memory-safety findings, and a large body of exact negative results that should prevent duplicated effort.

Read **[Current status](../docs/status.md)** in the repository and the **[Late research update](late-research.md)** for the most recent EMC/SAMU work.

## Start here

1. **[How the PS4 boots](how-ps4-boots.md)** — the security boundary in plain language.
2. **[Timeline](timeline.md)** — how the research and owner decisions evolved.
3. **[Findings](findings.md)** — confirmed bugs and protocol facts.
4. **[Routes](routes.md)** — attack surfaces, outcomes, and why routes were pursued or parked.
5. **[Late research](late-research.md)** — NOR-v2 FUZ, OC-59/OC-65, return-5 semantics, M3, and the latest negative analyses.

## Research areas

| Area | What the project learned | Current state |
|---|---|---|
| [Secure processor](route-secure-processor.md) | Module loading, authentication traffic, CCP key-slot boundaries, and hundreds of exact mutation refusals. | No accepted modified module or readable secure code. |
| [EMC / southbridge](route-emc.md) | Real-firmware emulation, allocator geometry, over-read observations, and a staged M1–M3 experiment ladder. | M1 measured; OC-66 established formally clean M2; OC-67 demonstrated M3 FIRED on hardware. All remain runtime-only. |
| [Registry](route-registry.md) | A real kernel memory-safety defect and its one-shot repair/disarm behaviour. | Control and persistence remain unsolved. |
| [Filesystems](route-filesystems.md) | Mount/parser attack surface, public bug applicability, and fsck behaviour. | Several historic bugs are patched by 14.00; no persistent chain. |
| [SQLite](route-sqlite.md) | Boot-time database corruption and denial-of-service behaviour. | No demonstrated controlled write-to-code-execution chain. |
| [Web views](route-web.md) | Boot database reachability, old SQLite defects, process sandboxing, and memory permissions. | Weak lead; over-reads only in the current fuzzing results. |
| [Images](route-images.md) | Image decoder bugs and trigger reachability. | No usable persistent exploit chain. |
| [Disc](route-disc.md) | Disc authentication traffic and challenge/response data flow. | No secure-boot lever; initiated property probes not justified. |
| [Boot file survey](route-boot-survey.md) | Thousands of boot-time file reads and the small writable subset worth examining. | A reachability map, not an exploit by itself. |
| [Other closed routes](route-other-closed.md) | Themes, NVS flags, SPK, network/device routes, and prior-art constraints. | Exact closure reasons recorded individually. |

## For independent researchers

- Use the **[public technical notes](../docs/technical/README.md)** for offsets, algorithms, and validation questions.
- Run the **[EMC emulator](../tools/emc-emu/README.md)** with your own legally obtained IPL/NOR images.
- Compare against the **[sanitised experiment dataset](../data/experiments.csv)**.
- Follow **[Validation](../docs/validation.md)** and **[Contributing](../CONTRIBUTING.md)** when submitting a correction or extension.

References such as `notes/example.md` in older wiki prose identify the private evidence archive. They are provenance labels, not promises that every raw note is public.

## Evidence language

- **Confirmed** means independently derived or measured for the stated case.
- **Hardware** means observed on the console; **emulator** means a model executing firmware with named stand-ins.
- **Exact-case negative** means those inputs were rejected; it is not a universal impossibility proof.
- **Open** means a question remains, not that a route is likely to work.
- Percentage estimates in older pages are researcher judgements, not measured probabilities.

## Safety and redistribution

See **[Safety & recovery](safety.md)** and the repository's **[Publication policy](../docs/publication-policy.md)**. Emulator agreement does not make a hardware experiment safe. Do not upload firmware or console-private material when discussing or extending these pages.
