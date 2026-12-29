---
name: lint-paper
description: Check paper directories for completeness, format compliance, numeric provenance, and index consistency. Run on a single paper or --all for the entire collection.
argument-hint: "<papers/Author_Year_Title> or --all"
disable-model-invocation: false
---

# Lint Paper: $ARGUMENTS

Audit paper directories for completeness, format compliance, and numeric provenance. No AI needed — just file checks and grep.

## Step 0: Determine Mode

```bash
if [[ "$ARGUMENTS" == "--all" ]]; then
  ls -d papers/*/ | grep -v "papers/tagged" | sort
else
  paper_dir="$ARGUMENTS"
fi
```

## Step 1: Check Each Paper

For each paper directory, run all checks and collect results.

### Required Files

| File | Status |
|------|--------|
| `notes.md` | REQUIRED — run paper-reader if missing |
| `description.md` | REQUIRED — run paper-reader if missing |
| `abstract.md` | REQUIRED — must contain **both** an `## Original Text (Verbatim)` section and an `## Our Interpretation` section |
| `citations.md` | REQUIRED |
| `paper.pdf` or `pngs/` | REQUIRED — at least one source artifact must exist. Notes without a verifiable source are untrustworthy. |

These severities match the mechanical linter (`scripts/lint_paper_schema.py`), which
is the single source of truth (F3). `abstract.md` and `citations.md` are **required**,
not recommended — a paper folder missing either is incomplete and must not be cited.

### Format Checks

1. **Notes metadata**: Does `notes.md` have YAML frontmatter with at least `title:` and `year:`?
   ```bash
   head -8 "$paper_dir/notes.md" | grep -E "^title:|^year:"
   ```
   Missing → report as `NOTES_METADATA_MISSING`

2. **Tags**: Does `description.md` have YAML frontmatter with a `tags:` field?
   ```bash
   head -5 "$paper_dir/description.md" | grep "tags:"
   ```
   Missing → report as `UNTAGGED`

3. **Markdown link format**: Are cross-references in `notes.md` using real markdown links (`[Pretty Title](../Dir/notes.md)`) rather than legacy `[[wikilinks]]`?
   ```bash
   # Legacy wikilinks — these don't render on GitHub, must be converted
   grep -c '\[\[[A-Z][A-Za-z0-9_-]*_[0-9]\{4\}' "$paper_dir/notes.md"
   ```
   Found → report as `LEGACY_WIKILINKS` (convert to `[title](../Dir/notes.md)` — GitHub does not render `[[wikilinks]]` in repo files)

4. **Frontmatter validity**:
   - If `notes.md` has `---` delimiters, is the YAML valid?
   - If `description.md` has `---` delimiters, is the YAML valid?
   - Check that `---` appears on lines 1 and 3+ (not empty frontmatter)
   - Check that `title:` is present in `notes.md`
   - Check that `tags:` value is a list, not empty in `description.md`

5. **Cross-references section**: Does `notes.md` have `## Collection Cross-References`?
   ```bash
   grep -c "## Collection Cross-References" "$paper_dir/notes.md"
   ```
   Missing → report as `NOT_RECONCILED`

### Index Checks

6. **In index**: Is the paper listed in `papers/index.md` with a valid linked header?
   The header must be a markdown link to the paper's `notes.md`
   (`## [Pretty Title](Author_Year_ShortTitle/notes.md)␣␣(tags)`), not a bare
   directory name. A substring match on the directory name is too weak — it
   always matches inside the link target and cannot catch a malformed header,
   stale title, wrong link target, or missing two-space gap. Match structurally
   on the link target instead:
   ```bash
   dir="$(basename "$paper_dir")"
   # Linked header whose target resolves to THIS paper's notes.md:
   grep -E "^## \[.+\]\(${dir}/notes\.md\)" papers/index.md
   ```
   - No match → report as `NOT_INDEXED` (missing, or a malformed/bare-dirname header).
   - Confirm the link target file exists: `test -f "papers/${dir}/notes.md"`.
   - Confirm the two-space gap before the tag parenthesis (`](...)␣␣(tags)`),
     not a single space, when tags are present.

7. **Index description matches**: Does the description in `index.md` match `description.md`?
   Only check if both exist — flag `INDEX_STALE` if they differ.

### Source Artifact Checks

8. **Source artifact**: Does the paper have a PDF or page images?
   ```bash
   ls "$paper_dir/paper.pdf" "$paper_dir"/pngs/page-*.png 2>/dev/null | wc -l
   ```
   Zero → report as `NO_SOURCE_ARTIFACT` (notes without a verifiable source are untrustworthy — retrieve the PDF)

9. **Orphan PDF**: Is there a PDF in `papers/` root with a name matching this paper?
   ```bash
   ls papers/*.pdf 2>/dev/null
   ```
   Any root-level PDFs → report as `ORPHAN_PDF` (should have been moved by paper-reader)

10. **Page citations in notes**: Do findings in notes.md include page references?
    ```bash
    grep -c '(p\.[0-9]' "$paper_dir/notes.md"
    ```
    Zero → report as `NO_PAGE_CITATIONS` (re-read paper with updated paper-reader to add page provenance)

### Numeric Provenance Checks

