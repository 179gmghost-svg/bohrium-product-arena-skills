#!/usr/bin/env python3
"""
build_evidence_matrix.py

Parses candidate literature sources (BibTeX, JSON, JSONL, CSV, Markdown, TXT, PDF)
and paper draft/experiment materials to build:
  1. evidence_matrix_template.json (closed literature pool + structured templates)
  2. paper_claims_inventory.json (verifiable figures, tables, sections, metrics, modules)

Zero third-party dependencies (Python 3.8+ standard library only).
"""

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


SUPPORTED_LIT_EXTS = {".bib", ".json", ".jsonl", ".csv", ".md", ".txt", ".pdf"}
SUPPORTED_DRAFT_EXTS = {".md", ".txt", ".tex", ".json", ".pdf"}


def read_text_file(path: Path) -> Tuple[str, Optional[str]]:
    """Read UTF-8 text from a file, with pdftotext fallback for PDFs."""
    if path.suffix.lower() == ".pdf":
        pdftotext_bin = shutil.which("pdftotext")
        if not pdftotext_bin:
            return "", f"PDF file '{path}' could not be parsed: pdftotext is not installed."
        try:
            proc = subprocess.run(
                [pdftotext_bin, str(path), "-"],
                capture_output=True,
                text=True,
                check=True,
                timeout=60,
            )
            text = proc.stdout.strip()
            if not text:
                return "", f"PDF file '{path}' returned empty text (possibly scanned image requiring OCR)."
            return text, None
        except Exception as exc:
            return "", f"Failed to extract text from PDF '{path}': {exc}"
    try:
        return path.read_text(encoding="utf-8", errors="replace"), None
    except Exception as exc:
        return "", f"Failed to read '{path}': {exc}"


