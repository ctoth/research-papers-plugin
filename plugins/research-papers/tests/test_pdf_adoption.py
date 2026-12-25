"""Tests for F2/F3/F6: PDF identity verification + synced_root config + skill prose."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PLUGIN_ROOT / "scripts"


def _load(name: str, filename: str):
    path = SCRIPTS_DIR / filename
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def pa():
    return _load("pdf_adoption", "pdf_adoption.py")


# --- F6: identity verification ---

def test_compare_identity_matches(pa):
    assert pa.compare_identity(
        "Image Explorer Multi-Modal Accessibility",
        "ImageExplorer: A Multi-Modal Image Exploration system for Accessibility, by Lee et al.",
    ) is True


def test_compare_identity_rejects_mismatch(pa):
    assert pa.compare_identity(
        "Thick Description Geertz Interpretation",
        "A totally different paper about quantum error correction in superconductors",
    ) is False


# --- F3: synced_root config ---

def test_synced_root_default_false(pa, tmp_path):
    assert pa.synced_root(tmp_path) is False


def test_synced_root_from_config(pa, tmp_path):
    (tmp_path / ".research-papers.toml").write_text("[sync]\nsynced_root = true\n", encoding="utf-8")
    assert pa.synced_root(tmp_path) is True


# --- F2/F6/F3: skill prose contracts ---

def test_process_new_papers_documents_from_pdf():
    text = (PLUGIN_ROOT / "skills" / "process-new-papers" / "SKILL.md").read_text(encoding="utf-8")
    assert "--from-pdf" in text
    assert "copy-verify" in text.lower()
    assert "halt" in text.lower()


def test_reader_halts_on_identity_mismatch():
    text = (PLUGIN_ROOT / "skills" / "paper-reader" / "SKILL.md").read_text(encoding="utf-8")
    assert "compare_identity" in text or ("identity" in text.lower() and "halt" in text.lower())


def test_reconcile_single_writer_when_synced():
    text = (PLUGIN_ROOT / "skills" / "reconcile" / "SKILL.md").read_text(encoding="utf-8")
    assert "synced_root" in text
    assert "single-writer" in text.lower() or "single writer" in text.lower()


# --- verify: open the file itself ---

TITLE = "Audio Labels Improve Recall of Tactile Maps for Blind Travelers"
FRONT = (
    "Journal of Examples 12 (2024)\nAudio Labels Improve Recall of Tac-\ntile Maps for Blind "
    "Travelers\nJane Q. Garc\u00eda and Lee Wong\nAbstract. " + "We report a study. " * 20
)


def test_verify_accepts_the_paper(pa):
    assert pa.inspect_text([FRONT, "more"], TITLE, authors=["Garcia, Jane"]) == (0, ["MATCH"])


def test_verify_rejects_a_paper_from_the_same_field(pa):
    other = (
        "Tactile Graphics in Schools\nBlind students and travelers\n" + "We discuss methods. " * 30
        + "Audio output and labels may improve maps. " + "Other text follows here. " * 30
        + "Recall was not tested."
    )
    status, messages = pa.inspect_text([other, "more"], TITLE)
    assert status == 2 and messages[0].startswith("MISMATCH")


def test_verify_rejects_error_pages_even_without_a_title(pa):
    for text in ("Just a moment... Verify you are human", "404 Not Found", "Access Denied"):
        status, messages = pa.inspect_text([text])
        assert status == 2 and messages[0].startswith("NOT_A_PAPER")


def test_a_long_paper_may_quote_an_error_message(pa):
    status, _ = pa.inspect_text([FRONT, "The site returned access denied. " + "Text. " * 900], TITLE)
    assert status == 0


def test_short_title_must_be_a_phrase(pa):
    front = "A review of earcons. " + "Filler words here. " * 10 + "The icons were auditory."
    assert pa.inspect_text([front, "x"], "Auditory Icons")[0] == 2
    assert pa.inspect_text(["Auditory Icons\n" + front, "x"], "Auditory Icons")[0] == 0


def test_verify_warnings(pa):
    def warned(name, *args, **kwargs):
        status, messages = pa.inspect_text(*args, **kwargs)
        assert status == 0
        return any(name in message for message in messages)

    stamped = FRONT + "\narXiv:2401.01234v1 [cs.HC]"
    assert warned("PREPRINT", [stamped, "x"], TITLE, "10.1145/1234567.1234568")
    assert not warned("PREPRINT", [stamped, "x"], TITLE, "10.48550/arXiv.2401.01234")
    assert warned("ONE_PAGE", [FRONT], TITLE)
    assert warned("INCOMPLETE", [FRONT, "x"], TITLE, expected_pages=131)
    assert warned("AUTHORS", [FRONT, "x"], TITLE, authors=["Someone Else"])
    assert warned("SHORT_TITLE", [FRONT, "x"], "Tactile")


def test_scan_without_text_needs_the_page_image(pa):
    assert pa.inspect_text(["", ""], TITLE)[0] == 3


def test_verify_command_on_real_files(pa, tmp_path, capsys):
    import json

    import pymupdf

    meta = tmp_path / "metadata.json"
    meta.write_text(json.dumps({"title": TITLE, "doi": None, "authors": ["Lee Wong"]}), encoding="utf-8")
    good = tmp_path / "good.pdf"
    doc = pymupdf.open()
    for _ in range(2):
        doc.new_page().insert_textbox(pymupdf.Rect(50, 50, 550, 700), FRONT)
    doc.save(good)
    assert pa.main(["verify", str(good), "--metadata", str(meta)]) == 0
    assert capsys.readouterr().out.strip() == "MATCH"

    page = tmp_path / "saved.pdf"
    page.write_text("<html>Just a moment...</html>", encoding="utf-8")
    assert pa.main(["verify", str(page)]) == 2
    assert pa.main(["verify", str(tmp_path / "absent.pdf")]) == 2
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.7\nnothing")
    assert pa.main(["verify", str(broken)]) == 2


def test_reader_and_retriever_verify_every_pdf():
    for name in ("paper-reader", "paper-retriever", "process-new-papers"):
        text = (PLUGIN_ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        assert "pdf_adoption.py verify" in text, name
