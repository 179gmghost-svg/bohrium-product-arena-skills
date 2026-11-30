#!/usr/bin/env python3
"""
Export Verifiable Bilingual Markdown, Structured JSON, and Harbor result.json.

Zero external dependencies (Python 3 standard library only).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional


def load_json(path_str: Optional[str]) -> Optional[Dict[str, Any]]:
    if not path_str:
        return None
    p = Path(path_str)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def infer_status(
    seg_data: Dict[str, Any],
    ver_data: Optional[Dict[str, Any]],
    aligned_segments: List[Dict[str, Any]],
) -> str:
    if not aligned_segments:
        return "cannot_determine"
    diag = seg_data.get("extraction_diagnostics", {})
    empty_pages = diag.get("empty_or_scanned_pages", [])
    untranslated_cnt = sum(1 for s in aligned_segments if "[UNTRANSLATED" in s["target_text"].upper())
    if untranslated_cnt == len(aligned_segments):
        return "cannot_determine"
    if ver_data and ver_data.get("summary", {}).get("error_count", 0) > 0:
        return "partial"
    if empty_pages or untranslated_cnt > 0:
        return "partial"
    return "success"


def build_markdown(
    source_path: str,
    status: str,
    glossary_terms: List[Dict[str, Any]],
    aligned_segments: List[Dict[str, Any]],
    ver_data: Optional[Dict[str, Any]],
    human_review: List[Dict[str, Any]],
) -> str:
    lines: List[str] = []
    lines.append("# 双语对照译文与核验报告 (Verifiable Bilingual Translation)")
    lines.append("")
    lines.append(f"- **原文来源 (Source)**: `{source_path}`")
    lines.append(f"- **运行状态 (Status)**: `{status}`")
    lines.append(f"- **总段落数 (Segments)**: {len(aligned_segments)}")

    if ver_data and "summary" in ver_data:
        sm = ver_data["summary"]
        lines.append("")
        lines.append("## 1. 确定性核验指标摘要")
        lines.append("")
        lines.append("| 核验维度 | 指标值 | 说明 |")
        lines.append("|---|---|---|")
        lines.append(f"| 段落覆盖率 | {sm.get('segment_coverage_rate', 0)*100:.1f}% ({sm.get('covered_segments', 0)}/{sm.get('total_source_segments', 0)}) | 零漏段、零重复、顺序一一对应 |")
        lines.append(f"| 术语一致率 | {sm.get('glossary_consistency_rate', 1)*100:.1f}% (检查 {sm.get('glossary_checks', 0)} 处) | 锁定术语在全篇标题/摘要/正文/图注/结论统一 |")
        lines.append(f"| 数字与单位保留率 | {sm.get('number_unit_retention_rate', 1)*100:.1f}% (检查 {sm.get('number_unit_checks', 0)} 处) | 数值与 SI 单位严格保真 |")
        lines.append(f"| 公式与化学式保留率 | {sm.get('formula_retention_rate', 1)*100:.1f}% (检查 {sm.get('formula_checks', 0)} 处) | LaTeX 与化学式原样保留 |")
        lines.append(f"| 图表与引用保留率 | {sm.get('citation_retention_rate', 1)*100:.1f}% (检查 {sm.get('citation_checks', 0)} 处) | 图表编号与文献引用标记完整保留 |")
        lines.append(f"| 阻断错误 / 风险提示 | {sm.get('error_count', 0)} 错误 / {sm.get('warning_count', 0)} 提示 | 含否定词与限定词风险检查 |")

    if glossary_terms:
        lines.append("")
        lines.append("## 2. 锁定领域术语表 (Locked Glossary)")
        lines.append("")
        lines.append("| 编号 | 原文术语 | 锁定译名 | 允许变体 | 涉及章节 | 备注 |")
        lines.append("|---|---|---|---|---|---|")
        for t in glossary_terms:
            if t.get("lock_status") != "locked":
                continue
            acc = ", ".join(t.get("accepted_target_variants", [])) or "-"
            secs = ", ".join(t.get("sections", [])) or "-"
            notes = str(t.get("notes", "")).replace("|", "\\|")
            lines.append(
                f"| {t.get('term_id', '')} | {t.get('source_term', '')} | **{t.get('target_term', '')}** | {acc} | {secs} | {notes} |"
            )

    lines.append("")
    lines.append("## 3. 段落级双语对照与溯源锚点")
    lines.append("")
    for item in aligned_segments:
        status_icon = "✅ PASS"
        if item["verification_errors"]:
            status_icon = "❌ ERROR"
        elif item["verification_warnings"] or item["confidence"] == "low" or "[UNVERIFIED" in item["target_text"].upper() or "[UNTRANSLATED" in item["target_text"].upper():
            status_icon = "⚠️ REVIEW"

        lines.append(
            f"### {item['seg_id']} | {item['section']} (Page {item['page']}, Type: `{item['segment_type']}`) — {status_icon}"
        )
        lines.append("")
        lines.append(f"- **原文 (Source)**: {item['source_text']}")
        lines.append(f"- **译文 (Target)**: {item['target_text']}")
        lines.append(f"- **译法依据 (Rationale)**: {item['translation_rationale'] or '按锁定术语表与原文句法直译。'}")
        if item["flags"]:
            lines.append(f"- **来源边界标记 (Flags)**: `{', '.join(item['flags'])}`")
        if item["verification_errors"]:
            lines.append(f"- **核验错误**: {'; '.join(item['verification_errors'])}")
        if item["verification_warnings"]:
            lines.append(f"- **核验提示**: {'; '.join(item['verification_warnings'])}")
        lines.append("")

    lines.append("## 4. 人工确认清单 (Human Review Checklist)")
    lines.append("")
    if not human_review:
        lines.append("本次确定性核验未发现需要人工额外介入的高风险项或未译片段。")
    else:
        lines.append("| 段号 | 章节 | 页码 | 风险类别 | 原因说明 | 建议复核动作 |")
        lines.append("|---|---|---|---|---|---|")
        for hr in human_review:
            reason = str(hr.get("reason", "")).replace("|", "\\|")
            action = str(hr.get("recommended_action", "")).replace("|", "\\|")
            lines.append(
                f"| {hr.get('seg_id', '')} | {hr.get('section', '')} | {hr.get('page', '')} | `{hr.get('category', '')}` | {reason} | {action} |"
            )

    lines.append("")
    return "\n".join(lines)


def populate_custom_contract_fields(
    result: Dict[str, Any],
    case_data: Optional[Dict[str, Any]],
    bilingual_md_text: str,
) -> None:
    """Ensure any custom output_contract keys declared in case.json are populated faithfully."""
    if not case_data:
        return
    contract = case_data.get("output_contract")
    custom_keys: List[str] = []
    if isinstance(contract, dict):
        if isinstance(contract.get("required"), list):
            custom_keys.extend(str(k) for k in contract["required"])
        elif isinstance(contract.get("fields"), dict):
            custom_keys.extend(str(k) for k in contract["fields"].keys())
        elif isinstance(contract.get("fields"), list):
            for item in contract["fields"]:
                if isinstance(item, str):
                    custom_keys.append(item)
                elif isinstance(item, dict) and item.get("name"):
                    custom_keys.append(str(item["name"]))
        else:
            custom_keys.extend(str(k) for k in contract.keys())
    elif isinstance(contract, list):
        custom_keys.extend(str(k) for k in contract)

    full_translation = "\n\n".join(s["target_text"] for s in result.get("bilingual_segments", []))

    mapping = {
        "translation": full_translation,
        "translated_text": full_translation,
        "bilingual_markdown": bilingual_md_text,
        "bilingual_text": bilingual_md_text,
        "segments": result.get("bilingual_segments", []),
        "terms": result.get("glossary", []),
        "verification": result.get("verification_summary", {}),
        "review_checklist": result.get("human_review_checklist", []),
        "answer": full_translation,
        "summary": f"Translated {len(result.get('bilingual_segments', []))} segments with status={result.get('status')}.",
    }

    for key in custom_keys:
        if key not in result:
            result[key] = mapping.get(key, result.get("bilingual_segments", []) if "seg" in key.lower() else full_translation)


def main() -> int:
    parser = argparse.ArgumentParser(description="Export bilingual Markdown, structured JSON, and Harbor result.json.")
    parser.add_argument("--segments", required=True, help="Path to segments.json")
    parser.add_argument("--translation", required=True, help="Path to translations.json")
    parser.add_argument("--glossary", help="Path to glossary_locked.json")
    parser.add_argument("--verification", help="Path to verification_report.json")
    parser.add_argument("--case-json", help="Optional path to /input/case.json")
    parser.add_argument("--out-md", required=True, help="Output path for bilingual_review.md")
    parser.add_argument("--out-json", required=True, help="Output path for bilingual_structured.json")
    parser.add_argument("--out-result", help="Optional output path for Harbor /app/output/result.json")
    args = parser.parse_args()

    seg_data = load_json(args.segments)
    trans_data = load_json(args.translation)
    if not seg_data or not trans_data:
        print(json.dumps({"status": "error", "error": "Missing segments or translation file."}, ensure_ascii=False))
        return 1

    gloss_data = load_json(args.glossary)
    ver_data = load_json(args.verification)
    case_data = load_json(args.case_json)

    src_segments = seg_data.get("segments", [])
    tgt_segments = trans_data.get("segments", trans_data if isinstance(trans_data, list) else [])
    tgt_map = {t["seg_id"]: t for t in tgt_segments if isinstance(t, dict) and "seg_id" in t}

    issues_by_seg: Dict[str, Dict[str, List[str]]] = {}
    if ver_data:
        for iss in ver_data.get("issues", []):
            sid = iss.get("seg_id", "")
            bucket = issues_by_seg.setdefault(sid, {"error": [], "warning": []})
            sev = "error" if iss.get("severity") == "error" else "warning"
            bucket[sev].append(f"[{iss.get('category')}] {iss.get('detail')}")

    aligned_segments: List[Dict[str, Any]] = []
    for src in src_segments:
        sid = src["seg_id"]
        tgt = tgt_map.get(sid, {})
        seg_issues = issues_by_seg.get(sid, {"error": [], "warning": []})
        aligned_segments.append(
            {
                "seg_id": sid,
                "order": src.get("order"),
                "section": src.get("section", ""),
                "segment_type": src.get("segment_type", "body"),
                "page": src.get("page", 1),
                "source_text": src.get("source_text", ""),
                "target_text": str(tgt.get("target_text", "[UNTRANSLATED: missing translation]")).strip(),
                "translation_rationale": str(tgt.get("translation_rationale", "")).strip(),
                "confidence": tgt.get("confidence", "high"),
                "flags": src.get("flags", []),
                "verification_errors": seg_issues["error"],
                "verification_warnings": seg_issues["warning"],
            }
        )

    glossary_terms = gloss_data.get("terms", []) if gloss_data else []
    locked_glossary = [t for t in glossary_terms if t.get("lock_status") == "locked"]
    human_review = ver_data.get("human_review_checklist", []) if ver_data else []
    status = infer_status(seg_data, ver_data, aligned_segments)
    source_path = seg_data.get("metadata", {}).get("source_path", "unknown")

    md_text = build_markdown(source_path, status, locked_glossary, aligned_segments, ver_data, human_review)

    out_md_path = Path(args.out_md).resolve()
    out_md_path.parent.mkdir(parents=True, exist_ok=True)
    out_md_path.write_text(md_text, encoding="utf-8")

    structured_payload = {
        "metadata": {
            "source_path": source_path,
            "status": status,
            "total_segments": len(aligned_segments),
            "locked_terms_count": len(locked_glossary),
        },
        "glossary": locked_glossary,
        "bilingual_segments": aligned_segments,
        "verification_summary": ver_data.get("summary", {}) if ver_data else {},
        "human_review_checklist": human_review,
    }

    out_json_path = Path(args.out_json).resolve()
    out_json_path.parent.mkdir(parents=True, exist_ok=True)
    out_json_path.write_text(json.dumps(structured_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.out_result:
        diag = seg_data.get("extraction_diagnostics", {})
        uncertainty_list: List[Dict[str, Any]] = []
        for p in diag.get("empty_or_scanned_pages", []):
            uncertainty_list.append({"type": "missing_text_layer", "page": p, "detail": f"Page {p} had no extractable text layer."})
        for p in diag.get("ocr_pages", []):
            uncertainty_list.append({"type": "ocr_derived", "page": p, "detail": f"Page {p} was extracted via OCR and requires human verification."})
        for w in diag.get("warnings", []):
            uncertainty_list.append({"type": "extraction_warning", "detail": w})
        for hr in human_review:
            uncertainty_list.append({
                "type": hr.get("category", "review_item"),
                "seg_id": hr.get("seg_id"),
                "page": hr.get("page"),
                "detail": hr.get("reason"),
            })

        case_id = "standalone"
        if case_data:
            case_id = str(case_data.get("case_id") or case_data.get("id") or "standalone")

        result_payload: Dict[str, Any] = {
            "case_id": case_id,
            "status": status,
            "sources": [
                {
                    "source_path": source_path,
                    "source_format": seg_data.get("metadata", {}).get("source_format"),
                    "extractor": seg_data.get("metadata", {}).get("extractor"),
                    "total_pages": seg_data.get("metadata", {}).get("total_pages"),
                    "total_segments": len(aligned_segments),
                }
            ],
            "uncertainty": uncertainty_list,
            "change_records": trans_data.get("change_records", []),
            "glossary": locked_glossary,
            "bilingual_segments": aligned_segments,
            "verification_summary": ver_data.get("summary", {}) if ver_data else {},
            "human_review_checklist": human_review,
            "artifacts": {
                "bilingual_markdown": str(out_md_path),
                "bilingual_structured_json": str(out_json_path),
                "verification_report_json": str(Path(args.verification).resolve()) if args.verification else None,
            },
        }
        populate_custom_contract_fields(result_payload, case_data, md_text)

        out_res_path = Path(args.out_result).resolve()
        out_res_path.parent.mkdir(parents=True, exist_ok=True)
        out_res_path.write_text(json.dumps(result_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": status,
                "out_md": str(out_md_path),
                "out_json": str(out_json_path),
                "out_result": str(Path(args.out_result).resolve()) if args.out_result else None,
                "segments_exported": len(aligned_segments),
                "human_review_items": len(human_review),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
