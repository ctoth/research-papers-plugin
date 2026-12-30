"""Tests for the advisory depth check of notes, and for the instructions that it supports."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))

import check_notes_depth as depth  # noqa: E402

READER = (PLUGIN_ROOT / "skills" / "paper-reader" / "SKILL.md").read_text(encoding="utf-8")
RECONCILE = (PLUGIN_ROOT / "skills" / "reconcile" / "SKILL.md").read_text(encoding="utf-8")
CLAIMS = (PLUGIN_ROOT / "skills" / "extract-claims" / "SKILL.md").read_text(encoding="utf-8")

GOOD = """---
title: "T"
year: 2020
---

# T

## One-Sentence Summary

Weak ties spread information between groups, because strong ties overlap.

## Core Argument / Thesis

1. Strong ties overlap, because friends of friends meet. *(p.2)*

## Reflection (Not From the Source)

- **Left out:** The cases are all job seekers. *(p.5)*
"""


def paper(tmp_path: Path, notes: str = GOOD, description: str = "Weak ties spread information.") -> Path:
    d = tmp_path / "Granovetter_1973"
    d.mkdir()
    (d / "notes.md").write_text(notes, encoding="utf-8")
    (d / "description.md").write_text(f"---\ntags: [networks]\n---\n{description}\n", encoding="utf-8")
    return d


def codes(d: Path) -> list[str]:
    return [h.code for h in depth.check_paper(d)]


def test_good_notes_have_no_hits(tmp_path):
    assert codes(paper(tmp_path)) == []


@pytest.mark.parametrize("opening", [
    "This paper studies weak ties.",
    "This conceptual article proposes strong concepts.",
    "The authors argue that ties differ.",
    "A field study of 12 groups shows a gap.",
    "Conceptual paper that proposes four roles.",
])
def test_genre_opening(tmp_path, opening):
    assert codes(paper(tmp_path, description=opening)) == ["GENRE_OPENING"]


@pytest.mark.parametrize("text", [
    "The framework has four elements. It is used in many countries.",
    "The authors propose five guiding principles for design.",
])
def test_count_without_list(tmp_path, text):
    hits = depth.check_paper(paper(tmp_path, GOOD + f"\n## Results Summary\n\n{text} *(p.3)*\n"))
    assert [h.code for h in hits] == ["COUNT_WITHOUT_LIST"]
    lines = (tmp_path / "Granovetter_1973" / "notes.md").read_text(encoding="utf-8").splitlines()
    assert text in lines[int(hits[0].where.split(":")[1]) - 1]


@pytest.mark.parametrize("text", [
    "There are three types: open, axial, and selective codes.",
    "It has three stages. They are planning, action, and review.",
    "Four steps follow: (1) find; (2) read; (3) check; (4) write.",
    "The work lists three principles.\n\n- one\n- two\n- three",
    "There are two views: plans first, or action first.",
    "Four themes had 3 participants each: trust, cost, time, and access.",
])
def test_count_with_members_is_accepted(tmp_path, text):
    assert codes(paper(tmp_path, GOOD + f"\n## Results Summary\n\n{text}\n")) == []


def test_members_in_another_section_are_accepted(tmp_path):
    notes = GOOD + "\n## Results Summary\n\nIt has three principles that guide design.\n\n### The principles\n\n- a\n- b\n- c\n"
    assert codes(paper(tmp_path, notes)) == []


def test_cross_reference_subsections_are_skipped(tmp_path):
    notes = GOOD + "\n## Collection Cross-References\n\n### Cited By\n\n- [Other](../O/notes.md) - supports the six views of the field.\n"
    assert codes(paper(tmp_path, notes)) == []
    after = tmp_path / "b"
    after.mkdir()
    assert codes(paper(after, notes + "\n## Results Summary\n\nIt has six views of the field.\n")) == ["COUNT_WITHOUT_LIST"]


def test_denied_limits_that_are_listed_elsewhere(tmp_path):
    notes = GOOD + "\n## Limitations\n\nThe authors state no limitations.\n\n## Conclusion and limits\n\n- One site only. *(p.9)*\n"
    assert codes(paper(tmp_path, notes)) == ["LIMITS_DENIED"]
    # The denial alone is fine.
    alone = tmp_path / "b"
    alone.mkdir()
    assert codes(paper(alone, GOOD + "\n## Limitations\n\nThe authors state no limitations.\n")) == []


def test_missing_argument_and_reflection(tmp_path):
    notes = "# T\n\n## One-Sentence Summary\n\nTies differ in strength.\n"
    assert codes(paper(tmp_path, notes)) == ["ARGUMENT_MISSING", "REFLECTION_MISSING"]


def test_empirical_notes_do_not_need_an_argument_section(tmp_path):
    notes = GOOD.replace("## Core Argument / Thesis\n\n1. Strong", "## Study Design\n\nN = 20 participants. *(p.2)*\n\n1. Strong")
    assert codes(paper(tmp_path, notes)) == []


@pytest.mark.parametrize("design", [
    "The data are a corpus of videotapes of first-time users.",
    "An autoethnographic essay about five years with a device.",
    "The study used logs and messages of a support community.",
])
def test_studies_without_the_word_participants_are_empirical(tmp_path, design):
    notes = GOOD.replace("## Core Argument / Thesis\n\n1. Strong", f"## Study Design (empirical papers)\n\n{design} *(p.2)*\n\n1. Strong")
    assert codes(paper(tmp_path, notes)) == []


def test_a_section_that_denies_a_study_still_needs_an_argument(tmp_path):
    notes = GOOD.replace("## Core Argument / Thesis\n\n1. Strong", "## Study Design\n\nNot empirical. A conceptual essay.\n\n1. Strong")
    assert "ARGUMENT_MISSING" in codes(paper(tmp_path, notes))


def test_link_without_relation(tmp_path):
    link = "- [Other](../Other_2001/notes.md) - "
    notes = GOOD + f"\n### Conceptual Links (not citation-based)\n\n{link}also about networks\n{link}contradicts the claim on strong ties\n"
    assert codes(paper(tmp_path, notes)) == ["LINK_WITHOUT_RELATION"]


def test_exit_status(tmp_path, capsys):
    d = paper(tmp_path, description="This paper studies ties.")
    assert depth.main([str(d)]) == 0
    assert depth.main([str(d), "--strict"]) == 1
    assert depth.main([str(tmp_path / "none")]) == 2
    assert depth.main(["--all", "--papers-dir", str(tmp_path)]) == 0
    assert "1 GENRE_OPENING" in capsys.readouterr().out


def test_reader_instructions():
    template = READER[READER.index("## Step 3: Write Notes"):READER.index("### Frontmatter Schema")]
    for part in ("## Key Concepts and Named Sets", "Why, according to the authors", "**Use this for:**",
                 "## Reflection (Not From the Source)"):
        assert part in template, part
    order = [template.index(h) for h in ("## One-Sentence Summary", "## Principles", "## Problem Addressed")]
    assert order == sorted(order)
    for part in ("Point first, then principles", "Never count without listing", "The abstract is not the summary", "research_profile.md",
                 "Never write a personal experience", "Reflections are not evidence", "check_notes_depth.py"):
        assert part in READER, part


def test_chunk_workers_get_the_depth_rules():
    chunk = READER[READER.index("### Step 2B.4"):READER.index("### Step 2B.5")]
    assert "never only the count" in chunk and "because reason" in chunk


def test_reconcile_names_the_relation_and_checks_both_ends():
    assert "Name the relation" in RECONCILE and "Check the link at both ends" in RECONCILE


def test_reflections_are_not_extracted_as_claims():
    assert "Reflection (Not From the Source)" in CLAIMS
