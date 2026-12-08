# Publication policy

The private working archive contains proprietary firmware, console-unique data, raw logs, exploit payloads, and third-party reference copies. The public repository is an allowlisted export, not a mirror.

## Public by default

- Original explanations, summaries, diagrams, and research methodology.
- Factual interface information needed for interoperability: offsets, field sizes, message roles, status codes, and experiment outcomes.
- Original host-side source and tests with no bundled proprietary input.
- Synthetic or sanitised fixtures and machine-readable result summaries.
- Links to public prior art with attribution.

## Withheld

- Sony firmware and any decrypted/encrypted firmware image or substantial excerpt.
- Copied Sony instruction bytes, signature arrays, disassembly listings, or payload binaries embedding such material.
- Cryptographic keys and material plausibly usable as a key dump.
- Console-unique NOR/NVS/syscon/registry contents and private network or account data.
- Raw payload executables, copied third-party wiki/source trees, and proprietary recovery packages.
- Operational flash-writing, firmware-update, or other tooling whose distribution creates an outsized safety or takedown risk.

## Review test for new material

Before publication ask:

1. Is this original expression or a copy of firmware/third-party material?
2. Does it contain a key, private identifier, credential, or console-unique dump?
3. Could the same validation be performed with a synthetic fixture or a user-supplied local image?
4. Does the text distinguish factual reverse-engineering results from copyrighted excerpts?
5. Would a binary or source file be safer and more useful as a schema, algorithm, or host-side test?

If the answer is uncertain, leave it out and publish an original summary instead.

This is a conservative project policy, not legal advice. Its purpose is to keep the collaborative record useful while avoiding redistribution of proprietary or console-private material.
