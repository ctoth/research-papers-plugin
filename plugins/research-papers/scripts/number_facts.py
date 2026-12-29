#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pymupdf>=1.24"]
# ///
"""Check every recorded number against the PDF, then against a second blind reader.

``check_numeric_provenance.py`` proves that a number *has* a page citation. It
never opens the PDF, so a wrong number with a believable page passes. This
script closes that gap with ``facts.jsonl``: one line per number, with the exact
words on the page that contain it.

  check    the quote is on that PDF page, and the value is inside the quote
  cover    every number in the notes is a recorded fact for the page it cites
  blind    write questions for a second reader, without the value or the quote
  compare  the second reader's answers against the recorded values
  prose    the corrections a reader found in the written notes, and which are open

facts.jsonl (in the paper directory), one JSON object per line:
  id            unique within the paper
  page          PDF page counted from 1; its image is pngs/page-{page-1:03d}.png
  printed_page  optional; the page number printed on the page, if it differs
  value         as printed, including any inequality: "0.42", "< .001", "7 of 12"
  unit          optional: "%", "ms", "participants"
  measure       what was measured
  group         who or what the number covers
  quote         the exact words on the page that contain the value
  source        "text", or "image" for charts, scans, and tables whose hidden
                text is unreliable (the quote is then typed from the page image)
  secondhand    optional; the original source, if the paper is quoting another one
  derived       optional; the formula, for a value the paper does not print

second_reading/answers.jsonl, written by the second reader:
  id, key (copied from the question), value, context_ok (true/false), note

second_reading/prose_check.jsonl, written after every question is answered, one
object per wrong statement, or an empty file when there are none:
  file, old (exact text, once in that file), new, page, why
  decision and reason are added here by --apply and --reject

Exit status is 0 when nothing needs attention, 1 when something does, and 2 when
a required file is missing or unreadable.

Usage:
  uv run scripts/number_facts.py check   papers/Author_Year_Title
  uv run scripts/number_facts.py cover   papers/Author_Year_Title
  uv run scripts/number_facts.py blind   papers/Author_Year_Title [--only-open]
  uv run scripts/number_facts.py compare papers/Author_Year_Title
  uv run scripts/number_facts.py prose   papers/Author_Year_Title [--apply 1 3]
  uv run scripts/number_facts.py prose   papers/Author_Year_Title --reject 2 --reason "..."
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_numeric_provenance as provenance  # noqa: E402

REQUIRED = ("id", "page", "value", "measure", "group", "source")
SOURCES = ("text", "image")

_NUMBER = re.compile(r"(?<![\w.])-?(?:\d[\d,]*(?:\.\d+)?|\.\d+)")
_ONES = {
    word: number
    for number, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve "
        "thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
    )
} | {"single": 1, "twice": 2}
_TENS = {
    word: number * 10
    for number, word in enumerate(
        "twenty thirty forty fifty sixty seventy eighty ninety".split(), start=2
    )
}
_SCALES = {
    "hundred": 100, "thousand": 1000, "million": 1_000_000, "billion": 1_000_000_000,
}
_SCALE_WORD = re.compile(r"\b(?:" + "|".join(_SCALES) + r")\b", re.IGNORECASE)
# "Task 2" in a description names the task. It does not give away a value of 2.
_LABEL = re.compile(
    r"\b(?:table|figure|fig|section|task|study|experiment|phase|step|question|"
    r"condition|model|week|day|wave|level|grade|aim|appendix|equation|eq|chapter|"
    r"part|version)s?\.?\s*\d+(?:\.\d+)*",
    re.IGNORECASE,
)
# Names such as GPT-4, COVID-19, or participant P13 contain digits but report no
# quantity, and "95% CI" names the interval.
_NAME = re.compile(
    r"\b[A-Za-z]+(?:-[A-Za-z]+)*-\d+(?:\.\d+)?\b|\b[A-Za-z]+\d+\b|"
    r"\b9[059]% (?:CI|confidence|credible)\b"
)


class FactsError(Exception):
    """A required file is missing or unreadable."""


# --- numbers and text -------------------------------------------------------

def clean(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("\u00ad", "").replace("\u200b", "")
    text = re.sub(r"[\u2010-\u2015\u2212]", "-", text)
    text = re.sub(r"[\u2018\u2019]", "'", text)
    return re.sub(r"[\u201c\u201d]", '"', text)


def _canonical(token: str) -> str:
    token = token.replace(",", "")
    sign = "-" if token.startswith("-") else ""
    token = token.lstrip("-")
    return sign + ("0" + token if token.startswith(".") else token)


def numbers(text: str) -> list[str]:
    """Every number in the text, digits and words, in one comparable form.

    A hyphen directly after a letter, digit, or bracket is a range or a compound,
    so "14-28" is 14 and 28, while the last number in "3.75 -4.39" is negative.
    """
    text = re.sub(r"(?<=[\w%)])-(?=[\d.])", " ", clean(str(text)))
    text = re.sub(r"-\s*([$\u00a3\u20ac])\s*", "-", text)
    found = [_canonical(match.group().rstrip(",")) for match in _NUMBER.finditer(text)]
    words = re.findall(r"[a-z]+", text.lower())
    i = 0
    while i < len(words):
        word = words[i]
        following = words[i + 1] if i + 1 < len(words) else ""
        if word in _TENS:
            value = _TENS[word]
            if 1 <= _ONES.get(following, 0) <= 9:
                value += _ONES[following]
                i += 1
        elif word in _ONES:
            value = _ONES[word]
        elif word in _SCALES:
            found.append(str(_SCALES[word]))
            i += 1
            continue
        else:
            i += 1
            continue
        following = words[i + 1] if i + 1 < len(words) else ""
        if following in _SCALES:
            value *= _SCALES[following]
            i += 1
        found.append(str(value))
        i += 1
    return found


def comparators(text: str) -> list[str]:
    """Inequalities, because p < .001 and p = .001 are different results."""
    text = clean(str(text)).replace("\u2264", "<=").replace("\u2265", ">=")
    return sorted(re.findall(r"[<>]=?", text))


def _squash(text: str) -> tuple[str, list[int]]:
    """Lowercase text without spaces or word hyphens, plus each character's index.

    A hyphen in front of a digit is kept: it may be a minus sign.
    """
    chars: list[str] = []
    where: list[int] = []
    for i, char in enumerate(text):
        if char.isspace():
            continue
        if char == "-" and not re.match(r"\s*\.?\d", text[i + 1 :]):
            continue
        for lowered in char.lower():
            chars.append(lowered)
            where.append(i)
    return "".join(chars), where


def quote_problem(quote: str, page_text: str) -> str | None:
    """Why the quote does not match the page, or None if it does."""
    page = clean(page_text)
    needle, _ = _squash(clean(quote))
    hay, where = _squash(page)
    start = hay.find(needle)
    if not needle or start == -1:
        return "quote is not on the page"
    while start != -1:
        first, last = where[start], where[start + len(needle) - 1]
        before, after = page[:first], page[last + 1 :]
        cut_before = needle[0].isdigit() and re.search(r"(?:\d[.,]?|\.|-)\Z", before[-2:])
        cut_after = needle[-1].isdigit() and re.match(r"[.,]?\d", after)
        lost_minus = needle[0] == "." and re.search(r"[\d-]\Z", before[-1:])
        if not (cut_before or cut_after or lost_minus):
            return None
        start = hay.find(needle, start + 1)
    return "quote starts or ends inside a number; begin and end it with a whole word"


def raised_digit_numbers(page) -> dict[str, str]:
    """Numbers that exist only because a raised digit was joined to them.

    PDF text stores 0.01 followed by a raised 2 as "0.012". Returns
    {"0.012": "0.01 followed by a raised 2"} for a page.
    """
    joined: dict[str, str] = {}
    plain: list[str] = []
    for block in page.get_text("dict").get("blocks", []):
        for line in block.get("lines", []):
            previous = ""
            for span in line.get("spans", []):
                text = clean(span["text"])
                if span["flags"] & 1:
                    base = re.search(r"-?[\d.,]*\d\Z", previous)
                    raised = re.match(r"\d+", text)
                    if base and raised:
                        token = _canonical(base.group() + raised.group())
                        joined[token] = f"{base.group()} followed by a raised {raised.group()}"
                    previous = ""
                    plain.append(" ")
                else:
                    previous = text
                    plain.append(text)
            plain.append(" ")
    genuine = set(numbers("".join(plain)))
    return {token: why for token, why in joined.items() if token not in genuine}


# --- files ------------------------------------------------------------------

def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        raise FactsError(f"missing file: {path}")
    rows = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise FactsError(f"{path}:{lineno}: not valid JSON ({exc.msg})") from exc
        if not isinstance(row, dict):
            raise FactsError(f"{path}:{lineno}: expected a JSON object")
        rows.append(row)
    return rows


def load_facts(paper_dir: Path) -> list[dict]:
    facts = read_jsonl(paper_dir / "facts.jsonl")
    if not facts:
        raise FactsError(f"{paper_dir / 'facts.jsonl'} has no facts")
    return facts


def _missing_fields(fact: dict) -> list[str]:
    return [name for name in REQUIRED if fact.get(name) in (None, "")]


# --- check ------------------------------------------------------------------

def check_facts(facts: list[dict], pages: list[str], raised: list[dict[str, str]]) -> list[tuple]:
    """Problems as (id, message), given the text of each page in order."""
    problems: list[tuple] = []
    seen: set = set()
    for fact in facts:
        fid = fact.get("id")

        def bad(message: str) -> None:
            problems.append((fid, message))

        missing = _missing_fields(fact)
        if fid in seen:
            bad("duplicate id")
        seen.add(fid)
        if missing:
            bad(f"missing {', '.join(missing)}")
            continue
        if fact["source"] not in SOURCES:
            bad(f"source must be one of {', '.join(SOURCES)}")
        page = fact["page"]
        if not isinstance(page, int) or isinstance(page, bool) or not 1 <= page <= len(pages):
            bad(f"page {page!r} is not in this {len(pages)}-page PDF")
            continue
        wanted = numbers(fact["value"])
        if not wanted:
            bad("value has no number")
            continue
        if fact.get("derived"):
            continue
        quote = str(fact.get("quote") or "")
        if not quote.strip():
            bad("no quote")
            continue
        found = Counter(numbers(quote))
        if any(word in str(fact.get("unit") or "").lower() for word in _SCALES):
            # value "three", unit "billion years", quote "three billion years"
            found |= Counter(numbers(_SCALE_WORD.sub(" ", quote)))
        if Counter(wanted) - found:
            bad(f"value {fact['value']!r} is not in its quote")
        if Counter(comparators(fact["value"])) - Counter(comparators(quote)):
            bad(f"the inequality in {fact['value']!r} is not in its quote")
        if fact["source"] == "text":
            if not pages[page - 1].strip():
                bad(f"page {page} has no text; read the page image and set source to image")
            elif problem := quote_problem(quote, pages[page - 1]):
                bad(f"p.{page}: {problem}")
            for value in wanted:
                if value in raised[page - 1]:
                    bad(f"{value} is {raised[page - 1][value]}; read the page image")
    return problems


def find_pdf(paper_dir: Path) -> Path:
    """paper.pdf, or the PDF of the whole book for a chapter in <book>/chapters/."""
    pdf = paper_dir / "paper.pdf"
    folder = paper_dir.resolve().parent
    if not pdf.is_file() and folder.name == "chapters":
        pdf = folder.parent / "paper.pdf"
    if not pdf.is_file():
        raise FactsError(f"missing file: {pdf}")
    return pdf


def read_pdf(pdf: Path) -> tuple[list[str], list[dict[str, str]]]:
    """The text of each page, and the numbers with raised digits on it."""
    import pymupdf

    try:
        with pymupdf.open(pdf) as doc:
            pages = [page.get_text().replace("\x00", " ") for page in doc]
            raised = [raised_digit_numbers(page) for page in doc]
    except Exception as exc:  # noqa: BLE001 - PyMuPDF raises several unrelated types
        raise FactsError(f"cannot read {pdf}: {exc}") from exc
    return pages, raised


def cmd_check(paper_dir: Path) -> int:
    facts = load_facts(paper_dir)
    pages, raised = read_pdf(find_pdf(paper_dir))
    problems = check_facts(facts, pages, raised)
    for fid, message in problems:
        print(f"BAD\t{fid}\t{message}")
    image = sum(1 for f in facts if f.get("source") == "image" and not f.get("derived"))
    derived = sum(1 for f in facts if f.get("derived"))
    print(
        f"{len(facts)} facts, {len(problems)} problems, {image} typed from page images "
        f"(only the second reader checks these), {derived} derived"
    )
    return 1 if problems else 0


# --- cover ------------------------------------------------------------------

def _line_pages(line: str) -> set[int]:
    pages: set[int] = set()
    for match in provenance.PAGE_CITE_RE.finditer(line):
        for first, last in re.findall(r"(\d+)(?:\s*[-\u2013]\s*(\d+))?", match.group()):
            pages.update(range(int(first), int(last or first) + 1))
    return pages


def _note_lines(text: str):
    """Yield (line number, line, pages) for lines that report findings."""
    body, offset = provenance.strip_frontmatter(text)
    section, fenced, math, page_col = "", False, False, None
    for lineno, line in enumerate(body.splitlines(), offset + 1):
        stripped = line.strip()
        if stripped.startswith("```"):
            fenced = not fenced
            continue
        if stripped == "$$":
            math = not math
            continue
        if fenced or math:
            continue
        if stripped.startswith("#"):
            section, page_col = stripped.lstrip("#").strip().lower(), None
            continue
        if section in provenance.EXEMPT_SECTIONS:
            continue
        pages = _line_pages(line)
        if stripped.startswith("|"):
            cells = [cell.strip() for cell in stripped.strip("|").split("|")]
            lowered = [cell.lower() for cell in cells]
            if provenance.PAGE_HEADER in lowered:
                page_col = lowered.index(provenance.PAGE_HEADER)
                continue
            if page_col is not None and page_col < len(cells):
                pages |= _line_pages(f"(p.{cells[page_col]})")
                pages |= {int(n) for n in re.findall(r"\d+", cells[page_col])}
                del cells[page_col]
                line = " | ".join(cells)
        else:
            page_col = None
        yield lineno, line, pages


def _reported(line: str) -> list[str]:
    """Reported quantities on a line, using the provenance gate's own rules."""
    # The gate reads ".037" as "037", so give it the leading zero.
    line = re.sub(r"(?<![\w.])\.(?=\d)", "0.", line)
    return [_canonical(token) for token in provenance.significant_numbers(line)]


