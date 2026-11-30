#!/usr/bin/env python3
"""
validate_nanopubs.py - Deterministic quality validation gate for Nanopublications.

Checks:
  (a) Atomicity: detects over-broad statements, multi-sentence stuffing, compound unsplit clauses.
  (b) Controlled relation vocabulary compliance against references/relation_vocabulary.json.
  (c) Minimal verbatim evidence alignment against source_index.json (exact & normalized offsets).
  (d) 4-graph Nanopublication structural completeness & source metadata truthfulness (incl. DOI).
  (e) Deduplication & contradiction/conflict detection via ontology conflict pairs.
  (f) Harbor result.json contract validation (when validating full result payload or --case-json).

Zero third-party Python dependencies (pure Python 3 standard library).
"""

import argparse
import difflib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


DOI_REGEX = re.compile(r"^10\.\d{4,9}/[-._;()/:A-Za-z0-9]+$")
VALID_EVIDENCE_TYPES = {"direct_evidence", "indirect_inference"}
VALID_CONFIDENCE = {"high", "medium", "low"}
VALID_HARBOR_STATUS = {"completed", "partial", "unverifiable", "rejected"}

COMPOUND_CONNECTORS = re.compile(
    r"\b(?:whereas|moreover|furthermore|in addition|additionally|conversely|while also|meanwhile)\b"
    r"|;\s+[A-Za-z\u4e00-\u9fff]"
    r"|(?:此外|并且|同时|而且|然而)",
    re.IGNORECASE,
)
HEDGING_TERMS = re.compile(
    r"\b(?:may|might|could|suggests?|implies?|possibly|potentially|appears?\s+to|likely|tentatively|hypothesize[sd]?)\b"
    r"|(?:可能|推测|或许|暗示|初步表明)",
    re.IGNORECASE,
)


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def normalize_for_match(text: str) -> str:
    # Lowercase, normalize quotes/dashes, collapse whitespace
    t = text.replace("\u2018", "'").replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
    t = t.replace("\u2013", "-").replace("\u2014", "-").replace("\u00a0", " ")
    t = re.sub(r"\s+", " ", t).strip().lower()
    return t


def find_quote_in_paragraph(quote: str, paragraph_text: str) -> Tuple[bool, str, Optional[int], Optional[int]]:
    if not quote or not paragraph_text:
        return False, "empty", None, None

    # 1. Exact substring match
    idx = paragraph_text.find(quote)
    if idx != -1:
        return True, "exact", idx, idx + len(quote)

    # 2. Whitespace-collapsed exact match
    norm_q = normalize_ws(quote)
    norm_p = normalize_ws(paragraph_text)
    idx2 = norm_p.find(norm_q)
    if idx2 != -1:
        return True, "whitespace_normalized", idx2, idx2 + len(norm_q)

    # 3. Case/punctuation-normalized match (handles curly quotes / en-dash differences)
    n_q = normalize_for_match(quote)
    n_p = normalize_for_match(paragraph_text)
    idx3 = n_p.find(n_q)
    if idx3 != -1:
        return True, "punctuation_normalized", idx3, idx3 + len(n_q)

    return False, "not_found", None, None


def extract_key_tokens(text: str) -> List[str]:
    stopwords = {
        "the", "and", "for", "with", "that", "this", "from", "into", "under", "over",
        "are", "was", "were", "has", "have", "had", "not", "but", "its", "their", "our",
        "rate", "level", "effect", "value", "method", "model", "system", "data",
    }
    toks = re.findall(r"[A-Za-z0-9\u4e00-\u9fff]{2,}", text.lower())
    return [t for t in toks if t not in stopwords]


def count_sentences(text: str) -> int:
    parts = [p.strip() for p in re.split(r"(?<=[.!?。！？])\s+", text.strip()) if p.strip()]
    return len(parts)


def load_vocabulary(vocab_path: Path) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, str]]:
    data = json.loads(vocab_path.read_text(encoding="utf-8"))
    by_id: Dict[str, Dict[str, Any]] = {}
    alias_to_id: Dict[str, str] = {}
    for rel in data.get("relations", []):
        rid = rel["id"]
        by_id[rid] = rel
        for alias in rel.get("aliases", []):
            alias_to_id[alias.lower().strip()] = rid
    return by_id, alias_to_id


