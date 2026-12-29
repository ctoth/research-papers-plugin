"""Tests for join_book_parts.py: joining a divided book must never alter a record."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pymupdf
import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))
spec = importlib.util.spec_from_file_location(
    "join_book_parts", PLUGIN_ROOT / "scripts" / "join_book_parts.py"
)
jb = importlib.util.module_from_spec(spec)
sys.modules["join_book_parts"] = jb
spec.loader.exec_module(jb)

EM = "\u2014"
PAGE_1 = f"Growth exceeded 3.1 per cent in many nations{EM}a rate that doubles it."
PAGE_2 = "The sample had 42  people."


def record(fid, page, value, quote, **extra) -> str:
    # The odd spacing and key order must survive the join too.
    row = {"quote": quote, "id": fid, "page": page, "value": value, "measure": "m",
           "group": "g", "source": "text", **extra}
    return json.dumps(row, ensure_ascii=False, separators=(" , ", " : "))


ONE = record("01-001", 1, "3.1", f"exceeded 3.1 per cent in many nations{EM}a rate")
TWO = record("02-001", 2, "42", "sample had 42  people")


@pytest.fixture
def book(tmp_path) -> Path:
    with pymupdf.open() as doc:
        for text in (PAGE_1, PAGE_2):
            doc.new_page().insert_htmlbox((40, 40, 560, 200), text)
        doc.save(tmp_path / "paper.pdf")
    part(tmp_path, "01", ONE, "Growth exceeded 3.1 per cent. *(p.1)*")
    part(tmp_path, "02", TWO, "There were 42 people. *(p.2)*")
    return tmp_path


def part(book, tag, facts, notes, folder="chapters", prefix="chapter-", newline="\n"):
    (book / folder).mkdir(exist_ok=True)
    (book / folder / f"facts-{tag}.jsonl").write_bytes((facts + newline).encode("utf-8"))
    (book / folder / f"{prefix}{tag}.md").write_text(f"# Part\n\n{notes}\n", encoding="utf-8")


def run(book, *args) -> int:
    return jb.main([str(book), *args])


def test_records_are_copied_byte_for_byte(book):
    assert run(book) == 0
    assert (book / "facts.jsonl").read_bytes() == f"{ONE}\n{TWO}\n".encode("utf-8")
    assert EM.encode("utf-8") in (book / "facts.jsonl").read_bytes()
    assert not (book / "facts.jsonl.partial").exists()


def test_parts_are_joined_in_tag_order_and_line_endings_do_not_matter(book):
    part(book, "02", TWO, "There were 42 people. *(p.2)*", newline="\r\n\r\n")
    assert run(book) == 0
    assert (book / "facts.jsonl").read_bytes() == f"{ONE}\n{TWO}\n".encode("utf-8")


def test_fixed_page_chunks_are_joined_too(book):
    part(book, "2-2", TWO.replace("02-001", "2-2-001"), "42 people. *(p.2)*", "chunks", "chunk-")
    assert run(book) == 0
    assert (book / "facts.jsonl").read_text(encoding="utf-8").count("\n") == 3


def test_a_tidied_quote_stops_the_join(book, capsys):
    part(book, "01", ONE.replace(EM, ", "), "Growth exceeded 3.1 per cent. *(p.1)*")
    assert run(book) == 1
    assert "BAD\t01-001" in capsys.readouterr().out
    assert not (book / "facts.jsonl").exists()


def test_an_unrecorded_number_stops_the_join(book, capsys):
    part(book, "02", TWO, "There were 57 people. *(p.2)*")
    assert run(book) == 1
    assert "UNCOVERED\tchapters/chapter-02.md" in capsys.readouterr().out
    assert not (book / "facts.jsonl").exists()


def test_duplicate_ids_stop_the_join(book, capsys):
    part(book, "02", TWO.replace("02-001", "01-001"), "There were 42 people. *(p.2)*")
    assert run(book) == 1
    assert capsys.readouterr().out.count("DUPLICATE_ID\t01-001") == 1


@pytest.mark.parametrize("name, code", [
    ("facts-02.jsonl", "MISSING_FACTS"), ("chapter-02.md", "MISSING_NOTES"),
])
def test_an_incomplete_part_stops_the_join(book, capsys, name, code):
    (book / "chapters" / name).unlink()
    assert run(book) == 1
    assert code in capsys.readouterr().out
    assert not (book / "facts.jsonl").exists()


def test_a_part_without_numbers_has_an_empty_facts_file(book):
    part(book, "03", "", "This part is argument only.")
    assert run(book) == 0


def test_a_failed_join_keeps_the_old_file(book):
    assert run(book) == 0
    before = (book / "facts.jsonl").read_bytes()
    part(book, "02", TWO, "There were 57 people. *(p.2)*")
    assert run(book, "--force") == 1
    assert (book / "facts.jsonl").read_bytes() == before


def test_later_corrections_are_not_lost(book, capsys):
    assert run(book) == 0
    corrected = (book / "facts.jsonl").read_text(encoding="utf-8").replace('"m"', '"mean age"')
    (book / "facts.jsonl").write_text(corrected, encoding="utf-8", newline="\n")
    assert run(book) == 1
    assert "WOULD_LOSE\t01-001" in capsys.readouterr().out
    assert (book / "facts.jsonl").read_text(encoding="utf-8") == corrected
    assert run(book, "--force") == 0


def test_joining_twice_changes_nothing(book):
    assert run(book) == 0
    assert run(book) == 0


def test_a_broken_line_or_no_parts_is_an_error(book, tmp_path):
    (book / "chapters" / "facts-01.jsonl").write_text("{broken", encoding="utf-8")
    assert run(book) == 2
    empty = tmp_path / "empty"
    empty.mkdir()
    assert run(empty) == 2


def test_nested_chapter_uses_the_pdf_of_the_book(book):
    """book-process keeps paper.pdf only in the book folder."""
    chapter = book / "chapters" / "Doe_2007_ChapterTwo"
    chapter.mkdir()
    (chapter / "facts.jsonl").write_text(TWO + "\n", encoding="utf-8")
    assert jb.nf.main(["check", str(chapter)]) == 0
    assert run(book) == 0  # A nested chapter paper is not a part.


def test_the_reader_is_told_to_use_the_script():
    skill = (PLUGIN_ROOT / "skills" / "paper-reader" / "SKILL.md").read_text(encoding="utf-8")
    section = skill[skill.index("### Step 2B.7") : skill.index("## Step 3: Write Notes")]
    assert "scripts/join_book_parts.py" in section
    assert (PLUGIN_ROOT / "skills" / "paper-reader" / "scripts" / "join_book_parts.py").is_file()
