# Glossary

*Page written 5 December 2026, 7 December additions. Plain-words definitions of the terms used across the wiki. Alphabetical.*

**APU** — the PS4's main chip, holding the CPU cores that run the system, games and GoldHEN. It also contains the walled-off secure processor (SAMU).

**ASLR (Address Space Layout Randomisation)** — a defence that puts programs at random memory addresses each boot, so an attacker cannot predict where anything is. On the PS4 it is strong and per-module (every module moves independently), which is why an **information leak** is so valuable.

**BD-J** — Blu-ray Java: small Java programs a Blu-ray disc can carry. The public PS4 jailbreak disc uses this. It does not auto-start at boot.

**Boot chain / chain of trust** — the relay of startup programs, each checking the next one's signature before handing over. See [How the PS4 boots](how-ps4-boots.md).

**Brick** — to render the console permanently unable to turn on. The main risk the safety rules guard against; mostly tied to NOR flash writes.

**Candidate A** — the project's nickname for the confirmed kernel registry heap overflow that fires at every cold boot. See [Registry](route-registry.md).

**CCP** — the crypto engine inside the secure processor (SAMU), with many key slots. The "crypto sweep" probes it.

**CE-36329-3** — the PS4's "improper shutdown" error notice shown on the next boot after the console was powered off by force (for example by holding the power button). It showed once after the 7 December service stall and the console then recovered on its own.

**Cold boot** — a full start from power-off (as opposed to waking from rest mode). The project wants persistence across cold boots.

**CUH-7016B** — the exact model of the owner's PS4 Pro.

**Custom firmware (CFW)** — modified console startup software that the console accepts permanently, with the lock removed. The project's harder goal; needs the signature chain broken.

**Double-fetch / TOCTOU** — a timing bug where a program reads a value twice with a chance for an attacker to change it in between. Looked for in SAMU's loader; **none exists** there.

**EAP** — a secondary processor in the southbridge. Compromisable only in rest mode, so no use for cold-boot persistence.

**EMC (Embedded Controller)** — the "boot chip": a small ARM processor that runs early and is the only chip that writes to NOR flash. Has a confirmed bug. See [Boot chip (EMC)](route-emc.md).

**exFAT** — a filesystem used on USB sticks and some internal partitions. Had a boot-time overflow (pOOBs4), now fixed on 14.00.

**Firmware** — the console's built-in software. This console runs **14.00** (moved up from **9.00** on 4 December).

**fsck** — a disk-repair program run at boot on a dirty filesystem. A FreeBSD port of it on the PS4 has unpatched bugs (open route).

**Fuzzing** — automated bug-hunting: feed a program huge numbers of malformed inputs and watch for crashes.

**GoldHEN** — the jailbreak already on the console. Unlocks it to run unapproved software, but does not survive a power-off — which is the whole problem the project addresses.

**Heap** — the pool of memory a program allocates from while running. A **heap overflow** writes past the end of an allocated block into neighbouring memory.

**Heap grooming** — arranging memory so a useful object sits right after the block you can overflow, so the overflow corrupts something you can exploit. Not yet solved for Candidate A.

**ICC** — the internal messaging channel between the main CPU and the EMC/southbridge.

**Information leak (info leak)** — a bug that reveals a memory address or secret, defeating ASLR. The SQLite F1 leak is one; pairing a leak with a write bug is a key unsolved step.

**IPL (Initial Program Loader)** — a chip's own earliest startup code (the EMC has one).

**Kernel** — the core of the operating system; on the PS4, based on FreeBSD 9.0. A kernel bug reachable at boot is the prize.

**kexec** — running a function at kernel (ring-0) level via a GoldHEN syscall. A bug in the project's own kexec usage caused 14.00 hangs until it was fixed.

**libScePsm** — a system library that decodes pictures (including the JPEG-1 bug) and renders fonts.

**Manx** — the nickname for the old WebKit browser engine (version 601.2) in the hidden boot-time web view. Still carries a public bug. See [Web view](route-web.md).

**NOR flash** — a small on-board memory chip holding part of the startup software and the firmware version record. Backed up twice; software cannot restore it, hence the hardware programmer plan.

**NVS** — a small non-volatile settings store. Checked; no parser bug.

**Over-read** — a bug where a program reads memory past the end of a buffer. Usually a crash (or a leak), not a way to take over; the five SQLite bugs found on 7 December are all over-reads. Contrast an *over-write*, which is what an exploit needs.

**Payload** — a program sent to run on the console. Most are "built for review, never sent"; only the lead sends.

**PFS** — Sony's own encrypted filesystem, used for themes and packages. Its compressed-read bug is real but lands in dead memory and sits behind a signature gate.

**PSN (PlayStation Network)** — Sony's online service. The console is kept off it throughout.

**PUP** — a PlayStation Update Package: a firmware file. The project keeps the 14.00 update and reinstall PUPs; never uses 14.04 or 9.00.

**Registry** — the PS4's settings database (`system.dat`/`system.idx` etc.), read at every boot. Home of Candidate A.

**Rest mode** — a low-power sleep. Keeps the jailbreak loaded, but is not a true power-off, so it does not meet the project's goal.

**Ring-0** — kernel privilege level. "Ring-0 runs" means payloads running kernel code.

**RSA-2048** — the signature scheme SAMU uses to verify the secure loader. The private key needed to forge a signature is at Sony, not on the console.

**SAMU (Secure Asset Management Unit)** — the walled-off secure processor that holds the keys and checks signatures. The main CPU cannot read inside it. See [Secure processor](route-secure-processor.md).

**Self-starting jailbreak** — the easier goal: get our code running at boot through a parser bug, then fire the existing kernel exploit. Breaks no signature.

**ShellCore / ShellUI** — the home-screen brain (background) and the visible home screen. They read databases and decode icons at boot.

**Signature** — a mathematical seal proving software came from Sony. Anyone can check it; only Sony can make one. The wall the project must get around.

**SQLite** — a small database engine; ShellCore uses an old version with memory bugs (F1–F8). See [SQLite](route-sqlite.md).

**Southbridge** — the chip containing the EMC and EAP.

**Superblock** — the small header block of a filesystem that records its size, free space and whether it was shut down cleanly. A filesystem keeps spare "backup" copies; the disk checker rewrites them when it finishes, which is how the project learned on 7 December that the checker has not been running.

**Syscon** — the tiny power-management chip; left alone (hardware-attack territory, no disk input).

**UFS / FFS** — the FreeBSD Unix filesystem, mounted at boot. Had the "Celsius" overflow, now fixed on 14.00.

**uid** — a process's "user id": 0 is root (full privileges), anything else is a restricted user. The hidden browser's web process runs as uid 1 (sandboxed); the UI process beside it runs as root.

**Userland** — programs running outside the kernel (like ShellCore). "Userland code execution" means running our code as one of them, a stepping stone to the kernel exploit.

**W^X ("write XOR execute")** — a defence where memory is either writable or executable, never both, so an attacker cannot simply write code and run it. The hidden browser's processes enforce it strictly at idle (7 December snapshot).

**WSON-8** — the package type of the NOR flash chip: eight pads, no legs, so it needs soldering (a clip will not work) to attach a programmer.
