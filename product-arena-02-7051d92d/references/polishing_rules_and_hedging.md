# Academic Polishing Rules, Hedging Lexicon & Harbor Contract Reference

This reference guide defines the register norms, Chinglish rewrite patterns, deterministic hedge-strength tiers, edit-type taxonomy, and Harbor output contract enforced by `academic-language-polishing`.

---

## 1. Genre & Register Norms (分文体学术语域规范)

| Genre (`register`) | Voice & Person | Tone & Claim Posture | Structural / Stylistic Priorities |
|---|---|---|---|
| **Journal Paper** (`journal_paper`) | Third person or restrained first-person plural (`we` for methodological choices); avoid `I` and conversational `you`. | Objective, measured, evidence-bound; avoid promotional superlatives (`groundbreaking`, `perfect`, `unprecedented`). | Crisp topic sentences; consistent past tense for Methods/Results, present tense for established facts and figure references (`Fig. 1 shows...`). |
| **Thesis / Dissertation** (`thesis`) | Formal, neutral; third person preferred in Chinese (`本研究`, `本文`) and formal `this study` / `we` in English. | Thorough, precise, cautious; clear boundary between prior work and author's contribution. | Strict cross-chapter terminology & symbol consistency; formal transitions rather than colloquial connectors. |
| **Grant Proposal** (`grant_proposal`) | Confident yet verifiable (`we propose`, `this project aims to`, `本项目拟...`). | Forward-looking, persuasive without overpromising; clearly distinguish preliminary findings from proposed hypotheses. | Active verbs for objectives and deliverables; tight, non-redundant phrasing under word/page limits. |
| **Peer-Review Rebuttal** (`rebuttal`) | Polite, appreciative, direct (`We thank the reviewer for...`, `We have revised...`). | Respectful, non-defensive, evidence-first; avoid dismissive phrasing (`obviously`, `as already stated`). | Point-by-point alignment with exact location references (Section/Page/Line/Figure) and verbatim quote of changes. |
| **English Abstract** (`english_abstract`) | Compact, information-dense; active voice where natural, passive where focus is on object/process. | Self-contained, proportional to results; zero unbacked hype. | Background (1–2 sentences) -> Gap/Objective -> Method -> Quantitative Results -> Implication; define abbreviations used >= 2 times within the abstract. |

---

## 2. High-Frequency Chinglish & Literal Translation Patterns (中式英语高频改写模式)

| Pattern Category | Typical Chinglish / Literal Expression | Preferred Academic Revision | Edit Type |
|---|---|---|---|
| **Empty Subject / Topic-Comment** | *With the rapid development of AI, more and more researchers pay attention to...* | *Rapid advances in AI have drawn increasing attention to...* | `chinglish`, `conciseness` |
| **Overused "Play a Role"** | *Temperature plays a very important role in influencing the reaction rate.* | *Temperature strongly influences the reaction rate.* | `chinglish`, `conciseness` |
| **Dangling / Verbose "There be"** | *There are many factors that can affect the stability of the catalyst.* | *Multiple factors affect catalyst stability.* | `syntax`, `conciseness` |
| **Literal "Make ... become"** | *This method makes the accuracy become higher obviously.* | *This method substantially improves accuracy.* | `chinglish`, `register` |
| **Colloquial Quantifiers** | *a lot of*, *more and more*, *very big*, *obviously better* | *numerous*, *increasingly*, *substantial*, *markedly higher* | `register` |
| **Misplaced "Because...so" / "Although...but"** | *Although the yield increased, but the selectivity decreased.* | *Although the yield increased, the selectivity decreased.* | `grammar` |
| **Improper "According to" + Figure** | *According to Figure 2, it can be seen that the peak shifts.* | *As shown in Figure 2, the peak shifts.* / *Figure 2 shows that the peak shifts.* | `chinglish`, `conciseness` |
| **Redundant Nominalization** | *conduct an investigation into the performance of...* | *investigate the performance of...* | `conciseness` |
| **Mechanical Connectors** | Starting consecutive sentences with *Besides,*, *What's more,*, *In a word,* | *Moreover,*, *Furthermore,*, *In summary,* (or integrate logically without filler) | `register`, `chinglish` |
| **Animate/Inanimate Subject Mismatch** | *This paper wants to solve the problem of...* | *This study addresses the problem of...* | `register`, `chinglish` |

---

## 3. Hedge-Strength Tiered Lexicon (限定强度分级词典)

`scripts/audit_polishing.py` enforces **Hedge Conservation**: revising a sentence must NOT silently escalate a lower-tier claim into a higher-tier assertion, downgrade a verified assertion into vague speculation, flip causation/correlation, or alter negation scope.

### Tier 3 — Strong Assertion / Absolute (强断言)
- **English**: `prove`, `proves`, `proved`, `proven`, `confirm`, `confirms`, `confirmed`, `establish`, `establishes`, `established`, `guarantee`, `guarantees`, `guaranteed`, `undoubtedly`, `definitely`, `conclusively`, `certainly`, `unquestionably`, `completely`, `totally`, `always`, `entirely`, `beyond doubt`
- **Chinese**: `证明`, `证实`, `确证`, `必然`, `毫无疑问`, `绝对`, `完全证明`, `彻底解决`, `无可置疑`, `必定`

### Tier 2 — Moderate Evidence-Based Claim (中等陈述)
- **English**: `demonstrate`, `demonstrates`, `demonstrated`, `show`, `shows`, `showed`, `shown`, `reveal`, `reveals`, `revealed`, `verify`, `verifies`, `verified`, `validate`, `validates`, `validated`, `indicate`, `indicates`, `indicated`, `support`, `supports`, `supported`, `observe`, `observes`, `observed`, `find`, `finds`, `found`
- **Chinese**: `表明`, `显示`, `揭示`, `验证`, `支持`, `发现`, `观察到`, `说明`

