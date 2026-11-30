#!/usr/bin/env python3
"""Preprocess academic manuscripts (plain text, Markdown, LaTeX) into locked sentences.

Extracts:
  - Structure-preserving layout_map so export_polished.py can reconstruct the
    exact original Markdown/LaTeX formatting.
  - Sentence-level units with section context and whitespace preservation.
  - Protected tokens: LaTeX math, citations, cross-references, numbers + units,
    and standalone numbers.
  - Abbreviations (first-use expansion tracking) and candidate terminology table
    with drift-variant detection.

Zero external dependencies (Python 3.9+ standard library only).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# Academic abbreviations that end with a period and must NOT trigger sentence split
NON_SPLITTING_ABBRS = {
    "fig", "figs", "tab", "tabs", "eq", "eqs", "ref", "refs", "sec", "secs",
    "ch", "vol", "no", "pp", "vs", "etc", "al", "dr", "prof", "mr", "ms", "mrs",
    "st", "ca", "approx", "cf", "eg", "ie", "e.g", "i.e", "et", "inc", "ltd",
    "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
    "u.s", "u.k", "ph.d", "m.s", "b.s", "min", "max", "avg", "std", "wt", "mol",
}

# Common universal acronyms that usually do not require first-use expansion
UNIVERSAL_ACRONYMS = {
    "DNA", "RNA", "PCR", "UV", "IR", "NMR", "XRD", "SEM", "TEM", "XPS", "FTIR",
    "URL", "PDF", "HTML", "JSON", "CSV", "API", "CPU", "GPU", "RAM", "USB",
    "USA", "UK", "EU", "UN", "WHO", "FDA", "NASA", "IEEE", "ACM", "ACS",
    "AI", "IT", "TV", "CD", "DC", "AC", "RF", "LED", "LCD", "RGB", "SI", "SD",
    "SE", "CI", "OR", "HR", "ANOVA", "RMSE", "MAE", "AUC", "ROC", "IQR",
}

# Protected token regexes
RE_MATH_DISPLAY = re.compile(r"(\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\])")
RE_MATH_INLINE = re.compile(r"(\\\([\s\S]+?\\\)|(?<!\\)\$(?!\$)(?:\\.|[^$\\])+(?<!\\)\$)")
RE_LATEX_CITE = re.compile(r"\\cite[a-zA-Z*]*\s*(?:\[[^\]]*\]\s*)*\{[^}]+\}")
RE_BRACKET_CITE = re.compile(r"\[(?:\d+(?:\s*[-–—]\s*\d+)?(?:\s*,\s*\d+(?:\s*[-–—]\s*\d+)?)*)\]")
RE_AUTHOR_YEAR_CITE = re.compile(
    r"\([A-Z][A-Za-z\-]+(?:\s+(?:et\s+al\.|&\s+[A-Z][A-Za-z\-]+|and\s+[A-Z][A-Za-z\-]+))?,\s*(?:19|20)\d{2}[a-z]?(?:;\s*[A-Z][A-Za-z\-]+(?:\s+(?:et\s+al\.|&\s+[A-Z][A-Za-z\-]+|and\s+[A-Z][A-Za-z\-]+))?,\s*(?:19|20)\d{2}[a-z]?)*\)"
)
RE_LATEX_REF = re.compile(r"\\(?:eq|auto|c|C|page|name)?ref\*?\{[^}]+\}")
RE_TEXT_CROSS_REF = re.compile(
    r"\b(?:Figures?|Figs?\.|Tables?|Tabs?\.|Equations?|Eqs?\.|Sections?|Secs?\.|Schemes?|Appendices?|Appendix)\s*(?:\(\s*)?[A-Z]?\d+(?:\.\d+)*[a-z]?(?:\s*\))?"
    r"|(?:图|表|式|公式|第)\s*(?:\(\s*)?[A-Z]?\d+(?:\.\d+)*[a-z]?(?:\s*\))?(?:章|节)?",
)

UNIT_PATTERN = (
    r"(?:°C|°F|℃|%|wt%|vol%|at%|mol%|ppm|ppb|ppt|"
    r"kPa|MPa|GPa|Pa|bar|atm|mmHg|Torr|"
    r"nm|μm|um|mm|cm|dm|km|Å|m|"
    r"ng|μg|ug|mg|kg|g|"
    r"nL|μL|uL|mL|L|"
    r"nM|μM|uM|mM|M|"
    r"ms|μs|us|ns|ps|fs|min|hr|hrs|h|s|d|yr|yrs|"
    r"eV|keV|MeV|GeV|kJ|MJ|J|kcal|cal|mW|kW|MW|W|"
    r"mV|kV|V|mA|μA|uA|A|Ω|kΩ|MΩ|Hz|kHz|MHz|GHz|"
    r"rpm|K|mol|mmol|μmol|umol|Da|kDa|bp|kb|Mb|GB|TB|MB|KB)"
    r"(?:/(?:mol|L|mL|g|kg|mg|s|min|h|m2|cm2|m3|cm3|K|s2|m\^2|cm\^2))?"
)

RE_NUMBER_UNIT = re.compile(
    r"(?<![A-Za-z0-9_])"
    r"(?:[<>≤≥~≈±]\s*)?"
    r"\d+(?:,\d{3})*(?:\.\d+)?"
    r"(?:\s*(?:±|\+/-|–|—|-|to)\s*\d+(?:,\d{3})*(?:\.\d+)?)?"
    r"(?:\s*[×xX*]\s*10\^?\{?-?\d+\}?|[eE][+-]?\d+)?"
    r"\s*" + UNIT_PATTERN + r"(?![A-Za-z0-9_])"
)
RE_PVALUE = re.compile(r"\b[pP]\s*[<>≤≥=]\s*0?\.\d+(?:[eE][+-]?\d+)?")
RE_STANDALONE_NUM = re.compile(r"(?<![A-Za-z0-9_\\])\d+(?:,\d{3})*(?:\.\d+)?(?![A-Za-z0-9_])")
RE_URL = re.compile(r"https?://[^\s\)\]>\"']+")

RE_ABBR_DEF_EN = re.compile(r"([A-Za-z][A-Za-z0-9\-/\s]{2,80}?)\s*\(([A-Z][A-Z0-9\-]{1,10})\)")
RE_ABBR_DEF_ZH = re.compile(r"([\u4e00-\u9fffA-Za-z0-9\-]{2,25})\s*[（(]([A-Z][A-Z0-9\-]{1,10})[）)]")
RE_ABBR_USE = re.compile(r"\b([A-Z][A-Z0-9\-]{1,9})\b")

# LaTeX verbatim / non-prose environments
LATEX_LOCKED_ENVS = {
    "equation", "equation*", "align", "align*", "gather", "gather*",
    "multline", "multline*", "eqnarray", "eqnarray*", "verbatim", "lstlisting",
    "minted", "tikzpicture", "tabular", "tabular*", "table", "table*",
    "figure", "figure*", "algorithm", "algorithmic", "bibliography",
}


def read_text_with_fallback(path: Path) -> Tuple[str, str, List[str]]:
    """Read text trying UTF-8 first, falling back gracefully with warnings."""
    warnings: List[str] = []
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            text = raw.decode(enc)
            if enc not in ("utf-8-sig", "utf-8"):
                warnings.append(f"Input file decoded using fallback encoding '{enc}' instead of UTF-8.")
            return text, enc, warnings
        except UnicodeDecodeError:
            continue
    text = raw.decode("utf-8", errors="replace")
    warnings.append("Input file contained invalid byte sequences; decoded with UTF-8 replacement characters.")
    return text, "utf-8-replace", warnings


def detect_format(text: str, path: Path, requested: str) -> str:
    if requested != "auto":
        return requested
    ext = path.suffix.lower()
    if ext == ".tex":
        return "latex"
    if ext in (".md", ".markdown"):
        return "markdown"
    if re.search(r"\\(?:documentclass|begin\{document\}|section\*?\{|cite\{)", text):
        return "latex"
    if re.search(r"(?m)^#{1,6}\s+\S", text) or "```" in text:
        return "markdown"
    return "text"


def mask_spans(text: str, patterns: List[re.Pattern]) -> Tuple[str, Dict[str, str]]:
    """Temporarily mask protected spans (math, commands, URLs) during sentence splitting."""
    masked = text
    store: Dict[str, str] = {}
    idx = 0

    def _repl(match: re.Match) -> str:
        nonlocal idx
        key = f"__MASK_{idx}__"
        idx += 1
        store[key] = match.group(0)
        return key

    for pat in patterns:
        masked = pat.sub(_repl, masked)
    return masked, store


def unmask_text(text: str, store: Dict[str, str]) -> str:
    result = text
    for key in sorted(store.keys(), key=lambda k: int(k.strip("_").split("_")[1]), reverse=True):
        result = result.replace(key, store[key])
    return result


def split_paragraph_into_sentences(paragraph: str) -> List[Tuple[str, str, str]]:
    """Split a single prose paragraph into [(leading_ws, sentence_text, trailing_ws), ...].

    Preserves exact characters so concatenating all (leading_ws + sentence_text + trailing_ws)
    reconstructs `paragraph` identically.
    """
    if not paragraph.strip():
        return []

    masked, store = mask_spans(
        paragraph,
        [RE_MATH_DISPLAY, RE_MATH_INLINE, RE_LATEX_CITE, RE_LATEX_REF, RE_AUTHOR_YEAR_CITE, RE_URL],
    )

    split_points: List[int] = [0]
    n = len(masked)
    i = 0
    while i < n:
        ch = masked[i]
        if ch in "。？！":
            j = i + 1
            while j < n and masked[j] in "”’』」》）)\"'":
                j += 1
            if j < n:
                split_points.append(j)
            i = j
            continue

        if ch in ".?!":
            if ch == "." and i > 0 and i + 1 < n and masked[i - 1].isdigit() and masked[i + 1].isdigit():
                i += 1
                continue
            if ch == "." and i + 1 < n and masked[i + 1] == ".":
                i += 1
                continue
            if ch == ".":
                word_match = re.search(r"([A-Za-z\.]+)$", masked[:i])
                if word_match:
                    token = word_match.group(1).lower().lstrip(".")
                    if token in NON_SPLITTING_ABBRS or (len(token) == 1 and token.isalpha()):
                        i += 1
                        continue
            j = i + 1
            while j < n and masked[j] in "\"')]}”’":
                j += 1
            if j < n and masked[j].isspace():
                k = j
                while k < n and masked[k].isspace():
                    k += 1
                if k < n:
                    next_ch = masked[k]
                    if next_ch.isupper() or next_ch in "\"'([\\“‘" or "\u4e00" <= next_ch <= "\u9fff" or masked[k:].startswith("__MASK_"):
                        split_points.append(j)
                        i = k
                        continue
            i = j
            continue
        i += 1

    split_points.append(n)
    raw_chunks = [unmask_text(masked[a:b], store) for a, b in zip(split_points[:-1], split_points[1:])]

    result: List[Tuple[str, str, str]] = []
    for chunk in raw_chunks:
        if not chunk:
            continue
        m = re.match(r"^(\s*)([\s\S]*?)(\s*)$", chunk)
        assert m is not None
        lead, body, trail = m.group(1), m.group(2), m.group(3)
        if body:
            result.append((lead, body, trail))
        elif result:
            p_lead, p_body, p_trail = result[-1]
            result[-1] = (p_lead, p_body, p_trail + chunk)
    return result


def parse_document_blocks(text: str, fmt: str) -> List[Dict[str, Any]]:
    """Partition text into structural (locked) and prose (editable) blocks."""
    blocks: List[Dict[str, Any]] = []
    current_section = "Root"

    if fmt == "latex":
        doc_match = re.search(r"\\begin\{document\}", text)
        pos = 0
        if doc_match:
            preamble_end = doc_match.end()
            blocks.append({"type": "locked", "content": text[:preamble_end], "section": "Preamble"})
            pos = preamble_end

        lines = text[pos:].splitlines(keepends=True)
        in_locked_env: Optional[str] = None
        locked_buf: List[str] = []
        prose_buf: List[str] = []

        def flush_prose() -> None:
            if prose_buf:
                blocks.append({"type": "prose", "content": "".join(prose_buf), "section": current_section})
                prose_buf.clear()

        def flush_locked() -> None:
            if locked_buf:
                blocks.append({"type": "locked", "content": "".join(locked_buf), "section": current_section})
                locked_buf.clear()

        for line in lines:
            stripped = line.strip()
            if in_locked_env:
                locked_buf.append(line)
                if re.search(rf"\\end\{{{re.escape(in_locked_env)}\}}", stripped):
                    in_locked_env = None
                    flush_locked()
                continue

            begin_m = re.match(r"^\\begin\{([^}]+)\}", stripped)
            if begin_m and begin_m.group(1) in LATEX_LOCKED_ENVS:
                flush_prose()
                env_name = begin_m.group(1)
                locked_buf.append(line)
                if not re.search(rf"\\end\{{{re.escape(env_name)}\}}", stripped):
                    in_locked_env = env_name
                else:
                    flush_locked()
                continue

            sec_m = re.match(r"^\\(?:sub)*section\*?\{([^}]+)\}", stripped)
            if sec_m:
                flush_prose()
                current_section = sec_m.group(1).strip()
                blocks.append({"type": "locked", "content": line, "section": current_section})
                continue

            if re.match(r"^\\(?:begin|end)\{abstract\}", stripped):
                flush_prose()
                if "begin" in stripped:
                    current_section = "Abstract"
                blocks.append({"type": "locked", "content": line, "section": current_section})
                continue

            if (
                not stripped
                or stripped.startswith("%")
                or stripped in (r"\[", r"\]", "$$", r"\end{document}", r"\maketitle")
                or re.match(r"^\\(?:title|author|date|bibliography|bibliographystyle|label|newpage|clearpage|vspace|hspace|noindent)\b", stripped)
            ):
                flush_prose()
                blocks.append({"type": "locked", "content": line, "section": current_section})
                continue

            prose_buf.append(line)

        flush_prose()
        flush_locked()
        return blocks

    lines = text.splitlines(keepends=True)
    in_code_fence = False
    in_math_fence = False
    locked_buf = []
    prose_buf = []

    def flush_prose() -> None:
        if prose_buf:
            blocks.append({"type": "prose", "content": "".join(prose_buf), "section": current_section})
            prose_buf.clear()

    def flush_locked() -> None:
        if locked_buf:
            blocks.append({"type": "locked", "content": "".join(locked_buf), "section": current_section})
            locked_buf.clear()

    for line in lines:
        stripped = line.strip()
        if fmt == "markdown":
            if stripped.startswith("```"):
                flush_prose()
                locked_buf.append(line)
                in_code_fence = not in_code_fence
                if not in_code_fence:
                    flush_locked()
                continue
            if in_code_fence:
                locked_buf.append(line)
                continue

        if stripped == "$$":
            flush_prose()
            locked_buf.append(line)
            in_math_fence = not in_math_fence
            if not in_math_fence:
                flush_locked()
            continue
        if in_math_fence:
            locked_buf.append(line)
            continue

        if fmt == "markdown":
            h_m = re.match(r"^#{1,6}\s+(.+)$", stripped)
            if h_m:
                flush_prose()
                current_section = h_m.group(1).strip()
                blocks.append({"type": "locked", "content": line, "section": current_section})
                continue
            if stripped.startswith("|") or re.match(r"^[-*_]{3,}$", stripped):
                flush_prose()
                blocks.append({"type": "locked", "content": line, "section": current_section})
                continue

        if fmt == "text" and re.match(
            r"^(?:(?:\d+(?:\.\d+)*\.?\s+)?(?:Abstract|Introduction|Methods?|Materials and Methods|Results?|Discussion|Conclusion|Conclusions|References|Acknowledgments?|摘要|引言|方法|结果|讨论|结论))$",
            stripped,
            re.IGNORECASE,
        ):
            flush_prose()
            current_section = stripped
            blocks.append({"type": "locked", "content": line, "section": current_section})
            continue

        if not stripped:
            flush_prose()
            blocks.append({"type": "locked", "content": line, "section": current_section})
            continue

        prose_buf.append(line)

    flush_prose()
    flush_locked()
    return blocks


def extract_protected_tokens(sentence: str) -> Dict[str, List[str]]:
    """Extract all protected tokens from a sentence with span deduplication."""
    tokens: Dict[str, List[str]] = {
        "math": [],
        "citations": [],
        "cross_refs": [],
        "numbers_units": [],
        "standalone_numbers": [],
        "urls": [],
    }
    occupied: List[Tuple[int, int]] = []

    def is_occupied(start: int, end: int) -> bool:
        return any(not (end <= s or start >= e) for s, e in occupied)

    def collect(pattern: re.Pattern, bucket: str) -> None:
        for m in pattern.finditer(sentence):
            if not is_occupied(m.start(), m.end()):
                tokens[bucket].append(m.group(0).strip())
                occupied.append((m.start(), m.end()))

    collect(RE_MATH_DISPLAY, "math")
    collect(RE_MATH_INLINE, "math")
    collect(RE_URL, "urls")
    collect(RE_LATEX_CITE, "citations")
    collect(RE_BRACKET_CITE, "citations")
    collect(RE_AUTHOR_YEAR_CITE, "citations")
    collect(RE_LATEX_REF, "cross_refs")
    collect(RE_TEXT_CROSS_REF, "cross_refs")
    collect(RE_PVALUE, "numbers_units")
    collect(RE_NUMBER_UNIT, "numbers_units")
    collect(RE_STANDALONE_NUM, "standalone_numbers")
    return tokens


def extract_abbreviations_and_terms(
    sentences: List[Dict[str, Any]],
    user_glossary: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[str]]:
    """Track abbreviation definitions/occurrences and detect candidate term variants."""
    abbr_map: Dict[str, Dict[str, Any]] = {}
    warnings: List[str] = []

    for s in sentences:
        sid = s["id"]
        sec = s["section"]
        text = s["original"]
        cleaned = RE_MATH_DISPLAY.sub(" ", text)
        cleaned = RE_MATH_INLINE.sub(" ", cleaned)
        cleaned = RE_LATEX_CITE.sub(" ", cleaned)
        cleaned = RE_LATEX_REF.sub(" ", cleaned)

        for pat in (RE_ABBR_DEF_EN, RE_ABBR_DEF_ZH):
            for m in pat.finditer(cleaned):
                full_form = m.group(1).strip()
                abbr = m.group(2).strip()
                if abbr.isdigit():
                    continue
                entry = abbr_map.setdefault(
                    abbr,
                    {
                        "abbreviation": abbr,
                        "expanded_forms": [],
                        "first_occurrence": sid,
                        "first_section": sec,
                        "first_defined_at": sid,
                        "occurrences": [],
                        "defined_at": [],
                    },
                )
                if full_form not in entry["expanded_forms"]:
                    entry["expanded_forms"].append(full_form)
                if sid not in entry["defined_at"]:
                    entry["defined_at"].append(sid)
                if entry["first_defined_at"] is None:
                    entry["first_defined_at"] = sid

        for m in RE_ABBR_USE.finditer(cleaned):
            abbr = m.group(1)
            if abbr.isdigit() or len(abbr) < 2:
                continue
            entry = abbr_map.setdefault(
                abbr,
                {
                    "abbreviation": abbr,
                    "expanded_forms": [],
                    "first_occurrence": sid,
                    "first_section": sec,
                    "first_defined_at": None,
                    "occurrences": [],
                    "defined_at": [],
                },
            )
            if sid not in entry["occurrences"]:
                entry["occurrences"].append(sid)

    for abbr, info in abbr_map.items():
        info["is_universal"] = abbr in UNIVERSAL_ACRONYMS
        info["is_expanded_at_first_use"] = (
            info["first_defined_at"] == info["first_occurrence"]
            if info["first_defined_at"] is not None
            else False
        )
        if not info["is_universal"] and info["first_defined_at"] is None:
            warnings.append(
                f"Abbreviation '{abbr}' first appears in {info['first_occurrence']} ({info['first_section']}) without an explicit expansion."
            )
        elif info["first_defined_at"] and info["first_defined_at"] != info["first_occurrence"]:
            warnings.append(
                f"Abbreviation '{abbr}' is used in {info['first_occurrence']} before being defined in {info['first_defined_at']}."
            )

    full_text = "\n".join(s["original"] for s in sentences)
    stopwords = {
        "the", "and", "for", "with", "that", "this", "from", "were", "have", "been",
        "into", "their", "which", "also", "more", "than", "such", "these", "those",
        "before", "after", "under", "over", "between", "through", "during", "while",
    }
    phrase_counts: Counter = Counter()
    # Extract sliding 2-gram and 3-gram phrases allowing internal hyphens (e.g. "metal-organic framework" vs "metal organic framework")
    raw_words = re.findall(r"[A-Za-z]{2,}(?:-[A-Za-z]{2,})*", full_text)
    for w in raw_words:
        if "-" in w:
            phrase_counts[w.lower()] += 1
    for n_gram in (2, 3):
        for idx in range(len(raw_words) - n_gram + 1):
            chunk = [w.lower() for w in raw_words[idx : idx + n_gram]]
            if chunk[0] in stopwords or chunk[-1] in stopwords:
                continue
            if any(w in stopwords for w in chunk):
                continue
            phrase_counts[" ".join(chunk)] += 1

    norm_groups: Dict[str, List[Tuple[str, int]]] = defaultdict(list)
    for phrase, cnt in phrase_counts.items():
        norm = re.sub(r"[\s\-]+", "", phrase).rstrip("s")
        if len(norm) >= 6:
            norm_groups[norm].append((phrase, cnt))

    candidate_terms: List[Dict[str, Any]] = []
    if user_glossary:
        for item in user_glossary:
            candidate_terms.append(item)

    seen_canonical = {c.get("canonical", "").lower() for c in candidate_terms}
    for norm, variants in norm_groups.items():
        distinct = sorted({v for v, _ in variants})
        if len(distinct) > 1:
            canonical = sorted(variants, key=lambda x: (-x[1], len(x[0])))[0][0]
            if canonical not in seen_canonical:
                aliases = [v for v in distinct if v != canonical]
                candidate_terms.append(
                    {
                        "canonical": canonical,
                        "abbreviation": "",
                        "aliases": aliases,
                        "source": "auto_drift_detection",
                    }
                )
                warnings.append(
                    f"Potential terminology variant drift detected: '{canonical}' vs {aliases}."
                )

    return abbr_map, candidate_terms, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description="Preprocess academic manuscript for minimal-edit polishing.")
    parser.add_argument("--input", required=True, help="Path to input manuscript (.txt, .md, .tex)")
    parser.add_argument("--output-dir", required=True, help="Directory to write sentences.json and protected_tokens.json")
    parser.add_argument("--format", default="auto", choices=["auto", "text", "markdown", "latex"], help="Input format")
    parser.add_argument("--glossary", default=None, help="Optional JSON glossary file")
    args = parser.parse_args()

    in_path = Path(args.input)
    if not in_path.exists():
        print(f"ERROR: Input file not found: {in_path}", file=sys.stderr)
        return 1

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    text, encoding_used, warnings = read_text_with_fallback(in_path)
    fmt = detect_format(text, in_path, args.format)

    user_glossary: Optional[List[Dict[str, Any]]] = None
    if args.glossary:
        g_path = Path(args.glossary)
        if g_path.exists():
            user_glossary = json.loads(g_path.read_text(encoding="utf-8"))
        else:
            warnings.append(f"Specified glossary file not found: {g_path}")

    blocks = parse_document_blocks(text, fmt)

    layout_map: List[Dict[str, Any]] = []
    sentences: List[Dict[str, Any]] = []
    per_sentence_tokens: Dict[str, Dict[str, List[str]]] = {}

    sent_counter = 0
    para_counter = 0
    sections_seen: List[str] = []

    for blk in blocks:
        sec = blk["section"]
        if sec not in sections_seen:
            sections_seen.append(sec)

        if blk["type"] == "locked":
            layout_map.append({"kind": "literal", "text": blk["content"]})
            continue

        para_counter += 1
        pieces = split_paragraph_into_sentences(blk["content"])
        if not pieces:
            layout_map.append({"kind": "literal", "text": blk["content"]})
            continue

        for lead, body, trail in pieces:
            sent_counter += 1
            sid = f"S{sent_counter:03d}"
            ptokens = extract_protected_tokens(body)
            sentences.append(
                {
                    "id": sid,
                    "section": sec,
                    "paragraph_index": para_counter,
                    "original": body,
                    "leading_ws": lead,
                    "trailing_ws": trail,
                }
            )
            per_sentence_tokens[sid] = ptokens
            layout_map.append({"kind": "sentence", "sentence_id": sid, "leading_ws": lead, "trailing_ws": trail})

    abbr_map, candidate_terms, abbr_warnings = extract_abbreviations_and_terms(sentences, user_glossary)
    warnings.extend(abbr_warnings)

    sentences_payload = {
        "meta": {
            "input_file": str(in_path),
            "format": fmt,
            "encoding_used": encoding_used,
            "total_sentences": len(sentences),
            "sections": sections_seen,
        },
        "sentences": sentences,
        "layout_map": layout_map,
    }

    protected_payload = {
        "meta": {
            "input_file": str(in_path),
            "format": fmt,
            "total_sentences": len(sentences),
        },
        "per_sentence": per_sentence_tokens,
        "abbreviations": abbr_map,
        "candidate_terms": candidate_terms,
        "initial_warnings": warnings,
    }

    (out_dir / "sentences.json").write_text(json.dumps(sentences_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "protected_tokens.json").write_text(json.dumps(protected_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"Preprocessed {in_path.name} ({fmt}, {encoding_used}): "
        f"{len(sentences)} sentences across {len(sections_seen)} sections, "
        f"{len(abbr_map)} abbreviations, {len(warnings)} initial warnings."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
