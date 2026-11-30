#!/usr/bin/env python3
"""
Deterministic Scientific Literature Translation Verifier.

Zero external dependencies (Python 3 standard library only).
Audits:
  (a) 100% 1-to-1 segment coverage, ordering, duplicates, and empty targets
  (b) Locked glossary consistency across Title, Abstract, Body, Captions, Tables, Conclusion
  (c) Number, SI unit, LaTeX/chemical formula, figure/table label, and citation preservation
  (d) High-risk negation and epistemic/scope qualifier consistency
  (e) Harbor /app/output/result.json output_contract completeness
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


DISPLAY_MATH_RE = re.compile(r"\$\$.+?\$\$|\\\[.+?\\\]", re.DOTALL)
INLINE_MATH_RE = re.compile(r"(?<!\$)\$(?!\$)(?:\\.|[^$\\])+\$(?!\$)|\\\(.+?\\\)")
CHEM_FORMULA_RE = re.compile(
    r"\b(?!(?:[A-Z])\d{3,}\b)"
    r"(?:(?:[A-Z][a-z]?){2,}\d+(?:[A-Z][a-z]?\d*)*"
    r"|[A-Z][a-z]?\d+[A-Z][a-z]?\d*"
    r"|(?:H|O|N|F|Cl|Br|I)2)\b"
)

NUMERIC_CITE_RE = re.compile(r"\[\s*(\d+(?:\s*[-–—,]\s*\d+)*)\s*\]")
AUTHOR_YEAR_CITE_RE = re.compile(
    r"\(([A-Z][A-Za-z\-]+(?:\s+(?:et\s+al\.|and\s+[A-Z][A-Za-z\-]+|&\s+[A-Z][A-Za-z\-]+))?,\s*(?:19|20)\d{2}[a-z]?"
    r"(?:;\s*[A-Z][A-Za-z\-]+(?:\s+(?:et\s+al\.|and\s+[A-Z][A-Za-z\-]+|&\s+[A-Z][A-Za-z\-]+))?,\s*(?:19|20)\d{2}[a-z]?)*)\)"
)
FIG_TABLE_NUM_RE = re.compile(
    r"\b(?:Fig(?:ure)?s?\.?|Table|Tables|Eq(?:uation)?s?\.?|Scheme)\s*\(?\s*(\d+[A-Za-z]?(?:\.\d+)?)\s*\)?",
    re.IGNORECASE,
)

NUMBER_RE = re.compile(r"(?<!\w)(\d+(?:\.\d+)?)(?!\w)")
SI_UNITS_LIST = [
    "kJ/mol", "kcal/mol", "mA cm^-2", "mA/cm2", "mA/cm²", "m²/g", "m^2/g",
    "wt%", "vol%", "at%", "nm", "μm", "µm", "um", "mm", "cm", "mL", "μL", "µL",
    "mg", "μg", "µg", "kg", "mmol", "μmol", "mol", "mM", "μM", "eV", "meV",
    "°C", "℃", "kPa", "MPa", "GPa", "Pa", "MHz", "GHz", "kHz", "Hz",
    "mW", "kW", "mV", "mA", "μA", "ms", "ns", "ps", "h", "min", "K", "rpm", "ppm", "ppb",
]
UNIT_EQUIVALENTS: Dict[str, List[str]] = {
    "°C": ["°C", "℃", "摄氏度"],
    "℃": ["℃", "°C", "摄氏度"],
    "μm": ["μm", "µm", "um", "微米"],
    "µm": ["µm", "μm", "um", "微米"],
    "μL": ["μL", "µL", "uL", "微升"],
    "µL": ["µL", "μL", "uL", "微升"],
    "μg": ["μg", "µg", "ug", "微克"],
    "µg": ["µg", "μg", "ug", "微克"],
    "μmol": ["μmol", "µmol", "umol", "微摩尔"],
    "m²/g": ["m²/g", "m^2/g", "m2/g"],
    "m^2/g": ["m^2/g", "m²/g", "m2/g"],
    "mA/cm²": ["mA/cm²", "mA/cm2", "mA cm^-2", "mA·cm^-2"],
    "mA/cm2": ["mA/cm2", "mA/cm²", "mA cm^-2", "mA·cm^-2"],
    "mA cm^-2": ["mA cm^-2", "mA/cm²", "mA/cm2", "mA·cm^-2"],
    "wt%": ["wt%", "wt %", "质量分数"],
    "vol%": ["vol%", "vol %", "体积分数"],
    "h": ["h", "hr", "hrs", "小时"],
    "min": ["min", "分钟"],
    "K": ["K", "开尔文"],
}

STRONG_NEGATION_RE = re.compile(
    r"\b(?:not|never|neither|nor|without|cannot|can't|fail(?:ed|s)?\s+to|lack(?:s|ing)?\s+of|"
    r"absence\s+of|ruled\s+out|unless|rather\s+than|instead\s+of|no\s+(?:significant|evidence|effect|change|difference|detectable|observable))\b",
    re.IGNORECASE,
)
ZH_NEGATION_RE = re.compile(
    r"(?:不|未|无|非|没|没有|不能|无法|并非|缺乏|缺少|很少|几乎不|除非|而非|而不是|排除|既不|也不|零|免于|未见|未观察到)"
)

QUALIFIER_MAP: List[Tuple[re.Pattern, re.Pattern, str]] = [
    (
        re.compile(r"\b(?:only|solely|merely)\b", re.IGNORECASE),
        re.compile(r"(?:仅|只|仅仅|只是|唯有|单独|单纯)"),
        "restrictive qualifier (only/solely/merely)",
    ),
    (
        re.compile(r"\b(?:at\s+least)\b", re.IGNORECASE),
        re.compile(r"(?:至少|不少于|最低|≥|>=)"),
        "lower-bound qualifier (at least)",
    ),
    (
        re.compile(r"\b(?:at\s+most|up\s+to)\b", re.IGNORECASE),
        re.compile(r"(?:至多|最多|高达|最高可达|可达|不超过|≤|<=)"),
        "upper-bound qualifier (at most / up to)",
    ),
    (
        re.compile(r"\b(?:may|might|could|suggests?|indicates?|possibly|potentially|preliminary)\b", re.IGNORECASE),
        re.compile(r"(?:可能|或许|也许|表明|提示|暗示|潜在|初步|有望|倾向于|推测)"),
        "epistemic hedge (may/might/suggests/potentially)",
    ),
]

UNVERIFIED_TAG_RE = re.compile(r"\[(UNVERIFIED|UNTRANSLATED)(?::[^\]]*)?\]", re.IGNORECASE)


def normalize_math(expr: str) -> str:
    return re.sub(r"\s+", "", expr.strip())


def extract_numbers_outside_citations(text: str) -> List[str]:
    cleaned = DISPLAY_MATH_RE.sub(" ", text)
    cleaned = INLINE_MATH_RE.sub(" ", cleaned)
    cleaned = NUMERIC_CITE_RE.sub(" ", cleaned)
    cleaned = AUTHOR_YEAR_CITE_RE.sub(" ", cleaned)
    cleaned = CHEM_FORMULA_RE.sub(" ", cleaned)
    return NUMBER_RE.findall(cleaned)


def extract_units(text: str) -> List[str]:
    cleaned = DISPLAY_MATH_RE.sub(" ", INLINE_MATH_RE.sub(" ", text))
    found: List[str] = []
    for unit in SI_UNITS_LIST:
        pat = re.compile(rf"(?<!\w)\d+(?:\.\d+)?\s*{re.escape(unit)}(?!\w)")
        if pat.search(cleaned):
            found.append(unit)
    return found


def check_contract(result_path: Path, case_path: Optional[Path]) -> Tuple[bool, List[Dict[str, Any]]]:
    issues: List[Dict[str, Any]] = []
    if not result_path.exists():
        issues.append(
            {
                "seg_id": "CONTRACT",
                "category": "contract_missing",
                "severity": "error",
                "detail": f"Result file not found: {result_path}",
                "suggested_fix": "Run export_bilingual.py with --out-result /app/output/result.json",
            }
        )
        return False, issues

    try:
        res = json.loads(result_path.read_text(encoding="utf-8"))
    except Exception as exc:
        issues.append(
            {
                "seg_id": "CONTRACT",
                "category": "contract_invalid_json",
                "severity": "error",
                "detail": f"Invalid JSON in {result_path}: {exc}",
                "suggested_fix": "Fix JSON syntax errors.",
            }
        )
        return False, issues

    required_base = ["case_id", "status", "sources", "uncertainty", "change_records"]
    valid_statuses = {"success", "partial", "cannot_determine", "refused", "failed"}
    for field in required_base:
        if field not in res:
            issues.append(
                {
                    "seg_id": "CONTRACT",
                    "category": "contract_missing_field",
                    "severity": "error",
                    "detail": f"Missing required Harbor field `{field}` in result.json",
                    "suggested_fix": f"Populate `{field}` in /app/output/result.json.",
                }
            )
    if res.get("status") not in valid_statuses:
        issues.append(
            {
                "seg_id": "CONTRACT",
                "category": "contract_invalid_status",
                "severity": "error",
                "detail": f"Invalid status `{res.get('status')}`; must be one of {sorted(valid_statuses)}",
                "suggested_fix": "Set status honestly to success/partial/cannot_determine/refused/failed.",
            }
        )

    if case_path and case_path.exists():
        try:
            case_data = json.loads(case_path.read_text(encoding="utf-8"))
            expected_case_id = case_data.get("case_id") or case_data.get("id")
            if expected_case_id and res.get("case_id") != expected_case_id:
                issues.append(
                    {
                        "seg_id": "CONTRACT",
                        "category": "contract_case_id_mismatch",
                        "severity": "error",
                        "detail": f"case_id `{res.get('case_id')}` != expected `{expected_case_id}`",
                        "suggested_fix": f"Set case_id to `{expected_case_id}`.",
                    }
                )

            contract = case_data.get("output_contract")
            required_keys: List[str] = []
            if isinstance(contract, dict):
                if isinstance(contract.get("required"), list):
                    required_keys.extend(str(k) for k in contract["required"])
                elif isinstance(contract.get("fields"), dict):
                    required_keys.extend(str(k) for k in contract["fields"].keys())
                elif isinstance(contract.get("fields"), list):
                    for item in contract["fields"]:
                        if isinstance(item, str):
                            required_keys.append(item)
                        elif isinstance(item, dict) and item.get("name"):
                            required_keys.append(str(item["name"]))
                else:
                    required_keys.extend(str(k) for k in contract.keys())
            elif isinstance(contract, list):
                required_keys.extend(str(k) for k in contract)

            for key in required_keys:
                if key not in res:
                    issues.append(
                        {
                            "seg_id": "CONTRACT",
                            "category": "contract_missing_custom_field",
                            "severity": "error",
                            "detail": f"Missing output_contract field `{key}` declared in case.json",
                            "suggested_fix": f"Include `{key}` in result.json.",
                        }
                    )
        except Exception as exc:
            issues.append(
                {
                    "seg_id": "CONTRACT",
                    "category": "contract_case_parse_warning",
                    "severity": "warning",
                    "detail": f"Could not parse case.json for contract check: {exc}",
                    "suggested_fix": "Inspect case.json format.",
                }
            )

    return all(i["severity"] != "error" for i in issues), issues


def main() -> int:
    parser = argparse.ArgumentParser(description="Deterministically verify scientific literature translations.")
    parser.add_argument("--segments", required=True, help="Path to segments.json")
    parser.add_argument("--translation", required=True, help="Path to translations.json")
    parser.add_argument("--glossary", help="Path to glossary_locked.json")
    parser.add_argument("--result-json", help="Optional path to /app/output/result.json for Harbor contract check")
    parser.add_argument("--case-json", help="Optional path to /input/case.json for Harbor contract check")
    parser.add_argument("--out-report", default="/app/work/verification_report.json", help="Output path for verification_report.json")
    parser.add_argument("--strict", action="store_true", help="Exit with code 2 if any error-level issue is detected")
    args = parser.parse_args()

    seg_data = json.loads(Path(args.segments).read_text(encoding="utf-8"))
    trans_data = json.loads(Path(args.translation).read_text(encoding="utf-8"))
    src_segments: List[Dict[str, Any]] = seg_data.get("segments", [])
    tgt_segments: List[Dict[str, Any]] = trans_data.get("segments", trans_data if isinstance(trans_data, list) else [])

    locked_terms: List[Dict[str, Any]] = []
    if args.glossary and Path(args.glossary).exists():
        g_data = json.loads(Path(args.glossary).read_text(encoding="utf-8"))
        for t in g_data.get("terms", []):
            if t.get("lock_status") == "locked" and str(t.get("target_term", "")).strip():
                locked_terms.append(t)

    issues: List[Dict[str, Any]] = []
    human_review: List[Dict[str, Any]] = []

    src_ids = [s["seg_id"] for s in src_segments]
    src_map = {s["seg_id"]: s for s in src_segments}
    tgt_ids = [t.get("seg_id") for t in tgt_segments]

    seen_tgt: Dict[str, int] = {}
    tgt_map: Dict[str, Dict[str, Any]] = {}
    for t in tgt_segments:
        sid = t.get("seg_id")
        if not sid:
            issues.append({
                "seg_id": "UNKNOWN",
                "category": "missing_seg_id",
                "severity": "error",
                "detail": "Translation entry missing `seg_id`.",
                "suggested_fix": "Add exact seg_id matching segments.json.",
            })
            continue
        seen_tgt[sid] = seen_tgt.get(sid, 0) + 1
        if seen_tgt[sid] > 1:
            issues.append({
                "seg_id": sid,
                "category": "duplicate_segment",
                "severity": "error",
                "detail": f"Duplicate translation entry for {sid}.",
                "suggested_fix": f"Keep exactly one entry for {sid}.",
            })
        else:
            tgt_map[sid] = t

    missing_ids = [sid for sid in src_ids if sid not in tgt_map]
    extra_ids = [sid for sid in tgt_ids if sid and sid not in src_map]
    for sid in missing_ids:
        issues.append({
            "seg_id": sid,
            "category": "missing_segment",
            "severity": "error",
            "detail": f"Source segment {sid} ({src_map[sid].get('section')}) is missing from translations.",
            "suggested_fix": f"Translate {sid} and insert it in exact order.",
        })
    for sid in extra_ids:
        issues.append({
            "seg_id": sid,
            "category": "extra_segment",
            "severity": "error",
            "detail": f"Translated segment {sid} does not exist in source segments.json.",
            "suggested_fix": f"Remove unknown segment {sid}.",
        })

    common_tgt_order = [sid for sid in tgt_ids if sid in src_map]
    expected_common_order = [sid for sid in src_ids if sid in tgt_map]
    if common_tgt_order != expected_common_order:
        issues.append({
            "seg_id": "ORDER",
            "category": "segment_order_mismatch",
            "severity": "error",
            "detail": "Segment ordering in translations.json does not match segments.json.",
            "suggested_fix": "Reorder translations.json to match source seg_id sequence exactly.",
        })

    glossary_checks = 0
    glossary_passes = 0
    num_unit_checks = 0
    num_unit_passes = 0
    formula_checks = 0
    formula_passes = 0
    citation_checks = 0
    citation_passes = 0
    negation_alerts = 0

    for src in src_segments:
        sid = src["seg_id"]
        if sid not in tgt_map:
            continue
        tgt = tgt_map[sid]
        s_text = src.get("source_text", "")
        t_text = str(tgt.get("target_text", "")).strip()
        sec = src.get("section", "")
        seg_type = src.get("segment_type", "body")

        if not t_text:
            issues.append({
                "seg_id": sid,
                "category": "empty_translation",
                "severity": "error",
                "detail": f"Segment {sid} has empty target_text.",
                "suggested_fix": f"Provide faithful translation or explicit [UNTRANSLATED: reason] for {sid}.",
            })
            continue

        tag_matches = UNVERIFIED_TAG_RE.findall(t_text)
        if tag_matches or tgt.get("confidence") == "low" or "ocr_derived" in src.get("flags", []) or "image_only_page" in src.get("flags", []):
            human_review.append({
                "seg_id": sid,
                "section": sec,
                "page": src.get("page"),
                "category": "flagged_uncertainty",
                "reason": "; ".join(
                    filter(
                        None,
                        [
                            f"Inline tags: {', '.join(set(tag_matches))}" if tag_matches else "",
                            "Low confidence marked by translator" if tgt.get("confidence") == "low" else "",
                            f"Source flags: {', '.join(src.get('flags', []))}" if src.get("flags") else "",
                        ],
                    )
                ),
                "recommended_action": "Verify against original PDF/page image and confirm final wording.",
            })

        if "[UNTRANSLATED" in t_text.upper() or seg_type == "reference":
            continue

        for term in locked_terms:
            source_forms = [term["source_term"]] + list(term.get("variants", []))
            matched_source = None
            for sf in source_forms:
                if not sf:
                    continue
                if re.search(rf"(?<!\w){re.escape(sf)}(?!\w)", s_text, re.IGNORECASE):
                    matched_source = sf
                    break
            if matched_source:
                glossary_checks += 1
                expected_targets = [term["target_term"]] + list(term.get("accepted_target_variants", []))
                if any(et and et in t_text for et in expected_targets):
                    glossary_passes += 1
                else:
                    issues.append({
                        "seg_id": sid,
                        "category": "glossary_violation",
                        "severity": "error",
                        "detail": (
                            f"[{sec}] Term '{matched_source}' ({term.get('term_id')}) requires locked translation "
                            f"'{term['target_term']}' (accepted: {expected_targets}), not found in target."
                        ),
                        "suggested_fix": f"Replace drifting translation in {sid} with '{term['target_term']}'.",
                    })

        src_nums = extract_numbers_outside_citations(s_text)
        for num in src_nums:
            num_unit_checks += 1
            if num in t_text:
                num_unit_passes += 1
            else:
                issues.append({
                    "seg_id": sid,
                    "category": "number_mismatch",
                    "severity": "error",
                    "detail": f"Numeric value '{num}' in source {sid} not found in target.",
                    "suggested_fix": f"Restore exact number '{num}' in {sid}.",
                })

        src_units = extract_units(s_text)
        for unit in src_units:
            num_unit_checks += 1
            equivalents = UNIT_EQUIVALENTS.get(unit, [unit])
            if any(eq in t_text for eq in equivalents):
                num_unit_passes += 1
            else:
                issues.append({
                    "seg_id": sid,
                    "category": "unit_mismatch",
                    "severity": "error",
                    "detail": f"SI/scientific unit '{unit}' in source {sid} not found in target.",
                    "suggested_fix": f"Preserve unit '{unit}' in {sid}.",
                })

        src_math = [m.group(0) for m in DISPLAY_MATH_RE.finditer(s_text)]
        src_math.extend(m.group(0) for m in INLINE_MATH_RE.finditer(s_text))
        t_norm_all = normalize_math(t_text)
        for expr in src_math:
            formula_checks += 1
            if normalize_math(expr) in t_norm_all:
                formula_passes += 1
            else:
                issues.append({
                    "seg_id": sid,
                    "category": "formula_mismatch",
                    "severity": "error",
                    "detail": f"Math formula '{expr}' in source {sid} altered or missing in target.",
                    "suggested_fix": f"Preserve formula '{expr}' verbatim in {sid}.",
                })

        plain_src = INLINE_MATH_RE.sub(" ", DISPLAY_MATH_RE.sub(" ", s_text))
        for chem_m in CHEM_FORMULA_RE.finditer(plain_src):
            chem = chem_m.group(0)
            formula_checks += 1
            if chem in t_text:
                formula_passes += 1
            else:
                issues.append({
                    "seg_id": sid,
                    "category": "chemical_formula_mismatch",
                    "severity": "error",
                    "detail": f"Chemical formula '{chem}' in source {sid} missing in target.",
                    "suggested_fix": f"Keep chemical formula '{chem}' intact in {sid}.",
                })

        for ref_m in FIG_TABLE_NUM_RE.finditer(s_text):
            ref_num = ref_m.group(1)
            citation_checks += 1
            if re.search(rf"(?:图|表|式|公式|流程|Fig(?:ure)?\.?|Table|Eq\.?|Scheme)\s*\(?\s*{re.escape(ref_num)}\b", t_text, re.IGNORECASE):
                citation_passes += 1
            else:
                issues.append({
                    "seg_id": sid,
                    "category": "figure_table_ref_mismatch",
                    "severity": "error",
                    "detail": f"Reference '{ref_m.group(0)}' in {sid} not preserved with number '{ref_num}' in target.",
                    "suggested_fix": f"Ensure reference number '{ref_num}' appears with 图/表/式 in {sid}.",
                })

        for cite_m in NUMERIC_CITE_RE.finditer(s_text):
            cite_body = re.sub(r"\s+", "", cite_m.group(1)).replace("–", "-").replace("—", "-")
            citation_checks += 1
            t_cites = [
                re.sub(r"\s+", "", m.group(1)).replace("–", "-").replace("—", "-")
                for m in NUMERIC_CITE_RE.finditer(t_text)
            ]
            if cite_body in t_cites:
                citation_passes += 1
            else:
                issues.append({
                    "seg_id": sid,
                    "category": "citation_mismatch",
                    "severity": "error",
                    "detail": f"Numeric citation '{cite_m.group(0)}' in {sid} missing or altered in target.",
                    "suggested_fix": f"Keep exact citation marker '{cite_m.group(0)}' in {sid}.",
                })

        for ay_m in AUTHOR_YEAR_CITE_RE.finditer(s_text):
            ay_raw = ay_m.group(0)
            year_matches = re.findall(r"(?:19|20)\d{2}[a-z]?", ay_raw)
            citation_checks += 1
            if all(yr in t_text for yr in year_matches):
                citation_passes += 1
            else:
                issues.append({
                    "seg_id": sid,
                    "category": "citation_mismatch",
                    "severity": "error",
                    "detail": f"Author-year citation '{ay_raw}' in {sid} missing year(s) {year_matches} in target.",
                    "suggested_fix": f"Preserve citation '{ay_raw}' in {sid}.",
                })

        neg_hits = STRONG_NEGATION_RE.findall(plain_src)
        if neg_hits and not ZH_NEGATION_RE.search(t_text):
            negation_alerts += 1
            issues.append({
                "seg_id": sid,
                "category": "negation_polarity_risk",
                "severity": "error",
                "detail": f"Strong negation {sorted(set(h.lower() for h in neg_hits))} in source {sid}, but no negation marker found in target.",
                "suggested_fix": f"Verify polarity of {sid} so the negation is faithfully preserved.",
            })
            human_review.append({
                "seg_id": sid,
                "section": sec,
                "page": src.get("page"),
                "category": "negation_polarity_risk",
                "reason": f"Source negation {sorted(set(h.lower() for h in neg_hits))} may have been flipped or omitted.",
                "recommended_action": "Compare polarity sentence-by-sentence against source.",
            })

        for src_pat, tgt_pat, label in QUALIFIER_MAP:
            q_hits = src_pat.findall(plain_src)
            if q_hits and not tgt_pat.search(t_text):
                negation_alerts += 1
                issues.append({
                    "seg_id": sid,
                    "category": "qualifier_risk",
                    "severity": "warning",
                    "detail": f"Source {sid} contains {label} ({sorted(set(h.lower() for h in q_hits))}); verify nuance is preserved in target.",
                    "suggested_fix": f"Confirm hedge/scope wording in {sid} matches source strength.",
                })
                human_review.append({
                    "seg_id": sid,
                    "section": sec,
                    "page": src.get("page"),
                    "category": "qualifier_risk",
                    "reason": f"Source contains {label}: {sorted(set(h.lower() for h in q_hits))}",
                    "recommended_action": "Verify epistemic/scope strength was neither overstated nor weakened.",
                })

    contract_valid: Optional[bool] = None
    if args.result_json:
        contract_valid, c_issues = check_contract(
            Path(args.result_json),
            Path(args.case_json) if args.case_json else None,
        )
        issues.extend(c_issues)

    error_count = sum(1 for i in issues if i["severity"] == "error")
    warning_count = sum(1 for i in issues if i["severity"] == "warning")

    def rate(passed: int, total: int) -> float:
        return round(passed / total, 4) if total > 0 else 1.0

    covered = len([sid for sid in src_ids if sid in tgt_map and str(tgt_map[sid].get("target_text", "")).strip()])
    summary = {
        "passed": error_count == 0,
        "error_count": error_count,
        "warning_count": warning_count,
        "total_source_segments": len(src_ids),
        "covered_segments": covered,
        "segment_coverage_rate": rate(covered, len(src_ids)),
        "glossary_checks": glossary_checks,
        "glossary_consistency_rate": rate(glossary_passes, glossary_checks),
        "number_unit_checks": num_unit_checks,
        "number_unit_retention_rate": rate(num_unit_passes, num_unit_checks),
        "formula_checks": formula_checks,
        "formula_retention_rate": rate(formula_passes, formula_checks),
        "citation_checks": citation_checks,
        "citation_retention_rate": rate(citation_passes, citation_checks),
        "negation_qualifier_alerts": negation_alerts,
        "contract_valid": contract_valid,
    }

    report = {
        "summary": summary,
        "issues": issues,
        "human_review_checklist": human_review,
    }

    out_path = Path(args.out_report).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))

    if args.strict and error_count > 0:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
