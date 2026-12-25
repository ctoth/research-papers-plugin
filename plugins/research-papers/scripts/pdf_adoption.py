#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pymupdf>=1.24"]
# ///
"""PDF adoption helpers (F2/F3/F6).

- F6: ``compare_identity`` checks a rendered title page against the expected
  title/DOI so a wrong PDF is not processed silently (the reader HALTs on a
  mismatch).
- F3: ``synced_root`` reads ``.research-papers.toml`` ``[sync] synced_root`` so
  skills can switch on cloud-sync-safe behavior (copy-verify-then-remove, capped
  parallel mutators, single-writer reconcile).
- ``inspect_pdf`` opens the PDF itself, so every paper is checked whether or not
  the caller passes a title. It catches the files that pass for a paper and are
  not one: error pages, bot checks, a different paper, a preprint standing in for
  the published version, and a one-page capture of a longer document.

Usage:
  uv run scripts/pdf_adoption.py verify papers/X/paper.pdf --metadata papers/X/metadata.json
  uv run scripts/pdf_adoption.py verify paper.pdf [--title "<title>"] [--doi 10.x/y] [--pages 14]
  uv run scripts/pdf_adoption.py identity --expected "<title>" --page0 page-000.txt

``verify`` exits 0 when the file can be read as the paper (warnings may be
printed), 2 when it must not be processed, and 3 when the first pages have no
text, so that the page image must be compared with the title by eye.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
import unicodedata
from pathlib import Path

_WORD = re.compile(r"\w+")
_IDENTITY_THRESHOLD = 0.5


def _tokens(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def compare_identity(expected: str, page0_text: str, threshold: float = _IDENTITY_THRESHOLD) -> bool:
    """True if enough of the expected title's words appear on the rendered title page.

    A DOI present in both is an immediate match.
    """
    expected_doi = re.search(r"10\.\d{4,9}/\S+", expected)
    if expected_doi and expected_doi.group(0).lower() in page0_text.lower():
        return True
    expected_tokens = _tokens(expected)
    if not expected_tokens:
        return False
    overlap = len(expected_tokens & _tokens(page0_text)) / len(expected_tokens)
    return overlap >= threshold


# Words too common to show that two titles are the same.
_COMMON = frozenset(
    "a an and are as at by do does for from how in into is it its of on or that the "
    "their this to toward towards using via what when which who with".split()
)
_TITLE_THRESHOLD = 0.75
# A title with fewer distinctive words than this must appear as a phrase.
_SHORT_TITLE_WORDS = 4
_NOT_A_PAPER = re.compile(
    r"access denied|403 forbidden|404 not found|page (?:not|cannot be) found|"
    r"page you (?:requested|are looking for)|verify(?:ing)? (?:that )?you are (?:a )?human|"
    r"are you a robot|just a moment|checking your browser|unusual traffic|"
    r"enable javascript|javascript is (?:disabled|required)|complete the captcha|"
    r"sign in to continue|log in to (?:continue|view)|service unavailable",
    re.IGNORECASE,
)
# A real paper may quote one of those phrases, so they count only in a short file.
_SHORT_FILE_CHARS = 3000
_ARXIV_STAMP = re.compile(r"arxiv:\s*\d{4}\.\d{4,5}|\bpreprint\b", re.IGNORECASE)


def _words(text: str) -> list[str]:
    text = unicodedata.normalize("NFKC", text).replace("\u00ad", "")
    text = re.sub(r"(\w)[-\u2010\u2011]\s*\n\s*(\w)", r"\1\2", text)  # line-end hyphens
    return _WORD.findall(text.lower())


def missing_title_words(title: str, front: str) -> list[str]:
    """Title words not found together near the start of a paper. Empty means a match.

    The words must be close to each other. Most papers in one field contain most
    of the words in each other's titles somewhere on their first two pages.
    """
    title_words, front_words = _words(title), _words(front)
    # Joined, the title also matches when the PDF splits or runs its words together.
    if "".join(title_words) in "".join(front_words):
        return []
    wanted = set(title_words) - _COMMON or set(title_words)
    if len(wanted) < _SHORT_TITLE_WORDS:
        return sorted(wanted - set(front_words)) or ["(the title as a phrase)"]
    size = 2 * len(title_words)
    best: set[str] = set()
    for start in range(max(1, len(front_words) - size + 1)):
        found = wanted.intersection(front_words[start : start + size])
        if len(found) > len(best):
            best = found
    return [] if len(best) / len(wanted) >= _TITLE_THRESHOLD else sorted(wanted - best)


def _names_an_author(authors: list[str], front: str) -> bool:
    def plain(text: str) -> str:
        text = unicodedata.normalize("NFKD", text)
        return re.sub(r"[\W_]+", "", "".join(c for c in text if not unicodedata.combining(c))).lower()

    page = plain(front)
    # "Family, Given" or "Given Family"
    families = (a.split(",")[0] if "," in a else a.split()[-1] for a in map(str, authors) if a.strip())
    return any(name and name in page for name in map(plain, families))


def inspect_text(pages: list[str], title: str | None = None, doi: str | None = None,
                 expected_pages: int | None = None, authors: list[str] | None = None,
                 ) -> tuple[int, list[str]]:
    """Judge a PDF from the text of its pages. Returns (exit status, messages)."""
    if not pages:
        return 2, ["EMPTY: the PDF has no pages"]
    front = "\n".join(pages[:2])
    everything = "".join(pages)
    if len(everything) < _SHORT_FILE_CHARS:
        phrase = _NOT_A_PAPER.search(everything)
        if phrase:
            return 2, [f"NOT_A_PAPER: the file says {phrase.group(0)!r}"]

    warnings: list[str] = []
    if expected_pages and len(pages) < expected_pages:
        warnings.append(f"WARNING INCOMPLETE: {len(pages)} page(s), expected {expected_pages}")
    elif len(pages) == 1:
        warnings.append("WARNING ONE_PAGE: confirm that this is the whole document")
    if doi and "arxiv" not in doi.lower() and _ARXIV_STAMP.search(front):
        warnings.append(
            "WARNING PREPRINT: this file is marked as a preprint and the DOI is for the "
            "published version, whose numbers can differ"
        )

    if len(front.strip()) < 100:
        return 3, ["NO_TEXT: compare the first page image with the expected title", *warnings]
    if authors and not _names_an_author(authors, front):
        warnings.append("WARNING AUTHORS: no expected author is named on the first two pages")
    if title and len(set(_words(title)) - _COMMON) == 1:
        warnings.append("WARNING SHORT_TITLE: one word matches many papers; confirm the authors")
    if not title or not _words(title):
        return 0, ["NO_EXPECTED_TITLE: only the file itself was checked", *warnings]
    missing = missing_title_words(title, front)
    if missing:
        return 2, [
            "MISMATCH: the title was not found on the first two pages; missing: " + ", ".join(missing),
            *warnings,
        ]
    return 0, ["MATCH", *warnings]


def inspect_pdf(pdf, title: str | None = None, doi: str | None = None,
                expected_pages: int | None = None, authors: list[str] | None = None,
                ) -> tuple[int, list[str]]:
    path = Path(pdf)
    if not path.is_file():
        return 2, [f"MISSING: {path}"]
    if b"%PDF-" not in path.read_bytes()[:1024]:
        return 2, ["NOT_A_PDF: the file does not start as a PDF"]
    import pymupdf

    try:
        with pymupdf.open(path) as doc:
            if doc.needs_pass:
                return 2, ["LOCKED: the PDF needs a password"]
            pages = [page.get_text() for page in doc]
    except Exception as exc:  # noqa: BLE001 - PyMuPDF raises several unrelated types
        return 2, [f"UNREADABLE: {exc}"]
    return inspect_text(pages, title, doi, expected_pages, authors)


def _load_config(root) -> dict:
    if root is None:
        return {}
    cfg = Path(root) / ".research-papers.toml"
    if not cfg.exists():
        return {}
    return tomllib.loads(cfg.read_text(encoding="utf-8"))


def synced_root(root=None) -> bool:
    """Whether papers/ lives in a cloud-synced folder (copy-not-move, single-writer)."""
    cfg = _load_config(root)
    return bool(cfg.get("sync", {}).get("synced_root", cfg.get("synced_root", False)))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="PDF adoption and identity checks")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("identity")
    p.add_argument("--expected", required=True)
    p.add_argument("--page0", required=True, help="text extracted from page-000")
    v = sub.add_parser("verify", help="open the PDF and check that it is the intended paper")
    v.add_argument("pdf")
    v.add_argument("--metadata", help="metadata.json to take the title and DOI from")
    v.add_argument("--title")
    v.add_argument("--doi")
    v.add_argument("--pages", type=int, help="page count of the real document, if known")
    args = parser.parse_args(argv)
    if args.command == "verify":
        metadata = {}
        if args.metadata:
            try:
                metadata = json.loads(Path(args.metadata).read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                print(f"BAD_METADATA: {exc}")
                return 2
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        authors = metadata.get("authors")
        status, messages = inspect_pdf(
            args.pdf,
            title=args.title or metadata.get("title"),
            doi=args.doi or metadata.get("doi"),
            expected_pages=args.pages,
            authors=authors if isinstance(authors, list) else None,
        )
        print("\n".join(messages))
        return status
    page0_text = Path(args.page0).read_text(encoding="utf-8")
    ok = compare_identity(args.expected, page0_text)
    print("MATCH" if ok else "MISMATCH")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
