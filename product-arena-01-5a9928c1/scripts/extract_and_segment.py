#!/usr/bin/env python3
"""
Deterministic Literature Extraction, Segmentation & Glossary Candidate Extractor.

Zero external Python dependencies required (standard library only).
Optional PDF/OCR backends are auto-detected in priority order:
  1. PyMuPDF (`fitz`) - with 2-column reading-order heuristic
  2. `pypdf` / `PyPDF2`
  3. `pdftotext` CLI
  4. Optional OCR (`pdftoppm` + `tesseract`) when `--enable-ocr` is passed
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# --- Regex patterns for scientific anchors & structure ---

DISPLAY_MATH_RE = re.compile(r"\$\$.+?\$\$|\\\[.+?\\\]", re.DOTALL)
INLINE_MATH_RE = re.compile(r"(?<!\$)\$(?!\$)(?:\\.|[^$\\])+\$(?!\$)|\\\(.+?\\\)")
URL_RE = re.compile(r"https?://[^\s\)\]>]+")

# Citation markers: [1], [1, 2], [1-3], [1–3, 5], (Smith et al., 2021), (Wang & Li, 2020; Chen, 2019)
NUMERIC_CITE_RE = re.compile(r"\[\s*\d+(?:\s*[-–—,]\s*\d+)*\s*\]")
AUTHOR_YEAR_CITE_RE = re.compile(
    r"\([A-Z][A-Za-z\-]+(?:\s+(?:et\s+al\.|and\s+[A-Z][A-Za-z\-]+|&\s+[A-Z][A-Za-z\-]+))?,\s*(?:19|20)\d{2}[a-z]?"
    r"(?:;\s*[A-Z][A-Za-z\-]+(?:\s+(?:et\s+al\.|and\s+[A-Z][A-Za-z\-]+|&\s+[A-Z][A-Za-z\-]+))?,\s*(?:19|20)\d{2}[a-z]?)*\)"
)

# Figure / Table / Equation / Scheme references
FIG_TABLE_RE = re.compile(
    r"\b(?:Fig(?:ure)?s?\.?|Table|Tables|Eq(?:uation)?s?\.?|Scheme|Section|Sec\.?)\s*\(?\s*\d+[A-Za-z]?(?:\.\d+)?\s*\)?",
    re.IGNORECASE,
)

# Chemical formulas (e.g., CO2, TiO2, Fe3O4, H2SO4, CH4, NH3, C6H12O6)
CHEM_FORMULA_RE = re.compile(
    r"\b(?!(?:[A-Z])\d{3,}\b)"
    r"(?:(?:[A-Z][a-z]?){2,}\d+(?:[A-Z][a-z]?\d*)*"
    r"|[A-Z][a-z]?\d+[A-Z][a-z]?\d*"
    r"|(?:H|O|N|F|Cl|Br|I)2)\b"
)

# Numbers & SI units
SI_UNITS = (
    r"nm|μm|µm|um|mm|cm|km|mL|μL|µL|uL|L|mg|μg|µg|ug|kg|g|mol|mmol|μmol|µmol|"
    r"M|mM|μM|µM|kJ/mol|kJ\s*mol\^-1|kcal/mol|eV|meV|K|°C|℃|Pa|kPa|MPa|GPa|bar|atm|"
    r"Hz|kHz|MHz|GHz|W|mW|μW|kW|V|mV|A|mA|μA|h|hr|hrs|min|s|ms|μs|ns|ps|fs|"
    r"wt%|vol%|at%|%|rpm|m²/g|m\^2/g|mA\s*cm\^-2|mA/cm²|mA/cm2|Ω|kΩ|MΩ|S/cm|ppm|ppb"
)
NUMBER_UNIT_RE = re.compile(
    rf"(?<!\w)[+-]?\d+(?:\.\d+)?(?:\s*[×x*]\s*10\^?[+-]?\d+|\s*[eE][+-]?\d+)?(?:\s*[-–~±]\s*\d+(?:\.\d+)?)?\s*(?:{SI_UNITS})(?!\w)"
)

# High-risk negation & qualifier terms
NEGATION_QUALIFIER_RE = re.compile(
    r"\b(?:not|no|never|neither|nor|without|cannot|can't|fail(?:ed|s)?\s+to|lack(?:s|ing)?\s+of|"
    r"absence\s+of|hardly|rarely|seldom|unlikely|ruled\s+out|except|unless|rather\s+than|instead\s+of|"
    r"only|solely|merely|at\s+least|at\s+most|up\s+to|more\s+than|less\s+than|approximately|roughly|"
    r"may|might|could|suggests?|indicates?|possibly|potentially|preliminary|partially|"
    r"statistically\s+significant|in\s+vitro|in\s+vivo)\b",
    re.IGNORECASE,
)

# Acronym definitions: e.g., "metal-organic framework (MOF)"
ACRONYM_DEF_RE = re.compile(
    r"\b([A-Za-z][A-Za-z0-9\-]+(?:\s+[A-Za-z0-9\-]+){1,5})\s*\(([A-Z][A-Za-z0-9\-]{1,10})\)"
)
STANDALONE_ACRONYM_RE = re.compile(r"\b[A-Z]{2,}(?:-[A-Z0-9]+)?\b")

# Section heading heuristics
MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$")
NUMBERED_HEADING_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+)(?:Introduction|Background|Methods?|Methodology|Experimental|Materials?\s+and\s+Methods?|"
    r"Results?(?:\s+and\s+Discussion)?|Discussion|Conclusion(?:s)?|Summary|Acknowledgments?|References?|[A-Z][A-Za-z0-9\s,\-:]{2,60})$"
)
STANDARD_HEADING_RE = re.compile(
    r"^(?:Abstract|Introduction|Background|Methods?|Experimental(?:\s+Section)?|Results?|Discussion|"
    r"Results?\s+and\s+Discussion|Conclusion(?:s)?|References?|Acknowledgments?|Supporting\s+Information)\s*:?$",
    re.IGNORECASE,
)
CAPTION_RE = re.compile(r"^(?:Fig(?:ure)?\.?\s*\d+|Table\s*\d+|Scheme\s*\d+)[\.\:\s]", re.IGNORECASE)

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "were", "was", "are", "been", "have", "has",
    "had", "their", "which", "into", "such", "also", "more", "than", "between", "under", "over",
    "using", "used", "based", "shown", "showed", "these", "those", "where", "when", "while", "after",
    "before", "during", "through", "about", "other", "both", "each", "most", "some", "many", "very",
    "high", "low", "new", "two", "three", "first", "second", "however", "therefore", "thus", "can",
    "may", "might", "could", "would", "should", "will", "not", "only", "well", "all", "our", "its",
    "figure", "table", "section", "results", "study", "paper", "work", "method", "analysis",
}

GENERIC_ACRONYMS = {"II", "III", "IV", "VI", "VII", "VIII", "IX", "USA", "UK", "EU", "SI", "SD", "SE", "ID", "NO", "OR", "IN", "ON", "AT", "TO", "OF", "BY", "AS", "IS"}


def detect_mixed_language(text: str) -> bool:
    has_cjk = bool(re.search(r"[\u4e00-\u9fff]", text))
    has_latin_words = len(re.findall(r"[A-Za-z]{3,}", text)) >= 3
    return has_cjk and has_latin_words


def detect_truncated(text: str, seg_type: str) -> bool:
    if seg_type in {"title", "heading", "table", "formula_block", "reference"}:
        return False
    stripped = text.strip()
    if len(stripped) < 40:
        return False
    if stripped.endswith(("...", "…", "-", ",")):
        return True
    if not re.search(r"[.!?。！？\"'”’\)\]]$", stripped):
        return True
    return False


def protect_tokens(text: str) -> Tuple[str, Dict[str, str]]:
    """Replace formulas, citations, and URLs with deterministic placeholders."""
    tokens: Dict[str, str] = {}
    counter = {"MATH": 0, "CITE": 0, "URL": 0}

    def _repl(kind: str):
        def _inner(match: re.Match) -> str:
            counter[kind] += 1
            key = f"[[{kind}_{counter[kind]:03d}]]"
            tokens[key] = match.group(0)
            return key
        return _inner

    protected = DISPLAY_MATH_RE.sub(_repl("MATH"), text)
    protected = INLINE_MATH_RE.sub(_repl("MATH"), protected)
    protected = URL_RE.sub(_repl("URL"), protected)
    protected = NUMERIC_CITE_RE.sub(_repl("CITE"), protected)
    protected = AUTHOR_YEAR_CITE_RE.sub(_repl("CITE"), protected)
    return protected, tokens


def extract_anchors(text: str) -> Dict[str, List[str]]:
    formulas = []
    for pat in (DISPLAY_MATH_RE, INLINE_MATH_RE):
        formulas.extend(m.group(0) for m in pat.finditer(text))
    plain_no_math = INLINE_MATH_RE.sub(" ", DISPLAY_MATH_RE.sub(" ", text))
    for m in CHEM_FORMULA_RE.finditer(plain_no_math):
        val = m.group(0)
        if val not in formulas:
            formulas.append(val)

    citations = [m.group(0) for m in NUMERIC_CITE_RE.finditer(text)]
    citations.extend(m.group(0) for m in AUTHOR_YEAR_CITE_RE.finditer(text))

    fig_refs = [m.group(0) for m in FIG_TABLE_RE.finditer(text)]
    num_units = [m.group(0) for m in NUMBER_UNIT_RE.finditer(plain_no_math)]
    neg_quals = sorted({m.group(0).lower() for m in NEGATION_QUALIFIER_RE.finditer(plain_no_math)})

    return {
        "numbers_units": num_units,
        "formulas": formulas,
        "citations": citations,
        "figure_table_refs": fig_refs,
        "negation_qualifiers": neg_quals,
    }


def clean_pdf_text(text: str) -> str:
    """Fix line-wrap hyphenation while preserving real paragraph breaks."""
    text = re.sub(r"([A-Za-z])-\n([a-z])", r"\1\2", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text


def extract_pdf_pages(pdf_path: Path, enable_ocr: bool = False) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Extract per-page text from PDF with graceful fallback and diagnostics."""
    diagnostics: Dict[str, Any] = {
        "extractor": None,
        "total_pages": 0,
        "empty_or_scanned_pages": [],
        "possible_multicolumn_pages": [],
        "ocr_pages": [],
        "warnings": [],
    }
    pages: List[Dict[str, Any]] = []

    # 1. Try PyMuPDF (fitz)
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(pdf_path))
        diagnostics["extractor"] = "pymupdf"
        diagnostics["total_pages"] = len(doc)
        for idx, page in enumerate(doc, start=1):
            width = page.rect.width or 600.0
            blocks = page.get_text("blocks")
            text_blocks = [b for b in blocks if len(b) >= 5 and str(b[4]).strip()]
            left_blocks = [b for b in text_blocks if b[2] < width * 0.54]
            right_blocks = [b for b in text_blocks if b[0] > width * 0.46]
            is_two_col = len(left_blocks) >= 2 and len(right_blocks) >= 2
            if is_two_col:
                diagnostics["possible_multicolumn_pages"].append(idx)
                full_blocks = [b for b in text_blocks if b[0] <= width * 0.46 and b[2] >= width * 0.54]
                top_full = sorted([b for b in full_blocks if b[1] < page.rect.height * 0.25], key=lambda b: (b[1], b[0]))
                bot_full = sorted([b for b in full_blocks if b[1] >= page.rect.height * 0.25], key=lambda b: (b[1], b[0]))
                left_sorted = sorted(left_blocks, key=lambda b: (b[1], b[0]))
                right_sorted = sorted(right_blocks, key=lambda b: (b[1], b[0]))
                ordered = top_full + left_sorted + right_sorted + bot_full
            else:
                ordered = sorted(text_blocks, key=lambda b: (b[1], b[0]))

            page_text = "\n\n".join(str(b[4]).strip() for b in ordered)
            pages.append({"page": idx, "text": clean_pdf_text(page_text), "ocr": False})
        doc.close()
    except ImportError:
        pass
    except Exception as exc:
        diagnostics["warnings"].append(f"PyMuPDF failed: {exc}")

    # 2. Fallback: pypdf / PyPDF2
    if not pages:
        for mod_name in ("pypdf", "PyPDF2"):
            try:
                mod = __import__(mod_name)
                reader = mod.PdfReader(str(pdf_path))
                diagnostics["extractor"] = mod_name
                diagnostics["total_pages"] = len(reader.pages)
                for idx, page in enumerate(reader.pages, start=1):
                    txt = page.extract_text() or ""
                    pages.append({"page": idx, "text": clean_pdf_text(txt), "ocr": False})
                break
            except ImportError:
                continue
            except Exception as exc:
                diagnostics["warnings"].append(f"{mod_name} failed: {exc}")

    # 3. Fallback: pdftotext CLI
    if not pages and shutil.which("pdftotext"):
        try:
            proc = subprocess.run(
                ["pdftotext", str(pdf_path), "-"],
                capture_output=True,
                text=True,
                timeout=60,
                check=True,
            )
            raw_pages = proc.stdout.split("\x0c")
            if raw_pages and not raw_pages[-1].strip():
                raw_pages.pop()
            diagnostics["extractor"] = "pdftotext"
            diagnostics["total_pages"] = len(raw_pages)
            for idx, txt in enumerate(raw_pages, start=1):
                pages.append({"page": idx, "text": clean_pdf_text(txt), "ocr": False})
        except Exception as exc:
            diagnostics["warnings"].append(f"pdftotext failed: {exc}")

    if not pages:
        diagnostics["extractor"] = "none"
        diagnostics["warnings"].append(
            "No PDF text extractor available (install pymupdf/pypdf or poppler-utils pdftotext)."
        )
        return pages, diagnostics

    for p in pages:
        non_ws = len(re.sub(r"\s+", "", p["text"]))
        if non_ws < 30:
            diagnostics["empty_or_scanned_pages"].append(p["page"])

    if diagnostics["empty_or_scanned_pages"] and enable_ocr:
        if shutil.which("pdftoppm") and shutil.which("tesseract"):
            with tempfile.TemporaryDirectory() as tmpdir:
                for page_num in list(diagnostics["empty_or_scanned_pages"]):
                    prefix = os.path.join(tmpdir, f"page_{page_num}")
                    try:
                        subprocess.run(
                            ["pdftoppm", "-png", "-f", str(page_num), "-l", str(page_num), str(pdf_path), prefix],
                            check=True,
                            capture_output=True,
                            timeout=60,
                        )
                        imgs = sorted(Path(tmpdir).glob(f"page_{page_num}*.png"))
                        if imgs:
                            ocr_proc = subprocess.run(
                                ["tesseract", str(imgs[0]), "stdout", "-l", "eng+chi_sim"],
                                capture_output=True,
                                text=True,
                                timeout=60,
                            )
                            if ocr_proc.returncode == 0 and len(ocr_proc.stdout.strip()) >= 20:
                                for p in pages:
                                    if p["page"] == page_num:
                                        p["text"] = clean_pdf_text(ocr_proc.stdout)
                                        p["ocr"] = True
                                diagnostics["ocr_pages"].append(page_num)
                                diagnostics["empty_or_scanned_pages"].remove(page_num)
                    except Exception as exc:
                        diagnostics["warnings"].append(f"OCR failed on page {page_num}: {exc}")
        else:
            diagnostics["warnings"].append(
                "Scanned/empty PDF pages detected, but pdftoppm/tesseract not installed for OCR."
            )

    return pages, diagnostics


