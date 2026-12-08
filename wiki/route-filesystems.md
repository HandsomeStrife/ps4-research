# Route: filesystem mounts (UFS, exFAT, PFS, fsck)

*Page written 5 December 2026, updated 6 December (fsck settled in more depth, then a line-by-line read of its Sony-only code) and 7 December (the checker found to be skipped). A family of routes: the kernel reads and mounts several disk filesystems at every boot, so bugs in that code fire before any userland we control. The two best ones were **fixed by the 14.00 update**; a couple remain open.*

## Why filesystems are a good place to look

"Mounting" a filesystem means the kernel reads the structures that describe where files live on a disk. That reading happens **at every cold boot**, deep in the kernel, before the home screen. If a crafted disk image can make that reading code misbehave, we get a kernel bug at boot — the strongest kind. The PS4 uses several filesystem types: **UFS** (the FreeBSD Unix filesystem), **exFAT** (used on USB sticks and some internal partitions), **FAT**, and Sony's own encrypted **PFS**.

## UFS "Celsius" — FIXED on 14.00

**What it was:** a public bug (nicknamed "Celsius", credited to bollars, announced July 2026) in the FreeBSD `ffs_mountfs` code — an integer-overflow in the size calculation for a filesystem's summary structures. A malformed UFS partition triggers it at mount. The PS4 mounts internal UFS partitions at every cold boot, so this was a genuine second "disk data → kernel overflow at boot" candidate alongside the registry, with public analysis and image-builder tools.

**What we did:** studied the bug, identified the carrier on the console (`rnps_apps.img`, a 1 GB UFS image mounted at boot), and modelled the overflow offline (`notes/ufs-mount-overflow.md`, `tools/ufs-boot/`).

**Why it is dead:** the 14.00 update added the proper modern FreeBSD superblock validator and 64-bit size maths. A crafted image can no longer drive the bug. We confirmed this first-hand: 14.00 has new guard code (`ffs_mount: invalid superblock`) that 9.00 lacked, and the fix is correct and complete. This matches the public claim that Celsius was patched in firmware 13.50 (`notes/ufs-mount-1400.md`, `notes/ufs-fix-audit-1400.md`). **Do not spend console time here.**

## exFAT / USB-stick at boot — FIXED on 14.00

**What it was:** the PS4 auto-mounts a USB stick at boot with no prompt, and on 9.00 it reached a known bug (the "pOOBs4" exFAT up-case-table overflow, CVE-2022-3349) the moment the stick was inserted. The same bug also sits behind the internal exFAT partitions (`/update`, `/preinst`, `/preinst2`). This was rated a **weak but real** boot route (~5–10%) that needed only a crafted USB stick left in.

**Why it is dead:** 14.00 added the missing bounds check on the up-case-table length. We confirmed the new guard strings are present on 14.00 and absent on 9.00. This closes **both** the USB-stick route and the internal exFAT mounts (`notes/1400-recheck-and-diff.md`, `notes/usb-stick-boot.md`, `notes/exfat-boot-exploitability.md`).

Note that this route always meant a USB stick, which brushes against the owner's "no external device" rule — a stick left in the console's own port was treated as borderline-allowed, but it is moot now.

## RNPS fsck — OPEN (~3–5%)

**What it is:** before the (now-fixed) kernel UFS mount, the system runs **fsck** — a disk-repair program — on a dirty `rnps_apps.img`. The fsck code is a port of FreeBSD 9.0's `fsck_ffs`, and FreeBSD fixed several bugs in it over the years that Sony never took. Fuzzing found real bugs here, and the fsck binary is **byte-for-byte identical** on 14.00 (just shifted in memory).

**Status:** open, rated 3–5% for a self-starting jailbreak. It runs on an owner-writable file before the kernel mount, so it survives the UFS fix. One sub-part (`getdatablk`, where the size comes from) was never fully traced (`notes/n1-rnps-fsck.md`, `notes/ufs-fsck-upstream-audit.md`, `tools/ufs-fsck-fuzz/`).

