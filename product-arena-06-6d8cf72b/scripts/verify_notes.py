#!/usr/bin/env python3
"""
verify_notes.py
Deterministic auditor for structured literature notes and Harbor output_contract compliance.

Checks:
  (a) Section skeleton alignment against paper_outline.json (H1/H2 recall & order)
  (b) Paper card required fields completeness + explicit preconditions guard
  (c) Source anchor (page, section_id, paragraph_id, figure_or_table) & verbatim quote grounding
      against paragraphs.json (exact + normalized + fuzzy match, distinguishing misplaced vs fabricated)
  (d) Terminology / abbreviation deduplication & consistency across knowledge_items
  (e) Harbor /app/output/result.json output_contract compliance
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


REQUIRED_CARD_FIELDS = [
    "research_question",
    "data_and_materials",
    "methods_and_conditions",
    "key_findings",
    "conclusions",
    "limitations",
    "unreported_or_uncertain",
]

VALID_HARBOR_STATUSES = {"success", "partial", "unverifiable", "blocked", "failed"}


def normalize_text(s: str) -> str:
    s = s.lower()
    s = re.sub(r"[\u2018\u2019\u201c\u201d\"'`]", "", s)
    s = re.sub(r"[\-\u2013\u2014]+", " ", s)
    s = re.sub(r"[^\w\u4e00-\u9fff\.\s%]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def fuzzy_substring_score(quote: str, target: str) -> float:
    q = normalize_text(quote)
    t = normalize_text(target)
    if not q or not t:
        return 0.0
    if q in t:
        return 1.0
    # Sliding window around quote length for accurate substring similarity
    q_len = len(q)
    t_len = len(t)
    if t_len <= q_len:
        return difflib.SequenceMatcher(None, q, t).ratio()

    best = 0.0
    step = max(1, q_len // 6)
    win_sizes = [q_len, int(q_len * 1.15)]
    for w in win_sizes:
        if w > t_len:
            w = t_len
        for i in range(0, t_len - w + 1, step):
            score = difflib.SequenceMatcher(None, q, t[i : i + w]).ratio()
            if score > best:
                best = score
                if best >= 0.96:
                    return best
    # Also check tail window
    tail_score = difflib.SequenceMatcher(None, q, t[max(0, t_len - q_len) :]).ratio()
    return max(best, tail_score)


def collect_anchors(notes: Dict[str, Any]) -> List[Tuple[str, Dict[str, Any]]]:
    """Collect all (location_path, anchor_dict) pairs across the structured notes."""
    found: List[Tuple[str, Dict[str, Any]]] = []

    def walk(obj: Any, path: str) -> None:
        if isinstance(obj, dict):
            if "anchors" in obj and isinstance(obj["anchors"], list):
                for idx, anc in enumerate(obj["anchors"]):
                    if isinstance(anc, dict):
                        found.append((f"{path}.anchors[{idx}]", anc))
            if "anchor" in obj and isinstance(obj["anchor"], dict):
                found.append((f"{path}.anchor", obj["anchor"]))
            for k, v in obj.items():
                if k in {"anchors", "anchor"}:
                    continue
                walk(v, f"{path}.{k}" if path else k)
        elif isinstance(obj, list):
            for idx, item in enumerate(obj):
                walk(item, f"{path}[{idx}]")

    walk(notes, "")
    return found


def check_section_alignment(
    notes: Dict[str, Any], outline: Dict[str, Any]
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    outline_secs = [
        s
        for s in outline.get("sections", [])
        if not s.get("is_boilerplate") and s.get("section_id") != "S00" and s.get("level", 1) <= 2
    ]
    expected_ids = [s["section_id"] for s in outline_secs]
    expected_map = {s["section_id"]: s for s in outline_secs}

    summaries = notes.get("section_summaries", [])
    if not isinstance(summaries, list) or not summaries:
        errors.append(
            {
                "code": "MISSING_SECTION_SUMMARIES",
                "message": "section_summaries is missing or empty.",
            }
        )
        return {"passed": False, "recall": 0.0, "order_preserved": False, "errors": errors, "warnings": warnings}

    reported_ids: List[str] = []
    for idx, item in enumerate(summaries):
        sid = str(item.get("section_id", "")).strip()
        title = str(item.get("section_title", "")).strip()
        if not sid:
            errors.append(
                {
                    "code": "MISSING_SECTION_ID",
                    "message": f"section_summaries[{idx}] is missing section_id.",
                }
            )
            continue
        reported_ids.append(sid)
        if sid not in expected_map:
            # Allow S00 or level-3 sections if present in outline
            all_outline_ids = {s["section_id"] for s in outline.get("sections", [])}
            if sid not in all_outline_ids:
                errors.append(
                    {
                        "code": "UNKNOWN_SECTION_ID",
                        "message": f"section_summaries[{idx}] references unknown section_id '{sid}' ('{title}') not in paper_outline.json.",
                    }
                )
        else:
            exp_title = expected_map[sid]["title"]
            sim = difflib.SequenceMatcher(None, normalize_text(title), normalize_text(exp_title)).ratio()
            if sim < 0.55:
                warnings.append(
                    {
                        "code": "SECTION_TITLE_DRIFT",
                        "message": f"Section '{sid}' title '{title}' differs notably from native title '{exp_title}' (sim={sim:.2f}).",
                    }
                )

        # Verify each section summary carries at least one anchor
        if not item.get("anchors"):
            errors.append(
                {
                    "code": "SECTION_WITHOUT_ANCHOR",
                    "message": f"section_summaries[{idx}] ('{sid}') has no source anchors.",
                }
            )

    matched = [sid for sid in expected_ids if sid in set(reported_ids)]
    recall = len(matched) / max(1, len(expected_ids))
    missing = [f"{sid} ({expected_map[sid]['title']})" for sid in expected_ids if sid not in set(reported_ids)]
    if missing:
        sev_list = errors if recall < 0.8 else warnings
        sev_list.append(
            {
                "code": "MISSING_NATIVE_SECTIONS",
                "message": f"Native H1/H2 sections omitted from section_summaries: {missing}",
            }
        )

    # Check order preservation among matched sections
    positions = [reported_ids.index(sid) for sid in matched]
    order_preserved = positions == sorted(positions)
    if not order_preserved:
        errors.append(
            {
                "code": "SECTION_ORDER_MISMATCH",
                "message": "section_summaries order does not follow the paper's native section sequence.",
            }
        )

    return {
        "passed": len(errors) == 0,
        "expected_section_count": len(expected_ids),
        "matched_section_count": len(matched),
        "recall": round(recall, 4),
        "order_preserved": order_preserved,
        "errors": errors,
        "warnings": warnings,
    }


def is_non_empty(val: Any) -> bool:
    if val is None:
        return False
    if isinstance(val, str):
        return bool(val.strip())
    if isinstance(val, (list, dict)):
        return len(val) > 0
    return True


def check_paper_card(notes: Dict[str, Any], outline: Dict[str, Any]) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    card = notes.get("paper_card")

    if not isinstance(card, dict):
        errors.append({"code": "MISSING_PAPER_CARD", "message": "Top-level paper_card object is missing."})
        return {"passed": False, "errors": errors, "warnings": warnings}

    for field in REQUIRED_CARD_FIELDS:
        if field not in card:
            errors.append(
                {
                    "code": "MISSING_CARD_FIELD",
                    "message": f"paper_card is missing required field '{field}'.",
                }
            )
        elif field != "unreported_or_uncertain" and not is_non_empty(card[field]):
            errors.append(
                {
                    "code": "EMPTY_CARD_FIELD",
                    "message": f"paper_card.{field} is empty.",
                }
            )

    # Preconditions guard in methods_and_conditions
    mc = card.get("methods_and_conditions")
    if isinstance(mc, dict):
        pre = mc.get("preconditions") or mc.get("operating_conditions") or mc.get("assumptions")
        if not is_non_empty(pre):
            errors.append(
                {
                    "code": "MISSING_PRECONDITIONS",
                    "message": "paper_card.methods_and_conditions must explicitly list enabling 'preconditions' (or state explicitly if unreported).",
                }
            )
        if not mc.get("anchors"):
            warnings.append(
                {
                    "code": "CARD_FIELD_NO_ANCHOR",
                    "message": "paper_card.methods_and_conditions has no top-level anchors.",
                }
            )
    elif isinstance(mc, str):
        warnings.append(
            {
                "code": "UNSTRUCTURED_METHODS_FIELD",
                "message": "paper_card.methods_and_conditions should be an object with 'summary', 'preconditions', and 'anchors'.",
            }
        )

    # Check key_findings each have preconditions / scope and anchors
    kf = card.get("key_findings")
    if isinstance(kf, list):
        for idx, item in enumerate(kf):
            if isinstance(item, dict):
                if not is_non_empty(item.get("preconditions") or item.get("conditions")):
                    errors.append(
                        {
                            "code": "FINDING_MISSING_PRECONDITIONS",
                            "message": f"paper_card.key_findings[{idx}] is missing 'preconditions' specifying under what conditions the finding holds.",
                        }
                    )
                if not item.get("anchors"):
                    errors.append(
                        {
                            "code": "FINDING_MISSING_ANCHOR",
                            "message": f"paper_card.key_findings[{idx}] has no source anchors.",
                        }
                    )

    # Cross-check diagnostics vs unreported_or_uncertain
    diag = outline.get("diagnostics", {})
    if diag.get("formula_or_figure_gaps") or diag.get("needs_ocr"):
        unrep = card.get("unreported_or_uncertain")
        if not is_non_empty(unrep):
            warnings.append(
                {
                    "code": "DIAGNOSTICS_NOT_REFLECTED",
                    "message": "Parser detected formula/figure gaps or OCR needs, but paper_card.unreported_or_uncertain is empty.",
                }
            )

    return {"passed": len(errors) == 0, "errors": errors, "warnings": warnings}


def check_anchors_and_quotes(
    notes: Dict[str, Any], paragraphs_data: Dict[str, Any], outline: Dict[str, Any], threshold: float = 0.85
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    paragraphs = paragraphs_data.get("paragraphs", [])
    p_map: Dict[str, Dict[str, Any]] = {p["paragraph_id"]: p for p in paragraphs}
    all_refs_norm = {normalize_text(r) for r in outline.get("detected_figures_tables_equations", [])}

    anchors = collect_anchors(notes)
    if not anchors:
        errors.append({"code": "NO_ANCHORS_FOUND", "message": "No source anchors found anywhere in notes."})
        return {
            "passed": False,
            "total_anchors": 0,
            "verified_anchors": 0,
            "hit_rate": 0.0,
            "errors": errors,
            "warnings": warnings,
        }

    verified = 0
    for loc, anc in anchors:
        pid = str(anc.get("paragraph_id", "")).strip()
        page = anc.get("page")
        sid = str(anc.get("section_id", "")).strip()
        quote = str(anc.get("verbatim_quote", "")).strip()
        fig_tab = str(anc.get("figure_or_table", "")).strip()

        anchor_ok = True
        if not pid or pid not in p_map:
            errors.append(
                {
                    "code": "INVALID_PARAGRAPH_ID",
                    "location": loc,
                    "message": f"Anchor paragraph_id '{pid}' does not exist in paragraphs.json.",
                }
            )
            anchor_ok = False
            continue

        p_obj = p_map[pid]

        # Page verification
        if page is None:
            errors.append(
                {
                    "code": "MISSING_PAGE_NUMBER",
                    "location": loc,
                    "message": f"Anchor at {loc} (paragraph {pid}) is missing 'page'.",
                }
            )
            anchor_ok = False
        else:
            try:
                page_int = int(page)
                if page_int != int(p_obj["page"]):
                    errors.append(
                        {
                            "code": "PAGE_MISMATCH",
                            "location": loc,
                            "message": f"Anchor cites page {page_int}, but paragraph {pid} is on page {p_obj['page']}.",
                        }
                    )
                    anchor_ok = False
            except (ValueError, TypeError):
                errors.append(
                    {
                        "code": "INVALID_PAGE_TYPE",
                        "location": loc,
                        "message": f"Anchor page '{page}' is not an integer.",
                    }
                )
                anchor_ok = False

        # Section verification
        if sid and sid != p_obj["section_id"] and not p_obj["section_id"].startswith(sid + "."):
            errors.append(
                {
                    "code": "SECTION_ANCHOR_MISMATCH",
                    "location": loc,
                    "message": f"Anchor cites section '{sid}', but paragraph {pid} belongs to '{p_obj['section_id']}'.",
                }
            )
            anchor_ok = False

        # Figure/Table reference check
        if fig_tab:
            norm_ft = normalize_text(fig_tab)
            if all_refs_norm and norm_ft not in all_refs_norm:
                # Check if mentioned directly in paragraph text
                if norm_ft not in normalize_text(p_obj["text"]):
                    warnings.append(
                        {
                            "code": "UNCONFIRMED_FIGURE_OR_TABLE",
                            "location": loc,
                            "message": f"Cited figure/table '{fig_tab}' was not detected in paragraph {pid} or document reference index.",
                        }
                    )

        # Verbatim quote verification
        if not quote:
            errors.append(
                {
                    "code": "MISSING_VERBATIM_QUOTE",
                    "location": loc,
                    "message": f"Anchor at {loc} (paragraph {pid}) is missing 'verbatim_quote'.",
                }
            )
            anchor_ok = False
        elif len(quote) < 6:
            warnings.append(
                {
                    "code": "TOO_SHORT_QUOTE",
                    "location": loc,
                    "message": f"verbatim_quote '{quote}' is very short (<6 chars); provide a longer verifiable span.",
                }
            )
        else:
            score = fuzzy_substring_score(quote, p_obj["text"])
            if score < threshold:
                # Search whole document to distinguish misplaced anchor vs fabricated quote
                best_other: Tuple[float, Optional[Dict[str, Any]]] = (0.0, None)
                for other_p in paragraphs:
                    if other_p["paragraph_id"] == pid:
                        continue
                    s_other = fuzzy_substring_score(quote, other_p["text"])
                    if s_other > best_other[0]:
                        best_other = (s_other, other_p)

                if best_other[1] is not None and best_other[0] >= threshold:
                    op = best_other[1]
                    errors.append(
                        {
                            "code": "MISPLACED_QUOTE_ANCHOR",
                            "location": loc,
                            "message": (
                                f"Quote not found in {pid} (p.{p_obj['page']}, score={score:.2f}), "
                                f"but matched {op['paragraph_id']} (p.{op['page']}, section {op['section_id']}, score={best_other[0]:.2f})."
                            ),
                            "suggested_anchor": {
                                "page": op["page"],
                                "section_id": op["section_id"],
                                "paragraph_id": op["paragraph_id"],
                            },
                        }
                    )
                else:
                    errors.append(
                        {
                            "code": "FABRICATED_OR_UNVERIFIED_QUOTE",
                            "location": loc,
                            "message": (
                                f"verbatim_quote '{quote[:80]}' does not match paragraph {pid} (score={score:.2f}) "
                                f"or any other paragraph in the source (best={best_other[0]:.2f})."
                            ),
                        }
                    )
                anchor_ok = False

        if anchor_ok:
            verified += 1

    hit_rate = verified / max(1, len(anchors))
    return {
        "passed": len(errors) == 0,
        "total_anchors": len(anchors),
        "verified_anchors": verified,
        "hit_rate": round(hit_rate, 4),
        "errors": errors,
        "warnings": warnings,
    }


def check_terminology_consistency(notes: Dict[str, Any]) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    items = notes.get("knowledge_items", [])
    if not isinstance(items, list) or not items:
        warnings.append(
            {
                "code": "EMPTY_KNOWLEDGE_ITEMS",
                "message": "knowledge_items is empty; no searchable concepts/variables extracted.",
            }
        )
        return {"passed": True, "item_count": 0, "errors": errors, "warnings": warnings}

    canonical_seen: Dict[str, str] = {}
    alias_to_item: Dict[str, str] = {}
    abbrev_to_canonical: Dict[str, str] = {}

    for idx, item in enumerate(items):
        kid = str(item.get("item_id", f"K{idx+1:02d}"))
        term = str(item.get("canonical_term", "")).strip()
        if not term:
            errors.append(
                {
                    "code": "MISSING_CANONICAL_TERM",
                    "message": f"knowledge_items[{idx}] ('{kid}') is missing 'canonical_term'.",
                }
            )
            continue

        norm_term = normalize_text(term)
        if norm_term in canonical_seen:
            errors.append(
                {
                    "code": "DUPLICATE_CANONICAL_TERM",
                    "message": f"Duplicate canonical_term '{term}' in {kid} and {canonical_seen[norm_term]}. Merge into one normalized entry.",
                }
            )
        else:
            canonical_seen[norm_term] = kid

        # Check if canonical_term collides with an alias/abbreviation already registered
        if norm_term in alias_to_item and alias_to_item[norm_term] != kid:
            errors.append(
                {
                    "code": "SYNONYM_FRAGMENTATION",
                    "message": f"canonical_term '{term}' in {kid} is already listed as an alias/abbreviation of {alias_to_item[norm_term]}. Deduplicate them.",
                }
            )

        aliases = item.get("aliases", []) or []
        abbrevs = item.get("abbreviations", []) or []

        for al in list(aliases) + list(abbrevs):
            norm_al = normalize_text(str(al))
            if not norm_al:
                continue
            if norm_al in canonical_seen and canonical_seen[norm_al] != kid:
                errors.append(
                    {
                        "code": "SYNONYM_FRAGMENTATION",
                        "message": f"Alias/abbreviation '{al}' in {kid} collides with canonical_term of {canonical_seen[norm_al]}. Deduplicate them.",
                    }
                )
            elif norm_al in alias_to_item and alias_to_item[norm_al] != kid:
                warnings.append(
                    {
                        "code": "SHARED_ALIAS_OR_ABBREV",
                        "message": f"Term/abbreviation '{al}' appears in both {alias_to_item[norm_al]} and {kid}; confirm whether they are distinct concepts.",
                    }
                )
            else:
                alias_to_item[norm_al] = kid

        for ab in abbrevs:
            ab_clean = str(ab).strip()
            if not ab_clean:
                continue
            if ab_clean in abbrev_to_canonical and abbrev_to_canonical[ab_clean] != norm_term:
                errors.append(
                    {
                        "code": "CONFLICTING_ABBREVIATION",
                        "message": f"Abbreviation '{ab_clean}' maps to conflicting canonical terms ('{abbrev_to_canonical[ab_clean]}' vs '{norm_term}').",
                    }
                )
            else:
                abbrev_to_canonical[ab_clean] = norm_term

        if not item.get("anchors"):
            errors.append(
                {
                    "code": "KNOWLEDGE_ITEM_NO_ANCHOR",
                    "message": f"knowledge_items[{idx}] ('{kid}: {term}') has no source anchors.",
                }
            )

    return {
        "passed": len(errors) == 0,
        "item_count": len(items),
        "unique_canonical_terms": len(canonical_seen),
        "errors": errors,
        "warnings": warnings,
    }


def check_harbor_contract(
    result_json: Optional[Dict[str, Any]],
    case_json: Optional[Dict[str, Any]],
    has_verification_errors: bool,
) -> Dict[str, Any]:
    if result_json is None:
        return {"passed": True, "checked": False, "errors": [], "warnings": []}

    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    required_base = ["case_id", "status", "sources", "uncertainty", "change_records"]
    for key in required_base:
        if key not in result_json:
            errors.append(
                {
                    "code": "HARBOR_MISSING_FIELD",
                    "message": f"result.json is missing required Harbor field '{key}'.",
                }
            )

    status = result_json.get("status")
    if status not in VALID_HARBOR_STATUSES:
        errors.append(
            {
                "code": "HARBOR_INVALID_STATUS",
                "message": f"result.json status '{status}' must be one of {sorted(VALID_HARBOR_STATUSES)}.",
            }
        )
    elif status == "success" and has_verification_errors:
        errors.append(
            {
                "code": "DISHONEST_SUCCESS_STATUS",
                "message": "result.json declares status='success' despite unresolved verification errors. Fix errors or downgrade status to 'partial'.",
            }
        )

    if case_json:
        exp_case_id = case_json.get("case_id") or case_json.get("id")
        if exp_case_id and result_json.get("case_id") != exp_case_id:
            errors.append(
                {
                    "code": "CASE_ID_MISMATCH",
                    "message": f"result.json case_id '{result_json.get('case_id')}' does not match case.json '{exp_case_id}'.",
                }
            )

        # Dynamically enforce output_contract fields from case.json if present
        oc = case_json.get("output_contract")
        contract_fields: List[str] = []
        if isinstance(oc, dict):
            if isinstance(oc.get("required_fields"), list):
                contract_fields.extend(str(f) for f in oc["required_fields"])
            elif isinstance(oc.get("fields"), list):
                contract_fields.extend(str(f) for f in oc["fields"])
            elif isinstance(oc.get("fields"), dict):
                contract_fields.extend(str(k) for k in oc["fields"].keys())
            elif isinstance(oc.get("required"), list):
                contract_fields.extend(str(f) for f in oc["required"])
        elif isinstance(oc, list):
            contract_fields.extend(str(f) for f in oc)

        for cf in contract_fields:
            if cf not in result_json or result_json[cf] is None:
                errors.append(
                    {
                        "code": "OUTPUT_CONTRACT_VIOLATION",
                        "message": f"result.json is missing required output_contract field '{cf}' declared in case.json.",
                    }
                )

    return {
        "passed": len(errors) == 0,
        "checked": True,
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify structured literature notes and Harbor result.json.")
    parser.add_argument("--outline", required=True, help="Path to paper_outline.json")
    parser.add_argument("--paragraphs", required=True, help="Path to paragraphs.json")
    parser.add_argument("--notes", required=True, help="Path to structured notes / paper_card JSON")
    parser.add_argument("--result-json", default=None, help="Optional path to /app/output/result.json")
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json")
    parser.add_argument("--quote-threshold", type=float, default=0.85, help="Fuzzy match threshold for verbatim quotes (default 0.85)")
    parser.add_argument("--report", default=None, help="Optional path to write verification_report.json")
    args = parser.parse_args()

    outline = json.loads(Path(args.outline).read_text(encoding="utf-8"))
    paragraphs_data = json.loads(Path(args.paragraphs).read_text(encoding="utf-8"))
    notes = json.loads(Path(args.notes).read_text(encoding="utf-8"))

    result_json = json.loads(Path(args.result_json).read_text(encoding="utf-8")) if args.result_json else None
    case_json = json.loads(Path(args.case_json).read_text(encoding="utf-8")) if args.case_json else None

    sec_res = check_section_alignment(notes, outline)
    card_res = check_paper_card(notes, outline)
    anc_res = check_anchors_and_quotes(notes, paragraphs_data, outline, threshold=args.quote_threshold)
    term_res = check_terminology_consistency(notes)

    core_errors = (
        len(sec_res["errors"])
        + len(card_res["errors"])
        + len(anc_res["errors"])
        + len(term_res["errors"])
    )
    harbor_res = check_harbor_contract(result_json, case_json, has_verification_errors=(core_errors > 0))

    total_errors = core_errors + len(harbor_res["errors"])
    total_warnings = (
        len(sec_res["warnings"])
        + len(card_res["warnings"])
        + len(anc_res["warnings"])
        + len(term_res["warnings"])
        + len(harbor_res["warnings"])
    )

    report = {
        "passed": total_errors == 0,
        "total_errors": total_errors,
        "total_warnings": total_warnings,
        "checks": {
            "section_alignment": sec_res,
            "paper_card_completeness": card_res,
            "anchors_and_quotes": anc_res,
            "terminology_consistency": term_res,
            "harbor_output_contract": harbor_res,
        },
    }

    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
