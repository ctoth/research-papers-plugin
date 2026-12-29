---
name: second-read
description: Verify the recorded numbers and the written notes of a paper with a second reader. Checks facts.jsonl against the PDF, writes blind questions, dispatches a different agent to answer them from the page images, resolves every disagreement at the page, and then has every written statement compared with the pages. Run after paper-reader.
argument-hint: "<papers/Author_Year_Title>"
disable-model-invocation: false
---

# Second Read: $ARGUMENTS

A reader who checks their own numbers tends to see what they already wrote. A value
taken from the wrong table column passes every self-check, because the number really is
on the page. This skill gives each number to a second reader who sees the page and the
question, and never the first answer.

Correct numbers do not make correct notes. A result can be credited to the wrong study, a
condition can be left out, or a tentative claim can be written as a finding. So when the
numbers are settled, a reader compares every written statement with the pages.

## Execution Discipline

- Follow the steps in order.
- The second reader is a **different agent with a fresh context**. The agent that wrote
  `facts.jsonl` cannot be the second reader, and neither can a fork of it.
- If you cannot dispatch an agent (for example, because you are a subagent), run Steps 1
  and 2, report `Second reading: pending`, and stop. Your caller runs the rest. Never
  answer the questions yourself, and never report a pending paper as verified.

## Script Paths

The command examples below use `scripts/...` paths that are relative to this skill's
directory. Resolve them against the installed skill location, not the user's project root.

## Step 1: Check the Recorded Numbers Against the PDF

```bash
uv run scripts/number_facts.py check "$paper_dir"
uv run scripts/number_facts.py cover "$paper_dir"
```

`check` opens `paper.pdf` and confirms that each quote is on its page and contains its
value. `cover` confirms that every number in the notes is a recorded fact for the page
cited. Fix each problem at the page image, and run both again until both exit 0. If
`facts.jsonl` does not exist, run Step 3.55 of `paper-reader` first.

## Step 2: Write the Blind Questions

```bash
uv run scripts/number_facts.py blind "$paper_dir"
```

This writes `second_reading/questions.jsonl` without values or quotes. A `LEAK` line
means that a description contains its own answer. Reword that description in
`facts.jsonl` and run the command again.

## Step 3: Dispatch the Second Reader

Use the strongest available full-size model. Fill in the two paths and send this prompt
as written. Do not add the notes, a summary of the paper, or any expected value.

```markdown
# Task: Answer Questions About a Paper From Its Page Images

- Questions: [PAPER_DIR]/second_reading/questions.jsonl
- Page images: [PAPER_DIR]/pngs/page-NNN.png, where NNN is `page` minus one, so page 1
  is page-000.png

Open only those two things. Do not open facts.jsonl, notes.md, abstract.md,
description.md, or any earlier answers. They contain another reader's work, and this
check is worthless if you see it.

For each question, open the page image and find the value yourself.

- `value`: the value exactly as printed, including a minus sign and any inequality
  (`< .001` is not `.001`). Give as many numbers as `how_many_numbers` says.
- In a table, read the row label and the column header for the cell before you answer.
  Reading one column over is the most common error.
- Look for raised digits. A 2 above the line is a footnote or an exponent, not part of
  the number.
- `context_ok`: true only if `measure`, `group`, and `unit` describe that value
  correctly and completely. Say false if the description leaves out a condition a reader
  needs: the sample for that test, people who were excluded, what a percentage is a
  percentage of, whether the value is a projection, or that it comes from another study.
- `note`: what is wrong, whenever `context_ok` is false.
- If the page does not have the answer, set `value` to "not found". Never guess.

Append one JSON object per line to [PAPER_DIR]/second_reading/answers.jsonl, and write
after every page, not at the end:

{"id": "f001", "key": "copied from the question", "value": "0.42", "context_ok": true, "note": ""}

Change no other file. Report how many questions you answered and how many values you
could not find.
```

## Step 4: Compare

```bash
uv run scripts/number_facts.py compare "$paper_dir"
```