def uncovered(text: str, facts: list[dict]) -> list[tuple[int, str]]:
    """Numbers in the notes that no recorded fact supports for the page cited."""
    where: dict[str, set] = {}
    for fact in facts:
        page = fact.get("printed_page") or fact.get("page")
        for value in numbers(fact.get("value", "")):
            where.setdefault(value.lstrip("-"), set()).add(str(page))
    problems = []
    for lineno, line, pages in _note_lines(text):
        body = _NAME.sub(" ", _LABEL.sub(" ", clean(line)))
        for value in _reported(body):
            if value not in where:
                problems.append((lineno, f"{value} is not a recorded fact"))
            elif pages and not {str(p) for p in pages} & where[value]:
                cited = ", ".join(str(p) for p in sorted(pages))
                recorded = ", ".join(sorted(where[value]))
                problems.append((lineno, f"{value} cites p.{cited} but is recorded on p.{recorded}"))
    return problems


def cmd_cover(paper_dir: Path) -> int:
    facts = load_facts(paper_dir)
    files = [paper_dir / "notes.md"]
    if not files[0].is_file():
        raise FactsError(f"missing file: {files[0]}")
    for folder in ("chapters", "chunks"):
        files += sorted((paper_dir / folder).glob("*.md"))
    total = 0
    for path in files:
        for lineno, message in uncovered(path.read_text(encoding="utf-8"), facts):
            total += 1
            print(f"UNCOVERED\t{path.relative_to(paper_dir).as_posix()}:{lineno}\t{message}")
    print(f"{len(files)} file(s), {total} numbers without a matching fact")
    return 1 if total else 0


