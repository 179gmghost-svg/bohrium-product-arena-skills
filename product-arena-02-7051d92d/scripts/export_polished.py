#!/usr/bin/env python3
"""Export polished manuscript, sentence-level change tables, glossary, and Harbor result.json.

Generates directly usable deliverables:
  - polished_manuscript.<ext> (preserving exact Markdown/LaTeX structure via layout_map)
  - change_log.md, change_log.csv, change_log.json
  - glossary_and_abbreviations.md
  - human_review_checklist.md
  - result.json (Harbor-compliant with all output_contract fields and case_id)

Zero external dependencies (Python 3.9+ standard library only).
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional


EXT_BY_FORMAT = {
    "latex": ".tex",
    "markdown": ".md",
    "text": ".txt",
}


def md_escape(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ").strip()


def reconstruct_manuscript(sentences_data: Dict[str, Any], edits_by_id: Dict[str, Dict[str, Any]]) -> str:
    """Reassemble complete manuscript using exact layout_map and revised sentence strings."""
    orig_map = {s["id"]: s["original"] for s in sentences_data["sentences"]}
    chunks: List[str] = []
    for seg in sentences_data["layout_map"]:
        if seg["kind"] == "literal":
            chunks.append(seg["text"])
        else:
            sid = seg["sentence_id"]
            rev = edits_by_id.get(sid, {}).get("revised", orig_map[sid])
            chunks.append(f"{seg.get('leading_ws', '')}{rev}{seg.get('trailing_ws', '')}")
    return "".join(chunks)


def build_change_records(sentences_data: Dict[str, Any], edits_by_id: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for s in sentences_data["sentences"]:
        sid = s["id"]
        e = edits_by_id.get(sid, {})
        orig = s["original"]
        rev = e.get("revised", orig)
        changed = orig.strip() != rev.strip()
        raw_types = e.get("edit_type", ["none"])
        etypes = [raw_types] if isinstance(raw_types, str) else list(raw_types)
        records.append(
            {
                "sentence_id": sid,
                "section": s["section"],
                "original": orig,
                "revised": rev,
                "changed": changed,
                "edit_type": etypes if changed else ["none"],
                "reason": (e.get("reason") or ("No change needed." if not changed else "")).strip(),
                "risk_flag": (e.get("risk_flag") or "none").strip(),
            }
        )
    return records


def write_change_logs(records: List[Dict[str, Any]], audit_data: Dict[str, Any], out_dir: Path) -> Dict[str, str]:
    # JSON
    json_path = out_dir / "change_log.json"
    json_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")

    # CSV
    csv_path = out_dir / "change_log.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["sentence_id", "section", "changed", "edit_type", "risk_flag", "original", "revised", "reason"],
        )
        writer.writeheader()
        for r in records:
            writer.writerow(
                {
                    "sentence_id": r["sentence_id"],
                    "section": r["section"],
                    "changed": r["changed"],
                    "edit_type": ";".join(r["edit_type"]),
                    "risk_flag": r["risk_flag"],
                    "original": r["original"],
                    "revised": r["revised"],
                    "reason": r["reason"],
                }
            )

    # Markdown
    md_path = out_dir / "change_log.md"
    metrics = audit_data.get("summary_metrics", {})
    lines = [
        "# Sentence-by-Sentence Polishing Change Log",
        "",
        f"- **Total Sentences**: {metrics.get('total_sentences', len(records))}",
        f"- **Edited Sentences**: {metrics.get('changed_sentences', sum(1 for r in records if r['changed']))}",
        f"- **Audit Status**: {'PASSED' if audit_data.get('passed') else 'NEEDS REVIEW'}",
        f"- **Average Token Edit Ratio**: {metrics.get('avg_token_edit_ratio', 'N/A')}",
        "",
        "| ID | Section | Edit Type | Risk | Original | Revised | Reason |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in records:
        if not r["changed"] and r["risk_flag"] == "none":
            continue
        lines.append(
            f"| {r['sentence_id']} | {md_escape(r['section'])} | `{', '.join(r['edit_type'])}` | "
            f"`{r['risk_flag']}` | {md_escape(r['original'])} | {md_escape(r['revised'])} | {md_escape(r['reason'])} |"
        )
    if len(lines) == 8:
        lines.append("| — | — | `none` | `none` | *(No modifications required)* | — | — |")

    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "markdown": str(md_path),
        "csv": str(csv_path),
        "json": str(json_path),
    }


def write_glossary_md(glossary: List[Dict[str, Any]], out_dir: Path) -> str:
    path = out_dir / "glossary_and_abbreviations.md"
    lines = [
        "# Terminology & Abbreviation Consistency Table",
        "",
        "| Canonical Term | Abbreviation | Bilingual / Chinese Equivalent | Unified Aliases / Variants |",
        "|---|---|---|---|",
    ]
    if glossary:
        for item in glossary:
            canon = md_escape(str(item.get("canonical", "")))
            abbr = md_escape(str(item.get("abbreviation", ""))) or "—"
            zh = md_escape(str(item.get("zh", ""))) or "—"
            aliases = ", ".join(item.get("aliases", [])) or "—"
            lines.append(f"| {canon} | {abbr} | {zh} | {md_escape(aliases)} |")
    else:
        lines.append("| *(No custom domain glossary entries recorded)* | — | — | — |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def write_human_review_md(audit_data: Dict[str, Any], uncertainties: List[str], out_dir: Path) -> str:
    path = out_dir / "human_review_checklist.md"
    lines = ["# Human Review & High-Risk Checklist", ""]

    issues = audit_data.get("issues", [])
    review_items = audit_data.get("human_review_items", [])

    lines.append("## 1. Automated Audit Alerts")
    if issues:
        for idx, iss in enumerate(issues, 1):
            lines.append(f"{idx}. **[{iss['severity']}] `{iss['sentence_id']}` ({iss['category']})**: {iss['detail']}")
    else:
        lines.append("- None. All deterministic semantic conservation, token-lock, and consistency checks passed.")
    lines.append("")

    lines.append("## 2. Editor-Flagged Sentences (`high` / `needs_human_review`)")
    if review_items:
        for item in review_items:
            lines.append(f"- **`{item['sentence_id']}` ({item['section']}, `{item['risk_flag']}`)**: {item['reason']}")
            lines.append(f"  - Original: {item['original']}")
            lines.append(f"  - Revised: {item['revised']}")
    else:
        lines.append("- None.")
    lines.append("")

    lines.append("## 3. Uncertainties & Scope Assumptions")
    if uncertainties:
        for u in uncertainties:
            lines.append(f"- {u}")
    else:
        lines.append("- None.")

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Export polished manuscript, change logs, and Harbor result.json.")
    parser.add_argument("--sentences", required=True, help="Path to sentences.json")
    parser.add_argument("--edits", required=True, help="Path to edits.json")
    parser.add_argument("--audit", required=True, help="Path to audit_report.json")
    parser.add_argument("--output-dir", required=True, help="Output directory (e.g., /app/output)")
    parser.add_argument("--case-json", default=None, help="Optional Harbor case.json")
    parser.add_argument("--protected", default=None, help="Optional protected_tokens.json for initial warnings")
    parser.add_argument("--format", default="auto", choices=["auto", "text", "markdown", "latex"], help="Output format")
    args = parser.parse_args()

    sentences_data = json.loads(Path(args.sentences).read_text(encoding="utf-8"))
    edits_data = json.loads(Path(args.edits).read_text(encoding="utf-8"))
    audit_data = json.loads(Path(args.audit).read_text(encoding="utf-8"))

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    fmt = sentences_data["meta"]["format"] if args.format == "auto" else args.format
    ext = EXT_BY_FORMAT.get(fmt, ".txt")

    edits_by_id = {e["sentence_id"]: e for e in edits_data.get("edits", []) if "sentence_id" in e}
    polished_text = reconstruct_manuscript(sentences_data, edits_by_id)
    polished_path = out_dir / f"polished_manuscript{ext}"
    polished_path.write_text(polished_text, encoding="utf-8")

    records = build_change_records(sentences_data, edits_by_id)
    change_log_paths = write_change_logs(records, audit_data, out_dir)

    glossary = edits_data.get("manuscript_meta", {}).get("glossary", [])
    glossary_path = write_glossary_md(glossary, out_dir)

    uncertainties: List[str] = list(edits_data.get("manuscript_meta", {}).get("uncertainty", []))
    if args.protected and Path(args.protected).exists():
        prot = json.loads(Path(args.protected).read_text(encoding="utf-8"))
        for w in prot.get("initial_warnings", []):
            if "fallback encoding" in w.lower() or "invalid byte" in w.lower():
                uncertainties.append(w)

    for iss in audit_data.get("issues", []):
        if iss["severity"] in ("CRITICAL", "HIGH"):
            uncertainties.append(f"Unresolved audit {iss['severity']} in {iss['sentence_id']}: {iss['detail']}")

    human_review_path = write_human_review_md(audit_data, uncertainties, out_dir)

    # Assemble Harbor-compliant result.json
    case_id = "standalone_run"
    sources = [sentences_data["meta"]["input_file"]]
    contract_keys: List[str] = []
    if args.case_json and Path(args.case_json).exists():
        case_data = json.loads(Path(args.case_json).read_text(encoding="utf-8"))
        case_id = case_data.get("case_id", case_id)
        sources.insert(0, str(args.case_json))
        contract = case_data.get("output_contract")
        if isinstance(contract, dict):
            fields_obj = contract.get("fields", contract)
            if isinstance(fields_obj, dict):
                contract_keys = list(fields_obj.keys())
        elif isinstance(contract, list):
            contract_keys = [k for k in contract if isinstance(k, str)]

    passed = bool(audit_data.get("passed"))
    has_human_review = bool(audit_data.get("human_review_items"))
    status = "completed" if (passed and not has_human_review) else "partial_needs_review"

    result_payload: Dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "register": edits_data.get("manuscript_meta", {}).get("register", "journal_paper"),
        "format": fmt,
        "polished_text": polished_text,
        "polished_text_path": str(polished_path),
        "sources": sources,
        "uncertainty": uncertainties,
        "change_records": records,
        "terminology_table": glossary,
        "audit_summary": audit_data.get("summary_metrics", {}),
        "audit_passed": passed,
        "human_review_items": audit_data.get("human_review_items", []),
        "artifacts": {
            "polished_manuscript": str(polished_path),
            "change_log_md": change_log_paths["markdown"],
            "change_log_csv": change_log_paths["csv"],
            "change_log_json": change_log_paths["json"],
            "glossary_and_abbreviations": glossary_path,
            "human_review_checklist": human_review_path,
        },
    }

    # Populate any custom output_contract keys declared in case.json
    alias_mapping = {
        "polished_manuscript": polished_text,
        "revised_text": polished_text,
        "change_log": records,
        "edits": records,
        "glossary": glossary,
        "audit_report": audit_data,
        "warnings": uncertainties,
    }
    for ck in contract_keys:
        if ck not in result_payload:
            result_payload[ck] = alias_mapping.get(ck, None)

    result_path = out_dir / "result.json"
    result_path.write_text(json.dumps(result_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Exported deliverables to {out_dir} (status={status}, format={fmt}, records={len(records)}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
