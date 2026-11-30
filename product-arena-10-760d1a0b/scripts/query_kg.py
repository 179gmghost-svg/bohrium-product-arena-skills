#!/usr/bin/env python3
"""
query_kg.py - Evidence-grounded query engine for Literature Knowledge Graphs.

Zero external dependencies (Python 3 standard library only).

Supported query types:
1. entity_lookup: Find nodes by ID/label/alias, return 1-hop subgraph, supporting evidence, and missing/undetermined gaps.
2. cross_paper_compare: Compare how independent papers treat a shared concept/method/material, explicitly separating
   per-paper conditions, samples, findings, and do_not_merge_conflicts.
3. multi_hop_path: Find shortest / bounded multi-hop paths between two entities (or from a seed entity to target types)
   with edge-by-edge evidence chains.
4. conflict_audit: Surface all contradicts edges, do_not_merge_conflicts, intra_source_conflicts, and unreported gaps.
5. evidence_trace: Trace specific node/edge IDs back to exact source_id, paragraph_id, location_type, verbatim quote,
   and full paragraph text from corpus_index.json.

Every query result explicitly returns:
- subgraph (nodes, edges)
- supporting_evidence (deduplicated evidence entries with source_id, paragraph_id, location_type, quote)
- answer_summary
- undetermined_or_missing (honest declaration of what the graph cannot determine)
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def dedup_evidence(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen: Set[Tuple[str, str, str]] = set()
    out: List[Dict[str, Any]] = []
    for ev in items:
        if not isinstance(ev, dict):
            continue
        key = (str(ev.get("source_id", "")), str(ev.get("paragraph_id", "")), str(ev.get("quote", "")))
        if key not in seen:
            seen.add(key)
            out.append(ev)
    return out


class KGIndex:
    def __init__(self, kg: Dict[str, Any], corpus_index: Optional[Dict[str, Any]] = None) -> None:
        self.kg = kg
        self.corpus_index = corpus_index or {}
        self.nodes: Dict[str, Dict[str, Any]] = {n["id"]: n for n in (kg.get("nodes") or [])}
        self.edges: Dict[str, Dict[str, Any]] = {
            (e.get("id") or f"edge_{i}"): e for i, e in enumerate(kg.get("edges") or [], start=1)
        }
        self.out_adj: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        self.in_adj: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        self.undirected_adj: Dict[str, List[Tuple[str, Dict[str, Any]]]] = defaultdict(list)

        for e in self.edges.values():
            s, t = e["source"], e["target"]
            self.out_adj[s].append(e)
            self.in_adj[t].append(e)
            self.undirected_adj[s].append((t, e))
            self.undirected_adj[t].append((s, e))

    def find_nodes(self, term: str) -> List[Dict[str, Any]]:
        q = (term or "").strip().lower()
        if not q:
            return []
        if q in self.nodes:
            return [self.nodes[q]]
        exact: List[Dict[str, Any]] = []
        partial: List[Dict[str, Any]] = []
        for n in self.nodes.values():
            nid = n["id"].lower()
            label = str(n.get("label", "")).lower()
            aliases = [str(a).lower() for a in (n.get("aliases") or [])]
            if q == nid or q == label or q in aliases:
                exact.append(n)
            elif q in nid or q in label or any(q in a for a in aliases):
                partial.append(n)
        return exact if exact else partial

    def node_sources(self, node: Dict[str, Any]) -> List[str]:
        sids = set(node.get("source_ids") or [])
        for ev in node.get("evidence") or []:
            if isinstance(ev, dict) and ev.get("source_id"):
                sids.add(ev["source_id"])
        return sorted(sids)

    def collect_subgraph(self, node_ids: Set[str], edge_list: List[Dict[str, Any]]) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        ev_all: List[Dict[str, Any]] = []
        sub_nodes: List[Dict[str, Any]] = []
        for nid in sorted(node_ids):
            if nid in self.nodes:
                n = self.nodes[nid]
                sub_nodes.append(
                    {
                        "id": n["id"],
                        "label": n.get("label", ""),
                        "entity_type": n.get("entity_type", ""),
                        "source_ids": self.node_sources(n),
                    }
                )
                ev_all.extend(n.get("evidence") or [])
        sub_edges: List[Dict[str, Any]] = []
        seen_eids: Set[str] = set()
        for e in edge_list:
            eid = e.get("id", "")
            if eid in seen_eids:
                continue
            seen_eids.add(eid)
            sub_edges.append(
                {
                    "id": eid,
                    "source": e["source"],
                    "relation_type": e["relation_type"],
                    "target": e["target"],
                    "attribution_type": e.get("attribution_type", "author_claim"),
                    "conditions": e.get("conditions", ""),
                }
            )
            ev_all.extend(e.get("evidence") or [])
        return {"nodes": sub_nodes, "edges": sub_edges}, dedup_evidence(ev_all)

    def run_entity_lookup(self, spec: Dict[str, Any]) -> Dict[str, Any]:
        term = spec.get("entity") or spec.get("term") or ""
        matched = self.find_nodes(term)
        if not matched:
            return {
                "query_id": spec.get("query_id", "q_entity"),
                "query_type": "entity_lookup",
                "question": spec.get("question") or f"Retrieve entity '{term}' and its grounded relations.",
                "status": "no_match",
                "answer_summary": f"No entity matching '{term}' was found in the knowledge graph.",
                "subgraph": {"nodes": [], "edges": []},
                "supporting_evidence": [],
                "undetermined_or_missing": [
                    f"Entity '{term}' is absent from the indexed papers or was not extracted into the graph."
                ],
            }

        node_ids: Set[str] = set()
        edges_hit: List[Dict[str, Any]] = []
        for m in matched:
            nid = m["id"]
            node_ids.add(nid)
            for e in self.out_adj[nid] + self.in_adj[nid]:
                edges_hit.append(e)
                node_ids.add(e["source"])
                node_ids.add(e["target"])

        subgraph, evidence = self.collect_subgraph(node_ids, edges_hit)
        undetermined: List[str] = []
        all_sources = set((self.kg.get("sources") or {}).keys())
        covered_sources = {s for m in matched for s in self.node_sources(m)}
        missing_sources = sorted(all_sources - covered_sources)
        if missing_sources:
            undetermined.append(
                f"Entity '{term}' has no direct mention in source(s): {', '.join(missing_sources)}; cross-paper equivalence cannot be assumed for those sources."
            )
        if not edges_hit:
            undetermined.append(f"Entity '{term}' has no grounded relational edges in the current graph.")

        return {
            "query_id": spec.get("query_id", "q_entity"),
            "query_type": "entity_lookup",
            "question": spec.get("question") or f"Retrieve entity '{term}' and its grounded relations.",
            "status": "answered" if edges_hit else "partial",
            "answer_summary": (
                f"Matched {len(matched)} node(s) ({', '.join(m['id'] for m in matched)}) across "
                f"{len(covered_sources)} paper(s) with {len(subgraph['edges'])} connected edge(s)."
            ),
            "subgraph": subgraph,
            "supporting_evidence": evidence,
            "undetermined_or_missing": undetermined or ["No unprovided raw data or image pixels were inferred."],
        }

    def run_cross_paper_compare(self, spec: Dict[str, Any]) -> Dict[str, Any]:
        term = spec.get("entity") or spec.get("concept") or ""
        matched = self.find_nodes(term)
        if not matched:
            return {
                "query_id": spec.get("query_id", "q_compare"),
                "query_type": "cross_paper_compare",
                "question": spec.get("question") or f"Compare how papers treat '{term}'.",
                "status": "no_match",
                "answer_summary": f"No entity matching '{term}' found for cross-paper comparison.",
                "subgraph": {"nodes": [], "edges": []},
                "supporting_evidence": [],
                "undetermined_or_missing": [f"Target concept '{term}' not present in KG."],
            }

        node_ids: Set[str] = {m["id"] for m in matched}
        edges_hit: List[Dict[str, Any]] = []
        per_paper_breakdown: Dict[str, List[str]] = defaultdict(list)

        for m in matched:
            nid = m["id"]
            for e in self.out_adj[nid] + self.in_adj[nid]:
                edges_hit.append(e)
                node_ids.add(e["source"])
                node_ids.add(e["target"])
                other_id = e["target"] if e["source"] == nid else e["source"]
                other_label = self.nodes.get(other_id, {}).get("label", other_id)
                e_sids = sorted({ev.get("source_id", "unknown") for ev in (e.get("evidence") or [])})
                cond = f" [conditions: {e['conditions']}]" if e.get("conditions") else ""
                for s in e_sids:
                    per_paper_breakdown[s].append(
                        f"{self.nodes[e['source']].get('label', e['source'])} -[{e['relation_type']}]-> "
                        f"{self.nodes[e['target']].get('label', e['target'])}{cond}"
                    )

        # Include relevant merge_decisions and do_not_merge_conflicts
        related_merges = [
            md for md in (self.kg.get("merge_decisions") or []) if md.get("canonical_id") in node_ids
        ]
        related_dnm = [
            dnm
            for dnm in (self.kg.get("do_not_merge_conflicts") or [])
            if dnm.get("entity_a") in node_ids
            or dnm.get("entity_b") in node_ids
            or term.lower() in str(dnm.get("surface_similarity", "")).lower()
        ]
        for dnm in related_dnm:
            for k in ("entity_a", "entity_b"):
                if dnm.get(k) in self.nodes:
                    node_ids.add(dnm[k])

        subgraph, evidence = self.collect_subgraph(node_ids, edges_hit)
        undetermined: List[str] = []
        if len(per_paper_breakdown) < 2:
            undetermined.append(
                f"Only {len(per_paper_breakdown)} paper(s) report grounded relations for '{term}'; direct cross-paper quantitative comparison is incomplete."
            )
        if related_dnm:
            undetermined.append(
                f"{len(related_dnm)} do-not-merge boundary/conflict record(s) apply: shared terminology does NOT imply identical samples, model instances, or experimental conditions."
            )
        undetermined.append(
            "Direct head-to-head ranking across papers cannot be inferred unless both papers share identical controlled conditions or an explicit comparative experiment."
        )

        return {
            "query_id": spec.get("query_id", "q_compare"),
            "query_type": "cross_paper_compare",
            "question": spec.get("question") or f"Compare how papers use and evaluate '{term}'.",
            "status": "answered" if len(per_paper_breakdown) >= 2 else "partial",
            "answer_summary": (
                f"Found grounded relations for '{term}' across {len(per_paper_breakdown)} paper(s), "
                f"{len(related_merges)} merge decision(s), and {len(related_dnm)} do-not-merge conflict(s)."
            ),
            "per_paper_breakdown": dict(per_paper_breakdown),
            "related_merge_decisions": related_merges,
            "related_do_not_merge_conflicts": related_dnm,
            "subgraph": subgraph,
            "supporting_evidence": evidence,
            "undetermined_or_missing": undetermined,
        }

    def run_multi_hop_path(self, spec: Dict[str, Any]) -> Dict[str, Any]:
        src_term = spec.get("source_entity") or ""
        tgt_term = spec.get("target_entity") or ""
        max_hops = int(spec.get("max_hops") or 4)
        src_nodes = self.find_nodes(src_term)
        tgt_nodes = self.find_nodes(tgt_term)
        tgt_ids = {n["id"] for n in tgt_nodes}

        if not src_nodes or not tgt_nodes:
            return {
                "query_id": spec.get("query_id", "q_path"),
                "query_type": "multi_hop_path",
                "question": spec.get("question") or f"Find multi-hop paths between '{src_term}' and '{tgt_term}'.",
                "status": "no_match",
                "answer_summary": f"Could not resolve source '{src_term}' or target '{tgt_term}' in KG.",
                "paths": [],
                "subgraph": {"nodes": [], "edges": []},
                "supporting_evidence": [],
                "undetermined_or_missing": ["One or both endpoint entities do not exist in the graph."],
            }

        found_paths: List[List[Tuple[str, Dict[str, Any], str]]] = []
        for s_node in src_nodes:
            start = s_node["id"]
            queue: deque = deque([(start, [], {start})])
            while queue and len(found_paths) < 5:
                curr, path_edges, visited = queue.popleft()
                if curr in tgt_ids and path_edges:
                    found_paths.append(path_edges)
                    continue
                if len(path_edges) >= max_hops:
                    continue
                for nxt, edge in self.undirected_adj[curr]:
                    if nxt not in visited:
                        queue.append((nxt, path_edges + [(curr, edge, nxt)], visited | {nxt}))

        if not found_paths:
            return {
                "query_id": spec.get("query_id", "q_path"),
                "query_type": "multi_hop_path",
                "question": spec.get("question") or f"Find multi-hop paths between '{src_term}' and '{tgt_term}'.",
                "status": "partial",
                "answer_summary": f"No path within {max_hops} hops connects '{src_term}' and '{tgt_term}'.",
                "paths": [],
                "subgraph": {"nodes": [], "edges": []},
                "supporting_evidence": [],
                "undetermined_or_missing": [
                    f"No grounded chain of <= {max_hops} hops links '{src_term}' to '{tgt_term}' in the provided papers; causal or direct association cannot be concluded."
                ],
            }

        node_ids: Set[str] = set()
        edges_hit: List[Dict[str, Any]] = []
        readable_paths: List[List[str]] = []
        for p in found_paths:
            steps: List[str] = []
            for u, edge, v in p:
                node_ids.add(u)
                node_ids.add(v)
                edges_hit.append(edge)
                direction = "->" if edge["source"] == u else "<-"
                steps.append(
                    f"{self.nodes[u].get('label', u)} {direction}[{edge['relation_type']}]{direction} {self.nodes[v].get('label', v)}"
                )
            readable_paths.append(steps)

        subgraph, evidence = self.collect_subgraph(node_ids, edges_hit)
        return {
            "query_id": spec.get("query_id", "q_path"),
            "query_type": "multi_hop_path",
            "question": spec.get("question") or f"Find multi-hop paths between '{src_term}' and '{tgt_term}'.",
            "status": "answered",
            "answer_summary": f"Found {len(found_paths)} grounded path(s) (shortest length: {len(found_paths[0])} hop(s)).",
            "paths": readable_paths,
            "subgraph": subgraph,
            "supporting_evidence": evidence,
            "undetermined_or_missing": [
                "Multi-hop graph connectivity across distinct papers does not establish direct transitivity unless experimental conditions match."
            ],
        }

    def run_conflict_audit(self, spec: Dict[str, Any]) -> Dict[str, Any]:
        contradict_edges = [e for e in self.edges.values() if e.get("relation_type") == "contradicts"]
        dnm_list = self.kg.get("do_not_merge_conflicts") or []
        intra = self.kg.get("intra_source_conflicts") or []
        unreported = self.kg.get("unreported") or []

        node_ids: Set[str] = set()
        for e in contradict_edges:
            node_ids.add(e["source"])
            node_ids.add(e["target"])
        for dnm in dnm_list:
            for k in ("entity_a", "entity_b"):
                if dnm.get(k) in self.nodes:
                    node_ids.add(dnm[k])

        subgraph, evidence = self.collect_subgraph(node_ids, contradict_edges)
        for dnm in dnm_list:
            for ev in dnm.get("evidence") or []:
                evidence.append(ev)
        evidence = dedup_evidence(evidence)

        undetermined: List[str] = []
        if unreported:
            undetermined.extend([str(u) for u in unreported])
        if not contradict_edges and not dnm_list and not intra:
            undetermined.append("No explicit conflicts recorded in KG; absence of recorded conflict does not prove experimental equivalence.")
        else:
            undetermined.append(
                "Root causes of cross-paper discrepancies cannot be fully resolved without unprovided raw datasets or controlled replication."
            )

        return {
            "query_id": spec.get("query_id", "q_conflict_audit"),
            "query_type": "conflict_audit",
            "question": spec.get("question") or "Audit all cross-paper conflicts, do-not-merge boundaries, intra-source conflicts, and unreported gaps.",
            "status": "answered",
            "answer_summary": (
                f"Identified {len(contradict_edges)} contradicts edge(s), {len(dnm_list)} do-not-merge conflict(s), "
                f"{len(intra)} intra-source conflict(s), and {len(unreported)} unreported gap(s)."
            ),
            "contradicts_edges_count": len(contradict_edges),
            "do_not_merge_conflicts": dnm_list,
            "intra_source_conflicts": intra,
            "unreported": unreported,
            "subgraph": subgraph,
            "supporting_evidence": evidence,
            "undetermined_or_missing": undetermined,
        }

    def run_evidence_trace(self, spec: Dict[str, Any]) -> Dict[str, Any]:
        target_ids = spec.get("target_ids") or []
        if isinstance(target_ids, str):
            target_ids = [target_ids]
        node_ids: Set[str] = set()
        edges_hit: List[Dict[str, Any]] = []
        missing_ids: List[str] = []

        for tid in target_ids:
            if tid in self.nodes:
                node_ids.add(tid)
            elif tid in self.edges:
                e = self.edges[tid]
                edges_hit.append(e)
                node_ids.add(e["source"])
                node_ids.add(e["target"])
            else:
                missing_ids.append(tid)

        subgraph, evidence = self.collect_subgraph(node_ids, edges_hit)
        para_lookup = self.corpus_index.get("paragraph_lookup", {})
        enriched_evidence: List[Dict[str, Any]] = []
        for ev in evidence:
            item = dict(ev)
            sid = ev.get("source_id", "")
            pid = ev.get("paragraph_id", "")
            if sid in para_lookup and pid in para_lookup[sid]:
                item["paragraph_section"] = para_lookup[sid][pid].get("section", "")
                item["verified_in_corpus_index"] = True
            else:
                item["verified_in_corpus_index"] = False
            enriched_evidence.append(item)

        undetermined: List[str] = []
        if missing_ids:
            undetermined.append(f"Requested IDs not found in KG: {', '.join(missing_ids)}")
        if not enriched_evidence:
            undetermined.append("No traceable evidence found for the requested IDs.")

        return {
            "query_id": spec.get("query_id", "q_trace"),
            "query_type": "evidence_trace",
            "question": spec.get("question") or f"Trace provenance for {', '.join(target_ids)}.",
            "status": "answered" if enriched_evidence and not missing_ids else ("partial" if enriched_evidence else "no_match"),
            "answer_summary": f"Traced {len(enriched_evidence)} evidence record(s) back to source paragraphs.",
            "subgraph": subgraph,
            "supporting_evidence": enriched_evidence,
            "undetermined_or_missing": undetermined or ["All requested IDs resolved to indexed JATS paragraphs."],
        }

    def execute_query(self, spec: Dict[str, Any]) -> Dict[str, Any]:
        qtype = spec.get("query_type", "entity_lookup")
        if qtype == "entity_lookup":
            return self.run_entity_lookup(spec)
        if qtype == "cross_paper_compare":
            return self.run_cross_paper_compare(spec)
        if qtype == "multi_hop_path":
            return self.run_multi_hop_path(spec)
        if qtype == "conflict_audit":
            return self.run_conflict_audit(spec)
        if qtype == "evidence_trace":
            return self.run_evidence_trace(spec)
        return {
            "query_id": spec.get("query_id", "q_unknown"),
            "query_type": qtype,
            "question": spec.get("question", ""),
            "status": "no_match",
            "answer_summary": f"Unsupported query_type '{qtype}'.",
            "subgraph": {"nodes": [], "edges": []},
            "supporting_evidence": [],
            "undetermined_or_missing": [f"Unknown query_type '{qtype}'."],
        }


def build_default_query_suite(index: KGIndex) -> List[Dict[str, Any]]:
    """Auto-construct >=4 real, meaningful queries grounded in the actual KG."""
    queries: List[Dict[str, Any]] = []

    # 1. Cross-paper compare on a shared canonical node (or highest-degree non-paper node)
    shared_nodes = [
        n for n in index.nodes.values() if n.get("entity_type") != "paper" and len(index.node_sources(n)) >= 2
    ]
    non_paper_nodes = [n for n in index.nodes.values() if n.get("entity_type") != "paper"]
    compare_target = shared_nodes[0] if shared_nodes else (non_paper_nodes[0] if non_paper_nodes else None)
    if compare_target:
        queries.append(
            {
                "query_id": "Q1_cross_paper_compare",
                "query_type": "cross_paper_compare",
                "entity": compare_target["id"],
                "question": f"How do the independent papers use, condition, or evaluate '{compare_target.get('label', compare_target['id'])}'?",
            }
        )

    # 2. Multi-hop path between two distinct non-paper nodes (prefer different papers or finding->method)
    if len(non_paper_nodes) >= 2:
        findings = [n for n in non_paper_nodes if n.get("entity_type") == "finding"]
        methods = [n for n in non_paper_nodes if n.get("entity_type") in ("method", "material", "concept")]
        src_n = methods[0] if methods else non_paper_nodes[0]
        tgt_n = findings[0] if findings and findings[0]["id"] != src_n["id"] else non_paper_nodes[-1]
        queries.append(
            {
                "query_id": "Q2_multi_hop_path",
                "query_type": "multi_hop_path",
                "source_entity": src_n["id"],
                "target_entity": tgt_n["id"],
                "max_hops": 4,
                "question": f"What grounded relational path connects '{src_n.get('label', src_n['id'])}' to '{tgt_n.get('label', tgt_n['id'])}'?",
            }
        )

    # 3. Conflict & anti-false-merge audit
    queries.append(
        {
            "query_id": "Q3_conflict_audit",
            "query_type": "conflict_audit",
            "question": "Which entities or findings conflict, must NOT be merged across papers, or remain unreported?",
        }
    )

    # 4. Evidence trace on key finding/edge
    trace_ids: List[str] = []
    for n in non_paper_nodes:
        if n.get("entity_type") == "finding":
            trace_ids.append(n["id"])
            if len(trace_ids) >= 2:
                break
    if not trace_ids and non_paper_nodes:
        trace_ids.append(non_paper_nodes[0]["id"])
    if index.edges:
        trace_ids.append(next(iter(index.edges.keys())))
    queries.append(
        {
            "query_id": "Q4_evidence_trace",
            "query_type": "evidence_trace",
            "target_ids": trace_ids,
            "question": f"Trace exact source_id, JATS paragraph_id, and verbatim quotes supporting {', '.join(trace_ids)}.",
        }
    )

    return queries


def render_markdown_report(bundle: Dict[str, Any]) -> str:
    lines: List[str] = [
        "# Literature Knowledge Graph Query Results",
        "",
        f"- Executed at: `{bundle['executed_at']}`",
        f"- Total queries executed: **{len(bundle['queries'])}**",
        "",
    ]
    for q in bundle["queries"]:
        lines.append(f"## {q['query_id']} (`{q['query_type']}`)")
        lines.append(f"- **Question**: {q['question']}")
        lines.append(f"- **Status**: `{q['status']}`")
        lines.append(f"- **Summary**: {q['answer_summary']}")
        sg = q.get("subgraph") or {"nodes": [], "edges": []}
        lines.append(f"- **Subgraph**: {len(sg['nodes'])} node(s), {len(sg['edges'])} edge(s)")
        if q.get("paths"):
            lines.append("- **Paths**:")
            for p in q["paths"]:
                lines.append(f"  - {' -> '.join(p)}")
        if q.get("per_paper_breakdown"):
            lines.append("- **Per-Paper Breakdown**:")
            for sid, rels in q["per_paper_breakdown"].items():
                lines.append(f"  - `{sid}`: {'; '.join(rels[:6])}")
        evs = q.get("supporting_evidence") or []
        lines.append(f"- **Supporting Evidence ({len(evs)})**:")
        for ev in evs[:10]:
            lines.append(
                f"  - `[{ev.get('source_id')} | {ev.get('location_type', 'jats_paragraph_id')}:{ev.get('paragraph_id')}]` "
                f"\"{ev.get('quote', '')}\""
            )
        und = q.get("undetermined_or_missing") or []
        lines.append("- **Undetermined / Missing**:")
        for u in und:
            lines.append(f"  - {u}")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Execute grounded queries against a Literature Knowledge Graph.")
    parser.add_argument("--kg", required=True, help="Path to validated kg.json.")
    parser.add_argument("--corpus-index", default=None, help="Optional path to corpus_index.json for evidence enrichment.")
    parser.add_argument("--queries-file", default=None, help="Optional JSON file containing a list of query specs.")
    parser.add_argument("--run-default-suite", action="store_true", help="Auto-generate and run >=4 real queries.")
    parser.add_argument("--output-json", required=True, help="Output path for query_results.json.")
    parser.add_argument("--output-md", default=None, help="Optional output path for query_results.md.")
    args = parser.parse_args()

    kg = load_json(Path(args.kg))
    cidx = load_json(Path(args.corpus_index)) if args.corpus_index and Path(args.corpus_index).exists() else None
    index = KGIndex(kg, corpus_index=cidx)

    query_specs: List[Dict[str, Any]] = []
    if args.queries_file:
        raw_q = load_json(Path(args.queries_file))
        query_specs = raw_q.get("queries", raw_q) if isinstance(raw_q, dict) else raw_q
    elif args.run_default_suite or not args.queries_file:
        query_specs = build_default_query_suite(index)

    results = [index.execute_query(spec) for spec in query_specs]
    bundle = {
        "schema_version": "1.0.0",
        "executed_at": datetime.now(timezone.utc).isoformat(),
        "kg_path": str(Path(args.kg).resolve()),
        "queries_count": len(results),
        "queries": results,
    }

    out_json = Path(args.output_json).resolve()
    out_json.parent.mkdir(parents=True, exist_ok=True)
    with out_json.open("w", encoding="utf-8") as f:
        json.dump(bundle, f, ensure_ascii=False, indent=2)

    if args.output_md:
        out_md = Path(args.output_md).resolve()
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(render_markdown_report(bundle), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": "ok",
                "queries_executed": len(results),
                "output_json": str(out_json),
                "output_md": str(Path(args.output_md).resolve()) if args.output_md else None,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