def resolve_json_input(json_path: Path) -> Tuple[str, Optional[Path], List[Dict[str, Any]], Dict[str, Any]]:
    """Inspect a JSON file (including Harbor case.json) and extract source text or linked file."""
    data = json.loads(json_path.read_text(encoding="utf-8"))
    diagnostics: Dict[str, Any] = {
        "extractor": "json",
        "total_pages": 1,
        "empty_or_scanned_pages": [],
        "possible_multicolumn_pages": [],
        "ocr_pages": [],
        "warnings": [],
    }

    candidate_keys = ["source_file", "file_path", "pdf_path", "document_path", "input_file", "material_path"]
    for key in candidate_keys:
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            cand = Path(val)
            if not cand.is_absolute():
                cand = (json_path.parent / cand).resolve()
            if cand.exists():
                return "external_file", cand, [], diagnostics

    for list_key in ("materials", "files", "input_files", "attachments"):
        items = data.get(list_key)
        if isinstance(items, list):
            for item in items:
                path_str = item if isinstance(item, str) else (item.get("path") or item.get("file") if isinstance(item, dict) else None)
                if path_str:
                    cand = Path(path_str)
                    if not cand.is_absolute():
                        cand = (json_path.parent / cand).resolve()
                    if cand.exists() and cand.suffix.lower() in {".pdf", ".md", ".txt"}:
                        return "external_file", cand, [], diagnostics

    if isinstance(data.get("paragraphs"), list) and data["paragraphs"]:
        combined = []
        for para in data["paragraphs"]:
            if isinstance(para, str):
                combined.append(para.strip())
            elif isinstance(para, dict):
                txt = str(para.get("text") or para.get("source_text") or para.get("content") or "").strip()
                if txt:
                    combined.append(txt)
        return "inline_pages", None, [{"page": 1, "text": "\n\n".join(combined), "ocr": False}], diagnostics

    for key in ("source_text", "text", "content", "document", "body", "abstract"):
        val = data.get(key)
        if isinstance(val, str) and len(val.strip()) > 0:
            return "inline_pages", None, [{"page": 1, "text": val, "ocr": False}], diagnostics

    diagnostics["warnings"].append("No source_text or linked material file found in JSON.")
    return "inline_pages", None, [], diagnostics


