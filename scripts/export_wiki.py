#!/usr/bin/env python3
"""Export wiki/*.md into a GitHub Wiki repository layout.

No network access is performed. The caller may commit/push the output separately.
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://github.com/HandsomeStrife/ps4-research"
LINK = re.compile(r"(?<!!)\[([^]]*)\]\(([^)]+)\)")
SIDEBAR = """# Research wiki

## Start
- [Home](Home)
- [Timeline](timeline)
- [Late research](late-research)
- [Findings](findings)
- [Routes](routes)
- [Open questions / gaps](gaps)

## Boot and attack surfaces
- [How the PS4 boots](how-ps4-boots)
- [Boot file survey](route-boot-survey)
- [Secure processor](route-secure-processor)
- [EMC / southbridge](route-emc)
- [Registry](route-registry)
- [Filesystems](route-filesystems)
- [SQLite](route-sqlite)
- [Web views](route-web)
- [Images](route-images)
- [Disc](route-disc)
- [Other closed routes](route-other-closed)

## Reference
- [Tools](tools)
- [Research method](people)
- [Safety & recovery](safety)
- [Glossary](glossary)

## Main repository
- [Technical notes](REPO/blob/main/docs/technical/README.md)
- [Current status](REPO/blob/main/docs/status.md)
- [Experiment data](REPO/blob/main/data/experiments.csv)
- [EMC emulator](REPO/tree/main/tools/emc-emu)
- [Contributing](REPO/blob/main/CONTRIBUTING.md)
""".replace("REPO", REPO)
FOOTER = """---
Original public research material; MIT licensed. No Sony firmware, keys, console-unique dumps, or payload binaries are distributed. [Publication policy](REPO/blob/main/docs/publication-policy.md) · [Validation guide](REPO/blob/main/docs/validation.md)
""".replace("REPO", REPO)


def rewrite(match: re.Match[str]) -> str:
    label, target = match.group(1), match.group(2)
    if target.startswith(("http://", "https://", "mailto:", "#")):
        return match.group(0)
    if target.startswith("../"):
        return f"[{label}]({REPO}/blob/main/{target[3:]})"
    if target.endswith(".md") and "/" not in target:
        return f"[{label}]({target[:-3]})"
    return match.group(0)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path, help="empty/nonexistent output directory")
    args = parser.parse_args()
    if args.output.exists() and any(args.output.iterdir()):
        raise SystemExit("output directory must be empty")
    args.output.mkdir(parents=True, exist_ok=True)
    for source in sorted((ROOT / "wiki").glob("*.md")):
        name = "Home.md" if source.name == "index.md" else source.name
        text = LINK.sub(rewrite, source.read_text(encoding="utf-8"))
        (args.output / name).write_text(text, encoding="utf-8")
    (args.output / "_Sidebar.md").write_text(SIDEBAR, encoding="utf-8")
    (args.output / "_Footer.md").write_text(FOOTER, encoding="utf-8")
    print(f"Exported {len(list(args.output.glob('*.md')))} wiki pages to {args.output}")


if __name__ == "__main__":
    main()
