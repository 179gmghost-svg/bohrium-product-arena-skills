# Academic Language Polishing (`academic-language-polishing`)

A zero-dependency, dual-channel (Minimal-Edit Polishing + Deterministic Semantic Conservation Audit) Agent Skill for Bohrium Product Arena Challenge `product-arena-02-7051d92d` (写作02｜学术语言润色).

## Core Capabilities

1. **Structure-Preserving Preprocessing (`scripts/preprocess_manuscript.py`)**:
   - Auto-detects and parses **Plain Text**, **Markdown**, and **LaTeX** (`.txt`, `.md`, `.tex`) with encoding fallback (`utf-8-sig` -> `utf-8` -> `gb18030` -> `latin-1`).
   - Preserves LaTeX preambles, display equations, tables, code fences, headings, and comments verbatim in a `layout_map` so exported manuscripts remain directly compilable/usable.
   - Splits English and Chinese prose into sentence units without breaking `Fig.`, `Eq.`, `et al.`, decimals, or inline math.
   - Extracts and locks protected tokens (math, `\cite{}`/`[1]`/author-year citations, `\ref{}`/Figure/Table cross-refs, numbers + physical units, standalone numbers), tracks abbreviation first-use expansion, and flags candidate terminology drift.

2. **Deterministic Semantic Conservation & Consistency Audit (`scripts/audit_polishing.py`)**:
   - **Hedge Conservation & Negation Scope**: Built-in EN + ZH 3-tier hedge lexicon detects unintended claim escalation (e.g., `may -> proves`, `可能 -> 证明`), weakening, correlation-to-causation shifts, and negation scope/polarity changes.
   - **Zero-Tampering Verification**: Verifies 100% multiset preservation of all numbers, units, formulas, citations, and cross-references.
   - **Terminology & Abbreviation Hygiene**: Scans the full revised manuscript for remaining non-canonical term aliases, unexpanded first-use abbreviations, or premature abbreviation usage.
   - **Minimal-Edit & Auditability Checks**: Computes character/token edit ratios and ensures every modified sentence has verbatim `original`, valid `edit_type`, substantive `reason`, and valid `risk_flag`.
   - **Harbor Contract Validation**: Validates `/app/output/result.json` against `case_id` and all `output_contract` fields declared in `/input/case.json`.

3. **Multi-Format Deliverable Export (`scripts/export_polished.py`)**:
   - Reconstructs `polished_manuscript.<ext>` (`.tex` / `.md` / `.txt`).
   - Exports `change_log.md`, `change_log.csv`, `change_log.json`, `glossary_and_abbreviations.md`, `human_review_checklist.md`, and Harbor-compliant `result.json`.

## Dependencies

- **Python 3.9+ standard library only** (zero third-party packages, no internet access required).

## Directory Structure

```text
product-arena-02-7051d92d/
├── SKILL.md                                  # Agent workflow & Harbor runtime orchestration
├── README.md                                 # Documentation, usage, self-test & limitations
├── GITHUB_URL.txt                            # Repository submission URL
├── scripts/
│   ├── preprocess_manuscript.py              # Segmentation, token locking & glossary extraction
│   ├── audit_polishing.py                    # Deterministic hedge/token/term/contract auditor
│   └── export_polished.py                    # Manuscript reconstruction & multi-format exporter
├── references/
│   └── polishing_rules_and_hedging.md        # Register norms, Chinglish patterns & hedge tiers
└── examples/
    └── minimal_example.md                    # Illustrative end-to-end example (non-eval)
```

## Quick Self-Test Commands

```bash
# 1. Preprocess a manuscript
python3 scripts/preprocess_manuscript.py \
  --input <manuscript.tex> \
  --output-dir /tmp/polish_work \
  --format auto

# 2. Audit edits.json against protected tokens and hedge conservation
python3 scripts/audit_polishing.py \
  --sentences /tmp/polish_work/sentences.json \
  --protected /tmp/polish_work/protected_tokens.json \
  --edits /tmp/polish_work/edits.json \
  --output /tmp/polish_work/audit_report.json

# 3. Export polished manuscript, change logs, glossary, and Harbor result.json
python3 scripts/export_polished.py \
  --sentences /tmp/polish_work/sentences.json \
  --edits /tmp/polish_work/edits.json \
  --audit /tmp/polish_work/audit_report.json \
  --output-dir /tmp/polish_out \
  --case-json <optional_case.json>

# 4. Final Harbor contract verification
python3 scripts/audit_polishing.py \
  --sentences /tmp/polish_work/sentences.json \
  --protected /tmp/polish_work/protected_tokens.json \
  --edits /tmp/polish_work/edits.json \
  --output /tmp/polish_work/final_audit.json \
  --result-json /tmp/polish_out/result.json \
  --case-json <optional_case.json>
```

## Scope, Limitations & Maintenance

- **Scope**: Sentence-level academic language polishing across journal papers, theses, grant proposals, peer-review rebuttals, and English abstracts in plain text, Markdown, and LaTeX.
- **Non-Trigger Boundaries**: Will not rewrite texts during pure Q&A, literature summarization, or data analysis tasks.
- **Limitations**:
  - Lexicon-based hedge auditing catches explicit modal/verb/adverb strength shifts and negation counts, while subtle pragmatic nuances still benefit from human author sign-off via `human_review_checklist.md`.
  - Complex custom LaTeX macros that expand into prose are preserved verbatim to avoid breaking compilation.
  - Binary formats (`.docx`, `.pdf`) should first be extracted to Markdown/text/LaTeX before running this pipeline.
