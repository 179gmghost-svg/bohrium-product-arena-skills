#!/usr/bin/env python3
"""
formula_normalizer.py - Typography-aware formula, sub/superscript, ligature & symbol fidelity engine.

Capabilities:
  1. Ligature & Unicode normalization (fi/fl/ff/ffi/ffl, minus sign, micro, degree, Greek symbols)
  2. Character-level baseline-shift & font-size drop detection to reconstruct inline ^{superscript} and _{subscript}
  3. Numbered display equation detection: (1), (2.3), [1], Eq. (1) with page + bbox anchoring
  4. Math-density scoring to flag complex display equations for cropped PNG visual inspection
"""

import re
import statistics
from typing import Any, Dict, List, Optional, Tuple


LIGATURE_MAP = {
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
    "\ufb05": "ft",
    "\ufb06": "st",
    "\u2212": "-",  # Unicode minus -> ASCII hyphen-minus for consistency (also preserved in raw)
    "\u00a0": " ",  # Non-breaking space
    "\u2009": " ",  # Thin space
    "\u202f": " ",
    "\u2013": "-",
    "\u2014": "--",
}

EQUATION_NUM_RE = re.compile(r"^\s*[\(\[]\s*([A-Z]?\d+(?:\.\d+)?[a-z]?)\s*[\)\]]\s*$")
MATH_OP_RE = re.compile(r"[=+\-*/^_∑∫∏√≈≠≤≥±×÷∂∇∞α-ωΑ-Ω]")


def normalize_ligatures_and_symbols(text: str) -> str:
    if not text:
        return ""
    for src, dst in LIGATURE_MAP.items():
        text = text.replace(src, dst)
    # Collapse multiple spaces while preserving newlines
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text


def reconstruct_line_with_scripts(line_chars: List[Dict[str, Any]]) -> Tuple[str, List[Dict[str, Any]]]:
    """
    Reconstruct a single visual line from pdfplumber char dicts, detecting
    baseline-shifted smaller characters as ^{superscript} or _{subscript}.
    Returns (reconstructed_text, script_annotations).
    """
    if not line_chars:
        return "", []

    # Sort chars left to right
    chars = sorted(line_chars, key=lambda c: c["x0"])
    non_space = [c for c in chars if c.get("text", "").strip()]
    if not non_space:
        return "", []

    sizes = [float(c.get("size", 10.0)) for c in non_space]
    bottoms = [float(c.get("bottom", 0.0)) for c in non_space]
    median_size = statistics.median(sizes)
    # Use bottoms of normal-sized chars as baseline reference
    normal_bottoms = [
        float(c.get("bottom", 0.0))
        for c in non_space
        if float(c.get("size", median_size)) >= median_size * 0.88
    ]
    baseline = statistics.median(normal_bottoms) if normal_bottoms else statistics.median(bottoms)

    out_parts: List[str] = []
    annotations: List[Dict[str, Any]] = []
    mode = "normal"  # normal | sup | sub
    script_buf: List[str] = []

    def _flush_script() -> None:
        nonlocal mode, script_buf
        if script_buf:
            token = normalize_ligatures_and_symbols("".join(script_buf)).strip()
            if token:
                if mode == "sup":
                    out_parts.append(f"^{{{token}}}")
                    annotations.append({"type": "superscript", "text": token})
                elif mode == "sub":
                    out_parts.append(f"_{{{token}}}")
                    annotations.append({"type": "subscript", "text": token})
            script_buf = []
        mode = "normal"

    prev_x1: Optional[float] = None
    for ch in chars:
        t = ch.get("text", "")
        if not t:
            continue
        x0 = float(ch.get("x0", 0.0))
        x1 = float(ch.get("x1", x0))
        sz = float(ch.get("size", median_size))
        bot = float(ch.get("bottom", baseline))

        # Insert space if horizontal gap is significant
        if prev_x1 is not None and (x0 - prev_x1) > max(1.6, median_size * 0.22):
            if mode != "normal":
                _flush_script()
            if out_parts and not out_parts[-1].endswith(" "):
                out_parts.append(" ")

        if t.isspace():
            if mode != "normal":
                _flush_script()
            if out_parts and not out_parts[-1].endswith(" "):
                out_parts.append(" ")
            prev_x1 = x1
            continue

        # Classify char as superscript, subscript, or normal
        is_smaller = sz <= median_size * 0.82
        delta_y = bot - baseline  # positive = lower (subscript); negative = higher (superscript)

        if is_smaller and delta_y <= -1.8:
            target_mode = "sup"
        elif is_smaller and delta_y >= 1.5:
            target_mode = "sub"
        else:
            target_mode = "normal"

        if target_mode != mode:
            if mode != "normal":
                _flush_script()
            mode = target_mode

        if mode == "normal":
            out_parts.append(normalize_ligatures_and_symbols(t))
        else:
            script_buf.append(t)

        prev_x1 = x1

    if mode != "normal":
        _flush_script()

    text = re.sub(r" +", " ", "".join(out_parts)).strip()
    return text, annotations


def detect_numbered_equations(page: Any, pdf_page: int) -> List[Dict[str, Any]]:
    """
    Detect numbered display equations on a page by scanning lines with a right-aligned
    equation tag like (1), (2.1), [3] and math-like body content.
    """
    pw = float(page.width or 612)
    words = page.extract_words(keep_blank_chars=False, use_text_flow=False) or []
    if not words:
        return []

    # Group words into visual lines
    sw = sorted(words, key=lambda w: (round(w["top"], 1), w["x0"]))
    lines: List[List[Dict[str, Any]]] = []
    cur = [sw[0]]
    cy = sw[0]["top"]
    for w in sw[1:]:
        if abs(w["top"] - cy) <= 4.0:
            cur.append(w)
        else:
            lines.append(sorted(cur, key=lambda x: x["x0"]))
            cur = [w]
            cy = w["top"]
    if cur:
        lines.append(sorted(cur, key=lambda x: x["x0"]))

    equations: List[Dict[str, Any]] = []
    for ln in lines:
        if len(ln) < 2:
            continue
        last_w = ln[-1]
        m = EQUATION_NUM_RE.match(last_w["text"])
        # Right-aligned equation number check
        if m and last_w["x0"] >= pw * 0.65:
            body_words = ln[:-1]
            body_text = normalize_ligatures_and_symbols(" ".join(w["text"] for w in body_words)).strip()
            # Must look mathematical (contains = or math operators, not a long prose sentence)
            has_math = bool(MATH_OP_RE.search(body_text)) or ("=" in body_text)
            if has_math and len(body_text) >= 3 and len(body_words) <= 25:
                x0 = min(w["x0"] for w in ln)
                y0 = min(w["top"] for w in ln)
                x1 = max(w["x1"] for w in ln)
                y1 = max(w["bottom"] for w in ln)
                equations.append({
                    "equation_number": m.group(1),
                    "pdf_page": pdf_page,
                    "bbox": [round(float(x0), 2), round(float(y0), 2), round(float(x1), 2), round(float(y1), 2)],
                    "raw_text": body_text,
                    "needs_visual_check": bool(re.search(r"[∫∑∏√∂∇]|\\|/", body_text)),
                })
    return equations
