#!/usr/bin/env python3
"""
ingest_corpus.py - Multi-paper scientific corpus ingestion & source-isolation indexer.

Zero external dependencies (Python 3 standard library only).

Supports:
- Bohrium Product Arena revised dual-paper format:
  * corpus-manifest.json
  * material.json
  * primary-material.json
  * secondary-material.json
  * secondary-publisher.xml (JATS XML for verifying linearized formulas/sub/sup/MathML)
- Generic JSON / Markdown / plain-text / XML papers (and optional PDF via pdftotext if installed).

Key guarantees:
1. Strict per-source metadata isolation (never copies root/primary DOI, title, or authors onto secondary papers).
2. Explicit location_type tagging ("jats_paragraph_id" for JATS paragraph IDs; never fabricates PDF page 1).
3. Same-paper multi-format detection (prevents treating JSON + Markdown of one paper as cross-paper evidence).
4. JATS XML formula/subscript/superscript/MathML extraction for verification of linearized text.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def load_json_safe(path: Path) -> Tuple[Optional[Any], Optional[str]]:
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f), None
    except Exception as exc:
        return None, f"Failed to parse JSON {path.name}: {exc}"


def extract_authors(raw_authors: Any) -> List[str]:
    if not raw_authors:
        return []
    if isinstance(raw_authors, str):
        return [a.strip() for a in re.split(r"[;,]", raw_authors) if a.strip()]
    if isinstance(raw_authors, list):
        out: List[str] = []
        for item in raw_authors:
            if isinstance(item, str):
                if item.strip():
                    out.append(item.strip())
            elif isinstance(item, dict):
                name = (
                    item.get("name")
                    or item.get("full_name")
                    or " ".join(
                        p
                        for p in [
                            item.get("given") or item.get("first_name"),
                            item.get("family") or item.get("last_name"),
                        ]
                        if p
                    ).strip()
                )
                if name:
                    out.append(name)
        return out
    return []


def strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def render_xml_inline_with_markup(elem: ET.Element) -> str:
    """Render an XML element preserving <sub>, <sup>, <tex-math>, and <math> markers for formula verification."""
    parts: List[str] = []
    tag = strip_ns(elem.tag)
    if tag == "sub":
        inner = "".join(elem.itertext()).strip()
        return f"_{{{inner}}}" + (elem.tail or "")
    if tag == "sup":
        inner = "".join(elem.itertext()).strip()
        return f"^{{{inner}}}" + (elem.tail or "")
    if tag in ("tex-math", "inline-formula", "disp-formula", "math"):
        tex = None
        for child in elem.iter():
            if strip_ns(child.tag) == "tex-math":
                tex = normalize_ws("".join(child.itertext()))
                break
        if tex:
            return f"[FORMULA: {tex}]" + (elem.tail or "")
    if elem.text:
        parts.append(elem.text)
    for child in elem:
        parts.append(render_xml_inline_with_markup(child))
    if elem.tail:
        parts.append(elem.tail)
    return "".join(parts)


def parse_jats_xml_formulas(xml_path: Path, source_id_hint: Optional[str] = None) -> Dict[str, Any]:
    """Parse JATS XML to extract paragraph-level formula/sub/sup/MathML verification entries and metadata."""
    result: Dict[str, Any] = {
        "file": xml_path.name,
        "source_id_hint": source_id_hint,
        "xml_metadata": {},
        "formula_checks": [],
        "error": None,
    }
    try:
        tree = ET.parse(xml_path)
        root = tree.getroot()
    except Exception as exc:
        result["error"] = f"Failed to parse XML {xml_path.name}: {exc}"
        return result

    for elem in root.iter():
        t = strip_ns(elem.tag)
        if t == "article-id" and elem.attrib.get("pub-id-type") == "doi":
            doi_txt = normalize_ws("".join(elem.itertext()))
            if doi_txt:
                result["xml_metadata"]["doi"] = doi_txt
        elif t == "article-title" and "title" not in result["xml_metadata"]:
            title_txt = normalize_ws("".join(elem.itertext()))
            if title_txt:
                result["xml_metadata"]["title"] = title_txt

    p_counter = 0
    for elem in root.iter():
        t = strip_ns(elem.tag)
        if t == "p":
            p_counter += 1
            pid = elem.attrib.get("id") or f"xml-p{p_counter}"
            has_special = False
            tokens: List[str] = []
            for sub_el in elem.iter():
                st = strip_ns(sub_el.tag)
                if st in ("sub", "sup", "inline-formula", "disp-formula", "tex-math", "math"):
                    has_special = True
                    txt = normalize_ws("".join(sub_el.itertext()))
                    if txt:
                        tokens.append(f"<{st}>{txt}</{st}>")
            if has_special:
                linear_text = normalize_ws("".join(elem.itertext()))
                marked_text = normalize_ws(render_xml_inline_with_markup(elem))
                result["formula_checks"].append(
                    {
                        "xml_paragraph_id": pid,
                        "linearized_text": linear_text,
                        "markup_verified_text": marked_text,
                        "detected_elements": tokens[:20],
                    }
                )
    return result


def extract_paragraphs_from_material(
    data: Any,
    default_source_id: str,
    default_location_type: str = "jats_paragraph_id",
) -> List[Dict[str, Any]]:
    """Extract normalized paragraph entries from flexible JSON layouts."""
    paragraphs: List[Dict[str, Any]] = []

    def add_para(
        pid: Optional[str],
        text: str,
        source_id: str,
        section: str = "",
        loc_type: str = default_location_type,
        idx: int = 0,
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        cleaned = (text or "").strip()
        if not cleaned:
            return
        final_pid = str(pid).strip() if pid else f"{source_id}-p{idx:04d}"
        entry: Dict[str, Any] = {
            "source_id": source_id,
            "paragraph_id": final_pid,
            "section": section or "",
            "location_type": loc_type,
            "text": cleaned,
            "char_count": len(cleaned),
        }
        if extra:
            for k in ("xml_id", "heading", "role", "figure_ref", "table_ref"):
                if k in extra and extra[k] is not None:
                    entry[k] = extra[k]
        paragraphs.append(entry)

    def handle_para_list(items: List[Any], src_id: str, section_name: str = "") -> None:
        for i, item in enumerate(items, start=1):
            if isinstance(item, str):
                add_para(None, item, src_id, section=section_name, idx=i)
            elif isinstance(item, dict):
                p_src = str(
                    item.get("source_id")
                    or item.get("paper_id")
                    or item.get("doc_id")
                    or item.get("source")
                    or src_id
                )
                pid = (
                    item.get("paragraph_id")
                    or item.get("jats_id")
                    or item.get("para_id")
                    or item.get("p_id")
                    or item.get("pid")
                    or item.get("id")
                    or item.get("loc_id")
                )
                text = item.get("text") or item.get("content") or item.get("body") or ""
                sec = str(item.get("section") or item.get("section_title") or item.get("heading") or section_name)
                loc_type = item.get("location_type") or default_location_type
                if loc_type == "pdf_page" and not item.get("verified_pdf_page"):
                    loc_type = default_location_type
                add_para(pid, text, p_src, section=sec, loc_type=loc_type, idx=i, extra=item)

    if isinstance(data, list):
        handle_para_list(data, default_source_id)
        return paragraphs

    if not isinstance(data, dict):
        return paragraphs

    for container_key in ("documents", "papers", "materials"):
        if isinstance(data.get(container_key), list):
            for idx, doc in enumerate(data[container_key], start=1):
                if isinstance(doc, dict):
                    doc_src = str(doc.get("source_id") or doc.get("paper_id") or doc.get("id") or f"paper_{idx}")
                    paragraphs.extend(extract_paragraphs_from_material(doc, doc_src, default_location_type))
            if paragraphs:
                return paragraphs

    if isinstance(data.get("paragraphs"), list):
        handle_para_list(data["paragraphs"], default_source_id)

    abstract = data.get("abstract")
    if isinstance(abstract, str) and abstract.strip():
        existing_texts = {normalize_ws(p["text"]) for p in paragraphs}
        if normalize_ws(abstract) not in existing_texts:
            paragraphs.insert(
                0,
                {
                    "source_id": default_source_id,
                    "paragraph_id": f"{default_source_id}-abstract",
                    "section": "Abstract",
                    "location_type": default_location_type,
                    "text": abstract.strip(),
                    "char_count": len(abstract.strip()),
                },
            )
    elif isinstance(abstract, list):
        handle_para_list(abstract, default_source_id, section_name="Abstract")

    if isinstance(data.get("sections"), list):
        for s_idx, sec in enumerate(data["sections"], start=1):
            if isinstance(sec, dict):
                sec_title = str(sec.get("title") or sec.get("heading") or sec.get("section") or f"Section {s_idx}")
                if isinstance(sec.get("paragraphs"), list):
                    handle_para_list(sec["paragraphs"], default_source_id, section_name=sec_title)
                elif isinstance(sec.get("text"), str) and sec["text"].strip():
                    add_para(
                        sec.get("paragraph_id") or sec.get("id") or f"sec{s_idx}-p1",
                        sec["text"],
                        default_source_id,
                        section=sec_title,
                        idx=s_idx,
                        extra=sec,
                    )

    if not paragraphs:
        body = data.get("body") or data.get("full_text") or data.get("text")
        if isinstance(body, str) and body.strip():
            chunks = [c.strip() for c in re.split(r"\n\s*\n", body) if c.strip()]
            for i, chunk in enumerate(chunks, start=1):
                add_para(f"{default_source_id}-p{i:04d}", chunk, default_source_id, idx=i)

    return paragraphs


def extract_paragraphs_from_markdown(md_path: Path, source_id: str) -> List[Dict[str, Any]]:
    text = md_path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    paragraphs: List[Dict[str, Any]] = []
    current_section = "Document"
    buf: List[str] = []
    idx = 0

    def flush() -> None:
        nonlocal idx
        joined = "\n".join(buf).strip()
        buf.clear()
        if joined:
            idx += 1
            paragraphs.append(
                {
                    "source_id": source_id,
                    "paragraph_id": f"{source_id}-md-p{idx:04d}",
                    "section": current_section,
                    "location_type": "section_paragraph",
                    "text": joined,
                    "char_count": len(joined),
                }
            )

    for line in lines:
        m = re.match(r"^(#{1,6})\s+(.*)$", line.strip())
        if m:
            flush()
            current_section = m.group(2).strip()
        elif not line.strip():
            flush()
        else:
            buf.append(line)
    flush()
    return paragraphs


def extract_paragraphs_from_pdf(pdf_path: Path, source_id: str) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """Optional PDF extraction using pdftotext if available; preserves true verified PDF page numbers."""
    pdftotext = shutil.which("pdftotext")
    if not pdftotext:
        return [], f"pdftotext not available to parse {pdf_path.name}"
    try:
        proc = subprocess.run(
            [pdftotext, str(pdf_path), "-"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if proc.returncode != 0:
            return [], f"pdftotext failed on {pdf_path.name}: {proc.stderr.strip()}"
        pages = proc.stdout.split("\f")
        paragraphs: List[Dict[str, Any]] = []
        for page_num, page_text in enumerate(pages, start=1):
            chunks = [c.strip() for c in re.split(r"\n\s*\n", page_text) if c.strip()]
            for p_idx, chunk in enumerate(chunks, start=1):
                paragraphs.append(
                    {
                        "source_id": source_id,
                        "paragraph_id": f"{source_id}-page{page_num}-p{p_idx:03d}",
                        "section": f"Page {page_num}",
                        "location_type": "pdf_page",
                        "pdf_page": page_num,
                        "text": chunk,
                        "char_count": len(chunk),
                    }
                )
        return paragraphs, None
    except Exception as exc:
        return [], f"Error parsing PDF {pdf_path.name}: {exc}"


def parse_manifest(manifest_data: Any) -> List[Dict[str, Any]]:
    """Normalize corpus-manifest.json into a list of per-source metadata records."""
    raw_entries: List[Any] = []
    if isinstance(manifest_data, list):
        raw_entries = manifest_data
    elif isinstance(manifest_data, dict):
        for key in ("sources", "papers", "documents", "corpus", "entries", "items"):
            if isinstance(manifest_data.get(key), list):
                raw_entries = manifest_data[key]
                break
        if not raw_entries and any(k in manifest_data for k in ("primary", "secondary")):
            for role in ("primary", "secondary"):
                if isinstance(manifest_data.get(role), dict):
                    entry = dict(manifest_data[role])
                    entry.setdefault("role", role)
                    raw_entries.append(entry)

    normalized: List[Dict[str, Any]] = []
    for idx, item in enumerate(raw_entries, start=1):
        if not isinstance(item, dict):
            continue
        role = item.get("role") or ("primary" if idx == 1 else "secondary" if idx == 2 else f"paper_{idx}")
        source_id = str(item.get("source_id") or item.get("paper_id") or item.get("id") or role)
        normalized.append(
            {
                "source_id": source_id,
                "role": role,
                "doi": item.get("doi") or "",
                "title": item.get("title") or "",
                "authors": extract_authors(item.get("authors")),
                "year": item.get("year") or item.get("publication_year"),
                "venue": item.get("venue") or item.get("journal") or "",
                "license": item.get("license") or "",
                "source_hash": item.get("source_hash") or item.get("sha256") or item.get("hash") or "",
                "material_file": item.get("material_file") or item.get("file") or item.get("path") or "",
                "xml_file": item.get("xml_file") or item.get("publisher_xml") or "",
            }
        )
    return normalized


def ingest_corpus(input_dir: Path, extra_files: Optional[List[Path]] = None) -> Dict[str, Any]:
    warnings: List[str] = []
    errors: List[str] = []
    sources: Dict[str, Dict[str, Any]] = {}
    paragraphs_by_source: Dict[str, List[Dict[str, Any]]] = {}
    xml_formula_checks: List[Dict[str, Any]] = []

    if not input_dir.exists():
        raise FileNotFoundError(f"Input directory does not exist: {input_dir}")

    all_files = sorted([p for p in input_dir.iterdir() if p.is_file()])
    if extra_files:
        for ef in extra_files:
            if ef.is_file() and ef not in all_files:
                all_files.append(ef)
    detected_files = [p.name for p in all_files]

    case_meta: Dict[str, Any] = {}
    case_path = input_dir / "case.json"
    if case_path.exists():
        cdata, cerr = load_json_safe(case_path)
        if cerr:
            warnings.append(cerr)
        elif isinstance(cdata, dict):
            case_meta = {
                "case_id": cdata.get("case_id") or cdata.get("id") or "",
                "root_doi": cdata.get("doi") or "",
                "root_title": cdata.get("title") or "",
                "root_authors": extract_authors(cdata.get("authors")),
                "note": "Root DOI/title/authors belong strictly to primary paper and must NOT be propagated to secondary papers.",
            }

    manifest_path = input_dir / "corpus-manifest.json"
    manifest_entries: List[Dict[str, Any]] = []
    if manifest_path.exists():
        mdata, merr = load_json_safe(manifest_path)
        if merr:
            errors.append(merr)
        else:
            manifest_entries = parse_manifest(mdata)
            for entry in manifest_entries:
                sid = entry["source_id"]
                sources[sid] = dict(entry)
                sources[sid].setdefault("files_ingested", [])
                sources[sid]["has_pdf_pages"] = False
                paragraphs_by_source[sid] = []

    def resolve_source_id_for_role(role: str, fallback: str) -> str:
        for sid, meta in sources.items():
            if meta.get("role") == role:
                return sid
        return fallback

    handled_files = {"case.json", "corpus-manifest.json", "task.md"}
    primary_file = input_dir / "primary-material.json"
    secondary_file = input_dir / "secondary-material.json"

    for role, mat_path in (("primary", primary_file), ("secondary", secondary_file)):
        if mat_path.exists():
            handled_files.add(mat_path.name)
            mdata, merr = load_json_safe(mat_path)
            if merr:
                errors.append(merr)
                continue
            sid = resolve_source_id_for_role(role, f"paper_{role}")
            if isinstance(mdata, dict) and mdata.get("source_id"):
                file_sid = str(mdata["source_id"])
                if file_sid in sources or sid not in sources:
                    sid = file_sid

            if sid not in sources:
                sources[sid] = {
                    "source_id": sid,
                    "role": role,
                    "doi": "",
                    "title": "",
                    "authors": [],
                    "year": None,
                    "venue": "",
                    "license": "",
                    "source_hash": sha256_file(mat_path),
                    "files_ingested": [],
                    "has_pdf_pages": False,
                }
                paragraphs_by_source[sid] = []

            if isinstance(mdata, dict):
                if not sources[sid].get("doi") and mdata.get("doi"):
                    sources[sid]["doi"] = str(mdata["doi"])
                if not sources[sid].get("title") and mdata.get("title"):
                    sources[sid]["title"] = str(mdata["title"])
                if not sources[sid].get("authors") and mdata.get("authors"):
                    sources[sid]["authors"] = extract_authors(mdata.get("authors"))
                if not sources[sid].get("license") and mdata.get("license"):
                    sources[sid]["license"] = str(mdata["license"])
                if not sources[sid].get("source_hash"):
                    sources[sid]["source_hash"] = sha256_file(mat_path)

            paras = extract_paragraphs_from_material(mdata, sid, default_location_type="jats_paragraph_id")
            paragraphs_by_source.setdefault(sid, []).extend(paras)
            sources[sid].setdefault("files_ingested", []).append(mat_path.name)

    material_path = input_dir / "material.json"
    if material_path.exists():
        handled_files.add(material_path.name)
        mdata, merr = load_json_safe(material_path)
        if merr:
            errors.append(merr)
        else:
            default_sid = resolve_source_id_for_role("primary", "paper_primary")
            paras = extract_paragraphs_from_material(mdata, default_sid, default_location_type="jats_paragraph_id")
            for p in paras:
                sid = p["source_id"]
                if sid not in sources:
                    sources[sid] = {
                        "source_id": sid,
                        "role": "additional",
                        "doi": "",
                        "title": "",
                        "authors": [],
                        "year": None,
                        "venue": "",
                        "license": "",
                        "source_hash": sha256_file(material_path),
                        "files_ingested": [],
                        "has_pdf_pages": False,
                    }
                    paragraphs_by_source[sid] = []
                existing_pids = {ep["paragraph_id"] for ep in paragraphs_by_source[sid]}
                if p["paragraph_id"] not in existing_pids:
                    paragraphs_by_source[sid].append(p)
                if material_path.name not in sources[sid].setdefault("files_ingested", []):
                    sources[sid]["files_ingested"].append(material_path.name)

    for entry in manifest_entries:
        mfile = entry.get("material_file")
        if mfile:
            fpath = input_dir / mfile
            if fpath.exists() and fpath.name not in handled_files:
                handled_files.add(fpath.name)
                sid = entry["source_id"]
                if fpath.suffix.lower() == ".json":
                    mdata, merr = load_json_safe(fpath)
                    if merr:
                        errors.append(merr)
                    else:
                        paras = extract_paragraphs_from_material(mdata, sid, default_location_type="jats_paragraph_id")
                        existing_pids = {ep["paragraph_id"] for ep in paragraphs_by_source.get(sid, [])}
                        for p in paras:
                            if p["paragraph_id"] not in existing_pids:
                                paragraphs_by_source.setdefault(sid, []).append(p)
                        sources[sid].setdefault("files_ingested", []).append(fpath.name)
                elif fpath.suffix.lower() in (".md", ".txt"):
                    paras = extract_paragraphs_from_markdown(fpath, sid)
                    if not paragraphs_by_source.get(sid):
                        paragraphs_by_source[sid] = paras
                    else:
                        warnings.append(
                            f"same_paper_multi_format: {fpath.name} belongs to existing source_id '{sid}'; "
                            "not counted as independent cross-paper evidence."
                        )
                    sources[sid].setdefault("files_ingested", []).append(fpath.name)

    for fpath in all_files:
        if fpath.suffix.lower() == ".xml":
            handled_files.add(fpath.name)
            sid_hint = None
            if "secondary" in fpath.name.lower():
                sid_hint = resolve_source_id_for_role("secondary", "paper_secondary")
            elif "primary" in fpath.name.lower():
                sid_hint = resolve_source_id_for_role("primary", "paper_primary")
            xml_res = parse_jats_xml_formulas(fpath, source_id_hint=sid_hint)
            xml_formula_checks.append(xml_res)
            if xml_res.get("error"):
                warnings.append(xml_res["error"])
            elif sid_hint and sid_hint in sources:
                sources[sid_hint].setdefault("files_ingested", []).append(fpath.name)
                xml_doi = xml_res.get("xml_metadata", {}).get("doi")
                if xml_doi and sources[sid_hint].get("doi") and xml_doi.lower() != sources[sid_hint]["doi"].lower():
                    warnings.append(
                        f"XML DOI mismatch for {sid_hint}: manifest='{sources[sid_hint]['doi']}' vs xml='{xml_doi}'"
                    )

    for fpath in all_files:
        if fpath.name in handled_files:
            continue
        ext = fpath.suffix.lower()
        if ext not in (".json", ".md", ".txt", ".pdf"):
            continue
        stem_sid = re.sub(r"[^a-zA-Z0-9_-]+", "_", fpath.stem).strip("_") or "paper_extra"
        if ext == ".json":
            mdata, merr = load_json_safe(fpath)
            if merr:
                warnings.append(merr)
                continue
            sid = str(mdata.get("source_id") or stem_sid) if isinstance(mdata, dict) else stem_sid
            paras = extract_paragraphs_from_material(mdata, sid, default_location_type="jats_paragraph_id")
            if not paras:
                continue
            if sid not in sources:
                sources[sid] = {
                    "source_id": sid,
                    "role": "additional",
                    "doi": (mdata.get("doi") or "") if isinstance(mdata, dict) else "",
                    "title": (mdata.get("title") or "") if isinstance(mdata, dict) else "",
                    "authors": extract_authors(mdata.get("authors")) if isinstance(mdata, dict) else [],
                    "year": mdata.get("year") if isinstance(mdata, dict) else None,
                    "venue": (mdata.get("venue") or "") if isinstance(mdata, dict) else "",
                    "license": (mdata.get("license") or "") if isinstance(mdata, dict) else "",
                    "source_hash": sha256_file(fpath),
                    "files_ingested": [fpath.name],
                    "has_pdf_pages": False,
                }
                paragraphs_by_source[sid] = paras
        elif ext in (".md", ".txt"):
            paras = extract_paragraphs_from_markdown(fpath, stem_sid)
            if not paras:
                continue
            combined_sig = sha256_text(" ".join(normalize_ws(p["text"])[:120] for p in paras[:5]))
            dup_of = None
            for existing_sid, existing_paras in paragraphs_by_source.items():
                if existing_paras:
                    ex_sig = sha256_text(" ".join(normalize_ws(p["text"])[:120] for p in existing_paras[:5]))
                    if ex_sig == combined_sig:
                        dup_of = existing_sid
                        break
            if dup_of:
                warnings.append(
                    f"same_paper_multi_format: {fpath.name} appears to be another format of '{dup_of}'; "
                    "not registered as a separate independent paper."
                )
                sources[dup_of].setdefault("files_ingested", []).append(fpath.name)
            else:
                sources[stem_sid] = {
                    "source_id": stem_sid,
                    "role": "additional",
                    "doi": "",
                    "title": fpath.stem,
                    "authors": [],
                    "year": None,
                    "venue": "",
                    "license": "",
                    "source_hash": sha256_file(fpath),
                    "files_ingested": [fpath.name],
                    "has_pdf_pages": False,
                }
                paragraphs_by_source[stem_sid] = paras
        elif ext == ".pdf":
            paras, perr = extract_paragraphs_from_pdf(fpath, stem_sid)
            if perr:
                warnings.append(perr)
            elif paras:
                sources[stem_sid] = {
                    "source_id": stem_sid,
                    "role": "additional",
                    "doi": "",
                    "title": fpath.stem,
                    "authors": [],
                    "year": None,
                    "venue": "",
                    "license": "",
                    "source_hash": sha256_file(fpath),
                    "files_ingested": [fpath.name],
                    "has_pdf_pages": True,
                }
                paragraphs_by_source[stem_sid] = paras

    seen_dois: Dict[str, str] = {}
    seen_hashes: Dict[str, str] = {}
    for sid, meta in sources.items():
        doi = (meta.get("doi") or "").strip().lower()
        shash = (meta.get("source_hash") or "").strip().lower()
        if doi:
            if doi in seen_dois and seen_dois[doi] != sid:
                warnings.append(
                    f"METADATA_CONTAMINATION_RISK: source '{sid}' shares identical DOI '{doi}' with '{seen_dois[doi]}'. "
                    "Verify whether root/primary DOI was wrongly applied or if both files are the same paper."
                )
            else:
                seen_dois[doi] = sid
        if shash:
            if shash in seen_hashes and seen_hashes[shash] != sid:
                warnings.append(
                    f"SAME_PAPER_HASH_DUPLICATE: source '{sid}' shares identical source_hash with '{seen_hashes[shash]}'. "
                    "Do not count as independent cross-paper evidence."
                )
            else:
                seen_hashes[shash] = sid
        meta["paragraph_count"] = len(paragraphs_by_source.get(sid, []))

    paragraph_lookup: Dict[str, Dict[str, Dict[str, Any]]] = {}
    total_paragraphs = 0
    for sid, plist in paragraphs_by_source.items():
        paragraph_lookup[sid] = {}
        for p in plist:
            paragraph_lookup[sid][p["paragraph_id"]] = p
            total_paragraphs += 1

    index = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "input_dir": str(input_dir),
        "detected_files": detected_files,
        "case_metadata": case_meta,
        "independent_paper_count": len(seen_dois) if len(seen_dois) == len(sources) and sources else len(sources),
        "total_paragraphs": total_paragraphs,
        "has_any_verified_pdf_pages": any(m.get("has_pdf_pages") for m in sources.values()),
        "location_policy": (
            "jats_paragraph_id (no verified PDF page numbers in this corpus; never fabricate pdf_page=1)"
            if not any(m.get("has_pdf_pages") for m in sources.values())
            else "mixed (verified pdf_page only for PDF sources)"
        ),
        "sources": sources,
        "paragraphs_by_source": paragraphs_by_source,
        "paragraph_lookup": paragraph_lookup,
        "xml_formula_checks": xml_formula_checks,
        "warnings": warnings,
        "errors": errors,
    }
    return index


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Ingest multi-paper scientific corpus into source-isolated corpus_index.json."
    )
    parser.add_argument("--input-dir", required=True, help="Directory containing corpus files.")
    parser.add_argument(
        "--extra-files",
        nargs="*",
        default=[],
        help="Optional extra paper files (e.g., for incremental 3rd paper ingestion).",
    )
    parser.add_argument("--output", required=True, help="Output path for corpus_index.json.")
    args = parser.parse_args()

    input_dir = Path(args.input_dir).resolve()
    extra_paths = [Path(p).resolve() for p in args.extra_files]
    out_path = Path(args.output).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    index = ingest_corpus(input_dir, extra_files=extra_paths)
    with out_path.open("w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, indent=2)

    print(
        json.dumps(
            {
                "status": "ok" if not index["errors"] else "error",
                "output": str(out_path),
                "sources": list(index["sources"].keys()),
                "total_paragraphs": index["total_paragraphs"],
                "xml_formula_files": len(index["xml_formula_checks"]),
                "warnings_count": len(index["warnings"]),
                "errors_count": len(index["errors"]),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if not index["errors"] else 1


if __name__ == "__main__":
    sys.exit(main())
