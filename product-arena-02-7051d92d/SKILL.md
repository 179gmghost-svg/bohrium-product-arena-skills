---
name: academic-language-polishing
description: >
  Minimal-edit, semantics-preserving academic language polishing workflow for Chinese and English
  scientific manuscripts (journal articles, theses, grant proposals, peer-review rebuttals, and
  English abstracts) in plain text, Markdown, or LaTeX. Use whenever the user asks to polish,
  proofread, copyedit, de-Chinglish, unify terminology/abbreviations, or adjust academic register
  while preserving numbers, units, formulas, citations, figure/table references, and claim strength.
  Do NOT trigger for pure conceptual Q&A, literature summarization, fact lookup, data analysis,
  code debugging, or creative rewriting where the user did not ask to edit or polish a manuscript.
---

# Academic Language Polishing (`academic-language-polishing`)

## 1. Purpose & Core Principles

This skill executes a **dual-channel, minimal-edit academic polishing pipeline** (Sentence-Level Edit + Deterministic Semantic Conservation Audit) designed to eliminate base-Agent failure modes: whole-paragraph rewrites that inflate claim strength, silent alteration of numbers/units/citations, cross-section terminology drift, and unverifiable edits.

Every edit MUST obey four non-negotiable standards:
1. **改得对 (Accurate)**: Fix genuine grammar, syntax, collocation, article/preposition, punctuation, and Chinglish errors—do not merely paraphrase to mask an error.
2. **说得像 (Register-Authentic)**: Match the target genre's scholarly tone and unify terminology and first-use abbreviation expansions across all sections.
3. **没改坏 (Zero Semantic/Factual Corruption)**: Preserve author intent, hedge strength, causal vs. correlational framing, negation scope, numbers, units, LaTeX formulas, citation keys, and Figure/Table cross-references 100% intact.
4. **讲得清 (Fully Auditable)**: Every non-empty change must record `original`, `revised`, `edit_type`, `reason`, and `risk_flag` so a human author or reviewer can accept or reject each edit independently.

## 2. Trigger & Non-Trigger Boundaries

- **Trigger when**:
  - The user or Harbor task asks to polish, proofread, copyedit, improve academic tone/register, fix grammar/Chinglish, unify terminology/abbreviations, or produce a tracked sentence-by-sentence revision of a scientific text (plain text, Markdown, or LaTeX).
- **Do NOT trigger when**:
  - The user only asks a content question about a paper (e.g., "What method does Section 3 use?"), requests a summary/translation-only without polishing, asks to fabricate missing experimental data, or asks for general brainstorming. Never rewrite a user's manuscript unprompted.

## 3. Execution Pipeline (Harbor & Interactive Compatible)

> **Path Note**: In Harbor runtime, the skill is installed under `/skills/weekly-skill` (or the current skill directory), inputs reside in `/input/case.json` and `/input/task.md`, intermediate files belong in `/app/work/`, and final deliverables belong in `/app/output/`. In interactive sessions, substitute the user-provided file path and working/output directories.

### Step 1: Read Inputs & Identify Constraints
1. Read `/input/case.json` and `/input/task.md` (plus any manuscript, glossary, or style-guide files referenced in `case.json` or `/input/`). Read the actual source files directly; never infer manuscript contents from metadata labels alone.
2. Identify and record:
   - **Target Genre / Register**: `journal_paper` | `thesis` | `grant_proposal` | `rebuttal` | `english_abstract` (if unspecified, infer cautiously from text cues, default to `journal_paper`, and log the assumption in `uncertainty`).
   - **Source Format**: `latex` | `markdown` | `text`.
   - **Language Direction**: English (`en`), Chinese (`zh`), or Bilingual (`bilingual`).
   - **User-Provided Glossary / Constraints**: Any locked terms, target journal style (US/UK spelling, active vs. passive preference), or chapters/sections in scope.
   - **Harbor `output_contract`**: Note all required fields and `case_id` from `/input/case.json`.