def collect_files(paths: List[str], allowed_exts: set) -> List[Path]:
    """Expand files and directories into a sorted list of supported file paths."""
    collected: List[Path] = []
    for raw in paths:
        p = Path(raw)
        if not p.exists():
            continue
        if p.is_file():
            collected.append(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file() and child.suffix.lower() in allowed_exts:
                    collected.append(child)
    # Deduplicate preserving order
    seen = set()
    unique: List[Path] = []
    for p in collected:
        rp = p.resolve()
        if rp not in seen:
            seen.add(rp)
            unique.append(p)
    return unique


def clean_bib_value(val: str) -> str:
    val = val.strip()
    if (val.startswith("{") and val.endswith("}")) or (val.startswith('"') and val.endswith('"')):
        val = val[1:-1].strip()
    val = re.sub(r"\s+", " ", val)
    return val


def parse_bibtex(text: str, source_file: str) -> List[Dict[str, Any]]:
    """Parse BibTeX entries into normalized literature dicts."""
    entries: List[Dict[str, Any]] = []
    pattern = re.compile(r"@(\w+)\s*\{\s*([^,\s]+)\s*,", re.IGNORECASE)
    matches = list(pattern.finditer(text))
    for idx, m in enumerate(matches):
        entry_type = m.group(1).lower()
        if entry_type in {"comment", "preamble", "string"}:
            continue
        cite_key = m.group(2).strip()
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        body = text[start:end]

        fields: Dict[str, str] = {}
        # Parse key = {value} or key = "value" or key = number
        i = 0
        n = len(body)
        while i < n:
            field_m = re.match(r"\s*([A-Za-z_][A-Za-z0-9_-]*)\s*=\s*", body[i:])
            if not field_m:
                i += 1
                continue
            fname = field_m.group(1).lower()
            i += field_m.end()
            if i >= n:
                break
            if body[i] == "{":
                depth = 0
                val_start = i
                while i < n:
                    if body[i] == "{":
                        depth += 1
                    elif body[i] == "}":
                        depth -= 1
                        if depth == 0:
                            i += 1
                            break
                    i += 1
                fields[fname] = clean_bib_value(body[val_start:i])
            elif body[i] == '"':
                val_start = i
                i += 1
                while i < n:
                    if body[i] == '"' and body[i - 1] != "\\":
                        i += 1
                        break
                    i += 1
                fields[fname] = clean_bib_value(body[val_start:i])
            else:
                val_start = i
                while i < n and body[i] not in ",}\n\r":
                    i += 1
                fields[fname] = clean_bib_value(body[val_start:i])

        venue = fields.get("journal") or fields.get("booktitle") or fields.get("publisher") or fields.get("venue") or ""
        doi_or_url = fields.get("doi") or fields.get("url") or ""
        entries.append(
            normalize_lit_item(
                {
                    "cite_key": cite_key,
                    "authors": fields.get("author", ""),
                    "year": fields.get("year", ""),
                    "title": fields.get("title", ""),
                    "venue": venue,
                    "doi_or_url": doi_or_url,
                    "abstract_or_excerpt": fields.get("abstract", fields.get("note", "")),
                    "is_key_work": fields.get("keywords", "").lower().find("key") != -1 or True,
                },
                source_file,
            )
        )
    return entries


def parse_json_lit(text: str, source_file: str, is_jsonl: bool = False) -> List[Dict[str, Any]]:
    raw_items: List[Dict[str, Any]] = []
    if is_jsonl:
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    raw_items.append(obj)
            except json.JSONDecodeError:
                continue
    else:
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return []
        if isinstance(data, list):
            raw_items = [x for x in data if isinstance(x, dict)]
        elif isinstance(data, dict):
            for key in ("references", "literature", "literature_pool", "papers", "items", "citations"):
                if isinstance(data.get(key), list):
                    raw_items = [x for x in data[key] if isinstance(x, dict)]
                    break
            if not raw_items and ("title" in data or "cite_key" in data or "id" in data):
                raw_items = [data]

    entries: List[Dict[str, Any]] = []
    for idx, item in enumerate(raw_items, 1):
        cite_key = str(
            item.get("cite_key")
            or item.get("key")
            or item.get("id")
            or f"ref{idx}"
        ).strip()
        authors = item.get("authors") or item.get("author") or ""
        if isinstance(authors, list):
            authors = "; ".join(str(a) for a in authors)
        venue = item.get("venue") or item.get("journal") or item.get("booktitle") or item.get("source") or ""
        abstract = item.get("abstract_or_excerpt") or item.get("abstract") or item.get("summary") or item.get("notes") or ""
        entries.append(
            normalize_lit_item(
                {
                    "cite_key": cite_key,
                    "authors": str(authors),
                    "year": str(item.get("year", "")),
                    "title": str(item.get("title", "")),
                    "venue": str(venue),
                    "doi_or_url": str(item.get("doi") or item.get("url") or item.get("doi_or_url") or ""),
                    "abstract_or_excerpt": str(abstract),
                    "is_key_work": bool(item.get("is_key_work", True)),
                },
                source_file,
            )
        )
    return entries


def parse_csv_lit(text: str, source_file: str) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    reader = csv.DictReader(text.splitlines())
    for idx, row in enumerate(reader, 1):
        lower_row = {str(k).strip().lower(): (v or "").strip() for k, v in row.items() if k is not None}
        cite_key = lower_row.get("cite_key") or lower_row.get("key") or lower_row.get("id") or f"ref{idx}"
        entries.append(
            normalize_lit_item(
                {
                    "cite_key": cite_key,
                    "authors": lower_row.get("authors") or lower_row.get("author") or "",
                    "year": lower_row.get("year") or "",
                    "title": lower_row.get("title") or "",
                    "venue": lower_row.get("venue") or lower_row.get("journal") or lower_row.get("source") or "",
                    "doi_or_url": lower_row.get("doi") or lower_row.get("url") or "",
                    "abstract_or_excerpt": lower_row.get("abstract") or lower_row.get("summary") or "",
                    "is_key_work": lower_row.get("is_key_work", "true").lower() not in {"false", "0", "no"},
                },
                source_file,
            )
        )
    return entries


def parse_markdown_or_text_lit(text: str, source_file: str) -> List[Dict[str, Any]]:
    """Heuristic parser for Markdown/TXT reference lists."""
    entries: List[Dict[str, Any]] = []
    # Split by headings or numbered/bracketed blocks like [key] or [1] or 1.
    blocks = re.split(r"\n(?=(?:#{1,4}\s+|\[@?[A-Za-z0-9_:-]+\]\s+|\d+\.\s+))", text.strip())
    for idx, block in enumerate(blocks, 1):
        block = block.strip()
        if len(block) < 15:
            continue
        first_line = block.splitlines()[0].strip()
        key_match = re.match(r"^(?:#{1,4}\s+)?\[@?([A-Za-z0-9_:-]+)\]", first_line)
        if key_match:
            cite_key = key_match.group(1)
        else:
            # Try to derive author+year key
            yr_m = re.search(r"\b(19\d{2}|20\d{2})\b", block)
            year_s = yr_m.group(1) if yr_m else str(idx)
            cite_key = f"ref_{idx}_{year_s}"

        year_m = re.search(r"\b(19\d{2}|20\d{2})\b", block)
        year = year_m.group(1) if year_m else ""

        # Extract labeled fields if present
        def find_field(labels: List[str]) -> str:
            for lbl in labels:
                m = re.search(rf"(?im)^\s*(?:[-*]\s*)?\**{lbl}\**\s*[:：]\s*(.+)$", block)
                if m:
                    return m.group(1).strip()
            return ""

        title = find_field(["title", "标题", "论文"])
        authors = find_field(["authors?", "作者"])
        venue = find_field(["venue", "journal", "conference", "booktitle", "source", "期刊", "会议", "来源"])
        abstract = find_field(["abstract", "summary", "摘要", "核心结论"])
        doi_or_url = find_field(["doi", "url", "link"])

        if not title:
            cleaned_first = re.sub(r"^(?:#{1,4}\s+)?(?:\[@?[A-Za-z0-9_:-]+\]|\d+\.)\s*", "", first_line).strip()
            title = cleaned_first[:180]
        if not abstract:
            abstract = re.sub(r"\s+", " ", block)[:600]

        entries.append(
            normalize_lit_item(
                {
                    "cite_key": cite_key,
                    "authors": authors,
                    "year": year,
                    "title": title,
                    "venue": venue,
                    "doi_or_url": doi_or_url,
                    "abstract_or_excerpt": abstract,
                    "is_key_work": True,
                },
                source_file,
            )
        )
    return entries


def normalize_lit_item(raw: Dict[str, Any], source_file: str) -> Dict[str, Any]:
    authors = str(raw.get("authors", "")).strip()
    year = str(raw.get("year", "")).strip()
    title = str(raw.get("title", "")).strip()
    venue = str(raw.get("venue", "")).strip()

    missing = []
    if not authors:
        missing.append("authors")
    if not year:
        missing.append("year")
    if not title:
        missing.append("title")
    if not venue:
        missing.append("venue")

    return {
        "cite_key": str(raw.get("cite_key", "")).strip(),
        "authors": authors,
        "year": year,
        "title": title,
        "venue": venue,
        "doi_or_url": str(raw.get("doi_or_url", "")).strip(),
        "is_key_work": bool(raw.get("is_key_work", True)),
        "metadata_complete": len(missing) == 0,
        "missing_fields": missing,
        "source_file": source_file,
        "abstract_or_excerpt": str(raw.get("abstract_or_excerpt", "")).strip(),
        "route_group": "",
        "problem_setting": "",
        "method_route": "",
        "data_and_evaluation": "",
        "core_conclusion": "",
        "applicability_conditions": "",
        "limitation": "",
    }


def extract_numbers_from_text(text: str) -> List[str]:
    """Extract quantitative metrics (percentages, multipliers, decimals with units, p-values, etc.)."""
    pattern = re.compile(
        r"(?:[+-]?\d+(?:,\d{3})*(?:\.\d+)?\s*(?:%|×|x|X|倍|eV|meV|ms|s|Hz|kHz|MHz|GHz|GB|MB|K|nm|μm|mm|cm|m|kg|g|mg|mol|kcal/mol|kJ/mol|dB|fps|FLOPs|GFLOPs|M|B)\b)"
        r"|(?:(?:MAE|RMSE|MSE|R2|R\^2|F1|AUC|AUROC|AP|mAP|BLEU|ROUGE|PSNR|SSIM|Acc|Accuracy|Precision|Recall|Top-1|Top-5|IoU|mIoU|Perplexity|PPL)\s*[:=≈]?\s*[+-]?\d+(?:\.\d+)?%?)"
        r"|(?:\b\d+\.\d+\b)",
        re.IGNORECASE,
    )
    found = []
    for m in pattern.finditer(text):
        tok = re.sub(r"\s+", " ", m.group(0).strip())
        if tok not in found:
            found.append(tok)
    return found


def extract_paper_claims(draft_files: List[Path]) -> Tuple[List[Dict[str, Any]], List[str], List[str]]:
    """Extract verifiable evidence items (figures, tables, sections, metrics, method modules) from paper draft."""
    claims: List[Dict[str, Any]] = []
    all_numbers: List[str] = []
    warnings: List[str] = []
    counter = 1

    fig_re = re.compile(r"\b(?:Figure|Fig\.?)\s*(\d+[A-Za-z]?)\b|图\s*(\d+[A-Za-z]?)", re.IGNORECASE)
    tab_re = re.compile(r"\b(?:Table|Tab\.?)\s*(\d+[A-Za-z]?)\b|表\s*(\d+[A-Za-z]?)", re.IGNORECASE)
    sec_re = re.compile(r"\b(?:Section|Sec\.?)\s*(\d+(?:\.\d+)*)\b|第\s*(\d+(?:\.\d+)*)\s*[章节]", re.IGNORECASE)
    heading_re = re.compile(r"^\s*(#{1,4})\s+(.+)$")

    for path in draft_files:
        text, err = read_text_file(path)
        if err:
            warnings.append(err)
            continue
        for num in extract_numbers_from_text(text):
            if num not in all_numbers:
                all_numbers.append(num)
            # Also store bare numeric string for flexible matching
            bare = re.findall(r"\d+(?:\.\d+)?%?", num)
            for b in bare:
                if b not in all_numbers:
                    all_numbers.append(b)

        lines = text.splitlines()
        for line_no, raw_line in enumerate(lines, 1):
            line = raw_line.strip()
            if not line:
                continue

            # Headings / Method modules
            hm = heading_re.match(line)
            if hm:
                title = hm.group(2).strip()
                claims.append(
                    {
                        "evidence_id": f"E{counter:02d}",
                        "type": "section",
                        "label": title,
                        "excerpt": title,
                        "metrics": extract_numbers_from_text(title),
                        "source_file": str(path),
                        "line_number": line_no,
                    }
                )
                counter += 1
                continue

            matched_types: List[Tuple[str, str]] = []
            for fm in fig_re.finditer(line):
                lbl = f"Figure {fm.group(1) or fm.group(2)}"
                matched_types.append(("figure", lbl))
            for tm in tab_re.finditer(line):
                lbl = f"Table {tm.group(1) or tm.group(2)}"
                matched_types.append(("table", lbl))
            for sm in sec_re.finditer(line):
                lbl = f"Section {sm.group(1) or sm.group(2)}"
                matched_types.append(("section_ref", lbl))

            line_metrics = extract_numbers_from_text(line)
            if matched_types:
                primary_type, primary_label = matched_types[0]
                claims.append(
                    {
                        "evidence_id": f"E{counter:02d}",
                        "type": primary_type,
                        "label": primary_label,
                        "excerpt": line[:320],
                        "metrics": line_metrics,
                        "source_file": str(path),
                        "line_number": line_no,
                    }
                )
                counter += 1
            elif line_metrics:
                claims.append(
                    {
                        "evidence_id": f"E{counter:02d}",
                        "type": "metric",
                        "label": ", ".join(line_metrics[:3]),
                        "excerpt": line[:320],
                        "metrics": line_metrics,
                        "source_file": str(path),
                        "line_number": line_no,
                    }
                )
                counter += 1
            elif re.search(r"(?:提出|设计|构建|模块|框架|算法|propose|design|module|framework|architecture|mechanism)", line, re.IGNORECASE) and len(line) >= 20:
                claims.append(
                    {
                        "evidence_id": f"E{counter:02d}",
                        "type": "method_module",
                        "label": "Method Description",
                        "excerpt": line[:320],
                        "metrics": [],
                        "source_file": str(path),
                        "line_number": line_no,
                    }
                )
                counter += 1

    return claims, all_numbers, warnings


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build evidence_matrix_template.json and paper_claims_inventory.json from raw literature and paper draft files."
    )
    parser.add_argument("--case-json", default="", help="Path to /input/case.json (optional).")
    parser.add_argument("--task-md", default="", help="Path to /input/task.md (optional).")
    parser.add_argument("--literature", nargs="*", default=[], help="One or more literature files or directories (.bib/.json/.jsonl/.csv/.md/.txt/.pdf).")
    parser.add_argument("--paper-draft", nargs="*", default=[], help="One or more paper draft/experiment files or directories (.md/.txt/.tex/.json/.pdf).")
    parser.add_argument("--output-dir", required=True, help="Directory to write evidence_matrix_template.json and paper_claims_inventory.json.")
    args = parser.parse_args()

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    case_data: Dict[str, Any] = {}
    case_id = "unknown-case"
    language = "zh"
    citation_style = "bracket"
    if args.case_json and Path(args.case_json).exists():
        try:
            case_data = json.loads(Path(args.case_json).read_text(encoding="utf-8"))
            case_id = str(case_data.get("case_id") or case_data.get("id") or "unknown-case")
            language = str(case_data.get("language") or "zh")
            citation_style = str(case_data.get("citation_style") or "bracket")
        except Exception as exc:
            print(f"[WARN] Failed to parse case.json: {exc}", file=sys.stderr)

    lit_files = collect_files(args.literature, SUPPORTED_LIT_EXTS)
    draft_files = collect_files(args.paper_draft, SUPPORTED_DRAFT_EXTS)

    literature_pool: List[Dict[str, Any]] = []
    seen_keys = set()
    lit_warnings: List[str] = []

    for lf in lit_files:
        text, err = read_text_file(lf)
        if err:
            lit_warnings.append(err)
            continue
        ext = lf.suffix.lower()
        if ext == ".bib":
            parsed = parse_bibtex(text, str(lf))
        elif ext == ".json":
            parsed = parse_json_lit(text, str(lf), is_jsonl=False)
        elif ext == ".jsonl":
            parsed = parse_json_lit(text, str(lf), is_jsonl=True)
        elif ext == ".csv":
            parsed = parse_csv_lit(text, str(lf))
        else:
            parsed = parse_markdown_or_text_lit(text, str(lf))

        for item in parsed:
            ck = item["cite_key"]
            if ck in seen_keys:
                suffix = 2
                while f"{ck}_{suffix}" in seen_keys:
                    suffix += 1
                item["cite_key"] = f"{ck}_{suffix}"
            seen_keys.add(item["cite_key"])
            literature_pool.append(item)

    claims, all_numbers, draft_warnings = extract_paper_claims(draft_files)

    incomplete_meta_keys = [x["cite_key"] for x in literature_pool if not x["metadata_complete"]]
    diagnostics = {
        "literature_files_scanned": [str(p) for p in lit_files],
        "paper_draft_files_scanned": [str(p) for p in draft_files],
        "literature_count": len(literature_pool),
        "claims_extracted_count": len(claims),
        "incomplete_metadata_keys": incomplete_meta_keys,
        "empty_literature_pool": len(literature_pool) == 0,
        "insufficient_literature": len(literature_pool) < 2,
        "empty_paper_draft": len(claims) == 0,
        "warnings": lit_warnings + draft_warnings,
    }

    evidence_template = {
        "case_id": case_id,
        "language": language,
        "citation_style": citation_style,
        "literature_pool": literature_pool,
        "route_groups": [
            {
                "group_id": "R1",
                "group_name": "[Fill: Route 1 name by problem setting / method route]",
                "grouping_dimension": "[Fill: e.g., Method Route / Problem Setting / Evaluation Protocol]",
                "cite_keys": [],
                "shared_strengths": "",
                "shared_limitations": "",
                "comparison_with_this_paper": "",
            },
            {
                "group_id": "R2",
                "group_name": "[Fill: Route 2 name by problem setting / method route]",
                "grouping_dimension": "[Fill: e.g., Method Route / Problem Setting / Evaluation Protocol]",
                "cite_keys": [],
                "shared_strengths": "",
                "shared_limitations": "",
                "comparison_with_this_paper": "",
            },
        ],
        "gap_derivation_chain": [
            {
                "gap_id": "G1",
                "gap_statement": "[Fill: Concrete gap derived from cited limitations]",
                "supporting_cite_keys": [],
                "derived_from_limitation": "[Fill: Exact limitation or cross-paper conflict from cited works]",
                "addressed_by_method": "[Fill: Specific module/experiment in this paper]",
                "is_author_judgment": False,
            }
        ],
        "contribution_alignment": [
            {
                "contribution_id": "C1",
                "contribution_statement": "[Fill: Verifiable contribution statement]",
                "evidence_ids": [],
                "evidence_summary": "[Fill: Concrete figure/table/metric from paper_claims_inventory.json]",
                "scope_boundary": "[Fill: Explicit experimental scope and boundary conditions]",
            }
        ],
        "intake_diagnostics": diagnostics,
        "uncertainty": [],
        "human_review_items": [],
        "change_records": [],
    }

    claims_inventory = {
        "case_id": case_id,
        "source_files": [str(p) for p in draft_files],
        "claims": claims,
        "all_extracted_numbers": all_numbers,
    }

    matrix_path = out_dir / "evidence_matrix_template.json"
    claims_path = out_dir / "paper_claims_inventory.json"
    matrix_path.write_text(json.dumps(evidence_template, ensure_ascii=False, indent=2), encoding="utf-8")
    claims_path.write_text(json.dumps(claims_inventory, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[OK] Wrote {matrix_path} (literature_count={len(literature_pool)}, incomplete_meta={len(incomplete_meta_keys)})")
    print(f"[OK] Wrote {claims_path} (claims_count={len(claims)}, extracted_numbers={len(all_numbers)})")
    if diagnostics["warnings"]:
        for w in diagnostics["warnings"]:
            print(f"[WARN] {w}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