# --- blind and compare ------------------------------------------------------

def question_for(fact: dict) -> dict:
    """What the second reader sees. Never the value or the quote."""
    question = {
        "id": fact.get("id"),
        "page": fact.get("page"),
        "unit": fact.get("unit"),
        "measure": fact.get("measure"),
        "group": fact.get("group"),
        "secondhand": fact.get("secondhand"),
        "source": fact.get("source"),
        "how_many_numbers": len(numbers(fact.get("value", ""))),
    }
    # The key ties an answer to this exact wording, so an answer to an older
    # description cannot confirm a newer one.
    text = json.dumps(question, sort_keys=True, ensure_ascii=False)
    question["key"] = hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
    return question


def leaks(fact: dict) -> list[str]:
    """Description fields that give the answer away."""
    value = {n.lstrip("-") for n in numbers(fact.get("value", ""))}
    return [
        name
        for name in ("unit", "measure", "group", "secondhand")
        if value & {n.lstrip("-") for n in numbers(_LABEL.sub(" ", str(fact.get(name) or "")))}
    ]


def compare_facts(facts: list[dict], answers: list[dict]) -> list[tuple[dict, str, str]]:
    """Facts the second reader has not confirmed, as (fact, code, detail)."""
    # Later answers replace earlier ones, so a rechecked question can be appended.
    by_id = {answer.get("id"): answer for answer in answers}
    still_open = []
    for fact in facts:
        if fact.get("derived"):
            continue
        answer = by_id.get(fact.get("id"))
        if answer is None:
            still_open.append((fact, "NOT_ANSWERED", ""))
        elif answer.get("key") != question_for(fact)["key"]:
            still_open.append((fact, "STALE_ANSWER", "the question changed after it was answered"))
        elif (
            Counter(numbers(answer.get("value", ""))) != Counter(numbers(fact["value"]))
            or comparators(answer.get("value", "")) != comparators(fact["value"])
        ):
            still_open.append(
                (fact, "VALUE_DIFFERS", f"recorded {fact['value']!r}, second reader {answer.get('value')!r}")
            )
        elif answer.get("context_ok") is not True:
            still_open.append((fact, "CONTEXT_DISPUTED", str(answer.get("note") or "")))
    return still_open


