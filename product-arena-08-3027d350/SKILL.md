---
name: scientific-pdf-document-parser
description: Evidence-anchored scientific PDF document parsing workflow for born-digital, multi-column, complex-table, formula-rich, and scanned/garbled research papers. Produces structured JSON/Markdown with page and bounding-box provenance, automated quality audits, and Harbor output_contract validation.
---

# Scientific PDF Document Parser

A deterministic, multi-stage scientific PDF parsing skill designed for high-fidelity extraction, reading-order reconstruction, complex table rebuilding, formula/sub-superscript preservation, scanned-page OCR with confidence auditing, and strict evidence traceability.

## When to Use

Trigger this skill whenever a task requires reading, parsing, extracting, structuring, translating, or verifying content from one or more scientific PDF files—especially papers with:
- Multi-column layouts (2-column / 3-column IEEE, Nature, ACS, Elsevier, arXiv) with spanning titles/abstracts, running headers/footers, footnotes, or cross-column/cross-page hyphenation
- Complex tables: bordered multi-level headers with merged cells (`rowspan`/`colspan`), borderless academic three-line tables (三线表), or cross-page continued tables (`Table N (continued)` / `续表`)
- Mathematical formulas, inline superscripts/subscripts (`CO_{2}`, `10^{-5}`), ligatures, Greek letters, and numbered display equations `(1)`
- Scanned image-only PDFs, low-resolution archival scans, or PDFs with broken ToUnicode / `(cid:N)` garbled font layers
- Edge cases: password-encrypted PDFs, corrupted files, mismatched PDF vs. printed page numbers, or missing/unreadable regions

## Core Principles (Zero-Hallucination & Evidence-First)

1. **Read actual inputs first**: Inspect `/input/case.json`, `/input/task.md`, and all actual files under `/input/` before making any plan. Never assume domain content or metadata from filenames or task labels.
2. **Evidence-anchored outputs**: Every extracted paragraph, heading, table, figure caption, equation, footnote, and reference MUST carry its exact `pdf_page` (1-based), `bbox` (`[x0, y0, x1, y1]`), `block_id`, `extraction_method`, and `confidence`.
3. **Honest uncertainty over guessing**: Never fabricate missing text, numbers, table cells, or unreadable symbols. Flag garbled regions, low-confidence OCR tokens (`conf < 60`), complex equations requiring visual check, and encrypted/corrupt inputs explicitly in `uncertainty` / `uncertainties` and `status`.
4. **Budget-aware save-early execution**: Under tight execution budgets (64 model requests / 900s), run the unified Python pipeline in a single shell pass to `/app/work/parsed/`, write an honest initial `/app/output/result.json` early, then refine targeted sections/tables/equations and re-validate.

## Bundled Scripts (relative to this skill directory)

| Script | Purpose |
|---|---|
| `scripts/inspect_pdf.py` | Pre-parse diagnostic: encryption/corruption check, text density, `(cid:N)`/PUA garble ratio, image coverage, line-gap column count, and per-page routing (`text_structured` / `hybrid_ocr` / `full_ocr`). |
| `scripts/parse_pdf.py` | Unified end-to-end parser: header/footer fingerprinting, table extraction & cross-page merging, XY-Cut spanning-block multi-column reading order, footnote separation, hyphenation/paragraph repair, section hierarchy, sub/superscript & numbered equation extraction, and automatic OCR fallback. Outputs `parsed.json`, `parsed.md`, and optional `crops/*.png`. |
| `scripts/table_extractor.py` | Bordered lattice (`colspan`/`rowspan`) + borderless three-line academic table (三线表) + cross-page continuation merger outputting Markdown, HTML, and cell-coordinate JSON. |
| `scripts/formula_normalizer.py` | Character-level baseline-shift sub/superscript reconstruction (`^{...}` / `_{...}`), ligature normalization, and numbered display equation detection. |
| `scripts/ocr_engine.py` | 300 DPI rendering (`pypdfium2`/`pdftoppm`), OpenCV deskew + Otsu binarization, and Tesseract TSV word-level confidence auditing. |
| `scripts/verify_parse.py` | Automated quality auditor (char coverage vs raw layer, header/footer leakage, evidence anchoring, residual CID/ligatures) and `/app/output/result.json` `output_contract` validator. |
| `scripts/self_test.py` | Self-contained verification suite testing all parsing modules on synthetic scientific PDFs. |

