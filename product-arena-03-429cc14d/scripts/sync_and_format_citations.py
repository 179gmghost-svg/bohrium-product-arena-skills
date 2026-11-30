#!/usr/bin/env python3
"""
Bidirectional citation renumbering, cross-reference sync, and multi-style formatter.

Supports:
  - Manuscript formats: Markdown (.md), Plain Text (.txt), LaTeX (.tex)
  - Citation modes: numeric (with range compression [1-3], [1,4]), author-year, latex
  - Bibliography styles: GB/T 7714-2015 (gbt7714), APA 7th (apa7), IEEE (ieee), BibTeX (bibtex)
  - Synchronizes body text, figure/table captions, and appendices while skipping/replacing
    the trailing References / 参考文献 section cleanly.

Zero external dependencies (Python 3 standard library only).
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


REF_HEADING_RE = re.compile(
    r"^\s*(?:#{1,6}\s*|\\section\*?\{)?(?:References|Bibliography|Works Cited|参考文献)(?:\})?\s*$",
    re.IGNORECASE,
)
CAPTION_LINE_RE = re.compile(
    r"^\s*(?:\*{0,2}|\\caption\{)?(?:Fig(?:ure)?\.?|Table|图|表)\s*[A-Za-z0-9.\-]+",
    re.IGNORECASE,
)
APPENDIX_HEADING_RE = re.compile(
    r"^\s*(?:#{1,6}\s*|\\section\*?\{)?(?:Appendix|附录)\b",
    re.IGNORECASE,
)

LATEX_CITE_RE = re.compile(r"\\(cite[pt]?)\{([^}]+)\}")
BRACKET_CITE_RE = re.compile(
    r"(?:<sup>)?(?:\^)?([\[［])(\s*(?:(?:@[A-Za-z0-9_:\-\.]+|ref_\d+|\d+(?:\s*[-–—]\s*\d+)?)(?:\s*[,，;；]\s*(?:@[A-Za-z0-9_:\-\.]+|ref_\d+|\d+(?:\s*[-–—]\s*\d+)?))*)\s*)([\]］])(?:\^)?(?:</sup>)?(?!\s*[\(\[])"
)


def compress_numeric_list(nums: List[int], min_run: int = 3) -> str:
    if not nums:
        return ""
    unique_sorted = sorted(set(nums))
    parts: List[str] = []
    start = prev = unique_sorted[0]
    for n in unique_sorted[1:]:
        if n == prev + 1:
            prev = n
        else:
            parts.append(_format_run(start, prev, min_run))
            start = prev = n
    parts.append(_format_run(start, prev, min_run))
    return ",".join(parts)


def _format_run(start: int, end: int, min_run: int) -> str:
    length = end - start + 1
    if length >= min_run:
        return f"{start}-{end}"
    if length == 2:
        return f"{start},{end}"
    return str(start)


def expand_bracket_tokens(inner: str) -> List[str]:
    tokens: List[str] = []
    for part in re.split(r"[,，;；]+", inner.strip()):
        p = part.strip()
        if not p:
            continue
        m_range = re.match(r"^(\d+)\s*[-–—]\s*(\d+)$", p)
        if m_range:
            a, b = int(m_range.group(1)), int(m_range.group(2))
            if a <= b and (b - a) <= 50:
                tokens.extend(str(x) for x in range(a, b + 1))
            else:
                tokens.append(p)
        else:
            tokens.append(p.lstrip("@"))
    return tokens


# ---------------------------------------------------------------------------
# Author & Bibliography Style Formatters
# ---------------------------------------------------------------------------

def _initials(given: str, spaced: bool = False, dotted: bool = False) -> str:
    if not given:
        return ""
    tokens = [t for t in re.split(r"[\s.\-]+", given.strip()) if t]
    parts = [f"{t[0].upper()}." if dotted else t[0].upper() for t in tokens]
    return (" " if spaced else "").join(parts)


def format_gbt7714_authors(authors: List[Dict[str, Any]], lang: str) -> str:
    if not authors:
        return "[佚名]" if lang == "zh" else "[Anon.]"
    formatted: List[str] = []
    for a in authors[:3]:
        if a.get("is_cjk"):
            formatted.append(a.get("family") or a.get("raw", ""))
        else:
            fam = (a.get("family") or a.get("raw", "")).upper()
            ini = _initials(a.get("given", ""), spaced=True, dotted=False)
            formatted.append(f"{fam} {ini}".strip())
    joined = ", ".join(formatted)
    if len(authors) > 3:
        joined += ", 等" if lang == "zh" else ", et al"
    return joined


def gbt7714_type_code(rec: Dict[str, Any]) -> str:
    et = rec.get("entry_type", "other")
    has_online = bool(rec.get("url") and not rec.get("pages") and et in ("preprint", "web"))
    code_map = {
        "journal": "J",
        "conference": "C",
        "book": "M",
        "thesis": "D",
        "report": "R",
        "preprint": "EB/OL",
        "web": "EB/OL",
        "other": "Z",
    }
    code = code_map.get(et, "Z")
    if has_online and code == "J":
        return "J/OL"
    return code


def format_gbt7714(rec: Dict[str, Any], index: int) -> str:
    lang = rec.get("language", "en")
    authors = format_gbt7714_authors(rec.get("authors", []), lang)
    title = rec.get("title", "[无题名]" if lang == "zh" else "[Untitled]")
    tcode = gbt7714_type_code(rec)
    venue = rec.get("venue", "")
    year = rec.get("year", "n.d.")
    vol = rec.get("volume", "")
    issue = rec.get("issue", "")
    pages = rec.get("pages", "")
    doi = rec.get("doi", "")
    url = rec.get("url", "")
    publisher = rec.get("publisher", "")
    place = rec.get("place", "")

    head = f"[{index}] {authors}. {title}[{tcode}]."
    if rec.get("entry_type") == "journal":
        tail_parts = []
        if venue:
            tail_parts.append(venue)
        if year:
            tail_parts.append(year)
        vip = ""
        if vol and issue:
            vip = f"{vol}({issue})"
        elif vol:
            vip = vol
        elif issue:
            vip = f"({issue})"
        if pages:
            vip = f"{vip}: {pages}" if vip else pages
        if vip:
            tail_parts.append(vip)
        body = ", ".join(tail_parts) + "." if tail_parts else ""
    elif rec.get("entry_type") == "conference":
        pub = f"{place}: {publisher}, " if (place and publisher) else (f"{publisher}, " if publisher else "")
        pg = f": {pages}" if pages else ""
        body = f"//{venue}. {pub}{year}{pg}." if venue else f"{pub}{year}{pg}."
    elif rec.get("entry_type") == "book":
        pub = f"{place}: {publisher}" if (place and publisher) else (publisher or place)
        pg = f": {pages}" if pages else ""
        body = f"{pub}, {year}{pg}." if pub else f"{year}{pg}."
    elif rec.get("entry_type") in ("preprint", "web"):
        ax = f"arXiv:{rec['arxiv_id']}" if rec.get("arxiv_id") else ""
        src = venue or ax
        access = f"[{rec['access_date']}]" if rec.get("access_date") else ""
        loc = url or (f"https://arxiv.org/abs/{rec['arxiv_id']}" if rec.get("arxiv_id") else "")
        parts = [p for p in (src, f"{year}{access}" if year else access) if p]
        body = ", ".join(parts) + "." if parts else ""
        if loc:
            body = f"{body} {loc}.".strip()
    else:
        parts = [p for p in (venue, year, pages) if p]
        body = ", ".join(parts) + "." if parts else ""

    if doi:
        body = f"{body} DOI:{doi}.".strip()
    return f"{head} {body}".strip()


def format_apa7_authors(authors: List[Dict[str, Any]]) -> str:
    if not authors:
        return "Anonymous."
    formatted: List[str] = []
    for a in authors:
        if a.get("is_cjk"):
            formatted.append(a.get("family") or a.get("raw", ""))
        else:
            fam = a.get("family") or a.get("raw", "")
            ini = _initials(a.get("given", ""), spaced=True, dotted=True)
            formatted.append(f"{fam}, {ini}" if ini else fam)
    if len(formatted) == 1:
        res = formatted[0]
    elif len(formatted) <= 20:
        res = ", ".join(formatted[:-1]) + ", & " + formatted[-1]
    else:
        res = ", ".join(formatted[:19]) + ", . . . " + formatted[-1]
    return res if res.endswith(".") else f"{res}."


def format_apa7(rec: Dict[str, Any], year_suffix: str = "") -> str:
    authors = format_apa7_authors(rec.get("authors", []))
    year = f"{rec.get('year') or 'n.d.'}{year_suffix}"
    title = rec.get("title", "[Untitled]")
    venue = rec.get("venue", "")
    vol = rec.get("volume", "")
    issue = rec.get("issue", "")
    pages = rec.get("pages", "")
    doi = rec.get("doi", "")
    url = rec.get("url", "")
    publisher = rec.get("publisher", "")

    parts = [f"{authors} ({year}). {title}."]
    et = rec.get("entry_type", "other")
    if et == "journal":
        v_str = f"*{venue}*" if venue else ""
        if vol:
            v_str += f", *{vol}*"
            if issue:
                v_str += f"({issue})"
        if pages:
            v_str += f", {pages}"
        if v_str:
            parts.append(v_str + ".")
    elif et == "conference":
        if venue:
            pg = f" (pp. {pages})" if pages else ""
            parts.append(f"In *{venue}*{pg}.")
        if publisher:
            parts.append(f"{publisher}.")
    elif et == "book":
        if publisher:
            parts.append(f"{publisher}.")
    elif et == "preprint":
        ax = f"arXiv:{rec['arxiv_id']}" if rec.get("arxiv_id") else venue or "Preprint"
        parts.append(f"*{ax}*.")
    else:
        if venue:
            parts.append(f"*{venue}*.")

    if doi:
        parts.append(f"https://doi.org/{doi}")
    elif url:
        parts.append(url)
    elif rec.get("arxiv_id"):
        parts.append(f"https://arxiv.org/abs/{rec['arxiv_id']}")
    return " ".join(parts).strip()


def format_ieee_authors(authors: List[Dict[str, Any]]) -> str:
    if not authors:
        return "Anonymous"
    formatted: List[str] = []
    for a in authors:
        if a.get("is_cjk"):
            formatted.append(a.get("family") or a.get("raw", ""))
        else:
            fam = a.get("family") or a.get("raw", "")
            ini = _initials(a.get("given", ""), spaced=True, dotted=True)
            formatted.append(f"{ini} {fam}".strip())
    if len(formatted) > 6:
        return f"{formatted[0]} et al."
    if len(formatted) == 1:
        return formatted[0]
    if len(formatted) == 2:
        return f"{formatted[0]} and {formatted[1]}"
    return ", ".join(formatted[:-1]) + ", and " + formatted[-1]


def format_ieee(rec: Dict[str, Any], index: int) -> str:
    authors = format_ieee_authors(rec.get("authors", []))
    title = rec.get("title", "[Untitled]")
    venue = rec.get("venue", "")
    vol = rec.get("volume", "")
    issue = rec.get("issue", "")
    pages = rec.get("pages", "")
    year = rec.get("year", "n.d.")
    doi = rec.get("doi", "")

    pieces = [f"[{index}] {authors}, \"{title},\""]
    if venue:
        prefix = "in " if rec.get("entry_type") == "conference" else ""
        pieces.append(f"{prefix}*{venue}*,")
    if vol:
        pieces.append(f"vol. {vol},")
    if issue:
        pieces.append(f"no. {issue},")
    if pages:
        pieces.append(f"pp. {pages},")
    pieces.append(f"{year}.")
    if doi:
        pieces.append(f"doi: {doi}.")
    return " ".join(pieces).strip()


def format_bibtex(rec: Dict[str, Any]) -> str:
    type_map = {
        "journal": "article",
        "conference": "inproceedings",
        "book": "book",
        "thesis": "phdthesis",
        "report": "techreport",
        "preprint": "misc",
        "web": "misc",
        "other": "misc",
    }
    btype = type_map.get(rec.get("entry_type", "other"), "misc")
    key = rec.get("canonical_key") or rec.get("id", "ref")
    authors = " and ".join(
        a.get("raw") or (f"{a.get('family')}, {a.get('given')}" if a.get("given") else a.get("family", ""))
        for a in rec.get("authors", [])
    )
    lines = [f"@{btype}{{{key},"]
    if authors:
        lines.append(f"  author = {{{authors}}},")
    if rec.get("title"):
        lines.append(f"  title = {{{{{rec['title']}}}}},")
    if rec.get("venue"):
        vfield = "booktitle" if btype == "inproceedings" else "journal"
        lines.append(f"  {vfield} = {{{rec['venue']}}},")
    if rec.get("year"):
        lines.append(f"  year = {{{rec['year']}}},")
    if rec.get("volume"):
        lines.append(f"  volume = {{{rec['volume']}}},")
    if rec.get("issue"):
        lines.append(f"  number = {{{rec['issue']}}},")
    if rec.get("pages"):
        lines.append(f"  pages = {{{rec['pages'].replace('-', '--')}}},")
    if rec.get("publisher"):
        lines.append(f"  publisher = {{{rec['publisher']}}},")
    if rec.get("doi"):
        lines.append(f"  doi = {{{rec['doi']}}},")
    if rec.get("arxiv_id"):
        lines.append(f"  eprint = {{{rec['arxiv_id']}}},")
        lines.append("  archivePrefix = {arXiv},")
    if rec.get("url"):
        lines.append(f"  url = {{{rec['url']}}},")
    lines.append("}")
    return "\n".join(lines)


def format_inline_author_year(rec: Dict[str, Any], year_suffix: str = "") -> str:
    authors = rec.get("authors", [])
    year = f"{rec.get('year') or 'n.d.'}{year_suffix}"
    if not authors:
        return f"Anonymous, {year}"
    if len(authors) == 1:
        lead = authors[0].get("family") or authors[0].get("raw", "")
    elif len(authors) == 2:
        a1 = authors[0].get("family") or authors[0].get("raw", "")
        a2 = authors[1].get("family") or authors[1].get("raw", "")
        sep = "和" if rec.get("language") == "zh" else " & "
        lead = f"{a1}{sep}{a2}"
    else:
        a1 = authors[0].get("family") or authors[0].get("raw", "")
        lead = f"{a1}等" if rec.get("language") == "zh" else f"{a1} et al."
    return f"{lead}, {year}"


def _apa_sort_key(rec: Dict[str, Any]) -> Tuple[str, str, str]:
    lead = (rec["authors"][0].get("family", "") if rec.get("authors") else "zzz").lower()
    yr = rec.get("year") or "9999"
    title = (rec.get("title") or "").lower()
    return (lead, yr, title)


def compute_author_year_suffixes(refs: List[Dict[str, Any]]) -> Dict[str, str]:
    """Assign APA 7th a/b suffixes only when the actual in-text (author, year) key collides, in alphabetical bibliography order."""
    sorted_refs = sorted(refs, key=_apa_sort_key)
    groups: Dict[str, List[str]] = {}
    for rec in sorted_refs:
        base_inline = format_inline_author_year(rec, "").lower()
        groups.setdefault(base_inline, []).append(rec["id"])
    suffixes: Dict[str, str] = {}
    for _, ids in groups.items():
        if len(ids) > 1:
            for i, cid in enumerate(ids):
                suffixes[cid] = chr(ord("a") + i)
        else:
            suffixes[ids[0]] = ""
    return suffixes


# ---------------------------------------------------------------------------
# Manuscript Scanning, Sync & Output Generation
# ---------------------------------------------------------------------------

def split_manuscript_and_refs(text: str) -> Tuple[str, Optional[str], Optional[str]]:
    lines = text.splitlines(keepends=True)
    for idx, line in enumerate(lines):
        if REF_HEADING_RE.match(line.strip()):
            return "".join(lines[:idx]), line, "".join(lines[idx + 1 :])
    return text, None, None


def sync_and_format(
    manuscript_text: str,
    refs_payload: Dict[str, Any],
    style: str,
    citation_mode: str,
    compress_ranges: bool = True,
    superscript: bool = False,
    embed_bibliography: bool = True,
) -> Tuple[str, str, Dict[str, Any]]:
    refs_list: List[Dict[str, Any]] = refs_payload.get("references", [])
    refs_by_id: Dict[str, Dict[str, Any]] = {r["id"]: r for r in refs_list}
    alias_map: Dict[str, str] = refs_payload.get("key_alias_map", {})

    body_text, ref_heading, _ = split_manuscript_and_refs(manuscript_text)

    first_appearance_order: List[str] = []
    orphan_citations: List[Dict[str, Any]] = []
    occurrences: List[Dict[str, Any]] = []

    lines = body_text.splitlines(keepends=True)
    in_appendix = False
    year_suffixes = compute_author_year_suffixes(refs_list)

    def resolve_token(tok: str) -> Optional[str]:
        if tok in alias_map:
            return alias_map[tok]
        if tok in refs_by_id:
            return tok
        return None

    def register_cid(cid: str) -> int:
        if cid not in first_appearance_order:
            first_appearance_order.append(cid)
        return first_appearance_order.index(cid) + 1

    updated_lines: List[str] = []
    for line_no, line in enumerate(lines, start=1):
        if APPENDIX_HEADING_RE.match(line.strip()):
            in_appendix = True
        loc_type = "appendix" if in_appendix else ("caption" if CAPTION_LINE_RE.match(line) else "body")

        def _replace_latex(m: re.Match) -> str:
            cmd = m.group(1)
            raw_keys = [k.strip() for k in m.group(2).split(",") if k.strip()]
            resolved_cids: List[str] = []
            unresolved: List[str] = []
            for rk in raw_keys:
                cid = resolve_token(rk)
                if cid:
                    if cid not in resolved_cids:
                        resolved_cids.append(cid)
                        register_cid(cid)
                else:
                    unresolved.append(rk)
                    orphan_citations.append(
                        {"line": line_no, "location": loc_type, "raw_token": rk, "context": line.strip()[:120]}
                    )
            if citation_mode == "latex":
                new_keys = [refs_by_id[c]["canonical_key"] for c in resolved_cids] + unresolved
                replacement = f"\\{cmd}{{{','.join(new_keys)}}}"
            elif citation_mode == "numeric":
                nums = [first_appearance_order.index(c) + 1 for c in resolved_cids]
                num_str = compress_numeric_list(nums) if compress_ranges else ",".join(str(x) for x in sorted(nums))
                if unresolved:
                    num_str = ",".join(p for p in (num_str, ",".join(f"?{u}" for u in unresolved)) if p)
                replacement = f"<sup>[{num_str}]</sup>" if superscript else f"[{num_str}]"
            else:
                ay_parts = [format_inline_author_year(refs_by_id[c], year_suffixes.get(c, "")) for c in resolved_cids]
                if unresolved:
                    ay_parts.extend(f"?{u}" for u in unresolved)
                replacement = f"({'; '.join(ay_parts)})"

            occurrences.append(
                {
                    "line": line_no,
                    "location": loc_type,
                    "original": m.group(0),
                    "updated": replacement,
                    "resolved_ids": resolved_cids,
                    "unresolved_tokens": unresolved,
                }
            )
            return replacement

        def _replace_bracket(m: re.Match) -> str:
            inner = m.group(2)
            raw_tokens = expand_bracket_tokens(inner)
            resolved_cids: List[str] = []
            unresolved: List[str] = []
            for rt in raw_tokens:
                cid = resolve_token(rt)
                if cid:
                    if cid not in resolved_cids:
                        resolved_cids.append(cid)
                        register_cid(cid)
                else:
                    unresolved.append(rt)
                    orphan_citations.append(
                        {"line": line_no, "location": loc_type, "raw_token": rt, "context": line.strip()[:120]}
                    )

            if citation_mode == "numeric":
                nums = [first_appearance_order.index(c) + 1 for c in resolved_cids]
                num_str = compress_numeric_list(nums) if compress_ranges else ",".join(str(x) for x in sorted(nums))
                if unresolved:
                    num_str = ",".join(p for p in (num_str, ",".join(f"?{u}" for u in unresolved)) if p)
                replacement = f"<sup>[{num_str}]</sup>" if superscript else f"[{num_str}]"
            elif citation_mode == "author-year":
                ay_parts = [format_inline_author_year(refs_by_id[c], year_suffixes.get(c, "")) for c in resolved_cids]
                if unresolved:
                    ay_parts.extend(f"?{u}" for u in unresolved)
                replacement = f"({'; '.join(ay_parts)})"
            else:
                new_keys = [refs_by_id[c]["canonical_key"] for c in resolved_cids] + unresolved
                replacement = f"\\cite{{{','.join(new_keys)}}}"

            occurrences.append(
                {
                    "line": line_no,
                    "location": loc_type,
                    "original": m.group(0),
                    "updated": replacement,
                    "resolved_ids": resolved_cids,
                    "unresolved_tokens": unresolved,
                }
            )
            return replacement

        new_line = LATEX_CITE_RE.sub(_replace_latex, line)
        new_line = BRACKET_CITE_RE.sub(_replace_bracket, new_line)
        updated_lines.append(new_line)

    updated_body = "".join(updated_lines).rstrip() + "\n"

    cited_set = set(first_appearance_order)
    uncited_refs = [
        {"id": r["id"], "canonical_key": r.get("canonical_key", ""), "title": r.get("title", "")}
        for r in refs_list
        if r["id"] not in cited_set
    ]

    if style == "apa7":
        ordered_cids = sorted(first_appearance_order, key=lambda cid: _apa_sort_key(refs_by_id[cid]))
    else:
        ordered_cids = list(first_appearance_order)

    bib_lines: List[str] = []
    number_map: Dict[str, int] = {}
    for idx, cid in enumerate(ordered_cids, start=1):
        rec = refs_by_id[cid]
        number_map[cid] = idx
        if style == "gbt7714":
            bib_lines.append(format_gbt7714(rec, idx))
        elif style == "apa7":
            bib_lines.append(format_apa7(rec, year_suffixes.get(cid, "")))
        elif style == "ieee":
            bib_lines.append(format_ieee(rec, idx))
        elif style == "bibtex":
            bib_lines.append(format_bibtex(rec))
        else:
            raise ValueError(f"Unsupported style: {style}")

    sep = "\n\n" if style == "bibtex" else "\n"
    bib_text = sep.join(bib_lines) + ("\n" if bib_lines else "")

    if embed_bibliography and style != "bibtex":
        heading = ref_heading.strip() if ref_heading else ("## 参考文献" if style == "gbt7714" else "## References")
        final_manuscript = f"{updated_body}\n{heading}\n\n{bib_text}"
    else:
        final_manuscript = updated_body

    report = {
        "style": style,
        "citation_mode": citation_mode,
        "compress_ranges": compress_ranges,
        "summary": {
            "total_citation_occurrences": len(occurrences),
            "unique_cited_references": len(ordered_cids),
            "orphan_citation_count": len(orphan_citations),
            "uncited_library_count": len(uncited_refs),
            "locations_breakdown": {
                "body": sum(1 for o in occurrences if o["location"] == "body"),
                "caption": sum(1 for o in occurrences if o["location"] == "caption"),
                "appendix": sum(1 for o in occurrences if o["location"] == "appendix"),
            },
        },
        "renumber_map": [
            {
                "new_number": number_map[cid],
                "id": cid,
                "canonical_key": refs_by_id[cid].get("canonical_key", ""),
                "old_keys": refs_by_id[cid].get("cite_keys", []),
                "title": refs_by_id[cid].get("title", ""),
            }
            for cid in ordered_cids
        ],
        "occurrences": occurrences,
        "orphan_citations": orphan_citations,
        "uncited_references": uncited_refs,
    }
    return final_manuscript, bib_text, report


def main() -> int:
    parser = argparse.ArgumentParser(description="Synchronize in-text citations and format bibliography.")
    parser.add_argument("--manuscript", required=True, help="Input manuscript (.md, .txt, .tex).")
    parser.add_argument("--refs", required=True, help="Path to deduped_refs.json.")
    parser.add_argument("--style", required=True, choices=["gbt7714", "apa7", "ieee", "bibtex"], help="Target bibliography style.")
    parser.add_argument("--citation-mode", choices=["numeric", "author-year", "latex"], default=None, help="In-text citation style (auto-selected from --style if omitted).")
    parser.add_argument("--out-manuscript", required=True, help="Output path for updated manuscript.")
    parser.add_argument("--out-bibliography", required=True, help="Output path for standalone bibliography.")
    parser.add_argument("--out-report", required=True, help="Output path for sync_report.json.")
    parser.add_argument("--no-compress-ranges", action="store_true", help="Disable numeric range compression like [1-3].")
    parser.add_argument("--superscript", action="store_true", help="Format numeric citations as HTML superscript <sup>[1]</sup>.")
    parser.add_argument("--no-embed-bib", action="store_true", help="Do not embed/replace the bibliography section in the output manuscript.")
    args = parser.parse_args()

    mode = args.citation_mode
    if not mode:
        mode = {"gbt7714": "numeric", "ieee": "numeric", "apa7": "author-year", "bibtex": "latex"}[args.style]

    manuscript_text = Path(args.manuscript).read_text(encoding="utf-8-sig")
    refs_payload = json.loads(Path(args.refs).read_text(encoding="utf-8"))

    updated_ms, bib_text, report = sync_and_format(
        manuscript_text=manuscript_text,
        refs_payload=refs_payload,
        style=args.style,
        citation_mode=mode,
        compress_ranges=not args.no_compress_ranges,
        superscript=args.superscript,
        embed_bibliography=not args.no_embed_bib,
    )

    for out_path in (args.out_manuscript, args.out_bibliography, args.out_report):
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)

    Path(args.out_manuscript).write_text(updated_ms, encoding="utf-8")
    Path(args.out_bibliography).write_text(bib_text, encoding="utf-8")
    Path(args.out_report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    s = report["summary"]
    print(
        f"[sync_and_format_citations] Style={args.style} Mode={mode}: "
        f"{s['total_citation_occurrences']} occurrences -> {s['unique_cited_references']} cited refs "
        f"(orphans={s['orphan_citation_count']}, uncited={s['uncited_library_count']})."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