3. Consult `references/polishing_rules_and_hedging.md` for register norms, Chinglish patterns, hedge tiers, and edit-type tags.

### Step 2: Deterministic Preprocessing (Segmentation & Token Locking)
Run `scripts/preprocess_manuscript.py` (Python 3 standard library only, zero external dependencies):

```bash
python3 scripts/preprocess_manuscript.py \
  --input /input/<manuscript_file> \
  --output-dir /app/work \
  --format auto
```
*(Pass `--glossary /input/<glossary.json>` if a glossary file is provided.)*

Inspect `/app/work/sentences.json` and `/app/work/protected_tokens.json`:
- Verify sentence boundaries, detected sections, locked math/citations/cross-refs/numbers+units, abbreviation first-use positions, and candidate term-drift warnings.
- If the manuscript is long (> 150 sentences), process it in section batches while keeping a single shared terminology table across all batches.

### Step 3: Build/Lock Terminology & Abbreviation Table
Before polishing any sentence:
1. Consolidate all user-supplied terms and candidate terms from `protected_tokens.json` into a canonical glossary (`canonical`, `abbreviation`, `aliases`, `zh`).
2. Resolve any internal glossary conflicts by flagging them in `uncertainty` and `human_review_items` rather than silently guessing.
3. Enforce first-use expansion (`Full Term (ABBR)`) at the first occurrence in the main text (and once in Abstract if standalone), then use `ABBR` consistently thereafter.

### Step 4: Sentence-Level Minimal-Edit Polishing
Generate `/app/work/edits.json` covering **every** `sentence_id` in `/app/work/sentences.json` in order.

Strict editing rules:
- **Minimal Edit Principle**: If a sentence is already grammatically sound, clear, and register-appropriate, keep `revised == original`, `changed: false`, `edit_type: ["none"]`, `reason: "No change needed."`, `risk_flag: "none"`.
- **Token Lock**: Copy every protected token (numbers, units, LaTeX math `$...$`, `\cite{...}`, `\ref{...}`, `[1]`, `Fig. 1`, `Table 2`) verbatim into `revised`.
- **Hedge Conservation**: Never upgrade tentative language (`may`, `might`, `suggest`, `indicate`, `可能`, `表明`) into strong claims (`prove`, `confirm`, `demonstrate`, `证明`, `证实`), and never convert correlation (`associated with`, `correlated with`) into causation (`causes`, `leads to`).
- **Negation Fidelity**: Preserve negation polarity and scope exactly.
- **No Fabricated Facts**: Never add external data, citations, or claims not present in the source text. If the source contains an apparent factual contradiction, broken reference, or ambiguous claim, keep the original fact intact and set `risk_flag: "needs_human_review"` with a clear explanation in `reason`.

Schema for `/app/work/edits.json`:
```json
{
  "manuscript_meta": {
    "register": "journal_paper",
    "language": "en",
    "glossary": [
      {
        "canonical": "metal-organic framework",
        "abbreviation": "MOF",
        "aliases": ["metal organic framework", "metal-organic-framework"],
        "zh": "金属有机框架"
      }
    ]
  },
  "edits": [
    {
      "sentence_id": "S001",
      "original": "Exact original sentence from sentences.json",
      "revised": "Minimally edited sentence",
      "changed": true,
      "edit_type": ["grammar", "chinglish"],
      "reason": "Fixed subject-verb agreement ('results shows' -> 'results show') and replaced literal Chinglish 'play an important role in improving' with concise academic phrasing.",
      "risk_flag": "none"
    }
  ]
}
```
Allowed `edit_type` values: `grammar`, `syntax`, `terminology`, `register`, `conciseness`, `chinglish`, `none`.
Allowed `risk_flag` values: `none`, `low`, `medium`, `high`, `needs_human_review`.

### Step 5: Deterministic Semantic Conservation & Consistency Audit
Run `scripts/audit_polishing.py`:

```bash
python3 scripts/audit_polishing.py \
  --sentences /app/work/sentences.json \
  --protected /app/work/protected_tokens.json \
  --edits /app/work/edits.json \
  --output /app/work/audit_report.json
```

