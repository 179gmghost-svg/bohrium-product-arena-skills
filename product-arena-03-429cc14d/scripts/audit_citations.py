#!/usr/bin/env python3
"""
Deterministic citation consistency, metadata completeness, claim-evidence mapping,
and Harbor result.json contract auditor.

Zero external dependencies (Python 3 standard library only).
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


REF_HEADING_RE = re.compile(
    r"^\s*(?:#{1,6}\s*|\\section\*?\{)?(?:References|Bibliography|Works Cited|参考文献)(?:\})?\s*$",
    re.IGNORECASE,
)
DOI_STRICT_RE = re.compile(r"^10\.\d{4,9}/[-._;()/:A-Za-z0-9]+$")
NUMERIC_BRACKET_RE = re.compile(
    r"(?:<sup>)?(?:\^)?[\[\［](\s*\??\d+(?:\s*[-–—]\s*\d+)?(?:\s*[,，]\s*\??\d+(?:\s*[-–—]\s*\d+)?)*\s*)[\]\］](?:\^)?(?:</sup>)?(?!\s*[\(\[])"
)
UNRESOLVED_TOKEN_RE = re.compile(r"(?<=[\[\(\s,;])\?[A-Za-z0-9_:\-\.]+")
BIB_NUM_LINE_RE = re.compile(r"^\s*\[(\d+)\]\s+(.+)$")


def split_body_and_bib(text: str) -> Tuple[str, str]:
    lines = text.splitlines(keepends=True)
    for idx, line in enumerate(lines):
        if REF_HEADING_RE.match(line.strip()):
            return "".join(lines[:idx]), "".join(lines[idx + 1 :])
    return text, ""


def extract_in_text_numbers(body: str) -> Tuple[List[int], List[str]]:
    first_seen_seq: List[int] = []
    unresolved_markers: List[str] = []

    for m in UNRESOLVED_TOKEN_RE.finditer(body):
        unresolved_markers.append(m.group(0))

    for m in NUMERIC_BRACKET_RE.finditer(body):
        inner = m.group(1)
        for part in re.split(r"[,，]+", inner.strip()):
            p = part.strip()
            if not p or p.startswith("?"):
                continue
            mr = re.match(r"^(\d+)\s*[-–—]\s*(\d+)$", p)
            if mr:
                a, b = int(mr.group(1)), int(mr.group(2))
                if a <= b and (b - a) <= 50:
                    for x in range(a, b + 1):
                        if x not in first_seen_seq:
                            first_seen_seq.append(x)
            elif p.isdigit():
                val = int(p)
                if val not in first_seen_seq:
                    first_seen_seq.append(val)
    return first_seen_seq, unresolved_markers


def extract_bib_numbers(bib_text: str) -> Tuple[List[int], List[int]]:
    seen: List[int] = []
    duplicates: List[int] = []
    for line in bib_text.splitlines():
        m = BIB_NUM_LINE_RE.match(line)
        if m:
            num = int(m.group(1))
            if num in seen and num not in duplicates:
                duplicates.append(num)
            seen.append(num)
    return seen, duplicates


def audit_bidirectional_closure(
    manuscript_text: str,
    bib_text_override: Optional[str],
    sync_report: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    body, embedded_bib = split_body_and_bib(manuscript_text)
    bib_text = bib_text_override if bib_text_override is not None else embedded_bib
    mode = sync_report.get("citation_mode", "numeric") if sync_report else "numeric"

    in_text_seq, unresolved_markers = extract_in_text_numbers(body)
    bib_nums, dup_bib_nums = extract_bib_numbers(bib_text)

    sync_orphans = sync_report.get("orphan_citations", []) if sync_report else []
    sync_uncited = sync_report.get("uncited_references", []) if sync_report else []

    if mode == "numeric":
        in_text_set = set(in_text_seq)
        bib_set = set(bib_nums)
        orphan_numbers = sorted(in_text_set - bib_set)
        uncited_numbers = sorted(bib_set - in_text_set)
        numbering_gaps: List[int] = []
        if bib_nums:
            expected = set(range(1, max(bib_nums) + 1))
            numbering_gaps = sorted(expected - bib_set)
        out_of_order = bool(in_text_seq and in_text_seq != list(range(1, len(in_text_seq) + 1)))
        bib_count = len(bib_nums)
        cited_count = len(in_text_seq)
        passed = (
            not orphan_numbers
            and not unresolved_markers
            and not dup_bib_nums
            and not numbering_gaps
            and not sync_orphans
            and not uncited_numbers
        )
    else:
        # Author-year or LaTeX mode: verify against sync_report and non-empty bibliography count
        orphan_numbers = []
        uncited_numbers = []
        numbering_gaps = []
        out_of_order = False
        if sync_report and sync_report.get("style") == "bibtex":
            bib_count = len(re.findall(r"^@[A-Za-z]+\{", bib_text, re.MULTILINE))
        else:
            bib_count = len([l for l in bib_text.splitlines() if l.strip()])
        cited_count = sync_report["summary"]["unique_cited_references"] if sync_report else bib_count
        passed = (not unresolved_markers) and (not sync_orphans) and (bib_count == cited_count)

    return {
        "passed": passed,
        "citation_mode": mode,
        "in_text_unique_citations_count": cited_count,
        "bibliography_entries_count": bib_count,
        "orphan_numbers": orphan_numbers,
        "unresolved_markers": unresolved_markers,
        "sync_report_orphans": sync_orphans,
        "uncited_bibliography_numbers": uncited_numbers,
        "uncited_library_references": sync_uncited,
        "duplicate_bibliography_numbers": dup_bib_nums,
        "numbering_gaps": numbering_gaps,
        "first_appearance_out_of_order": out_of_order,
        "first_appearance_sequence": in_text_seq,
    }


def audit_metadata(refs_payload: Dict[str, Any]) -> Dict[str, Any]:
    current_year = datetime.date.today().year
    issues: List[Dict[str, Any]] = []
    invalid_dois: List[Dict[str, Any]] = []
    refs = refs_payload.get("references", [])

    for rec in refs:
        cid = rec.get("id", "unknown")
        missing = list(rec.get("missing_fields", []))
        doi = rec.get("doi", "")
        year = rec.get("year", "")

        if doi and not DOI_STRICT_RE.match(doi):
            invalid_dois.append({"id": cid, "title": rec.get("title", ""), "doi": doi})

        year_issue = ""
        if year:
            if not str(year).isdigit() or not (1800 <= int(year) <= current_year + 1):
                year_issue = f"suspicious_year:{year}"

        if missing or year_issue or (doi and not DOI_STRICT_RE.match(doi)):
            issues.append(
                {
                    "id": cid,
                    "canonical_key": rec.get("canonical_key", ""),
                    "title": rec.get("title", ""),
                    "missing_fields": missing,
                    "invalid_doi": doi if (doi and not DOI_STRICT_RE.match(doi)) else "",
                    "year_issue": year_issue,
                }
            )

    return {
        "passed": len(issues) == 0,
        "total_references": len(refs),
        "records_with_metadata_issues": len(issues),
        "invalid_doi_count": len(invalid_dois),
        "issues": issues,
    }


def audit_claims(claims_payload: Optional[Any], refs_payload: Dict[str, Any]) -> Dict[str, Any]:
    if claims_payload is None:
        return {"checked": False, "note": "No claims_map.json provided."}

    claims = claims_payload.get("claims", []) if isinstance(claims_payload, dict) else claims_payload
    valid_ids: Set[str] = {r["id"] for r in refs_payload.get("references", [])}
    valid_keys: Set[str] = set(refs_payload.get("key_alias_map", {}).keys()) | valid_ids

    insufficient: List[Dict[str, Any]] = []
    broken_links: List[Dict[str, Any]] = []
    incomplete_entries: List[Dict[str, Any]] = []

    for c in claims:
        cid = c.get("claim_id", "unknown")
        status = c.get("support_status", "")
        cited = c.get("cited_refs", [])
        if not c.get("sentence") or not status or not c.get("rationale"):
            incomplete_entries.append({"claim_id": cid, "missing": [k for k in ("sentence", "support_status", "rationale") if not c.get(k)]})
        if status in ("insufficient_evidence", "mismatch", "needs_human_review"):
            insufficient.append({"claim_id": cid, "status": status, "sentence": c.get("sentence", ""), "rationale": c.get("rationale", "")})
        for ref_tok in cited:
            if str(ref_tok) not in valid_keys:
                broken_links.append({"claim_id": cid, "invalid_ref": ref_tok})

    return {
        "checked": True,
        "passed": len(broken_links) == 0 and len(incomplete_entries) == 0,
        "total_claims": len(claims),
        "insufficient_or_mismatch_count": len(insufficient),
        "broken_ref_links": broken_links,
        "incomplete_claim_entries": incomplete_entries,
        "flagged_claims": insufficient,
    }


def audit_harbor_result(result_path: Optional[Path], case_path: Optional[Path]) -> Dict[str, Any]:
    if not result_path:
        return {"checked": False}
    if not result_path.exists():
        return {"checked": True, "passed": False, "errors": [f"result.json not found at {result_path}"]}
    try:
        res = json.loads(result_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"checked": True, "passed": False, "errors": [f"Invalid JSON in result.json: {exc}"]}

    errors: List[str] = []
    required_base = ["case_id", "status", "sources", "uncertainty"]
    for field in required_base:
        if field not in res:
            errors.append(f"Missing required base field: {field}")

    if res.get("status") not in ("completed", "partial", "failed"):
        errors.append(f"Invalid status value: {res.get('status')} (expected completed|partial|failed)")

    if case_path and case_path.exists():
        try:
            case_data = json.loads(case_path.read_text(encoding="utf-8"))
            expected_cid = case_data.get("case_id") or case_data.get("id")
            if expected_cid and res.get("case_id") != expected_cid:
                errors.append(f"case_id mismatch: expected {expected_cid}, got {res.get('case_id')}")
            contract = case_data.get("output_contract")
            if isinstance(contract, dict):
                req_fields = contract.get("required_fields") or list(contract.keys())
                for rf in req_fields:
                    if isinstance(rf, str) and rf not in res:
                        errors.append(f"Missing output_contract field: {rf}")
        except Exception as exc:
            errors.append(f"Failed to parse case.json for contract check: {exc}")

    return {"checked": True, "passed": len(errors) == 0, "errors": errors}


def render_markdown_report(audit: Dict[str, Any]) -> str:
    bc = audit["bidirectional_closure"]
    lines = [
        "# Citation & Reference Audit Report",
        "",
        f"- **Overall Status**: `{audit['overall_status']}`",
        f"- **Citation Mode**: `{bc['citation_mode']}`",
        f"- **Bidirectional Closure Passed**: `{bc['passed']}`",
        f"- **Metadata Completeness Passed**: `{audit['metadata_audit']['passed']}`",
        f"- **Deduplication Human-Review Items**: `{len(audit['dedupe_needs_human_review'])}`",
        "",
        "## 1. Bidirectional Closure",
        f"- Unique in-text citations: {bc['in_text_unique_citations_count']}",
        f"- Bibliography entries: {bc['bibliography_entries_count']}",
        f"- Orphan citations: {bc['orphan_numbers']} / {bc['unresolved_markers']}",
        f"- Uncited bibliography numbers: {bc['uncited_bibliography_numbers']}",
        f"- Numbering gaps: {bc['numbering_gaps']}",
        f"- Duplicate bibliography numbers: {bc['duplicate_bibliography_numbers']}",
        f"- First-appearance out of order: {bc['first_appearance_out_of_order']}",
        "",
        "## 2. Metadata Issues",
    ]
    if audit["metadata_audit"]["issues"]:
        for iss in audit["metadata_audit"]["issues"]:
            lines.append(
                f"- `{iss['id']}` ({iss['title'][:60]}): missing={iss['missing_fields']}, "
                f"invalid_doi={iss['invalid_doi'] or 'none'}, year_issue={iss['year_issue'] or 'none'}"
            )
    else:
        lines.append("- None.")

    lines.extend(["", "## 3. Deduplication Items Requiring Human Review"])
    if audit["dedupe_needs_human_review"]:
        for item in audit["dedupe_needs_human_review"]:
            lines.append(
                f"- `{item['reason']}`: \"{item['record_a']['title']}\" ({item['record_a']['year']}) "
                f"vs \"{item['record_b']['title']}\" ({item['record_b']['year']})"
            )
    else:
        lines.append("- None.")

    if audit["claim_evidence_audit"].get("checked"):
        lines.extend(["", "## 4. Claim-Evidence Mapping Audit"])
        ca = audit["claim_evidence_audit"]
        lines.append(f"- Total claims checked: {ca['total_claims']}")
        lines.append(f"- Insufficient / mismatched claims: {ca['insufficient_or_mismatch_count']}")
        for fc in ca.get("flagged_claims", []):
            lines.append(f"  - `{fc['claim_id']}` [{fc['status']}]: {fc['sentence'][:80]} — {fc['rationale']}")

    if audit["harbor_contract_audit"].get("checked"):
        lines.extend(["", "## 5. Harbor result.json Contract Audit"])
        hc = audit["harbor_contract_audit"]
        lines.append(f"- Passed: `{hc['passed']}`")
        for err in hc.get("errors", []):
            lines.append(f"  - Error: {err}")

    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit citation consistency, metadata, claim mapping, and Harbor result.json.")
    parser.add_argument("--manuscript", required=True, help="Path to manuscript to audit.")
    parser.add_argument("--refs", required=True, help="Path to deduped_refs.json.")
    parser.add_argument("--bibliography", default=None, help="Optional standalone bibliography file (if not embedded in manuscript).")
    parser.add_argument("--merge-log", default=None, help="Optional merge_log.json from parse_and_dedupe_refs.py.")
    parser.add_argument("--sync-report", default=None, help="Optional sync_report.json from sync_and_format_citations.py.")
    parser.add_argument("--claims", default=None, help="Optional claims_map.json for claim-evidence audit.")
    parser.add_argument("--result-json", default=None, help="Optional Harbor result.json to validate.")
    parser.add_argument("--case-json", default=None, help="Optional /input/case.json for output_contract verification.")
    parser.add_argument("--out-audit", required=True, help="Output path for audit_report.json.")
    parser.add_argument("--out-markdown", default=None, help="Optional output path for human-readable audit_report.md.")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if critical audit checks fail.")
    args = parser.parse_args()

    ms_text = Path(args.manuscript).read_text(encoding="utf-8-sig")
    bib_text = Path(args.bibliography).read_text(encoding="utf-8-sig") if args.bibliography else None
    refs_payload = json.loads(Path(args.refs).read_text(encoding="utf-8"))
    merge_log = json.loads(Path(args.merge_log).read_text(encoding="utf-8")) if args.merge_log else {}
    sync_report = json.loads(Path(args.sync_report).read_text(encoding="utf-8")) if args.sync_report else None
    claims_payload = json.loads(Path(args.claims).read_text(encoding="utf-8")) if args.claims else None

    closure = audit_bidirectional_closure(ms_text, bib_text, sync_report)
    meta = audit_metadata(refs_payload)
    claims = audit_claims(claims_payload, refs_payload)
    harbor = audit_harbor_result(
        Path(args.result_json) if args.result_json else None,
        Path(args.case_json) if args.case_json else None,
    )
    needs_review = merge_log.get("needs_human_review", [])

    critical_fail = (
        not closure["passed"]
        or (harbor.get("checked") and not harbor.get("passed"))
        or (claims.get("checked") and not claims.get("passed"))
    )
    has_warnings = (not meta["passed"]) or bool(needs_review) or (claims.get("insufficient_or_mismatch_count", 0) > 0)

    overall_status = "fail" if critical_fail else ("pass_with_warnings" if has_warnings else "pass")

    audit_payload = {
        "overall_status": overall_status,
        "bidirectional_closure": closure,
        "metadata_audit": meta,
        "dedupe_needs_human_review": needs_review,
        "claim_evidence_audit": claims,
        "harbor_contract_audit": harbor,
    }

    Path(args.out_audit).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_audit).write_text(json.dumps(audit_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.out_markdown:
        Path(args.out_markdown).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out_markdown).write_text(render_markdown_report(audit_payload), encoding="utf-8")

    print(
        f"[audit_citations] Status={overall_status} | closure={closure['passed']} | "
        f"meta_issues={meta['records_with_metadata_issues']} | "
        f"dedupe_review={len(needs_review)}"
    )
    if args.strict and critical_fail:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
