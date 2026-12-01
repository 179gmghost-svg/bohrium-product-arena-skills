#!/usr/bin/env python3
"""
parse_pdf.py - Evidence-anchored scientific PDF document parser (v2).

Unifies:
  - Diagnostic routing (inspect_pdf.py): born-digital vs scanned vs garbled vs encrypted
  - Cross-page running header/footer fingerprinting & printed page-number extraction
  - Post-table-exclusion column gutter estimation + XY-Cut spanning-block reading order
  - Vertical-band char clustering preserving inline ^{sup} and _{sub} + attached equation numbers
  - Footnote separation, paragraph merging & cross-column/cross-page hyphenation repair
  - Hierarchical section, scholarly metadata, figure caption & reference segmentation
  - Complex table extraction & cross-page continuation merging (table_extractor.py)
  - Scanned/garbled page OCR preprocessing & confidence auditing (ocr_engine.py)
"""

import argparse
import json
import re
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from formula_normalizer import (
    EQUATION_NUM_RE,
    detect_numbered_equations,
    normalize_ligatures_and_symbols,
    reconstruct_line_with_scripts,
)
from inspect_pdf import inspect_pdf
from ocr_engine import ocr_pdf_page, render_page_to_image
from table_extractor import extract_tables_from_pdf


HEADING_PATTERNS = [
    (3, re.compile(r"^(\d+\.\d+\.\d+)\.?\s+([A-Z][A-Za-z0-9\s,\-:/()]{2,80})$")),
    (2, re.compile(r"^(\d+\.\d+)\.?\s+([A-Z][A-Za-z0-9\s,\-:/()]{2,80})$")),
    (1, re.compile(r"^(\d+)\.?\s+([A-Z][A-Za-z0-9\s,\-:/()]{2,80})$")),
    (1, re.compile(r"^(Appendix\s+[A-Z0-9]+(?:\.\d+)?)[.:\s]+(.{2,100})$", re.IGNORECASE)),
    (1, re.compile(r"^(Abstract|Introduction|Methods?|Methodology|Experimental|Results?(?:\s+and\s+Discussion)?|Discussion|Conclusions?|Acknowledgm?ents?|References|Bibliography|Supporting\s+Information|Supplementary\s+Information)\s*$", re.IGNORECASE)),
    (1, re.compile(r"^([一二三四五六七八九十]+、|第[一二三四五六七八九十\d]+章)\s*(.{1,60})$")),
    (1, re.compile(r"^(摘\s*要|引\s*言|结\s*论|参考文献|致\s*谢)\s*$")),
]

FIG_CAPTION_RE = re.compile(
    r"^\s*(?:Figure|FIGURE|Fig\.?|图)\s*([S]?\d+(?:\.\d+)?[a-zA-Z]?)[\s.:：—–\-]",
    re.IGNORECASE,
)
TAB_CAPTION_RE = re.compile(
    r"^\s*(?:Table|TABLE|Tab\.?|表)\s*([S]?\d+(?:\.\d+)?[a-zA-Z]?)[\s.:：—–\-(]",
    re.IGNORECASE,
)
FOOTNOTE_RE = re.compile(
    r"^\s*(?:\*|†|‡|§|Corresponding\s+author|Received\s+\d|Accepted\s+\d|Email:|E-mail:|\d+\s+(?:Received|Corresponding|Present\s+address|Department|Institute))",
    re.IGNORECASE,
)
PAGE_NUM_RE = re.compile(r"^(?:Page\s+)?(\d+)(?:\s+of\s+\d+)?$", re.IGNORECASE)
REF_ITEM_RE = re.compile(r"^\s*(?:\[(\d+)\]|(\d+)\.)\s+")


def _fingerprint_line(text: str) -> str:
    s = re.sub(r"\d+", "#", text.strip().lower())
    return re.sub(r"\s+", " ", s)


