# Route: the hidden web view at boot ("Manx")

*Page written 5 December 2026, updated 6 December (a second, hidden web pair identified and assessed; later the same day, confirmed opened at boot and re-assessed) and 7 December (crashes confirmed first-hand; the process mapped live). Status: **open — the best self-start lead on 14.00** (3–12% end to end, weeks of work). This route is the main reason the owner moved the console to firmware 14.00.*

## What it is, in plain words

At every boot, the PS4 quietly starts a small, invisible **web view** — a browser window used internally by the system (for things like the start-up screen and network sign-in pages). That view runs an **old WebKit browser engine** nicknamed **"Manx"** (version 601.2). "Old" is the key word: it still contains a browser bug, **CVE-2018-4441**, that is public knowledge and was used in a well-known PS4 6.20 exploit.

The plan:
1. Get the boot-time web view to load **a page of ours** instead of Sony's.
2. Use the public WebKit bug (CVE-2018-4441) to get code running inside that web view's process.
3. That process has the browser's sandbox, which is exactly where the **public 14.00 kernel exploit** already works.
4. From there, load GoldHEN — automatically, at every boot, from a file on the console's own disk, **with no new bug needing to be found**.

That last point is what makes this attractive: it chains together exploits that already exist publicly, rather than needing us to invent a new one.

## How we would redirect the view to our page

The web view decides what to load partly from a **network-configuration cache** on the disk (`urlconfig`). That file can be edited and **re-signed**, so it can be made to point the view at a page of ours — ideally a file on the console's own disk, so no server is needed at boot. This is the **NP1 / urlconfig** sub-route. There is also a **web-cache forge** sub-route: planting pages directly into the browser's offline cache.

## What we did

- **Confirmed the engine and its bug.** The boot view's WebKit is confirmed to be the old Manx 601.2 and to still carry CVE-2018-4441 on 14.00 (`notes/secure-engine-1400.md`, odds 3–12%).
- **Built a test rig.** `tools/manx-rig/` is a page server that serves our test pages to the boot view and logs what comes back; `tools/manx-exploit/` holds staged test pages **S1–S5** that port the public exploit step by step, each stopping at its first failed check. These were independently reviewed as GO to run in order (`notes/manx-exploit-review-1.md`, `notes/manx-probe-review.md`).
- **Worked out the exploit glue** — which code gadgets are needed, and how to re-point the kernel-stage glue from the browser's WebKit module to this engine's (`notes/manx-exploit-glue.md`, `notes/manx-exploit-plan.md`).
- **Studied the redirect routes.** The urlconfig cache can be re-signed; the hand-off from the boot view to a full browser is blocked by a navigation policy, which lowered one variant's odds (`notes/np1-1400.md`, `notes/np1-1400-part2.md`, `notes/np1-1400-review.md`). The web-cache forge was built with marker pages to find which page the boot view actually loads (`notes/web-forge.md`, `notes/web-forge-2.md`, `notes/web-tracer.md`).
- **Mirrored the public browser jailbreak host** on the LAN server (`tools/host-webkitty/`, `notes/host-webkitty.md`) — this is also how GoldHEN is loaded on 14.00 now (see [Safety & recovery](safety.md)).

## The odds, broken down

The morning brief of 5 December gives a stage-by-stage estimate for the full chain:

| Stage | What it is | Odds |
|---|---|---|
| S1 | Our page loads and reports engine features | 80% |
| S2 | First memory read/write primitives | 50% |
| S3 | Full read/write inside the web process | 55% |
| S4 | Native-call capability | 90% |
| Glue | Re-point the kernel-stage glue to Manx | 45% |
| Kernel stage | Public 14.00 kernel exploit from this process | 70% |
| Boot page | A page of ours actually loads at boot from disk | 30–50% |

Multiplied through, that is roughly **2–3% end to end** by the detailed plan, or **3–12%** by the looser top-level estimate; **five to eleven weeks** of work. The two figures reflect optimism vs. a stage-by-stage product — the wiki repeats both rather than pick one.

## How it would be developed (the safe way)

Crucially, this can be developed with an **interactive loop** that does not need a reboot per test: the rig serves pages to the running boot view and reads reports back, so most of the work happens without touching the risky boot-time trigger. Only once the chain works is the one-shot counter inverted and the page moved to boot time. The first rig session just asks: *does a page of ours load in the boot view at all, and what does the engine report?*