def _validated(paper_dir: Path) -> list[dict]:
    facts = load_facts(paper_dir)
    ids = Counter(fact.get("id") for fact in facts)
    broken = [f for f in facts if _missing_fields(f) or ids[f["id"]] > 1]
    if broken:
        raise FactsError("some facts have missing fields or repeated ids; run check first")
    return facts


def cmd_blind(paper_dir: Path, only_open: bool = False) -> int:
    facts = _validated(paper_dir)
    folder = paper_dir / "second_reading"
    wanted = [fact for fact in facts if not fact.get("derived")]
    leaking = [(fact["id"], name) for fact in wanted for name in leaks(fact)]
    for fid, name in leaking:
        print(f"LEAK\t{fid}\t{name} contains the value; describe it in other words")
    if leaking:
        print("questions.jsonl was not written")
        return 1
    if only_open and (folder / "answers.jsonl").is_file():
        wanted = [f for f, _, _ in compare_facts(facts, read_jsonl(folder / "answers.jsonl"))]
    folder.mkdir(exist_ok=True)
    questions = [question_for(f) for f in sorted(wanted, key=lambda f: f["page"])]
    (folder / "questions.jsonl").write_text(
        "".join(json.dumps(q, ensure_ascii=False) + "\n" for q in questions), encoding="utf-8"
    )
    print(f"{len(questions)} questions written to {folder / 'questions.jsonl'}")
    return 0


