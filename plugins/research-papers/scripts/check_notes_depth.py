#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Point at likely gaps in the depth of paper notes. Advisory: it reads only the
Markdown, it cannot judge quality, and a hit can be a false alarm.

Codes
  GENRE_OPENING          the description or summary opens with the genre, not the idea
  COUNT_WITHOUT_LIST     "four principles" with no sign of the four in that section
  LIMITS_DENIED          the notes say that no limitation is stated, and list one elsewhere
  ARGUMENT_MISSING       a work without a study design has no argument section
  REFLECTION_MISSING     there is no "Reflection (Not From the Source)" section
  LINK_WITHOUT_RELATION  a conceptual link does not say how the two works relate

Usage:
  python scripts/check_notes_depth.py papers/Some_Paper [more ...]
  python scripts/check_notes_depth.py --all [--papers-dir papers/] [--strict]

Exit status is 0, or 1 with --strict when there are hits, or 2 for a missing path.
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

WORDS = {w: i for i, w in enumerate(
    "two three four five six seven eight nine ten eleven twelve".split(), start=2)}
SET_NOUNS = (
    "principles|types|kinds|categories|criteria|stages|phases|steps|elements|components|"
    "dimensions|strategies|tenets|roles|levels|themes|perspectives|approaches|characteristics|"
    "properties|factors|modes|views|propositions|requirements|assumptions|methods|techniques|"
    "ways|reasons|theses|waves|facets|heuristics|biases|metrics"
)
COUNT = re.compile(
    rf"\b({'|'.join(WORDS)}|[2-9]|1[0-2])\s+((?:(?!(?:the|a|an|of|in|and|or|that|have|has|had|are|were|is|was|numbers?|with|for|to)\b)[a-z][\w-]*\s+){{0,2}}?)({SET_NOUNS})\b", re.I)
GENRE = re.compile(
    r"^(?:in )?(?:this|the|an?)\s+(?:[\w-]+\s+){0,4}?"
    r"(?:papers?|articles?|stud(?:y|ies)|chapters?|essays?|books?|reports?|thesis|review|editorial|"
    r"survey|work|authors?)\b"
    r"|^(?:the authors?|[\w-]+ (?:paper|article|study|chapter|essay|review) (?:that|which|of|on))\b", re.I)
NO_LIMITS = re.compile(
    r"\b(?:no limitations?\b[^.\n]*\b(?:stated?|record\w*|report\w*|authors?)"
    r"|(?:authors?|paper|notes)\b[^.\n]*\b(?:state|record|report|list)s? no limitations?)\b", re.I)
RELATION = re.compile(
    r"\b(?:support|contradict|extend|narrow|explain|answer|appl(?:y|ies)|exampl|suppl(?:y|ies)|share|"
    r"confirm|challeng|qualif|replicat|refut|criti(?:que|ci)|build|predict|converg|differ|conflict|"
    r"complement|ground|test|same|mechanism|tension|generali[sz])", re.I)
ABBREVIATION = re.compile(r"\b(?:et al|vs|e\.g|i\.e|cf|Dr|Mr|Ms|St|No|Fig|pp?|[A-Z])\.$")


@dataclass(frozen=True)
class Hit:
    code: str
    paper: str
    where: str
    detail: str

    def render(self) -> str:
        return f"{self.code:<22} {self.paper}/{self.where}: {self.detail}"


def strip_frontmatter(text: str) -> tuple[str, int]:
    """Return (body, number of lines removed)."""
    m = re.match(r"---\s*\n.*?\n---\s*\n", text, re.S)
    return (text[m.end():], text[:m.end()].count("\n")) if m else (text, 0)


