#!/usr/bin/env python3
"""
inspect_pdf.py - Multi-backend scientific PDF diagnostic inspector (v2).

Diagnoses every page of a PDF before parsing:
  - Encryption / corruption / page count / PDF metadata
  - Text-layer density (chars/page, words/page)
  - Garbled font / broken ToUnicode / CID / PUA ratio detection
  - Image coverage ratio (born-digital vs hybrid vs scanned detection)
  - Line-gap gutter column layout estimation (distinguishes true 2/3-col prose from spanning abstracts & tables)
  - Page dimensions, rotation, and recommended parsing route per page
"""

import argparse
import json
import re
import shutil
import subprocess
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _check_backends() -> Dict[str, bool]:
    backends: Dict[str, bool] = {}
    for mod in ("fitz", "pdfplumber", "pypdf", "pypdfium2", "pytesseract", "PIL", "cv2", "numpy"):
        try:
            __import__(mod)
            backends[mod] = True
        except Exception:
            backends[mod] = False
    for exe in ("pdftotext", "pdftoppm", "pdfinfo", "pdfimages", "tesseract", "qpdf"):
        backends[exe] = shutil.which(exe) is not None
    return backends


def _garble_metrics(text: str) -> Dict[str, Any]:
    if not text:
        return {
            "total_chars": 0,
            "non_ws_chars": 0,
            "cid_tokens": 0,
            "replacement_chars": 0,
            "pua_chars": 0,
            "control_chars": 0,
            "garble_ratio": 0.0,
            "is_garbled": False,
        }
    non_ws = [c for c in text if not c.isspace()]
    n = len(non_ws)
    cid_tokens = len(re.findall(r"\(cid:\d+\)", text))
    replacement_chars = text.count("\ufffd")
    pua_chars = sum(1 for c in non_ws if 0xE000 <= ord(c) <= 0xF8FF)
    control_chars = sum(
        1 for c in non_ws if unicodedata.category(c) in ("Cc", "Cs", "Co") and c not in "\t\n\r"
    )
    bad_units = cid_tokens * 5 + replacement_chars + pua_chars + control_chars
    garble_ratio = round(min(1.0, bad_units / max(1, n)), 4)
    is_garbled = (cid_tokens >= 3) or (garble_ratio >= 0.08 and n >= 20)
    return {
        "total_chars": len(text),
        "non_ws_chars": n,
        "cid_tokens": cid_tokens,
        "replacement_chars": replacement_chars,
        "pua_chars": pua_chars,
        "control_chars": control_chars,
        "garble_ratio": garble_ratio,
        "is_garbled": is_garbled,
    }


def _group_words_into_lines(words: List[Dict[str, Any]], y_tol: float = 3.5) -> List[List[Dict[str, Any]]]:
    if not words:
        return []
    sorted_w = sorted(words, key=lambda w: (round(w["top"], 1), w["x0"]))
    lines: List[List[Dict[str, Any]]] = []
    cur: List[Dict[str, Any]] = [sorted_w[0]]
    cur_y = sorted_w[0]["top"]
    for w in sorted_w[1:]:
        if abs(w["top"] - cur_y) <= y_tol:
            cur.append(w)
        else:
            lines.append(sorted(cur, key=lambda x: x["x0"]))
            cur = [w]
            cur_y = w["top"]
    if cur:
        lines.append(sorted(cur, key=lambda x: x["x0"]))
    return lines


def _estimate_columns(words: List[Dict[str, Any]], page_width: float, page_height: float) -> Dict[str, Any]:
    """
    Estimate column count (1, 2, or 3) using line-level horizontal gutter clustering.
    Immune to spanning title/abstract blocks and distinguishes true prose columns from tables.
    """
    if not words or page_width <= 0 or page_height <= 0:
        return {"estimated_columns": 1, "gutter_x": [], "confidence": 0.0}

    body_words = [
        w for w in words
        if w.get("top", 0) >= page_height * 0.08
        and w.get("bottom", page_height) <= page_height * 0.92
    ]
    lines = _group_words_into_lines(body_words)
    if len(lines) < 6:
        return {"estimated_columns": 1, "gutter_x": [], "confidence": 0.25}

    # Find wide horizontal gaps inside prose-like lines
    gap_centers: List[float] = []
    prose_split_lines = 0
    for ln in lines:
        if len(ln) < 4:
            continue
        # Find gaps >= 12pt (or >= 2.2% of page width)
        min_gap = max(12.0, page_width * 0.022)
        line_gaps = []
        for i in range(len(ln) - 1):
            gap = ln[i + 1]["x0"] - ln[i]["x1"]
            if gap >= min_gap:
                # Require prose-like segments (>= 2 words on at least one side, total >= 5 words)
                left_words = i + 1
                right_words = len(ln) - (i + 1)
                if left_words >= 2 and right_words >= 2:
                    center = (ln[i]["x1"] + ln[i + 1]["x0"]) / 2.0
                    # Must be in interior 25%..75% of page width
                    if 0.25 * page_width <= center <= 0.75 * page_width:
                        line_gaps.append((center, gap))
        if line_gaps:
            # Take up to 2 widest gaps (2-col or 3-col)
            line_gaps.sort(key=lambda x: -x[1])
            # Distinguish table rows (3+ wide gaps on a single line) from 2-col prose
            if len(line_gaps) <= 2:
                prose_split_lines += 1
                for center, _ in line_gaps:
                    gap_centers.append(center)

    if prose_split_lines < max(4, int(len(lines) * 0.18)):
        return {"estimated_columns": 1, "gutter_x": [], "confidence": 0.8}

    # Cluster gap centers within ±18pt
    gap_centers.sort()
    clusters: List[List[float]] = []
    for gx in gap_centers:
        if not clusters or (gx - clusters[-1][-1]) > 18.0:
            clusters.append([gx])
        else:
            clusters[-1].append(gx)

    # Keep clusters supported by at least 4 lines (or 20% of lines)
    min_support = max(4, int(len(lines) * 0.18))
    strong = [
        (round(sum(cl) / len(cl), 2), len(cl))
        for cl in clusters
        if len(cl) >= min_support
    ]
    strong.sort(key=lambda x: -x[1])
    gutters = sorted([g for g, _ in strong[:2]])

    if not gutters:
        return {"estimated_columns": 1, "gutter_x": [], "confidence": 0.75}

    cols = min(3, len(gutters) + 1)
    support_ratio = min(1.0, strong[0][1] / max(1, len(lines)))
    return {
        "estimated_columns": cols,
        "gutter_x": gutters,
        "confidence": round(min(0.98, 0.6 + 0.4 * support_ratio), 2),
    }


