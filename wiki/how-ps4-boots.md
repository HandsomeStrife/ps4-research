# How the PS4 boots, and where the security lives

*Page written 5 December 2026. A plain-words tour, for a reader who is not a security specialist. Every technical term is explained the first time it appears.*

## The one-sentence version

When you press the power button, a chain of small programs hands control to larger ones, and at each handoff the thing about to run is **checked for a valid Sony signature** before it is allowed to start — so to make the console run our own software at boot, we need either a signature we cannot forge, or a **bug** in one of those programs that lets us take over before the check matters.

## The players, from smallest to largest

Think of the console's startup as a relay race. Each runner checks the next runner's bib before handing over the baton.

### Syscon — the power manager

A tiny separate chip (a Renesas microcontroller) that controls power. It is the very first thing alive. It is left alone in this project: reading it needs **voltage glitching** (deliberately disturbing the chip's power to make it misbehave — a hardware attack), a bad write stops the console powering on at all, and it never reads anything from the hard disk, so it does not help the boot-time goal.

### EMC — the boot chip (also called the "Embedded Controller")

A small ARM processor inside the southbridge chip. On this console it is a "Belize" EMC. It runs its own startup code (its **IPL**, Initial Program Loader) from the NOR flash. The EMC is important for two reasons:

- It is the **only chip that writes to the NOR flash**. That makes it a possible foothold — but it also makes experimenting with it a brick risk, because a crash could make it write bad data to NOR.
- It has a confirmed bug in its HDMI-handling code (see [Boot chip (EMC)](route-emc.md)).

### NOR flash — the small on-board memory chip

A memory chip on the motherboard (a Macronix MX25L25635F) holding part of the startup software, the firmware version record, and some per-console data. We have **two identical backup copies** of it, read in software through GoldHEN. If NOR is ever corrupted the console will not turn on, and software cannot restore it — which is why a **hardware programmer** (a Raspberry Pi Pico wired to the chip) is being arranged as an "undo button". See [Safety & recovery](safety.md).

### SAMU — the secure processor

This is the heart of the console's security. The main chip (the "APU", which holds the normal CPU cores) also contains a second, small, walled-off processor called **SAMU** (Secure Asset Management Unit). SAMU holds the important cryptographic keys, baked into the chip when it was made. The crucial points:

- The main CPU — even with full kernel control from GoldHEN — **cannot read inside SAMU**. The hardware walls it off. So no dump we take contains SAMU's keys or its code.
- When the system needs something decrypted or a signature checked, it **passes SAMU a request**, like passing a note under a door, and gets back the answer, never the key.
- SAMU checks an **RSA-2048 signature** on the secure loader before running it. That uses Sony's public key (built into SAMU); the matching private key needed to sign a modified version is at Sony, not on the console. So even with every key on the console you could *read* the boot code but not make the console accept a changed version.

The only realistic software way past SAMU is a **bug in SAMU's own code**, reached through the requests it accepts. That is what the [secure processor](route-secure-processor.md) experiments are about. The alternative is hardware fault-injection, which needs specialist equipment.

### The secure loader and CoreOS

Encrypted, signed programs on the NOR and the disk that SAMU verifies and then runs. They bring up the rest of the system. Because they are encrypted with keys only SAMU holds, we cannot read them; because they are signed, we cannot change them.

### The kernel — the core of the operating system

The PS4's kernel is based on **FreeBSD 9.0** (an open-source operating system), heavily modified by Sony. This is where GoldHEN's existing exploit gets control once the system is running. A bug in the kernel that is reachable from attacker-controlled data **at boot** would be the prize — for example, the registry overflow ("Candidate A"). The kernel mounts several internal disk filesystems at every boot, and reads the registry and other data files, so its parsers (the code that reads those formats) are an attack surface.

### ShellCore and ShellUI — the home screen

Once the kernel is up, large userland programs run: **ShellCore** (the background brain of the home screen) and **ShellUI** (the visible home screen). These open databases (SQLite), decode icons and pictures (JPEG, PNG), read settings files, and — relevant here — start a **hidden web view** at boot that runs a browser engine. Bugs in any of these parsers could give "userland code execution" (running our own code as one of these programs), which could then fire the existing kernel exploit.

### The hidden web view ("Manx")

At every boot, the system quietly starts a small web view using an old WebKit browser engine (nicknamed "Manx", version 601.2). It is old enough to still contain a browser bug that is public knowledge. If we can make that view load a page of ours, that bug plus the public kernel exploit could give a self-starting jailbreak from a file on the console's own disk. See [Web view (Manx)](route-web.md).

## The two shapes of a win

Everything in this project is one of two shapes:

1. **A self-starting jailbreak.** Find a bug in something that reads **attacker-writable data** (a disk file, the registry, cached web data) during a normal boot → get our code running → fire the existing kernel exploit → load GoldHEN. No signature is broken; we just sneak in through a parser bug before anyone checks. This is the same shape as the PS Vita's "Ensō". Most routes in this wiki are this shape.

2. **True custom firmware.** Actually defeat the signature checks — get code running on SAMU, or otherwise break the chain of trust — so the console will accept modified startup software permanently. This is the harder goal, rated ~1–3% over months.

## Why signatures are the wall

A **digital signature** is a mathematical seal. Sony signs its software with a private key; the console checks the seal with the matching public key. Anyone can check a seal; only Sony can make one. That is why "we have all the keys on the console" would still not be enough — the signing key is not on the console at all. The only ways through are: a bug in the checking code, or a hardware attack that makes the chip skip the check.

## Where attacker-writable data meets trusted code (the map)

| What reads it | At boot? | Writable by us? | Route |
|---|---|---|---|
| Kernel registry loader | Yes (every boot, incl. Safe Mode) | Yes (registry files on disk) | [Registry](route-registry.md) |
| Kernel UFS/exFAT mount | Yes | Yes (disk images) | [Filesystems](route-filesystems.md) — now closed on 14.00 |
| ShellCore SQLite (app.db) | Yes | Yes (database files) | [SQLite](route-sqlite.md) |
| ShellUI/ShellCore image decoders | Yes (icons at boot) | Yes (icon files) | [Images](route-images.md) |
| Hidden web view (Manx) | Yes | Yes (a disk config file + a page) | [Web view](route-web.md) |
| SAMU request handlers | Yes (module loads) | Partly (the bytes we serve it) | [Secure processor](route-secure-processor.md) |
| EMC HDMI handler | At runtime via the kernel | Via crafted messages | [Boot chip (EMC)](route-emc.md) |
