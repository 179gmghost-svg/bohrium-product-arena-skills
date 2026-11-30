---
name: nanopublication-extractor
description: Extract atomic, truth-evaluable scientific Nanopublications from research papers (PDF, Markdown, JSON, XML/JATS, TXT), bind minimal verbatim evidence spans with exact paragraph/page locations and full source metadata, validate against a controlled RO/CiTO/OBI/SIO relation vocabulary and source alignment rules, and export deterministic W3C TriG RDF (4-graph with SHA-256 Trusty URIs), JSON-LD, Markdown audit reports, and Harbor-compliant result.json. Use whenever a task requires decomposing paper conclusions into fine-grained verifiable assertions, auditing assertion-evidence alignment, or producing machine-readable Nanopublication structures. Do not use for fabricating missing metadata, guessing values from unreadable scanned images without OCR, or dumping unsplit summaries into single assertion fields.
---

# Nanopublication Extractor (`nanopublication-extractor`)

This skill implements an auditable, deterministic pipeline for converting scientific texts into **W3C Nanopublications** (4-graph structure: `Head`, `Assertion`, `Provenance`, `PublicationInfo`) that satisfy four core quality criteria:
1. **Atomic granularity (拆得细)**: Decompose compound conclusions into single, independently truth-evaluable propositions while preserving experimental conditions and quantitative bounds.
2. **Minimal verbatim evidence alignment (对得上)**: Bind every assertion to the shortest verbatim quote in the indexed source paragraph with exact location (`paragraph_id`, `page`, `section`, `char_start`, `char_end`, `figure_or_table`) and distinguish `direct_evidence` from `indirect_inference`.
3. **Complete provenance traceability (追得回)**: Preserve verifiable paper metadata (`doi`, `title`, `authors`, `year`, `version`, `source_file`, `source_sha256`), marking missing fields honestly as `"unreported"` rather than fabricating values.
4. **Machine-readable export (读得懂)**: Validate deterministically and export W3C TriG 1.1 RDF (`.trig` with SHA-256 Trusty-style URIs), JSON-LD (`.jsonld`), human-auditable Markdown report (`.md`), and Harbor `/app/output/result.json`.

---

## Bundled Resources & Script Paths

Resolve `SKILL_DIR` to the directory containing this `SKILL.md` (under Harbor, `/skills/weekly-skill`). All scripts use **Python 3 standard library only** (zero third-party pip installs required):

- `scripts/prepare_source.py` — Parses PDF/JSON/Markdown/XML/TXT into paragraph-indexed JSON with SHA-256 hash and extracted metadata; detects scanned PDFs (`needs_ocr: true`).
- `scripts/validate_nanopubs.py` — Deterministic quality gate checking atomicity, controlled vocabulary compliance, verbatim quote alignment, 4-graph/metadata completeness, duplicates/conflicts, and Harbor `result.json` contract.
- `scripts/export_nanopubs.py` — Deterministic exporter producing `nanopublications.trig`, `nanopublications.jsonld`, `nanopublications_report.md`, and Harbor `result.json` with built-in TriG syntax verification.
- `references/relation_vocabulary.json` — Controlled scientific relation vocabulary mapped to RO, CiTO, OBI, and SIO ontology URIs, with directionality and conflict pairs.
- `references/nanopub_schema_and_guide.md` — Complete field dictionary, atomic decomposition rules, direct vs. indirect rubric, confidence rubric, and Harbor contract specification.

---

## Harbor Execution Workflow

Follow these steps strictly in order. Work inside `/app/work` and write final deliverables to `/app/output`.

### Step 1: Inspect Input & Problem Boundaries
1. Read `/input/case.json` and `/input/task.md` in full.
2. Identify:
   - `case_id` and any required `output_contract` fields from `/input/case.json`.
   - Exact source material paths in `/input/` (read actual files; never assume content from labels).
   - Specific focus questions, target sections, or constraints in `/input/task.md`.
3. Ensure `/app/work` and `/app/output` exist (`mkdir -p /app/work /app/output`).

### Step 2: Index Source Material & Extract Verifiable Metadata
Run `prepare_source.py` on each source file in `/input/`:

```bash
python3 "${SKILL_DIR}/scripts/prepare_source.py" \
  --input "/input/<source_file>" \
  --output "/app/work/source_index.json" \
  --case-json "/input/case.json"
```

Inspect `/app/work/source_index.json`:
- Check `needs_ocr`: If `true`, the PDF lacks a usable text layer. Use the container's `pdf-render-tool` + `ocr-tool` to recover text before indexing; if OCR is unavailable or fails on specific pages, record those pages in `uncertainty.extraction_limits` and set final `status` to `"partial"` or `"unverifiable"`.
- Check `source_metadata` and `unreported_metadata`: Verify `doi`, `title`, `authors`, `year`, `version`. If any field is absent from the source text, keep it as `"unreported"` (or `[]` for authors) — **never invent a DOI, author, or year**.