## Standard Execution Workflow

### Step 1: Discover Inputs & Output Contract (1 turn)
Inspect `/input/case.json`, `/input/task.md`, and list all PDF/material files in `/input/`. Record:
- `case_id` and every required field in `output_contract`
- Exact PDF file path(s) and language (use `--ocr-lang chi_sim+eng` for Chinese/bilingual PDFs, `--ocr-lang eng` for English)

### Step 2: Diagnose & Parse in One Pass (1–2 turns)
Run the unified parser into `/app/work/parsed/<doc_stem>` (add `--render-flagged` if the task involves complex tables, equations, or scanned pages that benefit from visual crop inspection):

```bash
SKILL_DIR="/skills/weekly-skill"
python3 "$SKILL_DIR/scripts/parse_pdf.py" "/input/<file.pdf>" \
  --out-dir "/app/work/parsed/<doc_stem>" \
  --ocr-lang "eng" \
  --render-flagged
```

Immediately run the automated audit:
```bash
python3 "$SKILL_DIR/scripts/verify_parse.py" \
  --parsed "/app/work/parsed/<doc_stem>/parsed.json"
```

### Step 3: Inspect Audit Metrics & Handle Exceptions
Check the JSON output of `verify_parse.py` and `parsed.json -> inspection / uncertainties`:
- **`status == "unparseable_encrypted"`**: Report honest failure/partial status; do not guess content.
- **`status == "corrupt_pdf"` or `"empty_file"`**: Report exact error and exit cleanly with `status` explaining the failure.
- **`char_coverage_ratio < 0.80`**: Inspect raw `pdftotext -layout` or per-page `pdfplumber` output to locate dropped regions and supplement them with page/bbox provenance.
- **Scanned / Garbled pages (`ocr_pages` non-empty)**: Inspect `uncertainties` for `low_ocr_confidence` tokens. If a critical table or formula is inside a scanned/image region, inspect the rendered PNG crop in `/app/work/parsed/<doc_stem>/crops/` or re-run OCR at higher DPI / targeted crop.
- **Complex multi-line equations (`needs_visual_check: true`)**: Verify symbol fidelity against the rendered page crop; if any symbol cannot be confirmed, keep the verbatim extracted tokens and explicitly record the uncertainty.
- **Printed page vs. PDF page mismatch**: Always report `pdf_page` (1-based PDF index) and include `printed_page_label` when present in `parsed.json["printed_page_labels"]`.

### Step 4: Synthesize Task Answers & Write `/app/output/result.json` Early
Using `/app/work/parsed/<doc_stem>/parsed.json` and `parsed.md`:
1. Answer every requirement in `/input/task.md` strictly from verified parsed evidence.
2. Preserve verbatim wording, units, signs, and table row/column ownership.
3. Attach explicit provenance (`pdf_page`, `block_id`, `bbox`, `section_id`, `table_id`, or `equation_id`) to every key conclusion, extracted field, and table.
4. Explicitly list any `not_reported`, `unverifiable`, `low_confidence`, or `source_conflict` items under `uncertainty` rather than filling gaps by assumption.
5. Save `/app/output/result.json` containing `case_id`, ALL fields defined in `/input/case.json`'s `output_contract`, plus honest `status`, `sources`, `uncertainty`, and `change_records`.
6. Also export any human-readable deliverable requested by `task.md` (e.g., structured Markdown/JSON/HTML tables) into `/app/output/`.

### Step 5: Final Contract Validation
Before finishing, always validate `/app/output/result.json` against `/input/case.json`:
```bash
python3 "$SKILL_DIR/scripts/verify_parse.py" \
  --parsed "/app/work/parsed/<doc_stem>/parsed.json" \
  --result "/app/output/result.json" \
  --case "/input/case.json"
```
Fix any missing contract fields or schema mismatches before exiting.

## Reference Guides & Examples

- Detailed algorithms, heuristics, exception matrix, and schema definitions: `references/parsing-protocol.md`
- Minimal reproducible invocation & clearly labeled sample output: `examples/minimal_example.md`
