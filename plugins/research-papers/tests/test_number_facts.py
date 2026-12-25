"""Tests for number_facts.py: recorded numbers against the PDF and a blind second reader."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pymupdf
import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, PLUGIN_ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


nf = _load("number_facts")

PAGE = (
    "A total of 9 participants (Control mean = 18.3, audio mean = 25.0) com-\n"
    "pleted it. Error fell by \u22120.42 (p < .001). Seven used 1,100 fea-\n"
    "tures, ages 14\u201328.\nSD 65.750 3.750 -4.392 0.022"
)


def fact(**changes) -> dict:
    base = {
        "id": "a", "page": 1, "value": "9", "unit": "people", "measure": "sample size",
        "group": "everyone enrolled", "source": "text", "quote": "A total of 9 participants",
    }
    return {**base, **changes}


def problems(*facts, pages=(PAGE, "Nothing here"), raised=None):
    return nf.check_facts(list(facts), list(pages), raised or [{} for _ in pages])


# --- numbers ---

@pytest.mark.parametrize("text, expected", [
    ("14\u201328", ["14", "28"]),
    ("(\u22120.42", ["-0.42"]),
    ("3.750 -4.392", ["3.750", "-4.392"]),
    ("p < .001", ["0.001"]),
    ("1,100 features", ["1100"]),
    ("-$16,949", ["-16949"]),
    ("forty-two people", ["42"]),
    ("one hundred", ["100"]),
    ("2.5 billion", ["2.5", "1000000000"]),
    ("a single session", ["1"]),
])
def test_numbers(text, expected):
    assert nf.numbers(text) == expected


# --- check ---

@pytest.mark.parametrize("changes", [
    {},
    {"value": "-0.42", "quote": "Error fell by -0.42"},
    {"value": "< .001", "quote": "p < .001"},
    {"value": "7", "quote": "Seven used"},
    {"value": "14-28", "quote": "ages 14-28"},
    {"value": "18.3", "quote": "Control mean = 18.3, audio mean = 25.0) completed it"},
    {"value": "-4.392", "quote": "65.750 3.750 -4.392"},
])
def test_correct_facts_pass(changes):
    assert problems(fact(**changes)) == []


@pytest.mark.parametrize("changes, message", [
    ({"value": "23"}, "not in its quote"),
    ({"value": "23", "quote": "A total of 23 participants"}, "not on the page"),
    ({"value": "0.42", "quote": "Error fell by -0.42"}, "not in its quote"),
    ({"value": "0.42", "quote": "Error fell by 0.42"}, "not on the page"),
    ({"value": "8.3", "quote": "8.3, audio mean"}, "inside a number"),
    ({"value": "18", "quote": "Control mean = 18"}, "inside a number"),
    ({"value": "28", "quote": "28"}, "inside a number"),
    ({"value": "= .001", "quote": "p < .002"}, "not in its quote"),
    ({"value": "> .001", "quote": "p < .001"}, "inequality"),
    ({"page": 2}, "not on the page"),
    ({"page": 9}, "not in this 2-page PDF"),
    ({"page": "1"}, "not in this"),
    ({"quote": ""}, "no quote"),
    ({"group": ""}, "missing group"),
    ({"source": "memory"}, "source must be"),
    ({"value": "several"}, "no number"),
])
def test_planted_errors_are_caught(changes, message):
    found = problems(fact(**changes))
    assert found and any(message in text for _, text in found), found


def test_duplicate_ids_are_caught():
    assert ("a", "duplicate id") in problems(fact(), fact())


def test_scale_word_may_be_in_the_unit():
    pages = ["life has lasted three billion years"]
    good = fact(value="three", unit="billion years", quote=pages[0])
    assert problems(good, pages=pages) == []
    assert problems({**good, "unit": "years"}, pages=pages)


def test_page_without_text_asks_for_the_image():
    found = problems(fact(page=2), pages=(PAGE, "  "))
    assert "page image" in found[0][1]
    assert problems(fact(page=2, source="image"), pages=(PAGE, "  ")) == []


def test_image_facts_still_need_a_quote_with_the_value():
    assert problems(fact(source="image", quote="A total of 8 participants"))


def test_derived_facts_need_no_quote():
    assert problems(fact(derived="18.3 - 9.3", quote="")) == []


# --- raised digits, on a real PDF ---

def _pdf_with_raised_digit(path: Path, also_genuine: bool = False) -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    genuine = "<p>The cutoff was 0.012 overall.</p>" if also_genuine else ""
    page.insert_htmlbox(
        pymupdf.Rect(50, 50, 500, 300),
        f"<p>The mean area was 0.01<sup>2</sup> units for all nine people.</p>{genuine}",
    )
    doc.save(path)


def test_raised_digit_is_not_part_of_the_number(tmp_path, capsys):
    _pdf_with_raised_digit(tmp_path / "paper.pdf")
    with pymupdf.open(tmp_path / "paper.pdf") as doc:
        assert "0.012" in doc[0].get_text().replace("\n", "")
        assert "0.012" in nf.raised_digit_numbers(doc[0])
    bad = fact(value="0.012", quote="The mean area was 0.012 units")
    (tmp_path / "facts.jsonl").write_text(json.dumps(bad), encoding="utf-8")
    assert nf.main(["check", str(tmp_path)]) == 1
    assert "raised 2" in capsys.readouterr().out


def test_genuine_number_is_not_mistaken_for_a_raised_digit(tmp_path):
    _pdf_with_raised_digit(tmp_path / "paper.pdf", also_genuine=True)
    with pymupdf.open(tmp_path / "paper.pdf") as doc:
        assert nf.raised_digit_numbers(doc[0]) == {}


# --- cover ---

def test_cover():
    facts = [fact(value="42.5", page=3), fact(id="b", value="-0.37", page=3, printed_page=91)]
    assert nf.uncovered("Accuracy was 42.5%. *(p.3)*", facts) == []
    assert nf.uncovered("The effect was \u2212.37. *(p.91)*", facts) == []
    assert "not a recorded fact" in nf.uncovered("Accuracy was 45.2%. *(p.3)*", facts)[0][1]
    assert "recorded on p.3" in nf.uncovered("Accuracy was 42.5%. *(p.4)*", facts)[0][1]
    assert nf.uncovered("Accuracy was 42.5%. *(pp.2-4)*", facts) == []


def test_cover_reads_the_page_column():
    table = "| Outcome | Value | Page |\n|---|---|---|\n| Accuracy | 42.5 | {} |"
    assert nf.uncovered(table.format(3), [fact(value="42.5", page=3)]) == []
    assert nf.uncovered(table.format(4), [fact(value="42.5", page=3)])


def test_cover_ignores_names_and_references():
    text = (
        "GPT-4 and P13 are named in Table 12, with a 95% CI. *(p.3)*\n"
        "## Related Work Worth Reading\n- Smith, 44 pages"
    )
    assert nf.uncovered(text, [fact()]) == []


# --- blind and compare ---

def _paper(tmp_path: Path, facts: list[dict], answers: list[dict] | None = None) -> str:
    (tmp_path / "facts.jsonl").write_text("\n".join(map(json.dumps, facts)), encoding="utf-8")
    if answers is not None:
        (tmp_path / "second_reading").mkdir(exist_ok=True)
        (tmp_path / "second_reading" / "answers.jsonl").write_text(
            "\n".join(map(json.dumps, answers)), encoding="utf-8"
        )
    return str(tmp_path)


def answer(f: dict, **changes) -> dict:
    return {"id": f["id"], "key": nf.question_for(f)["key"], "value": f["value"],
            "context_ok": True, "note": "", **changes}


def test_questions_do_not_contain_the_answer(tmp_path):
    folder = _paper(tmp_path, [fact(value="18.3", quote="Control mean = 18.3")])
    assert nf.main(["blind", folder]) == 0
    text = (tmp_path / "second_reading" / "questions.jsonl").read_text(encoding="utf-8")
    assert "18.3" not in text and '"quote"' not in text and '"value"' not in text


def test_leaking_description_stops_the_questions(tmp_path):
    folder = _paper(tmp_path, [fact(group="the 9 people enrolled")])
    assert nf.main(["blind", folder]) == 1
    assert not (tmp_path / "second_reading").exists()


def test_label_is_not_a_leak():
    assert nf.leaks(fact(value="2", group="Task 2")) == []


@pytest.mark.parametrize("changes, code", [
    ({"value": "10"}, "VALUE_DIFFERS"),
    ({"value": "not found"}, "VALUE_DIFFERS"),
    ({"context_ok": False}, "CONTEXT_DISPUTED"),
    ({"context_ok": "true"}, "CONTEXT_DISPUTED"),
    ({"key": "old"}, "STALE_ANSWER"),
])
def test_compare_reports_each_disagreement(changes, code):
    f = fact()
    assert nf.compare_facts([f], [answer(f)]) == []
    assert [c for _, c, _ in nf.compare_facts([f], [answer(f, **changes)])] == [code]


def test_unanswered_question_is_open():
    assert nf.compare_facts([fact()], [])[0][1] == "NOT_ANSWERED"


def test_inequality_must_agree():
    f = fact(value="< .001")
    assert nf.compare_facts([f], [answer(f, value=".001")])[0][1] == "VALUE_DIFFERS"
    assert nf.compare_facts([f], [answer(f, value="p<0.001")]) == []


def test_answer_does_not_confirm_a_changed_description():
    before = fact()
    after = {**before, "group": "people who finished"}
    assert nf.compare_facts([after], [answer(before)])[0][1] == "STALE_ANSWER"


def test_only_open_questions_and_later_answers(tmp_path):
    a, b = fact(), fact(id="b", value="25.0", measure="mean", quote="audio mean = 25.0")
    folder = _paper(tmp_path, [a, b], [answer(a), answer(b, value="18.3")])
    assert nf.main(["compare", folder]) == 1
    assert nf.main(["blind", folder, "--only-open"]) == 0
    asked = (tmp_path / "second_reading" / "questions.jsonl").read_text(encoding="utf-8")
    assert [json.loads(line)["id"] for line in asked.splitlines()] == ["b"]
    _paper(tmp_path, [a, b], [answer(a), answer(b, value="18.3"), answer(b)])
    assert nf.main(["compare", folder]) == 0


def test_missing_or_broken_files_exit_2(tmp_path):
    assert nf.main(["compare", str(tmp_path)]) == 2
    (tmp_path / "facts.jsonl").write_text("{not json", encoding="utf-8")
    assert nf.main(["blind", str(tmp_path)]) == 2
    (tmp_path / "facts.jsonl").write_text("", encoding="utf-8")
    assert nf.main(["compare", str(tmp_path)]) == 2


# --- the skills must use it ---

def _skill(name: str) -> str:
    return (PLUGIN_ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")


def test_reader_records_and_checks_facts():
    text = _skill("paper-reader")
    assert "## Step 3.55: Record Every Number in facts.jsonl (MANDATORY)" in text
    assert "number_facts.py check" in text and "number_facts.py cover" in text
    assert "## Step 6.6: Blind Second Reading (MANDATORY)" in text
    template = text[text.index("### Step 2B.4") : text.index("### Step 2B.5")]
    assert "facts-{TAG}.jsonl" in template  # chunk workers never see SKILL.md


def test_second_reader_prompt_is_blind():
    text = _skill("second-read")
    prompt = text[text.index("```markdown") : text.index("## Step 4")]
    assert "Do not open facts.jsonl" in prompt
    assert "Never guess" in prompt
    assert "different agent" in text


@pytest.mark.parametrize("name", ["process-new-papers", "process-leads", "paper-process"])
def test_callers_finish_a_pending_second_reading(name):
    text = _skill(name)
    assert "Second reading: pending" in text and "second-read" in text


def test_lint_reports_unconfirmed_numbers():
    text = _skill("lint-paper")
    assert "SECOND_READING_OPEN" in text and "NO_FACTS" in text
