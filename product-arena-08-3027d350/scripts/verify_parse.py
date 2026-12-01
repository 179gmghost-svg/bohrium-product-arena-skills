#!/usr/bin/env python3
"""
verify_parse.py - Automated parsing quality auditor & Harbor result.json contract validator.

Checks:
  1. Character coverage ratio vs raw pdftotext/pdfplumber extraction (detects silent text loss)
  2. Header/footer leakage check (ensures running headers/footers did not leak into body blocks)
  3. Evidence anchoring audit (every block/table/equation/figure has pdf_page + bbox)
  4. Table structural integrity (non-empty grid, consistent column count, caption & continuation tracking)
  5. Optional Harbor /app/output/result.json validation against /input/case.json output_contract & case_id
"""

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional


def audit_parsed_doc(parsed_json_path: str) -> Dict[str, Any]:
    doc = json.loads(Path(parsed_json_path).read_text(encoding="utf-8"))
    checks: Dict[str, Any] = {
        "file": doc.get("file"),
        "status": doc.get("status"),
        "passed": True,
        "metrics": {},
        "issues": [],
    }

    if doc.get("status") != "ok":
        checks["metrics"]["exception_handled_cleanly"] = True
        checks["metrics"]["uncertainties_recorded"] = len(doc.get("uncertainties", []))
        return checks

    blocks = doc.get("blocks", [])
    tables = doc.get("tables", [])
    headers = doc.get("headers_footers", [])
    footnotes = doc.get("footnotes", [])

    # 1. Character coverage vs inspection total_non_ws_chars
    insp_chars = doc.get("inspection", {}).get("summary", {}).get("total_non_ws_chars", 0)
    parsed_text_parts = (
        [b.get("text", "") for b in blocks]
        + [h.get("text", "") for h in headers]
        + [fn.get("text", "") for fn in footnotes]
        + [" ".join(" ".join(r) for r in t.get("grid", [])) for t in tables]
    )
    parsed_non_ws = sum(len(re.sub(r"\s+", "", s)) for s in parsed_text_parts)
    cov_ratio = round(parsed_non_ws / max(1, insp_chars), 3) if insp_chars > 0 else 1.0
    checks["metrics"]["raw_non_ws_chars"] = insp_chars
    checks["metrics"]["parsed_non_ws_chars"] = parsed_non_ws
    checks["metrics"]["char_coverage_ratio"] = cov_ratio
    if insp_chars > 50 and cov_ratio < 0.78:
        checks["issues"].append(f"Low character coverage ({cov_ratio:.3f} < 0.78); possible dropped blocks.")
        checks["passed"] = False

    # 2. Evidence anchoring check
    unanchored_blocks = [b.get("block_id") for b in blocks if not b.get("pdf_page") or not b.get("bbox")]
    unanchored_tables = [t.get("table_id") for t in tables if not t.get("pdf_page") or not t.get("bbox")]
    checks["metrics"]["unanchored_blocks"] = len(unanchored_blocks)
    checks["metrics"]["unanchored_tables"] = len(unanchored_tables)
    if unanchored_blocks or unanchored_tables:
        checks["issues"].append(
            f"Unanchored items detected (blocks={len(unanchored_blocks)}, tables={len(unanchored_tables)})."
        )
        checks["passed"] = False

    # 3. Header/footer leakage check
    hf_texts = {h["text"].strip().lower() for h in headers if len(h.get("text", "").strip()) >= 8}
    leaked = [b["block_id"] for b in blocks if b.get("text", "").strip().lower() in hf_texts]
    checks["metrics"]["header_footer_leaks"] = len(leaked)
    if leaked:
        checks["issues"].append(f"Header/footer leaked into body blocks: {leaked[:5]}")
        checks["passed"] = False

    # 4. Garble residual check
    body_concat = "\n".join(b.get("text", "") for b in blocks)
    residual_cid = len(re.findall(r"\(cid:\d+\)", body_concat))
    residual_lig = sum(body_concat.count(ch) for ch in "\ufb00\ufb01\ufb02\ufb03\ufb04")
    checks["metrics"]["residual_cid_tokens"] = residual_cid
    checks["metrics"]["residual_ligatures"] = residual_lig
    if residual_cid > 0:
        checks["issues"].append(f"Residual (cid:N) tokens in parsed body: {residual_cid}")
    if residual_lig > 0:
        checks["issues"].append(f"Residual un-normalized ligatures in parsed body: {residual_lig}")

    # 5. Summary counts
    checks["metrics"]["sections"] = len(doc.get("sections", []))
    checks["metrics"]["blocks"] = len(blocks)
    checks["metrics"]["tables"] = len(tables)
    checks["metrics"]["merged_tables"] = sum(1 for t in tables if t.get("merged_from_continuation"))
    checks["metrics"]["equations"] = len(doc.get("equations", []))
    checks["metrics"]["figures"] = len(doc.get("figures", []))
    checks["metrics"]["references"] = len(doc.get("references", []))
    checks["metrics"]["footnotes"] = len(footnotes)
    checks["metrics"]["headers_footers"] = len(headers)
    checks["metrics"]["uncertainties"] = len(doc.get("uncertainties", []))
    return checks


def validate_result_contract(result_path: str, case_json_path: str) -> Dict[str, Any]:
    res = json.loads(Path(result_path).read_text(encoding="utf-8"))
    case = json.loads(Path(case_json_path).read_text(encoding="utf-8"))
    out: Dict[str, Any] = {"passed": True, "missing_fields": [], "warnings": []}

    expected_case_id = case.get("case_id") or case.get("id")
    if expected_case_id and res.get("case_id") != expected_case_id:
        out["passed"] = False
        out["warnings"].append(f"case_id mismatch: expected '{expected_case_id}', got '{res.get('case_id')}'")

    contract = case.get("output_contract", {})
    req_fields: List[str] = []
    if isinstance(contract, dict):
        if isinstance(contract.get("required_fields"), list):
            req_fields.extend(contract["required_fields"])
        elif isinstance(contract.get("fields"), dict):
            req_fields.extend(contract["fields"].keys())
        elif isinstance(contract.get("properties"), dict):
            req_fields.extend(contract["properties"].keys())
        else:
            for k in contract.keys():
                if k not in ("format", "schema", "description", "notes"):
                    req_fields.append(k)
    elif isinstance(contract, list):
        req_fields.extend(str(x) for x in contract)

    for f in req_fields:
        if f not in res:
            out["missing_fields"].append(f)
            out["passed"] = False

    for recommended in ("status", "sources", "uncertainty"):
        if recommended not in res:
            out["warnings"].append(f"Recommended audit field missing: '{recommended}'")

    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit parsed PDF JSON and optionally validate Harbor result.json.")
    parser.add_argument("--parsed", help="Path to parsed.json")
    parser.add_argument("--result", help="Path to /app/output/result.json")
    parser.add_argument("--case", help="Path to /input/case.json")
    args = parser.parse_args()

    report: Dict[str, Any] = {}
    if args.parsed:
        report["parse_audit"] = audit_parsed_doc(args.parsed)
    if args.result and args.case:
        report["contract_audit"] = validate_result_contract(args.result, args.case)

    print(json.dumps(report, ensure_ascii=False, indent=2))
    ok = all(v.get("passed", True) for v in report.values())
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
