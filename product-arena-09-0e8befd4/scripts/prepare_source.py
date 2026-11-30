#!/usr/bin/env python3
"""
prepare_source.py - Parse scientific paper inputs (PDF, JSON, Markdown, XML/JATS, TXT)
into a deterministic paragraph-indexed JSON with verifiable source metadata.

Zero third-party Python dependencies (pure Python 3 standard library, with optional
CLI/library fallback for PDF text extraction).
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


DOI_REGEX = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b")
YEAR_REGEX = re.compile(r"\b((?:19|20)\d{2})\b")
FIG_TABLE_REGEX = re.compile(
    r"\b(?:Fig(?:ure)?\.?\s*\d+[A-Za-z]?|Table\s*\d+[A-Za-z]?|Supplementary\s+(?:Fig(?:ure)?|Table)\.?\s*\d+[A-Za-z]?)\b",
    re.IGNORECASE,
)
HEADING_MD_REGEX = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
HEADING_NUM_REGEX = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+)?(Abstract|Introduction|Background|Methods|Materials and Methods|Experimental|Results|Discussion|Results and Discussion|Conclusion|Conclusions|Limitations|References|Acknowledgements?)\b.*$",
    re.IGNORECASE,
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def clean_doi(raw: str) -> str:
    return raw.rstrip(".,;:)]}>\"'")


def count_sentences(text: str) -> int:
    parts = [p.strip() for p in re.split(r"(?<=[.!?。！？])\s+", text.strip()) if p.strip()]
    return max(1, len(parts)) if text.strip() else 0


def detect_figures_tables(text: str) -> List[str]:
    seen = []
    for m in FIG_TABLE_REGEX.finditer(text):
        val = re.sub(r"\s+", " ", m.group(0).strip())
        if val not in seen:
            seen.append(val)
    return seen


def extract_metadata_from_text(text: str, filename: str) -> Dict[str, Any]:
    head = text[:4000]
    doi_match = DOI_REGEX.search(head) or DOI_REGEX.search(text)
    doi = clean_doi(doi_match.group(1)) if doi_match else "unreported"

    title = "unreported"
    authors: List[str] = []
    year: Any = "unreported"
    version = "unreported"

    # Check YAML-like frontmatter or Key: Value lines at top
    lines = [ln.strip() for ln in head.splitlines() if ln.strip()]
    for ln in lines[:25]:
        if re.match(r"^title\s*[:：]\s*(.+)$", ln, re.IGNORECASE) and title == "unreported":
            title = re.sub(r"^title\s*[:：]\s*", "", ln, flags=re.IGNORECASE).strip().strip("\"'")
        elif re.match(r"^authors?\s*[:：]\s*(.+)$", ln, re.IGNORECASE) and not authors:
            raw_auth = re.sub(r"^authors?\s*[:：]\s*", "", ln, flags=re.IGNORECASE).strip()
            authors = [a.strip() for a in re.split(r"[;；]|,\s*(?=[A-Z\u4e00-\u9fff])|\band\b", raw_auth) if a.strip()]
        elif re.match(r"^(?:year|date|published)\s*[:：]\s*(.+)$", ln, re.IGNORECASE) and year == "unreported":
            ym = YEAR_REGEX.search(ln)
            if ym:
                year = int(ym.group(1))
        elif re.match(r"^version\s*[:：]\s*(.+)$", ln, re.IGNORECASE) and version == "unreported":
            version = re.sub(r"^version\s*[:：]\s*", "", ln, flags=re.IGNORECASE).strip().strip("\"'")
        elif ln.startswith("# ") and title == "unreported":
            title = ln[2:].strip()

    if title == "unreported" and lines:
        # Fallback: first substantial non-metadata line
        for ln in lines[:5]:
            if not re.match(r"^(?:doi|authors?|year|date|version|---)\b", ln, re.IGNORECASE) and len(ln) >= 12:
                title = ln.lstrip("#").strip()
                break

    if year == "unreported":
        ym = YEAR_REGEX.search(head)
        if ym:
            year = int(ym.group(1))

    if version == "unreported":
        vm = re.search(r"\b(preprint|v\d+(?:\.\d+)?|version\s*\d+|published|manuscript)\b", head, re.IGNORECASE)
        if vm:
            version = vm.group(1).lower()

    return {
        "doi": doi,
        "title": title,
        "authors": authors,
        "year": year,
        "version": version,
        "source_file": filename,
    }


def split_paragraphs_from_pages(
    pages: List[Tuple[Optional[int], str]]
) -> List[Dict[str, Any]]:
    paragraphs: List[Dict[str, Any]] = []
    current_section = "unreported"
    p_idx = 0

    for page_num, page_text in pages:
        # Normalize line endings
        norm = page_text.replace("\r\n", "\n").replace("\r", "\n")
        # Split on blank lines
        raw_blocks = re.split(r"\n\s*\n+", norm)
        for block in raw_blocks:
            cleaned_lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
            if not cleaned_lines:
                continue

            # Check if first line is a heading
            first_line = cleaned_lines[0]
            md_h = HEADING_MD_REGEX.match(first_line)
            if md_h:
                current_section = md_h.group(2).strip()
                cleaned_lines = cleaned_lines[1:]
                if not cleaned_lines:
                    continue
            elif len(cleaned_lines) == 1 and len(first_line) < 90 and HEADING_NUM_REGEX.match(first_line):
                current_section = first_line
                continue
            elif len(cleaned_lines) > 1 and len(first_line) < 70 and HEADING_NUM_REGEX.match(first_line):
                current_section = first_line
                cleaned_lines = cleaned_lines[1:]

            # Skip standalone frontmatter delimiters
            if all(re.match(r"^-{3,}$", ln) for ln in cleaned_lines):
                continue

            # Join soft-wrapped lines cleanly (fix PDF hyphenation)
            joined = ""
            for ln in cleaned_lines:
                if joined.endswith("-") and not joined.endswith(" -") and re.match(r"^[a-z]", ln):
                    joined = joined[:-1] + ln
                elif joined:
                    joined += " " + ln
                else:
                    joined = ln

            joined = re.sub(r"\s+", " ", joined).strip()
            if not joined:
                continue

            p_idx += 1
            paragraphs.append(
                {
                    "paragraph_id": f"P{p_idx:03d}",
                    "page": page_num,
                    "section": current_section,
                    "text": joined,
                    "char_len": len(joined),
                    "sentence_count": count_sentences(joined),
                    "figures_or_tables_mentioned": detect_figures_tables(joined),
                }
            )
    return paragraphs


def extract_pdf_pages(path: Path) -> Tuple[List[Tuple[Optional[int], str]], List[str], bool]:
    warnings: List[str] = []
    pages: List[Tuple[Optional[int], str]] = []

    # 1. Try pdftotext (standard on Harbor pdf-text-tool)
    pdftotext_bin = shutil.which("pdftotext")
    if pdftotext_bin:
        try:
            proc = subprocess.run(
                [pdftotext_bin, str(path), "-"],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout is not None:
                raw_pages = proc.stdout.split("\f")
                # Drop trailing empty split after final form feed
                if raw_pages and not raw_pages[-1].strip():
                    raw_pages = raw_pages[:-1]
                for idx, txt in enumerate(raw_pages, start=1):
                    pages.append((idx, txt))
            else:
                warnings.append(f"pdftotext exited with code {proc.returncode}: {proc.stderr.strip()}")
        except Exception as exc:
            warnings.append(f"pdftotext invocation failed: {exc}")

    # 2. Fallback to Python PDF libraries if available
    if not pages:
        for mod_name in ("pypdf", "PyPDF2", "fitz", "pdfplumber"):
            try:
                if mod_name in ("pypdf", "PyPDF2"):
                    mod = __import__(mod_name)
                    reader = mod.PdfReader(str(path))
                    for idx, pg in enumerate(reader.pages, start=1):
                        pages.append((idx, pg.extract_text() or ""))
                    break
                elif mod_name == "fitz":
                    import fitz  # type: ignore

                    doc = fitz.open(str(path))
                    for idx, pg in enumerate(doc, start=1):
                        pages.append((idx, pg.get_text("text") or ""))
                    break
                elif mod_name == "pdfplumber":
                    import pdfplumber  # type: ignore

                    with pdfplumber.open(str(path)) as pdf:
                        for idx, pg in enumerate(pdf.pages, start=1):
                            pages.append((idx, pg.extract_text() or ""))
                    break
            except Exception:
                continue

    if not pages:
        warnings.append(
            "Unable to extract text layer from PDF (no pdftotext or Python PDF library succeeded). "
            "Use pdf-render-tool + ocr-tool if this is a scanned PDF."
        )
        return [], warnings, True

    # Detect scanned PDF (very low alphanumeric density)
    total_alnum = sum(len(re.findall(r"[A-Za-z0-9\u4e00-\u9fff]", txt)) for _, txt in pages)
    avg_alnum = total_alnum / max(1, len(pages))
    needs_ocr = avg_alnum < 40
    if needs_ocr:
        warnings.append(
            f"Low extracted text density ({avg_alnum:.1f} chars/page across {len(pages)} pages); "
            "PDF appears to be scanned or image-only. Run OCR before extraction or mark unverifiable."
        )
    return pages, warnings, needs_ocr


def parse_xml_jats(path: Path) -> Tuple[List[Dict[str, Any]], Dict[str, Any], List[str]]:
    warnings: List[str] = []
    tree = ET.parse(str(path))
    root = tree.getroot()

    def strip_ns(tag: str) -> str:
        return tag.split("}", 1)[-1] if "}" in tag else tag

    def elem_text(el: ET.Element) -> str:
        return re.sub(r"\s+", " ", "".join(el.itertext())).strip()

    doi = "unreported"
    title = "unreported"
    authors: List[str] = []
    year: Any = "unreported"
    version = "unreported"

    for el in root.iter():
        t = strip_ns(el.tag).lower()
        if t == "article-id" and el.attrib.get("pub-id-type", "").lower() == "doi" and doi == "unreported":
            doi = clean_doi(elem_text(el))
        elif t == "article-title" and title == "unreported":
            txt = elem_text(el)
            if txt:
                title = txt
        elif t == "contrib" and el.attrib.get("contrib-type", "author").lower() == "author":
            surname = ""
            given = ""
            for child in el.iter():
                ct = strip_ns(child.tag).lower()
                if ct == "surname":
                    surname = elem_text(child)
                elif ct == "given-names":
                    given = elem_text(child)
            full = f"{given} {surname}".strip()
            if full:
                authors.append(full)
        elif t == "pub-date" and year == "unreported":
            for child in el:
                if strip_ns(child.tag).lower() == "year":
                    ym = YEAR_REGEX.search(elem_text(child))
                    if ym:
                        year = int(ym.group(1))
                        break

    paragraphs: List[Dict[str, Any]] = []
    p_idx = 0

    def walk(node: ET.Element, section: str) -> None:
        nonlocal p_idx
        tag = strip_ns(node.tag).lower()
        cur_sec = section
        if tag == "abstract":
            cur_sec = "Abstract"
        elif tag == "sec":
            for child in node:
                if strip_ns(child.tag).lower() == "title":
                    sec_t = elem_text(child)
                    if sec_t:
                        cur_sec = sec_t
                    break
        if tag == "p":
            txt = elem_text(node)
            if txt:
                p_idx += 1
                paragraphs.append(
                    {
                        "paragraph_id": f"P{p_idx:03d}",
                        "page": None,
                        "section": cur_sec,
                        "text": txt,
                        "char_len": len(txt),
                        "sentence_count": count_sentences(txt),
                        "figures_or_tables_mentioned": detect_figures_tables(txt),
                    }
                )
            return
        for child in node:
            walk(child, cur_sec)

    walk(root, "unreported")
    if doi == "unreported":
        full_txt = " ".join(p["text"] for p in paragraphs)
        dm = DOI_REGEX.search(full_txt)
        if dm:
            doi = clean_doi(dm.group(1))

    meta = {
        "doi": doi,
        "title": title,
        "authors": authors,
        "year": year,
        "version": version,
        "source_file": path.name,
    }
    return paragraphs, meta, warnings


def parse_json_input(path: Path) -> Tuple[List[Dict[str, Any]], Dict[str, Any], List[str]]:
    warnings: List[str] = []
    data = json.loads(path.read_text(encoding="utf-8"))
    meta: Dict[str, Any] = {
        "doi": "unreported",
        "title": "unreported",
        "authors": [],
        "year": "unreported",
        "version": "unreported",
        "source_file": path.name,
    }

    if isinstance(data, dict):
        src_meta = data.get("metadata") or data.get("source_metadata") or data
        if isinstance(src_meta, dict):
            if src_meta.get("doi"):
                meta["doi"] = clean_doi(str(src_meta["doi"]))
            if src_meta.get("title"):
                meta["title"] = str(src_meta["title"]).strip()
            if isinstance(src_meta.get("authors"), list):
                meta["authors"] = [str(a).strip() for a in src_meta["authors"] if str(a).strip()]
            elif isinstance(src_meta.get("authors"), str) and src_meta["authors"].strip():
                meta["authors"] = [a.strip() for a in re.split(r"[;,]", src_meta["authors"]) if a.strip()]
            if src_meta.get("year"):
                ym = YEAR_REGEX.search(str(src_meta["year"]))
                meta["year"] = int(ym.group(1)) if ym else src_meta["year"]
            if src_meta.get("version"):
                meta["version"] = str(src_meta["version"]).strip()

    paragraphs: List[Dict[str, Any]] = []
    p_idx = 0

    def add_para(text: str, section: str = "unreported", page: Optional[int] = None, pid: Optional[str] = None) -> None:
        nonlocal p_idx
        txt = re.sub(r"\s+", " ", str(text)).strip()
        if not txt:
            return
        p_idx += 1
        paragraphs.append(
            {
                "paragraph_id": pid or f"P{p_idx:03d}",
                "page": page,
                "section": section or "unreported",
                "text": txt,
                "char_len": len(txt),
                "sentence_count": count_sentences(txt),
                "figures_or_tables_mentioned": detect_figures_tables(txt),
            }
        )

    if isinstance(data, dict):
        if isinstance(data.get("paragraphs"), list):
            for item in data["paragraphs"]:
                if isinstance(item, dict):
                    add_para(
                        item.get("text", ""),
                        section=item.get("section", "unreported"),
                        page=item.get("page"),
                        pid=item.get("paragraph_id") or item.get("id"),
                    )
                elif isinstance(item, str):
                    add_para(item)
        elif isinstance(data.get("sections"), list):
            for sec in data["sections"]:
                if isinstance(sec, dict):
                    sec_name = sec.get("heading") or sec.get("title") or sec.get("name") or "unreported"
                    page = sec.get("page")
                    if isinstance(sec.get("paragraphs"), list):
                        for p in sec["paragraphs"]:
                            add_para(p.get("text", "") if isinstance(p, dict) else p, section=sec_name, page=page)
                    elif sec.get("text") or sec.get("content"):
                        for sub in split_paragraphs_from_pages([(page, str(sec.get("text") or sec.get("content")))]):
                            add_para(sub["text"], section=sec_name, page=page)
        else:
            # Generic fallback: abstract + content/body/text
            if data.get("abstract"):
                add_para(str(data["abstract"]), section="Abstract")
            for key in ("content", "body", "text", "full_text"):
                if isinstance(data.get(key), str) and data[key].strip():
                    for sub in split_paragraphs_from_pages([(None, data[key])]):
                        add_para(sub["text"], section=sub["section"], page=sub["page"])
    elif isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and item.get("text"):
                add_para(item["text"], section=item.get("section", "unreported"), page=item.get("page"))
            elif isinstance(item, str):
                add_para(item)

    if meta["doi"] == "unreported":
        joined = " ".join(p["text"] for p in paragraphs)
        dm = DOI_REGEX.search(joined)
        if dm:
            meta["doi"] = clean_doi(dm.group(1))

    return paragraphs, meta, warnings


def parse_single_file(path: Path) -> Dict[str, Any]:
    ext = path.suffix.lower()
    file_hash = sha256_file(path)
    warnings: List[str] = []
    needs_ocr = False

    if ext == ".pdf":
        pages, pdf_warnings, needs_ocr = extract_pdf_pages(path)
        warnings.extend(pdf_warnings)
        paragraphs = split_paragraphs_from_pages(pages)
        full_text = "\n\n".join(txt for _, txt in pages)
        meta = extract_metadata_from_text(full_text, path.name)
    elif ext == ".json":
        paragraphs, meta, j_warnings = parse_json_input(path)
        warnings.extend(j_warnings)
    elif ext in (".xml", ".jats", ".nxml"):
        paragraphs, meta, x_warnings = parse_xml_jats(path)
        warnings.extend(x_warnings)
    else:
        raw = path.read_text(encoding="utf-8", errors="replace")
        # Support optional form-feed or "--- Page N ---" markers
        if "\f" in raw:
            raw_pages = [(i + 1, p) for i, p in enumerate(raw.split("\f")) if p.strip()]
        else:
            page_splits = re.split(r"(?m)^---\s*Page\s+(\d+)\s*---\s*$", raw)
            if len(page_splits) >= 3:
                raw_pages = []
                if page_splits[0].strip():
                    raw_pages.append((1, page_splits[0]))
                for i in range(1, len(page_splits), 2):
                    pnum = int(page_splits[i])
                    ptxt = page_splits[i + 1] if i + 1 < len(page_splits) else ""
                    raw_pages.append((pnum, ptxt))
            else:
                raw_pages = [(None, raw)]
        paragraphs = split_paragraphs_from_pages(raw_pages)
        meta = extract_metadata_from_text(raw, path.name)

    meta["source_sha256"] = file_hash
    unreported = []
    for k in ("doi", "title", "year", "version"):
        if meta.get(k) in (None, "", "unreported"):
            unreported.append(k)
    if not meta.get("authors"):
        unreported.append("authors")

    return {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_path": str(path),
        "source_metadata": meta,
        "unreported_metadata": unreported,
        "needs_ocr": needs_ocr,
        "extraction_warnings": warnings,
        "paragraph_count": len(paragraphs),
        "paragraphs": paragraphs,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Index scientific source files (PDF/JSON/MD/XML/TXT) into paragraph-level JSON with metadata."
    )
    parser.add_argument("--input", required=True, help="Path to source file (PDF, JSON, MD, XML, TXT).")
    parser.add_argument("--output", required=True, help="Path to write source_index.json.")
    parser.add_argument("--case-json", default=None, help="Optional /input/case.json to attach case_id.")
    args = parser.parse_args()

    in_path = Path(args.input)
    if not in_path.exists():
        print(f"ERROR: Input file not found: {in_path}", file=sys.stderr)
        return 2

    result = parse_single_file(in_path)
    if args.case_json and Path(args.case_json).exists():
        try:
            case_data = json.loads(Path(args.case_json).read_text(encoding="utf-8"))
            if isinstance(case_data, dict) and case_data.get("case_id"):
                result["case_id"] = case_data["case_id"]
        except Exception as exc:
            result["extraction_warnings"].append(f"Could not read case-json: {exc}")

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"Indexed {result['paragraph_count']} paragraphs from {in_path.name} "
        f"(DOI: {result['source_metadata']['doi']}, needs_ocr: {result['needs_ocr']})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
