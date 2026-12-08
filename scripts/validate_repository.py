#!/usr/bin/env python3
"""Validate the public export without requiring proprietary inputs."""
from __future__ import annotations

import csv
import datetime as dt
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
ERRORS: list[str] = []
FORBIDDEN_SUFFIXES = {
    ".bin", ".elf", ".pup", ".dump", ".img", ".iso", ".pyc", ".so", ".dll",
}
TEXT_SUFFIXES = {".md", ".py", ".sh", ".json", ".csv", ".yml", ".yaml", ".txt", ".cff"}
FORBIDDEN_TEXT = {
    "local absolute path": re.compile(r"(?:/srv/|/home/|/tmp/opencode|/root/)"),
    "private IPv4 address": re.compile(r"\b(?:192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b"),
    "internal service endpoint": re.compile(r"(?:assistant-mcp|cerberus\.local|telegram_send_message)"),
    "long key-like hex blob": re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{48,}(?![0-9A-Fa-f])"),
}
LINK = re.compile(r"(?<!!)\[[^]]*\]\(([^)]+)\)")


def error(path: Path, message: str) -> None:
    ERRORS.append(f"{path.relative_to(ROOT)}: {message}")


def check_files() -> None:
    for path in ROOT.rglob("*"):
        if ".git" in path.parts or ".github" in path.parts or "__pycache__" in path.parts:
            continue
        if path.is_symlink():
            error(path, "public export must not contain symlinks")
            continue
        if not path.is_file():
            continue
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            error(path, f"forbidden binary/firmware suffix {path.suffix}")
        if path.stat().st_size > 2_000_000:
            error(path, "file exceeds 2 MB public-export limit")
        if path.suffix.lower() not in TEXT_SUFFIXES and path.name not in {"LICENSE", ".gitignore"}:
            error(path, "file type is not on the public text allowlist")
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            error(path, "non-UTF-8/binary text content")
            continue
        if "\x00" in text:
            error(path, "NUL byte in text")
        if path.resolve() == Path(__file__).resolve():
            continue  # do not match this validator's own forbidden-pattern literals
        for label, pattern in FORBIDDEN_TEXT.items():
            match = pattern.search(text)
            if match:
                line = text.count("\n", 0, match.start()) + 1
                error(path, f"{label} at line {line}")


def check_links() -> None:
    for path in list(ROOT.rglob("*.md")):
        if ".git" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        for target in LINK.findall(text):
            target = target.strip().split()[0].strip("<>")
            if not target or target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            target = target.split("#", 1)[0]
            if not target:
                continue
            resolved = (path.parent / target).resolve()
            try:
                resolved.relative_to(ROOT)
            except ValueError:
                error(path, f"link escapes repository: {target}")
                continue
            if not resolved.exists():
                error(path, f"broken relative link: {target}")


def check_experiments() -> None:
    path = ROOT / "data" / "experiments.csv"
    expected = [
        "entry_id", "date", "firmware", "area", "experiment", "observation",
        "scope", "evidence", "review", "public_reference",
    ]
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != expected:
            error(path, f"CSV columns must be {expected}")
            return
        ids: set[str] = set()
        for line, row in enumerate(reader, 2):
            if not row["entry_id"] or row["entry_id"] in ids:
                error(path, f"missing/duplicate entry_id at line {line}")
            ids.add(row["entry_id"])
            try:
                dt.date.fromisoformat(row["date"])
            except ValueError:
                error(path, f"invalid ISO date at line {line}")
            reference = ROOT / row["public_reference"]
            if not reference.exists():
                error(path, f"missing public_reference at line {line}: {row['public_reference']}")


def main() -> int:
    check_files()
    check_links()
    check_experiments()
    if ERRORS:
        print("Public repository validation failed:", file=sys.stderr)
        for item in ERRORS:
            print(f"  - {item}", file=sys.stderr)
        return 1
    print("Public repository validation passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
