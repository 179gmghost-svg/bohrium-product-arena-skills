# Translation Rubric, Data Schemas & Exception Decision Tree

This reference document defines the exact schemas, conventions, tagging rules, and Harbor output contract used by `literature-translation-verified`.

---

## 1. Segment Alignment Convention (`segments.json`)

Every extracted unit receives a deterministic, zero-padded `seg_id` (`S001`, `S002`, ...) in reading order.

```json
{
  "metadata": {
    "source_path": "/input/paper.pdf",
    "source_format": "pdf",
    "extractor": "pymupdf",
    "total_segments": 42,
    "total_pages": 6
  },
  "extraction_diagnostics": {
    "empty_or_scanned_pages": [],
    "possible_multicolumn_pages": [2, 3],
    "ocr_pages": [],
    "warnings": []
  },
  "segments": [
    {
      "seg_id": "S001",
      "order": 1,
      "section": "Title",
      "segment_type": "title",
      "page": 1,
      "line_start": 1,
      "line_end": 1,
      "source_text": "High-Efficiency Photocatalytic CO2 Reduction over Cu-Doped TiO2 Nanosheets",
      "protected_text": "High-Efficiency Photocatalytic CO2 Reduction over Cu-Doped TiO2 Nanosheets",
      "protected_tokens": {},
      "extracted_anchors": {
        "numbers_units": [],
        "formulas": ["CO2", "TiO2"],
        "citations": [],
        "figure_table_refs": [],
        "negation_qualifiers": []
      },
      "flags": []
    }
  ]
}
```

### Alignment Rules
1. **Strict 1-to-1 Bijection**: Every `seg_id` in `segments.json` must appear **exactly once** in `translations.json` in the exact same order.
2. **Cross-Page / Cross-Column Sentences**: If PDF extraction splits one sentence across two segments (e.g., `S014` on Page 2 and `S015` on Page 3), keep both `seg_id`s intact. Translate each segment in place without silently deleting `S015`, and note `"Continues from S014"` in `translation_rationale`.
3. **Segment Types**: `title`, `heading`, `abstract`, `body`, `caption`, `table`, `formula_block`, `reference`, `footnote`.

---

## 2. Glossary Format Specification (`glossary_candidates.json` & `glossary_locked.json`)

```json
{
  "metadata": {
    "source_path": "/input/paper.pdf",
    "version": "1.0",
    "status": "locked"
  },
  "terms": [
    {
      "term_id": "T001",
      "source_term": "metal-organic framework",
      "variants": ["metal-organic frameworks", "MOF", "MOFs"],
      "target_term": "金属有机框架",
      "accepted_target_variants": ["MOF"],
      "lock_status": "locked",
      "frequency": 14,
      "first_seg_id": "S001",
      "sections": ["Title", "Abstract", "Body", "Caption", "Conclusion"],
      "notes": "First mention: 金属有机框架（MOF）；subsequent mentions may use 金属有机框架 or MOF."
    }
  ]
}
```

### Glossary Enforcement Rules
- `lock_status` values:
  - `"locked"`: Strictly enforced by `verify_translation.py`. Every segment whose `source_text` contains `source_term` (or a listed `variant`) MUST contain `target_term` (or an entry in `accepted_target_variants`).
  - `"candidate"`: Auto-extracted suggestion not yet locked; skipped by strict enforcement.
  - `"ignored"`: Non-technical phrase or excluded item.
- **Cross-Section Uniformity**: Titles, abstracts, figure/table captions, body paragraphs, and conclusions are checked with equal strictness.

---

## 3. Translation File Schema (`translations.json`)

```json
{
  "metadata": {
    "source_path": "/input/paper.pdf",
    "target_language": "zh-CN",
    "glossary_used": "/app/work/glossary_locked.json"
  },
  "change_records": [
    {
      "iteration": 1,
      "seg_id": "S008",
      "issue_category": "glossary_violation",
      "change_summary": "Unified '金属有机骨架' -> '金属有机框架' per locked glossary T001."
    }
  ],
  "segments": [
    {
      "seg_id": "S001",
      "target_text": "铜掺杂 TiO2 纳米片上的高效光催化 CO2 还原",
      "translation_rationale": "应用锁定术语 T001（photocatalytic -> 光催化）、T002（nanosheets -> 纳米片）；保留化学式 CO2、TiO2。",
      "confidence": "high",
      "unverified_notes": []
    }
  ]
}
```

