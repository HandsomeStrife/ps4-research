# Routes — overview

*Page written 5 December 2026, updated 7 December. Every attack route the project has tried, with its current status. Each route has its own page with the detail. "Odds" are the researchers' own judgement calls from the notes, not measurements.*

A **route** is one way in: a particular piece of trusted code, fed particular attacker-controlled data, with the hope of taking over. The project has tried many. Most are now **closed** (assessed and dropped). A handful stay **open**. That is normal and useful: each closed route narrows the search.

## The status words

- **Open** — still live; being worked on or worth more work.
- **Confirmed** — the underlying bug or fact is real and independently checked (but "confirmed bug" is not the same as "working exploit").
- **Closed** — assessed and dropped, usually because the odds are very low or a dead end was reached.
- **Fixed on 14.00** — the bug was real on 9.00 but Sony's 14.00 firmware patched it, so it is no longer usable on this console.

## The routes at a glance

| Route | What it is | Status | Odds (from notes) | Page |
|---|---|---|---|---|
| Registry "Candidate A" | Kernel registry-loader heap overflow, every cold boot | **Open, confirmed** | a few % (control unsolved) | [Registry](route-registry.md) |
| User registry `system.eap` | A user-writable registry file read at boot — looked like a way to feed Candidate A | **Closed** (as a kernel route) | ~0% better than Candidate A | [Registry](route-registry.md) |
| SQLite (app.db) | Memory bugs in ShellCore's old SQLite engine | **Open** | low; write unproven | [SQLite](route-sqlite.md) |
| UFS "Celsius" | Kernel filesystem-mount overflow | **Fixed on 14.00** | was a lead; now dead | [Filesystems](route-filesystems.md) |
| exFAT / USB stick | Up-case-table overflow at USB/partition mount | **Fixed on 14.00** | was 5–10%; now dead | [Filesystems](route-filesystems.md) |
| RNPS fsck | Bugs in the boot-time disk checker (F8 added 6 Dec: crash-grade). 7 Dec: the checker is **skipped** on normal and hard-reboot boots, so the route needs a planted "dirty" image | **Open** | 3–5% (unchanged) | [Filesystems](route-filesystems.md) |
| PFS compressed-read | Kernel overflow in theme/image decompression | **Closed** | real but lands in dead memory | [Filesystems](route-filesystems.md) |
| JPEG-1 | Picture-decoder overflow in the home screen | **Open, confirmed** | best-understood; stalled | [Images](route-images.md) |
| Thumbnail library | Overflow in a 14.00 thumbnail decoder | **Closed (parked)** | 5–10% but not boot-reachable | [Images](route-images.md) |
| FreeType fonts | Boot-time font rendering | **Open (untested)** | hard to feed input | [Images](route-images.md) |
| Manx WebKit boot view | Old browser engine loaded at boot | **Open** | 3–12% end to end | [Web view](route-web.md) |
| urlconfig / NP1 | Re-signing a network-config cache to redirect the view | **Open** | 2–8% | [Web view](route-web.md) |
| Web-cache forge | Planting pages in the offline web cache | **Open** | 15–35% a boot page exists | [Web view](route-web.md) |
| Secure web pair (cookie jar / cache) | A second, hidden web-browser pair that opens an old database at every boot. 7 Dec: five crashing bugs confirmed first-hand (all over-reads); the process is sandboxed and always running | **Open** | cookie/cache DBs ~2–4% (unchanged; crash confirmed, write not found); cached-app-as-boot-page ~1–3% | [Web view](route-web.md) |
| Disc / BD-J | A burned disc as a boot trigger | **Closed** | dropped by the owner | [Disc](route-disc.md) |
| Secure processor (SAMU) | Bugs in the chip that checks signatures (rest-mode observer failed 6 Dec; 7 Dec: ~290 byte-flip jobs, a header-size series and five over-long-answer probes all refused; disc launch recorded) | **Open** | ~1–3% for true CFW over months (unchanged) | [Secure processor](route-secure-processor.md) |
| — authmgr / "Option M" | Asking SAMU to load a genuine module directly. 7 Dec: the 32-bit-format variant analysed offline — crash or no-op, **not a usable probe** | **Open (refused so far)** | not closed; variants remain | [Secure processor](route-secure-processor.md) |
| — module rollback | Serving an older signed module | **Open** | 10–20% before it was paused | [Secure processor](route-secure-processor.md) |
| — crypto-engine sweep | Probing SAMU's key slots | **Open** | 5–8% a readable key | [Secure processor](route-secure-processor.md) |
| EMC HDMI overflow | Heap overflow in the boot chip (7 Dec: emulator fuzzing kept turning up only known variants) | **Open (confirmed, not fired)** | 45–60% to chip code-exec | [Boot chip (EMC)](route-emc.md) |
| NOR round-trip write | A single safe test write to flash (design pending; 7 Dec: the *read* check used by the fuzzer was redesigned and validated) | **Open (design pending)** | n/a (infrastructure) | [Boot chip (EMC)](route-emc.md) |
| param.sfo | A settings file parsed at boot | **Closed** | ~1% | [Other closed](route-other-closed.md) |
| Themes | Home-screen theme packages | **Closed (confirmed)** | signed, no gap | [Other closed](route-other-closed.md) |
| LAN services | Network services at boot | **Closed** | no external device allowed | [Other closed](route-other-closed.md) |
| Southbridge / EAP | A secondary processor | **Closed** | rest-mode only, ~1% | [Other closed](route-other-closed.md) |
| NVS / `/dev/spk` | Settings store and a device | **Closed** | no parser bug | [Other closed](route-other-closed.md) |
| XML (expat) | Disc metadata parser | **Closed / fixed** | no writable input; upgraded on 14.00 | [Other closed](route-other-closed.md) |
| JSON / small .dat | Various small parsers | **Closed** | no write bug found | [Other closed](route-other-closed.md) |

**Retired as a method on 7 December:** reading the kernel's message log to answer the fsck question (see [Filesystems](route-filesystems.md)) — not a route, but a way to learn about one; it cannot work on a GoldHEN console because the log's early-boot lines are gone before a payload can load.

The 6 December cold-boot survey that fed several of these rows has its own page: [What a cold boot reads](route-boot-survey.md).

## The two families

The routes split into the **two shapes of a win** from [How the PS4 boots](how-ps4-boots.md):

- **Self-starting jailbreak** (sneak in through a boot-time parser bug): registry, SQLite, filesystems, images, web view, disc. These do not break any signature; they just need our code running at boot.
- **True custom firmware** (break the chain of trust): secure processor, EMC boot chip, NOR round-trip, rollback. These aim at the signature wall itself and are the longer shots.

## What the update to 14.00 cost us

The move from 9.00 to 14.00 on 4 December **killed the two cleanest disk-to-kernel routes** — UFS "Celsius" and exFAT/USB — because Sony had patched both. It **kept** the messier ones (registry, SQLite, fsck) and the secure-processor and EMC work (those bugs are byte-for-byte unchanged on 14.00). The reason for updating anyway was the Manx web-view route, which needs 14.00's browser. See the [Timeline](timeline.md).