def _check_encryption_and_meta(pdf_path: Path) -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "encrypted": False,
        "decryptable_with_empty_password": None,
        "page_count": 0,
        "metadata": {},
        "error": None,
    }
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(pdf_path))
        info["encrypted"] = bool(reader.is_encrypted)
        if reader.is_encrypted:
            try:
                res = reader.decrypt("")
                info["decryptable_with_empty_password"] = bool(res)
                if not res:
                    info["error"] = "PDF is password-protected and cannot be decrypted with empty password."
                    return info
            except Exception as exc:
                info["decryptable_with_empty_password"] = False
                info["error"] = f"Encrypted PDF decryption failed: {exc}"
                return info
        info["page_count"] = len(reader.pages)
        meta = reader.metadata or {}
        clean_meta = {}
        for k, v in meta.items():
            key = str(k).lstrip("/")
            if v is not None:
                clean_meta[key] = str(v)[:300]
        info["metadata"] = clean_meta
        return info
    except Exception as exc:
        info["error"] = f"pypdf read failed: {exc}"
        if shutil.which("pdfinfo"):
            try:
                proc = subprocess.run(
                    ["pdfinfo", str(pdf_path)],
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                if proc.returncode == 0:
                    info["error"] = None
                    for line in proc.stdout.splitlines():
                        if ":" in line:
                            k, v = line.split(":", 1)
                            k, v = k.strip(), v.strip()
                            if k == "Pages":
                                info["page_count"] = int(v)
                            elif k == "Encrypted":
                                info["encrypted"] = v.lower().startswith("yes")
                            else:
                                info["metadata"][k] = v[:300]
            except Exception:
                pass
        return info


def inspect_pdf(pdf_path: str, max_pages: Optional[int] = None) -> Dict[str, Any]:
    path = Path(pdf_path)
    backends = _check_backends()
    report: Dict[str, Any] = {
        "file": str(path),
        "exists": path.exists(),
        "size_bytes": path.stat().st_size if path.exists() else 0,
        "backends_available": backends,
        "status": "ok",
        "warnings": [],
        "encryption": {},
        "page_count": 0,
        "pages": [],
        "summary": {},
    }

    if not path.exists():
        report["status"] = "file_not_found"
        report["warnings"].append(f"File does not exist: {pdf_path}")
        return report

    if report["size_bytes"] == 0:
        report["status"] = "empty_file"
        report["warnings"].append("PDF file is 0 bytes.")
        return report

    enc_info = _check_encryption_and_meta(path)
    report["encryption"] = {
        "encrypted": enc_info["encrypted"],
        "decryptable_with_empty_password": enc_info["decryptable_with_empty_password"],
    }
    report["metadata"] = enc_info["metadata"]
    report["page_count"] = enc_info["page_count"]

    if enc_info["encrypted"] and not enc_info["decryptable_with_empty_password"]:
        report["status"] = "unparseable_encrypted"
        report["warnings"].append(enc_info["error"] or "Encrypted PDF requires password.")
        return report

    if enc_info["error"] and enc_info["page_count"] == 0:
        report["status"] = "corrupt_pdf"
        report["warnings"].append(enc_info["error"])
        return report

    pages_diag: List[Dict[str, Any]] = []
    if backends.get("pdfplumber"):
        import pdfplumber

        try:
            with pdfplumber.open(str(path)) as pdf:
                total = len(pdf.pages)
                report["page_count"] = total
                limit = min(total, max_pages) if max_pages else total
                for idx in range(limit):
                    page = pdf.pages[idx]
                    pw = float(page.width or 0)
                    ph = float(page.height or 0)
                    area = max(1.0, pw * ph)
                    text = page.extract_text() or ""
                    words = page.extract_words(keep_blank_chars=False, use_text_flow=False) or []
                    garble = _garble_metrics(text)
                    col_info = _estimate_columns(words, pw, ph)

                    img_area = 0.0
                    images = page.images or []
                    for im in images:
                        iw = max(0.0, float(im.get("x1", 0)) - float(im.get("x0", 0)))
                        ih = max(0.0, float(im.get("bottom", 0)) - float(im.get("top", 0)))
                        img_area += iw * ih
                    img_cov = round(min(1.0, img_area / area), 4)
                    n_lines = len(page.lines or []) + len(page.rects or [])

                    if garble["is_garbled"]:
                        route = "full_ocr"
                        reason = f"Garbled text layer detected (cid={garble['cid_tokens']}, ratio={garble['garble_ratio']})"
                    elif garble["non_ws_chars"] < 40 and img_cov >= 0.35:
                        route = "full_ocr"
                        reason = f"Scanned page detected (chars={garble['non_ws_chars']}, image_coverage={img_cov})"
                    elif garble["non_ws_chars"] < 40 and len(images) > 0:
                        route = "full_ocr"
                        reason = f"Low text layer with embedded images (chars={garble['non_ws_chars']}, images={len(images)})"
                    elif img_cov >= 0.45 and garble["non_ws_chars"] >= 40:
                        route = "hybrid_ocr"
                        reason = f"Hybrid page (text={garble['non_ws_chars']} chars, image_coverage={img_cov})"
                    else:
                        route = "text_structured"
                        reason = "Born-digital text layer intact"

                    pages_diag.append({
                        "pdf_page": idx + 1,
                        "width": round(pw, 2),
                        "height": round(ph, 2),
                        "rotation": int(getattr(page, "rotation", 0) or 0),
                        "word_count": len(words),
                        "char_count": garble["non_ws_chars"],
                        "garble": garble,
                        "image_count": len(images),
                        "image_coverage": img_cov,
                        "line_rect_count": n_lines,
                        "layout": col_info,
                        "recommended_route": route,
                        "route_reason": reason,
                    })
        except Exception as exc:
            report["status"] = "partial_inspection_error"
            report["warnings"].append(f"pdfplumber inspection error: {exc}")
    else:
        report["warnings"].append("pdfplumber unavailable; falling back to pypdf basic inspection.")
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        limit = min(len(reader.pages), max_pages) if max_pages else len(reader.pages)
        for idx in range(limit):
            page = reader.pages[idx]
            text = page.extract_text() or ""
            garble = _garble_metrics(text)
            route = "full_ocr" if (garble["is_garbled"] or garble["non_ws_chars"] < 40) else "text_structured"
            pages_diag.append({
                "pdf_page": idx + 1,
                "width": float(page.mediabox.width),
                "height": float(page.mediabox.height),
                "rotation": int(page.get("/Rotate", 0) or 0),
                "word_count": len(text.split()),
                "char_count": garble["non_ws_chars"],
                "garble": garble,
                "image_count": len(getattr(page, "images", []) or []),
                "image_coverage": None,
                "line_rect_count": None,
                "layout": {"estimated_columns": 1, "gutter_x": [], "confidence": 0.1},
                "recommended_route": route,
                "route_reason": "pypdf fallback",
            })

    report["pages"] = pages_diag
    route_counts = Counter(p["recommended_route"] for p in pages_diag)
    col_counts = Counter(p["layout"]["estimated_columns"] for p in pages_diag)
    dominant_cols = col_counts.most_common(1)[0][0] if col_counts else 1
    ocr_pages = [p["pdf_page"] for p in pages_diag if p["recommended_route"] in ("full_ocr", "hybrid_ocr")]
    garbled_pages = [p["pdf_page"] for p in pages_diag if p["garble"]["is_garbled"]]

    if ocr_pages and len(ocr_pages) == len(pages_diag):
        doc_type = "scanned_or_garbled"
    elif ocr_pages:
        doc_type = "mixed_digital_and_scanned"
    else:
        doc_type = "born_digital"

    report["summary"] = {
        "document_type": doc_type,
        "inspected_pages": len(pages_diag),
        "dominant_columns": dominant_cols,
        "route_distribution": dict(route_counts),
        "ocr_pages": ocr_pages,
        "garbled_pages": garbled_pages,
        "total_non_ws_chars": sum(p["char_count"] for p in pages_diag),
    }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Diagnose scientific PDF layout, text layer, garbling, and OCR needs.")
    parser.add_argument("pdf_path", help="Path to input PDF file")
    parser.add_argument("--out", "-o", help="Optional path to write JSON report")
    parser.add_argument("--max-pages", type=int, default=None, help="Optional max pages to inspect")
    args = parser.parse_args()

    result = inspect_pdf(args.pdf_path, max_pages=args.max_pages)
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(payload, encoding="utf-8")
        print(f"Wrote inspection report to {args.out} (status={result['status']}, pages={result['page_count']})")
    else:
        print(payload)


if __name__ == "__main__":
    main()
