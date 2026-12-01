# Scientific PDF Document Parser (`scientific-pdf-document-parser`)

A self-contained, evidence-anchored Agent Skill for high-fidelity scientific PDF document parsing, created for Bohrium Product Arena Challenge **`product-arena-08-3027d350` (阅读01｜文献文档解析)**.

## Key Capabilities

- **Adaptive Multi-Backend Diagnostics (`scripts/inspect_pdf.py`)**: Detects encryption, corruption, text-layer density, `(cid:N)` / PUA font garbling, image coverage, and line-gap column count before parsing, routing each page to `text_structured`, `hybrid_ocr`, or `full_ocr`.
- **Multi-Column Reading Order & Layout Reconstruction (`scripts/parse_pdf.py`)**: Post-table-exclusion column gutter estimation + XY-Cut spanning-block ordering, cross-page running header/footer fingerprinting (with `printed_page_labels` mapping), footnote separation, cross-column/cross-page hyphenation repair, hierarchical section detection, figure/table caption binding, and reference segmentation.
- **Complex Table Reconstruction (`scripts/table_extractor.py`)**: Extracts bordered lattice tables (preserving `rowspan`/`colspan` for multi-level headers) and borderless academic three-line tables (三线表), automatically merging cross-page continued tables (`Table N (continued)` / `续表`) into Markdown, HTML, and cell-coordinate JSON.
- **Formula, Sub/Superscript & Symbol Fidelity (`scripts/formula_normalizer.py`)**: Character-level baseline-shift reconstruction (`CO_{2}`, `H_{2}O`, `10^{-5}`), ligature normalization (`ﬁ→fi`, `ﬂ→fl`, `ﬀ→ff`), and numbered display equation indexing `(1)`.
- **Scanned & Garbled PDF OCR (`scripts/ocr_engine.py`)**: 300 DPI rendering (`pypdfium2`/`pdftoppm`), OpenCV deskewing & Otsu binarization, and Tesseract TSV word-level confidence auditing with explicit uncertainty flags (`conf < 60`).
- **Automated Quality Audit & Contract Validation (`scripts/verify_parse.py`)**: Verifies character coverage against the raw text layer, zero header/footer leakage, 100% page/bbox evidence anchoring, and `/app/output/result.json` compliance against `/input/case.json`.

## Directory Structure

```text
.
├── SKILL.md                        # Agent skill instructions & Harbor runtime workflow
├── README.md                       # Documentation, dependencies, usage & limits
├── GITHUB_URL.txt                  # Public GitHub repository URL
├── scripts/
│   ├── inspect_pdf.py              # Per-page PDF diagnostic & routing engine
│   ├── parse_pdf.py                # Unified CLI parser (JSON + Markdown + optional PNG crops)
│   ├── table_extractor.py          # Lattice + 3-line academic + cross-page table merger
│   ├── formula_normalizer.py       # Sub/superscript, ligature & numbered equation engine
│   ├── ocr_engine.py               # 300 DPI render + OpenCV deskew/binarize + Tesseract TSV
│   ├── verify_parse.py             # Automated parse auditor & output_contract validator
│   └── self_test.py                # Standalone 6-suite synthetic verification test
├── references/
│   └── parsing-protocol.md         # Detailed heuristics, exception matrix & JSON schemas
└── examples/
    └── minimal_example.md          # Minimal invocation & clearly labeled illustrative output
```

## Dependencies & Environment

Uses standard scientific Python & PDF packages preinstalled in the Harbor evaluation image:
- **Required**: Python 3.10+, `pdfplumber`, `pypdf`
- **Recommended (for OCR & rendering)**: `pypdfium2` (or `pdftoppm`), `pytesseract` + `tesseract`, `opencv-python` (`cv2`), `Pillow`, `numpy`
- **Optional (for running `self_test.py`)**: `reportlab`

```bash
pip install pdfplumber pypdf pypdfium2 pytesseract opencv-python-headless pillow numpy
```

## Quick Start & Self-Check

```bash
# Run the built-in 6-case verification suite
python3 scripts/self_test.py

# Parse any scientific PDF
python3 scripts/parse_pdf.py paper.pdf --out-dir ./parsed_out --ocr-lang eng --render-flagged

# Audit parsed output
python3 scripts/verify_parse.py --parsed ./parsed_out/parsed.json
```

## Scope, Limitations & Failure Handling

- **Scope**: Born-digital single/multi-column scientific PDFs, academic three-line & merged-cell tables, inline sub/superscripts, numbered equations, and clean-to-moderately noisy scanned PDFs (English / Chinese when `chi_sim` Tesseract data is installed).
- **Known Limitations**:
  - Password-locked PDFs (non-empty user password) cannot be decrypted and are reported cleanly as `unparseable_encrypted`.
  - Deeply nested multi-line display equations (matrices, multi-level fractions/integrals) are indexed with `bbox` and flagged (`needs_visual_check: true`) for visual crop verification rather than guessing LaTeX.
  - Purely image-embedded tables without PDF vector lines require rendered PNG inspection (`--render-flagged`).
- **Maintenance**: All scripts are pure UTF-8 Python 3 with zero hardcoded paths and graceful degradation when optional OCR/OpenCV backends are absent.
