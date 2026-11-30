#!/usr/bin/env python3
"""
render_notes.py
Render verified structured literature notes JSON into a clean, reusable Markdown paper card
with YAML frontmatter, section-aligned summaries, searchable knowledge table,
source anchor citations, and a human verification checklist.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


def format_anchor(anc: Dict[str, Any]) -> str:
    parts: List[str] = []
    if anc.get("page") is not None:
        parts.append(f"p.{anc['page']}")
    if anc.get("section_id"):
        parts.append(str(anc["section_id"]))
    if anc.get("paragraph_id"):
        parts.append(str(anc["paragraph_id"]))
    if anc.get("figure_or_table"):
        parts.append(str(anc["figure_or_table"]))
    loc = " | ".join(parts) if parts else "anchor"
    quote = str(anc.get("verbatim_quote", "")).strip()
    if quote:
        short_q = quote if len(quote) <= 100 else quote[:97] + "..."
        return f"`[{loc}]` — “{short_q}”"
    return f"`[{loc}]`"


def format_anchor_list(anchors: Optional[List[Dict[str, Any]]]) -> str:
    if not anchors:
        return "_未提供原文锚点_"
    return "; ".join(format_anchor(a) for a in anchors)


def md_escape(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ").strip()


def render_markdown(
    notes: Dict[str, Any], verification_report: Optional[Dict[str, Any]] = None
) -> str:
    meta = notes.get("metadata", {})
    card = notes.get("paper_card", {})
    sections = notes.get("section_summaries", [])
    k_items = notes.get("knowledge_items", [])
    human_review = notes.get("human_review_items", [])

    title = meta.get("title") or "Untitled Paper"
    authors = meta.get("authors") or []
    year = meta.get("year") or "unreported"
    case_id = notes.get("case_id") or "local"
    status = notes.get("status") or "partial"
    tags = meta.get("tags") or ["literature-note", "structured-card"]

    ver_passed = verification_report.get("passed") if verification_report else "not_run"
    hit_rate = (
        verification_report.get("checks", {})
        .get("anchors_and_quotes", {})
        .get("hit_rate", "N/A")
        if verification_report
        else "N/A"
    )
    sec_recall = (
        verification_report.get("checks", {})
        .get("section_alignment", {})
        .get("recall", "N/A")
        if verification_report
        else "N/A"
    )
    gen_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    lines: List[str] = []
    # YAML frontmatter
    lines.append("---")
    lines.append(f'title: "{str(title).replace(chr(34), chr(39))}"')
    lines.append(f"authors: {json.dumps(authors, ensure_ascii=False)}")
    lines.append(f'year: "{year}"')
    lines.append(f'case_id: "{case_id}"')
    lines.append(f'status: "{status}"')
    lines.append(f"verification_passed: {json.dumps(ver_passed)}")
    lines.append(f"anchor_hit_rate: {json.dumps(hit_rate)}")
    lines.append(f"section_recall: {json.dumps(sec_recall)}")
    lines.append(f"tags: {json.dumps(tags, ensure_ascii=False)}")
    lines.append(f'generated_at: "{gen_at}"')
    lines.append("---")
    lines.append("")

    lines.append(f"# {title}")
    lines.append("")
    if authors:
        lines.append(f"- **作者**：{', '.join(str(a) for a in authors)}")
    if meta.get("venue"):
        lines.append(f"- **来源/期刊**：{meta['venue']} ({year})")
    elif year != "unreported":
        lines.append(f"- **年份**：{year}")
    if meta.get("source_file"):
        lines.append(f"- **原始文件**：`{meta['source_file']}`")
    lines.append(f"- **运行状态**：`{status}` | **确定性核验**：`{ver_passed}`（锚点命中率 `{hit_rate}`，章节对齐召回率 `{sec_recall}`）")
    lines.append("")

    # 1. Unified Paper Card
    lines.append("## 1. 统一字段论文卡片（Paper Card）")
    lines.append("")

    def render_card_field(label: str, val: Any) -> None:
        lines.append(f"### {label}")
        if isinstance(val, dict):
            if val.get("summary"):
                lines.append(str(val["summary"]))
            if val.get("preconditions"):
                lines.append("")
                lines.append("**前提条件 / 适用边界**：")
                pre = val["preconditions"]
                if isinstance(pre, list):
                    for p in pre:
                        lines.append(f"- {p}")
                else:
                    lines.append(f"- {pre}")
            if val.get("details"):
                lines.append("")
                det = val["details"]
                if isinstance(det, list):
                    for d in det:
                        lines.append(f"- {d}")
                else:
                    lines.append(str(det))
            if val.get("anchors"):
                lines.append("")
                lines.append(f"**原文依据**：{format_anchor_list(val['anchors'])}")
        elif isinstance(val, list):
            if not val:
                lines.append("_无_")
            else:
                for idx, item in enumerate(val, start=1):
                    if isinstance(item, dict):
                        stmt = item.get("statement") or item.get("item") or item.get("summary") or json.dumps(item, ensure_ascii=False)
                        lines.append(f"{idx}. **{stmt}**")
                        if item.get("preconditions") or item.get("conditions"):
                            pre = item.get("preconditions") or item.get("conditions")
                            pre_str = "; ".join(pre) if isinstance(pre, list) else str(pre)
                            lines.append(f"   - 前提条件：{pre_str}")
                        if item.get("metrics") or item.get("quantitative_result"):
                            lines.append(f"   - 量化结果：{item.get('metrics') or item.get('quantitative_result')}")
                        if item.get("reason"):
                            lines.append(f"   - 说明/原因：{item['reason']}")
                        if item.get("anchors"):
                            lines.append(f"   - 原文依据：{format_anchor_list(item['anchors'])}")
                    else:
                        lines.append(f"{idx}. {item}")
        else:
            lines.append(str(val) if val else "_未报告_")
        lines.append("")

    render_card_field("研究问题（Research Question）", card.get("research_question"))
    render_card_field("数据与材料（Data & Materials）", card.get("data_and_materials"))
    render_card_field("方法与前提条件（Methods & Preconditions）", card.get("methods_and_conditions"))
    render_card_field("主要发现（Key Findings）", card.get("key_findings"))
    render_card_field("结论（Conclusions）", card.get("conclusions"))
    render_card_field("局限性（Limitations）", card.get("limitations"))
    render_card_field("未报告或无法判断项（Unreported / Uncertain）", card.get("unreported_or_uncertain"))

    # 2. Section-aligned summaries
    lines.append("## 2. 原文章节对齐摘要（Section-Aligned Summary）")
    lines.append("")
    for sec in sections:
        sid = sec.get("section_id", "")
        stitle = sec.get("section_title", "")
        level = int(sec.get("level", 1))
        hashes = "###" if level <= 1 else "####"
        lines.append(f"{hashes} `{sid}` {stitle}")
        if sec.get("purpose"):
            lines.append(f"- **本节目的**：{sec['purpose']}")
        if sec.get("methods_or_arguments"):
            lines.append(f"- **方法/论证**：{sec['methods_or_arguments']}")
        if sec.get("key_results"):
            lines.append(f"- **核心结果**：{sec['key_results']}")
        if sec.get("section_conclusion"):
            lines.append(f"- **本节结论**：{sec['section_conclusion']}")
        if sec.get("transitions_to_next"):
            lines.append(f"- **与后文承接**：{sec['transitions_to_next']}")
        lines.append(f"- **原文锚点**：{format_anchor_list(sec.get('anchors'))}")
        lines.append("")

    # 3. Searchable Knowledge Items
    lines.append("## 3. 可检索知识点清单（Searchable Knowledge Items）")
    lines.append("")
    if k_items:
        lines.append("| ID | 规范术语 | 缩写/同义归一 | 类别 | 核心内容与前提条件 | 原文锚点与短引 |")
        lines.append("|---|---|---|---|---|---|")
        for item in k_items:
            kid = md_escape(item.get("item_id", ""))
            term = md_escape(item.get("canonical_term", ""))
            aliases = list(item.get("abbreviations", []) or []) + list(item.get("aliases", []) or [])
            alias_str = md_escape(", ".join(str(a) for a in aliases) if aliases else "—")
            cat = md_escape(item.get("category", "concept"))
            stmt = md_escape(item.get("statement", ""))
            pre = item.get("preconditions")
            if pre:
                pre_s = "; ".join(pre) if isinstance(pre, list) else str(pre)
                stmt = f"{stmt} *(前提: {md_escape(pre_s)})*"
            anc_s = md_escape(format_anchor_list(item.get("anchors")))
            lines.append(f"| {kid} | **{term}** | {alias_str} | `{cat}` | {stmt} | {anc_s} |")
        lines.append("")
    else:
        lines.append("_本篇未抽取独立知识点条目。_")
        lines.append("")

    # 4. Human Review Queue
    lines.append("## 4. 机器核验与人工确认边界（Human Review Checklist）")
    lines.append("")
    if human_review:
        for hr in human_review:
            if isinstance(hr, dict):
                item_txt = hr.get("item") or hr.get("description") or json.dumps(hr, ensure_ascii=False)
                reason = hr.get("reason") or ""
                loc = hr.get("location") or ""
                extra = f"（位置：`{loc}`；原因：{reason}）" if (loc or reason) else ""
                lines.append(f"- [ ] {item_txt}{extra}")
            else:
                lines.append(f"- [ ] {hr}")
    else:
        lines.append("- [x] 当前未检出必须人工接管的缺失项或冲突项（仍建议复核图表视觉细节）。")
    lines.append("")

    # 5. Verification Audit Summary
    if verification_report:
        lines.append("## 5. 确定性核验记录（Verification Audit）")
        lines.append("")
        checks = verification_report.get("checks", {})
        lines.append(f"- **总体通过**：`{verification_report.get('passed')}`（错误 `{verification_report.get('total_errors')}`，警告 `{verification_report.get('total_warnings')}`）")
        sa = checks.get("section_alignment", {})
        lines.append(f"- **章节对齐**：召回率 `{sa.get('recall')}`，顺序一致 `{sa.get('order_preserved')}`")
        aq = checks.get("anchors_and_quotes", {})
        lines.append(f"- **锚点与逐字短引**：`{aq.get('verified_anchors')}/{aq.get('total_anchors')}`（命中率 `{aq.get('hit_rate')}`）")
        tc = checks.get("terminology_consistency", {})
        lines.append(f"- **术语一致性**：共 `{tc.get('item_count')}` 条知识点，唯一规范术语 `{tc.get('unique_canonical_terms')}` 个")
        hc = checks.get("harbor_output_contract", {})
        if hc.get("checked"):
            lines.append(f"- **Harbor 契约校验**：`{hc.get('passed')}`")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Render structured literature notes JSON into Markdown.")
    parser.add_argument("--notes", required=True, help="Path to structured notes JSON")
    parser.add_argument("--report", default=None, help="Optional path to verification_report.json")
    parser.add_argument("--out", required=True, help="Output Markdown file path")
    args = parser.parse_args()

    notes = json.loads(Path(args.notes).read_text(encoding="utf-8"))
    report = json.loads(Path(args.report).read_text(encoding="utf-8")) if args.report and Path(args.report).exists() else None

    md = render_markdown(notes, report)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md, encoding="utf-8")
    print(json.dumps({"status": "ok", "output_markdown": str(out_path), "bytes": len(md.encode("utf-8"))}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