## A dependency on the owner's "no external device" rule

If the page can be a **file on the console's own disk**, the route needs no server at boot and respects the owner's rule. If it turns out only an HTTP page served from the LAN server works, then the route needs the server at boot — which is an external device and therefore the owner's decision. The first test decides which.

## A second, hidden web-browser pair — the "secure web" route (open, 6 December)

This is a **different** web-browser route from Manx above, found while ranking boot-time file parsers on 6 December. At every cold boot, right after sign-in, the home screen quietly starts a **second** pair of hidden browser processes (nicknamed here the "secure web pair") — separate from the boot-time Manx view — to show things like the online Store. This pair opens an **old (2012) database engine, SQLite 3.7.14**, on a cookie file, every single boot, with no user action needed. Unlike the version the home screen itself uses, this copy has two extra features compiled in (full-text search and a spatial-index feature) that are exactly where a family of public SQLite database-file attacks ("Magellan") live.

**Two separate ideas under this one route, which have pulled apart on closer reading:**

1. **The cookie file itself (odds ~2–4%).** Opening it every boot runs the old database engine's table-reading code on file content you can edit over FTP — confirmed reachable, confirmed every boot, confirmed survivable (a crash here only restarts that browser, never the console). But the one specific trick the public attacks actually rely on is **not present** in this particular copy of the engine, and there is still no way to read an address back out — so it is a real, fresh, every-boot reader, but not yet a path to control.
2. **The idea that the browser might run a whole cached, unsigned web app as its boot page (odds now ~1–3%, down from an earlier 3–8%).** The browser does keep a whole Sony web app — a page plus about 1.7 MB of JavaScript — cached on the drive with nothing checking its signature. If that is what loads at boot, those bytes would simply run as code every boot, no bug needed. **Settled 6 December, and it is weaker than first thought:** tracing the exact address this view resolves on boot shows it defaults to Sony's own online **Store** page, loaded fresh over the network — not the cached app at all — and an earlier live test on the console (planting marker pages in the cache and checking after a real reboot) found **nothing was served from that cache at boot**. So the "cached bytes run as a boot page" idea is largely negated for the *default* boot behaviour; it would only apply if the boot view is ever handed a different, specific destination, which has not been seen.

**Update, later on 6 December — the live boot survey and a second offline pass.**

- **Settled: the browser really does open these databases at boot.** The cold-boot survey ([What a cold boot reads](route-boot-survey.md)) saw the side-files of both the cookie jar and the HTTP cache index touched about 31–32 seconds after power-on, *before* the owner opened the browser, and the kernel log shows the hidden secure web processes and the boot web view starting in that window. So "is it opened at boot?" is now **yes**, not an inference.
- **A correction to the earlier picture: both files use the richer engine.** Earlier notes put the cache index (`dcm_master.db`) on a plainer, older SQLite copy. Checking the library that carries its filename and its version-5 table showed it is the **same 2012 SQLite 3.7.14, with full-text search and spatial-index code compiled in**, as the cookie jar. So the more bug-prone engine reads *two* writable files every boot, not one. That is more surface than was credited.
- **It does not move the odds: still about 2–4% for the whole "crafted boot database" idea.** Boot only runs plain table reads and clean-ups over two ordinary tables, so it does not run the kind of query that fires the headline search/spatial-index bugs; the one function the public attacks lean on is still absent from this copy; and even a clean crash would still need a separate kernel step afterwards, with no way to see what happened. What boot *does* reach from file content: the schema parser, the database's crash-recovery replay, and the plain page-reading code — the same class as the known SQLite bugs F1–F8 ([SQLite](route-sqlite.md)).
- **The cached-app-as-boot-page idea is unchanged at ~1–3%**: boot did not serve anything from that cache at the boots measured.
- **Status: open but weak; nothing to send.** No crafted database is justified on today's evidence. A crash here only restarts that browser process, not the console.

*Evidence:* `notes/secure-webdb-boot-1400.md` (offline only; nothing crafted or written), `notes/boot-read-map-run-2.md`.

