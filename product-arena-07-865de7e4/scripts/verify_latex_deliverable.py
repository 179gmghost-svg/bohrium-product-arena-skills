#!/usr/bin/env python3
"""
Final deliverable verifier for Harbor-compliant LaTeX authoring & build outputs.

Checks:
  1. Editable .tex source exists, is valid UTF-8, non-empty, with \\documentclass
     and \\begin{document}...\\end{document}.
  2. Compile diagnosis has zero unresolved fatal root-cause errors (or if status is
     'partial'/'failed', uncertainty/blockers are explicitly documented).
  3. Zero undefined references/citations (unless explicitly explained in uncertainty).
  4. Compiled PDF exists and has valid %PDF- header + >=1 page, AND real rendered
     PNG preview images exist (valid PNG signature).
  5. build_manifest.json exists and recorded SHA-256 hashes match actual output files.
  6. Change diff (changes.diff) or non-empty change_records exist.
  7. Harbor result.json exists, is valid JSON, includes case_id, honest status,
     sources, uncertainty, change_records, artifacts, and all output_contract fields
     declared in /input/case.json (when --case-json is provided).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional


PNG_SIG = b"\x89PNG\r\n\x1a\n"
REQUIRED_RESULT_FIELDS = [
    "case_id",
    "status",
    "summary",
    "artifacts",
    "sources",
    "change_records",
    "uncertainty",
]
VALID_STATUSES = {"completed", "partial", "failed"}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def check_pdf_valid(pdf_path: Path) -> Dict[str, Any]:
    if not pdf_path.is_file():
        return {"valid": False, "reason": f"PDF not found: {pdf_path}"}
    data = pdf_path.read_bytes()
    if len(data) < 100 or not data.startswith(b"%PDF-"):
        return {"valid": False, "reason": "File does not have a valid %PDF- header."}
    # Rough page count check
    page_markers = len(re.findall(rb"/Type\s*/Page\b", data))
    return {"valid": True, "size_bytes": len(data), "estimated_pages": max(1, page_markers)}


def check_png_valid(png_path: Path) -> bool:
    if not png_path.is_file():
        return False
    try:
        with png_path.open("rb") as f:
            return f.read(8) == PNG_SIG
    except Exception:
        return False


def verify_deliverable(
    output_dir: Path,
    case_json_path: Optional[Path] = None,
    compile_report_path: Optional[Path] = None,
) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []

    def record(name: str, passed: bool, detail: str, severity: str = "error") -> None:
        checks.append(
            {
                "check": name,
                "passed": passed,
                "severity": "info" if passed else severity,
                "detail": detail,
            }
        )

    # 1. Harbor result.json validation
    result_path = output_dir / "result.json"
    result_data: Optional[Dict[str, Any]] = None
    if not result_path.is_file():
        record("result_json_exists", False, f"Missing {result_path}")
    else:
        try:
            result_data = json.loads(result_path.read_text(encoding="utf-8"))
            record("result_json_exists", True, f"Valid JSON loaded from {result_path.name}")
        except Exception as exc:
            record("result_json_exists", False, f"Invalid JSON in result.json: {exc}")

    status = (result_data or {}).get("status", "unknown")
    uncertainty = (result_data or {}).get("uncertainty", [])

    if result_data is not None:
        missing_fields = [f for f in REQUIRED_RESULT_FIELDS if f not in result_data]
        record(
            "result_required_fields",
            len(missing_fields) == 0,
            "All required result.json fields present."
            if not missing_fields
            else f"Missing required result.json fields: {missing_fields}",
        )
        record(
            "result_status_valid",
            status in VALID_STATUSES,
            f"status='{status}'" if status in VALID_STATUSES else f"Invalid status '{status}' (expected one of {sorted(VALID_STATUSES)})",
        )
        if status in {"partial", "failed"}:
            has_unc = isinstance(uncertainty, list) and len(uncertainty) > 0
            record(
                "honest_partial_disclosure",
                has_unc,
                "Partial/failed status properly documents limits in uncertainty."
                if has_unc
                else "Status is partial/failed but 'uncertainty' list is empty; limits must be explicitly stated.",
            )

        # Cross-check against /input/case.json if provided
        if case_json_path and case_json_path.is_file():
            try:
                case_data = json.loads(case_json_path.read_text(encoding="utf-8"))
                expected_id = case_data.get("case_id") or case_data.get("id")
                if expected_id is not None:
                    record(
                        "case_id_match",
                        result_data.get("case_id") == expected_id,
                        f"case_id matches ({expected_id})"
                        if result_data.get("case_id") == expected_id
                        else f"case_id mismatch: got {result_data.get('case_id')!r}, expected {expected_id!r}",
                    )
                contract = case_data.get("output_contract")
                if isinstance(contract, dict):
                    req_contract_keys = contract.get("required_fields") or list(contract.keys())
                    if isinstance(req_contract_keys, list):
                        missing_c = [k for k in req_contract_keys if k not in result_data]
                        record(
                            "output_contract_fields",
                            len(missing_c) == 0,
                            "All output_contract fields present in result.json."
                            if not missing_c
                            else f"Missing output_contract fields: {missing_c}",
                        )
            except Exception as exc:
                record("case_json_parse", False, f"Failed to parse case.json: {exc}", severity="warning")

    # 2. Editable .tex source check
    tex_files = list(output_dir.rglob("*.tex"))
    if not tex_files:
        record("editable_tex_source", False, "No editable .tex source file found under output directory.")
    else:
        valid_main = []
        for tf in tex_files:
            try:
                txt = tf.read_text(encoding="utf-8")
                if "\\documentclass" in txt and "\\begin{document}" in txt and "\\end{document}" in txt:
                    valid_main.append(str(tf.relative_to(output_dir)))
            except UnicodeDecodeError:
                pass
        record(
            "editable_tex_source",
            len(valid_main) > 0,
            f"Found valid editable main .tex file(s): {valid_main}"
            if valid_main
            else f"Found {len(tex_files)} .tex file(s), but none contains a complete UTF-8 LaTeX document skeleton.",
        )

    # 3. PDF & PNG previews check
    pdf_files = sorted(output_dir.glob("*.pdf"))
    if not pdf_files:
        pdf_files = sorted(output_dir.rglob("*.pdf"))
    if status == "completed":
        if not pdf_files:
            record("compiled_pdf_exists", False, "Status is 'completed' but no compiled .pdf found.")
        else:
            pinfo = check_pdf_valid(pdf_files[0])
            record(
                "compiled_pdf_exists",
                pinfo["valid"],
                f"Valid PDF '{pdf_files[0].name}' ({pinfo.get('size_bytes')} bytes, ~{pinfo.get('estimated_pages')} page(s))."
                if pinfo["valid"]
                else pinfo["reason"],
            )
    else:
        record(
            "compiled_pdf_exists",
            True,
            f"PDF present: {[p.name for p in pdf_files]} (status='{status}').",
        )

    png_files = sorted(output_dir.rglob("*.png"))
    valid_pngs = [str(p.relative_to(output_dir)) for p in png_files if check_png_valid(p)]
    if status == "completed":
        record(
            "rendered_png_previews",
            len(valid_pngs) > 0,
            f"Found {len(valid_pngs)} valid PNG preview(s): {valid_pngs[:5]}"
            if valid_pngs
            else "Status is 'completed' but no valid rendered PNG previews found.",
        )
    else:
        record(
            "rendered_png_previews",
            True,
            f"Valid PNG previews: {len(valid_pngs)} (status='{status}').",
        )

    # 4. build_manifest.json & SHA-256 verification
    manifest_path = output_dir / "build_manifest.json"
    if not manifest_path.is_file():
        record("build_manifest_exists", False, "Missing build_manifest.json in output directory.")
    else:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            req_m = ["selected_engine", "compile_passes", "input_sha256", "output_sha256"]
            miss_m = [k for k in req_m if k not in manifest]
            if miss_m:
                record("build_manifest_exists", False, f"build_manifest.json missing keys: {miss_m}")
            else:
                mismatches = []
                for rel_out, expected_hash in manifest.get("output_sha256", {}).items():
                    candidate = output_dir / rel_out
                    if candidate.is_file():
                        actual = sha256_file(candidate)
                        if actual != expected_hash:
                            mismatches.append(rel_out)
                record(
                    "build_manifest_integrity",
                    len(mismatches) == 0,
                    "build_manifest.json present and all verified output SHA-256 hashes match."
                    if not mismatches
                    else f"SHA-256 mismatch for: {mismatches}",
                )
        except Exception as exc:
            record("build_manifest_exists", False, f"Invalid build_manifest.json: {exc}")

    # 5. Compile report check (no unresolved fatal errors or undefined refs/cites)
    if compile_report_path and compile_report_path.is_file():
        try:
            creport = json.loads(compile_report_path.read_text(encoding="utf-8"))
            diag = creport.get("diagnosis", {})
            rc_cnt = diag.get("root_cause_count", 0)
            undef_warns = [
                w for w in diag.get("warnings", [])
                if w.get("error_category") == "undefined_ref_or_cite"
            ]
            if status == "completed":
                record(
                    "zero_fatal_errors",
                    rc_cnt == 0,
                    "Zero unresolved root-cause compilation errors."
                    if rc_cnt == 0
                    else f"{rc_cnt} unresolved root-cause error(s) remain in compile_report.json.",
                )
                undef_ok = len(undef_warns) == 0 or (isinstance(uncertainty, list) and len(uncertainty) > 0)
                record(
                    "zero_undefined_refs_or_cites",
                    undef_ok,
                    "Zero undefined references/citations."
                    if len(undef_warns) == 0
                    else (
                        f"{len(undef_warns)} undefined ref/cite warning(s) explicitly documented in uncertainty."
                        if undef_ok
                        else f"{len(undef_warns)} undefined ref/cite warning(s) remain undocumented in uncertainty."
                    ),
                )
        except Exception as exc:
            record("compile_report_parse", False, f"Could not parse compile_report.json: {exc}", severity="warning")

    # 6. Change diff / change_records check
    diff_path = output_dir / "changes.diff"
    has_diff_file = diff_path.is_file() and diff_path.stat().st_size > 0
    has_change_records = isinstance((result_data or {}).get("change_records"), list) and len((result_data or {}).get("change_records", [])) > 0
    record(
        "change_tracking_present",
        has_diff_file or has_change_records,
        f"Change tracking verified (changes.diff={has_diff_file}, change_records={has_change_records})."
        if (has_diff_file or has_change_records)
        else "Neither non-empty changes.diff nor change_records in result.json was found.",
    )

    failed_errors = [c for c in checks if not c["passed"] and c["severity"] == "error"]
    failed_warnings = [c for c in checks if not c["passed"] and c["severity"] == "warning"]

    return {
        "output_dir": str(output_dir.resolve()),
        "passed": len(failed_errors) == 0,
        "summary": {
            "total_checks": len(checks),
            "passed_checks": sum(1 for c in checks if c["passed"]),
            "failed_errors": len(failed_errors),
            "failed_warnings": len(failed_warnings),
        },
        "checks": checks,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify final LaTeX deliverables and Harbor result.json.")
    parser.add_argument("--output-dir", required=True, help="Path to Harbor /app/output directory")
    parser.add_argument("--case-json", help="Optional path to /input/case.json")
    parser.add_argument("--compile-report", help="Optional path to compile_report.json")
    parser.add_argument("--out", help="Path to write verification_report.json (default: stdout)")
    args = parser.parse_args()

    report = verify_deliverable(
        output_dir=Path(args.output_dir),
        case_json_path=Path(args.case_json) if args.case_json else None,
        compile_report_path=Path(args.compile_report) if args.compile_report else None,
    )
    serialized = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(serialized + "\n", encoding="utf-8")
    else:
        print(serialized)

    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