The script deterministically checks:
1. **Hedge Conservation & Negation Scope**: Detects claim strengthening/weakening, correlation-to-causation shifts, and negation mismatches (EN & ZH).
2. **Zero-Tampering of Protected Tokens**: Verifies 100% multiset preservation of numbers, units, LaTeX formulas, citations, and Figure/Table cross-references.
3. **Terminology & Abbreviation Consistency**: Scans the full revised manuscript for remaining non-canonical aliases, unexpanded first-use abbreviations, or premature abbreviation use.
4. **Minimal Edit Distance & Record Completeness**: Verifies every sentence ID is present, `original` matches source verbatim, edit distance is reasonable, and every non-empty edit has valid `edit_type`, substantive `reason`, and `risk_flag`.

### Step 6: Self-Iteration Loop (Fix & Re-Audit)
If `audit_report.json` reports `"passed": false` (any `CRITICAL` or `HIGH` issue):
1. Inspect every flagged `sentence_id` and issue type in `/app/work/audit_report.json`.
2. Repair `/app/work/edits.json` (revert unintended hedge escalation, restore exact protected tokens, unify remaining term drift, or complete missing reasons).
3. Re-run `scripts/audit_polishing.py` until `"passed": true` (or if an issue stems from a genuine source defect such as a broken citation in the input, preserve the source faithfully, mark `risk_flag: "needs_human_review"`, and document it in `uncertainty`).
4. **Early Save Principle**: Under tight execution budgets, export a valid partial draft early after completing the first clean section batch, then overwrite with the complete audited output.

### Step 7: Export Deliverables & Validate Harbor Contract
Run `scripts/export_polished.py`:

```bash
python3 scripts/export_polished.py \
  --sentences /app/work/sentences.json \
  --edits /app/work/edits.json \
  --audit /app/work/audit_report.json \
  --output-dir /app/output \
  --case-json /input/case.json
```

Then run a final Harbor contract check on `/app/output/result.json`:
```bash
python3 scripts/audit_polishing.py \
  --sentences /app/work/sentences.json \
  --protected /app/work/protected_tokens.json \
  --edits /app/work/edits.json \
  --output /app/work/final_audit_report.json \
  --result-json /app/output/result.json \
  --case-json /input/case.json
```

Verify `/app/output/` contains:
- `polished_manuscript.<ext>` (`.tex`, `.md`, or `.txt` — directly compilable/usable)
- `change_log.md`, `change_log.csv`, and `change_log.json` (complete sentence-by-sentence diff with tags & reasons)
- `glossary_and_abbreviations.md` (unified terminology & abbreviation table)
- `human_review_checklist.md` (all flagged ambiguities, source conflicts, and high-risk edits)
- `result.json` (Harbor-compliant structured output containing `case_id`, all `output_contract` fields, honest `status`, `sources`, `uncertainty`, and `change_records`)

## 4. Exception & Edge-Case Handling

- **Unparseable / Mixed Encoding**: `preprocess_manuscript.py` falls back across `utf-8-sig`, `utf-8`, `gb18030`, `latin-1` and records any decoding fallback in `initial_warnings` -> surface in `uncertainty`.
- **Complex LaTeX Environments**: Preamble, `\begin{equation}`, `\begin{align}`, `\begin{tabular}`, and `%` comments are preserved verbatim in `layout_map` so LaTeX remains compilable.
- **Mixed CJK + English / Japanese**: Sentence splitter handles both ASCII (`.?!`) and CJK (`。？！`) punctuation without breaking decimal numbers or `Fig.`/`et al.`.
- **Glossary Conflicts or Ambiguous Target Register**: Never invent a resolution silently; record the conflict in `human_review_checklist.md` and `result.json["uncertainty"]`.
- **Source Material Gaps**: If `/input/task.md` references a missing file or conflicting numbers within the manuscript itself, do NOT fabricate or silently alter data—keep the original value, flag `needs_human_review`, and set `status: "partial_needs_review"` if blocking.
