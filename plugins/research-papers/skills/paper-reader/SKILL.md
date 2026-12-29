---
name: paper-reader
description: >-
  Read scientific papers and extract implementation-focused notes. Converts PDFs to page images, then reads them. Papers at most 300pp are read directly by the assigned worker; papers greater than 300pp use a chapter-aligned chunk protocol (preferred) or 50-page chunks (fallback) and synthesize a master notes.md that links to per-chapter files. Creates structured notes in papers/ directory.
argument-hint: "[path/to/paper.pdf]"
disable-model-invocation: false
---

# Paper Reader: $ARGUMENTS

Read a scientific paper and create comprehensive implementation-focused notes.

## Execution Discipline

This skill is a checklist, not an outcome sketch.

- Follow the steps in order.
- Do not substitute alternate text-extraction or summarization workflows for the required page-image reading flow unless this skill explicitly tells you to.
- Do not add unlisted probes or "better" preprocessing steps.
- If you are blocked on a specific step, stop there and report the exact blocker instead of inventing a workaround.
- Do not report progress from intermediate artifacts not named in this procedure.
- This skill stops at paper artifacts and collection cross-references. It does not initialize or mutate propstore source branches.
- Do not declare yourself blocked merely because this skill does not name a platform-specific image-view tool. Use the platform's local image-reading capability (for example, `Read Image` in Claude Code or `view_image` in Codex) to inspect `pngs/page-*.png`.
- Only report an image-reading blocker after you have actually attempted to inspect a local page image such as `page-000.png` and the platform refused or failed.

## Extraction Objective

The target output in this repo is a **dense paper surrogate**, not a sharpened executive summary.