### Tier 1 — Tentative / Hedged Claim (温和限定)
- **English**: `may`, `might`, `could`, `suggest`, `suggests`, `suggested`, `appear`, `appears`, `appeared`, `seem`, `seems`, `seemed`, `likely`, `unlikely`, `possibly`, `probably`, `potentially`, `plausibly`, `presumably`, `tentatively`, `tend to`, `tends to`, `partially`, `approximately`, `roughly`, `could potentially`, `appears to`
- **Chinese**: `可能`, `或许`, `似乎`, `倾向于`, `暗示`, `初步表明`, `在一定程度上`, `大致`, `约`, `有望`, `也许`

### Causal vs. Correlational Boundary
- **Correlational (must NOT become causal)**: `correlate`, `correlated`, `correlation`, `associated with`, `linked to`, `related to`, `co-occur`, `相关`, `关联`, `伴随`
- **Causal**: `cause`, `causes`, `caused`, `lead to`, `leads to`, `led to`, `induce`, `induces`, `induced`, `trigger`, `triggers`, `drive`, `drives`, `result in`, `results in`, `导致`, `引起`, `造成`, `诱发`, `致使`

### Negation Scope Markers (must preserve count & polarity)
- **English**: `not`, `no`, `never`, `neither`, `nor`, `without`, `hardly`, `scarcely`, `rarely`, `seldom`, `fail to`, `failed to`, `unable to`, `lack`, `lacks`, `lacked`, `cannot`, `can't`, `won't`, `doesn't`, `don't`, `didn't`, `isn't`, `aren't`, `wasn't`, `weren't`, `none`
- **Chinese**: `不`, `未`, `未能`, `无`, `没有`, `非`, `并非`, `难以`, `几乎不`, `从未`, `并未`

---

## 4. Edit-Type Tag Dictionary (修改类型标签字典)

Every modified sentence in `edits.json` and `change_log.*` MUST use one or more of the following canonical tags:

| Tag | Scope | Example |
|---|---|---|
| `grammar` | Subject-verb agreement, tense/voice errors, articles (`a/an/the`), prepositions, singular/plural, punctuation errors. | `The results indicates` -> `The results indicate`. |
| `syntax` | Sentence structure, dangling modifiers, run-on/comma-splice repair, parallel structure, long-sentence clarity split. | `Although X, but Y.` -> `Although X, Y.` |
| `terminology` | Unifying domain terms, fixing non-standard translations, enforcing canonical hyphenation/capitalization, first-use abbreviation expansion. | `metal organic framework` -> `metal-organic framework (MOF)`. |
| `register` | Replacing colloquial, promotional, or absolute expressions with domain-appropriate academic tone. | `very big improvement` -> `substantial improvement`. |
| `conciseness` | Removing filler, pleonasms, redundant nominalizations without deleting technical content. | `in order to conduct an analysis of` -> `to analyze`. |
| `chinglish` | Rewriting literal Chinese-to-English constructions, topic-comment structures, or awkward collocations into idiomatic scholarly English. | `play an important role in improving` -> `substantially improve`. |
| `none` | No modification needed (`original == revised`). | Unchanged clean sentence. |

### Risk Flags (`risk_flag`)
- `none`: Mechanical or unambiguous language fix with zero semantic risk.
- `low`: Minor stylistic/conciseness rephrasing; meaning preserved.
- `medium`: Structural reorganization of a long or ambiguous sentence; worth quick author glance.
- `high`: Touches a claim verb, conditional clause, or cross-section term alignment; author should verify.
- `needs_human_review`: Source text itself contains ambiguity, potential factual/numeric contradiction, broken citation/reference, or glossary conflict that the Agent must NOT guess.

---

## 5. Exception Handling & Harbor Contract Specification

### Harbor Runtime I/O
- **Inputs**: `/input/case.json` (contains `case_id`, `output_contract`, material paths, constraints) and `/input/task.md` (human-readable instructions).
- **Working Directory**: `/app/work/` (`sentences.json`, `protected_tokens.json`, `edits.json`, `audit_report.json`).
- **Outputs**: `/app/output/`:
  - `polished_manuscript.<ext>` (editable full text preserving Markdown/LaTeX structure)
  - `change_log.md`, `change_log.csv`, `change_log.json`
  - `glossary_and_abbreviations.md`
  - `human_review_checklist.md`
  - `result.json`

### Required `result.json` Fields
1. `case_id`: Copied verbatim from `/input/case.json` (or `"unknown_case"` if standalone).
2. `status`: `"completed"` (when audit passes with 0 critical/high issues and no blocking gaps), `"partial_needs_review"` (when human review items or source gaps remain), or `"failed"` (with explicit error reason).
3. `sources`: List of input file paths actually read (e.g., `["/input/case.json", "/input/task.md", "/input/manuscript.tex"]`).
4. `uncertainty`: List of explicit strings describing any unverified assumptions (e.g., inferred register), encoding fallbacks, glossary conflicts, or source ambiguities.
5. `change_records`: Complete array of sentence-level edit objects (`sentence_id`, `section`, `original`, `revised`, `changed`, `edit_type`, `reason`, `risk_flag`).
6. `terminology_table`: Canonical glossary and abbreviation tracking list.
7. `artifacts`: Map of generated output file paths under `/app/output/`.
8. **All `output_contract` fields**: Any additional keys declared in `/input/case.json` under `output_contract` must be preserved and populated honestly.