def _group_chars_into_visual_lines(chars: List[Dict[str, Any]], y_tol: float = 4.0) -> List[Dict[str, Any]]:
    """
    Group pdfplumber chars into visual lines using vertical-band overlap so baseline-shifted
    subscripts/superscripts (e.g., CO_2, H_2O, 10^-5) stay attached to their host line.
    """
    if not chars:
        return []
    valid = [c for c in chars if c.get("text") and c["text"] != "\n"]
    if not valid:
        return []
    valid.sort(key=lambda c: (round(float(c["top"]), 1), float(c["x0"])))

    clusters: List[Dict[str, Any]] = []
    for c in valid:
        ctop, cbot = float(c["top"]), float(c["bottom"])
        csz = float(c.get("size", 10.0))
        cmid = (ctop + cbot) / 2.0
        matched = None
        for cl in reversed(clusters[-8:]):
            # Tight vertical midpoint match for normal-sized chars (prevents merging adjacent lines!);
            # wider tolerance ONLY for smaller candidate sub/superscript glyphs.
            is_script_candidate = csz < cl["max_sz"] * 0.85
            tol = (cl["max_sz"] * 0.62) if is_script_candidate else max(2.2, cl["max_sz"] * 0.35)
            if abs(cmid - cl["mid"]) <= tol:
                matched = cl
                break
        if matched is not None:
            matched["chars"].append(c)
            # Only expand core band with normal-sized chars so scripts don't drag the band down
            if csz >= matched["max_sz"] * 0.85:
                matched["band_top"] = min(matched["band_top"], ctop)
                matched["band_bot"] = max(matched["band_bot"], cbot)
                matched["max_sz"] = max(matched["max_sz"], csz)
                matched["mid"] = (matched["band_top"] + matched["band_bot"]) / 2.0
        else:
            clusters.append({
                "chars": [c],
                "band_top": ctop,
                "band_bot": cbot,
                "max_sz": csz,
                "mid": cmid,
            })

    # Post-pass: absorb orphan superscript clusters (which sort above their host line by `top`)
    merged_clusters: List[Dict[str, Any]] = []
    skip_idx = set()
    for idx, cl_obj in enumerate(clusters):
        if idx in skip_idx:
            continue
        # Check if cl_obj is a small superscript cluster sitting just above the next normal-sized cluster
        if idx + 1 < len(clusters):
            nxt = clusters[idx + 1]
            if cl_obj["max_sz"] < nxt["max_sz"] * 0.85 and abs(cl_obj["mid"] - nxt["mid"]) <= nxt["max_sz"] * 0.68:
                nxt["chars"].extend(cl_obj["chars"])
                continue
        merged_clusters.append(cl_obj)
    clusters = merged_clusters

    lines: List[Dict[str, Any]] = []
    for cl_obj in clusters:
        cl = sorted(cl_obj["chars"], key=lambda c: float(c["x0"]))
        segments: List[List[Dict[str, Any]]] = [[cl[0]]]
        for c in cl[1:]:
            prev_x1 = float(segments[-1][-1]["x1"])
            if float(c["x0"]) - prev_x1 >= 15.0:
                segments.append([c])
            else:
                segments[-1].append(c)

        # Re-attach right-aligned equation number like "(1)" to its equation body segment
        if len(segments) >= 2:
            last_txt = "".join(c.get("text", "") for c in segments[-1]).strip()
            if EQUATION_NUM_RE.match(last_txt):
                segments[-2].extend(segments[-1])
                segments.pop()

        for seg in segments:
            text, scripts = reconstruct_line_with_scripts(seg)
            if not text:
                continue
            sizes = [float(c.get("size", 10.0)) for c in seg if c.get("text", "").strip()]
            fonts = [str(c.get("fontname", "")) for c in seg if c.get("text", "").strip()]
            is_bold = any("bold" in f.lower() or "bd" in f.lower() for f in fonts)
            lines.append({
                "x0": round(min(float(c["x0"]) for c in seg), 2),
                "top": round(min(float(c["top"]) for c in seg), 2),
                "x1": round(max(float(c["x1"]) for c in seg), 2),
                "bottom": round(max(float(c["bottom"]) for c in seg), 2),
                "text": text,
                "median_size": round(statistics.median(sizes), 2) if sizes else 10.0,
                "is_bold": is_bold,
                "scripts": scripts,
            })
    return lines


def _bbox_overlaps(b1: Tuple[float, float, float, float], b2: Tuple[float, float, float, float], thresh: float = 0.4) -> bool:
    ix = max(0.0, min(b1[2], b2[2]) - max(b1[0], b2[0]))
    iy = max(0.0, min(b1[3], b2[3]) - max(b1[1], b2[1]))
    area1 = max(1.0, (b1[2] - b1[0]) * (b1[3] - b1[1]))
    return (ix * iy) / area1 >= thresh


