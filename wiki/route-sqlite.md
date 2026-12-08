# Route: SQLite in the home screen (app.db)

*Page written 5 December 2026. Status: **open**, but the best write bug is unproven. A userland (not kernel) route: it would give code running as the home screen, which could then fire the kernel exploit.*

## What it is, in plain words

**SQLite** is a small database engine used inside countless programs to store structured data in a single file. The PS4's home-screen brain, **ShellCore**, uses SQLite to read several databases at boot — most importantly **`app.db`**, the list of installed apps. Those database files live on the disk and can be edited, so they are **attacker-writable data read by trusted code at boot** — exactly the shape we look for.

The version ShellCore uses is **SQLite 3.7.12.1**, from 2012 — old. Fuzzing (feeding it huge numbers of deliberately malformed database files to see what breaks) found several memory bugs, labelled **F1 to F8**.

## What we did

1. **Surveyed and fuzzed** the exact SQLite version ShellCore uses, reproducing F1–F8 against the upstream 3.7.12.1 source (`notes/sqlite-shellcore.md`). Because the engine is identical, bugs found in the open-source version are real in ShellCore.
2. **Mapped the lifecycle** — when ShellCore opens, closes and recovers `app.db` at boot, and how it handles a corrupted database (`notes/sqlite-shellcore-lifecycle.md`, `notes/appdb-ipc.md`).
3. **Demonstrated an information leak (F1)** — a crafted `app.db` that leaks memory contents back through a channel (`notes/sqlite-leak-channel.md`). An info leak is valuable because it could defeat the address randomisation that blocks other routes.
4. **Chased the write bugs (F3, F8).** F3 is a "fake page pointer" bug that might let us write to a chosen place; F8 is a small (≤3-byte) out-of-bounds write tied to a database setting. Both were studied hard against a model of Sony's exact memory allocator, with real heap captures from the console (`notes/sqlite-f3-steering.md`, `notes/sqlite-f3-vs-capture.md`, `notes/sqlite-mspace-and-others.md`).
5. **Captured the live heap** — a read-only ring-0 tool grabbed ShellCore's SQLite memory area from the console (24 MB, about 0.9 MB in use) to check the model against reality (`dumps/sqlheap/`).
6. **Re-checked on 14.00** (5 December): the SQLite engine is **byte-for-byte identical** to 9.00 (same version string, same source id), and Sony added **no new bounds check** anywhere in ShellCore's database parsers. So the whole F1–F8 picture carries over unchanged.

## What we found

- **The crashes are easy; control is hard.** A crafted `app.db` can crash ShellCore at boot (F1–F8), but crashing is not the same as taking over.
- **The two write candidates (F3, F8) are unproven.** Neither has been shown to give a controlled write that we can turn into code execution. The obstacles are: a separate memory area with its own randomisation, no output channel to see what happened, and the difficulty of steering the allocator precisely.
- **There is a known general technique we have not fully tried: "Query-Oriented Programming" (QOP)** — a published method (Check Point, 2019) for getting code execution out of SQLite when the victim runs attacker-influenced queries against a malicious database using views and triggers. The prior-art note flags this as the obvious unexplored angle, *if* ShellCore's queries at boot go through views and trust the database's own schema table. This has not been checked. See [What we missed / gaps](gaps.md).

## 7 December: the hidden browser's engine is a close cousin — and now crashes first-hand

The home screen's engine (3.7.12.1) is not the only old SQLite on the console. The hidden "secure web" browser pair carries **3.7.14** and opens two writable databases at boot. Overnight fuzzing of that exact build found five distinct crashing bugs, all over-reads, with the nearest write lead in the page-rebalancing code — the same neighbourhood as the F3/F8 write candidates above. It confirms the family's bugs are real on the second engine, **without adding a write**. Details and odds (~2–4%) live on [Web view](route-web.md); the first-hand result is in [Findings](findings.md). The home-screen `app.db` route's own odds do not change.

## Recovery cost

Low. A broken `app.db` is cheap to recover — the database can be rebuilt (Safe Mode option 5, "Rebuild Database"), which clears exactly this kind of corruption without losing data. That makes SQLite a relatively **safe** route to experiment with compared to the registry.

## Honest odds

Low for code execution, as the notes put it: the crashes are real and the engine is a genuine old SQLite, but no write primitive has been proven and the address-randomisation problem bites here too. It is kept open mainly because (a) F3/F8 are not yet ruled out, (b) the F1 leak is genuinely useful if paired with another bug, and (c) QOP is unexamined.

## There are ~49 other databases

ShellCore and various background programs open around **49 other SQLite databases** at or near boot (entitlement, notifications, messages, and so on). They use the same vulnerable engine but different schemas and are reached at different moments. Most are uncatalogued; `entitlement.db` specifically has not been examined. This is a sizeable unexplored surface (`notes/sqlite-db-inventory.md`, `notes/sqlite-other-dbs.md`).

**Re-checked 6 December (odds ~2–3%, folded into the F3/F8 picture):** the engine is still byte-for-byte the same on 14.00 with no new guard anywhere, so every F1–F8 bug still applies to every one of these databases. Of them, only `notification.db` is handled by a process that survives a crash (the home-screen UI restarts it rather than the whole system powering off) — and it carries only the same weak, unproven write as F8. No database beats `app.db`/`notification.db` as a target; it stays the same unsolved "crash, not control" ceiling. See `notes/boot-parsers-1400.md`.

## Prior art

None found for PS4 SQLite exploitation — only editing guides and a generic note that SQLite is used. The F1–F8 crashes appear to be new ground (`notes/prior-art.md`).

## Key notes in the repository

- `notes/sqlite-shellcore.md`, `notes/sqlite-root-cause.md` — the bugs and their root causes.
- `notes/sqlite-f3-steering.md`, `notes/sqlite-f3-vs-capture.md` — the F3 write-bug work.
- `notes/sqlite-leak-channel.md` — the F1 info leak.
- `notes/sqlite-mspace-and-others.md` — the allocator model and F8.
- `notes/boot-parsers-1400.md` — the 6 December re-check of F8 and the other ~49 databases against eight other boot-time parsers.
- `tools/sqlite-f3/` … `tools/sqlite-f3d/`, `tools/sqlite-fuzz/`, `tools/sqlheap-observe/` — the tools.