---

## 4. Untranslated & Low-Confidence Tagging Rules

Never hide translation uncertainty behind fluent guesswork. Use standardized inline markers:

| Tag | When to Use | Verification Behavior |
|---|---|---|
| `[UNVERIFIED: <reason>]` | Ambiguous phrasing, OCR noise, truncated source sentence, or uncertain domain term without context | Automatically collected into `human_review_checklist` (warning, not fatal error) |
| `[UNTRANSLATED: <reason>]` | Image-only formula/table, corrupted/unreadable scan page, or intentionally kept raw reference | Exempt from empty-translation error when reason is provided; automatically added to `human_review_checklist` |

---

## 5. Exception Handling Decision Tree

```text
Input Received (/input/case.json or source file)
 ├── Source is PDF?
 │    ├── Extract with PyMuPDF -> pypdf -> pdftotext
 │    ├── Any page has < 30 extracted chars?
 │    │    ├── YES: Text layer missing (scanned / image-only page)
 │    │    │    ├── OCR tools (pdftoppm + tesseract) available AND --enable-ocr set?
 │    │    │    │    ├── YES -> Run OCR, tag segments `ocr_derived` + `[UNVERIFIED: OCR]`
 │    │    │    │    └── NO  -> Do NOT fabricate text; emit `[UNTRANSLATED: missing text layer on page N]`
 │    │    │    │               and set overall status = `partial` (or `cannot_determine` if all pages empty)
 │    │    └── NO -> Check column layout heuristic; flag `possible_multicolumn_pages` if 2-column detected
 ├── Source has image-only figures/tables/formulas?
 │    └── Translate captions/headers; mark visual-only bodies `[UNTRANSLATED: image-only content]` -> `partial`
 ├── Source paragraph truncated mid-sentence?
 │    └── Translate only present text; append `[UNVERIFIED: source truncated]` -> `partial`
 ├── Source mixes languages (e.g., EN + ZH / DE / FR)?
 │    └── Preserve target-language spans & proper nouns; log language mix in `translation_rationale` -> `success`
 └── Source file missing or empty?
      └── Do NOT invent content; emit `status: "cannot_determine"` with explicit blocker in `uncertainty`
```

---

## 6. Harbor `output_contract` Field Dictionary (`/app/output/result.json`)

Every Harbor run MUST write `/app/output/result.json` containing:

| Field | Type | Requirement |
|---|---|---|
| `case_id` | string | Copied verbatim from `/input/case.json` (or `"standalone"` if run outside Harbor). |
| `status` | string | One of `"success"`, `"partial"`, `"cannot_determine"`, `"refused"`, `"failed"`. |
| `sources` | array | Exact input files/pages/sections read, with extraction method and segment counts. |
| `uncertainty` | array | Explicit list of unverified spans, OCR/image limits, missing text layers, or unresolved ambiguities. |
| `change_records` | array | Iteration log recording verification issues detected and fixes applied before final export. |
| `glossary` | array | Locked terminology table applied across the entire document. |
| `bilingual_segments` | array | Complete 1-to-1 aligned list of `{seg_id, section, page, source_text, target_text, translation_rationale, confidence, flags}`. |
| `verification_summary` | object | Quantitative audit metrics from `verify_translation.py` (`segment_coverage_rate`, `glossary_consistency_rate`, `number_unit_retention_rate`, `formula_retention_rate`, `citation_retention_rate`, `error_count`, `warning_count`). |
| `human_review_checklist` | array | Actionable list of items requiring human confirmation (`seg_id`, `category`, `reason`, `recommended_action`). |
| `artifacts` | object | Paths to generated companion files (`/app/output/bilingual_review.md`, `/app/output/bilingual_structured.json`, `/app/output/verification_report.json`). |
| *(dynamic contract fields)* | any | Any additional keys declared in `/input/case.json` -> `output_contract` are automatically populated/mapped by `export_bilingual.py` and verified by `verify_translation.py`. |
