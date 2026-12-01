# Parsing Protocol, Heuristics & Exception Matrix

## 1. Per-Page Diagnostic Routing (`inspect_pdf.py`)

Every PDF page is classified prior to parsing using four objective signals:

| Condition | Route | Action |
|---|---|---|
| Encrypted & empty-password decrypt fails | `unparseable_encrypted` | Stop cleanly; emit structured failure in `parsed.json` & `result.json` (`status: "unparseable_encrypted"`). |
| Corrupt header / unreadable xref / 0 bytes | `corrupt_pdf` / `empty_file` | Stop cleanly; record exact parser error without guessing. |
| `(cid:N) >= 3` OR `garble_ratio >= 0.08` | `full_ocr` | Bypass broken ToUnicode text layer; render 300 DPI + deskew + Otsu + Tesseract TSV OCR. |
| `non_ws_chars < 40` AND (`image_coverage >= 0.35` or images > 0) | `full_ocr` | Treat as scanned page; render 300 DPI + preprocess + Tesseract TSV OCR. |
| `image_coverage >= 0.45` AND `non_ws_chars >= 40` | `hybrid_ocr` | Parse digital text layer + flag large embedded figures/tables for visual crop inspection. |
| Otherwise | `text_structured` | Full character-level structured extraction (`pdfplumber` chars + table/equation engines). |

## 2. Layout & Reading-Order Pipeline (`parse_pdf.py`)

1. **Table-First Exclusion**: Tables are detected first (`table_extractor.py`) and their bounding boxes are masked before prose column analysis so multi-column tables never distort prose gutters or duplicate into body paragraphs.
2. **Cross-Page Header/Footer Fingerprinting**: Lines in the top 8% or bottom 8% of each page are digit-normalized (`Page 2 of 3` -> `page # of #`). Any fingerprint appearing on `>= 2` pages (or matching standalone page-number patterns) is moved to `headers_footers` and used to map `printed_page_labels[pdf_page]`.
3. **Footnote Separation**: Lines in the bottom 16% of a page with font size `<= 0.86 * body_font_size` or matching footnote markers (`*`, `†`, `Corresponding author`, `Received`) are moved to `footnotes` with exact `(pdf_page, bbox)`.
4. **Post-Table Column Gutter Estimation & XY-Cut**: Body lines are checked for consistent horizontal gutters (`gap >= 12pt`) in the central `[0.35W, 0.65W]` zone. Spanning lines (crossing a gutter) partition the page into vertical bands; within each band, columns are ordered strictly left-to-right, top-to-bottom.
5. **Hyphenation & Cross-Page Paragraph Continuation**: Soft line-break hyphens (`word-` + lowercase continuation) are rejoined (`electro-` + `catalysis` -> `electrocatalysis`). Paragraphs split across columns or pages are merged only when the preceding line does not end with terminal punctuation (`.!?:;。！？；`).

## 3. Complex Tables (`table_extractor.py`)

- **Bordered / Lattice Tables**: Extracted via `pdfplumber` line strategy with true cell bounding-box coordinate clustering to reconstruct exact `rowspan` and `colspan` for multi-level headers and merged cells.
- **Borderless Three-Line Academic Tables (三线表)**: Horizontal rules outside existing lattice tables are grouped into `(top_rule, header_rule, bottom_rule)` triplets; column boundaries are inferred via horizontal whitespace projection across all rows.
- **Cross-Page Continued Tables**: Consecutive-page tables matching `Table N (continued)` / `续表` or sharing the same table number and column count are automatically merged, deduplicating repeated header rows and preserving `pages` and `bboxes_by_page`.
- **Outputs**: Every table provides `markdown`, `html` (with `rowspan`/`colspan`), `grid`, `cells`, `caption`, `pages`, and `bbox`.

## 4. Formulas, Sub/Superscripts & Special Symbols (`formula_normalizer.py`)

- **Visual Line Clustering with Script Attachment**: Normal-sized glyphs cluster tightly (`<= 0.35 * font_size` vertical midpoint delta) so dense 8–9pt references never interleave across lines; smaller glyphs (`< 0.85 * host_size`) use a wider script tolerance (`0.62 * host_size`) plus an orphan-superscript absorption pass.
- **Baseline-Shift Reconstruction**: Smaller glyphs shifted upward (`delta_y <= -1.8pt`) are emitted as `^{...}`; downward (`delta_y >= 1.5pt`) as `_{...}`.
- **Ligature & Symbol Normalization**: Replaces presentation ligatures (`ﬁ→fi`, `ﬂ→fl`, `ﬀ→ff`, `ﬃ→ffi`, `ﬄ→ffl`) and normalizes thin/non-breaking spaces while preserving mathematical operators and Greek characters.
- **Numbered Equations**: Right-aligned tags (`(1)`, `(2.1)`, `[3]`) remain attached to their equation line and are indexed in `equations[]` with `needs_visual_check` flags for complex expressions.

## 5. Scanned OCR & Uncertainty Discipline (`ocr_engine.py`)

- Renders at 300 DPI (`pypdfium2` with `pdftoppm` fallback).
- Preprocesses with OpenCV grayscale -> Otsu `minAreaRect` skew estimation (correcting 0.3°–8.0° scan tilt) -> 3×3 median denoise -> Otsu binarization.
- Runs Tesseract TSV (`--psm 6`) to obtain word-level bounding boxes and confidences; tokens with `conf < 60` are logged in `uncertainties` rather than silently accepted as ground truth.

## 6. Output Contract & Provenance Schema (`parsed.json` & `result.json`)

Every block in `parsed.json` contains:
```json
{
  "block_id": "B0012",
  "role": "paragraph | heading | abstract | figure_caption | table_caption | equation | reference",
  "section_id": "S3",
  "pdf_page": 1,
  "pages": [1],
  "bbox": [54.0, 412.5, 290.4, 468.2],
  "text": "...",
  "extraction_method": "pdfplumber_chars | tesseract_ocr",
  "confidence": 0.98
}
```
When building `/app/output/result.json`, always preserve `case_id` and every field listed in `/input/case.json`'s `output_contract`, plus `status`, `sources`, `uncertainty`, and `change_records`, and verify via `verify_parse.py --result /app/output/result.json --case /input/case.json`.
