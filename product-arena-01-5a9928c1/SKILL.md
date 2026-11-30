---
name: literature-translation-verified
description: >-
  Verifiable, terminology-locked scientific literature translation workflow for
  research papers (PDF, Markdown, TXT, JSON). Trigger when asked to translate
  academic papers, abstracts, sections, figures/tables, or scientific excerpts
  into bilingual aligned outputs with enforced glossary consistency, 1-to-1
  segment coverage, formula/number/unit/citation preservation, negation and
  qualifier checks, and structured audit reports. Built for Harbor execution
  (/input/case.json, /input/task.md -> /app/output/result.json) and standalone
  scientific reading tasks. Does not fabricate missing text from unreadable
  scans or invent citations/data.
---

# Verifiable Scientific Literature Translation (`literature-translation-verified`)

This skill turns raw scientific literature (PDF, Markdown, plain text, or structured JSON) into a **verifiable, terminology-locked, segment-aligned bilingual deliverable** backed by deterministic Python verification scripts.

## Core Guarantees (Addressing the 4 Key Scientific Translation Failure Modes)

1. **Terminology Stability (术语稳)**: Extract domain terms first, lock a single canonical translation per term before drafting, and run deterministic regex verification across Title, Abstract, Body, Captions, Tables, and Conclusion.
2. **Segment Completeness (段落全)**: Assign stable `seg_id`s (`S001`, `S002`, ...) with page and section anchors; verify 100% 1-to-1 coverage (zero dropped segments, zero duplicates, zero reordering).
3. **Factual & Relational Fidelity (关系准)**: Protect and verify every number, SI unit, LaTeX/inline formula, figure/table label, citation marker (`[1]`, `(Author, Year)`), and high-risk negation/qualifier (`not`, `never`, `only`, `may`, `suggests`, `unless`, `at least`, `up to`).
4. **Full Verifiability (可核验)**: Every translated segment links back to its exact `seg_id`, page, and section anchor, states its translation rationale/term basis, and explicitly tags uncertain or untranslatable spans (`[UNVERIFIED]`, `[UNTRANSLATED]`) in a dedicated Human Review Checklist.

---

## Script Locations

Resolve all bundled scripts relative to this `SKILL.md` directory (in Harbor runtime, typically `/skills/weekly-skill/`):

- `scripts/extract_and_segment.py`: Extracts text from PDF/MD/TXT/JSON, handles multi-column & hyphenation heuristics, detects OCR/text-layer boundaries, outputs `segments.json` and `glossary_candidates.json`.
- `scripts/verify_translation.py`: Deterministically audits alignment, locked glossary adherence, numbers/SI units, formulas, figure/table/citation retention, negation/qualifier risks, and Harbor `result.json` schema compliance.
- `scripts/export_bilingual.py`: Exports auditable bilingual Markdown (`bilingual_review.md`), structured bilingual JSON (`bilingual_structured.json`), and Harbor-compliant `/app/output/result.json`.
- `references/translation_rubric_and_schema.md`: Full specification for glossary schema, `seg_id` alignment rules, `[UNVERIFIED]` tagging, exception decision tree, and Harbor `output_contract`.

---

## End-to-End Execution Workflow (Harbor & Standalone)

