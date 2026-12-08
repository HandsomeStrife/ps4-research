# PS4 boot-persistence research

Original research notes, host-side analysis tools, and experiment records from an owner-authorised investigation of boot persistence on a PlayStation 4 Pro. The work began on firmware 9.00 and continued on 14.00.

**Status:** no persistent jailbreak or custom firmware has been achieved. This repository is a research record and collaboration base—not a CFW release or plug-and-play jailbreak.

Recent runtime milestones are a formally clean EMC M2 (`RING PRESENT`) at OC-66 and hardware-verified M3 relocation/readback (`M3 FIRED`) at OC-67, both with clean recovery and unchanged boot/CoreOS regions. Neither milestone is persistent CFW, chip code execution, or a signing/secure-loader bypass.

## Read first

- **[Project wiki](https://github.com/HandsomeStrife/ps4-research/wiki)** — the browsable explanation of the boot chain, findings, routes, experiments, and dead ends.
- **[Current status](docs/status.md)** — what is established, what remains blocked, and the next useful experiments.
- **[Technical notes](docs/technical/README.md)** — formats, offsets, algorithms, and results intended for independent validation.
- **[Experiment index](data/experiments.csv)** — sanitised, machine-readable outcomes.
- **[Validation guide](docs/validation.md)** — how to reproduce or challenge a result without proprietary material.
- **[Contributing](CONTRIBUTING.md)** — review standards and how to submit findings.

## What others can build on

The public material is designed to help researchers:

1. understand the PS4 Pro boot and module-verification surfaces;
2. reproduce host-side models and emulator experiments using **their own legally obtained firmware**;
3. check the exact scope of positive and negative results;
4. avoid repeating hundreds of refused or unsafe experiments;
5. extend the analysis without mistaking emulator behaviour for hardware proof.

Factual offsets, field layouts, algorithms, and experimental observations are included where they are needed for interoperability and validation. References to `notes/...` in the prose identify the private evidence archive; those source files are not all public.

## What is deliberately not distributed

No Sony firmware, decrypted or encrypted images, copied Sony code/disassembly, cryptographic keys, console-unique NOR/NVS data, raw payload binaries, copied third-party wiki pages, or proprietary recovery packages are included. Console payloads and operational flash/update tooling are also withheld from this export.

Do not upload those materials in issues or pull requests. See [Publication policy](docs/publication-policy.md).

## Repository layout

```text
wiki/                 Markdown source for the GitHub wiki
docs/                 Public status, methodology, and technical notes
data/                 Sanitised experiment records and schemas
tools/                Original host-side analysis tools (no firmware bundled)
.github/              Contribution and issue templates
```

## Using the tools

The host-side tools never require you to download firmware from this project. Some accept locally supplied images; tests use synthetic data or skip when a private image is unavailable. See [Validation guide](docs/validation.md) and the README under each public tool directory.

## Safety and scope

Research was performed on the owner's console. Experiment only on hardware you own, keep modified consoles off PSN, and do not use this material for piracy, licence bypass, cheating, or interference with online services. Emulator agreement is not evidence that a hardware experiment is safe.

## Licence

The original public documentation, datasets, and host-side source in this repository are available under the [MIT Licence](LICENSE). This licence does **not** grant rights to Sony firmware or any other third-party material, which is not included.

## Disclaimer

Research software and documentation are provided without warranty. Many experiments can crash a console; boot-chain and flash experiments can cause permanent damage without suitable recovery hardware. Nothing here asserts that a persistent CFW method is public, proven, or safe to deploy.
