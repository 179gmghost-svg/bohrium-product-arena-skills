#!/usr/bin/env python3
"""
audit_intro_related_work.py

Deterministic quality and verifiability auditor for Introduction & Related Work drafts.
Checks:
  (a) Four-pillar structural completeness (Background, Grouped Related Work, Gap, Contributions)
  (b) Boilerplate / hollow cliché opening detection (Chinese & English)
  (c) Claim-citation binding, zero hallucinated citations, metadata completeness,
      key literature coverage, uncited Related Work paragraphs, chronological dump detection
  (d) Gap derivation chain integrity & Contribution-to-evidence alignment + overclaim/metric audit
  (e) Harbor result.json contract validation

Zero third-party dependencies (Python 3.8+ standard library only).
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


BOILERPLATE_PATTERNS = [
    (
        "zh_recent_wide_attention",
        re.compile(r"近年来[^。！？\n]{0,40}(?:受到了?|引起了?|得到了?)[^。！？\n]{0,20}(?:广泛|高度|越来越多|日益)[^。！？\n]{0,10}(?:关注|重视|研究)"),
    ),
    (
        "zh_rapid_development",
        re.compile(r"随着[^。！？\n]{0,35}(?:快速发展|迅猛发展|不断发展|飞速发展|蓬勃发展)"),
    ),
    (
        "zh_important_significance",
        re.compile(r"具有(?:非常|极其|十分)?重要(?:的)?(?:理论|现实|实际|科学)?意义"),
    ),
    (
        "zh_modern_era_filler",
        re.compile(r"在当今[^。！？\n]{0,20}(?:时代|社会|背景下)"),
    ),
    (
        "en_recent_wide_attention",
        re.compile(
            r"\bIn recent years,\s+[^.!?\n]{0,80}\b(?:attracted|drawn|gained|received)\s+(?:wide|widespread|increasing|growing|considerable|significant)\s+attention\b",
            re.IGNORECASE,
        ),
    ),
    (
        "en_rapid_development",
        re.compile(r"\bWith the rapid development of\s+[^.!?\n]{0,60}", re.IGNORECASE),
    ),
    (
        "en_hot_topic",
        re.compile(r"\bhas become a\s+(?:hot|popular|crucial|key)\s+(?:topic|research area|issue)\b", re.IGNORECASE),
    ),
    (
        "en_important_role",
        re.compile(r"\bplays?\s+an?\s+(?:increasingly\s+)?(?:important|crucial|vital|pivotal)\s+role\s+in\b", re.IGNORECASE),
    ),
]

OVERCLAIM_PATTERNS = [
    ("zh_first_completely_solve", re.compile(r"(?:首次|第一次)[^。！？\n]{0,12}(?:彻底|完全)解决")),
    ("zh_outperform_all", re.compile(r"(?:全面|完全|绝对)超越(?:所有|一切|全部)")),
    ("zh_100_percent", re.compile(r"100%\s*(?:准确|正确|可靠|无误差)")),
    ("zh_unprecedented", re.compile(r"(?:史无前例|彻底消除所有|完美解决)")),
    ("en_first_ever", re.compile(r"\b(?:first ever|completely solves?|universally outperforms?|outperforms? all|eliminates? all)\b", re.IGNORECASE)),
    ("en_100_percent", re.compile(r"\b100%\s+(?:accuracy|accurate|error-free|optimal)\b", re.IGNORECASE)),
]

PLACEHOLDER_PATTERNS = [
    re.compile(r"\[(?:Fill|TBD|TODO|Insert|XX)[^\]]*\]", re.IGNORECASE),
    re.compile(r"\[待填写[^\]]*\]"),
]


def load_json(path: Optional[str]) -> Dict[str, Any]:
    if not path:
        return {}
    p = Path(path)
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def split_sections(text: str) -> Dict[str, str]:
    """Split manuscript into intro, related_work, and full_text using Markdown or LaTeX headings."""
    lines = text.splitlines()
    intro_lines: List[str] = []
    rw_lines: List[str] = []
    current = "preamble"

    heading_re = re.compile(r"^(?:#{1,3}\s+|\\section\*?\{)(.+?)(?:\})?$")
    for line in lines:
        m = heading_re.match(line.strip())
        if m:
            title = m.group(1).strip().lower()
            if any(k in title for k in ("related work", "literature review", "相关工作", "文献综述")):
                current = "related_work"
            elif any(k in title for k in ("introduction", "background", "引言", "绪论", "研究背景")):
                current = "intro"
            elif any(k in title for k in ("reference", "参考文献", "bibliography")):
                current = "references"
            elif current == "related_work" and line.strip().startswith("###"):
                # Keep subsections inside related work
                pass
            elif current == "intro" and line.strip().startswith("###"):
                pass
            else:
                if current not in ("intro", "related_work"):
                    current = "other"
        if current == "intro":
            intro_lines.append(line)
        elif current == "related_work":
            rw_lines.append(line)

    return {
        "intro": "\n".join(intro_lines).strip(),
        "related_work": "\n".join(rw_lines).strip(),
        "full_text": text,
    }


def extract_citations_from_text(
    text: str,
    pool_keys: List[str],
    pool_by_key: Dict[str, Dict[str, Any]],
) -> Tuple[Set[str], List[str], List[str]]:
    """
    Extract all citations from text (excluding References section).
    Returns: (matched_valid_keys, hallucinated_tokens, all_raw_tokens)
    """
    # Strip references section at the end so reference list entries don't count as in-text citations
    body = re.split(r"(?im)^(?:#{1,3}\s+(?:references|参考文献)|\\begin\{thebibliography\})", text)[0]

    valid_keys: Set[str] = set()
    hallucinated: List[str] = []
    raw_tokens: List[str] = []
    pool_key_set = set(pool_keys)

    # 1. Pandoc / Markdown cite keys: [@key] or [@key1; @key2] or [@key1, @key2]
    for m in re.finditer(r"\[([^\]]*@[^\]]+)\]", body):
        inner = m.group(1)
        for km in re.finditer(r"@([A-Za-z0-9_:-]+)", inner):
            k = km.group(1)
            raw_tokens.append(f"@{k}")
            if k in pool_key_set:
                valid_keys.add(k)
            else:
                hallucinated.append(k)

    # 2. LaTeX citations: \cite{k1,k2}, \citep{...}, \citet{...}
    for m in re.finditer(r"\\cite[a-zA-Z]*\*?(?:\[[^\]]*\])*\{([^}]+)\}", body):
        for part in m.group(1).split(","):
            k = part.strip()
            if not k:
                continue
            raw_tokens.append(k)
            if k in pool_key_set:
                valid_keys.add(k)
            else:
                hallucinated.append(k)

    # Parse optional References section to map numeric [n] back to exact cite_key
    ref_num_to_key: Dict[int, str] = {}
    ref_parts = re.split(r"(?im)^(?:#{1,3}\s+(?:references|参考文献)|\\begin\{thebibliography\})", text, maxsplit=1)
    if len(ref_parts) == 2:
        for rm in re.finditer(r"(?m)^\[(\d+)\]\s+(.+)$", ref_parts[1]):
            rnum = int(rm.group(1))
            rline = rm.group(2).lower()
            for ck, entry in pool_by_key.items():
                etitle = str(entry.get("title", "")).strip().lower()
                if etitle and len(etitle) >= 10 and etitle in rline:
                    ref_num_to_key[rnum] = ck
                    break

    # 3. Numeric bracket citations: [1], [1, 2], [1-3]
    for m in re.finditer(r"\[(\d+(?:\s*[-–,，]\s*\d+)*)\]", body):
        spec = m.group(1)
        nums: List[int] = []
        for piece in re.split(r"[,，]", spec):
            piece = piece.strip()
            if re.match(r"^\d+\s*[-–]\s*\d+$", piece):
                a, b = re.split(r"[-–]", piece)
                lo, hi = int(a.strip()), int(b.strip())
                if 1 <= lo <= hi and (hi - lo) <= 50:
                    nums.extend(range(lo, hi + 1))
            elif piece.isdigit():
                nums.append(int(piece))
        for n in nums:
            raw_tokens.append(f"[{n}]")
            if n in ref_num_to_key:
                valid_keys.add(ref_num_to_key[n])
            elif 1 <= n <= len(pool_keys):
                valid_keys.add(pool_keys[n - 1])
            else:
                hallucinated.append(f"[{n}]")

    # 4. Direct bracketed cite_keys like [smith2021] (exclude placeholders or author judgment tags)
    for m in re.finditer(r"\[([A-Za-z][A-Za-z0-9_-]{2,40})\]", body):
        k = m.group(1)
        if k.lower() in {"author", "tbd", "todo", "fill"}:
            continue
        if k in pool_key_set:
            raw_tokens.append(k)
            valid_keys.add(k)

    # 5. Author-Year parenthetical citations: (Smith et al., 2021) or (Smith & Lee, 2022)
    ay_re = re.compile(r"\(([A-Z][A-Za-z-]+(?:\s+(?:et\s+al\.|&|and)\s+[A-Z][A-Za-z-]+|\s+et\s+al\.)?),\s*(19\d{2}|20\d{2})[a-z]?\)")
    for m in ay_re.finditer(body):
        author_part = m.group(1)
        year_part = m.group(2)
        surname = author_part.split()[0].lower().rstrip(",.")
        raw_tokens.append(f"{author_part}, {year_part}")
        matched = False
        for ck, entry in pool_by_key.items():
            e_year = str(entry.get("year", "")).strip()
            e_auth = str(entry.get("authors", "")).lower()
            if e_year == year_part and surname in e_auth:
                valid_keys.add(ck)
                matched = True
                break
        if not matched:
            hallucinated.append(f"{author_part}, {year_part}")

    # Deduplicate hallucinated preserving order
    hallucinated_unique = list(dict.fromkeys(hallucinated))
    return valid_keys, hallucinated_unique, raw_tokens


def has_citation_in_segment(segment: str, pool_keys: List[str], pool_by_key: Dict[str, Dict[str, Any]]) -> bool:
    valid_k, hall_k, raw_t = extract_citations_from_text(segment, pool_keys, pool_by_key)
    return len(valid_k) > 0 or len(raw_t) > 0


def check_chronological_dump(related_work_text: str) -> List[str]:
    """Detect consecutive sentences listing papers purely by year (e.g., In 2019... In 2020... In 2021...)."""
    issues: List[str] = []
    year_openers = re.findall(
        r"(?:^|[。！？.!?]\s*)(?:In\s+(19\d{2}|20\d{2})[, ]|(19\d{2}|20\d{2})\s*年[，,])",
        related_work_text,
        re.MULTILINE,
    )
    years = [int(a or b) for a, b in year_openers if (a or b)]
    if len(years) >= 3:
        # Check if non-decreasing chronological sequence of >=3 sentence openers
        if all(years[i] <= years[i + 1] for i in range(len(years) - 1)):
            issues.append(
                f"Detected chronological summary listing pattern in Related Work (sentence openers by year: {years}). "
                "Reorganize by technical route / problem setting / trade-offs."
            )
    return issues


def extract_numeric_claims(text: str) -> List[str]:
    """Extract notable quantitative numbers (percentages, multipliers, decimals) from a contribution statement."""
    pattern = re.compile(r"\b\d+\.\d+%?|\b\d+%|\b\d+(?:\.\d+)?[xX×倍]\b")
    return list(dict.fromkeys(pattern.findall(text)))


def audit_harbor_result(result_data: Dict[str, Any], case_data: Dict[str, Any]) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
    errors: List[Dict[str, str]] = []
    warnings: List[Dict[str, str]] = []

    required_base = ["case_id", "status", "sources", "uncertainty", "change_records"]
    for field in required_base:
        if field not in result_data:
            errors.append({"code": "harbor_missing_field", "message": f"result.json missing required field: '{field}'."})

    valid_statuses = {"completed", "partial", "needs_human_review", "failed"}
    if result_data.get("status") not in valid_statuses:
        errors.append(
            {
                "code": "harbor_invalid_status",
                "message": f"result.json 'status' must be one of {sorted(valid_statuses)}, got '{result_data.get('status')}'.",
            }
        )

    expected_case_id = case_data.get("case_id") or case_data.get("id")
    if expected_case_id and result_data.get("case_id") != expected_case_id:
        errors.append(
            {
                "code": "harbor_case_id_mismatch",
                "message": f"result.json case_id '{result_data.get('case_id')}' does not match case.json '{expected_case_id}'.",
            }
        )

    # Check output_contract required fields from case.json
    output_contract = case_data.get("output_contract", {})
    contract_fields: List[str] = []
    if isinstance(output_contract, dict):
        if isinstance(output_contract.get("required_fields"), list):
            contract_fields = [str(f) for f in output_contract["required_fields"]]
        elif isinstance(output_contract.get("fields"), list):
            contract_fields = [str(f) for f in output_contract["fields"]]
        else:
            # Some contracts list fields directly as dict keys
            for k in output_contract.keys():
                if k not in {"description", "notes", "format"}:
                    contract_fields.append(str(k))
    elif isinstance(output_contract, list):
        contract_fields = [str(f) for f in output_contract]

    for cf in contract_fields:
        if cf not in result_data:
            errors.append(
                {
                    "code": "harbor_contract_field_missing",
                    "message": f"result.json missing output_contract field declared in case.json: '{cf}'.",
                }
            )

    return errors, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description="Deterministic quality & verifiability auditor for Intro & Related Work.")
    parser.add_argument("--manuscript", default="", help="Path to draft or rendered manuscript (.md or .tex).")
    parser.add_argument("--evidence-matrix", default="", help="Path to completed evidence_matrix.json.")
    parser.add_argument("--claims-inventory", default="", help="Path to paper_claims_inventory.json.")
    parser.add_argument("--result-json", default="", help="Optional path to /app/output/result.json for Harbor contract audit.")
    parser.add_argument("--case-json", default="", help="Optional path to /input/case.json.")
    parser.add_argument("--output", default="", help="Optional path to write audit_report.json.")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if any blocking errors are found.")
    args = parser.parse_args()

    errors: List[Dict[str, str]] = []
    warnings: List[Dict[str, str]] = []
    fix_suggestions: List[str] = []

    case_data = load_json(args.case_json)
    matrix = load_json(args.evidence_matrix)
    claims_inv = load_json(args.claims_inventory)
    result_data = load_json(args.result_json)

    manuscript_text = ""
    if args.manuscript and Path(args.manuscript).exists():
        manuscript_text = Path(args.manuscript).read_text(encoding="utf-8", errors="replace")

    metrics: Dict[str, Any] = {
        "four_pillars_complete": False,
        "boilerplate_violations": 0,
        "hallucinated_citations": 0,
        "cited_count": 0,
        "literature_pool_size": 0,
        "key_literature_coverage": 0.0,
        "uncited_related_work_paragraphs": 0,
        "route_group_count": 0,
        "verified_gaps": 0,
        "verified_contributions": 0,
        "overclaim_violations": 0,
        "harbor_contract_checked": bool(result_data),
    }

    # --- 1. Manuscript & Evidence Matrix Audits ---
    if manuscript_text or matrix:
        pool = matrix.get("literature_pool", []) if isinstance(matrix.get("literature_pool"), list) else []
        pool_keys = [str(x.get("cite_key", "")).strip() for x in pool if x.get("cite_key")]
        pool_by_key = {str(x.get("cite_key", "")).strip(): x for x in pool if x.get("cite_key")}
        metrics["literature_pool_size"] = len(pool_keys)

        sections = split_sections(manuscript_text)
        intro_text = sections["intro"] or manuscript_text
        rw_text = sections["related_work"]

        # (a) Four-pillar structural completeness
        has_bg = bool(re.search(r"(?:引言|研究背景|introduction|background)", manuscript_text, re.IGNORECASE)) and len(intro_text) >= 80
        has_rw = bool(rw_text) and len(rw_text) >= 80
        has_gap = bool(
            re.search(r"(?:研究空白|空白|局限|不足|瓶颈|尚未|缺乏|gap|limitation|remains?\s+(?:unsolved|challenging|open)|however)", intro_text, re.IGNORECASE)
        )
        has_contrib = bool(
            re.search(r"(?:主要贡献|本文贡献|贡献如下|本文提出|contributions?|we propose|in this paper)", intro_text, re.IGNORECASE)
        )
        pillars_missing = []
        if not has_bg:
            pillars_missing.append("Research Background / Introduction")
        if not has_rw:
            pillars_missing.append("Related Work")
        if not has_gap:
            pillars_missing.append("Research Gap")
        if not has_contrib:
            pillars_missing.append("Contributions")

        metrics["four_pillars_complete"] = len(pillars_missing) == 0
        if pillars_missing:
            errors.append(
                {
                    "code": "missing_core_pillars",
                    "message": f"Manuscript is missing core section(s)/element(s): {', '.join(pillars_missing)}.",
                }
            )
            fix_suggestions.append(f"Add or clearly structure missing pillars: {', '.join(pillars_missing)}.")

        # Check leftover placeholders in manuscript
        for pp in PLACEHOLDER_PATTERNS:
            for m in pp.finditer(manuscript_text):
                errors.append(
                    {
                        "code": "unresolved_placeholder",
                        "message": f"Unresolved template placeholder found in manuscript: '{m.group(0)}'.",
                    }
                )

        # (b) Boilerplate / hollow cliché detection
        sentences = re.split(r"(?<=[。！？])|(?<=[.!?])\s+|\n+", manuscript_text)
        boilerplate_hits = 0
        for idx, sent in enumerate(sentences):
            s = sent.strip()
            if not s or s.startswith("#") or s.startswith("\\section"):
                continue
            for rule_name, pat in BOILERPLATE_PATTERNS:
                if pat.search(s):
                    # Hollow opening is always an error if uncited or in the first 3 non-heading sentences
                    is_cited = has_citation_in_segment(s, pool_keys, pool_by_key)
                    if not is_cited or idx <= 3:
                        boilerplate_hits += 1
                        errors.append(
                            {
                                "code": "boilerplate_filler",
                                "message": f"Detected hollow boilerplate ({rule_name}): \"{s[:120]}\"",
                            }
                        )
                        fix_suggestions.append(
                            f"Replace hollow opening/filler ({rule_name}) with a concrete domain problem, quantitative constraint, and specific citation."
                        )
                        break
        metrics["boilerplate_violations"] = boilerplate_hits

        # (c) Citation-claim binding, zero hallucinated citations & metadata audit
        valid_cited, hallucinated, _ = extract_citations_from_text(manuscript_text, pool_keys, pool_by_key)
        metrics["cited_count"] = len(valid_cited)
        metrics["hallucinated_citations"] = len(hallucinated)

        if hallucinated:
            errors.append(
                {
                    "code": "hallucinated_citation",
                    "message": f"Found {len(hallucinated)} citation(s) not present in literature_pool: {hallucinated}.",
                }
            )
            fix_suggestions.append(f"Remove or replace hallucinated citation keys {hallucinated} using only verified keys from literature_pool.")

        key_works = [ck for ck, entry in pool_by_key.items() if entry.get("is_key_work", True)]
        if key_works:
            covered_keys = [ck for ck in key_works if ck in valid_cited]
            coverage = len(covered_keys) / len(key_works)
            metrics["key_literature_coverage"] = round(coverage, 4)
            uncovered_keys = [ck for ck in key_works if ck not in valid_cited]
            if coverage < 0.8 and len(pool_keys) >= 2:
                warnings.append(
                    {
                        "code": "low_key_literature_coverage",
                        "message": f"Key literature coverage is {coverage:.0%} ({len(covered_keys)}/{len(key_works)}). Uncited key works: {uncovered_keys}.",
                    }
                )
                fix_suggestions.append(f"Consider citing uncovered key works {uncovered_keys} or explicitly justify exclusion.")
        else:
            metrics["key_literature_coverage"] = 1.0 if not pool_keys else 0.0

        # Metadata completeness check on cited works
        for ck in sorted(valid_cited):
            entry = pool_by_key.get(ck, {})
            missing = [f for f in ("authors", "year", "venue") if not str(entry.get(f, "")).strip()]
            if missing:
                warnings.append(
                    {
                        "code": "incomplete_citation_metadata",
                        "message": f"Cited work '{ck}' is missing metadata field(s): {missing}. Record in human_review_items.",
                    }
                )

        # Uncited paragraphs in Related Work + chronological dump check
        uncited_rw_paras = 0
        if rw_text:
            body_rw = re.split(r"(?im)^(?:#{1,3}\s+(?:references|参考文献)|\\begin\{thebibliography\})", rw_text)[0]
            paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body_rw) if p.strip()]
            for para in paragraphs:
                if para.startswith("#") or para.startswith("\\section") or para.startswith("\\subsection"):
                    continue
                # Skip short concluding/transition paragraphs that explicitly contrast with "this paper"
                is_short_transition = len(para) < 100 and bool(
                    re.search(r"(?:本文|相较上述|unlike the above|in contrast, our|compared with)", para, re.IGNORECASE)
                )
                if is_short_transition:
                    continue
                is_substantial = len(para) >= 60
                if is_substantial and not has_citation_in_segment(para, pool_keys, pool_by_key):
                    uncited_rw_paras += 1
                    errors.append(
                        {
                            "code": "uncited_related_work_paragraph",
                            "message": f"Substantial Related Work paragraph has zero citations: \"{para[:100]}...\"",
                        }
                    )
                    fix_suggestions.append("Bind every factual claim in Related Work paragraphs to verified citation keys from literature_pool.")
            metrics["uncited_related_work_paragraphs"] = uncited_rw_paras

            for ch_issue in check_chronological_dump(body_rw):
                errors.append({"code": "chronological_summary_dump", "message": ch_issue})
                fix_suggestions.append("Group Related Work by technical route/problem setting rather than chronological year-by-year listing.")

        # Route groups audit
        route_groups = matrix.get("route_groups", []) if isinstance(matrix.get("route_groups"), list) else []
        valid_groups = [
            g for g in route_groups
            if isinstance(g, dict) and g.get("group_name") and not str(g.get("group_name")).startswith("[Fill:") and g.get("cite_keys")
        ]
        metrics["route_group_count"] = len(valid_groups)
        if len(pool_keys) >= 2 and len(valid_groups) < 2:
            errors.append(
                {
                    "code": "insufficient_route_grouping",
                    "message": f"Expected >=2 populated route_groups for Related Work comparison, found {len(valid_groups)}.",
                }
            )
            fix_suggestions.append("Populate at least 2 distinct route_groups in evidence_matrix.json with non-empty cite_keys.")
        for g in valid_groups:
            for ck in g.get("cite_keys", []):
                if ck not in pool_by_key:
                    errors.append(
                        {
                            "code": "route_group_unknown_key",
                            "message": f"route_group '{g.get('group_id')}' references unknown cite_key '{ck}'.",
                        }
                    )

        # (d) Gap derivation chain audit
        gaps = matrix.get("gap_derivation_chain", []) if isinstance(matrix.get("gap_derivation_chain"), list) else []
        verified_gaps = 0
        if not gaps:
            errors.append({"code": "missing_gap_derivation_chain", "message": "gap_derivation_chain is empty."})
        for g in gaps:
            if not isinstance(g, dict):
                continue
            gid = str(g.get("gap_id", "unknown"))
            stmt = str(g.get("gap_statement", "")).strip()
            sup_keys = g.get("supporting_cite_keys", [])
            lim = str(g.get("derived_from_limitation", "")).strip()
            addr = str(g.get("addressed_by_method", "")).strip()

            gap_ok = True
            if not stmt or stmt.startswith("[Fill:"):
                errors.append({"code": "gap_missing_statement", "message": f"Gap '{gid}' has empty or placeholder gap_statement."})
                gap_ok = False
            if not isinstance(sup_keys, list) or len(sup_keys) == 0:
                errors.append({"code": "unsupported_research_gap", "message": f"Gap '{gid}' has no supporting_cite_keys (floating gap)."})
                fix_suggestions.append(f"Bind gap '{gid}' to >=1 real cited paper in supporting_cite_keys with its specific limitation.")
                gap_ok = False
            else:
                for sk in sup_keys:
                    if sk not in pool_by_key:
                        errors.append({"code": "gap_unknown_cite_key", "message": f"Gap '{gid}' cites unknown key '{sk}'."})
                        gap_ok = False
                    elif manuscript_text and sk not in valid_cited:
                        warnings.append(
                            {
                                "code": "gap_cite_key_not_in_manuscript",
                                "message": f"Gap '{gid}' depends on '{sk}', which is not cited in the manuscript text.",
                            }
                        )
            if not lim or lim.startswith("[Fill:") or len(lim) < 8:
                errors.append({"code": "gap_missing_limitation", "message": f"Gap '{gid}' lacks a concrete derived_from_limitation explanation."})
                gap_ok = False
            if not addr or addr.startswith("[Fill:"):
                errors.append({"code": "gap_missing_remedy", "message": f"Gap '{gid}' lacks addressed_by_method mapping to this paper."})
                gap_ok = False
            if gap_ok:
                verified_gaps += 1
        metrics["verified_gaps"] = verified_gaps

        # (d2) Contribution alignment & overclaim / unverified metric audit
        contribs = matrix.get("contribution_alignment", []) if isinstance(matrix.get("contribution_alignment"), list) else []
        inv_claims = claims_inv.get("claims", []) if isinstance(claims_inv.get("claims"), list) else []
        valid_ev_ids = {str(c.get("evidence_id", "")).strip() for c in inv_claims if c.get("evidence_id")}
        inv_numbers = set(str(n).strip() for n in claims_inv.get("all_extracted_numbers", []))
        # Also collect raw numbers from all claim excerpts
        inv_full_text = " ".join(str(c.get("excerpt", "")) for c in inv_claims)

        verified_contribs = 0
        overclaim_hits = 0
        if not contribs:
            errors.append({"code": "missing_contribution_alignment", "message": "contribution_alignment is empty."})

        for c in contribs:
            if not isinstance(c, dict):
                continue
            cid = str(c.get("contribution_id", "unknown"))
            stmt = str(c.get("contribution_statement", "")).strip()
            ev_ids = c.get("evidence_ids", [])
            boundary = str(c.get("scope_boundary", "")).strip()

            c_ok = True
            if not stmt or stmt.startswith("[Fill:"):
                errors.append({"code": "contribution_missing_statement", "message": f"Contribution '{cid}' has empty or placeholder statement."})
                c_ok = False
            if not isinstance(ev_ids, list) or len(ev_ids) == 0:
                errors.append({"code": "contribution_ungrounded", "message": f"Contribution '{cid}' has no bound evidence_ids."})
                fix_suggestions.append(f"Bind contribution '{cid}' to >=1 real evidence_id from paper_claims_inventory.json.")
                c_ok = False
            elif valid_ev_ids:
                for eid in ev_ids:
                    if eid not in valid_ev_ids:
                        errors.append(
                            {
                                "code": "contribution_unknown_evidence_id",
                                "message": f"Contribution '{cid}' references non-existent evidence_id '{eid}'.",
                            }
                        )
                        c_ok = False
            if not boundary or boundary.startswith("[Fill:"):
                warnings.append({"code": "contribution_missing_boundary", "message": f"Contribution '{cid}' should specify an explicit scope_boundary."})

            # Overclaim phrase check
            for rule_name, pat in OVERCLAIM_PATTERNS:
                if pat.search(stmt):
                    overclaim_hits += 1
                    errors.append(
                        {
                            "code": "overclaimed_contribution",
                            "message": f"Contribution '{cid}' contains absolute/overclaimed wording ({rule_name}): \"{stmt[:120]}\"",
                        }
                    )
                    fix_suggestions.append(f"Soften absolute claim in contribution '{cid}' and state exact experimental scope.")
                    c_ok = False
                    break

            # Quantitative metric verification against paper_claims_inventory
            if valid_ev_ids:
                stmt_nums = extract_numeric_claims(stmt)
                for num in stmt_nums:
                    bare = re.sub(r"[xX×倍%]", "", num)
                    if num not in inv_numbers and bare not in inv_numbers and num not in inv_full_text and bare not in inv_full_text:
                        overclaim_hits += 1
                        errors.append(
                            {
                                "code": "unverified_contribution_metric",
                                "message": f"Contribution '{cid}' states metric '{num}' not found in paper_claims_inventory.json.",
                            }
                        )
                        fix_suggestions.append(f"Verify or remove metric '{num}' in contribution '{cid}' so all numbers match the paper draft.")
                        c_ok = False

            if c_ok:
                verified_contribs += 1

        # Also scan manuscript text for overclaim phrases
        for rule_name, pat in OVERCLAIM_PATTERNS:
            for m in pat.finditer(manuscript_text):
                overclaim_hits += 1
                errors.append(
                    {
                        "code": "overclaimed_manuscript_text",
                        "message": f"Manuscript contains absolute/overclaimed wording ({rule_name}): \"{m.group(0)}\"",
                    }
                )
                fix_suggestions.append(f"Replace overclaimed phrase '{m.group(0)}' with evidence-scoped academic wording.")

        metrics["verified_contributions"] = verified_contribs
        metrics["overclaim_violations"] = overclaim_hits

    # --- 2. Harbor result.json Contract Audit ---
    if args.result_json:
        if not result_data:
            errors.append({"code": "harbor_result_missing", "message": f"result.json not found or invalid JSON at '{args.result_json}'."})
        else:
            r_errs, r_warns = audit_harbor_result(result_data, case_data)
            errors.extend(r_errs)
            warnings.extend(r_warns)

    passed = len(errors) == 0
    report = {
        "passed": passed,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "metrics": metrics,
        "fix_suggestions": list(dict.fromkeys(fix_suggestions)),
    }

    if args.output:
        out_p = Path(args.output)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    status_tag = "PASS" if passed else "FAIL"
    print(f"[AUDIT {status_tag}] errors={len(errors)}, warnings={len(warnings)}")
    for e in errors:
        print(f"  [ERROR] {e['code']}: {e['message']}")
    for w in warnings:
        print(f"  [WARN]  {w['code']}: {w['message']}")

    if args.strict and not passed:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
