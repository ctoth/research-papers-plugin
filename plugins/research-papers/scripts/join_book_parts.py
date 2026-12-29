#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pymupdf>=1.24"]
# ///
"""Join the recorded numbers of a divided book into one facts.jsonl.

A book of more than 300 pages is read in parts. Each part writes its notes and its
recorded numbers beside each other:

    chapters/chapter-{TAG}.md   chapters/facts-{TAG}.jsonl
    chunks/chunk-{TAG}.md       chunks/facts-{TAG}.jsonl

Every record is copied byte for byte. A quote is evidence only while it is exact, so
nothing here may tidy it, not even its dashes or spaces. The join is checked against
paper.pdf and the part notes first, and nothing is written unless every check passes.

  MISSING_FACTS   a part has notes but no facts file (its reader may have stopped early)
  MISSING_NOTES   a part has a facts file but no notes
  DUPLICATE_ID    two records have the same id
  BAD             a quote or value is not on its page (see number_facts.py check)
  UNCOVERED       a part reports a number that is not recorded (see number_facts.py cover)
  WOULD_LOSE      facts.jsonl has records that differ from the parts, such as corrections
                  made after the last join; --force replaces them

Exit status is 0 when facts.jsonl was written or is already current, 1 when a check
failed, and 2 when a file is missing or unreadable.

Usage:
  uv run scripts/join_book_parts.py papers/Author_Year_Title [--force]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import number_facts as nf  # noqa: E402

# Folder -> prefix of the notes file of each part.
LAYOUTS = {"chapters": "chapter-", "chunks": "chunk-"}


def find_parts(book_dir: Path) -> tuple[list[tuple[str, Path, Path]], list[str]]:
    """The complete parts as (tag, notes, facts), and what is missing."""
    parts, problems = [], []
    for folder, prefix in LAYOUTS.items():
        root = book_dir / folder
        notes = {p.stem.removeprefix(prefix): p for p in root.glob(f"{prefix}*.md")}
        facts = {p.stem.removeprefix("facts-"): p for p in root.glob("facts-*.jsonl")}
        for tag in sorted(notes.keys() | facts.keys()):
            if tag not in facts:
                problems.append(f"MISSING_FACTS\t{folder}/facts-{tag}.jsonl")
            elif tag not in notes:
                problems.append(f"MISSING_NOTES\t{folder}/{prefix}{tag}.md")
            else:
                parts.append((tag, notes[tag], facts[tag]))
    return parts, problems


def raw_records(path: Path) -> list[bytes]:
    """The records of a facts file, exactly as written, without line endings."""
    nf.read_jsonl(path)  # Rejects a line that is not a JSON object.
    lines = (line.rstrip(b"\r") for line in path.read_bytes().split(b"\n"))
    return [line for line in lines if line.strip()]


def join(book_dir: Path, force: bool = False) -> int:
    parts, problems = find_parts(book_dir)
    if not parts and not problems:
        raise nf.FactsError(f"{book_dir} has no parts in chapters/ or chunks/")
    records: list[bytes] = []
    for _, _, path in parts:
        records += raw_records(path)
    facts = [json.loads(record) for record in records]

    seen: set = set()
    for fact in facts:
        if fact.get("id") in seen:
            problems.append(f"DUPLICATE_ID\t{fact.get('id')}")
        seen.add(fact.get("id"))
    if facts:
        pages, raised = nf.read_pdf(nf.find_pdf(book_dir))
        problems += [
            f"BAD\t{fid}\t{message}"
            for fid, message in nf.check_facts(facts, pages, raised)
            if message != "duplicate id"
        ]
    for _, path, _ in parts:
        problems += [
            f"UNCOVERED\t{path.relative_to(book_dir).as_posix()}:{line}\t{message}"
            for line, message in nf.uncovered(path.read_text(encoding="utf-8"), facts)
        ]

    target = book_dir / "facts.jsonl"
    current = raw_records(target) if target.is_file() else []
    lost = [record for record in current if record not in set(records)]
    if lost and not force:
        problems += [f"WOULD_LOSE\t{json.loads(record).get('id')}" for record in lost]

    if problems:
        print("\n".join(problems))
        print(f"{len(problems)} problem(s); facts.jsonl was not changed")
        return 1
    if current != records:
        partial = target.with_name("facts.jsonl.partial")
        partial.write_bytes(b"".join(record + b"\n" for record in records))
        if raw_records(partial) != records:
            raise nf.FactsError(f"{partial} does not match the parts")
        os.replace(partial, target)
    print(f"{len(parts)} parts, {len(records)} facts, 0 problems: {target}")
    return 0


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Join the recorded numbers of a divided book")
    parser.add_argument("book_dir", type=Path)
    parser.add_argument("--force", action="store_true",
                        help="replace records in facts.jsonl that differ from the parts")
    args = parser.parse_args(argv)
    try:
        return join(args.book_dir, args.force)
    except nf.FactsError as exc:
        print(f"ERROR\t{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
