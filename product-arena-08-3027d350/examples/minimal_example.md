# Minimal Reproducible Usage Example (Illustrative Sample)

> **Note:** The input and output below are **illustrative synthetic examples** demonstrating the CLI interface and output schema; they are NOT formal evaluation case answers.

## 1. Sample Input

A 3-page two-column catalysis manuscript (`sample_paper.pdf`) containing:
- Spanning title, authors, affiliations, and abstract on Page 1
- Running journal header and footer (`Page X of 3`)
- Two-column body with numbered sections (`1. Introduction`, `2. Methodology`, `2.1 Catalyst Synthesis`, `2.2 Electrochemical Testing`, `3. Results and Discussion`, `4. Conclusion`, `References`, `Appendix A`)
- Soft hyphenation (`electro-\ncatalysts`), footnotes, Figure 1 caption, and a three-line academic Table 1 on Page 2

## 2. CLI Invocation

```bash
# Step 1: Parse the PDF into evidence-anchored JSON and Markdown
python3 scripts/parse_pdf.py /path/to/sample_paper.pdf \
  --out-dir /app/work/parsed/sample_paper \
  --ocr-lang eng \
  --render-flagged

# Step 2: Run automated quality & provenance audit
python3 scripts/verify_parse.py \
  --parsed /app/work/parsed/sample_paper/parsed.json

# Step 3: Validate final Harbor result.json against /input/case.json
python3 scripts/verify_parse.py \
  --parsed /app/work/parsed/sample_paper/parsed.json \
  --result /app/output/result.json \
  --case /input/case.json
```

## 3. Sample CLI Output (Illustrative)

```json
{
  "status": "ok",
  "pages": 3,
  "sections": 9,
  "blocks": 30,
  "tables": 1,
  "equations": 0,
  "figures": 1,
  "footnotes": 2,
  "references": 3,
  "uncertainties": 0,
  "out_dir": "/app/work/parsed/sample_paper"
}
```

## 4. Sample Verification Audit Output (Illustrative)

```json
{
  "parse_audit": {
    "file": "sample_paper.pdf",
    "status": "ok",
    "passed": true,
    "metrics": {
      "raw_non_ws_chars": 4132,
      "parsed_non_ws_chars": 4130,
      "char_coverage_ratio": 1.0,
      "unanchored_blocks": 0,
      "unanchored_tables": 0,
      "header_footer_leaks": 0,
      "residual_cid_tokens": 0,
      "residual_ligatures": 0,
      "sections": 9,
      "blocks": 30,
      "tables": 1,
      "merged_tables": 0,
      "figures": 1,
      "references": 3,
      "footnotes": 2,
      "headers_footers": 9,
      "uncertainties": 0
    },
    "issues": []
  }
}
```

## 5. Sample `result.json` Structure (Illustrative)

```json
{
  "case_id": "example-case-01",
  "status": "completed",
  "summary": "Parsed 3-page two-column manuscript with 9 hierarchical sections, 1 three-line table, 1 figure caption, 2 footnotes, and 3 references.",
  "extracted_findings": [
    {
      "field": "peak_FE_CO",
      "value": "96.4% +/- 0.8% at -0.68 V vs. RHE",
      "evidence": {
        "pdf_page": 2,
        "table_id": "T1",
        "bbox": [54.0, 62.0, 558.0, 165.0]
      }
    }
  ],
  "sources": [
    {
      "file": "sample_paper.pdf",
      "pdf_pages_parsed": [1, 2, 3],
      "extraction_methods": ["pdfplumber_chars", "three_line_rule_projection"]
    }
  ],
  "uncertainty": [],
  "change_records": [
    "Rejoined soft hyphenation across line breaks (e.g., electrocatalysts, dicyandiamide).",
    "Separated 9 running header/footer items and 2 footnotes from body prose."
  ]
}
```
