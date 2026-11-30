#!/usr/bin/env python3
"""Deterministic semantic conservation, token-lock, and consistency auditor.

Checks five dimensions on sentence-level academic polishing edits:
  (a) Hedge Conservation & Negation Scope (EN + ZH tiered lexicons + causal/correlational shift)
  (b) Zero-Tampering of Protected Tokens (numbers, units, LaTeX math, citations, cross-refs)
  (c) Full-Manuscript Terminology & Abbreviation Consistency
  (d) Minimal Edit Distance & Change Record Completeness
  (e) Harbor result.json Contract Completeness (optional, when --result-json is supplied)

Zero external dependencies (Python 3.9+ standard library only).
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

# Reuse deterministic token extractors from sibling preprocess_manuscript.py
sys.dont_write_bytecode = True
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from preprocess_manuscript import (  # noqa: E402
    RE_ABBR_DEF_EN,
    RE_ABBR_DEF_ZH,
    RE_ABBR_USE,
    RE_LATEX_CITE,
    RE_LATEX_REF,
    RE_MATH_DISPLAY,
    RE_MATH_INLINE,
    UNIVERSAL_ACRONYMS,
    extract_protected_tokens,
)

# ---------------------------------------------------------------------------
# (a) Bilingual Hedge-Strength Tiered Lexicons & Negation Markers
# ---------------------------------------------------------------------------

TIER3_STRONG_EN = {
    "prove", "proves", "proved", "proven", "confirm", "confirms", "confirmed",
    "establish", "establishes", "established", "guarantee", "guarantees", "guaranteed",
    "undoubtedly", "definitely", "conclusively", "certainly", "unquestionably",
    "completely", "totally", "always", "entirely", "beyond doubt", "proves beyond doubt",
}
TIER3_STRONG_ZH = [
    "证明", "证实", "确证", "必然", "毫无疑问", "绝对", "完全证明", "彻底解决", "无可置疑", "必定",
]

TIER2_MODERATE_EN = {
    "demonstrate", "demonstrates", "demonstrated", "show", "shows", "showed", "shown",
    "reveal", "reveals", "revealed", "verify", "verifies", "verified",
    "validate", "validates", "validated", "indicate", "indicates", "indicated",
    "support", "supports", "supported", "observe", "observes", "observed",
}
TIER2_MODERATE_ZH = [
    "表明", "显示", "揭示", "验证", "支持", "观察到",
]

TIER1_HEDGE_EN = {
    "may", "might", "could", "suggest", "suggests", "suggested",
    "appear", "appears", "appeared", "seem", "seems", "seemed",
    "likely", "unlikely", "possibly", "probably", "potentially", "plausibly",
    "presumably", "tentatively", "tend to", "tends to", "partially",
    "approximately", "roughly", "appears to", "could potentially",
}
TIER1_HEDGE_ZH = [
    "可能", "或许", "似乎", "倾向于", "暗示", "初步表明", "在一定程度上", "大致", "约", "有望", "也许",
]

CORRELATIONAL_EN = {
    "correlate", "correlates", "correlated", "correlation",
    "associated with", "linked to", "related to", "co-occur", "co-occurs",
}
CORRELATIONAL_ZH = ["相关", "关联", "伴随"]

CAUSAL_EN = {
    "cause", "causes", "caused", "lead to", "leads to", "led to",
    "induce", "induces", "induced", "trigger", "triggers", "triggered",
    "drive", "drives", "drove", "result in", "results in", "resulted in",
}
CAUSAL_ZH = ["导致", "引起", "造成", "诱发", "致使"]

NEGATION_EN = {
    "not", "no", "never", "neither", "nor", "without", "hardly", "scarcely",
    "rarely", "seldom", "fail to", "failed to", "fails to", "unable to",
    "lack", "lacks", "lacked", "cannot", "can't", "won't", "doesn't", "don't",
    "didn't", "isn't", "aren't", "wasn't", "weren't", "none",
}
NEGATION_ZH = [
    "并非", "未能", "几乎不", "从未", "并未", "难以", "没有", "不", "未", "无", "非",
]

VALID_EDIT_TYPES = {
    "grammar", "syntax", "terminology", "register", "conciseness", "chinglish", "none",
}
VALID_RISK_FLAGS = {"none", "low", "medium", "high", "needs_human_review"}
GENERIC_STUB_REASONS = {"", "improved", "fixed", "polished", "better", "updated", "revised", "修改", "润色", "优化"}


def strip_math_and_cmds(text: str) -> str:
    t = RE_MATH_DISPLAY.sub(" ", text)
    t = RE_MATH_INLINE.sub(" ", t)
    t = RE_LATEX_CITE.sub(" ", t)
    t = RE_LATEX_REF.sub(" ", t)
    return t


def find_en_terms(text: str, lexicon: Set[str]) -> List[str]:
    lowered = text.lower()
    found: List[str] = []
    for term in sorted(lexicon, key=len, reverse=True):
        pattern = r"(?<![A-Za-z])" + re.escape(term) + r"(?![A-Za-z])"
        matches = re.findall(pattern, lowered)
        found.extend([term] * len(matches))
    return found


def find_zh_terms(text: str, lexicon: List[str]) -> List[str]:
    found: List[str] = []
    masked = text
    for term in sorted(lexicon, key=len, reverse=True):
        cnt = masked.count(term)
        if cnt:
            found.extend([term] * cnt)
            masked = masked.replace(term, " " * len(term))
    return found


def analyze_hedging(text: str) -> Dict[str, Any]:
    clean = strip_math_and_cmds(text)
    t3 = find_en_terms(clean, TIER3_STRONG_EN) + find_zh_terms(clean, TIER3_STRONG_ZH)
    t2 = find_en_terms(clean, TIER2_MODERATE_EN) + find_zh_terms(clean, TIER2_MODERATE_ZH)
    t1 = find_en_terms(clean, TIER1_HEDGE_EN) + find_zh_terms(clean, TIER1_HEDGE_ZH)
    corr = find_en_terms(clean, CORRELATIONAL_EN) + find_zh_terms(clean, CORRELATIONAL_ZH)
    caus = find_en_terms(clean, CAUSAL_EN) + find_zh_terms(clean, CAUSAL_ZH)
    neg = find_en_terms(clean, NEGATION_EN) + find_zh_terms(clean, NEGATION_ZH)

    max_tier = 0
    if t1:
        max_tier = 1
    if t2:
        max_tier = 2
    if t3:
        max_tier = 3

    return {
        "tier3": t3,
        "tier2": t2,
        "tier1": t1,
        "max_tier": max_tier,
        "has_hedge": bool(t1),
        "correlational": corr,
        "causal": caus,
        "negations": neg,
    }


def normalize_cross_ref(ref: str) -> str:
    """Normalize equivalent cross-ref surface forms (e.g., 'Fig. 1' == 'Figure 1') while preserving numbers/labels."""
    s = ref.strip()
    if s.startswith("\\"):
        return s
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"^Figs?\.\s*", "Figure ", s, flags=re.IGNORECASE)
    s = re.sub(r"^Tabs?\.\s*", "Table ", s, flags=re.IGNORECASE)
    s = re.sub(r"^Eqs?\.\s*", "Equation ", s, flags=re.IGNORECASE)
    s = re.sub(r"^Secs?\.\s*", "Section ", s, flags=re.IGNORECASE)
    return s.lower()


def normalize_num_unit(tok: str) -> str:
    return re.sub(r"\s+", "", tok).replace("–", "-").replace("—", "-")


def compare_protected_tokens(orig_tokens: Dict[str, List[str]], rev_tokens: Dict[str, List[str]]) -> List[Dict[str, Any]]:
    """Return list of token tampering discrepancies."""
    discrepancies: List[Dict[str, Any]] = []

    # Exact preservation for math, citations, urls
    for bucket in ("math", "citations", "urls"):
        c_orig = Counter(orig_tokens.get(bucket, []))
        c_rev = Counter(rev_tokens.get(bucket, []))
        if c_orig != c_rev:
            missing = list((c_orig - c_rev).elements())
            added = list((c_rev - c_orig).elements())
            discrepancies.append(
                {
                    "category": f"protected_{bucket}_mismatch",
                    "severity": "CRITICAL",
                    "detail": f"Protected {bucket} altered. Missing={missing}, Added={added}.",
                }
            )

    # Cross-references (normalized prefix, exact number/label)
    c_orig_ref = Counter(normalize_cross_ref(x) for x in orig_tokens.get("cross_refs", []))
    c_rev_ref = Counter(normalize_cross_ref(x) for x in rev_tokens.get("cross_refs", []))
    if c_orig_ref != c_rev_ref:
        missing = list((c_orig_ref - c_rev_ref).elements())
        added = list((c_rev_ref - c_orig_ref).elements())
        discrepancies.append(
            {
                "category": "protected_cross_ref_mismatch",
                "severity": "CRITICAL",
                "detail": f"Cross-references altered. Missing={missing}, Added={added}.",
            }
        )

    # Numbers + units & standalone numbers
    c_orig_nu = Counter(normalize_num_unit(x) for x in orig_tokens.get("numbers_units", []))
    c_rev_nu = Counter(normalize_num_unit(x) for x in rev_tokens.get("numbers_units", []))
    c_orig_num = Counter(orig_tokens.get("standalone_numbers", []))
    c_rev_num = Counter(rev_tokens.get("standalone_numbers", []))

    if c_orig_nu != c_rev_nu:
        missing = list((c_orig_nu - c_rev_nu).elements())
        added = list((c_rev_nu - c_orig_nu).elements())
        discrepancies.append(
            {
                "category": "protected_number_unit_mismatch",
                "severity": "CRITICAL",
                "detail": f"Numbers/units altered. Missing={missing}, Added={added}.",
            }
        )
    elif c_orig_num != c_rev_num:
        missing = list((c_orig_num - c_rev_num).elements())
        added = list((c_rev_num - c_orig_num).elements())
        discrepancies.append(
            {
                "category": "protected_number_mismatch",
                "severity": "CRITICAL",
                "detail": f"Numeric values altered. Missing={missing}, Added={added}.",
            }
        )

    return discrepancies


def compute_edit_ratios(original: str, revised: str) -> Tuple[float, float]:
    """Compute (char_edit_ratio, token_edit_ratio) where 0.0 = identical, 1.0 = completely replaced."""
    if original == revised:
        return 0.0, 0.0
    char_ratio = 1.0 - difflib.SequenceMatcher(None, original, revised).ratio()
    orig_toks = re.findall(r"[\u4e00-\u9fff]|[A-Za-z0-9_\\]+|[^\s\w]", original)
    rev_toks = re.findall(r"[\u4e00-\u9fff]|[A-Za-z0-9_\\]+|[^\s\w]", revised)
    tok_ratio = 1.0 - difflib.SequenceMatcher(None, orig_toks, rev_toks).ratio()
    return round(char_ratio, 4), round(tok_ratio, 4)


def audit_terminology_and_abbreviations(
    ordered_revisions: List[Dict[str, Any]],
    glossary: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Scan full revised manuscript for term drift and abbreviation hygiene."""
    issues: List[Dict[str, Any]] = []

    # 1. Glossary alias drift check
    for entry in glossary:
        canonical = (entry.get("canonical") or "").strip()
        aliases = [a.strip() for a in entry.get("aliases", []) if a and a.strip() and a.strip().lower() != canonical.lower()]
        if not canonical or not aliases:
            continue
        for alias in aliases:
            # Skip plural of canonical if canonical itself is singular and alias is just canonical + 's'
            if alias.lower() in (canonical.lower() + "s", canonical.lower() + "es"):
                continue
            pat = re.compile(r"(?<![A-Za-z])" + re.escape(alias) + r"(?![A-Za-z])", re.IGNORECASE)
            hits: List[str] = []
            for item in ordered_revisions:
                if pat.search(strip_math_and_cmds(item["revised"])):
                    hits.append(f"{item['sentence_id']} ({item['section']})")
            if hits:
                issues.append(
                    {
                        "sentence_id": hits[0].split()[0],
                        "severity": "HIGH",
                        "category": "terminology_drift",
                        "detail": f"Non-canonical term variant '{alias}' still appears in {', '.join(hits)}; expected canonical form '{canonical}'.",
                    }
                )

    # 2. Abbreviation first-use expansion & premature use check
    abbr_first_seen: Dict[str, Tuple[str, str]] = {}
    abbr_defined_at: Dict[str, List[str]] = {}
    for item in ordered_revisions:
        sid = item["sentence_id"]
        sec = item["section"]
        clean = strip_math_and_cmds(item["revised"])

        for pat in (RE_ABBR_DEF_EN, RE_ABBR_DEF_ZH):
            for m in pat.finditer(clean):
                abbr = m.group(2).strip()
                if not abbr.isdigit():
                    abbr_defined_at.setdefault(abbr, []).append(sid)

        for m in RE_ABBR_USE.finditer(clean):
            abbr = m.group(1)
            if abbr.isdigit() or len(abbr) < 2:
                continue
            if abbr not in abbr_first_seen:
                abbr_first_seen[abbr] = (sid, sec)

    for abbr, (first_sid, first_sec) in abbr_first_seen.items():
        if abbr in UNIVERSAL_ACRONYMS:
            continue
        defs = abbr_defined_at.get(abbr, [])
        if not defs:
            issues.append(
                {
                    "sentence_id": first_sid,
                    "severity": "MEDIUM",
                    "category": "abbreviation_unexpanded",
                    "detail": f"Abbreviation '{abbr}' first appears in {first_sid} ({first_sec}) without expansion.",
                }
            )
        elif defs[0] != first_sid:
            issues.append(
                {
                    "sentence_id": first_sid,
                    "severity": "HIGH",
                    "category": "abbreviation_premature_use",
                    "detail": f"Abbreviation '{abbr}' is used in {first_sid} ({first_sec}) before being defined in {defs[0]}.",
                }
            )

    return issues


