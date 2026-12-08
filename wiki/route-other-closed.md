# Route: other closed routes

*Page written 5 December 2026. A collection of routes that were assessed and **dropped** — each with why, so the record is complete and nobody re-treads them without reason. "Closed" here means low odds or a dead end, not that it was impossible.*

## param.sfo — CLOSED (~1%)

`param.sfo` is a small settings file that describes an app (its title, version, flags). It is parsed at boot. The parser was read closely and found **memory-safe for writes** — no overflow a crafted file could exploit. Rated ~1% and not pursued (`notes/sfo-boot-parser.md`).

## Home-screen themes — CLOSED (confirmed)

Themes are packages that change the home-screen look. The hope was that some part of a theme package is parsed **without a signature check** at boot, giving a way in. The finding, independently confirmed: **every byte that matters is cryptographically checked at every boot**, with no gap. A modified theme package cannot mount. The theme's own encrypted image key could not be derived (the public tool's chain fails at the final RSA step), and the outer compression layers are not reachable. The kernel PFS compressed-read bug sits behind this same signature gate, so it is not a boot route either (`notes/theme-gates-verify.md`, `notes/pfs-forge-gates.md`, `notes/theme-key-and-pfs-format.md`, `notes/addcont-container-entries.md`).

*(For the record, the owner's installed theme — the FINAL FANTASY VII REMAKE Tifa dynamic theme — was backed up raw to the server in case of a wipe. That is a recovery note, not a route.)*

## LAN / network services — CLOSED (the owner's rule)

Several network services run at boot (mDNS/zeroconf discovery, and the PPPwn-style network jailbreak). Any of these could in principle be a trigger — **but they all need packets sent from another device at boot**, which the owner ruled out ("no external device of any kind for the boot trigger, including the always-on home server", 3 December). So all LAN-service routes are closed by decision, not by analysis (`CLAUDE.md`).

## Southbridge / EAP — CLOSED (~1–3%)

The EAP is a secondary ARM processor in the southbridge. fail0verflow's public work shows it can be compromised — **but only in rest mode**, not from a cold boot. Since the project wants **cold-boot** persistence, the southbridge/EAP route gives no foothold. Rated ~1–3% and closed (`notes/route-a-southbridge.md`). This agrees with every public source.

## NVS and /dev/spk — CLOSED (no parser bug)

- **NVS** is a small non-volatile settings store. Its consumers read **fixed-offset flag bytes**, not a parsed structure, so there is no parser to attack.
- **`/dev/spk`** is a device whose data is a CRC32-checked "SPKF" table — but it only ever **picks DRAM addresses for DMA reads**, with no path to code execution.

Both are dead ends on either firmware (`notes/nvs-and-spk.md`).

## XML (expat) — CLOSED / FIXED

The disc menu metadata is XML, parsed by the **expat** library. Two reasons it is closed: (1) no **writable** HDD input reaches any boot-time XML parser (the disc route is closed anyway); and (2) on 14.00 Sony **upgraded expat from 2.2.0 to 2.6.2**, closing every known bug in between. The parser also survived 770+ million fuzz cases. Closed on both counts (`notes/boot-xml-parsers.md`, `notes/disc-xml-second-read.md`, `notes/expat-220-fuzz.md`).

## JSON and small .dat parsers — CLOSED

Sony's JSON libraries (`libSceJson`, `libSceJson2`) and various small `.dat` config parsers (`user_list.dat`, `config.dat`) were audited and found **memory-safe for writes** — no overflow found. An older JSON library can be made to eat memory on a cut-off string, but that is a crash, not control. Closed, though the main `sce::np::JsonParser` was never fully examined on either firmware and is listed as a thin spot in [What we missed / gaps](gaps.md) (`notes/json-and-small-parsers.md`, `notes/userlist-config-parsers.md`).

## GEOM / GPT partition parser — REFUTED

The kernel's partition-table (GPT) parser is stock FreeBSD with a known overflow, but it is **panic-only** (a crash, not control), rated ~2%. Not pursued (`notes/gpart-boot-parsers.md`).

## PlayGo — CLOSED (~0%)

PlayGo (the system that streams game data) has parsers with an over-read, but they are **not boot-time** and give ~0% as a boot route (`notes/playgo-boot-parser.md`).

## Party / Game-Live-Streaming images — CLOSED (~1%)

The Party/broadcast app decodes images, but this is **not a cold-boot path** at all; ~1% odds. Recommended closed (`notes/party-gls-images.md`).

## Boot logging — CLOSED

There is no way to make the console's boot logging more verbose without already having code execution — so it cannot bootstrap a route (`notes/boot-logging.md`).

## Firmware 13.52 as a bounty angle — REFUTED

A side idea (decrypt an intermediate firmware for bug-bounty comparison) was dropped: 13.52 cannot be decrypted offline with public tools, and it is no longer the current release anyway (`notes/fw-1352-feasibility.md`).

## Key notes in the repository

Each route above cites its private evidence note(s); the complete private research index is not distributed.