**Settled in more depth on 14.00 (6 December), unchanged odds:**
- **The checker still runs the same way**, about 26 seconds into every cold boot: a ShellCore (home-screen) process looks at `rnps_apps.img`'s own "dirty" flag, and only if it is dirty does it run the full disk-repair pass on it — before the kernel ever mounts the file. The flag is simply a byte in the file, so whoever writes a crafted copy controls whether the checker runs on it.
- **Every known bug in the checker is still there, byte-for-byte.** The exact faulty machine instructions were compared one by one against the 9.00 copy (not just version strings): identical, just moved a fixed distance by the recompile. Sony added no new safety check to this specific program on 14.00.
- **14.00's big filesystem fix does not protect this route — and this is the reason why.** That fix (which closed the UFS "Celsius" bug, below) lives inside the kernel, and the kernel only ever sees this file *after* the checker above has already read and "repaired" it. So the fix runs too late to matter here; it closed a different, cleaner route instead. Simply marking the file "dirty" sends it down the path the fix never touches.
- **What a failure looks like:** a clean, non-memory-corrupting parse error makes the system quietly delete the bad file and rebuild a fresh one — self-healing, nothing lost. The dangerous case is a real memory-corruption bug firing, which kills the home-screen process and powers the console **off** — and the next boot meets the exact same bad file and does the same thing, i.e. a **boot loop**. Safe Mode still works and can recover it (reinstalling the firmware, or a full wipe, both already accepted by the owner as a last resort); planting a crafted copy of this file still needs the owner's go for that run, same as before.
- **Why the odds stay at 3–5% rather than higher:** every one of these bugs is a crash unless two things are known that nobody has offline — what sits in memory next to the checker's buffers at that moment in boot, and a way to read an address back out of that same process. Without both, one attempt just loops the boot.
*Evidence:* `notes/rnps-fsck-1400.md`.

**Deeper pass, later on 6 December (offline): one new bug, no new odds.** The first pass could not check the parts of the checker that are **Sony's own additions** (stock FreeBSD never had them): a "block-colour" metadata repair and the bodies of passes 3, 4 and 5. They were read line by line at their 14.00 positions, and the existing crash-detecting fuzz harness was run on the console image's *real* geometry (the 1 GiB image had already been copied read-only on 4 December, so no new console contact was needed).

- **New finding "F8" — a crash-grade bug in the block-colour repair.** The repair only runs when the image's header carries two non-zero Sony fields that a stock image leaves at zero, so nobody had ever exercised it. When it writes its metadata back (pass 5) it loops once per block of a Sony-chosen inode, but has room for only **12** block pointers and never stops at 12. A check notices "too large" but only prints a warning. If the inode claims more than 12 blocks, the code reads past its list on the stack and uses leftover stack bytes as **disk block numbers to write to**. Confirmed in both the decompile and the raw machine code.
- **What it is worth:** a stack *read* feeding disk writes — not a way to write ShellCore's memory, so **no code-execution gain**. A single try either runs off mapped stack and crashes the process (the console powers off at ~26 s: the same boot-loop risk as every other bug here) or scribbles 32 KiB blocks to a few disk offsets, corrupting the image in a way that rebuilds itself.
- **Passes 3, 4 and the rest of 5: no new bug.** The one inode-number check the new path makes is actually stricter than the already-known weak one.
- **The "is it clean?" pre-check does not stop any of this** — it never looks at the block-colour fields or inode size, so a crafted image marked "dirty" reaches F8.
- **True-geometry fuzzing found nothing new.** Every crash it produced is one of the already-known ones.

**Status unchanged: open, ~3–5%, and still blocked on the same two missing things** (what sits next to the buffers at 26 s into boot; a way to read an address back). Planting any crafted image still needs the owner's go. *Evidence:* `notes/rnps-fsck-1400-deep.md` (offline; no image crafted).

**7 December: the checker is being skipped — so this is a "plant once" route.** The 6 Dec analysis ended on a single yes/no question: does a normal, clean power-off leave the disk image marked clean (checker skipped) or dirty (checker runs on every boot)? It matters because "runs every boot" would need no setup beyond making the file malicious, while "skipped" needs a crafted *dirty* image planted once.

