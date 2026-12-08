# Route: image and font decoders (JPEG-1)

*Page written 5 December 2026. The home screen decodes icons and pictures at boot; a bug in a decoder could give code running as the home screen. **JPEG-1** is the project's best-understood confirmed bug — but it has stalled.*

## Why image decoders are a good place to look

The home screen shows an icon for every installed app. To do that it **decodes** picture files (JPEG, PNG, GIF, and so on) at boot. Decoders are notoriously bug-prone, and the icon files live on the disk, so they are attacker-writable data read by trusted code at boot.

## JPEG-1 — the headline bug (confirmed, but stalled)

**What it is:** `libScePsm` (a system library) decodes scaled JPEG images using a version of the well-known IJG **libjpeg** code (pinned to version 9c). Sony's wrapper around it has a bug: when a JPEG is decoded at a reduced scale, the decoder writes **more pixel data than the destination buffer was sized for** — a heap overflow. An app icon (`icon0.png`, which despite the name can be a JPEG) is decoded at every home-screen start, so this fires at boot from an owned-title icon.

**What we did:**
1. **Reproduced it on the server** — rebuilt Sony's wrapper logic as code, with a harness, an encoder and an allocator-aware simulator, and derived the exact overrun-size formula (`notes/jpeg1-exploit.md`, `tools/jpeg1/`).
2. **Pinned the libjpeg version** to 9c by binary comparison, correcting an earlier guess of 9b (`notes/libjpeg-version-pin.md`).
3. **Crafted test icons** whose overrun amounts were predicted exactly (`tools/jpeg1-gen/`).
4. **Triggered it live on the console three times** with growing overflow sizes (**56, then 4,368, then 116,480 bytes**). The home screen **survived every time**, because the memory manager it overflows into does no integrity check. The corrupted pixels in the resulting on-screen tile matched the predicted formula — strong confirmation the bug behaves as modelled.
5. **Confirmed unchanged on 14.00** — the `DecompressImage` function is byte-for-byte identical, so the bug carries over (`notes/jpeg1-1400.md`).

**Where it stalled:** to exploit the overflow we need to know **where in memory the overflowing bytes land**, so we can corrupt something useful. Despite a long hunt — **17+ memory-snapshot runs across one night**, plus hook-based tools that watch the decoder return — the team **still could not locate the decode buffer** in the heap (`notes/jpeg1-wholeheap-analysis.md` through `-3.md`, `notes/jpeg1-hook-design.md`). The bytes clearly land somewhere (the on-screen corruption proves it), but not in the heaps that were snapshotted. This is the current blocker.

**A useful property, and a limit:** the overrun pixels are partly controllable, but **every fourth byte is forced to 0xFF** by the decode maths, so attacker-chosen pointers cannot be written cleanly — which limits how directly the overflow can be weaponised.

**Bug-bounty angle:** JPEG-1 is written up as a draft Sony bug-bounty report (`notes/jpeg1-report-draft.md`). A visible crash demonstrator was deliberately **not** built, because making a bug reliably crash counts as exploit development, which is reserved for the owner's explicit go.

## Thumbnail library — CLOSED (parked)

An overnight fuzzing farm on 14.00 found a **real heap overflow** in the picture-thumbnail library `libSceImageUtil`: a crafted JPEG writes up to ~263 KB of mostly-chosen bytes (again with every fourth byte forced to 0xFF), rated **5–10%** for control. **But it is not a boot route:** nothing reaches it without a user action like saving a screen capture or opening the gallery. Parked as not-boot-reachable (`notes/fuzz-farm-1400.md`, `notes/imageutil-reach-1400.md`).

## FreeType fonts — OPEN but untested

The system renders fonts at boot using **FreeType** (version ~2.4.11) statically linked into `libScePsm`. It was fuzzed offline, but it is **hard to feed**: the fonts live on a read-only partition (`/preinst`), so getting a crafted font in needs a raw-volume write we do not have. Untested, low priority (`notes/freetype-boot.md`, `tools/freetype-fuzz/`).

## Other image decoders — equivalent, not pursued

PNG, GIF, BMP and DDS decoders were surveyed. They are logically equivalent on 9.00 and 14.00 (recompiled, same size). One concrete gap: the **BMP run-length-encoded body is never actually read** by the decoder on either firmware, so a bug class there is moot. Avatar/icon decoders were inventoried and corrected (`notes/avatar-decoders.md`, `notes/image-and-small-parsers.md`, `tools/img-fuzz/`).

**Re-checked 6 December against the full boot-time-parser ranking:** JPEG-1 was re-confirmed byte-for-byte unchanged on 14.00 (now including the surrounding image library, not just the decoder itself) — still the project's best-proven bug, still stalled for the same reason. The other decoders were re-ranked lowest of the ten candidates checked that night: a size gate blocks the overflow classes that would matter, and the modern, unchanged PNG library leaves only unaudited corners (the BMP run-length body, animated-PNG compositing, the GIF parser) that would need fresh fuzzing, not a version check, to say anything more. See `notes/boot-parsers-1400.md`.

## Recovery cost

Low for JPEG-1: it is a userland crash at worst, the home screen auto-restarts, and GoldHEN's FTP survives (confirmed on the console). A planted icon is easy to delete over FTP. This makes it a relatively safe route to experiment with.

## Honest odds

JPEG-1 is the **best-understood** confirmed bug in the project, but it is **blocked** on locating the decode buffer; until that is solved, it cannot progress to control. No firm odds are given beyond "best-understood, stalled". The thumbnail bug has decent control odds but is not boot-reachable. Fonts are untested.

## Key notes in the repository

- `notes/jpeg1-exploit.md`, `notes/jpeg1-alloc-site.md`, `notes/jpeg1-tile-photo.md` — the bug, the allocation, the live confirmation.
- `notes/jpeg1-wholeheap-analysis-3.md`, `notes/jpeg1-hook-design.md` — the stalled buffer hunt.
- `notes/jpeg1-1400.md`, `notes/libjpeg-version-pin.md` — 14.00 and version.
- `notes/fuzz-farm-1400.md`, `notes/freetype-boot.md` — the thumbnail bug and fonts.
- `notes/boot-parsers-1400.md` — the 6 December ranked re-check of JPEG-1 and the other decoders against eight other boot-time parsers.
- `tools/jpeg1/`, `tools/jpeg1-gen/`, `tools/jpeg1-heapdump/`, `tools/jpeg1-hook/`, `tools/jpeg1-runtime/` — the tools.