def _estimate_body_gutters(body_lines: List[Dict[str, Any]], page_width: float, fallback_gutters: List[float]) -> List[float]:
    """
    Estimate column gutters strictly from non-table body lines on this page.
    Prevents tables from distorting prose column boundaries.
    """
    if len(body_lines) < 4:
        return []
    # Find pairs of lines sharing a similar vertical band (left/right column pairs)
    sorted_l = sorted(body_lines, key=lambda l: (round(l["top"], 1), l["x0"]))
    gap_centers: List[float] = []
    for i in range(len(sorted_l)):
        for j in range(i + 1, min(len(sorted_l), i + 4)):
            a, b = sorted_l[i], sorted_l[j]
            if abs(a["top"] - b["top"]) <= 6.0 and b["x0"] - a["x1"] >= 12.0:
                center = (a["x1"] + b["x0"]) / 2.0
                if 0.35 * page_width <= center <= 0.65 * page_width:
                    gap_centers.append(center)
    if len(gap_centers) >= 3:
        return [round(statistics.median(gap_centers), 2)]
    # Check if all lines lie cleanly on either side of fallback gutter
    if fallback_gutters:
        g = fallback_gutters[0]
        left_cnt = sum(1 for l in body_lines if l["x1"] <= g + 6.0)
        right_cnt = sum(1 for l in body_lines if l["x0"] >= g - 6.0)
        if left_cnt >= 2 and right_cnt >= 2:
            return [g]
    return []


def _order_lines_multicolumn(
    lines: List[Dict[str, Any]],
    page_width: float,
    gutters: List[float],
) -> List[Dict[str, Any]]:
    if not lines:
        return []
    if not gutters:
        out = sorted(lines, key=lambda l: (l["top"], l["x0"]))
        for l in out:
            l["column_index"] = 0
        return out

    sorted_lines = sorted(lines, key=lambda l: (l["top"], l["x0"]))
    g_bounds = [0.0] + sorted(gutters) + [page_width + 10.0]

    def _classify_col(ln: Dict[str, Any]) -> int:
        for g in gutters:
            if ln["x0"] < g - 8.0 and ln["x1"] > g + 8.0:
                return -1
        mid = (ln["x0"] + ln["x1"]) / 2.0
        for ci in range(len(g_bounds) - 1):
            if g_bounds[ci] <= mid < g_bounds[ci + 1]:
                return ci
        return len(g_bounds) - 2

    ordered: List[Dict[str, Any]] = []
    band_cols: Dict[int, List[Dict[str, Any]]] = {}

    def _flush_band() -> None:
        nonlocal band_cols
        for ci in sorted(band_cols.keys()):
            col_lines = sorted(band_cols[ci], key=lambda l: (l["top"], l["x0"]))
            for cl in col_lines:
                cl["column_index"] = ci
                ordered.append(cl)
        band_cols = {}

    for ln in sorted_lines:
        col = _classify_col(ln)
        if col == -1:
            _flush_band()
            ln["column_index"] = -1
            ordered.append(ln)
        else:
            band_cols.setdefault(col, []).append(ln)
    _flush_band()
    return ordered


def _detect_heading(ln: Dict[str, Any], body_font_size: float, in_references: bool) -> Optional[Tuple[int, str]]:
    txt = ln["text"].strip()
    if len(txt) < 3 or len(txt) > 120:
        return None
    if FIG_CAPTION_RE.match(txt) or TAB_CAPTION_RE.match(txt):
        return None
    if in_references and REF_ITEM_RE.match(txt):
        return None
    is_ocr = ln.get("extraction_method") == "tesseract_ocr"
    for level, pat in HEADING_PATTERNS:
        if pat.match(txt):
            if (
                is_ocr
                or ln["is_bold"]
                or ln["median_size"] >= body_font_size * 1.03
                or re.match(
                    r"^(Abstract|Introduction|Methodology|Methods|Results|Discussion|Conclusion|References|Appendix)\b",
                    txt,
                    re.IGNORECASE,
                )
            ):
                return level, txt
    return None


def _merge_hyphenated(prev_text: str, next_text: str) -> str:
    p = prev_text.rstrip()
    n = next_text.lstrip()
    if p.endswith("-") and len(p) >= 3 and p[-2].isalpha() and n and n[0].islower():
        return p[:-1] + n
    return p + " " + n


