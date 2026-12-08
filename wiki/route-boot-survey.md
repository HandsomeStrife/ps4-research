# What a cold boot reads: the boot-read survey

*Page written 6 December 2026. Status: **the survey is done and the map is in hand; it produced leads, not a finding.** Two runs on 6 December: the first came back almost empty because of a bug in our tool, the second worked. Everything here comes from reading file timestamps and a kernel-log recording — nothing on the console was changed.*

## The idea, in plain words

The hard drive remembers when each file was last **read**. So if we power the console on from cold, wait for the home screen, and *then* have a read-only tool list every file whose "last read" time falls inside the boot window, we get a time-ordered shopping list of everything boot touched on its own. Any file on that list that **we can write to** (over FTP, or from the browser's sandbox) is a place where a bug in the reader could be fed crafted data — the shape of win described in [How the PS4 boots](how-ps4-boots.md).

The tool is `boot-read-map` (see [Tools](tools.md)). It only looks at file *details* (timestamps, sizes) — it never opens a file's contents — and its only write is its own one log file under `/data`. Each run needs one cold boot with the owner at the console, and a boundary time he supplies: the moment he opened the browser, so "pure boot" can be separated from "the owner touched something".

## Run 1 — clean and safe, but nearly empty (a tool bug, not a console fact)

**Status: closed as a measurement; no finding.**

the owner power-cycled and opened the browser at 13:23 UTC; the tool ran at 13:24. It listed only the six top-level folders it was told to scan and looked inside **none** of them. The tool works out how the kernel packs a directory listing by examining the first folder's data, and on the 14.00 console that check rejected the data; because the answer is shared across the whole run, that one failure made it skip every folder. Worse, the log's headline still said "COMPLETE" — a second bug (the tool only flipped to "incomplete" for two of its four stop conditions, and the one that fired was not one of them). The body of the log gave the game away.

What *was* useful: the console's clock is accurate, and the timeline (power-on ≈ 13:22, browser 13:23, survey 13:24) was coherent, so later timestamps can be trusted. The cost was one wasted cold boot — not a safety issue. Notes: `notes/boot-read-map-run-1.md`.

## Run 2 — it worked: 16,751 files and folders mapped

**Status: done; the map is the deliverable.**

After the tool was fixed (the real packing of a 14.00 directory listing was read from the kernel rather than guessed, the "complete" headline was corrected, and the fix was independently reviewed) it ran once more on a clean cold boot, with the owner opening the browser at 14:51 UTC. It walked **16,751 entries (3,178 folders, 13,573 files)** in about 26 seconds, hit no limit of any kind, and this time the "COMPLETE" headline was true. The console was never written to apart from the one log file. Notes: `notes/boot-read-map-run-2.md`.

What boot read from the writable drive *before* the owner opened the browser (timings are approximate to tens of seconds, because the drive records read-times a little lazily; the ordering is reliable):

| About when | What | Who can write it | What we concluded |
|---|---|---|---|
| +15–18 s | The **system registry** files (`system.dat`, `system.idx`, `system.rec`, `system.nvs`, `system2.dat`) | privileged only — not an ordinary app | Corroborates that the registry loader runs at every cold boot ([Registry](route-registry.md)) |
| +18 s | The **user registry** file, `system.eap` | the user partition — writable over FTP | **Looked like a lead; the same day's kernel analysis showed it is not the cold-boot path.** See below and [Registry](route-registry.md) |
| +31–32 s | The browser's **secure SQLite databases** for the active user: the cookie jar and the HTTP cache index (seen via their `-wal`/`-shm` side-files being touched) | writable from the browser's side and over FTP | **Settled: boot really opens them** — before anyone touches the console. See [Web view](route-web.md) |
| +80 s | `/user/temp/_temp.dat` and some scratch folders | writable | Low interest |

The kernel-log recording taken alongside confirms it: the hidden secure web processes and the boot web view come up in exactly this window.

### A correction that matters: "system.eap is the Candidate A path" was wrong

The run-2 write-up's first lead said the user registry (`system.eap`) is read by the same cold-boot loader as the registry bug "Candidate A". The manager corrected that at ~15:25 UTC after a separate kernel analysis: the **cold-boot registry loader reads only three files** (`nvs`, `dat`, `idx`); the user registry is a separate file handled by a separate piece of code, and Candidate A's overflow function never touches it. The +18 s read is real but comes from something later than the kernel's boot loader. The survey's second lead — the browser's SQLite databases — stands, at roughly **2–4%**.

This is a good example of why the project cross-checks: a "this file is read at boot" observation tells you a file was *opened*, not *which code parsed it* or whether that code is the buggy one.

## What this survey did *not* settle

- Exactly *which* code opened `system.eap` at +18 s (it is not the kernel boot loader — that is proven — but the precise reader was not pinned).
- Whether the compressed-file flag on files matters: this tool does not record that flag, so that question is still unmeasured. (OC's separate earlier file-listing run was marked **invalid / inconclusive**, not a negative result — it had the same listing-layout bug — so it should not be cited either way.)
- A minor deferred tool fix: a path longer than 1,024 bytes would be skipped without marking the run incomplete. It did not occur in run 2 (zero paths skipped).

## One run per boot — and no re-run needed

Reading a file's contents or touching it would change its "last read" time, and a second walk on the same boot would perturb the very thing being measured, so the rule is **one send per cold boot**. With the map in hand, the follow-up work is offline analysis; a future run would only be wanted to confirm a specific planted file, which would need its own review and the owner's go.

## 7 December follow-ups

- The survey's two leads were pushed further: the **secure web databases** now have five confirmed crashing bugs and a live process map (see [Web view](route-web.md)); the **fsck** question was answered by a read-only file comparison (see [Filesystems](route-filesystems.md)).
- A reminder from the failed kernel-log reads: a **boot-window** observation is hard on a GoldHEN console, because anything we can run only starts after the first ~26 seconds. That limits what any "what happens during boot" question can be answered from here.

## Key notes in the repository

- `notes/boot-read-map-run-1.md`, `notes/boot-read-map-run-2.md` — the two runs (run 2 ends with the manager's correction).
- `notes/boot-read-map-plan.md`, `notes/boot-read-map-review-1.md`, `notes/boot-read-map-review-2.md` — the plan and the reviews.
- `notes/registry-eap-1400.md`, `notes/secure-webdb-boot-1400.md` — the two leads it produced, analysed offline.
- `dumps/boot-read-map/` — the logs and analyses (file names and timestamps only; no Sony code).