def validate_harbor_result(result_path: Path, case_path: Optional[Path]) -> List[Dict[str, Any]]:
    """Validate Harbor result.json contract completeness."""
    issues: List[Dict[str, Any]] = []
    if not result_path.exists():
        issues.append(
            {
                "sentence_id": "GLOBAL",
                "severity": "CRITICAL",
                "category": "harbor_result_missing",
                "detail": f"Expected Harbor result.json not found at {result_path}.",
            }
        )
        return issues

    try:
        res = json.loads(result_path.read_text(encoding="utf-8"))
    except Exception as exc:
        issues.append(
            {
                "sentence_id": "GLOBAL",
                "severity": "CRITICAL",
                "category": "harbor_result_invalid_json",
                "detail": f"result.json is not valid UTF-8 JSON: {exc}",
            }
        )
        return issues

    required_base = ["case_id", "status", "sources", "uncertainty", "change_records"]
    for key in required_base:
        if key not in res:
            issues.append(
                {
                    "sentence_id": "GLOBAL",
                    "severity": "CRITICAL",
                    "category": "harbor_contract_missing_field",
                    "detail": f"result.json is missing required base field '{key}'.",
                }
            )

    if case_path and case_path.exists():
        try:
            case_data = json.loads(case_path.read_text(encoding="utf-8"))
            expected_cid = case_data.get("case_id")
            if expected_cid and res.get("case_id") != expected_cid:
                issues.append(
                    {
                        "sentence_id": "GLOBAL",
                        "severity": "CRITICAL",
                        "category": "harbor_case_id_mismatch",
                        "detail": f"result.json case_id='{res.get('case_id')}' does not match case.json case_id='{expected_cid}'.",
                    }
                )
            contract = case_data.get("output_contract")
            if isinstance(contract, dict):
                contract_keys = list(contract.get("fields", contract).keys()) if isinstance(contract.get("fields"), dict) else list(contract.keys())
                for ck in contract_keys:
                    if ck not in res:
                        issues.append(
                            {
                                "sentence_id": "GLOBAL",
                                "severity": "CRITICAL",
                                "category": "harbor_output_contract_missing_field",
                                "detail": f"result.json is missing output_contract field '{ck}' declared in case.json.",
                            }
                        )
            elif isinstance(contract, list):
                for ck in contract:
                    if isinstance(ck, str) and ck not in res:
                        issues.append(
                            {
                                "sentence_id": "GLOBAL",
                                "severity": "CRITICAL",
                                "category": "harbor_output_contract_missing_field",
                                "detail": f"result.json is missing output_contract field '{ck}' declared in case.json.",
                            }
                        )
        except Exception as exc:
            issues.append(
                {
                    "sentence_id": "GLOBAL",
                    "severity": "MEDIUM",
                    "category": "harbor_case_json_parse_warning",
                    "detail": f"Could not parse case.json for contract check: {exc}",
                }
            )

    return issues


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit academic language polishing edits for semantic conservation and consistency.")
    parser.add_argument("--sentences", required=True, help="Path to sentences.json")
    parser.add_argument("--protected", required=True, help="Path to protected_tokens.json")
    parser.add_argument("--edits", required=True, help="Path to edits.json")
    parser.add_argument("--output", required=True, help="Path to write audit_report.json")
    parser.add_argument("--result-json", default=None, help="Optional path to Harbor result.json to validate")
    parser.add_argument("--case-json", default=None, help="Optional path to Harbor case.json")
    parser.add_argument("--glossary", default=None, help="Optional external glossary JSON")
    parser.add_argument("--max-edit-ratio", type=float, default=0.55, help="Warning threshold for token edit ratio")
    args = parser.parse_args()

    sentences_data = json.loads(Path(args.sentences).read_text(encoding="utf-8"))
    protected_data = json.loads(Path(args.protected).read_text(encoding="utf-8"))
    edits_data = json.loads(Path(args.edits).read_text(encoding="utf-8"))

    source_sentences = {s["id"]: s for s in sentences_data["sentences"]}
    source_order = [s["id"] for s in sentences_data["sentences"]]
    per_sent_protected = protected_data.get("per_sentence", {})

    edit_list = edits_data.get("edits", [])
    edits_by_id: Dict[str, Dict[str, Any]] = {}
    issues: List[Dict[str, Any]] = []
    human_review_items: List[Dict[str, Any]] = []

    for e in edit_list:
        sid = e.get("sentence_id")
        if not sid:
            issues.append({"sentence_id": "UNKNOWN", "severity": "CRITICAL", "category": "missing_sentence_id", "detail": "Edit record missing sentence_id."})
            continue
        if sid in edits_by_id:
            issues.append({"sentence_id": sid, "severity": "HIGH", "category": "duplicate_sentence_id", "detail": f"Duplicate edit record for {sid}."})
        edits_by_id[sid] = e

    # Combine glossary sources
    glossary: List[Dict[str, Any]] = []
    glossary.extend(protected_data.get("candidate_terms", []))
    glossary.extend(edits_data.get("manuscript_meta", {}).get("glossary", []))
    if args.glossary and Path(args.glossary).exists():
        glossary.extend(json.loads(Path(args.glossary).read_text(encoding="utf-8")))

    ordered_revisions: List[Dict[str, Any]] = []
    char_ratios: List[float] = []
    tok_ratios: List[float] = []
    changed_count = 0

    for sid in source_order:
        src = source_sentences[sid]
        orig_text = src["original"]
        sec = src["section"]

        if sid not in edits_by_id:
            issues.append(
                {
                    "sentence_id": sid,
                    "severity": "CRITICAL",
                    "category": "missing_sentence_in_edits",
                    "detail": f"Sentence {sid} ({sec}) from source manuscript is missing in edits.json.",
                }
            )
            continue

        rec = edits_by_id[sid]
        rec_orig = rec.get("original", "")
        rev_text = rec.get("revised", "")

        # Verify original matches verbatim
        if rec_orig != orig_text:
            issues.append(
                {
                    "sentence_id": sid,
                    "severity": "CRITICAL",
                    "category": "original_text_mismatch",
                    "detail": f"Record 'original' for {sid} does not match source manuscript verbatim.",
                }
            )

        ordered_revisions.append({"sentence_id": sid, "section": sec, "original": orig_text, "revised": rev_text})

        is_changed = orig_text.strip() != rev_text.strip()
        if is_changed:
            changed_count += 1

        # (d) Change record completeness
        raw_types = rec.get("edit_type")
        if isinstance(raw_types, str):
            etypes = [raw_types]
        elif isinstance(raw_types, list):
            etypes = [str(x) for x in raw_types]
        else:
            etypes = []

        reason = (rec.get("reason") or "").strip()
        risk_flag = (rec.get("risk_flag") or "").strip()

        if is_changed:
            if not etypes or any(t not in VALID_EDIT_TYPES or t == "none" for t in etypes):
                issues.append(
                    {
                        "sentence_id": sid,
                        "severity": "HIGH",
                        "category": "invalid_edit_type",
                        "detail": f"Modified sentence {sid} has invalid/missing edit_type={etypes}.",
                    }
                )
            effective_reason_len = len(reason) + sum(1 for c in reason if "\u4e00" <= c <= "\u9fff")
            if reason.lower() in GENERIC_STUB_REASONS or effective_reason_len < 8:
                issues.append(
                    {
                        "sentence_id": sid,
                        "severity": "HIGH",
                        "category": "missing_or_vague_reason",
                        "detail": f"Modified sentence {sid} lacks a verifiable reason ('{reason}').",
                    }
                )
        if risk_flag not in VALID_RISK_FLAGS:
            issues.append(
                {
                    "sentence_id": sid,
                    "severity": "HIGH",
                    "category": "invalid_risk_flag",
                    "detail": f"Sentence {sid} has invalid risk_flag='{risk_flag}'.",
                }
            )
        elif risk_flag in ("high", "needs_human_review"):
            human_review_items.append(
                {
                    "sentence_id": sid,
                    "section": sec,
                    "risk_flag": risk_flag,
                    "reason": reason,
                    "original": orig_text,
                    "revised": rev_text,
                }
            )

        # Edit distance ratio
        c_ratio, t_ratio = compute_edit_ratios(orig_text, rev_text)
        char_ratios.append(c_ratio)
        tok_ratios.append(t_ratio)
        if is_changed and t_ratio > args.max_edit_ratio:
            issues.append(
                {
                    "sentence_id": sid,
                    "severity": "MEDIUM",
                    "category": "excessive_rewrite",
                    "detail": f"Token edit ratio {t_ratio:.2f} exceeds minimal-edit threshold {args.max_edit_ratio:.2f}; verify no over-rewriting occurred.",
                }
            )

        if not is_changed:
            continue

        # (b) Protected tokens zero-tampering
        orig_toks = per_sent_protected.get(sid) or extract_protected_tokens(orig_text)
        rev_toks = extract_protected_tokens(rev_text)
        for disc in compare_protected_tokens(orig_toks, rev_toks):
            issues.append({"sentence_id": sid, **disc})

        # (a) Hedge conservation & negation scope
        h_orig = analyze_hedging(orig_text)
        h_rev = analyze_hedging(rev_text)

        # Escalation check (e.g., Tier 1 -> Tier 3, or Tier 1 -> Tier 2 when hedge disappeared)
        if h_rev["max_tier"] > h_orig["max_tier"]:
            if h_rev["max_tier"] == 3 or (h_orig["has_hedge"] and not h_rev["has_hedge"]):
                issues.append(
                    {
                        "sentence_id": sid,
                        "severity": "HIGH",
                        "category": "hedge_escalation",
                        "detail": (
                            f"Claim strength escalated from Tier {h_orig['max_tier']} "
                            f"(T1={h_orig['tier1']}, T2={h_orig['tier2']}, T3={h_orig['tier3']}) "
                            f"to Tier {h_rev['max_tier']} "
                            f"(T1={h_rev['tier1']}, T2={h_rev['tier2']}, T3={h_rev['tier3']})."
                        ),
                    }
                )
        # Weakening check (Tier 3 -> Tier 1, or strong assertion dropped)
        if h_orig["max_tier"] == 3 and h_rev["max_tier"] < 3:
            issues.append(
                {
                    "sentence_id": sid,
                    "severity": "HIGH",
                    "category": "hedge_weakening",
                    "detail": (
                        f"Strong claim weakened from Tier 3 ({h_orig['tier3']}) "
                        f"to Tier {h_rev['max_tier']} (T1={h_rev['tier1']}, T2={h_rev['tier2']})."
                    ),
                }
            )
        # Hedge dropped while keeping moderate verb (e.g. "may indicate" -> "indicates")
        if h_orig["has_hedge"] and not h_rev["has_hedge"] and h_rev["max_tier"] >= 2:
            if not any(i["sentence_id"] == sid and i["category"] == "hedge_escalation" for i in issues):
                issues.append(
                    {
                        "sentence_id": sid,
                        "severity": "HIGH",
                        "category": "hedge_dropped",
                        "detail": f"Hedge marker {h_orig['tier1']} removed while retaining/adding stronger claim verb (T2={h_rev['tier2']}, T3={h_rev['tier3']}).",
                    }
                )

        # Correlational -> Causal shift
        if h_orig["correlational"] and not h_orig["causal"] and h_rev["causal"]:
            issues.append(
                {
                    "sentence_id": sid,
                    "severity": "HIGH",
                    "category": "correlation_to_causation_shift",
                    "detail": f"Correlational framing ({h_orig['correlational']}) shifted to causal ({h_rev['causal']}).",
                }
            )

        # Negation count / polarity shift
        if len(h_orig["negations"]) != len(h_rev["negations"]):
            issues.append(
                {
                    "sentence_id": sid,
                    "severity": "HIGH",
                    "category": "negation_scope_shift",
                    "detail": f"Negation markers changed from {h_orig['negations']} to {h_rev['negations']}.",
                }
            )

    # (c) Full-manuscript terminology & abbreviation consistency
    issues.extend(audit_terminology_and_abbreviations(ordered_revisions, glossary))

    # (e) Optional Harbor result.json validation
    if args.result_json:
        issues.extend(
            validate_harbor_result(
                Path(args.result_json),
                Path(args.case_json) if args.case_json else None,
            )
        )

    sev_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    issues.sort(key=lambda x: (sev_rank.get(x["severity"], 9), x["sentence_id"]))

    sev_counts = Counter(i["severity"] for i in issues)
    passed = sev_counts["CRITICAL"] == 0 and sev_counts["HIGH"] == 0

    report = {
        "passed": passed,
        "summary_metrics": {
            "total_sentences": len(source_order),
            "changed_sentences": changed_count,
            "unchanged_sentences": len(source_order) - changed_count,
            "avg_char_edit_ratio": round(sum(char_ratios) / max(len(char_ratios), 1), 4),
            "avg_token_edit_ratio": round(sum(tok_ratios) / max(len(tok_ratios), 1), 4),
            "critical_issues": sev_counts["CRITICAL"],
            "high_issues": sev_counts["HIGH"],
            "medium_issues": sev_counts["MEDIUM"],
            "human_review_items_count": len(human_review_items),
        },
        "issues": issues,
        "human_review_items": human_review_items,
    }

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    status_str = "PASS" if passed else "FAIL"
    print(
        f"Audit {status_str}: {len(source_order)} sentences ({changed_count} edited), "
        f"CRITICAL={sev_counts['CRITICAL']}, HIGH={sev_counts['HIGH']}, MEDIUM={sev_counts['MEDIUM']}."
    )
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