def cmd_compare(paper_dir: Path) -> int:
    facts = _validated(paper_dir)
    path = paper_dir / "second_reading" / "answers.jsonl"
    still_open = compare_facts(facts, read_jsonl(path) if path.is_file() else [])
    for fact, code, detail in still_open:
        print(f"{code}\t{fact['id']}\tp.{fact['page']}\t{detail}")
    derived = sum(1 for fact in facts if fact.get("derived"))
    asked = len(facts) - derived
    print(
        f"Second reading: {asked} numbers, {asked - len(still_open)} confirmed, "
        f"{len(still_open)} open, {derived} derived (not covered)"
    )
    return 1 if still_open else 0


# --- prose ------------------------------------------------------------------

def _prose_target(paper_dir: Path, name) -> Path | None:
    """The file a correction names, if it is a written file of this paper."""
    if not isinstance(name, str) or not name:
        return None
    root = paper_dir.resolve()
    path = (root / name).resolve()
    inside = path.is_relative_to(root) and not path.is_relative_to(root / "second_reading")
    return path if inside and path.suffix in (".md", ".txt") and path.is_file() else None


def prose_status(paper_dir: Path, item: dict) -> tuple[str, str]:
    """APPLIED, REJECTED, OPEN, or INVALID, with a reason for INVALID."""
    if item.get("decision") in ("applied", "rejected"):
        return item["decision"].upper(), ""
    old, new = item.get("old"), item.get("new")
    if not isinstance(old, str) or not old or not isinstance(new, str) or old == new:
        return "INVALID", "old and new must be two different texts, and old cannot be empty"
    if not isinstance(item.get("page"), int) or not item.get("why"):
        return "INVALID", "page and why are required"
    path = _prose_target(paper_dir, item.get("file"))
    if path is None:
        return "INVALID", f"{item.get('file')!r} is not a written file of this paper"
    text = path.read_text(encoding="utf-8")
    found = text.count(old)
    if new and new in text and found == (text.count(new) if old in new else 0):
        return "APPLIED", ""
    if found != 1:
        return "INVALID", f"old occurs {found} times in {item['file']}; it must occur once"
    return "OPEN", ""