| Code | Meaning |
|------|---------|
| `NOT_ANSWERED` | the second reader gave no answer |
| `STALE_ANSWER` | the description, page, or unit changed after the question was answered |
| `VALUE_DIFFERS` | the two readers read different values |
| `CONTEXT_DISPUTED` | the value agrees, but the description is wrong or incomplete |

## Step 5: Resolve Every Disagreement at the Page

For each open line, open the page image. **The page decides, not either reader.** Do not
copy the second reader's answer over the first, and do not average or choose the more
plausible value.

1. If the recorded value or description is wrong, correct `facts.jsonl`, and correct the
   same number everywhere in the notes, abstract, and description.
2. If the second reader is wrong, leave the fact as it is.
3. If the paper contradicts itself, record both values with their pages, and say so in
   the Limitations section of the notes.
4. If the page cannot settle it, remove the number from `facts.jsonl` and the notes.

Then run Step 1 again, ask only the open questions, and send them to **another** new
reader:

```bash
uv run scripts/number_facts.py blind "$paper_dir" --only-open
```

The later answer to a question replaces the earlier one. If a number is still open after
two rounds, report it to the user with the page number and what each reader saw.

## Step 6: Check the Written Notes

Start this step only when `compare` prints no `NOT_ANSWERED` line, and no question is
waiting for another reader. The notes show the first reader's values, so a reader who has
seen them can never answer blind questions about this paper again.

Send this prompt to the second reader, or to a new agent. Never send it to the agent that
wrote the notes, or to a fork of it.

```markdown
# Task: Compare the Written Notes of a Paper With Its Pages

- Notes: [PAPER_DIR]/notes.md, description.md, abstract.md, citations.md, and every .md
  file in chapters/ or chunks/, if those folders exist
- Page images: [PAPER_DIR]/pngs/page-NNN.png, where NNN is the PDF page minus one

Do not change any answer in second_reading/answers.jsonl.

Compare every statement with the page it cites. Look for:

- a claim that is stronger than the wording of the authors, or a possible cause that is
  written as a cause
- a result that is credited to the wrong study, group, or condition
- a view that the authors only report, written as their own view
- a missing condition that changes the meaning: who was in the sample, what a percentage is
  a percentage of, or that the result comes from another study
- the wrong direction of an effect, or a result that was not significant and is written as
  a finding
- a quote that is not exact, or a wrong page number
- a reference list that is not complete: compare the count, and the first and last entries

A sentence that is marked as the reader's own judgment is not a claim of the paper. Check
only the facts behind it.

Write [PAPER_DIR]/second_reading/prose_check.jsonl, one JSON object per problem:

{"file": "notes.md", "old": "exact text from the file", "new": "corrected text", "page": 5, "why": "what the page says"}

`old` must occur exactly once in the file. `page` is the PDF page, counted from 1. Write an
empty file if there are no problems. Change no other file. Report the number of problems and
the most serious one.
```

Then list the corrections:

```bash
uv run scripts/number_facts.py prose "$paper_dir"
```

Open the page for each one. **The page decides here too.** Apply the corrections that the
page supports, and reject the others with a reason:

```bash
uv run scripts/number_facts.py prose "$paper_dir" --apply 1 3
uv run scripts/number_facts.py prose "$paper_dir" --reject 2 --reason "p.5 states this directly"
```

If a correction shows that a recorded number or its description is wrong, correct
`facts.jsonl` too, and send that question to a new reader as in Step 5. Then run Step 1
again, because a corrected sentence can contain a number that is not recorded.

## Step 7: Report

Copy the last line that `compare` prints and the last line that `prose` prints, and list
every number and every correction that is still open:

```
Second reading: N numbers, N confirmed, N open, N derived (not covered)
Notes check: N corrections, N applied, N rejected, N open
```

A paper with open numbers or open corrections, or without a notes check, is not verified. Derived values are calculations, so check each
formula against the confirmed numbers it uses.