def parse_pdf(
    pdf_path: str,
    out_dir: Optional[str] = None,
    ocr_lang: str = "eng",
    render_flagged: bool = False,
) -> Dict[str, Any]:
    path = Path(pdf_path)
    insp = inspect_pdf(str(path))
    doc_out: Dict[str, Any] = {
        "file": str(path),
        "status": "ok",
        "inspection": insp,
        "metadata": {
            "title": None,
            "authors": None,
            "affiliations": [],
            "abstract": None,
            "pdf_metadata": insp.get("metadata", {}),
        },
        "page_count": insp.get("page_count", 0),
        "printed_page_labels": {},
        "headers_footers": [],
        "footnotes": [],
        "sections": [],
        "blocks": [],
        "tables": [],
        "equations": [],
        "figures": [],
        "references": [],
        "uncertainties": [],
        "warnings": list(insp.get("warnings", [])),
    }

    if insp["status"] in ("file_not_found", "empty_file", "unparseable_encrypted", "corrupt_pdf"):
        doc_out["status"] = insp["status"]
        doc_out["uncertainties"].append({
            "scope": "document",
            "reason": insp["status"],
            "detail": "; ".join(insp.get("warnings", [])) or "Cannot parse PDF.",
        })
        if out_dir:
            _write_outputs(doc_out, Path(out_dir))
        return doc_out

    import pdfplumber

    out_path = Path(out_dir) if out_dir else None
    crops_dir = (out_path / "crops") if (out_path and render_flagged) else None

    with pdfplumber.open(str(path)) as pdf:
        digital_indices = [
            p["pdf_page"] - 1
            for p in insp["pages"]
            if p["recommended_route"] in ("text_structured", "hybrid_ocr")
        ]
        tables = extract_tables_from_pdf(pdf, page_indices=digital_indices)
        doc_out["tables"] = tables

        table_bboxes_by_page: Dict[int, List[Tuple[float, float, float, float]]] = {}
        for t in tables:
            for pb in t.get("bboxes_by_page", []):
                table_bboxes_by_page.setdefault(pb["pdf_page"], []).append(tuple(pb["bbox"]))

        raw_lines_by_page: Dict[int, List[Dict[str, Any]]] = {}
        top_fps: Counter = Counter()
        bot_fps: Counter = Counter()
        all_sizes: List[float] = []

        for p_diag in insp["pages"]:
            pno = p_diag["pdf_page"]
            if p_diag["recommended_route"] == "full_ocr":
                continue
            page = pdf.pages[pno - 1]
            ph = float(page.height or 792)
            lines = _group_chars_into_visual_lines(page.chars or [])
            raw_lines_by_page[pno] = lines
            for ln in lines:
                all_sizes.append(ln["median_size"])
                if ln["top"] <= ph * 0.08:
                    top_fps[_fingerprint_line(ln["text"])] += 1
                elif ln["bottom"] >= ph * 0.92:
                    bot_fps[_fingerprint_line(ln["text"])] += 1

        body_font_size = statistics.median(all_sizes) if all_sizes else 10.0
        repeated_headers = {fp for fp, cnt in top_fps.items() if cnt >= 2}
        repeated_footers = {fp for fp, cnt in bot_fps.items() if cnt >= 2}

        # Collect dominant document gutter from Page 1 or first clean 2-col page
        doc_gutters: List[float] = []
        for p_diag in insp["pages"]:
            g = p_diag["layout"].get("gutter_x", [])
            if len(g) == 1:
                doc_gutters = g
                break

        all_ordered_lines: List[Dict[str, Any]] = []
        block_counter = 0

        for p_diag in insp["pages"]:
            pno = p_diag["pdf_page"]
            route = p_diag["recommended_route"]

            if route == "full_ocr":
                preview_file = str(crops_dir / f"page_{pno}_ocr.png") if crops_dir else None
                ocr_res = ocr_pdf_page(str(path), pno, dpi=300, lang=ocr_lang, save_preview_path=preview_file)
                if ocr_res["warnings"]:
                    doc_out["warnings"].extend(ocr_res["warnings"])
                if ocr_res["status"] != "ok":
                    doc_out["uncertainties"].append({
                        "scope": f"page_{pno}",
                        "reason": ocr_res["status"],
                        "detail": "; ".join(ocr_res["warnings"]),
                    })
                    continue
                for ob in ocr_res["blocks"]:
                    all_ordered_lines.append({
                        "pdf_page": pno,
                        "x0": ob["bbox"][0],
                        "top": ob["bbox"][1],
                        "x1": ob["bbox"][2],
                        "bottom": ob["bbox"][3],
                        "text": normalize_ligatures_and_symbols(ob["text"]),
                        "median_size": body_font_size,
                        "is_bold": False,
                        "scripts": [],
                        "column_index": 0,
                        "extraction_method": "tesseract_ocr",
                        "confidence": ob["confidence"],
                        "has_low_confidence": ob["has_low_confidence"],
                    })
                if ocr_res["low_confidence_tokens"]:
                    doc_out["uncertainties"].append({
                        "scope": f"page_{pno}",
                        "reason": "low_ocr_confidence",
                        "mean_confidence": ocr_res["mean_confidence"],
                        "low_confidence_count": len(ocr_res["low_confidence_tokens"]),
                        "sample_tokens": ocr_res["low_confidence_tokens"][:10],
                    })
                continue

            page = pdf.pages[pno - 1]
            pw = float(page.width or 612)
            ph = float(page.height or 792)
            lines = raw_lines_by_page.get(pno, [])

            eqs = detect_numbered_equations(page, pno)
            eq_bboxes = [tuple(e["bbox"]) for e in eqs]
            for e in eqs:
                e["equation_id"] = f"EQ{len(doc_out['equations']) + 1}"
                doc_out["equations"].append(e)
                if e.get("needs_visual_check"):
                    doc_out["uncertainties"].append({
                        "scope": e["equation_id"],
                        "pdf_page": pno,
                        "bbox": e["bbox"],
                        "reason": "complex_equation_visual_check_recommended",
                        "raw_text": e["raw_text"],
                    })

            t_bboxes = table_bboxes_by_page.get(pno, [])
            body_lines: List[Dict[str, Any]] = []

            for ln in lines:
                fp = _fingerprint_line(ln["text"])
                lb = (ln["x0"], ln["top"], ln["x1"], ln["bottom"])

                if ln["top"] <= ph * 0.08 and (fp in repeated_headers or PAGE_NUM_RE.match(ln["text"])):
                    doc_out["headers_footers"].append({
                        "pdf_page": pno,
                        "position": "header",
                        "bbox": list(lb),
                        "text": ln["text"],
                    })
                    m_pg = PAGE_NUM_RE.match(ln["text"])
                    if m_pg:
                        doc_out["printed_page_labels"][str(pno)] = m_pg.group(1)
                    continue

                if ln["bottom"] >= ph * 0.92 and (fp in repeated_footers or PAGE_NUM_RE.match(ln["text"])):
                    doc_out["headers_footers"].append({
                        "pdf_page": pno,
                        "position": "footer",
                        "bbox": list(lb),
                        "text": ln["text"],
                    })
                    m_pg = PAGE_NUM_RE.match(ln["text"])
                    if m_pg:
                        doc_out["printed_page_labels"][str(pno)] = m_pg.group(1)
                    continue

                if any(_bbox_overlaps(lb, tb, thresh=0.45) for tb in t_bboxes):
                    continue

                if ln["bottom"] >= ph * 0.84 and (
                    ln["median_size"] <= body_font_size * 0.86 or FOOTNOTE_RE.match(ln["text"])
                ):
                    doc_out["footnotes"].append({
                        "pdf_page": pno,
                        "bbox": list(lb),
                        "text": ln["text"],
                    })
                    continue

                ln["is_equation_line"] = any(_bbox_overlaps(lb, eb, thresh=0.5) for eb in eq_bboxes)
                ln["pdf_page"] = pno
                ln["extraction_method"] = "pdfplumber_chars"
                ln["confidence"] = 0.98
                ln["has_low_confidence"] = False
                body_lines.append(ln)

            # Estimate gutters AFTER table exclusion!
            page_gutters = _estimate_body_gutters(body_lines, pw, doc_gutters)
            ordered = _order_lines_multicolumn(body_lines, pw, page_gutters)
            all_ordered_lines.extend(ordered)

        # Extract Page 1 scholarly title, authors, affiliations cleanly
        p1_top_lines = [l for l in all_ordered_lines if l["pdf_page"] == 1 and l["top"] < 180]
        if p1_top_lines:
            max_sz = max(l["median_size"] for l in p1_top_lines)
            if max_sz >= body_font_size * 1.18:
                title_lines = [l for l in p1_top_lines if l["median_size"] >= max_sz * 0.92]
                doc_out["metadata"]["title"] = " ".join(l["text"] for l in title_lines).strip()
                title_bot = max(l["bottom"] for l in title_lines)
                after_title = []
                for l in p1_top_lines:
                    if l["top"] <= title_bot:
                        continue
                    if re.match(r"^(Abstract|1\.?\s+Introduction|Table\s+\d|Figure\s+\d)", l["text"], re.IGNORECASE):
                        break
                    # Stop if line looks like body prose (long sentence ending with period)
                    if len(l["text"]) > 110 or l["text"].endswith("."):
                        break
                    after_title.append(l)
                if after_title:
                    # Authors typically contain commas / 'and' / superscripts and are short
                    if len(after_title[0]["text"]) <= 100 and ("=" not in after_title[0]["text"]):
                        doc_out["metadata"]["authors"] = after_title[0]["text"]
                        doc_out["metadata"]["affiliations"] = [
                            l["text"] for l in after_title[1:4]
                            if len(l["text"]) <= 140 and ("=" not in l["text"])
                        ]

        current_section_id = "S0"
        in_references = False
        in_abstract = False
        blocks: List[Dict[str, Any]] = []
        pending_para: Optional[Dict[str, Any]] = None

        def _flush_para() -> None:
            nonlocal pending_para, block_counter
            if pending_para:
                block_counter += 1
                pending_para["block_id"] = f"B{block_counter:04d}"
                blocks.append(pending_para)
                if pending_para["role"] == "abstract":
                    prev_abs = doc_out["metadata"]["abstract"]
                    doc_out["metadata"]["abstract"] = (
                        (prev_abs + "\n" + pending_para["text"]).strip() if prev_abs else pending_para["text"]
                    )
                pending_para = None

        prev_ln: Optional[Dict[str, Any]] = None
        for ln in all_ordered_lines:
            txt = ln["text"].strip()
            if not txt:
                continue

            if FIG_CAPTION_RE.match(txt):
                _flush_para()
                block_counter += 1
                b = {
                    "block_id": f"B{block_counter:04d}",
                    "role": "figure_caption",
                    "section_id": current_section_id,
                    "pdf_page": ln["pdf_page"],
                    "pages": [ln["pdf_page"]],
                    "bbox": [ln["x0"], ln["top"], ln["x1"], ln["bottom"]],
                    "text": txt,
                    "extraction_method": ln["extraction_method"],
                    "confidence": ln["confidence"],
                }
                blocks.append(b)
                m = FIG_CAPTION_RE.match(txt)
                doc_out["figures"].append({
                    "figure_number": m.group(1) if m else None,
                    "pdf_page": ln["pdf_page"],
                    "bbox": b["bbox"],
                    "caption": txt,
                    "block_id": b["block_id"],
                })
                prev_ln = ln
                continue

            if TAB_CAPTION_RE.match(txt):
                _flush_para()
                block_counter += 1
                blocks.append({
                    "block_id": f"B{block_counter:04d}",
                    "role": "table_caption",
                    "section_id": current_section_id,
                    "pdf_page": ln["pdf_page"],
                    "pages": [ln["pdf_page"]],
                    "bbox": [ln["x0"], ln["top"], ln["x1"], ln["bottom"]],
                    "text": txt,
                    "extraction_method": ln["extraction_method"],
                    "confidence": ln["confidence"],
                })
                prev_ln = ln
                continue

            if (
                blocks
                and blocks[-1]["role"] == "figure_caption"
                and prev_ln
                and prev_ln["pdf_page"] == ln["pdf_page"]
                and prev_ln["column_index"] == ln["column_index"]
                and 0 <= (ln["top"] - prev_ln["bottom"]) <= 6.0
                and ln["median_size"] <= body_font_size * 0.95
            ):
                blocks[-1]["text"] = _merge_hyphenated(blocks[-1]["text"], txt)
                blocks[-1]["bbox"][2] = max(blocks[-1]["bbox"][2], ln["x1"])
                blocks[-1]["bbox"][3] = max(blocks[-1]["bbox"][3], ln["bottom"])
                if doc_out["figures"]:
                    doc_out["figures"][-1]["caption"] = blocks[-1]["text"]
                    doc_out["figures"][-1]["bbox"] = blocks[-1]["bbox"]
                prev_ln = ln
                continue

            hd = _detect_heading(ln, body_font_size, in_references=in_references)
            if hd:
                _flush_para()
                level, title = hd
                sec_id = f"S{len(doc_out['sections']) + 1}"
                current_section_id = sec_id
                in_references = bool(re.match(r"^(References|Bibliography|参考文献)\b", title, re.IGNORECASE))
                in_abstract = bool(re.match(r"^(Abstract|摘\s*要)\b", title, re.IGNORECASE))
                block_counter += 1
                b = {
                    "block_id": f"B{block_counter:04d}",
                    "role": "heading",
                    "level": level,
                    "section_id": sec_id,
                    "pdf_page": ln["pdf_page"],
                    "pages": [ln["pdf_page"]],
                    "bbox": [ln["x0"], ln["top"], ln["x1"], ln["bottom"]],
                    "text": title,
                    "extraction_method": ln["extraction_method"],
                    "confidence": ln["confidence"],
                }
                blocks.append(b)
                doc_out["sections"].append({
                    "section_id": sec_id,
                    "level": level,
                    "title": title,
                    "pdf_page": ln["pdf_page"],
                    "bbox": b["bbox"],
                    "block_id": b["block_id"],
                })
                prev_ln = ln
                continue

            if ln.get("is_equation_line"):
                _flush_para()
                block_counter += 1
                blocks.append({
                    "block_id": f"B{block_counter:04d}",
                    "role": "equation",
                    "section_id": current_section_id,
                    "pdf_page": ln["pdf_page"],
                    "pages": [ln["pdf_page"]],
                    "bbox": [ln["x0"], ln["top"], ln["x1"], ln["bottom"]],
                    "text": txt,
                    "extraction_method": ln["extraction_method"],
                    "confidence": ln["confidence"],
                })
                prev_ln = ln
                continue

            if in_references:
                if REF_ITEM_RE.match(txt):
                    _flush_para()
                    pending_para = {
                        "role": "reference",
                        "section_id": current_section_id,
                        "pdf_page": ln["pdf_page"],
                        "pages": [ln["pdf_page"]],
                        "bbox": [ln["x0"], ln["top"], ln["x1"], ln["bottom"]],
                        "text": txt,
                        "extraction_method": ln["extraction_method"],
                        "confidence": ln["confidence"],
                    }
                elif pending_para and pending_para["role"] == "reference":
                    pending_para["text"] = _merge_hyphenated(pending_para["text"], txt)
                    if ln["pdf_page"] not in pending_para["pages"]:
                        pending_para["pages"].append(ln["pdf_page"])
                else:
                    _flush_para()
                    pending_para = {
                        "role": "reference",
                        "section_id": current_section_id,
                        "pdf_page": ln["pdf_page"],
                        "pages": [ln["pdf_page"]],
                        "bbox": [ln["x0"], ln["top"], ln["x1"], ln["bottom"]],
                        "text": txt,
                        "extraction_method": ln["extraction_method"],
                        "confidence": ln["confidence"],
                    }
                prev_ln = ln
                continue

            role = "abstract" if in_abstract else "paragraph"
            should_merge = False
            if pending_para and pending_para["role"] == role and prev_ln:
                same_page = ln["pdf_page"] == prev_ln["pdf_page"]
                same_col = ln["column_index"] == prev_ln["column_index"]
                is_ocr = ln["extraction_method"] == "tesseract_ocr"
                max_vgap = 18.0 if is_ocr else max(7.0, body_font_size * 0.72)
                if same_page and same_col:
                    v_gap = ln["top"] - prev_ln["bottom"]
                    if -2.0 <= v_gap <= max_vgap:
                        should_merge = True
                else:
                    prev_t = pending_para["text"].rstrip()
                    if prev_t and (prev_t.endswith("-") or prev_t[-1] not in ".!?:;。！？；"):
                        should_merge = True

            if should_merge and pending_para is not None:
                pending_para["text"] = _merge_hyphenated(pending_para["text"], txt)
                if ln["pdf_page"] not in pending_para["pages"]:
                    pending_para["pages"].append(ln["pdf_page"])
                if ln["pdf_page"] == pending_para["pdf_page"]:
                    pending_para["bbox"] = [
                        min(pending_para["bbox"][0], ln["x0"]),
                        min(pending_para["bbox"][1], ln["top"]),
                        max(pending_para["bbox"][2], ln["x1"]),
                        max(pending_para["bbox"][3], ln["bottom"]),
                    ]
                pending_para["confidence"] = round(min(pending_para["confidence"], ln["confidence"]), 3)
            else:
                _flush_para()
                pending_para = {
                    "role": role,
                    "section_id": current_section_id,
                    "pdf_page": ln["pdf_page"],
                    "pages": [ln["pdf_page"]],
                    "bbox": [ln["x0"], ln["top"], ln["x1"], ln["bottom"]],
                    "text": txt,
                    "extraction_method": ln["extraction_method"],
                    "confidence": ln["confidence"],
                }
            prev_ln = ln

        _flush_para()
        doc_out["blocks"] = blocks
        doc_out["references"] = [
            {
                "ref_index": i + 1,
                "block_id": b["block_id"],
                "pdf_page": b["pdf_page"],
                "text": b["text"],
            }
            for i, b in enumerate(blocks)
            if b["role"] == "reference"
        ]

        if crops_dir:
            crops_dir.mkdir(parents=True, exist_ok=True)
            for t in doc_out["tables"]:
                pno = t["pdf_page"]
                img = render_page_to_image(str(path), pno, dpi=200)
                if img is not None:
                    scale = 200.0 / 72.0
                    x0, y0, x1, y1 = t["bbox"]
                    crop = img.crop((
                        max(0, int((x0 - 8) * scale)),
                        max(0, int((y0 - 25) * scale)),
                        min(img.width, int((x1 + 8) * scale)),
                        min(img.height, int((y1 + 8) * scale)),
                    ))
                    crop_file = crops_dir / f"{t['table_id']}_p{pno}.png"
                    crop.save(str(crop_file))
                    t["preview_image"] = str(crop_file)

    if out_path:
        _write_outputs(doc_out, out_path)
    return doc_out


