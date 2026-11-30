#!/usr/bin/env python3
"""
build_and_validate_kg.py - Literature Knowledge Graph builder, incremental updater,
deterministic validator, multi-format exporter, and Harbor result.json assembler.

Zero external dependencies (Python 3 standard library only).

Deterministic checks enforced:
(a) Evidence grounding: every substantive node, edge, merge_decision, do_not_merge_conflict,
    and intra_source_conflict has valid source_id, paragraph_id, non-fabricated location_type
    (rejects fake pdf_page when corpus has no PDF pages), and verbatim quote verified against corpus_index.json.
(b) Cross-paper metadata contamination audit: detects if Paper 1's DOI, title, or authors
    were wrongly attached to Paper 2 nodes, edges, or source metadata.
(c) Alignment & anti-false-merge audit: validates merge_decisions (must span >=2 distinct
    independent papers, not same-paper multi-format) and flags risky cross-paper merges of
    sample/model_instance/experimental_condition/finding nodes without justification;
    validates do_not_merge_conflicts structure & evidence.
(d) Controlled vocabulary & directionality check for entity_type, relation_type,
    attribution_type, and evidence_strength.
(e) Incremental update support (--base-kg): preserves all existing node IDs and emits
    structured change_records.
(f) Exports: kg.json, kg.graphml, kg.jsonld, kg_overview.mmd, validation_report.json,
    and optional Harbor-compliant result.json.
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

ALLOWED_ENTITY_TYPES: Set[str] = {
    "concept",
    "method",
    "material",
    "sample",
    "dataset",
    "model_instance",
    "experimental_condition",
    "task",
    "metric",
    "finding",
    "researcher",
    "paper",
}

HIGH_RISK_MERGE_TYPES: Set[str] = {
    "sample",
    "model_instance",
    "experimental_condition",
    "finding",
}

ALLOWED_RELATION_TYPES: Set[str] = {
    "uses",
    "compares",
    "outperforms",
    "underperforms",
    "supports",
    "contradicts",
    "measured_by",
    "evaluated_on",
    "reported_in",
    "derived_from",
    "part_of",
    "causes",
    "correlates_with",
    "cites_claim",
    "applies_to",
    "conditioned_on",
}

ALLOWED_ATTRIBUTION_TYPES: Set[str] = {
    "author_claim",
    "cited_literature",
    "hypothesis",
}

ALLOWED_EVIDENCE_STRENGTH: Set[str] = {
    "direct",
    "indirect",
}


def normalize_for_quote_match(text: str) -> str:
    """Normalize whitespace and minor unicode punctuation for robust verbatim quote verification."""
    t = (text or "").replace("\u00a0", " ").replace("\u2019", "'").replace("\u2018", "'")
    t = t.replace("\u201c", '"').replace("\u201d", '"').replace("\u2013", "-").replace("\u2014", "-")
    return re.sub(r"\s+", " ", t).strip()


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def verify_evidence_item(
    ev: Dict[str, Any],
    corpus_index: Dict[str, Any],
    context_label: str,
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> bool:
    """Validate a single evidence object against corpus_index.json."""
    ok = True
    if not isinstance(ev, dict):
        errors.append({"code": "INVALID_EVIDENCE_TYPE", "target": context_label, "message": "Evidence entry must be an object."})
        return False

    sid = ev.get("source_id")
    pid = ev.get("paragraph_id")
    loc_type = ev.get("location_type") or ""
    quote = ev.get("quote") or ""

    sources = corpus_index.get("sources", {})
    para_lookup = corpus_index.get("paragraph_lookup", {})

    if not sid or sid not in sources:
        errors.append(
            {
                "code": "UNKNOWN_SOURCE_ID",
                "target": context_label,
                "message": f"source_id '{sid}' does not exist in corpus_index.json.",
            }
        )
        return False

    source_meta = sources[sid]
    if loc_type == "pdf_page" and not source_meta.get("has_pdf_pages"):
        errors.append(
            {
                "code": "FABRICATED_PDF_PAGE",
                "target": context_label,
                "message": (
                    f"source '{sid}' has no verified PDF pages (uses JATS paragraph IDs), "
                    "but evidence claims location_type='pdf_page'. Never label self-constructed page 1 as original PDF page."
                ),
            }
        )
        ok = False

    if "pdf_page" in ev and ev.get("pdf_page") is not None and not source_meta.get("has_pdf_pages"):
        errors.append(
            {
                "code": "FABRICATED_PDF_PAGE_FIELD",
                "target": context_label,
                "message": f"source '{sid}' has no PDF pages, yet evidence includes pdf_page={ev.get('pdf_page')}.",
            }
        )
        ok = False

    if not loc_type:
        warnings.append(
            {
                "code": "MISSING_LOCATION_TYPE",
                "target": context_label,
                "message": "Evidence missing location_type; expected 'jats_paragraph_id'.",
            }
        )

    if not pid or pid not in para_lookup.get(sid, {}):
        errors.append(
            {
                "code": "UNKNOWN_PARAGRAPH_ID",
                "target": context_label,
                "message": f"paragraph_id '{pid}' not found under source_id '{sid}' in corpus_index.json.",
            }
        )
        return False

    para_text = para_lookup[sid][pid].get("text", "")
    if not quote or len(quote.strip()) < 4:
        errors.append(
            {
                "code": "MISSING_OR_SHORT_QUOTE",
                "target": context_label,
                "message": f"Evidence for {context_label} must include a non-empty verbatim short quote.",
            }
        )
        ok = False
    else:
        norm_para = normalize_for_quote_match(para_text)
        norm_quote = normalize_for_quote_match(quote)
        if norm_quote not in norm_para:
            if norm_quote.lower() in norm_para.lower():
                warnings.append(
                    {
                        "code": "QUOTE_CASE_MISMATCH",
                        "target": context_label,
                        "message": f"Quote matched paragraph '{pid}' in '{sid}' only case-insensitively.",
                    }
                )
            else:
                errors.append(
                    {
                        "code": "QUOTE_NOT_FOUND_IN_PARAGRAPH",
                        "target": context_label,
                        "message": (
                            f"Verbatim quote not found in source '{sid}' paragraph '{pid}': "
                            f"quote='{quote[:120]}'"
                        ),
                    }
                )
                ok = False

    return ok


def check_metadata_contamination(
    kg: Dict[str, Any],
    corpus_index: Dict[str, Any],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> None:
    """Detect if one paper's DOI, title, or authors leaked onto another paper."""
    idx_sources = corpus_index.get("sources", {})
    doi_to_true_sid: Dict[str, str] = {}
    title_to_true_sid: Dict[str, str] = {}
    authors_to_true_sid: Dict[Tuple[str, ...], str] = {}
    for sid, meta in idx_sources.items():
        if meta.get("doi"):
            doi_to_true_sid[meta["doi"].strip().lower()] = sid
        if meta.get("title"):
            title_to_true_sid[normalize_for_quote_match(meta["title"]).lower()] = sid
        auths = tuple(sorted(normalize_for_quote_match(a).lower() for a in (meta.get("authors") or []) if a))
        if auths:
            authors_to_true_sid[auths] = sid

    kg_sources = kg.get("sources", {})
    if isinstance(kg_sources, dict):
        for sid, smeta in kg_sources.items():
            if not isinstance(smeta, dict):
                continue
            s_doi = (smeta.get("doi") or "").strip().lower()
            if s_doi and s_doi in doi_to_true_sid and doi_to_true_sid[s_doi] != sid:
                errors.append(
                    {
                        "code": "METADATA_CONTAMINATION_DOI",
                        "target": f"sources.{sid}",
                        "message": (
                            f"Source '{sid}' carries DOI '{smeta.get('doi')}' which belongs to "
                            f"'{doi_to_true_sid[s_doi]}'. Never apply primary/root DOI to secondary paper."
                        ),
                    }
                )
            s_title = normalize_for_quote_match(smeta.get("title") or "").lower()
            if s_title and s_title in title_to_true_sid and title_to_true_sid[s_title] != sid:
                errors.append(
                    {
                        "code": "METADATA_CONTAMINATION_TITLE",
                        "target": f"sources.{sid}",
                        "message": f"Source '{sid}' carries title belonging to '{title_to_true_sid[s_title]}'.",
                    }
                )
            s_auths = tuple(sorted(normalize_for_quote_match(a).lower() for a in (smeta.get("authors") or []) if a))
            if s_auths and s_auths in authors_to_true_sid and authors_to_true_sid[s_auths] != sid:
                true_auth_sid = authors_to_true_sid[s_auths]
                true_meta_auths = tuple(
                    sorted(normalize_for_quote_match(a).lower() for a in (idx_sources.get(sid, {}).get("authors") or []) if a)
                )
                if true_meta_auths != s_auths:
                    errors.append(
                        {
                            "code": "METADATA_CONTAMINATION_AUTHORS",
                            "target": f"sources.{sid}",
                            "message": (
                                f"Source '{sid}' carries author list belonging to '{true_auth_sid}'. "
                                "Never propagate primary/root authors onto secondary paper."
                            ),
                        }
                    )

    for node in kg.get("nodes", []):
        nid = node.get("id", "<missing>")
        attrs = node.get("attributes") or {}
        node_sids = set(node.get("source_ids") or [])
        for ev in node.get("evidence") or []:
            if isinstance(ev, dict) and ev.get("source_id"):
                node_sids.add(ev["source_id"])

        node_doi = (attrs.get("doi") or node.get("doi") or "").strip().lower()
        if node_doi and node_doi in doi_to_true_sid:
            true_sid = doi_to_true_sid[node_doi]
            if node_sids and true_sid not in node_sids:
                errors.append(
                    {
                        "code": "NODE_METADATA_CONTAMINATION_DOI",
                        "target": f"node:{nid}",
                        "message": (
                            f"Node '{nid}' (bound to sources {sorted(node_sids)}) has DOI '{node_doi}' "
                            f"belonging to '{true_sid}'."
                        ),
                    }
                )

        if node.get("entity_type") == "paper" and len(node_sids) == 1:
            only_sid = next(iter(node_sids))
            node_title = normalize_for_quote_match(attrs.get("title") or node.get("label") or "").lower()
            if node_title and node_title in title_to_true_sid and title_to_true_sid[node_title] != only_sid:
                errors.append(
                    {
                        "code": "PAPER_NODE_TITLE_CONTAMINATION",
                        "target": f"node:{nid}",
                        "message": (
                            f"Paper node '{nid}' for source '{only_sid}' uses title belonging to "
                            f"'{title_to_true_sid[node_title]}'."
                        ),
                    }
                )


