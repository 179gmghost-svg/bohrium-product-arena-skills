#!/usr/bin/env python3
"""
Multi-format reference library parser and explainable deduplication engine.

Supports:
  - BibTeX (.bib)
  - RIS (.ris)
  - CSL-JSON (.json)
  - CNKI RefWorks/NoteExpress tagged exports & plain-text numbered references (.txt, .cnki, .enw)

Zero external dependencies (Python 3 standard library only).
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


CJK_RE = re.compile(r"[\u4e00-\u9fff]")
DOI_RE = re.compile(r"10\.\d{4,9}/[-._;()/:A-Za-z0-9]+", re.IGNORECASE)
DOI_STRICT_RE = re.compile(r"^10\.\d{4,9}/[-._;()/:A-Za-z0-9]+$")
ARXIV_RE = re.compile(r"(?:arxiv[:\s/]+)(\d{4}\.\d{4,5}(?:v\d+)?)", re.IGNORECASE)
YEAR_RE = re.compile(r"\b(18\d{2}|19\d{2}|20\d{2})\b")

PREPRINT_HINTS = (
    "arxiv",
    "biorxiv",
    "medrxiv",
    "chemrxiv",
    "ssrn",
    "preprint",
    "research square",
    "osf preprints",
    "10.48550/arxiv",
    "10.1101/",
    "10.26434/chemrxiv",
)


def contains_cjk(text: str) -> bool:
    return bool(text and CJK_RE.search(text))


def clean_latex(text: str) -> str:
    if not text:
        return ""
    s = text.strip()
    s = s.replace("\\&", "&").replace("\\%", "%").replace("\\_", "_")
    s = s.replace("---", "—").replace("--", "-")
    s = re.sub(r"[{}]", "", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def normalize_doi(raw: str) -> str:
    if not raw:
        return ""
    s = raw.strip()
    s = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^doi\s*[:：]\s*", "", s, flags=re.IGNORECASE)
    m = DOI_RE.search(s)
    if m:
        doi = m.group(0).rstrip(".,;)]}")
        return doi.lower()
    return s.rstrip(".,;)]}").lower()


def is_valid_doi(doi: str) -> bool:
    return bool(doi and DOI_STRICT_RE.match(doi))


def extract_arxiv_id(record: Dict[str, Any]) -> str:
    candidates = [
        record.get("arxiv_id", ""),
        record.get("doi", ""),
        record.get("url", ""),
        record.get("venue", ""),
        record.get("raw_eprint", ""),
    ]
    for cand in candidates:
        if not cand:
            continue
        m = ARXIV_RE.search(str(cand))
        if m:
            return re.sub(r"v\d+$", "", m.group(1).lower())
        m2 = re.search(r"10\.48550/arxiv\.(\d{4}\.\d{4,5})", str(cand), re.IGNORECASE)
        if m2:
            return m2.group(1).lower()
    return ""


def detect_preprint(record: Dict[str, Any]) -> bool:
    if record.get("entry_type") == "preprint":
        return True
    if record.get("arxiv_id"):
        return True
    blob = " ".join(
        str(record.get(k, "") or "")
        for k in ("venue", "doi", "url", "publisher", "raw_type")
    ).lower()
    return any(h in blob for h in PREPRINT_HINTS)


def normalize_title(title: str) -> str:
    if not title:
        return ""
    s = clean_latex(title)
    s = unicodedata.normalize("NFKC", s).lower()
    s = re.sub(r"[^\w\u4e00-\u9fff]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def parse_single_author(raw: str) -> Dict[str, Any]:
    s = clean_latex(raw).strip().rstrip(".,;")
    if not s:
        return {"family": "", "given": "", "raw": "", "is_cjk": False}
    is_cjk = contains_cjk(s)
    if is_cjk:
        clean_name = re.sub(r"\s+", "", s)
        return {
            "family": clean_name,
            "given": "",
            "raw": clean_name,
            "is_cjk": True,
        }
    if "," in s:
        parts = [p.strip() for p in s.split(",", 1)]
        family = parts[0]
        given = parts[1] if len(parts) > 1 else ""
    else:
        tokens = s.split()
        if len(tokens) == 1:
            family = tokens[0]
            given = ""
        else:
            family = tokens[-1]
            given = " ".join(tokens[:-1])
    return {"family": family, "given": given, "raw": s, "is_cjk": False}


def normalize_family_name(author: Dict[str, Any]) -> str:
    fam = author.get("family", "") or author.get("raw", "")
    fam = unicodedata.normalize("NFKC", fam).lower()
    fam = re.sub(r"[^\w\u4e00-\u9fff]+", "", fam)
    return fam


def normalize_entry_type(raw_type: str, venue: str = "", doi: str = "", url: str = "") -> str:
    t = (raw_type or "").strip().lower()
    mapping = {
        "article": "journal",
        "article-journal": "journal",
        "jour": "journal",
        "j": "journal",
        "journal": "journal",
        "journal article": "journal",
        "inproceedings": "conference",
        "conference": "conference",
        "paper-conference": "conference",
        "conf": "conference",
        "cpaper": "conference",
        "c": "conference",
        "proceedings": "conference",
        "book": "book",
        "inbook": "book",
        "incollection": "book",
        "chapter": "book",
        "m": "book",
        "phdthesis": "thesis",
        "mastersthesis": "thesis",
        "thesis": "thesis",
        "thes": "thesis",
        "d": "thesis",
        "techreport": "report",
        "report": "report",
        "rprt": "report",
        "r": "report",
        "preprint": "preprint",
        "article-preprint": "preprint",
        "online": "web",
        "webpage": "web",
        "elec": "web",
        "eb/ol": "web",
        "misc": "other",
    }
    etype = mapping.get(t, "other")
    blob = f"{venue} {doi} {url}".lower()
    if any(h in blob for h in PREPRINT_HINTS) and etype in ("other", "web", "journal", "preprint"):
        if etype in ("other", "web", "preprint") or any(
            h in (venue or "").lower() for h in ("arxiv", "biorxiv", "medrxiv", "chemrxiv", "preprint", "ssrn")
        ) or "10.48550/arxiv" in (doi or "").lower():
            return "preprint"
    return etype


def normalize_pages(pages: str) -> str:
    if not pages:
        return ""
    s = clean_latex(str(pages)).strip()
    s = re.sub(r"\s*[–—−-]+\s*", "-", s)
    return s


def compute_missing_fields(rec: Dict[str, Any]) -> List[str]:
    missing: List[str] = []
    if not rec.get("authors"):
        missing.append("authors")
    if not rec.get("title"):
        missing.append("title")
    if not rec.get("year"):
        missing.append("year")
    etype = rec.get("entry_type", "other")
    valid_doi = is_valid_doi(rec.get("doi", ""))
    if etype == "journal":
        if not rec.get("venue"):
            missing.append("venue")
        if not rec.get("volume") and not valid_doi:
            missing.append("volume")
        if not rec.get("pages") and not valid_doi:
            missing.append("pages")
    elif etype == "conference":
        if not rec.get("venue"):
            missing.append("venue")
    elif etype == "book":
        if not rec.get("publisher"):
            missing.append("publisher")
    elif etype == "preprint":
        if not (rec.get("arxiv_id") or valid_doi or rec.get("url")):
            missing.append("identifier(arxiv_id/doi/url)")
    elif etype == "web":
        if not rec.get("url") and not valid_doi:
            missing.append("url")
    return missing


def finalize_record(raw_rec: Dict[str, Any], source_file: str) -> Dict[str, Any]:
    title = clean_latex(str(raw_rec.get("title", "") or ""))
    venue = clean_latex(str(raw_rec.get("venue", "") or ""))
    doi = normalize_doi(str(raw_rec.get("doi", "") or ""))
    url = str(raw_rec.get("url", "") or "").strip()
    year_str = str(raw_rec.get("year", "") or "").strip()
    m_year = YEAR_RE.search(year_str)
    year = m_year.group(1) if m_year else ""

    authors = raw_rec.get("authors", [])
    if isinstance(authors, str):
        authors = [parse_single_author(a) for a in re.split(r"\s+and\s+|[;；]", authors) if a.strip()]
    else:
        norm_authors = []
        for a in authors:
            if isinstance(a, dict):
                fam = clean_latex(str(a.get("family", "") or ""))
                giv = clean_latex(str(a.get("given", "") or ""))
                raw_a = clean_latex(str(a.get("raw", "") or a.get("literal", "") or ""))
                if not fam and raw_a:
                    norm_authors.append(parse_single_author(raw_a))
                else:
                    is_cjk = contains_cjk(fam + giv + raw_a)
                    norm_authors.append(
                        {
                            "family": fam,
                            "given": giv,
                            "raw": raw_a or (f"{fam}, {giv}" if giv else fam),
                            "is_cjk": is_cjk,
                        }
                    )
            elif isinstance(a, str) and a.strip():
                norm_authors.append(parse_single_author(a))
        authors = [a for a in norm_authors if a.get("family") or a.get("raw")]

    etype = normalize_entry_type(
        str(raw_rec.get("raw_type", "") or raw_rec.get("entry_type", "")),
        venue=venue,
        doi=doi,
        url=url,
    )
    lang = "zh" if (contains_cjk(title) or contains_cjk(venue) or any(a.get("is_cjk") for a in authors)) else "en"

    rec: Dict[str, Any] = {
        "cite_keys": [k for k in raw_rec.get("cite_keys", []) if k],
        "original_indices": [i for i in raw_rec.get("original_indices", []) if i is not None],
        "source_files": [source_file],
        "entry_type": etype,
        "raw_type": str(raw_rec.get("raw_type", "") or ""),
        "title": title,
        "authors": authors,
        "year": year,
        "venue": venue,
        "volume": clean_latex(str(raw_rec.get("volume", "") or "")),
        "issue": clean_latex(str(raw_rec.get("issue", "") or "")),
        "pages": normalize_pages(str(raw_rec.get("pages", "") or "")),
        "publisher": clean_latex(str(raw_rec.get("publisher", "") or "")),
        "place": clean_latex(str(raw_rec.get("place", "") or "")),
        "doi": doi,
        "arxiv_id": "",
        "url": url,
        "access_date": str(raw_rec.get("access_date", "") or "").strip(),
        "language": lang,
        "raw_eprint": str(raw_rec.get("raw_eprint", "") or ""),
        "warnings": list(raw_rec.get("warnings", [])),
    }
    rec["arxiv_id"] = extract_arxiv_id(rec)
    rec["is_preprint"] = detect_preprint(rec)
    if rec["is_preprint"] and rec["entry_type"] in ("other", "web"):
        rec["entry_type"] = "preprint"
    rec["missing_fields"] = compute_missing_fields(rec)
    rec.pop("raw_eprint", None)
    return rec


# ---------------------------------------------------------------------------
# Format Parsers
# ---------------------------------------------------------------------------

def parse_bibtex(text: str, source_file: str, warnings: List[str]) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    i = 0
    n = len(text)
    while i < n:
        at_idx = text.find("@", i)
        if at_idx == -1:
            break
        m_head = re.match(r"@([A-Za-z]+)\s*([{(])", text[at_idx:])
        if not m_head:
            i = at_idx + 1
            continue
        raw_type = m_head.group(1).lower()
        open_ch = m_head.group(2)
        close_ch = "}" if open_ch == "{" else ")"
        start_body = at_idx + m_head.end()

        depth = 1
        j = start_body
        in_quotes = False
        while j < n and depth > 0:
            ch = text[j]
            if ch == '"' and (j == 0 or text[j - 1] != "\\"):
                in_quotes = not in_quotes
            elif not in_quotes:
                if ch == open_ch:
                    depth += 1
                elif ch == close_ch:
                    depth -= 1
            j += 1
        if depth != 0:
            warnings.append(f"{source_file}: Unclosed BibTeX entry starting near offset {at_idx}")
            break
        body = text[start_body : j - 1].strip()
        i = j

        if raw_type in ("comment", "preamble", "string"):
            continue

        comma_idx = body.find(",")
        if comma_idx == -1:
            warnings.append(f"{source_file}: Malformed BibTeX entry without comma after key: {body[:40]}")
            continue
        cite_key = body[:comma_idx].strip()
        fields_str = body[comma_idx + 1 :]

        fields: Dict[str, str] = {}
        k = 0
        m_len = len(fields_str)
        while k < m_len:
            while k < m_len and fields_str[k] in " \t\r\n,":
                k += 1
            if k >= m_len:
                break
            m_key = re.match(r"([A-Za-z0-9_\-]+)\s*=\s*", fields_str[k:])
            if not m_key:
                nxt = fields_str.find("\n", k)
                k = nxt + 1 if nxt != -1 else m_len
                continue
            fname = m_key.group(1).lower()
            k += m_key.end()
            if k >= m_len:
                break
            if fields_str[k] == "{":
                b_depth = 1
                k += 1
                val_start = k
                while k < m_len and b_depth > 0:
                    if fields_str[k] == "{" and fields_str[k - 1] != "\\":
                        b_depth += 1
                    elif fields_str[k] == "}" and fields_str[k - 1] != "\\":
                        b_depth -= 1
                    k += 1
                val = fields_str[val_start : k - 1]
            elif fields_str[k] == '"':
                k += 1
                val_start = k
                while k < m_len and not (fields_str[k] == '"' and fields_str[k - 1] != "\\"):
                    k += 1
                val = fields_str[val_start:k]
                k += 1
            else:
                val_start = k
                while k < m_len and fields_str[k] not in ",\r\n":
                    k += 1
                val = fields_str[val_start:k].strip()
            fields[fname] = val.strip()

        author_raw = fields.get("author", "") or fields.get("editor", "")
        authors = [
            parse_single_author(a)
            for a in re.split(r"\s+and\s+", author_raw, flags=re.IGNORECASE)
            if a.strip()
        ]
        venue = (
            fields.get("journal", "")
            or fields.get("booktitle", "")
            or fields.get("school", "")
            or fields.get("institution", "")
            or fields.get("howpublished", "")
        )
        eprint = fields.get("eprint", "")
        if eprint and "arxiv" in fields.get("archiveprefix", "").lower():
            eprint = f"arXiv:{eprint}"

        rec = finalize_record(
            {
                "cite_keys": [cite_key] if cite_key else [],
                "raw_type": raw_type,
                "title": fields.get("title", ""),
                "authors": authors,
                "year": fields.get("year", "") or fields.get("date", ""),
                "venue": venue,
                "volume": fields.get("volume", ""),
                "issue": fields.get("number", "") or fields.get("issue", ""),
                "pages": fields.get("pages", ""),
                "publisher": fields.get("publisher", ""),
                "place": fields.get("address", "") or fields.get("location", ""),
                "doi": fields.get("doi", ""),
                "url": fields.get("url", ""),
                "access_date": fields.get("urldate", ""),
                "raw_eprint": eprint,
            },
            source_file,
        )
        records.append(rec)
    return records


def parse_ris(text: str, source_file: str, warnings: List[str]) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    current: Dict[str, Any] = {}
    authors: List[Dict[str, Any]] = []
    sp = ""
    ep = ""

    def flush():
        nonlocal current, authors, sp, ep
        if not current and not authors:
            return
        pages = current.get("pages", "")
        if not pages and sp:
            pages = f"{sp}-{ep}" if ep else sp
        current["pages"] = pages
        current["authors"] = authors
        records.append(finalize_record(current, source_file))
        current = {}
        authors = []
        sp = ""
        ep = ""

    for line in text.splitlines():
        line_s = line.strip()
        if not line_s:
            continue
        m = re.match(r"^([A-Z0-9]{2})\s*-\s*(.*)$", line_s)
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "TY":
            flush()
            current["raw_type"] = val
        elif tag == "ER":
            flush()
        elif tag == "ID":
            current.setdefault("cite_keys", []).append(val)
        elif tag in ("TI", "T1"):
            current["title"] = val
        elif tag in ("AU", "A1", "A2"):
            authors.append(parse_single_author(val))
        elif tag in ("PY", "Y1", "DA"):
            if not current.get("year"):
                current["year"] = val
        elif tag in ("JO", "JF", "T2", "JA"):
            if not current.get("venue") or tag in ("JF", "T2"):
                current["venue"] = val
        elif tag == "VL":
            current["volume"] = val
        elif tag == "IS":
            current["issue"] = val
        elif tag == "SP":
            sp = val
        elif tag == "EP":
            ep = val
        elif tag == "DO":
            current["doi"] = val
        elif tag == "UR":
            current["url"] = val
        elif tag == "PB":
            current["publisher"] = val
        elif tag == "CY":
            current["place"] = val
    flush()
    return records


def parse_csl_json(text: str, source_file: str, warnings: List[str]) -> List[Dict[str, Any]]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        warnings.append(f"{source_file}: Invalid JSON ({exc})")
        return []
    if isinstance(data, dict):
        items = data.get("references") or data.get("items") or [data]
    elif isinstance(data, list):
        items = data
    else:
        warnings.append(f"{source_file}: Unsupported JSON root type")
        return []

    records: List[Dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        year = ""
        issued = item.get("issued")
        if isinstance(issued, dict):
            dp = issued.get("date-parts")
            if isinstance(dp, list) and dp and isinstance(dp[0], list) and dp[0]:
                year = str(dp[0][0])
            elif issued.get("raw"):
                year = str(issued["raw"])
        elif item.get("year"):
            year = str(item["year"])

        cite_keys = []
        if item.get("id"):
            cite_keys.append(str(item["id"]))
        if item.get("citation-key"):
            cite_keys.append(str(item["citation-key"]))

        records.append(
            finalize_record(
                {
                    "cite_keys": cite_keys,
                    "raw_type": item.get("type", ""),
                    "title": item.get("title", ""),
                    "authors": item.get("author", []) or item.get("authors", []),
                    "year": year,
                    "venue": item.get("container-title", "") or item.get("venue", ""),
                    "volume": item.get("volume", ""),
                    "issue": item.get("issue", ""),
                    "pages": item.get("page", "") or item.get("pages", ""),
                    "publisher": item.get("publisher", ""),
                    "place": item.get("publisher-place", ""),
                    "doi": item.get("DOI", "") or item.get("doi", ""),
                    "url": item.get("URL", "") or item.get("url", ""),
                },
                source_file,
            )
        )
    return records


def parse_cnki_or_text(text: str, source_file: str, warnings: List[str]) -> List[Dict[str, Any]]:
    if re.search(r"^(?:RT|A1|T1|JF|YR)\s+", text, re.MULTILINE):
        return _parse_cnki_refworks(text, source_file)
    if re.search(r"^\{Reference Type\}:", text, re.MULTILINE):
        return _parse_noteexpress(text, source_file)

    records: List[Dict[str, Any]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        orig_idx: Optional[int] = None
        m_num = re.match(r"^(?:\[(\d+)\]|(\d+)\.)\s+(.*)$", line)
        if m_num:
            orig_idx = int(m_num.group(1) or m_num.group(2))
            body = m_num.group(3).strip()
        else:
            body = line

        doi_m = DOI_RE.search(body)
        doi = doi_m.group(0).rstrip(".,;)]}") if doi_m else ""
        url_m = re.search(r"https?://\S+", body)
        url = url_m.group(0).rstrip(".,;)]}") if url_m else ""

        m_gbt = re.match(
            r"^(?P<authors>[^.。]+?)[.。]\s*(?P<title>.+?)\[(?P<type>[A-Z/]+)\][.。]\s*(?P<rest>.*)$",
            body,
        )
        if m_gbt:
            auth_list = [
                parse_single_author(a)
                for a in re.split(r"[,，、;；]\s*", m_gbt.group("authors"))
                if a.strip() and a.strip().lower() not in ("等", "et al", "et al.")
            ]
            rest = m_gbt.group("rest")
            y_m = YEAR_RE.search(rest)
            year = y_m.group(1) if y_m else ""
            venue = rest.split(",")[0].split("，")[0].strip() if rest else ""
            vol, issue, pages = "", "", ""
            m_vip = re.search(r"(\d+)\s*\(([^)]+)\)\s*[:：]\s*([A-Za-z0-9\-–—]+)", rest)
            if m_vip:
                vol, issue, pages = m_vip.group(1), m_vip.group(2), m_vip.group(3)
            else:
                m_vp = re.search(r",\s*(\d+)\s*[:：]\s*([A-Za-z0-9\-–—]+)", rest)
                if m_vp:
                    vol, pages = m_vp.group(1), m_vp.group(2)
            records.append(
                finalize_record(
                    {
                        "cite_keys": [str(orig_idx)] if orig_idx is not None else [],
                        "original_indices": [orig_idx] if orig_idx is not None else [],
                        "raw_type": m_gbt.group("type"),
                        "title": m_gbt.group("title").strip(),
                        "authors": auth_list,
                        "year": year,
                        "venue": venue,
                        "volume": vol,
                        "issue": issue,
                        "pages": pages,
                        "doi": doi,
                        "url": url,
                    },
                    source_file,
                )
            )
            continue

        y_m = YEAR_RE.search(body)
        year = y_m.group(1) if y_m else ""
        parts = [p.strip() for p in re.split(r"[.。]\s+", body) if p.strip()]
        authors = [parse_single_author(a) for a in re.split(r"[,，;；&]|\band\b", parts[0]) if a.strip()] if parts else []
        title = parts[1] if len(parts) > 1 else body
        venue = parts[2] if len(parts) > 2 else ""
        records.append(
            finalize_record(
                {
                    "cite_keys": [str(orig_idx)] if orig_idx is not None else [],
                    "original_indices": [orig_idx] if orig_idx is not None else [],
                    "raw_type": "other",
                    "title": title,
                    "authors": authors,
                    "year": year,
                    "venue": venue,
                    "doi": doi,
                    "url": url,
                    "warnings": ["Parsed via plain-text heuristic; verify metadata fields."],
                },
                source_file,
            )
        )
    return records


def _parse_cnki_refworks(text: str, source_file: str) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    cur: Dict[str, Any] = {}
    authors: List[Dict[str, Any]] = []

    def flush():
        nonlocal cur, authors
        if not cur and not authors:
            return
        cur["authors"] = authors
        records.append(finalize_record(cur, source_file))
        cur = {}
        authors = []

    for line in text.splitlines():
        s = line.strip()
        if not s:
            flush()
            continue
        m = re.match(r"^([A-Z0-9]{2})\s+(.*)$", s)
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "RT":
            flush()
            cur["raw_type"] = val
        elif tag == "A1":
            for a in re.split(r"[;；]", val):
                if a.strip():
                    authors.append(parse_single_author(a))
        elif tag == "T1":
            cur["title"] = val
        elif tag in ("JF", "JO"):
            cur["venue"] = val
        elif tag == "YR":
            cur["year"] = val
        elif tag == "VO":
            cur["volume"] = val
        elif tag == "IS":
            cur["issue"] = val
        elif tag == "OP":
            cur["pages"] = val
        elif tag == "DO":
            cur["doi"] = val
        elif tag == "LK":
            cur["url"] = val
    flush()
    return records


def _parse_noteexpress(text: str, source_file: str) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    cur: Dict[str, Any] = {}
    authors: List[Dict[str, Any]] = []

    def flush():
        nonlocal cur, authors
        if not cur and not authors:
            return
        cur["authors"] = authors
        records.append(finalize_record(cur, source_file))
        cur = {}
        authors = []

    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        m = re.match(r"^\{([^}]+)\}:\s*(.*)$", s)
        if not m:
            continue
        key, val = m.group(1).strip().lower(), m.group(2).strip()
        if key == "reference type":
            flush()
            cur["raw_type"] = val
        elif key == "author":
            for a in re.split(r"[;；]", val):
                if a.strip():
                    authors.append(parse_single_author(a))
        elif key == "title":
            cur["title"] = val
        elif key in ("journal", "conference"):
            cur["venue"] = val
        elif key == "year":
            cur["year"] = val
        elif key == "volume":
            cur["volume"] = val
        elif key == "issue":
            cur["issue"] = val
        elif key == "pages":
            cur["pages"] = val
        elif key == "doi":
            cur["doi"] = val
        elif key == "url":
            cur["url"] = val
    flush()
    return records


def load_file(path: Path, warnings: List[str]) -> List[Dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = path.read_text(encoding="gb18030")
            warnings.append(f"{path.name}: Decoded with gb18030 fallback (not UTF-8).")
        except Exception as exc:
            warnings.append(f"{path.name}: Failed to read file ({exc}).")
            return []
    except Exception as exc:
        warnings.append(f"{path.name}: Failed to read file ({exc}).")
        return []

    ext = path.suffix.lower()
    if ext == ".bib":
        return parse_bibtex(text, path.name, warnings)
    if ext == ".ris":
        return parse_ris(text, path.name, warnings)
    if ext == ".json":
        return parse_csl_json(text, path.name, warnings)
    if re.search(r"@[A-Za-z]+\s*\{", text):
        return parse_bibtex(text, path.name, warnings)
    if re.search(r"^TY\s*-\s*", text, re.MULTILINE):
        return parse_ris(text, path.name, warnings)
    return parse_cnki_or_text(text, path.name, warnings)


# ---------------------------------------------------------------------------
# Explainable Deduplication Engine
# ---------------------------------------------------------------------------

def title_similarity(t1: str, t2: str) -> float:
    n1, n2 = normalize_title(t1), normalize_title(t2)
    if not n1 or not n2:
        return 0.0
    if n1 == n2:
        return 1.0
    return round(difflib.SequenceMatcher(None, n1, n2).ratio(), 4)


def author_overlap(a1: List[Dict[str, Any]], a2: List[Dict[str, Any]]) -> Tuple[bool, float]:
    if not a1 or not a2:
        return False, 0.0
    f1 = [normalize_family_name(a) for a in a1 if normalize_family_name(a)]
    f2 = [normalize_family_name(a) for a in a2 if normalize_family_name(a)]
    if not f1 or not f2:
        return False, 0.0
    first_match = f1[0] == f2[0]
    s1, s2 = set(f1), set(f2)
    jaccard = len(s1 & s2) / max(1, len(s1 | s2))
    return first_match, round(jaccard, 4)


def metadata_richness(rec: Dict[str, Any]) -> int:
    score = 0
    if not rec.get("is_preprint"):
        score += 10
    for k in ("venue", "volume", "issue", "pages", "year", "publisher", "url"):
        if rec.get(k):
            score += 2
    if is_valid_doi(rec.get("doi", "")):
        score += 3
    score += min(len(rec.get("authors", [])), 5)
    score -= len(rec.get("missing_fields", []))
    return score


def merge_two_records(primary: Dict[str, Any], secondary: Dict[str, Any], rule: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    if metadata_richness(secondary) > metadata_richness(primary):
        primary, secondary = secondary, primary

    merged = json.loads(json.dumps(primary))
    field_resolutions: Dict[str, str] = {}

    for key_field in ("cite_keys", "original_indices", "source_files", "warnings"):
        existing = list(merged.get(key_field, []))
        for v in secondary.get(key_field, []):
            if v not in existing:
                existing.append(v)
        merged[key_field] = existing

    for f in ("title", "year", "venue", "volume", "issue", "pages", "publisher", "place", "doi", "arxiv_id", "url", "access_date"):
        if not merged.get(f) and secondary.get(f):
            merged[f] = secondary[f]
            field_resolutions[f] = f"filled_from_secondary ({secondary[f]})"

    if len(secondary.get("authors", [])) > len(merged.get("authors", [])):
        merged["authors"] = secondary["authors"]
        field_resolutions["authors"] = "used_more_complete_secondary_author_list"

    if secondary.get("is_preprint") and not merged.get("is_preprint"):
        merged["merged_preprint_version"] = {
            "title": secondary.get("title", ""),
            "year": secondary.get("year", ""),
            "venue": secondary.get("venue", ""),
            "arxiv_id": secondary.get("arxiv_id", ""),
            "doi": secondary.get("doi", ""),
            "cite_keys": secondary.get("cite_keys", []),
        }
        field_resolutions["version_resolution"] = "retained_published_version_as_primary_and_archived_preprint"

    merged["missing_fields"] = compute_missing_fields(merged)
    return merged, field_resolutions


def evaluate_pair(
    r1: Dict[str, Any], r2: Dict[str, Any], title_threshold: float
) -> Tuple[str, Dict[str, Any]]:
    doi1, doi2 = r1.get("doi", ""), r2.get("doi", "")
    ax1, ax2 = r1.get("arxiv_id", ""), r2.get("arxiv_id", "")
    tsim = title_similarity(r1.get("title", ""), r2.get("title", ""))
    first_auth_match, auth_jacc = author_overlap(r1.get("authors", []), r2.get("authors", []))
    y1, y2 = r1.get("year", ""), r2.get("year", "")
    year_diff: Optional[int] = abs(int(y1) - int(y2)) if (y1.isdigit() and y2.isdigit()) else None

    signals = {
        "doi_match": bool(is_valid_doi(doi1) and is_valid_doi(doi2) and doi1 == doi2),
        "doi_conflict": bool(is_valid_doi(doi1) and is_valid_doi(doi2) and doi1 != doi2),
        "arxiv_match": bool(ax1 and ax2 and ax1 == ax2),
        "title_similarity": tsim,
        "first_author_match": first_auth_match,
        "author_jaccard": auth_jacc,
        "years": [y1, y2],
        "year_diff": year_diff,
        "preprint_flags": [r1.get("is_preprint", False), r2.get("is_preprint", False)],
    }

    # 1. Exact valid DOI match
    if signals["doi_match"]:
        return "merge_exact_doi", signals

    # 2. Exact arXiv ID match
    if signals["arxiv_match"]:
        return "merge_exact_arxiv", signals

    # 3. Preprint + Published pair (strict auto-merge >= 0.95; 0.78..0.95 flagged for human review)
    if r1.get("is_preprint", False) != r2.get("is_preprint", False):
        if tsim >= 0.95 and (first_auth_match or auth_jacc >= 0.5) and (year_diff is None or year_diff <= 2):
            return "merge_preprint_to_published", signals
        if tsim >= 0.78 and (first_auth_match or auth_jacc >= 0.4):
            return "review_suspected_preprint_published", signals

    # 4. Conflicting non-preprint DOIs guard
    if signals["doi_conflict"] and not (r1.get("is_preprint") or r2.get("is_preprint")):
        if tsim >= 0.90 and first_auth_match:
            return "review_conflicting_dois", signals
        if first_auth_match:
            return "guard_same_author_different_work", signals
        return "distinct", signals

    # 5. High title similarity + author + year
    if tsim >= title_threshold and first_auth_match:
        if year_diff == 0:
            return "merge_title_author_year", signals
        if year_diff is None:
            return "review_missing_year_similar_title", signals
        return "review_same_author_different_year_similar_title", signals

    # 6. Same author + different year / different title -> explicit anti-false-merge guard
    if first_auth_match:
        if year_diff == 0 and r1.get("language") != r2.get("language"):
            return "review_possible_bilingual_duplicate", signals
        if tsim >= 0.72 and year_diff == 0:
            return "review_moderate_title_similarity", signals
        if year_diff is not None and year_diff > 0:
            return "guard_same_author_different_work", signals

    return "distinct", signals


def deduplicate_records(
    raw_records: List[Dict[str, Any]], title_threshold: float = 0.86
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    clusters: List[Dict[str, Any]] = []
    merges: List[Dict[str, Any]] = []
    needs_human_review: List[Dict[str, Any]] = []
    kept_separate_guards: List[Dict[str, Any]] = []

    for rec in raw_records:
        matched_cluster_idx: Optional[int] = None
        matched_rule = ""
        matched_signals: Dict[str, Any] = {}

        for c_idx, existing in enumerate(clusters):
            decision, signals = evaluate_pair(existing, rec, title_threshold)
            if decision.startswith("merge_"):
                matched_cluster_idx = c_idx
                matched_rule = decision
                matched_signals = signals
                break
            elif decision.startswith("review_"):
                needs_human_review.append(
                    {
                        "reason": decision,
                        "record_a": {
                            "title": existing.get("title", ""),
                            "year": existing.get("year", ""),
                            "cite_keys": existing.get("cite_keys", []),
                            "doi": existing.get("doi", ""),
                            "is_preprint": existing.get("is_preprint", False),
                        },
                        "record_b": {
                            "title": rec.get("title", ""),
                            "year": rec.get("year", ""),
                            "cite_keys": rec.get("cite_keys", []),
                            "doi": rec.get("doi", ""),
                            "is_preprint": rec.get("is_preprint", False),
                        },
                        "signals": signals,
                        "action_taken": "kept_separate_pending_human_review",
                    }
                )
            elif decision == "guard_same_author_different_work":
                kept_separate_guards.append(
                    {
                        "reason": decision,
                        "record_a_title": existing.get("title", ""),
                        "record_a_year": existing.get("year", ""),
                        "record_b_title": rec.get("title", ""),
                        "record_b_year": rec.get("year", ""),
                        "signals": signals,
                    }
                )

        if matched_cluster_idx is not None:
            existing = clusters[matched_cluster_idx]
            merged, resolutions = merge_two_records(existing, rec, matched_rule)
            clusters[matched_cluster_idx] = merged
            merges.append(
                {
                    "rule": matched_rule,
                    "primary_title": merged.get("title", ""),
                    "merged_cite_keys": merged.get("cite_keys", []),
                    "absorbed_title": rec.get("title", ""),
                    "absorbed_cite_keys": rec.get("cite_keys", []),
                    "signals": matched_signals,
                    "field_resolutions": resolutions,
                }
            )
        else:
            clusters.append(rec)

    key_alias_map: Dict[str, str] = {}
    for i, rec in enumerate(clusters, start=1):
        cid = f"ref_{i:03d}"
        rec["id"] = cid
        first_fam = normalize_family_name(rec["authors"][0]) if rec.get("authors") else "anon"
        if contains_cjk(first_fam):
            first_fam = f"ref{i:03d}"
        canonical_key = rec["cite_keys"][0] if rec["cite_keys"] and not rec["cite_keys"][0].isdigit() else f"{first_fam}{rec.get('year') or 'nd'}_{i:02d}"
        rec["canonical_key"] = canonical_key

        key_alias_map[cid] = cid
        key_alias_map[canonical_key] = cid
        for k in rec.get("cite_keys", []):
            key_alias_map[str(k)] = cid
        for oidx in rec.get("original_indices", []):
            key_alias_map[str(oidx)] = cid

    log = {
        "summary": {
            "raw_record_count": len(raw_records),
            "deduped_record_count": len(clusters),
            "merged_count": len(merges),
            "needs_human_review_count": len(needs_human_review),
            "same_author_guard_count": len(kept_separate_guards),
        },
        "merges": merges,
        "needs_human_review": needs_human_review,
        "kept_separate_guards": kept_separate_guards,
    }
    return clusters, {"key_alias_map": key_alias_map, "log": log}


def collect_input_files(paths: List[str]) -> List[Path]:
    result: List[Path] = []
    for p_str in paths:
        p = Path(p_str)
        if p.is_dir():
            for child in sorted(p.iterdir()):
                if child.is_file() and child.suffix.lower() in (".bib", ".ris", ".json", ".txt", ".cnki", ".enw"):
                    result.append(child)
        elif p.is_file():
            result.append(p)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Parse and deduplicate multi-format reference libraries.")
    parser.add_argument("--inputs", nargs="+", required=True, help="Input reference files (.bib, .ris, .json, .txt) or directories.")
    parser.add_argument("--out-refs", required=True, help="Output path for deduped_refs.json.")
    parser.add_argument("--out-log", required=True, help="Output path for merge_log.json.")
    parser.add_argument("--title-threshold", type=float, default=0.86, help="Normalized title similarity threshold (default: 0.86).")
    args = parser.parse_args()

    files = collect_input_files(args.inputs)
    if not files:
        print("Error: No valid reference input files found.", file=sys.stderr)
        return 1

    parse_warnings: List[str] = []
    raw_records: List[Dict[str, Any]] = []
    for fpath in files:
        raw_records.extend(load_file(fpath, parse_warnings))

    deduped, extra = deduplicate_records(raw_records, title_threshold=args.title_threshold)

    out_refs_payload = {
        "schema_version": "1.0",
        "source_files": [str(f) for f in files],
        "count": len(deduped),
        "key_alias_map": extra["key_alias_map"],
        "references": deduped,
    }
    out_log_payload = extra["log"]
    out_log_payload["parse_warnings"] = parse_warnings

    Path(args.out_refs).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_log).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_refs).write_text(json.dumps(out_refs_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    Path(args.out_log).write_text(json.dumps(out_log_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    s = out_log_payload["summary"]
    print(
        f"[parse_and_dedupe_refs] Parsed {s['raw_record_count']} raw records -> "
        f"{s['deduped_record_count']} unique ({s['merged_count']} merged, "
        f"{s['needs_human_review_count']} needs_human_review, "
        f"{s['same_author_guard_count']} same_author_guards)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
