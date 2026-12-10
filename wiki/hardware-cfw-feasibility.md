# PS4 Pro CFW: hardware feasibility (NOR / EMC / glitch)

*Page written 10 December 2026. Status: **analysis only. No glitching, no flash writes and no hardware modification have been carried out.** It answers one question honestly: what would hardware work (soldering, the boot chip, fault injection) buy toward custom firmware on a PS4 Pro (NVA-001 board, firmware 14.00), and at what cost and odds?*

All odds on this page are the project's own estimates, not measurements. Treat them as "roughly how likely, given everything we know", not as precise figures.

## Two different castles

People say "CFW" for two different goals. They have very different difficulty.

| | Castle 1: auto-jailbreak at boot | Castle 2: true custom firmware |
|---|---|---|
| What it means | The console comes up jailbroken by itself after a full power-off, with no user action and nothing plugged in | The console boots firmware that Sony did not sign, and accepts it every time |
| How it would work | A bug in something that reads **writable data** during normal boot (settings, databases, files on the hard drive) gives userland code execution. The existing kernel exploit then runs and the homebrew enabler loads (the shape of the Vita's Ensō) | Defeat one of the boot-time signature checks in a way that is itself stored in flash and re-used at every boot |
| What it does **not** touch | Any signed code. Every verified file stays stock | — |
| Where the project stands | Several boot-time parser bugs found (see [Routes](routes.md)). No reliable, controllable chain yet | Not achieved. No public method exists for PS4 |

This page is mostly about **Castle 2** and the hardware routes toward it.

## The wall both routes hit: the secure processor's verification

The PS4's APU contains a separate security core, **SAMU** (an AMD secure processor), with its own boot ROM. At every cold boot, roughly:

1. The **syscon** (a small Renesas microcontroller) powers things up and holds some protected records.
2. The **EMC** boot chip in the southbridge verifies its own startup code with chip-internal keys. That startup code then stages the main boot images from the NOR flash.
3. **SAMU's boot ROM** checks the secure loader with an **RSA-2048 signature**, using a public key held in the ROM. The loader's body is also **AES encrypted** with keys only SAMU holds.
4. The secure loader then verifies the secure kernel and the main x86 kernel. Every system module is verified by SAMU when it loads.

The consequences:

- **The key is asymmetric.** Extracting a key could let you *decrypt*, never *sign*. Breaking RSA-2048 is out of reach.
- **For Castle 1**, no system binary can be patched. Every one is verified, so the route must find a bug in a parser of unsigned, writable data.
- **For Castle 2**, the verification itself must be defeated, either by a bug in the verifier code or by a hardware fault. But the verifier code, the SAMU ROM and the secure loader, is **unreadable**: it is encrypted and runs inside SAMU. Finding a bug in code you cannot read is the core problem.

The project's offline and software work has closed off the cheap openings one by one: double-fetch of loaded modules, module rollback, mutated-module fuzzing, unsigned NVS flags, key-slot misuse and others (see [Secure processor](route-secure-processor.md)). What is left is gated almost entirely on obtaining **readable secure code**.

## What NOR soldering does and does not give

The NOR flash holds the boot chain. On the Pro it is a small leadless chip, so a clip won't fit and it needs soldered wires. The community-documented approach is fine wires from the board's NOR test points to a small header, read with a cheap programmer such as a Raspberry Pi Pico or a CH341A.

**It gives:**
- **A real backup and restore.** If an experiment ever leaves the console unbootable through bad flash contents, the known-good image can be written back. This is the safety net several riskier experiments wait on.
- **The freedom to test what the boot chain does with modified flash.** The console's own software can already write flash, so writing isn't new. What is new is being able to recover.
- **A place to clip a logic analyser** to watch which parts of the flash are read at boot, and in what order. The bus runs in quad mode, probably near 100 MHz, so this needs a fast analyser.

**It does not give:**
- **Any way past the signature check.** Modified signed images simply fail to boot.
- **Readable secure code.** What's in the flash is encrypted with keys inside SAMU.
- **Recovery of the syscon's records.** The console's firmware-version and boot-state records live in the syscon, not the NOR. Restoring the NOR does not undo changes there; downgrade practitioners always handle the two as a pair.

## Why code execution on the EMC is only ~1–2% to CFW

The project found a heap overflow in the EMC boot chip's firmware (see [EMC / southbridge](route-emc.md)), and code execution on that chip is plausible. It is not a route to CFW by itself, because three independent things would all have to be true:

1. **A re-sign key:** the key that authenticates the EMC's own startup code must still be readable in the chip's memory after boot. The evidence suggests the boot ROM wipes it.
2. **A persistent EMC image:** with that key, a modified EMC startup image could be written to flash and would run at every cold boot.
3. **A re-read by SAMU:** that persistent EMC code would then have to show SAMU different bytes from the ones it verified, by swapping data between check and use (a "TOCTOU"). The project's traces of SAMU module loading show strictly forward, single reads, which argues **against** this kind of window. The boot-ROM read path itself has not been observed.

Multiply three long shots and the end-to-end estimate is **~1–2%**. The EMC line's real value is as **infrastructure later**: reading secrets out of chip memory, and writing flash once a real secure-loader bug is found elsewhere.

## The glitch route

**Fault injection** briefly disturbs a chip's power, clock or electromagnetic environment at a precise moment, so that it mis-executes one instruction. A classic target is the branch that decides "signature valid?". On a secure processor, the most useful outcome is code execution inside it, which reveals its ROM and keys and makes all the encrypted boot stages readable.

### Prior art

- **No public work has glitched the PS4's APU, SAMU or secure loader.** On PS4 this would be novel research.
  - The only public PS4-silicon glitch outside the syscon (Pikhur, REcon Brussels 2018) hit the southbridge boot path. The same talk reports that APU glitch attempts failed because of heavy on-board decoupling.
  - fail0verflow (2018) used power analysis and glitching on the southbridge and syscon. The community SYSGLITCH tooling glitches the syscon for downgrades.
- **Closest sibling: "Bliss" (Markus Gaasedelen, RE//verse 2026).** It glitched the security-processor boot ROM of the **original Xbox One**, which is also an AMD Jaguar-era APU.
  - **How:** two crowbar glitches on the north-bridge core rail. A crowbar is a transistor that shorts the rail to ground for nanoseconds.
  - **Timing:** taken from power-consumption pulses while the chip reads its fuses.
  - **Board prep:** some decoupling capacitors were removed.
  - **Effort:** about two years of specialist work and millions of tuning runs.
  - **Limit:** later Xbox One models added glitch monitors and resist it.
- **On AMD Zen chips,** "One Glitch to Rule Them All" (2021) and faulTPM (2023) glitched the AMD secure processor by injecting commands on **SVI2**, the serial bus a CPU uses to tell its voltage regulator what voltage it wants. That method needs no capacitor removal.

### What would have to be glitched

Skipping the RSA check alone is not enough. It would let you change the secure loader's small plain-text header, but the body is still encrypted and hash-checked with keys only SAMU holds. Useful outcomes are:
- **Code execution inside SAMU.** This is what Bliss achieved on the Xbox One.
- **A glitched permission check** that makes SAMU's crypto engine decrypt a protected boot image into memory the main CPU can read.

There are two candidate targets:

| Target | Trigger | Attempts | Prize |
|---|---|---|---|
| **SAMU at runtime**, during a module-load or key-permission check fired from our own kernel code | Software-initiated, so the start time is known | Many per minute; a hang costs a reboot | Decrypted secure code, or SAMU code execution. The most automatable target |
| **SAMU boot ROM at cold boot**, during the secure-loader check | A power or flash-bus signature of the boot, as in Bliss | One per boot | ROM code execution, which gives everything. Done blind, with no ROM image to tune against |

### The SVI2 desk check (10 December 2026)

The Pro's APU power controller, read from the iFixit teardown, is an **Infineon (International Rectifier) IR35218** digital multiphase controller.

- **No public datasheet exists for the IR35218.** It does not appear in Infineon's public catalogue and looks like an OEM part.
- **Its documented siblings split by generation:**
  - **IR35201 and IR35204** (2015–16) support **both Intel VR12/12.5 and AMD SVI2**.
  - **IR35210 and IR35215** (VR13 generation) list **Intel-only** modes.
  - In this family, the CPU interface mode and the voltage settings are held in the chip's **on-chip configuration memory (MTP)**, programmed by the board maker. There is no pin strap, so the board alone does not reveal the mode.
- **The board photos settle nothing.** No boardview exists for PS4 boards, and the teardown photos show no labelled SVC/SVD/SVT test points near the controller.
- **Verdict:**
  - The IR35218 is **probably SVI2-capable**. It is an AMD-console part from the same family and era as the dual-mode IR35201/04. Moderate confidence, ~60–70%, by family inference only.
  - Whether **this board runs it in SVI2 mode is unknown**. It leans toward SVI2, ~55–65%: AMD APUs normally request voltages over SVI2, and the syscon's separate management-bus link to the regulator is the kind usually used for telemetry and sequencing alongside it.
  - **Definitive test:** with the console running, put a scope or logic analyser on the controller's serial-VID pins and look for bus traffic. This is a short job for anyone with board access and a scope.
- **Why it matters:** if SVI2 is live, a glitch can be delivered as **non-destructive, microsecond-precise voltage dips** by injecting SVI2 commands, as One Glitch did, with **no capacitor removal**. If not, the route falls back to a crowbar, which on this APU almost certainly needs decoupling removed and is much riskier for the board.

### Manual glitch rig: cost and odds

| Tier | What | Rough cost |
|---|---|---|
| Feasibility | Datasheet and board tracing; a donor board; one power-trace capture with a borrowed scope | ~£0–60 + a ~£25 broken donor console |
| Hobby rig | Pico-based crowbar, Teensy SVI2 injector, 100–200 MHz scope, shunt, soldering kit, 2–3 donors, syscon programmer | ~£500–900 |
| Serious rig | ChipWhisperer-Husky, fast logic analyser, EM-fault probe, FPGA trigger, more donors | ~£2–4k |

- **The binding constraint is hands-on time, not money.** Glitching normally means months of daily bench work: moving wires, removing parts, retrying parameter sets.
- **Odds of readable secure code within ~6 months, done manually without a dedicated hardware specialist: ~2–5%.**
- **With an experienced hardware person over 1–2 years: perhaps 15–30%.** Bliss is the existence proof that this class of attack can work on sibling silicon.
- **Unknown:** whether late PS4 Pro revisions carry on-die glitch monitors.

## An automated, LLM-supervised glitch rig

A glitch campaign is a loop: set timing and width, arm a trigger, fire, check what happened, log it, repeat. That loop is **fully scriptable**. ChipWhisperer has a Python API built for sweeps, and the open-source Pico Glitcher library (findus) has a sweep tool with a results database. People already run unattended overnight sweeps, and even move EM probes with a 3D-printer gantry. So the iteration can run from a computer on the same network as the console.

**Architecture:**
- **Rig host.** A small computer (e.g. a Raspberry Pi) sits beside the console. It drives:
  - the glitcher (a ChipWhisperer-Husky or Pico Glitcher, an external crowbar transistor, and an SVI2 injector if SVI2 is confirmed);
  - feedback capture: serial console, HDMI capture, a flash-bus activity monitor, and a power trace;
  - recovery: a local-control smart plug, a power-button optocoupler, a bus-switched flash programmer, and a syscon programmer.
- **A deterministic script runs the fast inner loop.** An LLM acts as **supervisor**: it reads the logs, flags anomalies and proposes the next parameter window. Hard limits live in hardware and firmware, where the supervisor cannot change them.
- **Success detection is strongest on the runtime-SAMU target.** Our own code starts each attempt and reports the result over the network, and a win is self-evident: decrypted code comes back.

**What automation does not remove: the skilled physical build.**
- **The build:** taps on the right power rail, decoupling removal, SVI2 taps, a sense resistor, and the flash, syscon, serial and power-button connections.
- **It is custom work on an undocumented board, so expect 2–4 technician sessions, not one.** That still changes the picture for someone without a bench: a few paid sessions with a local technician are achievable where months of daily bench work are not.

**A practical blocker:** after any hang, the console must be power-cycled and re-jailbroken. On current firmware that needs a controller to drive the browser exploit. An unattended runtime campaign therefore also needs **scripted controller input**.

**Safety, which must be designed in before any unattended run:**
- A crowbar transistor stuck on across a high-current rail is a **fire risk**. Required: a **hardware pulse limiter** so software can't hold it on, a **thermal cut-off**, and a **heartbeat watchdog relay** on mains that fails safe if the host dies. A smart plug alone is not enough.
- SVI2 injection must be **firmware-clamped** to undervolting only.
- Glitching and frequent power cycles wear flash.
- **Donor boards only.** Never the owner's main console.

**Cost and odds:**
- About **£650–1,600** on a Pico-Glitcher basis, or **£1,100–2,100** with a ChipWhisperer-Husky, including donors and build sessions.
- Estimated odds of readable secure code in ~6 months rise only modestly, to **~4–8%**. Automation removes tedium, not the hard parts: a blind target, the decoupling, finding a trigger, and possible glitch monitors.

## Bottom line

- **True CFW on the PS4 Pro is not achieved and has no public method.** Every route converges on one missing ingredient: **readable secure-boot code.**
- **NOR soldering** is worth doing as a recovery safety net. It is not a bypass.
- **EMC code execution** is ~1–2% to CFW and is valuable mainly as later infrastructure.
- **Glitching SAMU** is the only route that could produce readable secure code directly. It would be novel on PS4, has a strong sibling precedent, and costs from a few hundred pounds. Its honest odds are low single digits over months, improved modestly by automation.
- **Cheapest next step:** confirm whether the APU regulator is driven over SVI2 by probing its VID pins on a running board. That single measurement decides whether a glitch build can avoid removing capacitors.

## Sources (public)

- Markus Gaasedelen, "Bliss" (RE//verse 2026): [Keysight write-up](https://www.keysight.com/blogs/en/tech/nwvs/2026/05/27/security-highlight-breaking-the-unhackable-xbox-one), [Semiengineering](https://semiengineering.com/breaking-the-unhackable-xbox-one/)
- Pikhur, "Mess with the best, die like the rest (mode)", [REcon Brussels 2018 slides](https://www.recon.cx/2018/brussels/resources/slides/RECON-BRX-2018-Mess-with-the-best-die-like-the-rest_(mode).pdf)
- fail0verflow, [PS4 Aux Hax series](https://fail0verflow.com/blog/2018/ps4-aeolia/) (2018)
- Buhren et al., [One Glitch to Rule Them All](https://arxiv.org/abs/2108.04575) (2021), [code](https://github.com/PSPReverse/amd-sp-glitch); [faulTPM](https://arxiv.org/pdf/2304.14717) (2023)
- tihmstar, [39C3 talk on the PS5-derived AMD PSP](https://app.media.ccc.de/v/39c3-opening-pamdora-s-box-and-unleashing-a-thousand-paths-on-the-journey-to-play-beatsaber-custom-songs) (2025)
- [SYSGLITCH](https://github.com/VV1LD/SYSGLITCH) (syscon glitch)
- [iFixit PS4 Pro teardown](https://www.ifixit.com/Teardown/PlayStation+4+Pro+Teardown/72946) (component identification)
- Infineon datasheets: [IR35215](https://www.infineon.com/dgdl/Infineon-IR35215MTRPBF-DataSheet-v01_00-EN.pdf?fileId=5546d4626cb27db2016d175c99a8448b), [IR35210](https://www.infineon.com/assets/row/public/documents/24/49/infineon-ir35210mtrpbf-datasheet-en.pdf), [IR35204](https://www.infineon.com/cms/en/product/power/dc-dc-converters/digital-multiphase-controllers/ir35204mtrpbf/), [IR35201](https://datasheetspdf.com/datasheet/IR35201.html)
- ChipWhisperer [fault labs](https://rtfm.newae.com/tutorials/CWLITEXMEGA/SOLN_Fault%202_2%20-%20Voltage%20Glitching%20to%20Bypass%20Password); [findus / Pico Glitcher](https://github.com/MKesenheimer/fault-injection-library)
- ConsoleMods wiki, [PS4 Firmware Revert](https://consolemods.org/wiki/PS4:Firmware_Revert) (NOR wiring and community recovery practice)