def validate_kg(kg: Dict[str, Any], corpus_index: Dict[str, Any]) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    nodes = kg.get("nodes") or []
    edges = kg.get("edges") or []
    merge_decisions = kg.get("merge_decisions") or []
    do_not_merge_conflicts = kg.get("do_not_merge_conflicts") or []
    idx_sources = corpus_index.get("sources", {})

    source_fingerprints: Dict[str, str] = {}
    for sid, meta in idx_sources.items():
        fp = (meta.get("doi") or "").strip().lower() or (meta.get("source_hash") or "").strip().lower() or sid
        source_fingerprints[sid] = fp

    node_by_id: Dict[str, Dict[str, Any]] = {}
    evidence_checked = 0
    evidence_passed = 0

    for idx, node in enumerate(nodes):
        if not isinstance(node, dict):
            errors.append({"code": "INVALID_NODE", "target": f"nodes[{idx}]", "message": "Node must be a JSON object."})
            continue
        nid = node.get("id")
        if not nid or not isinstance(nid, str):
            errors.append({"code": "MISSING_NODE_ID", "target": f"nodes[{idx}]", "message": "Node missing string id."})
            continue
        if nid in node_by_id:
            errors.append({"code": "DUPLICATE_NODE_ID", "target": f"node:{nid}", "message": f"Duplicate node id '{nid}'."})
            continue
        node_by_id[nid] = node

        etype = node.get("entity_type")
        if etype not in ALLOWED_ENTITY_TYPES:
            errors.append(
                {
                    "code": "INVALID_ENTITY_TYPE",
                    "target": f"node:{nid}",
                    "message": f"Invalid entity_type '{etype}'. Allowed: {sorted(ALLOWED_ENTITY_TYPES)}",
                }
            )
        if not node.get("label"):
            errors.append({"code": "MISSING_NODE_LABEL", "target": f"node:{nid}", "message": "Node missing label."})

        evs = node.get("evidence") or []
        if not isinstance(evs, list) or len(evs) == 0:
            errors.append(
                {
                    "code": "UNGROUNDED_NODE",
                    "target": f"node:{nid}",
                    "message": f"Substantive node '{nid}' has no evidence entries.",
                }
            )
        else:
            node_ev_sources: Set[str] = set()
            for e_i, ev in enumerate(evs):
                evidence_checked += 1
                if verify_evidence_item(ev, corpus_index, f"node:{nid}.evidence[{e_i}]", errors, warnings):
                    evidence_passed += 1
                if isinstance(ev, dict) and ev.get("source_id"):
                    node_ev_sources.add(ev["source_id"])

            unique_fps = {source_fingerprints.get(s, s) for s in node_ev_sources}
            if len(unique_fps) > 1 and etype in HIGH_RISK_MERGE_TYPES:
                if not node.get("allow_cross_paper_merge_justification"):
                    errors.append(
                        {
                            "code": "HIGH_RISK_CROSS_PAPER_MERGE",
                            "target": f"node:{nid}",
                            "message": (
                                f"Node '{nid}' of high-risk type '{etype}' spans multiple independent papers "
                                f"{sorted(node_ev_sources)}. Physical samples, model instances, experimental conditions, "
                                "and numerical findings must NOT be merged across papers unless explicitly justified."
                            ),
                        }
                    )

    edge_ids: Set[str] = set()
    for idx, edge in enumerate(edges):
        if not isinstance(edge, dict):
            errors.append({"code": "INVALID_EDGE", "target": f"edges[{idx}]", "message": "Edge must be a JSON object."})
            continue
        eid = edge.get("id") or f"edge_{idx + 1}"
        if eid in edge_ids:
            errors.append({"code": "DUPLICATE_EDGE_ID", "target": f"edge:{eid}", "message": f"Duplicate edge id '{eid}'."})
        edge_ids.add(eid)

        src = edge.get("source")
        tgt = edge.get("target")
        rtype = edge.get("relation_type")

        if src not in node_by_id:
            errors.append({"code": "DANGLING_EDGE_SOURCE", "target": f"edge:{eid}", "message": f"Edge source '{src}' not in nodes."})
        if tgt not in node_by_id:
            errors.append({"code": "DANGLING_EDGE_TARGET", "target": f"edge:{eid}", "message": f"Edge target '{tgt}' not in nodes."})
        if src == tgt and src is not None:
            warnings.append({"code": "SELF_LOOP_EDGE", "target": f"edge:{eid}", "message": f"Edge '{eid}' is a self-loop on '{src}'."})

        if rtype not in ALLOWED_RELATION_TYPES:
            errors.append(
                {
                    "code": "INVALID_RELATION_TYPE",
                    "target": f"edge:{eid}",
                    "message": f"Invalid relation_type '{rtype}'. Allowed: {sorted(ALLOWED_RELATION_TYPES)}",
                }
            )

        attr_type = edge.get("attribution_type") or "author_claim"
        if attr_type not in ALLOWED_ATTRIBUTION_TYPES:
            errors.append(
                {
                    "code": "INVALID_ATTRIBUTION_TYPE",
                    "target": f"edge:{eid}",
                    "message": f"Invalid attribution_type '{attr_type}'. Allowed: {sorted(ALLOWED_ATTRIBUTION_TYPES)}",
                }
            )
        if rtype == "cites_claim" and attr_type != "cited_literature":
            warnings.append(
                {
                    "code": "CITES_CLAIM_ATTRIBUTION_MISMATCH",
                    "target": f"edge:{eid}",
                    "message": "Edge with relation_type='cites_claim' should set attribution_type='cited_literature'.",
                }
            )

        strength = edge.get("evidence_strength") or "direct"
        if strength not in ALLOWED_EVIDENCE_STRENGTH:
            errors.append(
                {
                    "code": "INVALID_EVIDENCE_STRENGTH",
                    "target": f"edge:{eid}",
                    "message": f"Invalid evidence_strength '{strength}'. Allowed: {sorted(ALLOWED_EVIDENCE_STRENGTH)}",
                }
            )

        evs = edge.get("evidence") or []
        if not isinstance(evs, list) or len(evs) == 0:
            errors.append(
                {
                    "code": "UNGROUNDED_EDGE",
                    "target": f"edge:{eid}",
                    "message": f"Edge '{eid}' ({src} -[{rtype}]-> {tgt}) has no evidence entries.",
                }
            )
        else:
            for e_i, ev in enumerate(evs):
                evidence_checked += 1
                if verify_evidence_item(ev, corpus_index, f"edge:{eid}.evidence[{e_i}]", errors, warnings):
                    evidence_passed += 1

    for idx, md in enumerate(merge_decisions):
        if not isinstance(md, dict):
            errors.append({"code": "INVALID_MERGE_DECISION", "target": f"merge_decisions[{idx}]", "message": "Must be an object."})
            continue
        cid = md.get("canonical_id")
        if cid not in node_by_id:
            errors.append(
                {
                    "code": "MERGE_TARGET_MISSING",
                    "target": f"merge_decisions[{idx}]",
                    "message": f"canonical_id '{cid}' not found in nodes.",
                }
            )
        rationale = (md.get("merge_rationale") or "").strip()
        if not rationale:
            errors.append(
                {
                    "code": "MERGE_MISSING_RATIONALE",
                    "target": f"merge_decisions[{idx}]",
                    "message": f"Merge decision for '{cid}' lacks merge_rationale.",
                }
            )
        mentions = md.get("merged_mentions") or []
        mention_sids = {m.get("source_id") for m in mentions if isinstance(m, dict) and m.get("source_id")}
        mention_fps = {source_fingerprints.get(s, s) for s in mention_sids}
        if len(mention_sids) >= 2 and len(mention_fps) < 2:
            errors.append(
                {
                    "code": "SAME_PAPER_MULTI_FORMAT_MERGE",
                    "target": f"merge_decisions[{idx}]",
                    "message": (
                        f"Merge decision for '{cid}' cites sources {sorted(mention_sids)} that share the same "
                        "DOI/source_hash. Same-paper multi-format files do NOT count as cross-paper evidence."
                    ),
                }
            )
        elif len(mention_sids) < 2 and md.get("scope", "cross_paper") == "cross_paper":
            warnings.append(
                {
                    "code": "SINGLE_SOURCE_MERGE_DECISION",
                    "target": f"merge_decisions[{idx}]",
                    "message": f"Cross-paper merge decision for '{cid}' references fewer than 2 sources.",
                }
            )
        for m_i, m in enumerate(mentions):
            if isinstance(m, dict) and m.get("paragraph_id") and m.get("quote"):
                evidence_checked += 1
                if verify_evidence_item(m, corpus_index, f"merge_decisions[{idx}].merged_mentions[{m_i}]", errors, warnings):
                    evidence_passed += 1

    for idx, dnm in enumerate(do_not_merge_conflicts):
        if not isinstance(dnm, dict):
            errors.append({"code": "INVALID_DNM_ENTRY", "target": f"do_not_merge_conflicts[{idx}]", "message": "Must be an object."})
            continue
        ea = dnm.get("entity_a")
        eb = dnm.get("entity_b")
        reason = (dnm.get("conflict_reason") or "").strip()
        if not ea or not eb:
            errors.append(
                {
                    "code": "DNM_MISSING_ENTITIES",
                    "target": f"do_not_merge_conflicts[{idx}]",
                    "message": "do_not_merge_conflicts entry must specify entity_a and entity_b.",
                }
            )
        elif ea == eb:
            errors.append(
                {
                    "code": "DNM_IDENTICAL_NODE_IDS",
                    "target": f"do_not_merge_conflicts[{idx}]",
                    "message": f"entity_a and entity_b cannot be the same node '{ea}' — conflicting objects must remain separate.",
                }
            )
        else:
            if ea not in node_by_id:
                warnings.append({"code": "DNM_ENTITY_NOT_IN_NODES", "target": f"do_not_merge_conflicts[{idx}]", "message": f"entity_a '{ea}' not found in nodes."})
            if eb not in node_by_id:
                warnings.append({"code": "DNM_ENTITY_NOT_IN_NODES", "target": f"do_not_merge_conflicts[{idx}]", "message": f"entity_b '{eb}' not found in nodes."})
        if not reason:
            errors.append(
                {
                    "code": "DNM_MISSING_REASON",
                    "target": f"do_not_merge_conflicts[{idx}]",
                    "message": "do_not_merge_conflicts entry missing conflict_reason.",
                }
            )
        for e_i, ev in enumerate(dnm.get("evidence") or []):
            evidence_checked += 1
            if verify_evidence_item(ev, corpus_index, f"do_not_merge_conflicts[{idx}].evidence[{e_i}]", errors, warnings):
                evidence_passed += 1

    for idx, ic in enumerate(kg.get("intra_source_conflicts") or []):
        if isinstance(ic, dict) and ic.get("source_id") and ic.get("paragraph_id") and ic.get("quote"):
            evidence_checked += 1
            ic_ev = {
                "source_id": ic["source_id"],
                "paragraph_id": ic["paragraph_id"],
                "location_type": ic.get("location_type", "jats_paragraph_id"),
                "quote": ic["quote"],
            }
            if verify_evidence_item(ic_ev, corpus_index, f"intra_source_conflicts[{idx}]", errors, warnings):
                evidence_passed += 1

    check_metadata_contamination(kg, corpus_index, errors, warnings)

    independent_papers = corpus_index.get("independent_paper_count", len(idx_sources))
    if independent_papers >= 2:
        covered_sids: Set[str] = set()
        for n in nodes:
            for ev in n.get("evidence") or []:
                if isinstance(ev, dict) and ev.get("source_id"):
                    covered_sids.add(ev["source_id"])
        missing_sids = set(idx_sources.keys()) - covered_sids
        if missing_sids:
            warnings.append(
                {
                    "code": "UNCOVERED_SOURCES",
                    "target": "kg",
                    "message": f"Some corpus sources have no nodes in KG: {sorted(missing_sids)}",
                }
            )
        if not do_not_merge_conflicts:
            warnings.append(
                {
                    "code": "NO_DO_NOT_MERGE_CONFLICTS_RECORDED",
                    "target": "kg",
                    "message": "Multi-paper KG has empty do_not_merge_conflicts; verify whether shared terminology hides distinct samples/conditions.",
                }
            )

    return {
        "valid": len(errors) == 0,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "summary": {
            "nodes_count": len(nodes),
            "edges_count": len(edges),
            "merge_decisions_count": len(merge_decisions),
            "do_not_merge_conflicts_count": len(do_not_merge_conflicts),
            "evidence_checked": evidence_checked,
            "evidence_passed": evidence_passed,
            "errors_count": len(errors),
            "warnings_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }


def merge_incremental_kg(
    base_kg: Dict[str, Any],
    new_draft: Dict[str, Any],
    corpus_index: Dict[str, Any],
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Incrementally merge new_draft into base_kg while strictly preserving all existing node IDs."""
    merged = copy.deepcopy(base_kg)
    merged.setdefault("sources", {})
    merged.setdefault("nodes", [])
    merged.setdefault("edges", [])
    merged.setdefault("merge_decisions", [])
    merged.setdefault("do_not_merge_conflicts", [])
    merged.setdefault("unreported", [])
    merged.setdefault("intra_source_conflicts", [])
    merged.setdefault("change_records", [])

    existing_node_map: Dict[str, Dict[str, Any]] = {n["id"]: n for n in merged["nodes"] if isinstance(n, dict) and n.get("id")}
    preserved_ids = sorted(existing_node_map.keys())
    existing_edge_ids: Set[str] = {e["id"] for e in merged["edges"] if isinstance(e, dict) and e.get("id")}
    existing_sources = set(merged["sources"].keys())

    added_sources: List[str] = []
    for sid, smeta in (corpus_index.get("sources") or {}).items():
        if sid not in merged["sources"]:
            merged["sources"][sid] = {
                "source_id": sid,
                "role": smeta.get("role", "additional"),
                "doi": smeta.get("doi", ""),
                "title": smeta.get("title", ""),
                "authors": smeta.get("authors", []),
                "license": smeta.get("license", ""),
                "source_hash": smeta.get("source_hash", ""),
            }
            if sid not in existing_sources:
                added_sources.append(sid)

    added_nodes: List[str] = []
    updated_existing_nodes: List[str] = []
    for n in new_draft.get("nodes") or []:
        nid = n.get("id")
        if not nid:
            continue
        if nid in existing_node_map:
            target = existing_node_map[nid]
            target.setdefault("aliases", [])
            for a in n.get("aliases") or []:
                if a not in target["aliases"]:
                    target["aliases"].append(a)
            target.setdefault("source_ids", [])
            for s in n.get("source_ids") or []:
                if s not in target["source_ids"]:
                    target["source_ids"].append(s)
            target.setdefault("evidence", [])
            existing_ev_keys = {(e.get("source_id"), e.get("paragraph_id"), e.get("quote")) for e in target["evidence"]}
            for ev in n.get("evidence") or []:
                ek = (ev.get("source_id"), ev.get("paragraph_id"), ev.get("quote"))
                if ek not in existing_ev_keys:
                    target["evidence"].append(ev)
                    existing_ev_keys.add(ek)
            if n.get("mentions"):
                target.setdefault("mentions", []).extend(n["mentions"])
            updated_existing_nodes.append(nid)
        else:
            merged["nodes"].append(copy.deepcopy(n))
            existing_node_map[nid] = merged["nodes"][-1]
            added_nodes.append(nid)

    added_edges: List[str] = []
    for e in new_draft.get("edges") or []:
        eid = e.get("id")
        if not eid:
            eid = f"edge_inc_{len(merged['edges']) + 1}"
            e = dict(e)
            e["id"] = eid
        if eid in existing_edge_ids:
            eid = f"{eid}_inc_{len(merged['edges']) + 1}"
            e = dict(e)
            e["id"] = eid
        merged["edges"].append(copy.deepcopy(e))
        existing_edge_ids.add(eid)
        added_edges.append(eid)

    new_merges = new_draft.get("merge_decisions") or []
    merged["merge_decisions"].extend(copy.deepcopy(new_merges))

    new_conflicts = new_draft.get("do_not_merge_conflicts") or []
    merged["do_not_merge_conflicts"].extend(copy.deepcopy(new_conflicts))

    for u in new_draft.get("unreported") or []:
        if u not in merged["unreported"]:
            merged["unreported"].append(u)
    for ic in new_draft.get("intra_source_conflicts") or []:
        if ic not in merged["intra_source_conflicts"]:
            merged["intra_source_conflicts"].append(ic)

    change_record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "operation": "incremental_update",
        "preserved_node_ids_count": len(preserved_ids),
        "preserved_node_ids": preserved_ids,
        "added_sources": added_sources,
        "added_nodes": added_nodes,
        "updated_existing_nodes": updated_existing_nodes,
        "added_edges": added_edges,
        "added_merge_decisions_count": len(new_merges),
        "added_do_not_merge_conflicts_count": len(new_conflicts),
    }
    merged["change_records"].append(change_record)
    return merged, change_record


def export_graphml(kg: Dict[str, Any], out_path: Path) -> None:
    ns = "http://graphml.graphdrawing.org/xmlns"
    ET.register_namespace("", ns)
    root = ET.Element(f"{{{ns}}}graphml")

    keys = [
        ("n_label", "node", "label", "string"),
        ("n_type", "node", "entity_type", "string"),
        ("n_sources", "node", "source_ids", "string"),
        ("n_aliases", "node", "aliases", "string"),
        ("n_evidence", "node", "evidence_summary", "string"),
        ("e_rel", "edge", "relation_type", "string"),
        ("e_attr", "edge", "attribution_type", "string"),
        ("e_str", "edge", "evidence_strength", "string"),
        ("e_cond", "edge", "conditions", "string"),
        ("e_evidence", "edge", "evidence_summary", "string"),
    ]
    for kid, for_what, attr_name, attr_type in keys:
        ET.SubElement(
            root,
            f"{{{ns}}}key",
            {"id": kid, "for": for_what, "attr.name": attr_name, "attr.type": attr_type},
        )

    graph = ET.SubElement(root, f"{{{ns}}}graph", {"id": "literature_kg", "edgedefault": "directed"})

    for node in kg.get("nodes") or []:
        nel = ET.SubElement(graph, f"{{{ns}}}node", {"id": str(node["id"])})
        sids = sorted({ev.get("source_id", "") for ev in (node.get("evidence") or []) if ev.get("source_id")})
        ev_str = "; ".join(
            f"{ev.get('source_id')}:{ev.get('paragraph_id')}" for ev in (node.get("evidence") or [])[:5]
        )
        for kid, val in [
            ("n_label", str(node.get("label", ""))),
            ("n_type", str(node.get("entity_type", ""))),
            ("n_sources", ",".join(sids)),
            ("n_aliases", ",".join(node.get("aliases") or [])),
            ("n_evidence", ev_str),
        ]:
            d = ET.SubElement(nel, f"{{{ns}}}data", {"key": kid})
            d.text = val

    for idx, edge in enumerate(kg.get("edges") or [], start=1):
        eel = ET.SubElement(
            graph,
            f"{{{ns}}}edge",
            {
                "id": str(edge.get("id") or f"e{idx}"),
                "source": str(edge["source"]),
                "target": str(edge["target"]),
            },
        )
        ev_str = "; ".join(
            f"{ev.get('source_id')}:{ev.get('paragraph_id')}" for ev in (edge.get("evidence") or [])[:5]
        )
        for kid, val in [
            ("e_rel", str(edge.get("relation_type", ""))),
            ("e_attr", str(edge.get("attribution_type", "author_claim"))),
            ("e_str", str(edge.get("evidence_strength", "direct"))),
            ("e_cond", str(edge.get("conditions", ""))),
            ("e_evidence", ev_str),
        ]:
            d = ET.SubElement(eel, f"{{{ns}}}data", {"key": kid})
            d.text = val

    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tree.write(out_path, encoding="utf-8", xml_declaration=True)


def export_jsonld(kg: Dict[str, Any], out_path: Path) -> None:
    graph_items: List[Dict[str, Any]] = []
    for n in kg.get("nodes") or []:
        graph_items.append(
            {
                "@id": f"kg:node/{n['id']}",
                "@type": f"kg:{n.get('entity_type', 'Entity')}",
                "rdfs:label": n.get("label", ""),
                "kg:aliases": n.get("aliases") or [],
                "kg:evidence": n.get("evidence") or [],
            }
        )
    for e in kg.get("edges") or []:
        graph_items.append(
            {
                "@id": f"kg:edge/{e.get('id', '')}",
                "@type": "kg:Statement",
                "rdf:subject": {"@id": f"kg:node/{e['source']}"},
                "rdf:predicate": f"kg:{e.get('relation_type', 'related_to')}",
                "rdf:object": {"@id": f"kg:node/{e['target']}"},
                "kg:attributionType": e.get("attribution_type", "author_claim"),
                "kg:evidenceStrength": e.get("evidence_strength", "direct"),
                "kg:conditions": e.get("conditions", ""),
                "kg:evidence": e.get("evidence") or [],
            }
        )
    doc = {
        "@context": {
            "kg": "https://example.org/literature-kg#",
            "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
            "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
        },
        "@graph": graph_items,
    }
    save_json(out_path, doc)


def sanitize_mermaid_id(raw: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_]", "_", raw)


def export_mermaid(kg: Dict[str, Any], out_path: Path, max_edges: int = 45) -> None:
    lines: List[str] = ["graph LR"]
    node_map = {n["id"]: n for n in (kg.get("nodes") or [])}
    for n in (kg.get("nodes") or [])[:40]:
        mid = sanitize_mermaid_id(n["id"])
        label = str(n.get("label", n["id"])).replace('"', "'")
        etype = n.get("entity_type", "")
        lines.append(f'  {mid}["{label} ({etype})"]')
    for e in (kg.get("edges") or [])[:max_edges]:
        if e["source"] in node_map and e["target"] in node_map:
            s = sanitize_mermaid_id(e["source"])
            t = sanitize_mermaid_id(e["target"])
            rel = str(e.get("relation_type", "")).replace('"', "'")
            lines.append(f"  {s} -->|{rel}| {t}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def assemble_result_json(
    kg: Dict[str, Any],
    validation: Dict[str, Any],
    corpus_index: Dict[str, Any],
    output_dir: Path,
    query_results: Optional[Dict[str, Any]] = None,
    case_json_path: Optional[Path] = None,
) -> Dict[str, Any]:
    case_id = corpus_index.get("case_metadata", {}).get("case_id") or ""
    contract_fields: Dict[str, Any] = {}
    if case_json_path and case_json_path.exists():
        cdata = load_json(case_json_path)
        if isinstance(cdata, dict):
            case_id = cdata.get("case_id") or cdata.get("id") or case_id
            oc = cdata.get("output_contract")
            if isinstance(oc, dict):
                for k, v in oc.items():
                    contract_fields[k] = v

    queries_list = (query_results or {}).get("queries") or []
    status = "success" if validation["valid"] and len(queries_list) >= 3 else "partial"
    if not validation["valid"]:
        status = "partial"

    result: Dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "location_policy": corpus_index.get("location_policy", "jats_paragraph_id"),
        "sources": kg.get("sources") or corpus_index.get("sources") or {},
        "kg_summary": {
            "nodes_count": len(kg.get("nodes") or []),
            "edges_count": len(kg.get("edges") or []),
            "merge_decisions_count": len(kg.get("merge_decisions") or []),
            "do_not_merge_conflicts_count": len(kg.get("do_not_merge_conflicts") or []),
            "validation_valid": validation["valid"],
            "validation_errors_count": validation["summary"]["errors_count"],
            "validation_warnings_count": validation["summary"]["warnings_count"],
            "queries_executed_count": len(queries_list),
        },
        "merge_decisions": kg.get("merge_decisions") or [],
        "do_not_merge_conflicts": kg.get("do_not_merge_conflicts") or [],
        "queries": queries_list,
        "uncertainty": {
            "unreported": kg.get("unreported") or [],
            "intra_source_conflicts": kg.get("intra_source_conflicts") or [],
            "corpus_warnings": corpus_index.get("warnings") or [],
            "limitations": [
                "No unprovided image pixels, supplementary attachments, or raw underlying experimental/clinical datasets were inferred.",
                "Locations use JATS paragraph IDs from the provided corpus rather than fabricated PDF page numbers.",
            ],
        },
        "change_records": kg.get("change_records") or [],
        "artifacts": {
            "kg_json": str(output_dir / "kg.json"),
            "kg_graphml": str(output_dir / "kg.graphml"),
            "kg_jsonld": str(output_dir / "kg.jsonld"),
            "kg_mermaid": str(output_dir / "kg_overview.mmd"),
            "validation_report": str(output_dir / "validation_report.json"),
            "query_results_json": str(output_dir / "query_results.json") if query_results else None,
            "query_results_md": str(output_dir / "query_results.md") if query_results else None,
        },
    }

    for k, v in contract_fields.items():
        if k not in result:
            result[k] = v

    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build, incrementally update, validate, and export Literature Knowledge Graph."
    )
    parser.add_argument("--corpus-index", required=True, help="Path to corpus_index.json from ingest_corpus.py.")
    parser.add_argument("--draft", required=True, help="Path to KG draft JSON.")
    parser.add_argument("--base-kg", default=None, help="Optional existing kg.json for incremental update.")
    parser.add_argument("--output-dir", required=True, help="Directory to write kg.json, GraphML, JSON-LD, Mermaid, validation_report.json.")
    parser.add_argument("--query-results", default=None, help="Optional query_results.json to embed in Harbor result.json.")
    parser.add_argument("--case-json", default=None, help="Optional /input/case.json for Harbor result.json contract fields.")
    parser.add_argument("--emit-result-json", default=None, help="Optional path to write Harbor-compliant result.json.")
    parser.add_argument("--allow-invalid-export", action="store_true", help="Still write export files even if validation has errors.")
    args = parser.parse_args()

    corpus_index = load_json(Path(args.corpus_index))
    draft = load_json(Path(args.draft))
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    if args.base_kg:
        base_kg = load_json(Path(args.base_kg))
        kg, _ = merge_incremental_kg(base_kg, draft, corpus_index)
    else:
        kg = copy.deepcopy(draft)
        if not kg.get("sources"):
            kg["sources"] = {
                sid: {
                    "source_id": sid,
                    "role": m.get("role", ""),
                    "doi": m.get("doi", ""),
                    "title": m.get("title", ""),
                    "authors": m.get("authors", []),
                    "license": m.get("license", ""),
                    "source_hash": m.get("source_hash", ""),
                }
                for sid, m in (corpus_index.get("sources") or {}).items()
            }
        kg.setdefault("schema_version", "1.0.0")
        kg.setdefault("merge_decisions", [])
        kg.setdefault("do_not_merge_conflicts", [])
        kg.setdefault("unreported", [])
        kg.setdefault("intra_source_conflicts", [])
        kg.setdefault("change_records", [])

    validation = validate_kg(kg, corpus_index)
    save_json(output_dir / "validation_report.json", validation)

    if validation["valid"] or args.allow_invalid_export:
        save_json(output_dir / "kg.json", kg)
        export_graphml(kg, output_dir / "kg.graphml")
        export_jsonld(kg, output_dir / "kg.jsonld")
        export_mermaid(kg, output_dir / "kg_overview.mmd")

    if args.emit_result_json:
        qres = load_json(Path(args.query_results)) if args.query_results and Path(args.query_results).exists() else None
        case_path = Path(args.case_json) if args.case_json else None
        res_obj = assemble_result_json(kg, validation, corpus_index, output_dir, query_results=qres, case_json_path=case_path)
        save_json(Path(args.emit_result_json).resolve(), res_obj)

    print(json.dumps(validation["summary"], ensure_ascii=False, indent=2))
    return 0 if validation["valid"] else 2


if __name__ == "__main__":
    sys.exit(main())