def split_long_paragraph(text: str, max_chars: int) -> List[str]:
    """Soft-split overly long paragraphs on sentence boundaries."""
    if len(text) <= max_chars:
        return [text]
    sentences = re.split(r"(?<=[.!?。！？])\s+", text)
    chunks: List[str] = []
    buf = ""
    for sent in sentences:
        if buf and len(buf) + len(sent) + 1 > max_chars:
            chunks.append(buf.strip())
            buf = sent
        else:
            buf = f"{buf} {sent}".strip() if buf else sent
    if buf.strip():
        chunks.append(buf.strip())
    return chunks or [text]


def segment_pages(pages: List[Dict[str, Any]], max_seg_chars: int = 1800) -> List[Dict[str, Any]]:
    """Segment extracted pages into stable seg_id records with section & type anchors."""
    segments: List[Dict[str, Any]] = []
    current_section = "Front Matter"
    seg_counter = 0

    for page_obj in pages:
        page_num = page_obj["page"]
        is_ocr = bool(page_obj.get("ocr", False))
        raw_text = page_obj.get("text", "")

        if not raw_text.strip():
            seg_counter += 1
            segments.append(
                {
                    "seg_id": f"S{seg_counter:03d}",
                    "order": seg_counter,
                    "section": current_section,
                    "segment_type": "body",
                    "page": page_num,
                    "line_start": 0,
                    "line_end": 0,
                    "source_text": f"[IMAGE_ONLY_OR_EMPTY_PAGE: Page {page_num} has no extractable text layer]",
                    "protected_text": f"[IMAGE_ONLY_OR_EMPTY_PAGE: Page {page_num} has no extractable text layer]",
                    "protected_tokens": {},
                    "extracted_anchors": {
                        "numbers_units": [],
                        "formulas": [],
                        "citations": [],
                        "figure_table_refs": [],
                        "negation_qualifiers": [],
                    },
                    "flags": ["image_only_page"],
                }
            )
            continue

        lines = raw_text.split("\n")
        blocks: List[Tuple[int, int, str]] = []
        buf: List[str] = []
        start_line = 1
        in_display_math = False

        for line_idx, line in enumerate(lines, start=1):
            stripped = line.strip()
            if stripped.startswith("$$") and stripped.endswith("$$") and len(stripped) > 2:
                if buf:
                    blocks.append((start_line, line_idx - 1, "\n".join(buf).strip()))
                    buf = []
                blocks.append((line_idx, line_idx, stripped))
                start_line = line_idx + 1
                continue
            if stripped == "$$":
                if not in_display_math:
                    if buf:
                        blocks.append((start_line, line_idx - 1, "\n".join(buf).strip()))
                        buf = []
                    in_display_math = True
                    start_line = line_idx
                    buf.append(line)
                else:
                    buf.append(line)
                    blocks.append((start_line, line_idx, "\n".join(buf).strip()))
                    buf = []
                    in_display_math = False
                    start_line = line_idx + 1
                continue

            if not stripped and not in_display_math:
                if buf:
                    blocks.append((start_line, line_idx - 1, "\n".join(buf).strip()))
                    buf = []
                start_line = line_idx + 1
            else:
                if not buf:
                    start_line = line_idx
                buf.append(line)

        if buf:
            blocks.append((start_line, len(lines), "\n".join(buf).strip()))

        for l_start, l_end, block_text in blocks:
            if not block_text.strip():
                continue

            seg_type = "body"
            first_line = block_text.splitlines()[0].strip()

            md_match = MD_HEADING_RE.match(first_line)
            if md_match and len(block_text.splitlines()) == 1:
                level = len(md_match.group(1))
                heading_title = md_match.group(2).strip()
                if level == 1 and seg_counter == 0:
                    seg_type = "title"
                    current_section = "Title"
                else:
                    seg_type = "heading"
                    current_section = heading_title
            elif STANDARD_HEADING_RE.match(block_text.strip()):
                seg_type = "heading"
                current_section = block_text.strip().rstrip(":")
            elif NUMBERED_HEADING_RE.match(block_text.strip()) and len(block_text) < 90:
                seg_type = "heading"
                current_section = block_text.strip()
            elif CAPTION_RE.match(first_line):
                seg_type = "caption"
            elif block_text.startswith("$$") or block_text.startswith("\\["):
                seg_type = "formula_block"
            elif "|" in first_line and len(block_text.splitlines()) >= 2 and "---" in block_text:
                seg_type = "table"
            elif current_section.lower().startswith("abstract"):
                seg_type = "abstract"
            elif current_section.lower().startswith("reference"):
                seg_type = "reference"
            elif seg_counter == 0 and len(block_text) < 220 and not block_text.endswith("."):
                seg_type = "title"
                current_section = "Title"

            if seg_type in {"body", "abstract", "caption"}:
                normalized_text = re.sub(r"\s*\n\s*", " ", block_text).strip()
            else:
                normalized_text = block_text.strip()

            sub_chunks = (
                split_long_paragraph(normalized_text, max_seg_chars)
                if seg_type in {"body", "abstract"}
                else [normalized_text]
            )

            for chunk in sub_chunks:
                seg_counter += 1
                protected_text, p_tokens = protect_tokens(chunk)
                anchors = extract_anchors(chunk)
                flags: List[str] = []
                if is_ocr:
                    flags.append("ocr_derived")
                if detect_mixed_language(chunk):
                    flags.append("mixed_language")
                if detect_truncated(chunk, seg_type):
                    flags.append("truncated_sentence")

                segments.append(
                    {
                        "seg_id": f"S{seg_counter:03d}",
                        "order": seg_counter,
                        "section": current_section,
                        "segment_type": seg_type,
                        "page": page_num,
                        "line_start": l_start,
                        "line_end": l_end,
                        "source_text": chunk,
                        "protected_text": protected_text,
                        "protected_tokens": p_tokens,
                        "extracted_anchors": anchors,
                        "flags": flags,
                    }
                )

    return segments