Keep execution lean and disciplined (within Harbor's 64-request / 900-second budget). Save honest partial deliverables early and iterate only on verified defects.

### Step 1: Inspect Inputs & Task Boundaries
1. Read `/input/case.json` and `/input/task.md` (or the user-specified input file in standalone mode).
2. Identify:
   - `case_id` and all required fields in `output_contract` (if present in `case.json`).
   - Exact translation scope (full paper, specific section/page range, target language, whether figures/tables/references are in scope).
   - Actual source file path(s) in `/input/` (never assume content from filenames or metadata labels—always inspect the real files).
3. Create working directory `/app/work` and output directory `/app/output`.

### Step 2: Run Deterministic Extraction & Segmentation
Run `extract_and_segment.py` on the source file (or directly on `/input/case.json`):

```bash
SKILL_DIR="/skills/weekly-skill"
python3 "${SKILL_DIR}/scripts/extract_and_segment.py" \
  --input /input/case.json \
  --out-dir /app/work
```
*(If a specific PDF/MD/TXT file is provided, pass `--input /input/<filename>`. If a PDF has pages with missing text layers, add `--enable-ocr` only when `tesseract` and `pdftoppm` are available, and inspect `extraction_diagnostics` in `/app/work/segments.json`.)*

Inspect `/app/work/segments.json` (`extraction_diagnostics`) immediately for:
- Empty/scanned pages (`empty_or_scanned_pages`)
- Dual-column layout warnings (`possible_multicolumn_pages`)
- Truncated or residual fragments (`flags: ["truncated_sentence"]`)
- Mixed-language segments (`flags: ["mixed_language"]`)

### Step 3: Build & Lock the Domain Glossary (`glossary_locked.json`)
1. Read `/app/work/glossary_candidates.json` alongside the Title, Abstract, and Section Headings from `/app/work/segments.json`.
2. Curate and save `/app/work/glossary_locked.json` by:
   - Setting `target_term` to the single canonical domain translation for each relevant scientific term, acronym, material, method, or metric.
   - Setting `lock_status` to `"locked"` for all enforced terms (and `"ignored"` for non-technical false positives).
   - Recording `accepted_target_variants` only when a defined abbreviation is explicitly acceptable after first mention (e.g., `["MOF"]` for `金属有机框架（MOF）`).
   - Adding any domain-critical terms present in the task instructions or captions that were not auto-extracted.
3. **Hard Rule**: Once locked, do NOT drift from `glossary_locked.json` anywhere in Title, Abstract, Body, Captions, Tables, or Conclusion.

### Step 4: Context-Aware Segment-by-Segment Translation
Translate every segment in `/app/work/segments.json` in exact `seg_id` order and save to `/app/work/translations.json` (see schema in `references/translation_rubric_and_schema.md`).

For long documents, translate in batches of 8–15 segments, carrying:
- The full `glossary_locked.json`
- The previous 1–2 translated segments as rolling context (for pronoun/coreference and cross-page continuity)

For **every** segment, enforce:
1. **Exact `seg_id` 1-to-1 mapping**: Never merge two `seg_id`s or drop a `seg_id`. If a sentence splits across two PDF pages/segments, translate each segment faithfully in place and note cross-segment continuation in `translation_rationale` (do not silently delete either `seg_id`).
2. **Literal Formula, Number, Unit, Label & Citation Preservation**:
   - Keep LaTeX/math formulas (`$...$`, `$$...$$`, chemical formulas) verbatim.
   - Preserve exact numeric values, ranges, significant figures, and SI units (`kJ/mol`, `nm`, `mA cm^-2`, `wt%`, `°C`, `K`).
   - Keep figure/table/equation numbers (`Fig. 1` -> `图 1`, `Table 2` -> `表 2`, `Eq. (3)` -> `式 (3)`) and citation markers (`[1]`, `[1–3]`, `(Smith et al., 2021)`) intact.
3. **Negation, Qualifier & Causal Fidelity**:
   - Explicitly preserve every negation (`not`, `never`, `without`, `cannot`, `neither...nor`, `unless`, `rather than`) and epistemic/scope qualifier (`only`, `at least`, `up to`, `may`, `might`, `suggests`, `not statistically significant`, `in vitro`). Never turn a hedged hypothesis into an asserted fact.
4. **Honest Uncertainty Tagging**:
   - If a span is ambiguous, OCR-corrupted, truncated, or refers to an unreadable image/formula, append `[UNVERIFIED: <brief reason>]` inline or use `[UNTRANSLATED: <reason>]` and set `confidence: "low"` so it automatically enters the Human Review Checklist.
5. **Translation Rationale**:
   - Populate `translation_rationale` with concise justification: which locked terms were applied, how tricky syntax/coreference/negation was resolved, and any source anchor notes.

*(Budget safeguard: Write `/app/work/translations.json` early after the first full pass so partial progress is always persisted on disk.)*

### Step 5: Deterministic Verification & Self-Iteration Loop
Run `verify_translation.py` with `--strict`:

```bash
python3 "${SKILL_DIR}/scripts/verify_translation.py" \
  --segments /app/work/segments.json \
  --translation /app/work/translations.json \
  --glossary /app/work/glossary_locked.json \
  --out-report /app/work/verification_report.json \
  --strict
```

Review `/app/work/verification_report.json`:
- If `error_count > 0` (missing/duplicate/reordered `seg_id`, glossary drift, dropped numbers/units/formulas/citations, or unreflected strong negation):
  1. Fix ONLY the flagged segments in `/app/work/translations.json` (and record what was fixed in `change_records`).
  2. Re-run `verify_translation.py` until `error_count == 0` (typically 1–2 repair passes; cap at 3 passes to protect budget).
- Review all `warning` items and `human_review_checklist` entries: fix genuine issues and retain legitimate caveats (e.g., OCR noise, image-only tables) for human confirmation.

### Step 6: Export Bilingual Artifacts & Harbor `result.json`
Run `export_bilingual.py` to generate all final deliverables under `/app/output/`:

```bash
python3 "${SKILL_DIR}/scripts/export_bilingual.py" \
  --segments /app/work/segments.json \
  --translation /app/work/translations.json \
  --glossary /app/work/glossary_locked.json \
  --verification /app/work/verification_report.json \
  --case-json /input/case.json \
  --out-md /app/output/bilingual_review.md \
  --out-json /app/output/bilingual_structured.json \
  --out-result /app/output/result.json
```

Finally, run one last contract verification check on `/app/output/result.json`:

```bash
python3 "${SKILL_DIR}/scripts/verify_translation.py" \
  --segments /app/work/segments.json \
  --translation /app/work/translations.json \
  --glossary /app/work/glossary_locked.json \
  --case-json /input/case.json \
  --result-json /app/output/result.json \
  --out-report /app/output/verification_report.json
```

---

## Exception Handling Policy

Never silently skip, hallucinate, or fabricate missing scientific content. Follow the decision rules below (full decision tree in `references/translation_rubric_and_schema.md`):

| Exception Condition | Required Action | Output Status |
|---|---|---|
| **PDF lacks text layer (scanned PDF)** | Attempt OCR (`--enable-ocr` via `pdftoppm` + `tesseract`) if available and tag segments `ocr_derived` + `[UNVERIFIED: OCR]`. If OCR is unavailable or output is illegible, do NOT invent text; record affected pages in `uncertainty` and `human_review_checklist`. | `partial` (if some pages readable) or `cannot_determine` (if entire file unreadable) |
| **Dual-column or broken PDF reading order** | Use PyMuPDF block sorting; if reading order remains ambiguous on specific pages, flag `possible_multicolumn_pages` in `uncertainty` and preserve raw segment boundaries with explicit page anchors. | `success` with warnings or `partial` |
| **Formulas, tables, or figures embedded as images** | Translate all readable captions/headers; insert `[UNTRANSLATED: image-only formula/table on Page X]` where visual text cannot be extracted, and log in `human_review_checklist`. | `partial` |
| **Truncated / incomplete source paragraphs** | Translate only the present text verbatim without guessing missing clauses; append `[UNVERIFIED: source truncated]` and record the exact `seg_id` in `uncertainty`. | `partial` |
| **Mixed-language source text** | Preserve already-target-language passages or proper nouns as appropriate, note the language switch in `translation_rationale`, and verify terms against the locked glossary. | `success` |
| **Unparseable or corrupted references** | Keep raw reference strings verbatim under `segment_type: "reference"`, mark `[UNVERIFIED: malformed reference]`, and do not fabricate DOIs, authors, or years. | `partial` or `success` with warnings |

---

## Final Delivery Checklist
Before finishing any run, confirm:
- [ ] `/app/output/result.json` exists, is valid UTF-8 JSON, includes `case_id`, `status`, `sources`, `uncertainty`, `change_records`, and every field required by `case.json`'s `output_contract`.
- [ ] `/app/output/bilingual_review.md` and `/app/output/bilingual_structured.json` contain 100% aligned `seg_id`s, locked glossary table, rationales, and Human Review Checklist.
- [ ] `/app/output/verification_report.json` shows `error_count == 0` (or honestly reports unresolved environment/source blockers with `status: "partial"` or `"cannot_determine"`).