def render_markdown(doc: Dict[str, Any]) -> str:
    lines: List[str] = []
    meta = doc.get("metadata", {})
    if meta.get("title"):
        lines.append(f"# {meta['title']}\n")
    if meta.get("authors"):
        lines.append(f"**Authors:** {meta['authors']}\n")
    if meta.get("affiliations"):
        lines.append("**Affiliations:** " + " | ".join(meta["affiliations"]) + "\n")

    lines.append(f"> Source PDF: `{Path(doc['file']).name}` | Pages: {doc.get('page_count', 0)} | Status: `{doc.get('status')}`\n")

    for b in doc.get("blocks", []):
        p_tag = f"[p.{b['pdf_page']}]" if len(b.get("pages", [])) <= 1 else f"[p.{b['pages'][0]}-{b['pages'][-1]}]"
        role = b.get("role")
        if role == "heading":
            lvl = min(4, int(b.get("level", 1)) + 1)
            lines.append(f"\n{'#' * lvl} {b['text']} `{p_tag}`\n")
        elif role == "equation":
            lines.append(f"\n$$ {b['text']} $$ `{p_tag}`\n")
        elif role in ("figure_caption", "table_caption"):
            lines.append(f"\n*{b['text']}* `{p_tag}`\n")
        elif role == "reference":
            lines.append(f"- {b['text']} `{p_tag}`")
        else:
            lines.append(f"\n{b['text']} `{p_tag}`\n")

    if doc.get("tables"):
        lines.append("\n## Extracted Tables\n")
        for t in doc["tables"]:
            p_str = ", ".join(str(p) for p in t.get("pages", [t["pdf_page"]]))
            cap = t.get("caption") or f"Table ({t['table_id']})"
            lines.append(f"\n### {t['table_id']}: {cap} `[p.{p_str}]`\n")
            lines.append(t.get("markdown", ""))
            lines.append("")

    if doc.get("footnotes"):
        lines.append("\n## Footnotes\n")
        for fn in doc["footnotes"]:
            lines.append(f"- `[p.{fn['pdf_page']}]` {fn['text']}")

    if doc.get("uncertainties"):
        lines.append("\n## Uncertainties & Manual Check Flags\n")
        for u in doc["uncertainties"]:
            lines.append(f"- `{u.get('scope')}` ({u.get('reason')}): {u.get('detail', u.get('raw_text', ''))}")

    return "\n".join(lines).strip() + "\n"


def _write_outputs(doc: Dict[str, Any], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "parsed.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "parsed.md").write_text(render_markdown(doc), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Parse a scientific PDF into evidence-anchored JSON and Markdown.")
    parser.add_argument("pdf_path", help="Input PDF path")
    parser.add_argument("--out-dir", "-o", required=True, help="Output directory for parsed.json and parsed.md")
    parser.add_argument("--ocr-lang", default="eng", help="Tesseract OCR language(s), e.g., eng or chi_sim+eng")
    parser.add_argument("--render-flagged", action="store_true", help="Save PNG crops of extracted tables/OCR pages")
    args = parser.parse_args()

    doc = parse_pdf(args.pdf_path, out_dir=args.out_dir, ocr_lang=args.ocr_lang, render_flagged=args.render_flagged)
    print(
        json.dumps(
            {
                "status": doc["status"],
                "pages": doc["page_count"],
                "sections": len(doc["sections"]),
                "blocks": len(doc["blocks"]),
                "tables": len(doc["tables"]),
                "equations": len(doc["equations"]),
                "figures": len(doc["figures"]),
                "footnotes": len(doc["footnotes"]),
                "references": len(doc["references"]),
                "uncertainties": len(doc["uncertainties"]),
                "out_dir": args.out_dir,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