*Evidence:* `notes/boot-parsers-1400.md` (#9, the initial ranking), `notes/secure-web-boot-1400.md` (the full reachability write-up and the Store-page correction).

### 7 December — the crashes are now real, and the process has been mapped (still open, still weak)

**1. A crafted database crashes the exact engine, on the exact boot SQL, for both databases (confirmed offline, first-hand).** Overnight fuzzing of the real SQLite 3.7.14 build (with the console's own compile options, and the boot's real statements replayed word for word) found crashes within minutes: about 157 crashing files out of roughly 50 million runs, reduced to **5 distinct bugs**, each reproducing every time. The strongest fires when the database is merely **opened** — the boot's first step makes SQLite read the table list, and a crafted table-list page makes it read tens of bytes past a buffer. Before this, "the 2012 database engine crashes on corrupt files" was inferred by family resemblance to the home screen's engine; now it is shown on the real one. The crash-recovery file (the "WAL") produced nothing, but only because it is checksum-gated and a blind fuzzer cannot get through; that path is not cleared.

**2. But every crash is an over-read, so the odds do not move.** The program reads memory it should not and crashes; no bug found *writes* past a buffer in a way anyone can steer. The best lead for a write is a bug in the page-rebalancing code (it needs a crafted database that lacks the expected cache table, which the attacker controls), but even there the checker saw a read. Everything that capped the odds on 6 December still stands: no query at boot that reaches the headline search/spatial-index bugs, no way to see results during boot, and a separate kernel step still needed afterwards. **Odds: ~2–4%, unchanged.** Turning a crash into an exploit would be weeks of work with quite possibly no result, and is OC's lane.

**3. The browser processes are resident, sandboxed, and hold no ready-made write-and-run memory (confirmed live, 7 Dec).** A read-only snapshot tool (its first run crashed on its own size; the second could not read memory regions; the third read all of them) showed the web process that opens the two boot databases, its root UI process, the JavaScript compiler and a web-RTC helper are all **running whenever the console is idle**, not only at boot. The web process runs as an ordinary sandboxed user (uid 1); the UI process beside it is root. Strict "write XOR execute" holds in all four: no memory is both writable and executable. Two small regions in the web process are one `mprotect` call away from being so — the normal next step for a browser exploit. Plain conclusion: a boot-database bug would land in a sandbox with no free code-planting shortcut, so the realistic path is the standard WebKit steps and then the kernel exploit — more work, not a free win. The attribution of "which process opens the files" comes from code evidence; proof at the open-file level is still missing.

**4. Recovery is cheap.** A crash only restarts that browser process (the home screen still comes up and GoldHEN survives), and nothing was crafted, planted or sent to the console for any of the database work.

**Status: open but weak.** The reachability question is now answered with confirmed crashes, not inference; the control question is not. Nothing to send.

*Evidence:* `notes/webdb-fuzz-1400.md` (the five bugs, offline), `notes/webproc-snap-1400-run1-result.md` (runs 1–3, the process map), `notes/webproc-snap-1400-review.md` (pre-send review).

## Prior art

CVE-2018-4441 and the 6.20 WebKit exploit are public, as is the 14.00 kernel stage. The novel part is **using them from the boot-time view via a re-signed urlconfig**, which no public work does. The secure-web-pair cookie route and the Store-page-vs-cached-app finding above are also new ground. See `notes/prior-art.md`.

## Key notes in the repository

- `notes/manx-exploit-plan.md`, `notes/manx-exploit-glue.md`, `notes/manx-probe.md` — the plan, glue and rig.
- `notes/secure-engine-1400.md` — the engine and CVE confirmation on 14.00.
- `notes/np1-1400.md`, `notes/netpath-1400.md`, `notes/web-forge-2.md`, `notes/web-tracer.md` — the redirect routes.
- `notes/boot-parsers-1400.md`, `notes/secure-web-boot-1400.md` — the secure web pair (cookie jar + cache), odds and the Store-page correction.
- `notes/secure-webdb-boot-1400.md`, `notes/boot-read-map-run-2.md` — both databases on one engine; opened at boot (confirmed live).
- `notes/webdb-fuzz-1400.md` (7 Dec) — five crashing bugs in the boot browser's SQLite; reproducers kept locally under `tools/webdb-fuzz/`.
- `notes/webproc-snap-1400-run1-result.md`, `notes/webproc-snap-1400-review.md` (7 Dec) — the live process map and its review.
- `tools/manx-exploit/`, `tools/manx-rig/`, `tools/host-webkitty/`, `tools/webdb-fuzz/`, `tools/webproc-snap-1400/` — the tools.
