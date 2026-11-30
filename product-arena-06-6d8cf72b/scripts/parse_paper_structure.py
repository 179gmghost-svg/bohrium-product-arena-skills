#!/usr/bin/env python3
"""
parse_paper_structure.py
Parse native section hierarchy, paragraph indices, page numbers, figure/table references,
and document quality diagnostics from PDF, Markdown, JSON, or plain-text academic papers.

Outputs:
  - <out-dir>/paper_outline.json : native heading tree, metadata, diagnostics, chunk_plan
  - <out-dir>/paragraphs.json    : indexed paragraphs with page, section_id, char spans, fig/table refs
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Heading & reference regex patterns (multilingual: English + Chinese)
# ---------------------------------------------------------------------------

RE_MD_HEADING = re.compile(r"^(#{1,4})\s+(.+?)\s*#*$")

# Numbered academic headings: "1. Introduction", "2.1 Materials and Methods", "3.2.1 ..."
RE_NUM_HEADING = re.compile(
    r"^(\d+(?:\.\d+){0,3})\.?\s+([A-Z\u4e00-\u9fff][^\n]{1,120})$"
)

# Roman numeral headings: "I. INTRODUCTION", "II. RELATED WORK", "III.A Method"
RE_ROMAN_HEADING = re.compile(
    r"^([IVX]{1,5}(?:\.[A-Z])?)\.?\s+([A-Z][^\n]{1,120})$"
)

# Chinese section headings: "一、引言", "（一）实验方法", "第1章 绪论", "第一章 引言"
RE_CN_HEADING = re.compile(
    r"^(?:第[一二三四五六七八九十\d]+[章节部分]|(?:[一二三四五六七八九十]+、)|（[一二三四五六七八九十\d]+）)\s*([^\n]{1,80})$"
)

# Standalone canonical academic section titles (case-insensitive exact line match)
CANONICAL_TITLES = {
    "abstract",
    "summary",
    "introduction",
    "background",
    "related work",
    "literature review",
    "methods",
    "methodology",
    "materials and methods",
    "experimental",
    "experimental section",
    "experiments",
    "experimental setup",
    "results",
    "results and discussion",
    "discussion",
    "conclusion",
    "conclusions",
    "conclusions and outlook",
    "limitations",
    "future work",
    "acknowledgments",
    "acknowledgements",
    "references",
    "bibliography",
    "appendix",
    "supplementary information",
    "supporting information",
    "data availability",
    "code availability",
    "摘要",
    "引言",
    "绪论",
    "研究背景",
    "相关工作",
    "实验部分",
    "材料与方法",
    "研究方法",
    "结果与讨论",
    "实验结果",
    "讨论",
    "结论",
    "结论与展望",
    "局限性",
    "致谢",
    "参考文献",
    "附录",
}

BOILERPLATE_TITLES = {
    "references",
    "bibliography",
    "acknowledgments",
    "acknowledgements",
    "data availability",
    "code availability",
    "author contributions",
    "competing interests",
    "conflict of interest",
    "参考文献",
    "致谢",
    "利益冲突",
}

RE_FIG_TABLE_EQ = re.compile(
    r"\b(?:Fig(?:ure)?s?\.?\s*S?\d+[a-zA-Z]?|Table\s*S?\d+|Eq(?:uation)?\.?\s*\(?\d+\)?|"
    r"Scheme\s*\d+|Algorithm\s*\d+)\b|(?:图\s*S?\d+[a-zA-Z]?|表\s*S?\d+|式\s*\(?\d+\)?)",
    re.IGNORECASE,
)

RE_CID_ARTIFACT = re.compile(r"\(cid:\d+\)")
RE_PAGE_MARKER = re.compile(r"<!--\s*page:\s*(\d+)\s*-->|^---\s*page\s+(\d+)\s*---$", re.IGNORECASE)
RE_CJK = re.compile(r"[\u4e00-\u9fff]")
RE_LATIN = re.compile(r"[A-Za-z]")


def detect_languages(text: str) -> List[str]:
    cjk_count = len(RE_CJK.findall(text))
    latin_count = len(RE_LATIN.findall(text))
    langs: List[str] = []
    if cjk_count >= 20:
        langs.append("zh")
    if latin_count >= 50:
        langs.append("en")
    if not langs:
        langs.append("unknown")
    return langs


def extract_refs(text: str) -> List[str]:
    seen: List[str] = []
    for m in RE_FIG_TABLE_EQ.finditer(text):
        token = re.sub(r"\s+", " ", m.group(0)).strip()
        if token not in seen:
            seen.append(token)
    return seen


def clean_line(line: str) -> str:
    return re.sub(r"[ \t]+", " ", line).strip()


def scan_formula_and_glyph_gaps(pages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    gaps: List[Dict[str, Any]] = []
    for p in pages:
        cids = RE_CID_ARTIFACT.findall(p["text"])
        if cids:
            gaps.append(
                {
                    "page": p["page"],
                    "issue": "cid_glyph_artifact",
                    "count": len(cids),
                    "note": "Unmapped font glyphs (often math equations/symbols) detected.",
                }
            )
        if "\ufffd" in p["text"]:
            gaps.append(
                {
                    "page": p["page"],
                    "issue": "replacement_char",
                    "count": p["text"].count("\ufffd"),
                    "note": "Unicode replacement characters detected; verify equations or symbols.",
                }
            )
    return gaps


# ---------------------------------------------------------------------------
# PDF extraction with multi-backend fallback & diagnostics
# ---------------------------------------------------------------------------

def extract_pdf_pages(
    pdf_path: Path, enable_ocr: bool = False
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    diagnostics: Dict[str, Any] = {
        "source_type": "pdf",
        "extractor_used": None,
        "is_encrypted": False,
        "is_scanned_or_low_text": False,
        "needs_ocr": False,
        "ocr_applied": False,
        "two_column_detected": False,
        "formula_or_figure_gaps": [],
        "warnings": [],
    }
    pages: List[Dict[str, Any]] = []

    # 1) Try PyMuPDF (fitz) - best for layout/two-column reading order
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(pdf_path))
        if doc.is_encrypted:
            diagnostics["is_encrypted"] = True
            diagnostics["warnings"].append("PDF is encrypted or password-protected.")
            return [], diagnostics

        two_col_votes = 0
        for idx, page in enumerate(doc, start=1):
            blocks = page.get_text("blocks")
            width = page.rect.width or 612.0
            mid = width / 2.0
            left_blocks = [b for b in blocks if b[6] == 0 and b[2] < mid + 25]
            right_blocks = [b for b in blocks if b[6] == 0 and b[0] > mid - 25]
            if len(left_blocks) >= 3 and len(right_blocks) >= 3:
                two_col_votes += 1
                span_blocks = [
                    b for b in blocks if b[6] == 0 and not (b[2] < mid + 25 or b[0] > mid - 25)
                ]
                ordered = (
                    sorted([b for b in span_blocks if b[1] < page.rect.height * 0.35], key=lambda x: x[1])
                    + sorted(left_blocks, key=lambda x: x[1])
                    + sorted(right_blocks, key=lambda x: x[1])
                    + sorted([b for b in span_blocks if b[1] >= page.rect.height * 0.35], key=lambda x: x[1])
                )
                text = "\n\n".join(b[4].strip() for b in ordered if b[4].strip())
            else:
                text = page.get_text("text") or ""
            pages.append({"page": idx, "text": text})
        diagnostics["extractor_used"] = "pymupdf"
        if len(pages) > 0 and two_col_votes >= max(1, len(pages) // 3):
            diagnostics["two_column_detected"] = True
        doc.close()
    except ImportError:
        pass
    except Exception as exc:
        diagnostics["warnings"].append(f"pymupdf failed: {exc}")

    # 2) Try pdfplumber
    if not pages and not diagnostics["is_encrypted"]:
        try:
            import pdfplumber  # type: ignore

            with pdfplumber.open(str(pdf_path)) as pdf:
                two_col_votes = 0
                for idx, page in enumerate(pdf.pages, start=1):
                    words = page.extract_words() or []
                    width = float(page.width or 612.0)
                    mid = width / 2.0
                    left_w = [w for w in words if float(w["x1"]) < mid + 10]
                    right_w = [w for w in words if float(w["x0"]) > mid - 10]
                    if len(left_w) > 40 and len(right_w) > 40:
                        two_col_votes += 1
                        left_crop = page.crop((0, 0, mid, page.height))
                        right_crop = page.crop((mid, 0, width, page.height))
                        t_left = left_crop.extract_text() or ""
                        t_right = right_crop.extract_text() or ""
                        text = (t_left + "\n\n" + t_right).strip()
                    else:
                        text = page.extract_text() or ""
                    pages.append({"page": idx, "text": text})
                diagnostics["extractor_used"] = "pdfplumber"
                if len(pages) > 0 and two_col_votes >= max(1, len(pages) // 3):
                    diagnostics["two_column_detected"] = True
        except ImportError:
            pass
        except Exception as exc:
            err_msg = str(exc).lower()
            if "encrypt" in err_msg or "password" in err_msg:
                diagnostics["is_encrypted"] = True
                diagnostics["warnings"].append("PDF is encrypted or password-protected.")
                return [], diagnostics
            diagnostics["warnings"].append(f"pdfplumber failed: {exc}")

    # 3) Try pypdf
    if not pages and not diagnostics["is_encrypted"]:
        try:
            from pypdf import PdfReader  # type: ignore

            reader = PdfReader(str(pdf_path))
            if reader.is_encrypted:
                try:
                    res = reader.decrypt("")
                    if res == 0:
                        diagnostics["is_encrypted"] = True
                        diagnostics["warnings"].append("PDF is encrypted or password-protected.")
                        return [], diagnostics
                except Exception:
                    diagnostics["is_encrypted"] = True
                    diagnostics["warnings"].append("PDF is encrypted or password-protected.")
                    return [], diagnostics
            for idx, page in enumerate(reader.pages, start=1):
                text = page.extract_text() or ""
                pages.append({"page": idx, "text": text})
            diagnostics["extractor_used"] = "pypdf"
        except ImportError:
            pass
        except Exception as exc:
            diagnostics["warnings"].append(f"pypdf failed: {exc}")

    # 4) Fallback to pdftotext CLI
    if not pages and not diagnostics["is_encrypted"] and shutil.which("pdftotext"):
        try:
            proc = subprocess.run(
                ["pdftotext", str(pdf_path), "-"],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                raw_pages = proc.stdout.split("\f")
                if raw_pages and not raw_pages[-1].strip():
                    raw_pages = raw_pages[:-1]
                for idx, ptext in enumerate(raw_pages, start=1):
                    pages.append({"page": idx, "text": ptext})
                diagnostics["extractor_used"] = "pdftotext"
            else:
                diagnostics["warnings"].append(f"pdftotext error: {proc.stderr.strip()}")
        except Exception as exc:
            diagnostics["warnings"].append(f"pdftotext exception: {exc}")

    if not pages:
        diagnostics["warnings"].append("No text pages could be extracted from PDF.")
        return [], diagnostics

    # Check scanned / low text density
    non_empty_chars = [len(re.sub(r"\s+", "", p["text"])) for p in pages]
    avg_chars = sum(non_empty_chars) / max(1, len(pages))
    if avg_chars < 40:
        diagnostics["is_scanned_or_low_text"] = True
        diagnostics["needs_ocr"] = True
        diagnostics["warnings"].append(
            f"Low average text density ({avg_chars:.1f} chars/page); PDF appears scanned or image-only."
        )
        if enable_ocr and shutil.which("pdftoppm") and shutil.which("tesseract"):
            ocr_pages = run_ocr_on_pdf(pdf_path, diagnostics)
            if ocr_pages:
                pages = ocr_pages
                diagnostics["ocr_applied"] = True
                diagnostics["extractor_used"] = f"{diagnostics['extractor_used']}+tesseract_ocr"

    return pages, diagnostics


def run_ocr_on_pdf(pdf_path: Path, diagnostics: Dict[str, Any]) -> List[Dict[str, Any]]:
    import tempfile

    ocr_pages: List[Dict[str, Any]] = []
    try:
        with tempfile.TemporaryDirectory(prefix="arena06_ocr_") as tmpdir:
            prefix = os.path.join(tmpdir, "page")
            subprocess.run(
                ["pdftoppm", "-png", "-r", "200", str(pdf_path), prefix],
                check=True,
                capture_output=True,
                timeout=180,
            )
            imgs = sorted(Path(tmpdir).glob("page-*.png"))
            for idx, img in enumerate(imgs, start=1):
                res = subprocess.run(
                    ["tesseract", str(img), "stdout", "-l", "eng+chi_sim"],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
                if res.returncode != 0:
                    res = subprocess.run(
                        ["tesseract", str(img), "stdout"],
                        capture_output=True,
                        text=True,
                        timeout=60,
                        check=False,
                    )
                ocr_pages.append({"page": idx, "text": res.stdout or ""})
    except Exception as exc:
        diagnostics["warnings"].append(f"OCR fallback failed: {exc}")
        return []
    return ocr_pages


# ---------------------------------------------------------------------------
# Text / Markdown / JSON loaders
# ---------------------------------------------------------------------------

def extract_text_pages(input_path: Path) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    suffix = input_path.suffix.lower()
    raw = input_path.read_text(encoding="utf-8", errors="replace")
    diagnostics: Dict[str, Any] = {
        "source_type": suffix.lstrip(".") or "txt",
        "extractor_used": "utf8_text_reader",
        "is_encrypted": False,
        "is_scanned_or_low_text": False,
        "needs_ocr": False,
        "ocr_applied": False,
        "two_column_detected": False,
        "formula_or_figure_gaps": [],
        "warnings": [],
    }

    if suffix == ".json":
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict) and isinstance(obj.get("pages"), list):
                pages = []
                for idx, item in enumerate(obj["pages"], start=1):
                    if isinstance(item, dict):
                        pages.append(
                            {
                                "page": int(item.get("page", idx)),
                                "text": str(item.get("text", "")),
                            }
                        )
                    else:
                        pages.append({"page": idx, "text": str(item)})
                return pages, diagnostics
            elif isinstance(obj, dict) and "text" in obj:
                raw = str(obj["text"])
            elif isinstance(obj, dict) and "content" in obj:
                raw = str(obj["content"])
            else:
                raw = json.dumps(obj, ensure_ascii=False, indent=2)
        except json.JSONDecodeError as exc:
            diagnostics["warnings"].append(f"JSON decode failed; treated as plain text: {exc}")

    # Support explicit form-feed \f or <!-- page: N --> markers
    if "\f" in raw:
        chunks = raw.split("\f")
        pages = [{"page": i, "text": c} for i, c in enumerate(chunks, start=1) if c.strip()]
        return pages, diagnostics

    pages_map: Dict[int, List[str]] = {}
    page_order: List[int] = []
    current_page = 1
    has_marker = False
    for line in raw.splitlines():
        m = RE_PAGE_MARKER.match(line.strip())
        if m:
            has_marker = True
            current_page = int(m.group(1) or m.group(2))
            if current_page not in pages_map:
                pages_map[current_page] = []
                page_order.append(current_page)
        else:
            if current_page not in pages_map:
                pages_map[current_page] = []
                page_order.append(current_page)
            pages_map[current_page].append(line)

    if has_marker:
        pages_by_marker = [
            {"page": pno, "text": "\n".join(pages_map[pno])}
            for pno in page_order
            if "\n".join(pages_map[pno]).strip()
        ]
        return pages_by_marker, diagnostics

    return [{"page": 1, "text": raw}], diagnostics


# ---------------------------------------------------------------------------
# Native heading detection & paragraph indexing
# ---------------------------------------------------------------------------

def detect_heading(
    line: str, is_markdown: bool = False, md_level_shift: int = 0
) -> Optional[Tuple[int, str, str]]:
    """
    Returns (level, raw_numbering_or_empty, clean_title) if line is a heading, else None.
    """
    s = clean_line(line)
    if not s or len(s) > 140:
        return None

    # Markdown headings
    m_md = RE_MD_HEADING.match(s)
    if m_md:
        raw_level = len(m_md.group(1))
        level = max(1, raw_level - md_level_shift)
        title = m_md.group(2).strip()
        return (level, "", title)

    # Avoid false positives on full sentences ending with period/comma/semicolon
    if s.endswith((".", "。", ";", "；", ",", "，")) and not s.lower().rstrip(".") in CANONICAL_TITLES:
        return None

    # Canonical standalone headings (e.g., "Abstract", "INTRODUCTION", "方法与材料")
    norm_lower = re.sub(r"[:：\s]+$", "", s).lower()
    if norm_lower in CANONICAL_TITLES:
        return (1, "", s.rstrip(":："))

    # Numbered headings: "1. Introduction", "2.1 Dataset"
    m_num = RE_NUM_HEADING.match(s)
    if m_num:
        num = m_num.group(1)
        title_part = m_num.group(2).strip()
        if re.match(r"^(?:mg|ml|kg|cm|mm|nm|μm|%|°C|K|s|min|h|Hz|eV)\b", title_part):
            return None
        if len(title_part.split()) > 16:
            return None
        depth = num.count(".") + 1
        level = min(depth, 3)
        return (level, num, f"{num} {title_part}")

    # Roman numeral headings: "I. INTRODUCTION"
    m_rom = RE_ROMAN_HEADING.match(s)
    if m_rom:
        num = m_rom.group(1)
        title_part = m_rom.group(2).strip()
        if len(title_part.split()) <= 14:
            level = 2 if "." in num else 1
            return (level, num, f"{num}. {title_part}")

    # Chinese headings
    m_cn = RE_CN_HEADING.match(s)
    if m_cn:
        level = 2 if s.startswith("（") else 1
        return (level, "", s)

    # All-caps short academic heading in PDF/TXT (not markdown)
    if not is_markdown and s.isupper() and 4 <= len(s) <= 60 and len(s.split()) <= 8:
        if any(c.isalpha() for c in s) and not re.search(r"\d{4}", s):
            return (1, "", s)

    return None


def split_into_sections_and_paragraphs(
    pages: List[Dict[str, Any]], is_markdown: bool = False
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
    sections: List[Dict[str, Any]] = []
    paragraphs: List[Dict[str, Any]] = []

    sec_counter = 0
    sub_counter = 0
    p_counter = 0
    global_char_offset = 0
    inferred_title = ""
    md_level_shift = 0

    current_sec: Dict[str, Any] = {
        "section_id": "S00",
        "level": 1,
        "title": "Front Matter / Title",
        "start_page": pages[0]["page"] if pages else 1,
        "end_page": pages[0]["page"] if pages else 1,
        "paragraph_ids": [],
        "is_boilerplate": False,
        "char_count": 0,
    }
    sections.append(current_sec)

    def flush_paragraph(buf_lines: List[str], page_num: int) -> None:
        nonlocal p_counter, global_char_offset
        text = re.sub(r"\s+", " ", " ".join(buf_lines)).strip()
        if not text:
            return
        p_counter += 1
        pid = f"P{p_counter:03d}"
        start = global_char_offset
        end = start + len(text)
        global_char_offset = end + 2
        refs = extract_refs(text)
        p_obj = {
            "paragraph_id": pid,
            "section_id": current_sec["section_id"],
            "section_title": current_sec["title"],
            "page": page_num,
            "char_start": start,
            "char_end": end,
            "text": text,
            "referenced_figures_tables": refs,
        }
        paragraphs.append(p_obj)
        current_sec["paragraph_ids"].append(pid)
        current_sec["end_page"] = max(current_sec["end_page"], page_num)
        current_sec["char_count"] += len(text)

    for page_obj in pages:
        page_num = int(page_obj["page"])
        lines = page_obj["text"].splitlines()
        para_buf: List[str] = []

        for idx, raw_line in enumerate(lines):
            line = raw_line.strip()
            if not line:
                flush_paragraph(para_buf, page_num)
                para_buf = []
                continue

            # Capture paper title from first Markdown H1 (and shift ## -> level 1, ### -> level 2)
            if not inferred_title and page_num == 1:
                if is_markdown and line.startswith("# ") and not line.startswith("## "):
                    inferred_title = line[2:].strip()
                    md_level_shift = 1
                    continue
                elif not is_markdown and idx < 5 and len(line) > 10:
                    inferred_title = line

            heading = detect_heading(line, is_markdown=is_markdown, md_level_shift=md_level_shift)
            if heading is not None:
                flush_paragraph(para_buf, page_num)
                para_buf = []
                level, _num, title = heading
                if level == 1:
                    sec_counter += 1
                    sub_counter = 0
                    sec_id = f"S{sec_counter:02d}"
                else:
                    if sec_counter == 0:
                        sec_counter = 1
                    sub_counter += 1
                    sec_id = f"S{sec_counter:02d}.{sub_counter}"

                clean_t = re.sub(r"^[\dIVX\.]+[\s\.]*", "", title).strip().lower()
                is_boiler = clean_t in BOILERPLATE_TITLES

                current_sec = {
                    "section_id": sec_id,
                    "level": level,
                    "title": title,
                    "start_page": page_num,
                    "end_page": page_num,
                    "paragraph_ids": [],
                    "is_boilerplate": is_boiler,
                    "char_count": 0,
                }
                sections.append(current_sec)
            else:
                if para_buf and para_buf[-1].endswith("-") and re.match(r"^[a-z]", line):
                    para_buf[-1] = para_buf[-1][:-1] + line
                else:
                    para_buf.append(line)

        flush_paragraph(para_buf, page_num)

    if sections and sections[0]["section_id"] == "S00" and not sections[0]["paragraph_ids"]:
        sections = sections[1:]

    return sections, paragraphs, inferred_title


def build_chunk_plan(sections: List[Dict[str, Any]], max_chars_per_chunk: int = 18000) -> List[Dict[str, Any]]:
    chunks: List[Dict[str, Any]] = []
    cur_secs: List[str] = []
    cur_chars = 0
    for sec in sections:
        if sec.get("is_boilerplate"):
            continue
        sc = int(sec.get("char_count", 0))
        if cur_secs and cur_chars + sc > max_chars_per_chunk:
            chunks.append(
                {
                    "chunk_id": f"C{len(chunks) + 1:02d}",
                    "section_ids": cur_secs,
                    "approx_chars": cur_chars,
                }
            )
            cur_secs = []
            cur_chars = 0
        cur_secs.append(sec["section_id"])
        cur_chars += sc
    if cur_secs:
        chunks.append(
            {
                "chunk_id": f"C{len(chunks) + 1:02d}",
                "section_ids": cur_secs,
                "approx_chars": cur_chars,
            }
        )
    return chunks


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Parse native section skeleton and paragraph anchors from a paper."
    )
    parser.add_argument("--input", required=True, help="Path to PDF, Markdown, JSON, or TXT paper.")
    parser.add_argument("--out-dir", default="/app/work", help="Directory to write paper_outline.json and paragraphs.json.")
    parser.add_argument("--ocr", action="store_true", help="Attempt Tesseract OCR fallback if PDF is scanned.")
    args = parser.parse_args()

    input_path = Path(args.input).resolve()
    if not input_path.exists():
        print(f"ERROR: Input file not found: {input_path}", file=sys.stderr)
        return 2

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    is_pdf = input_path.suffix.lower() == ".pdf"
    is_md = input_path.suffix.lower() in {".md", ".markdown"}

    if is_pdf:
        pages, diagnostics = extract_pdf_pages(input_path, enable_ocr=args.ocr)
    else:
        pages, diagnostics = extract_text_pages(input_path)

    diagnostics["formula_or_figure_gaps"] = scan_formula_and_glyph_gaps(pages)

    full_text = "\n".join(p["text"] for p in pages)
    total_chars = len(full_text)
    total_words = len(full_text.split())
    diagnostics["total_pages"] = len(pages)
    diagnostics["total_chars"] = total_chars
    diagnostics["total_words"] = total_words
    diagnostics["detected_languages"] = detect_languages(full_text)
    diagnostics["is_long_document"] = len(pages) > 30 or total_chars > 60000

    sections, paragraphs, inferred_title = split_into_sections_and_paragraphs(pages, is_markdown=is_md)

    all_refs: List[str] = []
    for p in paragraphs:
        for r in p["referenced_figures_tables"]:
            if r not in all_refs:
                all_refs.append(r)

    chunk_plan = build_chunk_plan(sections)

    outline = {
        "source_file": str(input_path),
        "inferred_title": inferred_title or input_path.stem,
        "diagnostics": diagnostics,
        "section_count": len(sections),
        "paragraph_count": len(paragraphs),
        "detected_figures_tables_equations": all_refs,
        "sections": sections,
        "chunk_plan": chunk_plan,
    }

    outline_path = out_dir / "paper_outline.json"
    paragraphs_path = out_dir / "paragraphs.json"
    outline_path.write_text(json.dumps(outline, ensure_ascii=False, indent=2), encoding="utf-8")
    paragraphs_path.write_text(
        json.dumps({"source_file": str(input_path), "paragraphs": paragraphs}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(
        json.dumps(
            {
                "status": "blocked" if diagnostics["is_encrypted"] else ("partial" if diagnostics["needs_ocr"] and not diagnostics["ocr_applied"] else "ok"),
                "outline_path": str(outline_path),
                "paragraphs_path": str(paragraphs_path),
                "section_count": len(sections),
                "paragraph_count": len(paragraphs),
                "total_pages": len(pages),
                "warnings": diagnostics["warnings"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if not diagnostics["is_encrypted"] else 1


if __name__ == "__main__":
    sys.exit(main())