11. **Numeric provenance**: Does every reported number trace to a page?

    ```bash
    PYTHON=$(command -v python3 || command -v python)
    "$PYTHON" scripts/check_numeric_provenance.py check "$paper_dir"
    ```

    This is a mechanical grep-class check — it reads only markdown, never the PDF or
    page images, and never calls an LLM. It exists because fabricated statistics are
    the highest-cost defect in the collection: a wrong effect size or p-value inverts a
    paper's conclusion and nothing downstream re-derives it from the source.

    Report each emitted code:

    | Code | Meaning | Fix |
    |------|---------|-----|
    | `NUMERIC_NO_PAGE` | data-bearing number with no page citation | re-read the paper and add provenance |
    | `PARAM_TABLE_NO_PAGE_COL` | quantitative table missing the Page column | re-read and add the column |
    | `PARAM_ROW_NO_PAGE` | quantitative row with an empty Page cell | source the row or mark it `not reported` |
    | `PAGE_OUT_OF_RANGE` | cites a page the source does not have | **suspected fabrication** — re-verify the number itself, not just the citation |
    | `TEMPLATE_PLACEHOLDER` | unfilled token such as a literal `*(p.N)*` | re-run paper-reader |
    | `NUMERIC_NOT_IN_NOTES` | number in `description.md`/`abstract.md` absent from `notes.md` | **suspected fabrication** — confirm on a page image or delete |

    `PAGE_OUT_OF_RANGE` and `NUMERIC_NOT_IN_NOTES` are the two fabrication signals.
    Surface them separately from the formatting codes — they mean a number may have
    entered the collection without ever being read off the paper.

    For `--all` mode, run once across the collection:

    ```bash
    "$PYTHON" scripts/check_numeric_provenance.py check --all --papers-dir papers/
    ```

### Second Reading Checks

12. **Second reading**: Did a different reader confirm every recorded number?

    ```bash
    ls "$paper_dir/facts.jsonl" 2>/dev/null
    uv run scripts/number_facts.py compare "$paper_dir"
    uv run scripts/number_facts.py prose "$paper_dir"
    ```

    These read only the recorded answers and corrections. They do not open the PDF.

    - No `facts.jsonl` → report as `NO_FACTS` (read before numbers were recorded; its
      numbers have never been checked by a second reader)
    - `compare` exits 1 → report as `SECOND_READING_OPEN`, with the count of open numbers
      (run `second-read`)
    - `prose` prints `NOTES_NOT_CHECKED` → report that code (no reader has compared the
      notes with the pages)
    - `prose` exits 1 for any other reason → report as `NOTES_CHECK_OPEN`, with the count

## Step 2: Report

### Single Paper Mode

```
Lint: papers/Author_Year_Title/
  ✓ notes.md
  ✓ description.md
  ✓ abstract.md
  ✗ citations.md — MISSING
  ✓ paper.pdf
  ✗ notes metadata — NOTES_METADATA_MISSING
  ✗ tags — UNTAGGED
  ✓ markdown-link format
  ✗ cross-references — NOT_RECONCILED
  ✓ indexed
```

### --all Mode

Group by status:

```
Lint: N papers checked

Complete (M papers):
  - Paper1, Paper2, ...

Issues found:

  MISSING notes.md (need paper-reader):
    - Paper3

  MISSING description.md (need paper-reader):
    - Paper4

  NOTES_METADATA_MISSING (need migrate_notes_frontmatter.py or re-run paper-reader):
    - Paper4a

  UNTAGGED (need tag-papers):
    - Paper5, Paper6, Paper7, ...

  NOT_RECONCILED (need reconcile):
    - Paper8, Paper9

  LEGACY_WIKILINKS (convert `[[Dir]]` → `[Pretty Title](../Dir/notes.md)`):
    - Paper10

  NOT_INDEXED (need generate-paper-index.py):
    - Paper11

  ORPHAN_PDF (unprocessed PDFs in papers/ root):
    - somefile.pdf

  SUSPECTED FABRICATION (numbers with no traceable source):
    PAGE_OUT_OF_RANGE:
      - Paper12/notes.md:88 - cites p.47 but the last page image is p.12
    NUMERIC_NOT_IN_NOTES:
      - Paper13/description.md:9 - numbers 0.42 appear nowhere in notes.md

  SECOND_READING_OPEN / NO_FACTS (numbers no second reader has confirmed):
    - Paper16 (3 open), Paper17

  NOTES_CHECK_OPEN / NOTES_NOT_CHECKED (statements no second reader has confirmed):
    - Paper18 (2 open), Paper19

  NUMERIC_NO_PAGE / PARAM_ROW_NO_PAGE (numbers lacking page provenance):
    - Paper14, Paper15
```

Then a summary line:
```
Summary: M complete, N issues across K papers
```

## Step 3: Authoritative mechanical gate (F3)

The grep checks above are a human-readable surface. The **binding completeness
verdict** comes from the mechanical linter, which is the single source of truth and
**exits non-zero (2)** when any paper in the collection is incomplete:

```bash
# Run from the collection root (the directory containing papers/).
uv run scripts/lint_paper_schema.py .
echo "exit=$?"   # 0 = clean, 2 = at least one paper is incomplete
```

A non-zero exit is a **hard blocker**: the wave is not complete and drafting must
not start until every paper passes. Treat this script's required-file and
`abstract.md` section rules as authoritative; this skill's tables mirror them.

## Do NOT:

- Modify any files (this is read-only audit)
- Read PDF content or page images
- Use AI/LLM features for the grep checks above (they are pure file/grep checks)
- Silence a numeric-provenance finding by removing the number's citation requirement — the fix is always to re-source the number from the paper