def suggest_predicate(pred: str, vocab_by_id: Dict[str, Dict[str, Any]], alias_to_id: Dict[str, str]) -> Optional[str]:
    key = re.sub(r"[\s-]+", "_", pred.strip().lower())
    if key in alias_to_id:
        return alias_to_id[key]
    candidates = list(vocab_by_id.keys()) + list(alias_to_id.keys())
    matches = difflib.get_close_matches(key, candidates, n=1, cutoff=0.6)
    if matches:
        m = matches[0]
        return alias_to_id.get(m, m)
    return None


def validate_all(
    payload: Any,
    source_index: Dict[str, Any],
    vocab_by_id: Dict[str, Dict[str, Any]],
    alias_to_id: Dict[str, str],
    case_data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    alignment_records: List[Dict[str, Any]] = []

    is_harbor_envelope = isinstance(payload, dict) and "nanopublications" in payload
    if is_harbor_envelope:
        nanopubs = payload.get("nanopublications", [])
    elif isinstance(payload, list):
        nanopubs = payload
    else:
        errors.append(
            {
                "nanopub_id": "GLOBAL",
                "code": "INVALID_INPUT_STRUCTURE",
                "message": "Input JSON must be a list of nanopublications or an object containing a 'nanopublications' list.",
            }
        )
        nanopubs = []

    para_map: Dict[str, Dict[str, Any]] = {
        p["paragraph_id"]: p for p in source_index.get("paragraphs", []) if isinstance(p, dict) and p.get("paragraph_id")
    }
    source_meta_ref = source_index.get("source_metadata", {})
    source_doi_ref = source_meta_ref.get("doi", "unreported")

    if not isinstance(nanopubs, list):
        errors.append(
            {
                "nanopub_id": "GLOBAL",
                "code": "INVALID_NANOPUBS_TYPE",
                "message": "'nanopublications' must be a JSON array.",
            }
        )
        nanopubs = []

    # Track for deduplication & conflict detection
    seen_signatures: Dict[Tuple[str, str, str, Tuple[str, ...]], str] = {}
    pair_assertions: Dict[Tuple[str, str], List[Tuple[str, str, Tuple[str, ...]]]] = {}
    duplicates: List[Dict[str, Any]] = []
    conflicts: List[Dict[str, Any]] = []

    for idx, np_item in enumerate(nanopubs, start=1):
        np_id = (np_item.get("nanopub_id") if isinstance(np_item, dict) else None) or f"np_{idx:03d}"

        if not isinstance(np_item, dict):
            errors.append({"nanopub_id": np_id, "code": "INVALID_ITEM", "message": "Nanopublication entry must be a JSON object."})
            continue

        # --- (d) 4-graph structure checks ---
        assertion = np_item.get("assertion")
        provenance = np_item.get("provenance")
        if not isinstance(assertion, dict):
            errors.append({"nanopub_id": np_id, "code": "MISSING_ASSERTION_GRAPH", "message": "Missing required 'assertion' object."})
            assertion = {}
        if not isinstance(provenance, dict):
            errors.append({"nanopub_id": np_id, "code": "MISSING_PROVENANCE_GRAPH", "message": "Missing required 'provenance' object."})
            provenance = {}

        statement = str(assertion.get("statement") or "").strip()
        subject = str(assertion.get("subject") or "").strip()
        predicate = str(assertion.get("predicate") or "").strip()
        obj = str(assertion.get("object") or "").strip()
        conditions = assertion.get("conditions")

        if not statement:
            errors.append({"nanopub_id": np_id, "code": "MISSING_STATEMENT", "message": "assertion.statement is required and non-empty."})
        if not subject:
            errors.append({"nanopub_id": np_id, "code": "MISSING_SUBJECT", "message": "assertion.subject is required and non-empty."})
        if not predicate:
            errors.append({"nanopub_id": np_id, "code": "MISSING_PREDICATE", "message": "assertion.predicate is required and non-empty."})
        if not obj:
            errors.append({"nanopub_id": np_id, "code": "MISSING_OBJECT", "message": "assertion.object is required and non-empty."})
        if subject and obj and normalize_for_match(subject) == normalize_for_match(obj):
            errors.append({"nanopub_id": np_id, "code": "SELF_REFERENTIAL_TRIPLE", "message": "assertion.subject and assertion.object are identical."})
        if conditions is None or not isinstance(conditions, list):
            errors.append({"nanopub_id": np_id, "code": "MISSING_CONDITIONS_LIST", "message": "assertion.conditions must be a list (use [] if unconditional)."})
            conditions = []

        # --- (a) Atomicity checks ---
        if statement:
            sent_n = count_sentences(statement)
            if len(statement) > 320 or sent_n >= 3:
                errors.append(
                    {
                        "nanopub_id": np_id,
                        "code": "NON_ATOMIC_OVERBROAD_STATEMENT",
                        "message": f"assertion.statement is too broad ({len(statement)} chars, {sent_n} sentences). Split into single atomic propositions.",
                    }
                )
            elif sent_n == 2:
                errors.append(
                    {
                        "nanopub_id": np_id,
                        "code": "NON_ATOMIC_MULTI_SENTENCE",
                        "message": "assertion.statement contains multiple sentences. Each Nanopublication must hold 1 atomic proposition.",
                    }
                )
            elif len(statement) > 220:
                warnings.append(
                    {
                        "nanopub_id": np_id,
                        "code": "LONG_STATEMENT",
                        "message": f"assertion.statement is {len(statement)} chars (>220); check if it can be split or tightened.",
                    }
                )

            if COMPOUND_CONNECTORS.search(statement) and len(statement) > 85:
                errors.append(
                    {
                        "nanopub_id": np_id,
                        "code": "COMPOUND_CLAUSE_DETECTED",
                        "message": "assertion.statement appears to combine multiple propositions with a compound connector/semicolon. Split into separate atomic assertions.",
                    }
                )

        if len(subject) > 140:
            errors.append({"nanopub_id": np_id, "code": "OVERBROAD_SUBJECT", "message": f"assertion.subject is {len(subject)} chars (>140); extract a concise canonical entity."})
        if len(obj) > 140:
            errors.append({"nanopub_id": np_id, "code": "OVERBROAD_OBJECT", "message": f"assertion.object is {len(obj)} chars (>140); extract a concise canonical entity/property."})

        # --- (b) Controlled relation vocabulary compliance ---
        rel_spec = vocab_by_id.get(predicate)
        if predicate and not rel_spec:
            suggestion = suggest_predicate(predicate, vocab_by_id, alias_to_id)
            hint = f" Did you mean '{suggestion}'?" if suggestion else ""
            errors.append(
                {
                    "nanopub_id": np_id,
                    "code": "INVALID_PREDICATE",
                    "message": f"Predicate '{predicate}' is not in controlled relation_vocabulary.json.{hint}",
                }
            )
        elif rel_spec:
            declared_uri = assertion.get("predicate_uri")
            if declared_uri and declared_uri != rel_spec["uri"]:
                errors.append(
                    {
                        "nanopub_id": np_id,
                        "code": "PREDICATE_URI_MISMATCH",
                        "message": f"predicate_uri '{declared_uri}' does not match vocabulary URI '{rel_spec['uri']}' for '{predicate}'.",
                    }
                )

        # --- (c) Minimal verbatim evidence alignment ---
        quote = str(provenance.get("evidence_quote") or "").strip()
        ev_type = str(provenance.get("evidence_type") or "").strip()
        loc = provenance.get("location") if isinstance(provenance.get("location"), dict) else {}
        para_id = str(loc.get("paragraph_id") or "").strip()

        if ev_type not in VALID_EVIDENCE_TYPES:
            errors.append(
                {
                    "nanopub_id": np_id,
                    "code": "INVALID_EVIDENCE_TYPE",
                    "message": f"provenance.evidence_type must be one of {sorted(VALID_EVIDENCE_TYPES)}, got '{ev_type}'.",
                }
            )

        if not quote:
            errors.append({"nanopub_id": np_id, "code": "MISSING_EVIDENCE_QUOTE", "message": "provenance.evidence_quote is required."})
        if not para_id:
            errors.append({"nanopub_id": np_id, "code": "MISSING_PARAGRAPH_ID", "message": "provenance.location.paragraph_id is required."})
        elif para_id not in para_map:
            errors.append(
                {
                    "nanopub_id": np_id,
                    "code": "UNKNOWN_PARAGRAPH_ID",
                    "message": f"paragraph_id '{para_id}' does not exist in source_index.json.",
                }
            )
        elif quote:
            para_obj = para_map[para_id]
            para_txt = para_obj.get("text", "")
            found, match_mode, c_start, c_end = find_quote_in_paragraph(quote, para_txt)
            if not found:
                # Check if quote exists in a different paragraph
                alt_para = None
                for other_id, other_obj in para_map.items():
                    if other_id != para_id:
                        ok, _, _, _ = find_quote_in_paragraph(quote, other_obj.get("text", ""))
                        if ok:
                            alt_para = other_id
                            break
                if alt_para:
                    errors.append(
                        {
                            "nanopub_id": np_id,
                            "code": "EVIDENCE_LOCATION_MISMATCH",
                            "message": f"evidence_quote was not found in '{para_id}', but was found in '{alt_para}'. Fix location.paragraph_id.",
                        }
                    )
                else:
                    errors.append(
                        {
                            "nanopub_id": np_id,
                            "code": "EVIDENCE_NOT_FOUND_IN_SOURCE",
                            "message": f"evidence_quote does not match verbatim text in paragraph '{para_id}'. Never paraphrase or fabricate quotes.",
                        }
                    )
            else:
                alignment_records.append(
                    {
                        "nanopub_id": np_id,
                        "paragraph_id": para_id,
                        "match_mode": match_mode,
                        "char_start": c_start,
                        "char_end": c_end,
                    }
                )
                # Check paragraph-stuffing in statement or evidence_quote
                if para_obj.get("sentence_count", 1) >= 3 and len(statement) >= 0.8 * len(para_txt):
                    errors.append(
                        {
                            "nanopub_id": np_id,
                            "code": "PARAGRAPH_STUFFED_INTO_ASSERTION",
                            "message": f"assertion.statement covers >=80% of multi-sentence paragraph '{para_id}'. Decompose into atomic claims.",
                        }
                    )
                if para_obj.get("sentence_count", 1) >= 4 and len(quote) >= 0.85 * len(para_txt) and len(quote) > 450:
                    warnings.append(
                        {
                            "nanopub_id": np_id,
                            "code": "EVIDENCE_QUOTE_NOT_MINIMAL",
                            "message": f"evidence_quote covers >=85% of a {para_obj['sentence_count']}-sentence paragraph ({len(quote)} chars). Trim to the minimal sufficient span.",
                        }
                    )

                # Subject / object grounding check against paragraph text
                para_norm = normalize_for_match(para_txt)
                subj_toks = extract_key_tokens(subject)
                obj_toks = extract_key_tokens(obj)
                if subj_toks and not any(t in para_norm for t in subj_toks):
                    errors.append(
                        {
                            "nanopub_id": np_id,
                            "code": "UNGROUNDED_SUBJECT",
                            "message": f"None of subject's key terms ({subj_toks[:5]}) appear in paragraph '{para_id}'. Check subject fidelity.",
                        }
                    )
                if obj_toks and not any(t in para_norm for t in obj_toks):
                    warnings.append(
                        {
                            "nanopub_id": np_id,
                            "code": "WEAKLY_GROUNDED_OBJECT",
                            "message": f"None of object's key terms ({obj_toks[:5]}) appear literally in paragraph '{para_id}'. Verify wording against source.",
                        }
                    )

                # Hedging vs high-confidence direct_evidence consistency check
                if ev_type == "direct_evidence" and provenance.get("confidence") == "high" and HEDGING_TERMS.search(quote):
                    warnings.append(
                        {
                            "nanopub_id": np_id,
                            "code": "HEDGING_VS_HIGH_DIRECT_CONFIDENCE",
                            "message": "evidence_quote contains hedging language while marked direct_evidence + high confidence. Verify if indirect_inference or medium/low confidence is more accurate.",
                        }
                    )

        # --- Source metadata & confidence checks ---
        src_meta = provenance.get("source_metadata")
        if not isinstance(src_meta, dict):
            errors.append({"nanopub_id": np_id, "code": "MISSING_SOURCE_METADATA", "message": "provenance.source_metadata object is required."})
            src_meta = {}
        else:
            for req_field in ("doi", "title", "year", "version", "source_file"):
                val = src_meta.get(req_field)
                if val is None or (isinstance(val, str) and not val.strip()):
                    errors.append(
                        {
                            "nanopub_id": np_id,
                            "code": "MISSING_SOURCE_METADATA_FIELD",
                            "message": f"provenance.source_metadata.{req_field} is missing/empty (use 'unreported' if genuinely absent from source).",
                        }
                    )
            if "authors" not in src_meta or not isinstance(src_meta.get("authors"), list):
                errors.append(
                    {
                        "nanopub_id": np_id,
                        "code": "MISSING_SOURCE_METADATA_AUTHORS",
                        "message": "provenance.source_metadata.authors must be a list (use [] if unreported).",
                    }
                )

            doi_val = str(src_meta.get("doi") or "").strip()
            if doi_val and doi_val.lower() != "unreported":
                if not DOI_REGEX.match(doi_val):
                    errors.append(
                        {
                            "nanopub_id": np_id,
                            "code": "INVALID_DOI_FORMAT",
                            "message": f"DOI '{doi_val}' does not match standard DOI syntax (10.xxxx/...).",
                        }
                    )
            elif source_doi_ref and source_doi_ref != "unreported":
                errors.append(
                    {
                        "nanopub_id": np_id,
                        "code": "DOI_OMITTED_DESPITE_PRESENT_IN_SOURCE",
                        "message": f"Source document contains DOI '{source_doi_ref}', but nanopub recorded '{doi_val or 'empty'}'.",
                    }
                )
            else:
                warnings.append(
                    {
                        "nanopub_id": np_id,
                        "code": "UNREPORTED_DOI",
                        "message": "DOI is 'unreported' (not found in source); ensure this is documented in uncertainty.unreported_metadata.",
                    }
                )

        conf = str(provenance.get("confidence") or "").strip()
        conf_basis = str(provenance.get("confidence_basis") or "").strip()
        if conf not in VALID_CONFIDENCE:
            errors.append(
                {
                    "nanopub_id": np_id,
                    "code": "INVALID_CONFIDENCE",
                    "message": f"provenance.confidence must be one of {sorted(VALID_CONFIDENCE)}, got '{conf}'.",
                }
            )
        if not conf_basis:
            errors.append(
                {
                    "nanopub_id": np_id,
                    "code": "MISSING_CONFIDENCE_BASIS",
                    "message": "provenance.confidence_basis must explicitly justify the assigned confidence level.",
                }
            )

        # --- (e) Deduplication & Conflict detection ---
        if subject and predicate and obj and rel_spec:
            n_sub = normalize_for_match(subject)
            n_obj = normalize_for_match(obj)
            n_conds = tuple(sorted(normalize_for_match(str(c)) for c in conditions if str(c).strip()))
            is_sym = rel_spec.get("directionality") == "symmetric"
            canon_pair = tuple(sorted((n_sub, n_obj))) if is_sym else (n_sub, n_obj)
            sig = (canon_pair[0], predicate, canon_pair[1], n_conds)

            if sig in seen_signatures:
                duplicates.append(
                    {
                        "nanopub_id": np_id,
                        "duplicate_of": seen_signatures[sig],
                        "signature": {"subject": subject, "predicate": predicate, "object": obj, "conditions": list(n_conds)},
                    }
                )
                warnings.append(
                    {
                        "nanopub_id": np_id,
                        "code": "DUPLICATE_ASSERTION",
                        "message": f"Duplicate of '{seen_signatures[sig]}' for ({subject}, {predicate}, {obj}) under identical conditions.",
                    }
                )
            else:
                seen_signatures[sig] = np_id

            # Conflict check against existing assertions on same ordered or unordered pair
            conflict_preds = set(rel_spec.get("conflicts_with", []))
            for prev_id, prev_pred, prev_conds in pair_assertions.get((n_sub, n_obj), []):
                if prev_pred in conflict_preds:
                    conflicts.append(
                        {
                            "nanopub_a": prev_id,
                            "nanopub_b": np_id,
                            "subject": subject,
                            "object": obj,
                            "predicate_a": prev_pred,
                            "predicate_b": predicate,
                            "same_conditions": prev_conds == n_conds,
                            "note": "Conflicting predicates detected on the same (subject, object) pair; verify conditions or report in uncertainty.conflicts.",
                        }
                    )
                    warnings.append(
                        {
                            "nanopub_id": np_id,
                            "code": "CONFLICTING_ASSERTION_DETECTED",
                            "message": f"Predicate '{predicate}' conflicts with '{prev_pred}' in '{prev_id}' for ({subject}, {obj}).",
                        }
                    )
            # Symmetric conflict check on reversed pair
            if is_sym:
                for prev_id, prev_pred, prev_conds in pair_assertions.get((n_obj, n_sub), []):
                    if prev_pred in conflict_preds:
                        conflicts.append(
                            {
                                "nanopub_a": prev_id,
                                "nanopub_b": np_id,
                                "subject": subject,
                                "object": obj,
                                "predicate_a": prev_pred,
                                "predicate_b": predicate,
                                "same_conditions": prev_conds == n_conds,
                                "note": "Symmetric conflicting predicates detected; verify conditions or report in uncertainty.conflicts.",
                            }
                        )
            pair_assertions.setdefault((n_sub, n_obj), []).append((np_id, predicate, n_conds))

    # --- (f) Harbor result.json contract validation ---
    if is_harbor_envelope:
        if not payload.get("case_id"):
            errors.append({"nanopub_id": "HARBOR", "code": "MISSING_CASE_ID", "message": "result.json must include non-empty 'case_id'."})
        if payload.get("status") not in VALID_HARBOR_STATUS:
            errors.append(
                {
                    "nanopub_id": "HARBOR",
                    "code": "INVALID_HARBOR_STATUS",
                    "message": f"result.json status must be one of {sorted(VALID_HARBOR_STATUS)}, got '{payload.get('status')}'.",
                }
            )
        for req_top in ("status_reason", "sources", "uncertainty", "change_records"):
            if req_top not in payload:
                errors.append(
                    {
                        "nanopub_id": "HARBOR",
                        "code": "MISSING_HARBOR_FIELD",
                        "message": f"result.json is missing required Harbor field '{req_top}'.",
                    }
                )
        if case_data and isinstance(case_data.get("output_contract"), dict):
            req_keys = case_data["output_contract"].get("required_fields") or case_data["output_contract"].get("fields") or []
            if isinstance(req_keys, dict):
                req_keys = list(req_keys.keys())
            for rk in req_keys:
                if rk not in payload:
                    errors.append(
                        {
                            "nanopub_id": "HARBOR",
                            "code": "MISSING_OUTPUT_CONTRACT_FIELD",
                            "message": f"result.json is missing field '{rk}' required by case.json output_contract.",
                        }
                    )

    report = {
        "passed": len(errors) == 0,
        "summary": {
            "total_nanopubs": len(nanopubs),
            "error_count": len(errors),
            "warning_count": len(warnings),
            "duplicate_count": len(duplicates),
            "conflict_count": len(conflicts),
        },
        "errors": errors,
        "warnings": warnings,
        "duplicates": duplicates,
        "conflicts": conflicts,
        "alignments": alignment_records,
    }
    return report


def main() -> int:
    default_vocab = Path(__file__).resolve().parent.parent / "references" / "relation_vocabulary.json"
    parser = argparse.ArgumentParser(description="Deterministic validator for Nanopublication extraction outputs.")
    parser.add_argument("--nanopubs", required=True, help="Path to candidate nanopublications JSON or result.json.")
    parser.add_argument("--source-index", required=True, help="Path to source_index.json generated by prepare_source.py.")
    parser.add_argument("--vocab", default=str(default_vocab), help="Path to relation_vocabulary.json.")
    parser.add_argument("--case-json", default=None, help="Optional /input/case.json for Harbor output_contract verification.")
    parser.add_argument("--output", required=True, help="Path to write validation_report.json.")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if any validation error is found.")
    args = parser.parse_args()

    payload = json.loads(Path(args.nanopubs).read_text(encoding="utf-8"))
    source_index = json.loads(Path(args.source_index).read_text(encoding="utf-8"))
    vocab_by_id, alias_to_id = load_vocabulary(Path(args.vocab))
    case_data = json.loads(Path(args.case_json).read_text(encoding="utf-8")) if args.case_json and Path(args.case_json).exists() else None

    report = validate_all(payload, source_index, vocab_by_id, alias_to_id, case_data)

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    s = report["summary"]
    status_str = "PASS" if report["passed"] else "FAIL"
    print(
        f"[{status_str}] Validated {s['total_nanopubs']} nanopubs: "
        f"{s['error_count']} errors, {s['warning_count']} warnings, "
        f"{s['duplicate_count']} duplicates, {s['conflict_count']} conflicts."
    )
    if args.strict and not report["passed"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