def _apply_prose(paper_dir: Path, item: dict) -> None:
    path = _prose_target(paper_dir, item["file"])
    raw = path.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in raw else "\n"
    text = raw.replace("\r\n", "\n").replace(item["old"], item["new"])
    path.write_bytes(text.replace("\n", newline).encode("utf-8"))


def cmd_prose(paper_dir: Path, apply=(), reject=(), reason: str = "") -> int:
    path = paper_dir / "second_reading" / "prose_check.jsonl"
    if not path.is_file():
        print("NOTES_NOT_CHECKED\tno reader has compared the written notes with the pages")
        return 1
    items = read_jsonl(path)
    chosen = [*apply, *reject]
    if len(set(chosen)) != len(chosen) or any(n < 1 or n > len(items) for n in chosen):
        raise FactsError(f"choose each correction once, from 1 to {len(items)}")
    if reject and not reason.strip():
        raise FactsError("--reject needs --reason")
    for number in chosen:
        status, detail = prose_status(paper_dir, items[number - 1])
        if status != "OPEN" and not (number in reject and status == "INVALID"):
            raise FactsError(f"correction {number} is {status}; nothing more was changed. {detail}".strip())
        if number in apply:
            _apply_prose(paper_dir, items[number - 1])
            items[number - 1]["decision"] = "applied"
        else:
            items[number - 1].update(decision="rejected", reason=reason.strip())
        path.write_text(
            "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in items), encoding="utf-8"
        )
    count = Counter()
    for number, item in enumerate(items, 1):
        status, detail = prose_status(paper_dir, item)
        count[status] += 1
        if status in ("OPEN", "INVALID"):
            print(f"{status}\t{number}\t{item.get('file')}\tp.{item.get('page')}\t{detail or item['why']}")
            print(f"  old: {item.get('old')}\n  new: {item.get('new')}")
    still_open = count["OPEN"] + count["INVALID"]
    print(
        f"Notes check: {len(items)} corrections, {count['APPLIED']} applied, "
        f"{count['REJECTED']} rejected, {still_open} open"
    )
    return 1 if still_open else 0


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Check recorded numbers against the PDF and a second reader")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "cover", "blind", "compare", "prose"):
        command = sub.add_parser(name)
        command.add_argument("paper_dir", type=Path)
        if name == "blind":
            command.add_argument(
                "--only-open", action="store_true",
                help="ask only the questions that have no agreeing answer yet",
            )
        if name == "prose":
            command.add_argument("--apply", type=int, nargs="+", default=[], metavar="N",
                                 help="make these corrections, after reading the page")
            command.add_argument("--reject", type=int, nargs="+", default=[], metavar="N",
                                 help="leave the text as it is, after reading the page")
            command.add_argument("--reason", default="", help="why the page does not support it")
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            return cmd_check(args.paper_dir)
        if args.command == "cover":
            return cmd_cover(args.paper_dir)
        if args.command == "blind":
            return cmd_blind(args.paper_dir, args.only_open)
        if args.command == "prose":
            return cmd_prose(args.paper_dir, args.apply, args.reject, args.reason)
        return cmd_compare(args.paper_dir)
    except FactsError as exc:
        print(f"ERROR\t{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
