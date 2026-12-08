# Route: disc / Blu-ray at boot

*Page written 5 December 2026. Status: **closed** — the owner dropped this line on 4 December. Kept here for the record.*

## What it is, in plain words

The PS4 has a Blu-ray drive. The idea was to use a **burned disc left in the drive** as a boot trigger — the console's own drive, so not an "external device" in the sense the owner ruled out. Two angles were considered:

- **The disc parsers.** When a disc is present, the console reads its filesystem (UDF) and its menu metadata (XML files). A bug there could fire at boot. There is also a possibility that a crafted picture on the disc (the disc's tile/thumbnail) goes through the JPEG-1 decoder.
- **BD-J.** Blu-ray discs can carry Java programs ("BD-J"). A public jailbreak disc ("Bonk.iso" / BD-JB) uses this on 14.00.

## What we did

- **Set up a disc-burning toolchain** from public tools, for the console's own Blu-ray writer (`tools/disc-burn/`, `notes/disc-writer-setup.md`).
- **Reviewed the disc parsers.** The disc menu XML parser (expat) survived **770+ million** automated fuzz cases with zero crashes. The UDF/CD9660 mount parsers were reviewed and found bounded, except a thumbnail-decode path (`notes/disc-xml-second-read.md`, `notes/disc-parser-bounds.md`).
- **Checked whether BD-J auto-starts at boot.** It does **not** — even with a disc left in, the BD-J stack does not start on its own, so the public BD-JB disc would still need a disc-open plus a button press (`notes/disc-at-boot.md`, `notes/disc-jailbreak-14.md`).
- **Byte-reviewed the public jailbreak disc** (Bonk.iso) before any burn, finding real doubts about its provenance and a "one attempt per boot" risk (`notes/disc-jailbreak-review.md`).
- **Tried the JPEG-via-disc angle.** A disc-delivered JPEG achieved nothing on 14.00: the disc tile decodes at full size, so the scaled-decode JPEG-1 bug is not reached that way.

## Why it is closed

Two reasons:

1. **The burner never worked.** The Blu-ray writer's USB bridge kept resetting itself whenever a disc was loaded, so **nothing was ever burned**. Diagnosed as the drive's enclosure wedging; it would need a physical power-cycle of the enclosure or a different port (`notes/disc-first-burn.md`, `notes/disc-writer-diagnosis.md`).
2. **the owner closed the line (4 December).** The public BD-JB disc is not to be burned or used, and the disc-at-boot route is dropped. The JPEG-via-disc attempt had already achieved nothing on 14.00.

## What was NOT done

- No disc was ever burned, so no disc test ran on the console beyond the JPEG tile observation.
- The thumbnail-decode path on a disc was flagged as the one unbounded spot but not pursued to a conclusion once the line closed.

## Key notes in the repository

- `notes/disc-at-boot.md`, `notes/disc-jailbreak-review.md`, `notes/disc-jailbreak-14.md` — the analysis.
- `notes/disc-writer-diagnosis.md`, `notes/disc-first-burn.md` — why nothing burned.
- `notes/disc-probe-3.md`, `notes/disc-probe-3-crash.md` — the JPEG-via-disc attempt.
- `tools/disc-burn/`, `tools/expat-fuzz/` — the tools.