- **The checker runs only when one byte says dirty — read from the code on 6 Dec** (a nonzero "clean" byte skips the checker; zero runs it). That byte is ordinary file content on the hard drive, not flash.
- **The first way to read the answer failed — structurally.** The plan was to read the kernel's message log after a clean power-off and cold boot and look for the checker's output. It was tried three times (7 Dec): once the payload loader refused the connection (probably used up by an empty "are you listening?" check, so a rule was recorded), once 11 hours after boot (the 64 KB log had wrapped), and once on a **fresh** cold boot, promptly — where the oldest surviving line was already ~26 seconds into boot. The checker's lines come from the first few seconds, before GoldHEN's loader is even listening, and the log is overwritten by then. **That method is retired**; the tool itself worked perfectly and is proven.
- **The cheaper way worked, with no payload at all.** When the checker *finishes*, it re-stamps four backup copies of the image's header, and nothing else ever rewrites them. So a read-only FTP copy of the image is a durable "did the checker ever finish?" record. Copies taken 4 Dec, 7 Dec 09:04 (after a normal power-off and cold boot) and 7 Dec 11:55 (after a hard power-button reboot that showed the improper-shutdown notice **CE-36329-3**) all show the **same** backup counts (a near-empty, 0-directory state) while the live front copy shows the real 3-directory state; and between the 09:04 and 11:55 copies **not one byte** of any backup changed. (A few identification bytes had changed once between 4 Dec and 7 Dec; the later copies showed that was a one-off, not routine boot maintenance.) So the checker **did not run to completion on any of those boots.**
- **Leading reading:** the image was still marked clean at those boots, so the checker was skipped, even after a hard power-off. An improper shutdown does **not** reliably arm it. So the realistic route is: **write a crafted dirty image once** (a rename-over of the file, since the old one is mounted), reboot, and the checker runs on it next boot — Ensō-style.
- **Honest limits:** why a hard reboot left the image clean is not proven (clean unmount vs never dirty vs 14.00's own lifecycle). A checker that *started* and crashed before finishing would also leave the backups unchanged, though the console came up healthy with no boot loop, which argues against it. The copies span several boots rather than isolating a single one. And the earlier sentence on this page that "the checker still runs the same way about 26 seconds into every cold boot" should now be read as "**when** the dirty byte is zero".
- **Odds unchanged, ~3–5%.** Either way the ceiling is the same two missing pieces (what sits next to the buffers; an address-leak channel), and one untried shot is still a crash or boot loop, not control. Planting an image still needs the owner's go.

*Evidence:* `notes/rnps-fsck-when-1400.md` (the gate, read from the code), `notes/rnps-fsck-evidence-1400.md` sections 8–9 (the two read-only copies), `notes/msgbuf-1400-run-1.md` (the retired method, runs 1–3). The copies themselves stay on the server under `dumps/rnps/`.

## PFS compressed-read — CLOSED (real but a dead end)

**What it is:** Sony's own encrypted filesystem (PFS) has a decompression step in the kernel. An unbounded copy there (`pfs_dec_sub`, reached via `ffs_cmp_bread`) overflows a fixed 64-kilobyte region.

**What we did:** confirmed the overflow is real, and **triggered it live on the console three times across three separate boots with no crash each time** (a notable result — the bug fires cleanly). But offline analysis then showed the 16 overflowed bytes **only ever land in unused scratch memory** — there is nothing useful next to the buffer to corrupt. So it is a genuine bug that goes nowhere (`notes/pfs-ufs-test-full2-analysis.md`, `notes/pfs-read-inflate-verify.md`).

**A caveat kept for the record:** the overflow needs an in-memory "compressed" flag that no normal retail file carries, so even the trigger is artificial. Flagged a dead end, not a regression — the UFS fix did not touch it, but it was never a live route (`notes/ufs-fix-audit-1400.md`). The theme-image version of this bug is behind a signature gate (see [Other closed routes](route-other-closed.md)).

## FAT — refuted

The FAT12/16/32 mount path was analysed and found to have no memory-corruption bug, only a possible boot hang (`notes/fat32-internal-mount.md`).

## The shared risk

All of these fire at cold boot, so a bad image can **panic the kernel before the home screen, and loop Safe Mode too**. Recovery is disk-level. These are never tested with a planted image without the owner's go. See [Safety & recovery](safety.md).

## Prior art

The UFS/Celsius bug is public; everyone else uses it as a *runtime* kernel exploit (triggered by a disc or the browser mounting an external drive). Nobody published using it **at boot** — which was our angle, now closed by the patch. The exFAT-at-boot hazard is documented only as a warning in the pOOBs4 README (`notes/prior-art.md`).

## Key notes in the repository

- `notes/ufs-mount-1400.md`, `notes/ufs-fix-audit-1400.md` — the Celsius fix on 14.00.
- `notes/usb-stick-boot.md`, `notes/exfat-boot-exploitability.md` — the exFAT route and its fix.
- `notes/n1-rnps-fsck.md`, `notes/ufs-fsck-upstream-audit.md`, `notes/rnps-fsck-1400.md`, `notes/rnps-fsck-1400-deep.md` — the fsck route (open; the deep note adds bug F8).
- `notes/pfs-ufs-test-full2-analysis.md` — the PFS dead end.
- `tools/ufs-boot/`, `tools/exfat-boot/`, `tools/ufs-fsck-fuzz/`, `tools/pfs-ufs-test/`, `tools/pfs-peek/` — the tools.