### Step 3: Decompose Conclusions into Atomic Assertions
Consult `${SKILL_DIR}/references/nanopub_schema_and_guide.md` and `${SKILL_DIR}/references/relation_vocabulary.json` before drafting `/app/work/candidate_nanopubs.json`:

1. **Split compound propositions**: Separate coordinated findings, multi-metric comparisons, and multi-step causal chains into individual Nanopublications (1 proposition = 1 Nanopublication).
2. **Preserve conditions & quantitative values**: Put temperature, solvent, pH, dataset, sample size, baseline, or cohort qualifiers in `assertion.conditions`, and exact reported metrics/p-values in `assertion.quantitative_value`.
3. **Check subject/object directionality**: Convert passive phrasing (*"Y was suppressed by X"*) into canonical directed triples (`subject: "X"`, `predicate: "decreases"`, `object: "Y"`).
4. **Map predicates to controlled vocabulary**: Choose `assertion.predicate` strictly from `references/relation_vocabulary.json` (e.g., `increases`, `decreases`, `causes`, `inhibits`, `activates`, `catalyzes`, `prevents`, `has_no_significant_effect_on`, `correlates_positively_with`, `outperforms`, `exhibits_property`, `supports`, `refutes`, `contradicts`, `confirms`).
5. **Bind minimal verbatim evidence**: Copy the shortest sufficient **verbatim** substring from `/app/work/source_index.json` into `provenance.evidence_quote`, and set `provenance.location` (`paragraph_id`, `page`, `section`, `figure_or_table`).
6. **Distinguish direct vs. indirect & justify confidence**:
   - `direct_evidence`: Explicitly measured, tested, or stated in the quoted text.
   - `indirect_inference`: Hedged (*"suggests"*, *"may"*), synthesized across sentences/figures, or dependent on visual figure trends.
   - Always fill `provenance.confidence` (`high` / `medium` / `low`) and a concrete `provenance.confidence_basis`.

Save an honest partial draft early to `/app/work/candidate_nanopubs.json` (wrapped in the Harbor `result.json` structure with `case_id`, `status`, `status_reason`, `sources`, `uncertainty`, and `change_records`).

### Step 4: Deterministic Quality Validation & Iterative Repair
Run `validate_nanopubs.py` with `--strict`:

```bash
python3 "${SKILL_DIR}/scripts/validate_nanopubs.py" \
  --nanopubs "/app/work/candidate_nanopubs.json" \
  --source-index "/app/work/source_index.json" \
  --case-json "/input/case.json" \
  --output "/app/output/validation_report.json" \
  --strict
```

Inspect `/app/output/validation_report.json`:
- Fix every **error** (e.g., `NON_ATOMIC_OVERBROAD_STATEMENT`, `COMPOUND_CLAUSE_DETECTED`, `INVALID_PREDICATE`, `EVIDENCE_NOT_FOUND_IN_SOURCE`, `EVIDENCE_LOCATION_MISMATCH`, `UNGROUNDED_SUBJECT`, `DOI_OMITTED_DESPITE_PRESENT_IN_SOURCE`, `MISSING_OUTPUT_CONTRACT_FIELD`).
- Review every **warning** (`HEDGING_VS_HIGH_DIRECT_CONFIDENCE`, `EVIDENCE_QUOTE_NOT_MINIMAL`, `DUPLICATE_ASSERTION`, `CONFLICTING_ASSERTION_DETECTED`).
  - Remove accidental duplicates.
  - For genuine source contradictions, keep both evidenced assertions and document them in `uncertainty.conflicts`.
- Log each repair round in `change_records` and re-run `validate_nanopubs.py --strict` until `passed: true` (or until remaining blockers are genuine source limitations documented in `uncertainty` with `status: "partial"`).

### Step 5: Deterministic Export & Final Harbor Output
Run `export_nanopubs.py` to generate W3C TriG, JSON-LD, Markdown traceability report, and final `/app/output/result.json`:

```bash
python3 "${SKILL_DIR}/scripts/export_nanopubs.py" \
  --input "/app/work/candidate_nanopubs.json" \
  --source-index "/app/work/source_index.json" \
  --validation-report "/app/output/validation_report.json" \
  --case-json "/input/case.json" \
  --output-dir "/app/output" \
  --write-result-json "/app/output/result.json"
```

Finally, re-validate `/app/output/result.json` itself with `validate_nanopubs.py --strict` to confirm the final deliverable passes every check and satisfies `/input/case.json`'s `output_contract`.

---

## Exception & Boundary Handling

- **Unreported metadata**: Set to `"unreported"` (or `[]` for authors) and list under `uncertainty.unreported_metadata`.
- **Cross-figure / table evidence**: Record `location.figure_or_table`, set `evidence_type: "indirect_inference"`, lower `confidence` if raw values are absent from text, and explain in `uncertainty.extraction_limits`.
- **Unsupported or unanswerable claims**: Never fabricate assertions or quotes. Document unverified items in `uncertainty.unverified_claims`.
- **Missing or unreadable inputs**: Set `status: "rejected"` or `"unverifiable"` with exact cause in `status_reason` and `uncertainty`.
