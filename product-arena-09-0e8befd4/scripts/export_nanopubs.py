#!/usr/bin/env python3
"""
export_nanopubs.py - Deterministic exporter for W3C Nanopublications.

Exports validated Nanopublications into:
  1. nanopublications.trig   - W3C TriG 1.1 RDF 4-graph format (Head, Assertion, Provenance, PublicationInfo)
                               with deterministic SHA-256 Trusty-style URI identifiers.
  2. nanopublications.jsonld - W3C JSON-LD 1.1 named-graph representation.
  3. nanopublications_report.md - Human-auditable Markdown summary & traceability report.
  4. Optional Harbor result.json (--write-result-json).

Zero third-party Python dependencies (pure Python 3 standard library).
"""

import argparse
import base64
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


SKILL_CREATOR_URI = "https://github.com/179gmghost-svg/bohrium-product-arena-skills/tree/main/product-arena-09-0e8befd4"
SKILL_VERSION = "nanopublication-extractor/1.0.0"


def escape_turtle_literal(value: str) -> str:
    s = str(value)
    s = s.replace("\\", "\\\\")
    s = s.replace('"', '\\"')
    s = s.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return f'"{s}"'


def slugify_entity(label: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", label.strip()).strip("_")
    if not slug:
        slug = "entity"
    if slug[0].isdigit():
        slug = "e_" + slug
    h = hashlib.sha256(label.strip().lower().encode("utf-8")).hexdigest()[:8]
    return f"{slug[:48]}_{h}"


def compute_trusty_id(np_item: Dict[str, Any], predicate_uri: str) -> Tuple[str, str]:
    assertion = np_item.get("assertion", {})
    provenance = np_item.get("provenance", {})
    src_meta = provenance.get("source_metadata", {})

    canonical_obj = {
        "subject": str(assertion.get("subject", "")).strip(),
        "predicate_uri": predicate_uri,
        "object": str(assertion.get("object", "")).strip(),
        "conditions": sorted(str(c).strip() for c in assertion.get("conditions", [])),
        "quantitative_value": assertion.get("quantitative_value"),
        "evidence_quote": str(provenance.get("evidence_quote", "")).strip(),
        "paragraph_id": str(provenance.get("location", {}).get("paragraph_id", "")).strip(),
        "doi": str(src_meta.get("doi", "unreported")).strip(),
    }
    raw_bytes = json.dumps(canonical_obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(raw_bytes).digest()
    sha256_hex = digest.hex()
    # Trusty-style RA + 43-char base64url digest
    b64 = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    trusty_uri = f"https://w3id.org/np/RA{b64}"
    return trusty_uri, sha256_hex


def verify_trig_syntax(trig_text: str) -> Tuple[bool, List[str]]:
    issues: List[str] = []
    # Check balanced braces outside quoted strings
    in_str = False
    escape = False
    depth = 0
    for idx, ch in enumerate(trig_text):
        if escape:
            escape = False
            continue
        if ch == "\\" and in_str:
            escape = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if not in_str:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth < 0:
                    issues.append(f"Unmatched closing brace '}}' at char {idx}.")
                    break
    if in_str:
        issues.append("Unterminated string literal in TriG output.")
    if depth != 0:
        issues.append(f"Unbalanced braces in TriG output (final depth={depth}).")
    if "@prefix np:" not in trig_text:
        issues.append("Missing required @prefix np: declaration.")
    if "a np:Nanopublication" not in trig_text:
        issues.append("No np:Nanopublication graph declared.")
    return len(issues) == 0, issues


def build_trig(nanopubs: List[Dict[str, Any]], vocab_by_id: Dict[str, Dict[str, Any]], created_at: str) -> str:
    lines: List[str] = [
        "@prefix np: <http://www.nanopub.org/nschema#> .",
        "@prefix dct: <http://purl.org/dc/terms/> .",
        "@prefix pav: <http://purl.org/pav/> .",
        "@prefix prov: <http://www.w3.org/ns/prov#> .",
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .",
        "@prefix ro: <http://purl.obolibrary.org/obo/RO_> .",
        "@prefix obi: <http://purl.obolibrary.org/obo/OBI_> .",
        "@prefix cito: <http://purl.org/spar/cito/> .",
        "@prefix sio: <http://semanticscience.org/resource/SIO_> .",
        "@prefix npe: <https://w3id.org/nanopub-extractor/schema#> .",
        "@prefix ent: <https://w3id.org/nanopub-extractor/entity/> .",
        "",
    ]

    for np_item in nanopubs:
        assertion = np_item["assertion"]
        provenance = np_item["provenance"]
        loc = provenance.get("location", {})
        src_meta = provenance.get("source_metadata", {})
        pubinfo = np_item.get("pubinfo", {})

        pred_id = assertion["predicate"]
        pred_uri = assertion.get("predicate_uri") or vocab_by_id.get(pred_id, {}).get("uri", f"https://w3id.org/nanopub-extractor/rel/{pred_id}")
        trusty_uri = np_item["trusty_uri"]
        sha_hex = np_item["trusty_sha256"]

        head_g = f"<{trusty_uri}#Head>"
        ass_g = f"<{trusty_uri}#assertion>"
        prov_g = f"<{trusty_uri}#provenance>"
        pub_g = f"<{trusty_uri}#pubinfo>"

        subj_iri = f"ent:{slugify_entity(assertion['subject'])}"
        obj_iri = f"ent:{slugify_entity(assertion['object'])}"
        claim_iri = f"<{trusty_uri}#claim>"

        # 1. Head Graph
        lines.extend(
            [
                f"# === Nanopublication {np_item['nanopub_id']} ===",
                f"{head_g} {{",
                f"  <{trusty_uri}> a np:Nanopublication ;",
                f"    np:hasAssertion {ass_g} ;",
                f"    np:hasProvenance {prov_g} ;",
                f"    np:hasPublicationInfo {pub_g} .",
                "}",
                "",
            ]
        )

        # 2. Assertion Graph
        lines.append(f"{ass_g} {{")
        lines.append(f"  {subj_iri} rdfs:label {escape_turtle_literal(assertion['subject'])} ;")
        lines.append(f"    <{pred_uri}> {obj_iri} .")
        lines.append(f"  {obj_iri} rdfs:label {escape_turtle_literal(assertion['object'])} .")
        lines.append(f"  {claim_iri} a npe:AtomicScientificClaim ;")
        lines.append(f"    rdfs:label {escape_turtle_literal(assertion['statement'])} ;")
        lines.append(f"    npe:subject {subj_iri} ;")
        lines.append(f"    npe:predicate <{pred_uri}> ;")
        lines.append(f"    npe:predicateId {escape_turtle_literal(pred_id)} ;")
        lines.append(f"    npe:object {obj_iri} ;")
        if assertion.get("quantitative_value") is not None:
            lines.append(f"    npe:quantitativeValue {escape_turtle_literal(assertion['quantitative_value'])} ;")
        for cond in assertion.get("conditions", []):
            lines.append(f"    npe:condition {escape_turtle_literal(cond)} ;")
        # Replace final semicolon with period
        lines[-1] = lines[-1][:-1] + "."
        lines.append("}")
        lines.append("")

        # 3. Provenance Graph
        doi = str(src_meta.get("doi", "unreported"))
        source_node = f"<https://doi.org/{doi}>" if doi.lower() != "unreported" and doi.startswith("10.") else f"<{trusty_uri}#source>"
        lines.append(f"{prov_g} {{")
        lines.append(f"  {ass_g} prov:wasDerivedFrom {source_node} ;")
        lines.append(f"    npe:evidenceQuote {escape_turtle_literal(provenance['evidence_quote'])} ;")
        lines.append(f"    npe:evidenceType {escape_turtle_literal(provenance['evidence_type'])} ;")
        lines.append(f"    npe:paragraphId {escape_turtle_literal(loc.get('paragraph_id', 'unreported'))} ;")
        if loc.get("page") is not None:
            lines.append(f"    npe:pageNumber {int(loc['page'])} ;")
        lines.append(f"    npe:section {escape_turtle_literal(loc.get('section', 'unreported'))} ;")
        if loc.get("figure_or_table"):
            lines.append(f"    npe:figureOrTable {escape_turtle_literal(loc['figure_or_table'])} ;")
        if loc.get("char_start") is not None and loc.get("char_end") is not None:
            lines.append(f"    npe:charStart {int(loc['char_start'])} ;")
            lines.append(f"    npe:charEnd {int(loc['char_end'])} ;")
        lines.append(f"    npe:confidence {escape_turtle_literal(provenance['confidence'])} ;")
        lines.append(f"    npe:confidenceBasis {escape_turtle_literal(provenance['confidence_basis'])} .")

        lines.append(f"  {source_node} dct:title {escape_turtle_literal(src_meta.get('title', 'unreported'))} ;")
        lines.append(f"    dct:identifier {escape_turtle_literal(doi)} ;")
        for auth in src_meta.get("authors", []):
            lines.append(f"    dct:creator {escape_turtle_literal(auth)} ;")
        lines.append(f"    dct:issued {escape_turtle_literal(str(src_meta.get('year', 'unreported')))} ;")
        lines.append(f"    pav:version {escape_turtle_literal(str(src_meta.get('version', 'unreported')))} ;")
        if src_meta.get("source_sha256"):
            lines.append(f"    npe:sourceSha256 {escape_turtle_literal(src_meta['source_sha256'])} ;")
        lines.append(f"    npe:sourceFile {escape_turtle_literal(src_meta.get('source_file', 'unreported'))} .")
        lines.append("}")
        lines.append("")

        # 4. PublicationInfo Graph
        ts = pubinfo.get("created_at") or created_at
        creator = pubinfo.get("created_by") or SKILL_VERSION
        lines.append(f"{pub_g} {{")
        lines.append(f"  <{trusty_uri}> dct:created {escape_turtle_literal(ts)}^^xsd:dateTime ;")
        lines.append(f"    pav:createdBy {escape_turtle_literal(creator)} ;")
        lines.append(f"    dct:source <{SKILL_CREATOR_URI}> ;")
        lines.append(f"    npe:trustySha256 {escape_turtle_literal(sha_hex)} .")
        lines.append("}")
        lines.append("")

    return "\n".join(lines)


def build_jsonld(nanopubs: List[Dict[str, Any]], vocab_by_id: Dict[str, Dict[str, Any]], created_at: str) -> Dict[str, Any]:
    graphs: List[Dict[str, Any]] = []
    for np_item in nanopubs:
        assertion = np_item["assertion"]
        provenance = np_item["provenance"]
        loc = provenance.get("location", {})
        src_meta = provenance.get("source_metadata", {})
        pubinfo = np_item.get("pubinfo", {})
        pred_id = assertion["predicate"]
        pred_uri = assertion.get("predicate_uri") or vocab_by_id.get(pred_id, {}).get("uri", "")
        trusty_uri = np_item["trusty_uri"]
        doi = str(src_meta.get("doi", "unreported"))
        source_id = f"https://doi.org/{doi}" if doi.lower() != "unreported" and doi.startswith("10.") else f"{trusty_uri}#source"

        graphs.append(
            {
                "@id": f"{trusty_uri}#Head",
                "@graph": [
                    {
                        "@id": trusty_uri,
                        "@type": "np:Nanopublication",
                        "np:hasAssertion": {"@id": f"{trusty_uri}#assertion"},
                        "np:hasProvenance": {"@id": f"{trusty_uri}#provenance"},
                        "np:hasPublicationInfo": {"@id": f"{trusty_uri}#pubinfo"},
                    }
                ],
            }
        )
        graphs.append(
            {
                "@id": f"{trusty_uri}#assertion",
                "@graph": [
                    {
                        "@id": f"{trusty_uri}#claim",
                        "@type": "npe:AtomicScientificClaim",
                        "rdfs:label": assertion["statement"],
                        "npe:subject": assertion["subject"],
                        "npe:predicate": {"@id": pred_uri},
                        "npe:predicateId": pred_id,
                        "npe:object": assertion["object"],
                        "npe:conditions": assertion.get("conditions", []),
                        "npe:quantitativeValue": assertion.get("quantitative_value"),
                    }
                ],
            }
        )
        graphs.append(
            {
                "@id": f"{trusty_uri}#provenance",
                "@graph": [
                    {
                        "@id": f"{trusty_uri}#assertion",
                        "prov:wasDerivedFrom": {"@id": source_id},
                        "npe:evidenceQuote": provenance["evidence_quote"],
                        "npe:evidenceType": provenance["evidence_type"],
                        "npe:location": loc,
                        "npe:confidence": provenance["confidence"],
                        "npe:confidenceBasis": provenance["confidence_basis"],
                    },
                    {
                        "@id": source_id,
                        "dct:title": src_meta.get("title", "unreported"),
                        "dct:identifier": doi,
                        "dct:creator": src_meta.get("authors", []),
                        "dct:issued": src_meta.get("year", "unreported"),
                        "pav:version": src_meta.get("version", "unreported"),
                        "npe:sourceFile": src_meta.get("source_file", "unreported"),
                        "npe:sourceSha256": src_meta.get("source_sha256"),
                    },
                ],
            }
        )
        graphs.append(
            {
                "@id": f"{trusty_uri}#pubinfo",
                "@graph": [
                    {
                        "@id": trusty_uri,
                        "dct:created": {"@value": pubinfo.get("created_at") or created_at, "@type": "xsd:dateTime"},
                        "pav:createdBy": pubinfo.get("created_by") or SKILL_VERSION,
                        "npe:trustySha256": np_item["trusty_sha256"],
                    }
                ],
            }
        )

    return {
        "@context": {
            "np": "http://www.nanopub.org/nschema#",
            "dct": "http://purl.org/dc/terms/",
            "pav": "http://purl.org/pav/",
            "prov": "http://www.w3.org/ns/prov#",
            "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
            "xsd": "http://www.w3.org/2001/XMLSchema#",
            "npe": "https://w3id.org/nanopub-extractor/schema#",
        },
        "@graph": graphs,
    }


def build_markdown_report(
    nanopubs: List[Dict[str, Any]],
    validation_report: Optional[Dict[str, Any]],
    source_meta: Dict[str, Any],
) -> str:
    lines = [
        "# Nanopublication Extraction & Traceability Report",
        "",
        f"- **Title**: {source_meta.get('title', 'unreported')}",
        f"- **DOI**: {source_meta.get('doi', 'unreported')}",
        f"- **Authors**: {', '.join(source_meta.get('authors', [])) or 'unreported'}",
        f"- **Year / Version**: {source_meta.get('year', 'unreported')} / {source_meta.get('version', 'unreported')}",
        f"- **Source File**: `{source_meta.get('source_file', 'unreported')}`",
        f"- **Total Nanopublications**: {len(nanopubs)}",
    ]
    if validation_report:
        s = validation_report.get("summary", {})
        lines.append(
            f"- **Validation Status**: {'PASS' if validation_report.get('passed') else 'FAIL'} "
            f"(errors={s.get('error_count', 0)}, warnings={s.get('warning_count', 0)}, "
            f"duplicates={s.get('duplicate_count', 0)}, conflicts={s.get('conflict_count', 0)})"
        )
    lines.extend(
        [
            "",
            "## Summary Table",
            "",
            "| ID | Subject | Predicate | Object | Conditions | Evidence Type | Location | Confidence |",
            "|---|---|---|---|---|---|---|---|",
        ]
    )
    for np_item in nanopubs:
        a = np_item["assertion"]
        p = np_item["provenance"]
        loc = p.get("location", {})
        conds = "; ".join(a.get("conditions", [])) or "—"
        loc_str = f"{loc.get('paragraph_id', '?')}" + (f" (p.{loc['page']})" if loc.get("page") is not None else "")
        lines.append(
            f"| {np_item['nanopub_id']} | {a['subject']} | `{a['predicate']}` | {a['object']} | "
            f"{conds} | {p['evidence_type']} | {loc_str} | {p['confidence']} |"
        )

    lines.extend(["", "## Detailed Traceability Cards", ""])
    for np_item in nanopubs:
        a = np_item["assertion"]
        p = np_item["provenance"]
        loc = p.get("location", {})
        lines.extend(
            [
                f"### {np_item['nanopub_id']} (`{np_item['trusty_uri']}`)",
                f"- **Statement**: {a['statement']}",
                f"- **Triple**: `{a['subject']}` — **`{a['predicate']}`** (`{a.get('predicate_uri', '')}`) → `{a['object']}`",
                f"- **Conditions**: {', '.join(a.get('conditions', [])) or 'None stated'}",
                f"- **Quantitative Value**: {a.get('quantitative_value') if a.get('quantitative_value') is not None else 'unreported'}",
                f"- **Evidence Location**: paragraph `{loc.get('paragraph_id', 'unreported')}`, section `{loc.get('section', 'unreported')}`, page `{loc.get('page')}`",
                f"- **Evidence Type / Confidence**: `{p['evidence_type']}` / `{p['confidence']}` ({p['confidence_basis']})",
                f"- **Verbatim Evidence Quote**:",
                f"  > {p['evidence_quote']}",
                "",
            ]
        )
    return "\n".join(lines)


def main() -> int:
    default_vocab = Path(__file__).resolve().parent.parent / "references" / "relation_vocabulary.json"
    parser = argparse.ArgumentParser(description="Export validated Nanopublications to TriG, JSON-LD, Markdown, and Harbor result.json.")
    parser.add_argument("--input", required=True, help="Path to validated nanopublications JSON (or result.json).")
    parser.add_argument("--vocab", default=str(default_vocab), help="Path to relation_vocabulary.json.")
    parser.add_argument("--output-dir", required=True, help="Directory to write .trig, .jsonld, and .md report.")
    parser.add_argument("--source-index", default=None, help="Optional source_index.json for metadata & offset enrichment.")
    parser.add_argument("--validation-report", default=None, help="Optional validation_report.json to embed summary & offsets.")
    parser.add_argument("--case-json", default=None, help="Optional /input/case.json for Harbor result.json assembly.")
    parser.add_argument("--write-result-json", default=None, help="Optional path to write complete Harbor result.json.")
    args = parser.parse_args()

    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    vocab_data = json.loads(Path(args.vocab).read_text(encoding="utf-8"))
    vocab_by_id = {r["id"]: r for r in vocab_data.get("relations", [])}

    source_index = json.loads(Path(args.source_index).read_text(encoding="utf-8")) if args.source_index and Path(args.source_index).exists() else None
    val_report = json.loads(Path(args.validation_report).read_text(encoding="utf-8")) if args.validation_report and Path(args.validation_report).exists() else None
    case_data = json.loads(Path(args.case_json).read_text(encoding="utf-8")) if args.case_json and Path(args.case_json).exists() else None

    is_envelope = isinstance(payload, dict) and "nanopublications" in payload
    nanopubs: List[Dict[str, Any]] = payload["nanopublications"] if is_envelope else payload
    created_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    align_by_id = {}
    if val_report:
        for al in val_report.get("alignments", []):
            align_by_id[al["nanopub_id"]] = al

    # Enrich each nanopub with predicate_uri, char offsets, trusty URI, and pubinfo
    enriched: List[Dict[str, Any]] = []
    for idx, item in enumerate(nanopubs, start=1):
        np_copy = json.loads(json.dumps(item))
        np_copy["nanopub_id"] = np_copy.get("nanopub_id") or f"np_{idx:03d}"
        pred_id = np_copy["assertion"]["predicate"]
        pred_uri = np_copy["assertion"].get("predicate_uri") or vocab_by_id.get(pred_id, {}).get("uri", "")
        np_copy["assertion"]["predicate_uri"] = pred_uri

        if np_copy["nanopub_id"] in align_by_id:
            al = align_by_id[np_copy["nanopub_id"]]
            loc = np_copy["provenance"].setdefault("location", {})
            if loc.get("char_start") is None and al.get("char_start") is not None:
                loc["char_start"] = al["char_start"]
                loc["char_end"] = al["char_end"]

        trusty_uri, sha_hex = compute_trusty_id(np_copy, pred_uri)
        np_copy["trusty_uri"] = trusty_uri
        np_copy["trusty_sha256"] = sha_hex
        np_copy.setdefault("pubinfo", {})
        np_copy["pubinfo"].setdefault("created_at", created_at)
        np_copy["pubinfo"].setdefault("created_by", SKILL_VERSION)
        enriched.append(np_copy)

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    trig_text = build_trig(enriched, vocab_by_id, created_at)
    trig_ok, trig_issues = verify_trig_syntax(trig_text)
    if not trig_ok:
        print(f"ERROR: Generated TriG failed syntax check: {trig_issues}", file=sys.stderr)
        return 1

    trig_path = out_dir / "nanopublications.trig"
    jsonld_path = out_dir / "nanopublications.jsonld"
    md_path = out_dir / "nanopublications_report.md"

    trig_path.write_text(trig_text, encoding="utf-8")
    jsonld_obj = build_jsonld(enriched, vocab_by_id, created_at)
    jsonld_path.write_text(json.dumps(jsonld_obj, ensure_ascii=False, indent=2), encoding="utf-8")

    src_meta = (
        (source_index.get("source_metadata") if source_index else None)
        or (payload.get("source_metadata") if is_envelope else None)
        or (enriched[0]["provenance"]["source_metadata"] if enriched else {})
    )
    md_text = build_markdown_report(enriched, val_report, src_meta)
    md_path.write_text(md_text, encoding="utf-8")

    if args.write_result_json:
        res_path = Path(args.write_result_json)
        res_path.parent.mkdir(parents=True, exist_ok=True)
        base_res = dict(payload) if is_envelope else {}
        case_id = base_res.get("case_id") or (case_data.get("case_id") if case_data else None) or (source_index.get("case_id") if source_index else "unknown_case")
        base_res["case_id"] = case_id
        base_res.setdefault("status", "completed" if (not val_report or val_report.get("passed")) else "partial")
        base_res.setdefault("status_reason", "Atomic Nanopublications extracted, validated, and exported to W3C TriG and JSON-LD.")
        base_res["source_metadata"] = src_meta
        base_res["nanopublications"] = enriched
        if val_report:
            base_res["validation_summary"] = {
                "passed": val_report["passed"],
                **val_report["summary"],
            }
        base_res["artifacts"] = {
            "trig_file": str(trig_path),
            "jsonld_file": str(jsonld_path),
            "report_file": str(md_path),
            "validation_file": args.validation_report,
        }
        base_res.setdefault(
            "sources",
            [
                {
                    "file": src_meta.get("source_file", "unreported"),
                    "sha256": src_meta.get("source_sha256"),
                    "paragraphs_indexed": source_index.get("paragraph_count") if source_index else None,
                }
            ],
        )
        base_res.setdefault(
            "uncertainty",
            {
                "unreported_metadata": source_index.get("unreported_metadata", []) if source_index else [],
                "unverified_claims": [],
                "conflicts": val_report.get("conflicts", []) if val_report else [],
                "extraction_limits": source_index.get("extraction_warnings", []) if source_index else [],
            },
        )
        base_res.setdefault("change_records", [])
        res_path.write_text(json.dumps(base_res, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"Exported {len(enriched)} Nanopublications -> {trig_path.name} (TriG syntax OK), "
        f"{jsonld_path.name}, {md_path.name}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