- Favor **high recall over compression**.
- Preserve the paper's formal content, statistics, definitions, equations, thresholds, algorithm steps, caveats, and section-level structure.
- **Every number is a transcription, never a recollection or an estimate.** Numeric
  fidelity is governed by [Numeric Fidelity (MANDATORY)](#numeric-fidelity-mandatory).
  Read that section before writing any artifact that contains a digit. It applies to
  every file this skill produces and to every subagent this skill dispatches.
- Do **not** collapse notes into only the "main idea" or a few elegant abstractions.
- Do **not** optimize for brevity. Optimize for faithful extraction with useful organization.
- The standard is: a later reader should rarely need to reopen the PDF except to inspect a figure in full detail.

## Subagent Model Policy

Paper extraction is high-stakes and context-heavy. If you dispatch any subagent for reading, chunk extraction, synthesis, abstract extraction, citations extraction, or end-to-end paper processing:

- Use the **strongest available full-size model** on the platform.
- **Never** use a mini, small, flash, nano, lightweight, or economy tier model for paper extraction work.
- If the platform exposes named model choices, choose the top-tier frontier model rather than a cheaper/faster variant.
- If the strongest full model is unavailable, do the work yourself instead of delegating to a weaker mini-tier worker.

## Script Paths

The command examples below use `scripts/...` paths that are relative to this skill's directory. Resolve them against the installed skill location, not the user's project root.

## Git and Binary Artifact Policy

This skill creates required local binary paper artifacts, but those artifacts are **not source-control artifacts**.

- Keep `paper.pdf` inside its own paper directory as the canonical local reading source.
- Keep `pngs/page-*.png` inside the paper directory as the canonical page-image lane.
- Never stage or commit `paper.pdf`, `*.pdf`, `pngs/`, `*.png`, `_reading_montage/`, or other generated page-image outputs.
- Never delete `paper.pdf` or page images merely because they must not be committed. If they are in the wrong place, move them to the correct local paper directory or stop and report the blocker.
- Before any `git add` or `git commit` in a repo that has paper artifacts, inspect the exact paths being staged. The commit must include only markdown, JSON metadata, indexes, rules, or other intentional text artifacts.
- If `paper.pdf` or page images are already tracked or already committed, stop and report the exact tracked paths and commits. Do not repair by deleting the local files.

## Step 0: Check for Existing Paper

If the argument is a directory, use it directly. If it's a PDF file, use `paper_hash.py lookup` to find a matching paper directory:

```bash
paper_path="$ARGUMENTS"
if [ -d "$paper_path" ]; then
  paper_dir="$paper_path"
elif [ -f "$paper_path" ]; then
  HASH_SCRIPT="scripts/paper_hash.py"
  # Detect the interpreter: Windows ships only `python` (pyenv-win shim), not `python3`.
  PYTHON=$(command -v python3 || command -v python)
  if [ -f "$HASH_SCRIPT" ] && [ -n "$PYTHON" ]; then
    # No 2>/dev/null swallow: a missing interpreter or real error must surface,
    # otherwise the lookup silently returns empty and every paper looks new.
    paper_dir=$("$PYTHON" "$HASH_SCRIPT" --papers-dir papers/ lookup "$(basename "$paper_path" .pdf)")
    [ -n "$paper_dir" ] && paper_dir="papers/$paper_dir"
  else
    basename=$(basename "$paper_path" .pdf)
    paper_dir=$(ls -d papers/*/ 2>/dev/null | grep -i "${basename%_*}" | head -1)
  fi
fi
```

### Case A: No existing directory found
Continue to Step 1.

### Case B: Directory exists — check gaps

```bash
ls -la "$paper_dir"/*.md 2>/dev/null
ls "$paper_dir"/pngs/ 2>/dev/null | head -3
ls "$paper_dir"/*.pdf 2>/dev/null | head -1
```

- **No `notes.md`?** Incomplete — continue to Step 1.
- **No `notes.md`, but `paper.pdf` and `pngs/page-000.png` already exist?** This is a rerun/regeneration case. Do **not** rename or move files. Reuse the existing paper directory, inspect the existing page images directly, and continue to Step 1 with the existing assets.
- **No `notes.md`, `paper.pdf` exists, but `pngs/` is missing or incomplete?** Regenerate `pngs/` from the existing `paper.pdf`, then continue.
- **All files present (notes + abstract + citations)?** If the argument was a root-level PDF (i.e., NOT inside a paper directory's own folder), delete it (`rm "$paper_path"`). **NEVER delete a PDF that lives inside its own paper directory** (e.g., `papers/Author_Year/paper.pdf`). Report "Already complete," stop.
- **Missing abstract.md and/or citations.md?** Fill gaps using page images or PDF, then delete root PDF and stop. See Steps 5-6 for format.

---

## Step 1: Determine Working PDF and Reuse/Convert Assets

First determine the working PDF path:

```bash
paper_path="$ARGUMENTS"
if [ -d "$paper_path" ]; then
  paper_dir="$paper_path"
  work_pdf="$paper_dir/paper.pdf"
else
  work_pdf="$paper_path"
fi
```

If you are in a rerun/regeneration case and `"$paper_dir"/pngs/page-000.png` already exists, **reuse the existing page images**. Do not reconvert just because `notes.md` is missing.

**Rasterization is via `scripts/render_pages.py`, which keeps the house `magick` workflow.**
`render_pages.py` uses ImageMagick `magick -density 150 -quality 90 -resize '1960x1960>'`
as the primary rasterizer (the tuned house settings), and **cascades** to `pdftoppm`
(poppler) and then PyMuPDF (`fitz`, pure-Python, no Ghostscript) when `magick` is missing
or fails at render time — so a machine without Ghostscript (e.g. Windows) still renders.
Set the interpreter once:

```bash
PYTHON=$(command -v python3 || command -v python)
```

Get page count (PyMuPDF, no poppler needed; `pdfinfo` only as a fallback):
```bash
"$PYTHON" scripts/render_pages.py count "$work_pdf" 2>/dev/null \
  || pdfinfo "$work_pdf" 2>/dev/null | grep Pages \
  || echo "page count unavailable"
```

If `pngs/page-000.png` does not already exist, extract page 0 first in a temp dir for metadata:

```bash
tmpdir=$(mktemp -d)
"$PYTHON" scripts/render_pages.py render "$work_pdf" "$tmpdir" --dpi 150 --first 0 --last 0
# -> $tmpdir/page-000.png
```

Read either the existing `pngs/page-000.png` or `$tmpdir/page-000.png` to extract author, year, and title. Determine the **cite key** `LastName_Year_2-4WordTitle` (e.g., `Mack_2021_AccessibilityResearchSurvey`) and use it **verbatim as the directory name** — the folder name must always equal the bibtex `cite_key` (F4: `dir == cite_key`). Prefer the published year when it is known.

**Identity verification (F6, MANDATORY for every paper).** Files that pass for a paper
and are not one include error pages, bot checks, a different paper, a preprint standing
in for the published version, and a one-page capture of a long document. Every number read
from such a file is wrong in a way that no later check can see, because the numbers do
match the file. Check the file before reading it:

```bash
# With metadata.json from the retriever, or with whatever the caller passed:
uv run scripts/pdf_adoption.py verify "$work_pdf" --metadata "$paper_dir/metadata.json"
uv run scripts/pdf_adoption.py verify "$work_pdf" --title "$EXPECTED_TITLE" --doi "$EXPECTED_DOI"
# With no expected title, this still checks the file itself:
uv run scripts/pdf_adoption.py verify "$work_pdf"
```

- **Exit 0**: continue. Settle every `WARNING` line first by looking at `page-000.png`,
  and repeat it in your final report. For `WARNING PREPRINT`, look for the published
  version. If only the preprint is available, say so at the top of `notes.md`.
- **Exit 2**: open `page-000.png`. If the page shows the expected title and authors,
  continue and report that you confirmed it by eye. Otherwise **HALT** and report the
  mismatch. Do not process it.
- **Exit 3**: the first pages have no text, as in a scan. Compare the title on
  `page-000.png` with the expected title, and **HALT** if they differ.

For a new paper, set:

```bash
paper_dir="./papers/Author_Year_ShortTitle"
```

If this is a new paper, create the output directory and convert all pages:
```bash
mkdir -p "$paper_dir/pngs"
# Move source PDF into paper directory — skip if already there
if [ "$(realpath "$work_pdf")" != "$(realpath "$paper_dir/paper.pdf")" ]; then
  mv "$work_pdf" "$paper_dir/paper.pdf"  # MUST be mv, NEVER cp
fi
"$PYTHON" scripts/render_pages.py render "$paper_dir/paper.pdf" "$paper_dir/pngs" --dpi 150
rm -rf "$tmpdir"
```

If this is an existing paper directory with `paper.pdf` present but missing/incomplete `pngs/`, regenerate:
```bash
mkdir -p "$paper_dir/pngs"
"$PYTHON" scripts/render_pages.py render "$paper_dir/paper.pdf" "$paper_dir/pngs" --dpi 150
rm -rf "$tmpdir"
```

**CRITICAL: Use `mv`, NEVER `cp`.** The root-level PDF must be removed. A PDF left in `papers/` root is indistinguishable from an unprocessed paper.

**CRITICAL: Never write temp files to `papers/` root.** Use `mktemp -d` for temp work.

Count pages:
```bash
ls "$paper_dir"/pngs/page-*.png | wc -l
```

**Decision:**
- **≤300 pages**: Read all page images yourself (Step 2A). This is the default path. Modern long-context models hold a full academic paper in working memory without chunking.
- **>300 pages**: Chunk protocol (Step 2B). Only book-length works should reach this branch.

### Scoped ingestion of one chapter or page range (F14)

Foundational books are usually cited for a single chapter, not the whole volume.
If the caller passes `--chapter "<title or N>"` or `--pages <start-end>`, ingest
only that scope instead of the whole book:

1. Resolve the boundary from the embedded TOC:
   ```bash
   PYTHON=$(command -v python3 || command -v python)
   "$PYTHON" - "$work_pdf" "<chapter title or N>" <<'PY'
   import sys, render_pages
   toc = render_pages.get_toc(sys.argv[1])
   start, end = render_pages.resolve_chapter_range(toc, sys.argv[2])
   print(start, end)
   PY
   ```
   (`--pages X-Y` skips the TOC step and uses the given range directly.)
2. Render only that printed range plus the front matter for metadata
   (`render_pages.py render ... --first <front> --last <end>`), not all pages.
3. Keep `paper.pdf` as the **whole book** on disk; only the notes are scoped.
4. Write an **Ingestion scope** banner at the top of `notes.md` stating exactly
   which chapter / page range was ingested and that the rest is intentionally
   unextracted.
5. Mark the entry as a partial / chapter ingestion in `metadata.json`.

### Document type (article | book | book_chapter | thesis | report) (F15)

Set `document_type` in `metadata.json`. For `book_chapter`, also carry
`container_title`, `chapter`, `pages`, `publisher`, and `address`. Naming: the
directory names the **chapter** (`Geertz_1973_ThickDescription`) while
`paper.pdf` is the **whole book** - record this in the scope banner. `abstract.md`
is optional and clearly marked for book chapters (substitute the author's
one-clause thesis with a note saying so). Emit the right BibTeX entry type via
`scripts/export_bibtex.py` (`@incollection` for a chapter with `booktitle` /
`publisher` / `pages`, `@book` for a whole book).

### Theory / humanities notes profile (`--profile theory`) (F16)

For non-empirical interpretive-theory works, the empirical scaffold (Study Design,
Key Equations, Parameters, Effect Sizes, Testable Properties) is dead weight. When
`--profile theory` is passed (or the work is clearly non-empirical), swap those
sections for: **Key Concepts and Definitions**, **Core Argument / Thesis**,
**Arguments Against Prior Work**, **Design Rationale**,
**Load-Bearing Propositions** (in place of Testable Properties), and
**Relevance to Project**.
Keep page-cited verbatim quotes mandatory.

## Step 1.5: Prove the Page-Image Lane Works

Before long extraction, inspect `page-000.png` from the paper's `pngs/` directory using the platform's local image-reading capability (for example, `Read Image` in Claude Code or `view_image` in Codex).

- This is the intended workflow. It is **not** an OCR/text-extraction fallback.
- Do not stop just because the exact tool name is unspecified in this skill.
- Only stop if you actually attempted to inspect `page-000.png` and the platform prevented it.

Once `page-000.png` is visible, continue immediately to Step 2A or Step 2B.

---

## Step 2A: Direct Read (≤300 pages)

**CRITICAL: Read EVERY page image. No skipping, no sampling, no "reading enough to get the gist."** Read every single `page-NNN.png` file from `page-000` through the last page. If you have 34 pages, read 34 page images. Agents routinely skip pages to save tokens — this produces incomplete notes that miss equations, parameters, and key details buried in middle sections. The entire point of reading the paper is completeness. If you skip pages, the notes are worthless.

For papers with 300 pages or fewer, the assigned worker must do this reading itself in a single agent context. Do **not** dispatch additional readers, do **not** split the paper across workers, and do **not** sample pages. Every paper in this range fits comfortably in a long-context model's working memory.

**Incremental write discipline.** Take thorough notes as you go AND write them out periodically. The dominant silent-failure mode is buffering everything in context and trying to issue a single final Write at the end — if context fills before that Write fires, no output reaches disk. After every ~15-25 pages of reading, append your accumulated extraction to `notes.md` (or a working scratch file you will promote to `notes.md` at the end). If your context starts feeling tight, write what you have *now* before reading more pages.

**Numeric fidelity check 1 — transcription (MANDATORY).** Incremental writing creates
the conditions for numeric drift: by the time you flush at page 25, the page-4 image
that carried the effect size is far behind you. So numbers are written **only while
their page is in view**, together with their page citation, in the same edit.

At each incremental flush, before you write:

- Every number in the batch you are about to write came from a page you read in this
  batch, and carries its `*(p.N)*` citation.
- Any number you are tempted to write from memory is instead marked `not reported`,
  or you re-open `pngs/page-{(N-1):03d}.png` and read it again. Re-opening one page
  image is cheap. A wrong hazard ratio is not.

Never flush a batch containing a bare number with no page citation, and never plan to
"add the citations at the end" — see [Numeric Fidelity (MANDATORY)](#numeric-fidelity-mandatory).

Continue to Step 3.

---

## Step 2B: Chunk Protocol (>300 pages)

Only book-length works reach this branch. **Prefer chapter-aligned chunking** over fixed-page chunking. Fall back to 50-page chunks only when no usable TOC is detectable.

**Chunk dispatch is the caller's responsibility, not this skill's.** A subagent invoked for a single paper cannot itself spawn parallel chunk workers (Claude Code supports only one level of delegation). If you hit this branch, stop and report the page count to your caller so they can dispatch one worker per chunk at the top level. Do **not** sample pages to stay in context; sampling produces worthless notes. Do **not** attempt to dispatch subagents from within a subagent.

### Step 2B.1: Read the TOC and plan chunks

Before dispatching anything, inspect the table of contents to learn the chapter structure:

```bash
# Quick low-res extract of the front matter / TOC pages to a temp dir
tmp=$(mktemp -d)
"$PYTHON" scripts/render_pages.py render "$paper_dir/paper.pdf" "$tmp" --dpi 100 --first 0 --last 32
# -> $tmp/page-000.png .. page-032.png
```

Read the TOC pages and extract: every chapter number, its title, its starting **printed book page number**, and the page count of the book overall. This locks down the chapter boundaries, even though the *PDF index* offset may not be constant — front matter (roman numerals), Part dividers, and blank pages introduce drift between PDF idx and printed book page (typical drift: +16 to +25 across an 800-page Springer monograph). Chunk workers will be told to cite the **printed page number from the page header**, not the PDF index, so the offset drift does not propagate downstream.

### Step 2B.2: Chapter-aligned chunking (preferred)

Group chapters into **7-10 worker chunks** sized 50-150 pages each, aligned to chapter boundaries. Goals:

- One chunk per coherent topical unit. Two short adjacent chapters can be one chunk; one very long chapter is its own chunk.
- Chunk sizes should be roughly balanced but do not split a chapter across two workers.
- Front matter (preface, TOC) goes with Chapter 1; references and back matter go with the last chapter.
- Aim for **fewer, fatter workers** (~80-130pp each) over more skinny ones. A book with 17 chapters and 864pp wants 8-10 chunks, not 17.

Each chunk gets a descriptive tag like `01-front-intro`, `05-bf-geometry`, `10-future-references`. Output files go to `./papers/Author_Year_ShortTitle/chapters/chapter-{TAG}.md`.

### Step 2B.3: Fixed-page chunking (fallback only)

If the paper has no usable chapter structure (proceedings volume, festschrift, edited collection without unified chapters), fall back to **50-page chunks** with chunk files at `./papers/Author_Year_ShortTitle/chunks/chunk-STARTPAGE-ENDPAGE.md`.

### Step 2B.4: Write ONE Template Prompt

Write to `./prompts/paper-chunk-reader.md`:

```markdown
# Task: Read Paper Chunk and Extract Notes

## Context
You are one of N parallel chunk readers extracting dense notes from [PAPER TITLE].
Page images: `./papers/Author_Year_ShortTitle/pngs/page-NNN.png`

Use the strongest available full-size model for this job. Do not use any mini/small tier model.

## Your Chunk
- CHUNK_NUM / CHUNK_TITLE: [...]
- BOOK_PAGE_RANGE: [printed page numbers covered]
- PDF_IDX_RANGE: [page-image filename indices]
- OUTPUT_FILE: chapters/chapter-{TAG}.md (or chunks/chunk-START-END.md for fallback)

Read EVERY page image in your range. Be exhaustive — extract every numbered definition, theorem, proposition, lemma, corollary, equation, algorithm, parameter, worked example, figure description, criticism of prior work, and design rationale. Cite the **printed book page number** visible at the top/bottom of each page image, not the PDF index.

## CRITICAL: Numeric fidelity

**A fabricated number is the worst failure you can produce.** Wrong effect sizes and
wrong p-values have been ingested before and inverted a work's actual conclusions.
Incomplete extraction is recoverable; a confident wrong number is not, because nothing
downstream re-derives it from the source.

**Every number you write is a transcription of a number you are looking at right now.**
Not a recollection, not an inference, not a plausible value, not a rounded restatement.
This covers effect sizes, p-values, confidence intervals, sample sizes, thresholds,
constants inside equations, percentages, counts, and dosages.

Rules, no exceptions:

- Write each number **while its page image is open**, with its printed page number, in
  the same edit. Never defer citations to "the end" — by then you are citing your own prose.
- If the work does not state a value, write `not reported`. Never invent one to fill a
  table cell. A row reading `not reported` is correct; a plausible invented value is corruption.
- Never copy a number from memory after its page has left your context. Re-open the page
  image instead — that is cheap, and being wrong is not.
- Never adjust a number to agree with the surrounding narrative or another table. If the
  work is internally inconsistent, transcribe both figures and flag the discrepancy.
- Never round, unit-convert, or rescale silently. Transcribe as printed; note any
  conversion next to the original.
- If you computed a value rather than read it, label it `derived: <formula>`.

**Record every number in your facts file.** Write one JSON object per line to
`chapters/facts-{TAG}.jsonl` (or `chunks/facts-{TAG}.jsonl`) while the page is open:

{"id": "{TAG}-001", "page": 107, "printed_page": 91, "value": "0.42", "unit": "Cohen's d", "measure": "what was measured", "group": "who or what it covers", "quote": "exact words on the page that contain the value", "source": "text"}

`page` is the PDF page counted from 1 (the image index plus one). `source` is `image` for
charts, scans, and unreliable tables. Leave the value out of `measure` and `group`. State
the sample for that test, any exclusions, and what a percentage is a percentage of. Add
`"secondhand": "original source"` when the work is quoting another study.

**Before you finish, run a numeric verification pass over your own output.** For every
number in your chunk file, re-open the cited page image and compare digit by digit —
including the digits of the page citation itself. Fix mismatches; mark anything you
cannot confirm as `unverified` and say so in your final report. Report the count of
numbers verified and the count you could not confirm.

If you cannot verify a number, say so. Do not guess. A chunk delivered with ten
`not reported` cells is a good outcome. Ten confident invented numbers is not.

## CRITICAL: Incremental write discipline

After reading every ~10-15 pages, append your accumulated extraction to your output file via Write. Do not try to defer writing until "the end" — context exhaustion before a single final Write is the dominant silent-failure mode. If your context starts feeling tight, stop reading more pages and write what you have right now, then continue.

## Output Format

Standard sections (omit any that are truly absent for your chunk):
- Sections covered (with book page numbers)
- Chapter overview (2-4 paragraphs)
- Definitions (numbered, verbatim formal statement)
- Theorems / propositions / lemmas / corollaries (with proof ideas and consequences)
- Equations (one LaTeX block per equation, variables defined after)
- Geometric structures / data structures
- Algorithms (numbered steps)
- Parameters / quantities (table with a **required Page column**; `not reported` where the work is silent — never a guessed value)
- Worked examples
- Figures of interest (with page references)
- Criticisms of prior work
- Design rationale
- Open / research questions
- Notable references cited (with citation keys)
- Implementation notes for [downstream project]
- Quotes worth preserving (verbatim short snippets)

## CRITICAL: Parallel Swarm Awareness

You are running alongside other chunk readers.
- Only write to YOUR own output file and YOUR own facts file in chapters/ or chunks/.
- NEVER use git restore/checkout/reset/clean — siblings have uncommitted work.
- Do NOT modify notes.md, description.md, abstract.md, citations.md, metadata.json, or any file outside your assigned output.
- Do NOT spawn further subagents — one level of delegation only.
- Boundary tolerance: if pages at the start or end of your PDF range belong to an adjacent chunk's chapter, capture them briefly and note that the neighbour has primary responsibility.
```

### Step 2B.5: Process All Chunks

```bash
mkdir -p "./papers/Author_Year_ShortTitle/chapters"  # for chapter-aligned mode
# or
mkdir -p "./papers/Author_Year_ShortTitle/chunks"   # for fixed-page fallback mode
```

If you are the **top-level caller** (not a subagent), dispatch one chunk worker per range simultaneously. Each reads its page range and writes to its assigned output file. Use the strongest available full-size model for every chunk worker. Never use a mini/small tier worker for chunk extraction.

If you are a **subagent** invoked for this paper, you cannot dispatch further subagents. Stop, report the page count and the required chunk ranges to your caller, and let them re-dispatch flat.

Do not dispatch chunk workers until at least one local page image from this paper has been successfully inspected. If you cannot inspect even `page-000.png`, that is a concrete blocker and you should stop there.

### Step 2B.6: Handle silent stalls

If after a reasonable wait (~60-90 minutes for a 50-150pp chunk) a worker has not written any output to its assigned file, treat it as **silently stalled**. The dominant failure mode is workers buffering all extraction in context and never issuing a Write — they consume their context budget on reading, hit the limit, and die with nothing on disk. Mitigation:

1. Confirm via `ls -la chapters/` that no output file exists for the stalled chunk.
2. Dispatch a **replacement worker** for that chunk with the same parameters but emphasising the incremental-write discipline above. The replacement may inherit any partial output its predecessor wrote.
3. Do not attempt to cancel the stalled original — async agents will eventually time out.

If you can `SendMessage` to the running agent (Claude Code: pass the agent's internal id as the `to` field), a friendly "finalize your output" nudge is also non-destructive and may unblock a worker that is between tool calls.

### Step 2B.7: Synthesize

**First join the recorded numbers of the parts:**

```bash
uv run scripts/join_book_parts.py "$paper_dir"
```

Do not join them by hand or with a script of your own. The script copies each record
exactly, because a quote that was tidied no longer matches its page. It checks every
quote and every number in the part notes against the PDF, and it writes nothing if any
check fails. Fix each problem at the page image, in the facts file or the notes of that
part, and run it again. `MISSING_FACTS` means that the reader of that part may have stopped
early: see Step 2B.6. A part with no numbers still needs an empty facts file.

After the join, make corrections in `facts.jsonl`. Another join would undo them, so the
script then stops with `WOULD_LOSE`.

The synthesis output is a **master `notes.md` that acts as a navigation surface over the per-chapter files**, not a single dense file containing everything. The chapter files hold the depth; the master notes provide the cross-cutting structure.

For chapter-aligned mode, write `notes.md` with:
- Standard frontmatter (title, authors, year, venue, doi_url, pages, etc.)
- One-sentence summary, problem, contributions
- A **chapter-by-chapter table** that names each chapter and links to its `chapters/chapter-{TAG}.md` file with a one-paragraph topical description
- Cross-cutting indexes appropriate to the book: master parameter table (or pointer), index of named formalisms, master research-question ledger if the book has explicit numbered open questions, key theorem highlights, key equation highlights
- Implementation notes for the downstream project, consolidated across chapters
- Standard sections: limitations, design rationale, testable properties, relevance to project, open questions, related work

For fixed-page fallback mode, read all `chunks/chunk-*.md` files and synthesize into `notes.md` in the standard Step-3 format, deduplicating and organising rather than compressing. The chunks become reference material; the master notes is what readers consult first.

**Numeric fidelity during synthesis (MANDATORY).** Synthesis is a second transcription
hop, and transcription hops are where digits drift. The chapter files are **not** an
authoritative source for numbers — they are one worker's transcription, and that worker
may have erred.

- Every number promoted into the master `notes.md` (master parameter table, key
  equation highlights, headline results) is re-verified against **the page image it
  cites**, not against the chapter file it came from. Open
  `pngs/page-{(N-1):03d}.png` and compare digit by digit.
- Carry the page citation with the number. A number that arrives from a chapter file
  without a page citation does not go into the master notes — go back to the chapter's
  page range and source it, or omit it.
- Never reconcile two chapters' conflicting figures by picking one or averaging. Open
  both cited pages. If the book really is inconsistent, record both with their pages
  and note the conflict in Limitations.
- Never compute a cross-chapter total, mean, or rollup and present it as the book's own
  figure. Label any such value `derived: <formula>`.

If you can dispatch a synthesis subagent, do so using the strongest available full-size
model, and **include the four rules above verbatim in its prompt** along with the path
to `pngs/` — a synthesis worker that only receives the chapter files has no way to
verify anything and will silently launder transcription errors into the master notes.
Otherwise do it yourself.

Continue to Step 3 for the standard fields. For chapter-aligned mode, Step 3's notes-format becomes the *master* notes; per-chapter content lives in `chapters/`.

---

## Step 3: Write Notes

**Be exhaustive.** Extract every equation, every parameter, every algorithm, every stated limitation, every criticism of prior work, and every explicit design choice the authors justify. The goal is that someone implementing this paper never needs to open the PDF. More detail is better than elegant compression.

**Be exact.** Exhaustiveness never licenses invention. Every digit below is transcribed
from an open page image and carries its page citation, and any value the paper does not
state is written `not reported` — see [Numeric Fidelity (MANDATORY)](#numeric-fidelity-mandatory).
The sections most prone to fabrication are `Study Design`, `Parameters`,
`Effect Sizes / Key Quantitative Results`, and `Results Summary`, because their formats
invite a complete-looking row where the paper gives none.

Write to `./papers/Author_Year_ShortTitle/notes.md`:

```markdown
---
title: "[Full Paper Title]"
authors: "[All authors]"
year: [Year]
venue: "[Journal/Conference/Thesis]"
doi_url: "[If available]"
---

# [Full Paper Title]

## One-Sentence Summary
[What this paper provides for implementation - be specific]

## Problem Addressed
[What gap or issue does this paper solve?]

## Key Contributions
- [Contribution 1]
- [Contribution 2]

## Study Design (empirical papers)
- **Type:** [RCT / cohort / case-control / meta-analysis / systematic review / cross-sectional / etc.]
- **Population:** [N, demographics, inclusion/exclusion criteria] *(p.N)*
- **Intervention(s):** [what was administered, dosage, duration, route] *(p.N)*
- **Comparator(s):** [placebo, active control, standard of care] *(p.N)*
- **Primary endpoint(s):** [what was measured as the main outcome] *(p.N)*
- **Secondary endpoint(s):** [additional outcomes] *(p.N)*
- **Follow-up:** [duration, completeness, dropout rates] *(p.N)*

*Leave this section empty for non-empirical papers (pure theory, algorithms, proofs).*

## Methodology
[High-level description of approach — experimental design, computational method, analytical framework, etc.]

## Key Equations / Statistical Models

$$
[equation in LaTeX]
$$
Where: [variable definitions with units]
*(p.N)*

*Include statistical models (regression specifications, survival models, Bayesian priors) alongside mathematical equations. For clinical papers, capture the primary analysis model even if not presented in formal notation.*

## Parameters

| Name | Symbol | Units | Default | Range | Page | Notes |
|------|--------|-------|---------|-------|------|-------|

*Capture every measurable quantity: physical constants, algorithm thresholds, dosages, sample sizes, hazard ratios, odds ratios, confidence intervals, p-value thresholds, effect sizes — whatever the paper's domain uses.*

*Every row's Page cell is required and every value is transcribed from that page. Where the paper is silent, write `not reported` — never a guessed or back-computed value.*

## Effect Sizes / Key Quantitative Results

| Outcome | Measure | Value | CI | p | Population/Context | Page |
|---------|---------|-------|----|---|--------------------|------|

*One row per reported effect. Use for any empirical paper — clinical trials, A/B tests, benchmarks, ablation studies. Measure column: HR, OR, RR, RD, ATE, Cohen's d, accuracy, F1, BLEU, etc. Include both primary and subgroup results.*

*This table is the highest-risk surface in the whole artifact — a wrong `Value` or `p` inverts the paper's conclusion. Transcribe `Value`, `CI`, and `p` exactly as printed, including the paper's own inequality form (`p < 0.001` stays `p < 0.001`; never convert it to `p = 0.001`). Where a cell is not reported, write `not reported`. A row is only complete when its Page cell names the page you read it from.*

## Methods & Implementation Details
- Study protocol / experimental setup *(p.N)*
- Statistical methods and software used *(p.N)*
- Data structures / algorithms needed *(p.N)*
- Initialization procedures / calibration *(p.N)*
- Edge cases / sensitivity analyses *(p.N)*
- Pseudo-code if provided *(p.N)*
- Adverse events / safety monitoring (clinical papers) *(p.N)*

## Figures of Interest
- **Fig N (p.X):** [What it shows]

## Results Summary
[Key findings — performance characteristics, clinical outcomes, effect magnitudes, statistical significance] *(p.N)*

## Limitations
[What authors acknowledge doesn't work] *(p.N)*

## Arguments Against Prior Work
- [What specific prior approaches does this paper criticize?] *(p.N)*
- [What failure modes or limitations of prior work does it identify?] *(p.N)*
- [What evidence does it present for the criticism?] *(p.N)*

## Design Rationale
- [What architectural choices does this paper justify?] *(p.N)*
- [What alternatives were considered and why were they rejected?] *(p.N)*
- [What properties does the chosen design preserve that alternatives don't?] *(p.N)*

## Testable Properties
- [Property 1: e.g., "Parameter X must be in [low, high]"] *(p.N)*
- [Property 2: e.g., "Increasing A must increase B"] *(p.N)*
- [Property 3: e.g., "Treatment effect HR < 1.0 for primary endpoint"] *(p.N)*
- [Property 4: e.g., "NNT for outcome Y = Z over N years"] *(p.N)*
- [Property 5: e.g., "Subgroup analysis shows effect modification by age"] *(p.N)*

## Relevance to Project
[How this paper applies to the project's research domain]

## Open Questions
- [ ] [Unclear aspects]

## Related Work Worth Reading
- [Papers cited worth following]
```

### Frontmatter Schema

- Required: `title`, `year`
- Recommended: `authors`, `venue`, `doi_url`
- Optional: `pages`, `affiliation`, `affiliations`, `institution`, `publisher`, `supervisor`, `supervisors`, `funding`, `pacs`, `note`, `correction_doi`, `citation`
- Legacy aliases (do not emit in new papers): `author`, `doi`, `url`, `journal`, `type`, `paper`

## Step 3.5: Write metadata.json

Write `./papers/Author_Year_ShortTitle/metadata.json`.

Use this schema and fill every field you can from the paper/frontmatter:

```json
{
  "cite_key": "lastname2024shorttitle",
  "title": "Full Paper Title",
  "authors": ["Author One", "Author Two"],
  "year": "2024",
  "arxiv_id": null,
  "doi": "10.xxxx/xxxxx",
  "abstract": "Exact or near-exact abstract text",
  "url": null,
  "pdf_url": null
}
```

Rules:
- `cite_key` is required and must be the **first** key. It is the published-form
  citation key and **must equal the paper's directory name** (F4: `dir == cite_key`).
  If a published year differs from a preprint/first-seen year, pick one published-form
  key and use it for **both** the directory and `cite_key` so they never diverge.
- `title`, `authors`, and `year` are required.
- `authors` must be a JSON array, not a single string.
- Use `null` for unknown fields rather than omitting them.
- `doi` should be the DOI string without `https://doi.org/` when possible.
- If the paper is on arXiv, fill `arxiv_id`.

**Numeric fidelity for identity fields (MANDATORY).** `year`, `doi`, and `arxiv_id` are
numeric identity, and a wrong one silently points the whole collection at the wrong work.

- Read `year` off the title page or the published-citation line in `pngs/page-000.png`.
  Never infer it from the directory name — the directory encodes the preprint/first-seen
  year and often differs from the published year.
- Transcribe `doi` and `arxiv_id` character by character from the page. Do not
  reconstruct a DOI from a pattern you have seen before; DOIs are opaque strings and a
  plausible-looking one resolves to someone else's paper.
- `abstract` must be the paper's own abstract text, transcribed — not a paraphrase and
  not regenerated from your notes. If you cannot read it cleanly, use `null`.
- Any field you cannot source from the paper is `null`. Never a plausible substitute.

After writing `metadata.json`, refresh the collection's `papers/keymap.tsv`
(`cite_key<TAB>dir`, now an identity cache since `dir == cite_key`) so downstream
tools resolve `@key` -> directory reliably:

```bash
PYTHON=$(command -v python3 || command -v python)
"$PYTHON" scripts/build_keymap.py build --papers-dir papers/ -o papers/keymap.tsv
```

---

## Step 3.55: Record Every Number in facts.jsonl (MANDATORY)

Write `./papers/Author_Year_ShortTitle/facts.jsonl`, one JSON object per line, for every
number that you report from the paper. Add each line **while its page image is open**,
as you write the notes.

```json
{"id": "f001", "page": 7, "value": "0.42", "unit": "Cohen's d", "measure": "effect of audio labels on recall", "group": "blind participants who finished both sessions", "quote": "recall improved (d = 0.42, p < .001)", "source": "text"}
```

| Field | Rule |
|-------|------|
| `page` | PDF page counted from 1, so `page` 7 is `pngs/page-006.png`. Add `printed_page` when the page shows a different number, and cite that one in the notes |
| `value` | As printed, with its minus sign and inequality (`< .001`) |
| `measure`, `group` | What was measured, and who or what it covers. Do not include the value itself |
| `quote` | The exact words on the page that contain the value. Begin and end with a whole word |
| `source` | `text`, or `image` for charts, scans, and tables whose hidden text is unreliable |
| `secondhand` | The original source, whenever the paper is quoting another study |
| `derived` | The formula, for a value you calculated. It needs no quote |

**A correct number with an incomplete description still misleads.** State in `measure`
or `group`:

- the sample for **that** test, which is often smaller than the sample of the study
- anyone who was excluded or did not finish
- what a percentage is a percentage of
- whether the value is a projection, an estimate, or a target
- whether it is secondhand

**Read the page image, not the hidden text, for charts, table cells, and raised
digits.** PDF text stores 0.01 followed by a raised 2 as `0.012`. In a table, read the
row label and the column header for each cell.

Then check the file against the PDF:

```bash
uv run scripts/number_facts.py check "$paper_dir"
uv run scripts/number_facts.py cover "$paper_dir"
```

`check` fails when a quote is not on its page or does not contain its value. `cover`
fails when the notes report a number that is not in `facts.jsonl` for the page cited.
Fix each finding at the page image. **Never edit a quote to make it match a value.** A
quote that is not on the page means that the number may be invented.

For chunked papers, each worker writes `chapters/facts-{TAG}.jsonl` (or
`chunks/facts-{TAG}.jsonl`), with the tag in every `id`. Step 2B.7 joins them into
`facts.jsonl`.

---

## Step 3.6: Numeric Verification Pass (MANDATORY)

**This step is not optional and cannot be satisfied by re-reading your own notes.**
It is numeric fidelity check 2, and it exists because check 1 fails silently: a number
transcribed slightly wrong looks exactly like a number transcribed correctly.

Enumerate every number in `notes.md` (and every `chapters/*.md` or `chunks/*.md` file
you wrote). For each one:

1. Resolve its page citation to a page image: `pngs/page-{(N-1):03d}.png`.
2. **Open that image.** Do not rely on memory of having read it.
3. Compare digit by digit — the value, the sign, the decimal placement, the units, the
   inequality direction (`<` vs `=`), the CI bounds, and the page number itself.
4. Fix any mismatch. If the number is not on the cited page, either find and cite the
   correct page or delete the number — never leave it with a guessed citation.
5. If the paper does not state it after all, replace it with `not reported`.

Work page by page rather than number by number where you can: open a page once and
verify every number citing it. That keeps this pass to roughly one pass over the
cited pages.

**Report the result explicitly** at the end of the run:

```
Numeric verification: N numbers checked, M corrected, K marked not reported, J unverified
```

A non-zero `unverified` count is a legitimate outcome and must be surfaced to the
caller. Silently leaving an unverified number in the notes is not.

---

## Step 3.7: Mechanical Numeric Gate (MANDATORY)

Numeric fidelity check 3. Unlike checks 1 and 2, this one does not depend on your own
judgment about your own work.

```bash
PYTHON=$(command -v python3 || command -v python)
"$PYTHON" scripts/check_numeric_provenance.py check "$paper_dir"
```

The gate reports:

| Code | Meaning |
|------|---------|
| `NUMERIC_NO_PAGE` | a data-bearing number with no page citation on its line |
| `PARAM_TABLE_NO_PAGE_COL` | a quantitative table missing the mandated Page column |
| `PARAM_ROW_NO_PAGE` | a quantitative row with an empty Page cell |
| `PAGE_OUT_OF_RANGE` | a citation to a page the source does not have |
| `TEMPLATE_PLACEHOLDER` | an unfilled template token such as a literal `*(p.N)*` |
| `NUMERIC_NOT_IN_NOTES` | a number in `description.md`/`abstract.md` that appears nowhere in `notes.md` |

**Fix every finding by going back to the page image, not by deleting the citation
requirement.** `PAGE_OUT_OF_RANGE` in particular is a strong fabrication signal: a
citation to p.47 of a 12-page paper means the number and its provenance were both
invented, so re-verify that number from scratch rather than just correcting the page.

The gate exits non-zero while findings remain. Do not proceed to Step 4 with a
non-zero exit unless you have explicitly reported the remaining findings to the caller
and explained why each is a false positive.

---

## Extraction Guidelines

### Numeric Fidelity (MANDATORY)

**A fabricated number is the worst failure this skill can produce.** Papers have been
ingested with invented effect sizes and invented p-values that inverted the paper's
actual conclusion. Incomplete notes are recoverable — a reader reopens the PDF. A
confident wrong number is not: it propagates into claims, lit reviews, and the
collection index, and nothing downstream re-derives it from the source.

**The rule: every number you write is a transcription of a number you are looking at
right now.** Not a recollection, not an inference, not a plausible value, not a
rounded restatement, not a number reconstructed from another number.

This applies to **every digit that asserts something about the paper's content**:
effect sizes, p-values, confidence intervals, sample sizes, dosages, thresholds,
accuracies, equation constants, percentages, counts, durations, and years of data
collection. It applies in `notes.md`, `chapters/*.md`, `chunks/*.md`, `abstract.md`,
`description.md`, `metadata.json`, and in the `index.md` entry.

#### The three checks

Every number passes three independent checks before the paper is done. They are
independent on purpose: check 1 can fail silently, check 2 catches drift, check 3
cannot be talked out of.

1. **Transcription check (at write time).** The page image is open in front of you
   when you type the number. If you are writing a number without the page in view,
   stop and reopen it. Write the page citation in the same edit as the number —
   never "add citations later," because later you will be citing your own prose.
2. **Verification pass (Step 3.6).** A dedicated second pass that re-opens each
   cited page image and compares it against what you wrote, digit by digit.
3. **Mechanical gate (Step 3.7).** `check_numeric_provenance.py`, which fails the
   paper if any number lacks page provenance or appears only in a summary.

#### Sourcing a number

When a finding cites page `N`, the page image is:

- `pngs/page-{(N-1):03d}.png` — page 1 -> `pngs/page-000.png`, page 12 -> `pngs/page-011.png`

If the printed page number differs from the PDF index (front matter, roman numerals,
Part dividers), cite the **printed page number shown on the page** and note the offset
once at the top of the notes. Never cite a page you did not open.

#### When the paper does not report a value

Write `not reported`. Do not write a plausible value, do not compute one from other
values, and do not leave a template placeholder in place. Every mandated table cell
accepts `not reported` — an empty-looking table is a correct table when the paper is
silent. Deriving a number the authors did not publish (converting a CI to an SE,
back-computing an N from percentages) is allowed **only** if you label it
`derived: <formula>` in the Notes column so a later reader knows it is not the
paper's own figure.

#### Forbidden

- Writing a number from memory after the page image has left your context.
- Copying a number from another paper's notes, from the abstract into the results
  tables, or from a figure caption into a results claim, without re-opening the page.
- Filling a mandatory table cell with a value the paper does not state.
- Adjusting a number so it agrees with the paper's narrative, another table, or your
  own earlier sentence. Report the discrepancy instead — inconsistencies inside a
  paper are a finding, and belong in Limitations.
- Rounding, unit-converting, or rescaling silently. Transcribe as printed; put any
  conversion in the Notes column alongside the original.
- Emitting `*(p.N)*` literally. That is an unfilled placeholder, not a citation.

#### If you cannot verify

Stop and report it. A paper delivered with `not reported` in ten cells is a good
outcome. A paper delivered with ten confident invented numbers is a corrupted
collection entry that nobody downstream can detect.

### Parameter Table Format (MANDATORY)

| Name | Symbol | Units | Default | Range | Page | Notes |
|------|--------|-------|---------|-------|------|-------|
| Fundamental frequency | F0 | Hz | 120 | 60-500 | 4 | Male speaker baseline |
| Intervention dose | — | mg/day | 100 | 75-325 | 6 | Example dose range |
| Effect estimate | HR | — | 0.89 | 0.77-1.03 | 7 | Primary outcome estimate |
| Learning rate | α | — | 0.001 | 1e-5–0.1 | 11 | Adam optimizer |
| Attrition rate | — | % | not reported | not reported | 9 | Dropouts described in prose only |

**Rules:**
- **One row per parameter.** Each row is one measurable quantity — physical constants, algorithm thresholds, dosages, effect sizes, confidence bounds.
- **Name column required.** Full descriptive name.
- **Units column required.** SI, standard domain units, or `-` for dimensionless ratios/rates.
- **Page column required.** The printed page the value was transcribed from. A row with no page cannot be verified and will fail the Step 3.7 gate. Never guess it to fill the cell.
- **Default/Range**: Populate from the paper, or write `not reported` in both. **A populated cell is not a goal — an accurate cell is.** Never invent a value to avoid an empty-looking row; see [Numeric Fidelity (MANDATORY)](#numeric-fidelity-mandatory). `X-Y` for ranges. For effect sizes, the point estimate goes in Default, the CI goes in Range.
- **Notes**: Source table/figure, conditions, caveats, subgroup. Any value you computed rather than read goes here as `derived: <formula>`.

**If a parameter varies by context**, create **one table per context** (e.g., "Modal Voice Parameters", "Breathy Voice Parameters", "Age ≥75 Subgroup", "Intention-to-Treat Analysis").

**DO NOT use matrix format** (parameters as columns, contexts as rows). The extractor expects parameters as rows.

**Measurement/data tables** use descriptive headers with units in parentheses: `F1 (Hz)`, `Duration (ms)`, `HR (95% CI)`.

### Equation Format (MANDATORY)

- One equation per `$$` block
- No prose, markdown, or headers inside `$$` blocks
- Variable definitions go in prose AFTER the equation block
- Use standard LaTeX notation

### Page Citations (MANDATORY)

**Every finding must include its page number.** You are reading page images — you know which page you are on. Tag every equation, parameter, key finding, definition, and testable property with `*(p.N)*` where N is the page number. This is not optional — downstream claim extraction depends on page provenance to produce valid claims. A finding without a page number is a finding that cannot be traced back to the source.

- Equations: `*(p.12)*` after the Where: block
- Parameters: `Page` column in the parameter table
- Key findings / contributions: `*(p.N)*` inline
- Testable properties: `*(p.N)*` at end of each bullet
- Implementation details: `*(p.N)*` at end of each bullet
- Figures: already use `(p.X)` format — keep doing this

### Extraction Targets

- **Equations / Statistical Models**: Every equation and model specification with all variables defined and units given, with page citation. Includes regression models, survival models, Bayesian specifications — not just pure math.
- **Parameters**: Every parameter, constant, threshold, dosage, effect size, and confidence interval — values, ranges, defaults, source, page
- **Effect Sizes**: Every reported effect with measure type (HR, OR, RR, RD, Cohen's d, accuracy, etc.), point estimate, CI, p-value, and population context — with page citation
- **Algorithms / Protocols**: Numbered steps with inputs, outputs, state, page citation. For clinical studies: treatment protocols, randomization procedures, endpoint adjudication criteria.
- **Testable Properties**: Bounds, monotonic relationships, invariants, clinical thresholds, NNT/NNH, subgroup interactions — with page citation

---

## Step 4: Write Description

Write `./papers/Author_Year_ShortTitle/description.md`:

```markdown
---
tags: [tag1, tag2, tag3]
---
[Sentence 1: What the paper does/presents]
[Sentence 2: Key findings/contributions]
[Sentence 3: Relevance to this project's research domain]
```

Single paragraph, no blank lines between sentences. Tags: 2-5, lowercase, hyphens for multi-word, prefer existing tags from `papers/index.md`.

**Numeric fidelity (MANDATORY).** This is the artifact where fabricated numbers have
actually shipped, because a headline figure makes sentence 2 feel concrete. The
compression pressure here is exactly what invents numbers.

- **Every number in `description.md` must already appear in `notes.md`, verified in
  Step 3.6.** A summary is not a place where new numbers come into existence. If a
  figure is not in your notes, it does not belong here.
- Copy it from `notes.md`; do not restate it from memory of the paper, and do not
  round it to read better.
- If a sentence would be stronger with a number you do not have, write the sentence
  without the number. Prose is free; a wrong figure is not.
- This text is copied verbatim into `papers/index.md` in Step 8, so an error here
  propagates to the collection index where nothing re-derives it.

Step 3.7's `NUMERIC_NOT_IN_NOTES` code exists specifically to catch violations of the
first rule. Re-run the gate after writing this file.

---

## Step 5: Write Abstract

Write `./papers/Author_Year_ShortTitle/abstract.md`:

```markdown
# Abstract

## Original Text (Verbatim)

[Exact abstract text from the paper]

---

## Our Interpretation

[2-3 sentences: What problem? Key finding? Why relevant?]
```

**Numeric fidelity (MANDATORY).** Abstracts are number-dense (`N =`, `%`, `p =`, CIs)
and this section is a *transcription*, which makes it a high-risk surface.

- **Original Text (Verbatim)** means character-for-character from `pngs/page-000.png`,
  including every digit. Do not normalize, round, re-order, or "clean up" numbers, and
  do not reconstruct the abstract from your notes — read the page image and copy it.
  If part of the abstract is illegible, mark it `[illegible]` rather than filling the gap.
- **Our Interpretation** may only use numbers that already appear in `notes.md`,
  verified in Step 3.6. Step 3.7 flags violations as `NUMERIC_NOT_IN_NOTES`.
- The verbatim text is copied into `metadata.json`'s `abstract` field, so an error here
  propagates into the collection metadata.

For chunked papers, if you can dispatch a subagent for this extraction, do so using `pngs/page-000.png` and the strongest available full-size model. Do not use a fast/mini/small model here. **Include the three rules above verbatim in the subagent's prompt** — it does not see this skill, and a transcription worker without the fidelity rule will paraphrase the abstract and normalize its numbers. Otherwise, read `pngs/page-000.png` yourself and write `abstract.md`.

---

## Step 6: Write Citations

Write `./papers/Author_Year_ShortTitle/citations.md`:

```markdown
# Citations

## Reference List

[Every citation from References/Bibliography, preserving original formatting]

## Key Citations for Follow-up

[3-5 most relevant citations with brief notes on why]
```

For chunked papers, if you can dispatch a subagent for this extraction, do so using the last 5-10 page images and the strongest available full-size model. Do not use a fast/mini/small model here. Otherwise, read those pages yourself and write `citations.md`.

**Steps 5 and 6 can run in parallel** since they write to different files.

---

## Step 6.5: Re-run the Mechanical Numeric Gate (MANDATORY)

Step 3.7 ran before `description.md` and `abstract.md` existed. Re-run it now that the
full artifact set is on disk — this pass is what actually exercises
`NUMERIC_NOT_IN_NOTES` across the summary layer:

```bash
PYTHON=$(command -v python3 || command -v python)
"$PYTHON" scripts/check_numeric_provenance.py check "$paper_dir"
```

Resolve every finding before continuing. A `NUMERIC_NOT_IN_NOTES` hit means a number
entered the collection at the summary layer without ever being transcribed from a page
image — treat it as a fabrication until you prove otherwise by finding it on a page,
and delete it if you cannot.

Do not proceed to Step 7 with unresolved findings unless you report each one to the
caller with the reason you believe it is a false positive.

---

## Step 6.6: Blind Second Reading (MANDATORY)

Steps 3.6 and 6.5 are your checks of your own work. Invoke the **second-read** skill on
`papers/Author_Year_ShortTitle`, so that a different agent reads each number from the
page without seeing yours, and then compares your notes with the pages.

If you cannot dispatch an agent, because you are a subagent or the platform has none, run
Steps 1 and 2 of that skill and report `Second reading: pending`. Your caller must finish
it. Do not answer the questions yourself.

---

## Step 7: Cross-Reference Collection

Invoke the **reconcile** skill on `papers/Author_Year_ShortTitle` if skill invocation is available. Otherwise, follow the reconcile skill instructions directly on that directory. This handles forward/reverse cross-referencing, reconciliation of citing papers, and backward annotations.

If nested skill invocation is unavailable or unreliable on this platform, derive this skill's
installed directory from the injected `<path>`, then run:

```bash
uv run "<skill-dir>/../reconcile/scripts/emit_nested_reconcile_fallback.py"
```

Read the FULL stdout and follow it exactly on the current paper directory instead of opening
`reconcile/SKILL.md` piecemeal.

Wait for reconcile to complete before proceeding.

---

## Step 8: Update papers/index.md

Read the paper's pretty title from its `notes.md` frontmatter first:

```bash
title=$(head -8 "papers/<Author_Year_ShortTitle>/notes.md" | grep '^title:' | sed 's/^title:[[:space:]]*//; s/^"//; s/"$//')
```

Append:
```markdown
## [<pretty title>](<Author_Year_ShortTitle>/notes.md)  (tag1, tag2, tag3)
[description.md body text — no frontmatter, no tags line]
```

The header is a **markdown link**, not plain text and not a `[[wikilink]]`. GitHub does not render wikilinks in repo files, so cross-paper references use real markdown links pointing at the target paper's `notes.md`. Display text is the pretty title from the paper's frontmatter.

**This step is NOT optional.** Without it, future sessions won't know this paper exists.

**Copy the `description.md` body verbatim.** Do not re-summarize it here and do not add
a number that is not already in it — the index is read far more often than the notes,
and a figure introduced at this step has bypassed every numeric check in this skill.

---

## Step 8.5: Record the processed-ledger entry

Append a canonical line to `papers/_reader_done.tsv` (`cite_key<TAB>dir`) so the
collection has a durable record that this paper is fully processed. `lint-paper`
and the collection verify cross-check this ledger against the directories and the
index, so it must not be skipped.

```bash
dir="<Author_Year_ShortTitle>"
cite_key=$(grep -o '"cite_key"[[:space:]]*:[[:space:]]*"[^"]*"' "papers/$dir/metadata.json" | head -1 | sed 's/.*"cite_key"[[:space:]]*:[[:space:]]*"//; s/"$//')
ledger="papers/_reader_done.tsv"
# Idempotent: only append if this dir is not already recorded.
if ! grep -q "	$dir$" "$ledger" 2>/dev/null; then
  printf '%s\t%s\n' "$cite_key" "$dir" >> "$ledger"
fi
```

---

## Step 9: Stop At Paper Artifacts

`paper-reader` does not mutate propstore source branches. Source initialization, claim authoring, provenance on semantic assertions, and promotion are handled by later source-oriented skills.

---

## Quality Checklist

**Numeric fidelity — check these first. A paper that fails any of them is not done,
regardless of how complete the rest of the extraction is.**

- [ ] Step 1 identity check run on the PDF, and every warning settled at the page image
- [ ] Every number in every artifact was transcribed from an open page image, not from memory (check 1)
- [ ] Every number is in `facts.jsonl`, and `number_facts.py check` and `cover` both exit zero
- [ ] Second reading done by a different agent, or reported to the caller as pending
- [ ] Notes compared with the pages by a different agent (`number_facts.py prose` exits zero), or reported as pending
- [ ] Step 3.6 verification pass run: every number re-checked against its cited page image, digit by digit
- [ ] Step 3.6 counts reported to the caller (checked / corrected / not reported / unverified)
- [ ] Values the paper does not state are written `not reported` — no invented or back-computed fills
- [ ] Derived values labelled `derived: <formula>`, never presented as the paper's own figures
- [ ] Inequality forms preserved exactly (`p < 0.001` never rewritten as `p = 0.001`)
- [ ] Every number in `description.md` and in the abstract's *Our Interpretation* also appears in `notes.md`
- [ ] `abstract.md` *Original Text (Verbatim)* transcribed character-for-character from `page-000.png`
- [ ] `metadata.json` `year` / `doi` / `arxiv_id` read off the title page, not inferred from the directory name
- [ ] For chunked papers: chunk-worker prompt carried the numeric fidelity block, and each worker reported its verification counts
- [ ] For chunked papers: master-notes numbers re-verified against page images, not copied from chapter files
- [ ] Step 3.7 and Step 6.5 mechanical gate exit zero, or every remaining finding reported to the caller with a stated reason

**Extraction completeness**

- [ ] All equations with variable definitions and page citations
- [ ] All parameters in standard table format with Page column
- [ ] Algorithm steps numbered with page citations
- [ ] Figures described with page numbers
- [ ] Key findings and testable properties have page citations
- [ ] Limitations section filled
- [ ] Testable properties extracted
- [ ] description.md written
- [ ] abstract.md written
- [ ] citations.md written
- [ ] metadata.json written
- [ ] Reconcile skill invoked
- [ ] papers/index.md updated
- [ ] Provenance stamped on notes.md
- [ ] No temp files left behind

---

## Output

All papers produce: `papers/Author_Year_Title/` containing `notes.md`, `facts.jsonl`, `second_reading/`, `metadata.json`, `description.md`, `abstract.md`, `citations.md`, `pngs/`, and an updated `papers/index.md` entry.

Papers >300 pages also produce either:
- `chapters/` — chapter-aligned mode (preferred for monographs and other works with a clear chapter structure). One `chapter-{TAG}.md` per chunk worker; `notes.md` is a navigation surface that links to them.
- `chunks/` — fixed-page fallback mode (used when no chapter structure is detectable). One `chunk-START-END.md` per 50-page span; `notes.md` synthesises across them.

When done:
```
Done - created papers/[dirname]/
  - index.md updated
  - Reconciliation: [summary]
  - Numeric verification: N checked, M corrected, K not reported, J unverified
  - Numeric gate: [clean | N findings reported below]
  - Identity: [MATCH | confirmed by eye | warnings]
  - Second reading: [N numbers, N confirmed, N open, N derived | pending]
  - Notes check: [N corrections, N applied, N rejected, N open | pending]
```

The numeric lines are **required**, including when `J` is zero. A run that omits them
has not demonstrated that Steps 3.6, 3.7, and 6.5 happened, and the caller cannot tell
a verified paper from an unverified one after the fact.

Then provide a brief **usefulness assessment** in the conversation (not a file):

```
## Usefulness to This Project

**Rating:** [High/Medium/Low/Marginal]
**What it provides:** [concrete takeaways]
**Actionable next steps:** [what to implement or investigate]
**Skip if:** [when this paper isn't relevant]
```

---

Do NOT:
- **Write any number you did not read off a page image in this run** — this is the single most damaging thing this skill can do
- **Invent a value to fill a mandatory table cell** — write `not reported`
- **Write a number without its page citation**, or plan to add citations afterwards
- **Adjust a number to agree with the paper's narrative or another table** — report the discrepancy instead
- **Introduce a number in `description.md` or `abstract.md` that is not already in `notes.md`**
- **Answer the second reader's questions yourself**, or show the second reader your values
- **Skip Step 3.55, 3.6, 3.7, 6.5, or 6.6**, or report a paper as done without the numeric counts
- Delete page images or chunk reports
- Output findings to conversation instead of files
- Skip index.md update (Step 8) or reconcile (Step 7)
- Write ANY temp files to `papers/` root
- Use `cp` instead of `mv` for the source PDF