def first_sentence(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    for m in re.finditer(r"[.!?](?=\s+[A-Z\"'(*]|$)", text):
        if not ABBREVIATION.search(text[:m.end()]):
            return text[:m.end()]
    return text


def sections(body: str) -> list[tuple[int, str, int, str]]:
    """(level, heading, line number of the heading, text up to the next heading)."""
    out: list[tuple[int, str, int, str]] = []
    marks = list(re.finditer(r"(?m)^(#{1,6})[ \t]+(.*?)[ \t]*$", body))
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(body)
        out.append((len(m[1]), m[2], body[:m.start()].count("\n") + 1, body[m.end():end]))
    return out


def has_members(rest: str, n: int) -> bool:
    """Is there a sign that n members follow? `rest` starts right after the counted noun."""
    if len(set(re.findall(r"\((\d{1,2}|[ivx]{1,4}|[a-l])\)", rest))) >= n:
        return True
    if len(re.findall(r"(?m)^\s*(?:[-*+]|\d+[.)])\s+", rest)) >= n:
        return True
    if len(re.findall(r"(?m)^\|", rest)) >= n + 2:
        return True
    # A list in the same or the next sentence: "a, b, and c" or "a; b; and c".
    near = " ".join(re.split(r"(?<=[.!?])\s+(?=[A-Z])", re.sub(r"\s+", " ", rest).strip())[:2])
    near = re.sub(r"\*?\(pp?\.[^)]*\)\*?", "", near)
    if n == 2:
        return bool(re.search(r"\b(?:and|or|versus|while|whereas)\b|;", near))
    parts = [p for p in re.split(r"[;,]|\band\b|\bor\b", near) if p.strip()]
    return len(parts) >= n


def is_empirical(secs) -> bool:
    """A filled "Study Design" section counts, unless it opens by saying that there was no study."""
    for _, heading, _, text in secs:
        if heading.lower().startswith("study design") and text.strip() and not re.search(
                r"\bno (?:participants?|study|studies|data|experiment|empirical)\b|\bno[tn][ -]empirical\b"
                r"|\b(?:does|do|did) not (?:collect|report) (?:any )?(?:data|a study|an empirical|an experiment)|\bn/a\b|\bnot applicable\b",
                first_sentence(text), re.I):
            return True
    return False


def check_paper(paper_dir: Path) -> list[Hit]:
    name = paper_dir.name
    hits: list[Hit] = []
    description = paper_dir / "description.md"
    if description.exists():
        body, _ = strip_frontmatter(description.read_text(encoding="utf-8"))
        s = first_sentence(body)
        if GENRE.search(s):
            hits.append(Hit("GENRE_OPENING", name, "description.md", s[:110]))
    notes = paper_dir / "notes.md"
    if not notes.exists():
        return hits
    body, offset = strip_frontmatter(notes.read_text(encoding="utf-8"))
    secs = sections(body)
    names = [h.lower() for _, h, _, _ in secs]

    skipped_level = 0  # level of the skipped section that we are inside, or 0
    for level, heading, line, text in secs:
        where = f"notes.md:{line + offset}"
        low = heading.lower()
        if low.startswith("one-sentence summary"):
            s = first_sentence(text)
            if GENRE.search(s):
                hits.append(Hit("GENRE_OPENING", name, where, s[:110]))
        # These sections, with their subsections, talk about numbers or about other works.
        if skipped_level and level > skipped_level:
            continue
        skipped_level = 0
        if low.startswith(("verified numbers", "parameters", "collection cross", "related work", "reference")):
            skipped_level = level
            continue
        seen: set[str] = set()
        for m in COUNT.finditer(text):
            n = WORDS.get(m[1].lower()) or int(m[1])
            phrase = re.sub(r"\s+", " ", m[0]).lower()
            if phrase in seen or has_members(text[m.end():], n):
                continue
            # The set may be listed in another section: look for a heading or label with the noun.
            noun = m[3].lower()
            if any(noun in h.lower() and has_members(t, n) for _, h, _, t in secs):
                continue
            seen.add(phrase)
            at = line + offset + text[:m.start()].count("\n")
            hits.append(Hit("COUNT_WITHOUT_LIST", name, f"notes.md:{at}", phrase))

    denied = NO_LIMITS.search(body)
    if denied:
        listed = [h for _, h, _, t in secs
                  if re.search(r"\blimit(?:s|ations?)?\b|\bcaveats?\b", h, re.I) and t.strip() and not NO_LIMITS.search(t)]
        if listed:
            at = body[:denied.start()].count("\n") + 1 + offset
            hits.append(Hit("LIMITS_DENIED", name, f"notes.md:{at}", f'but see "{listed[0]}"'))

    if not is_empirical(secs) and not any(re.search(r"\bargument|\bthesis\b|\breasoning\b", h) and "against prior" not in h
                                          for h in names):
        hits.append(Hit("ARGUMENT_MISSING", name, "notes.md", "no study design and no argument section"))
    if not any(h.startswith("reflection") for h in names):
        hits.append(Hit("REFLECTION_MISSING", name, "notes.md", 'no "Reflection (Not From the Source)" section'))

    for _, heading, line, text in secs:
        if heading.lower().startswith("conceptual links"):
            for i, l in enumerate(text.split("\n")):
                m = re.match(r"\s*[-*]\s+\[.*?\]\([^)]*\)(.*)", l)
                if m and not RELATION.search(m[1]):
                    hits.append(Hit("LINK_WITHOUT_RELATION", name, f"notes.md:{line + offset + i}", l.strip()[:110]))
    return hits


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Point at likely gaps in the depth of paper notes (advisory)")
    ap.add_argument("papers", nargs="*", type=Path)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--papers-dir", type=Path, default=Path("papers"))
    ap.add_argument("--strict", action="store_true", help="exit with status 1 when there are hits")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    dirs = sorted(d for d in args.papers_dir.iterdir() if (d / "notes.md").exists()) \
        if args.all and args.papers_dir.is_dir() else list(args.papers)
    missing = [d for d in dirs if not d.is_dir()]
    if missing or not dirs:
        print(f"not found: {', '.join(map(str, missing)) or args.papers_dir}", file=sys.stderr)
        return 2
    hits = [h for d in dirs for h in check_paper(d)]
    for h in hits:
        print(h.render())
    counts = ", ".join(f"{c} {k}" for k, c in Counter(h.code for h in hits).most_common())
    print(f"notes depth: {len(dirs)} paper(s), {len(hits)} hint(s)" + (f" ({counts})" if counts else ""))
    return 1 if hits and args.strict else 0


if __name__ == "__main__":
    raise SystemExit(main())