def extract_glossary_candidates(segments: List[Dict[str, Any]], max_terms: int = 40) -> List[Dict[str, Any]]:
    """Extract high-priority scientific term candidates across all segments."""
    acronym_defs: Dict[str, Dict[str, Any]] = {}
    phrase_counts: Counter[str] = Counter()
    phrase_sections: Dict[str, set] = defaultdict(set)
    phrase_first_seg: Dict[str, str] = {}
    acronym_counts: Counter[str] = Counter()
    acronym_sections: Dict[str, set] = defaultdict(set)
    acronym_first_seg: Dict[str, str] = {}

    for seg in segments:
        if seg["segment_type"] == "reference" or "image_only_page" in seg.get("flags", []):
            continue
        text = INLINE_MATH_RE.sub(" ", DISPLAY_MATH_RE.sub(" ", seg["source_text"]))
        seg_id = seg["seg_id"]
        sec = seg["section"]

        for m in ACRONYM_DEF_RE.finditer(text):
            full_term = m.group(1).strip()
            abbr = m.group(2).strip()
            words = full_term.split()
            while words and words[0].lower() in STOPWORDS:
                words.pop(0)
            if not words or len(abbr) < 2 or abbr in GENERIC_ACRONYMS:
                continue
            clean_full = " ".join(words)
            key = clean_full.lower()
            if key not in acronym_defs:
                acronym_defs[key] = {
                    "source_term": clean_full,
                    "abbr": abbr,
                    "first_seg_id": seg_id,
                    "sections": set(),
                }
            acronym_defs[key]["sections"].add(sec)

        for m in STANDALONE_ACRONYM_RE.finditer(text):
            acr = m.group(0)
            if acr in GENERIC_ACRONYMS or len(acr) > 10:
                continue
            acronym_counts[acr] += 1
            acronym_sections[acr].add(sec)
            acronym_first_seg.setdefault(acr, seg_id)

        tokens = re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", text)
        for tok in tokens:
            if "-" in tok and len(tok) >= 6:
                low = tok.lower()
                if not any(part in STOPWORDS for part in low.split("-")):
                    phrase_counts[low] += 1
                    phrase_sections[low].add(sec)
                    phrase_first_seg.setdefault(low, seg_id)

        for n in (2, 3):
            for i in range(len(tokens) - n + 1):
                gram = tokens[i : i + n]
                low_gram = [w.lower() for w in gram]
                if low_gram[0] in STOPWORDS or low_gram[-1] in STOPWORDS:
                    continue
                if sum(1 for w in low_gram if w in STOPWORDS) > 0:
                    continue
                phrase = " ".join(low_gram)
                phrase_counts[phrase] += 1
                phrase_sections[phrase].add(sec)
                phrase_first_seg.setdefault(phrase, seg_id)

    candidates: List[Dict[str, Any]] = []
    seen_lower: set = set()
    term_idx = 0

    def count_occurrences(term: str, extra_variants: List[str]) -> Tuple[int, List[str]]:
        pats = [re.compile(rf"(?<!\w){re.escape(v)}(?!\w)", re.IGNORECASE) for v in [term] + extra_variants if v]
        total = 0
        secs: List[str] = []
        for seg in segments:
            if seg["segment_type"] == "reference":
                continue
            matched = False
            for p in pats:
                hits = p.findall(seg["source_text"])
                if hits:
                    total += len(hits)
                    matched = True
            if matched and seg["section"] not in secs:
                secs.append(seg["section"])
        return total, secs

    for key, info in acronym_defs.items():
        term_idx += 1
        variants = [info["abbr"], f"{info['source_term']}s", f"{info['abbr']}s"]
        freq, secs = count_occurrences(info["source_term"], [info["abbr"]])
        seen_lower.add(key)
        seen_lower.add(info["abbr"].lower())
        candidates.append(
            {
                "term_id": f"T{term_idx:03d}",
                "source_term": info["source_term"],
                "variants": variants,
                "target_term": "",
                "accepted_target_variants": [info["abbr"]],
                "lock_status": "candidate",
                "frequency": max(freq, 1),
                "first_seg_id": info["first_seg_id"],
                "sections": secs or sorted(info["sections"]),
                "notes": f"Defined with acronym ({info['abbr']}); lock canonical translation before drafting.",
            }
        )

    sorted_phrases = sorted(phrase_counts.items(), key=lambda kv: (-kv[1], -len(kv[0].split()), -len(kv[0])))
    for phrase, cnt in sorted_phrases:
        if cnt < 2 or phrase in seen_lower:
            continue
        if any(phrase in existing for existing in seen_lower if len(existing) > len(phrase)):
            continue
        term_idx += 1
        seen_lower.add(phrase)
        freq, secs = count_occurrences(phrase, [f"{phrase}s"])
        candidates.append(
            {
                "term_id": f"T{term_idx:03d}",
                "source_term": phrase,
                "variants": [f"{phrase}s"],
                "target_term": "",
                "accepted_target_variants": [],
                "lock_status": "candidate",
                "frequency": freq,
                "first_seg_id": phrase_first_seg[phrase],
                "sections": secs or sorted(phrase_sections[phrase]),
                "notes": "Auto-extracted repeated domain phrase.",
            }
        )
        if len(candidates) >= max_terms:
            break

    for acr, cnt in acronym_counts.most_common():
        if cnt < 2 or acr.lower() in seen_lower:
            continue
        if len(candidates) >= max_terms:
            break
        term_idx += 1
        seen_lower.add(acr.lower())
        candidates.append(
            {
                "term_id": f"T{term_idx:03d}",
                "source_term": acr,
                "variants": [f"{acr}s"],
                "target_term": "",
                "accepted_target_variants": [acr],
                "lock_status": "candidate",
                "frequency": cnt,
                "first_seg_id": acronym_first_seg[acr],
                "sections": sorted(acronym_sections[acr]),
                "notes": "Repeated uppercase acronym; confirm full expansion from paper or keep acronym.",
            }
        )

    return candidates


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extract, segment, anchor, and mine glossary candidates from scientific literature."
    )
    parser.add_argument("--input", required=True, help="Path to source file (.pdf, .md, .txt, or Harbor case.json)")
    parser.add_argument("--out-dir", default="/app/work", help="Output directory for segments.json and glossary_candidates.json")
    parser.add_argument("--enable-ocr", action="store_true", help="Attempt OCR via pdftoppm+tesseract on empty PDF pages")
    parser.add_argument("--max-seg-chars", type=int, default=1800, help="Soft split threshold for overly long paragraphs")
    parser.add_argument("--max-terms", type=int, default=40, help="Maximum glossary candidates to emit")
    args = parser.parse_args()

    input_path = Path(args.input).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    if not input_path.exists():
        print(json.dumps({"status": "error", "error": f"Input file not found: {input_path}"}, ensure_ascii=False))
        return 1

    actual_source = input_path
    suffix = input_path.suffix.lower()
    pages: List[Dict[str, Any]] = []
    diagnostics: Dict[str, Any] = {
        "extractor": "text",
        "total_pages": 1,
        "empty_or_scanned_pages": [],
        "possible_multicolumn_pages": [],
        "ocr_pages": [],
        "warnings": [],
    }

    if suffix == ".json":
        mode, ext_path, inline_pages, diagnostics = resolve_json_input(input_path)
        if mode == "external_file" and ext_path is not None:
            actual_source = ext_path
            suffix = actual_source.suffix.lower()
        else:
            pages = inline_pages

    if suffix == ".pdf":
        pages, diagnostics = extract_pdf_pages(actual_source, enable_ocr=args.enable_ocr)
    elif suffix in {".md", ".txt", ".rst"}:
        raw_text = actual_source.read_text(encoding="utf-8", errors="replace")
        pages = [{"page": 1, "text": raw_text.replace("\r\n", "\n"), "ocr": False}]
        diagnostics["extractor"] = "markdown_or_text"
    elif suffix != ".json":
        raw_text = actual_source.read_text(encoding="utf-8", errors="replace")
        pages = [{"page": 1, "text": raw_text.replace("\r\n", "\n"), "ocr": False}]
        diagnostics["extractor"] = "raw_text_fallback"

    segments = segment_pages(pages, max_seg_chars=args.max_seg_chars)
    glossary_candidates = extract_glossary_candidates(segments, max_terms=args.max_terms)

    segments_payload = {
        "metadata": {
            "input_path": str(input_path),
            "source_path": str(actual_source),
            "source_format": suffix.lstrip(".") or "text",
            "extractor": diagnostics.get("extractor"),
            "total_segments": len(segments),
            "total_pages": diagnostics.get("total_pages", 1),
        },
        "extraction_diagnostics": diagnostics,
        "segments": segments,
    }

    glossary_payload = {
        "metadata": {
            "source_path": str(actual_source),
            "version": "1.0",
            "status": "candidate",
            "total_candidates": len(glossary_candidates),
        },
        "terms": glossary_candidates,
    }

    seg_out = out_dir / "segments.json"
    gloss_out = out_dir / "glossary_candidates.json"
    seg_out.write_text(json.dumps(segments_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    gloss_out.write_text(json.dumps(glossary_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    summary = {
        "status": "ok" if segments else "empty",
        "source_path": str(actual_source),
        "segments_file": str(seg_out),
        "glossary_candidates_file": str(gloss_out),
        "total_segments": len(segments),
        "total_glossary_candidates": len(glossary_candidates),
        "empty_or_scanned_pages": diagnostics.get("empty_or_scanned_pages", []),
        "possible_multicolumn_pages": diagnostics.get("possible_multicolumn_pages", []),
        "warnings": diagnostics.get("warnings", []),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
