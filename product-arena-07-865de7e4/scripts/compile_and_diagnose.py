#!/usr/bin/env python3
"""
Reproducible multi-pass LaTeX compiler, root-cause log diagnoser, PDF->PNG preview
renderer, and build_manifest.json generator.

Features:
  (a) Auto-detects TeX distribution, available engines (xelatex/lualatex/pdflatex/latexmk),
      bibliography tools (biber/bibtex), and PDF renderers (pdftoppm/gs/pypdfium2).
      Auto-selects engine based on CJK/fontspec/xeCJK/ctex/luacode usage.
  (b) Runs standard multi-pass convergent compilation (engine -> bib -> engine -> engine,
      with adaptive rerun check up to --max-passes), recording per-pass commands,
      exit codes, and durations.
  (c) Parses .log (and .blg) files, distinguishing ROOT-CAUSE errors from CASCADING
      secondary errors, with exact file, line, error_category, and fix suggestions.
      Also supports --parse-log-only <logfile> for offline/mock log diagnosis.
  (d) Renders compiled PDF pages to PNG previews for visual inspection.
  (e) Emits reproducible build_manifest.json (TeX version, engine, package version
      snapshot from .log, compile commands/passes, and SHA-256 hashes of inputs/outputs).
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def run_cmd(
    cmd: List[str], cwd: Optional[Path] = None, timeout: int = 120
) -> Tuple[int, str, str, float]:
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return proc.returncode, proc.stdout, proc.stderr, round(time.monotonic() - t0, 3)
    except subprocess.TimeoutExpired:
        return 124, "", f"Command timed out after {timeout}s: {' '.join(cmd)}", round(time.monotonic() - t0, 3)
    except FileNotFoundError as exc:
        return 127, "", str(exc), round(time.monotonic() - t0, 3)


def probe_environment() -> Dict[str, Any]:
    engines = {}
    for eng in ("xelatex", "lualatex", "pdflatex", "latexmk"):
        p = shutil.which(eng)
        ver = None
        if p:
            rc, out, _, _ = run_cmd([eng, "--version"], timeout=10)
            if rc == 0 and out:
                ver = out.splitlines()[0].strip()
        engines[eng] = {"available": bool(p), "path": p, "version": ver}

    bib_tools = {}
    for bt in ("biber", "bibtex"):
        p = shutil.which(bt)
        ver = None
        if p:
            rc, out, _, _ = run_cmd([bt, "--version"], timeout=10)
            if rc == 0 and out:
                ver = out.splitlines()[0].strip()
        bib_tools[bt] = {"available": bool(p), "path": p, "version": ver}

    renderers = {
        "pdftoppm": bool(shutil.which("pdftoppm")),
        "gs": bool(shutil.which("gs")),
        "pypdfium2": False,
    }
    try:
        import pypdfium2  # noqa: F401
        renderers["pypdfium2"] = True
    except ImportError:
        pass

    return {
        "os": f"{platform.system()} {platform.release()}",
        "python_version": platform.python_version(),
        "engines": engines,
        "bib_tools": bib_tools,
        "renderers": renderers,
        "kpsewhich": bool(shutil.which("kpsewhich")),
        "fc_list": bool(shutil.which("fc-list")),
    }


def analyze_source_requirements(main_tex: Path) -> Dict[str, Any]:
    """Scan main .tex and direct local .tex files to determine engine and bib tool."""
    root = main_tex.parent
    combined_text = ""
    for p in [main_tex] + sorted(root.glob("*.tex")):
        if p.is_file():
            try:
                combined_text += "\n" + p.read_text(encoding="utf-8", errors="replace")
            except Exception:
                pass

    has_cjk = bool(CJK_RE.search(combined_text))
    uses_fontspec = bool(re.search(r"\\usepackage(?:\[[^\]]*\])?\{[^}]*(?:fontspec|xeCJK|ctex|polyglossia)[^}]*\}", combined_text))
    uses_ctex_class = bool(re.search(r"\\documentclass(?:\[[^\]]*\])?\{ctex(?:art|rep|book)\}", combined_text))
    uses_luacode = bool(re.search(r"\\usepackage(?:\[[^\]]*\])?\{[^}]*(?:luacode|luatexbase)[^}]*\}", combined_text))
    uses_biblatex = bool(re.search(r"\\usepackage(?:\[[^\]]*\])?\{[^}]*biblatex[^}]*\}", combined_text))
    biblatex_bibtex_backend = bool(re.search(r"\\usepackage\[[^\]]*backend\s*=\s*bibtex[^\]]*\]\{biblatex\}", combined_text))
    uses_bibliography = bool(re.search(r"\\bibliography\{|\\addbibresource", combined_text))

    if uses_luacode:
        preferred_engine = "lualatex"
    elif has_cjk or uses_fontspec or uses_ctex_class:
        preferred_engine = "xelatex"
    else:
        preferred_engine = "pdflatex"

    if not uses_bibliography:
        preferred_bib = None
    elif uses_biblatex and not biblatex_bibtex_backend:
        preferred_bib = "biber"
    else:
        preferred_bib = "bibtex"

    return {
        "has_cjk": has_cjk,
        "uses_fontspec_or_cjk_pkg": uses_fontspec or uses_ctex_class,
        "uses_luacode": uses_luacode,
        "uses_biblatex": uses_biblatex,
        "uses_bibliography": uses_bibliography,
        "preferred_engine": preferred_engine,
        "preferred_bib_tool": preferred_bib,
    }


def select_engine(
    env: Dict[str, Any], req: Dict[str, Any], forced_engine: Optional[str] = None
) -> Tuple[Optional[str], List[str]]:
    notes: List[str] = []
    available = env["engines"]

    if forced_engine and forced_engine != "auto":
        if available.get(forced_engine, {}).get("available"):
            return forced_engine, notes
        notes.append(f"Requested engine '{forced_engine}' is not installed in this environment.")
        return None, notes

    pref = req["preferred_engine"]
    if available.get(pref, {}).get("available"):
        return pref, notes

    # Graceful fallback chain
    if pref == "xelatex":
        if available.get("lualatex", {}).get("available"):
            notes.append("Preferred engine 'xelatex' unavailable; falling back to 'lualatex' (Unicode/fontspec compatible).")
            return "lualatex", notes
        if available.get("pdflatex", {}).get("available"):
            notes.append("Preferred Unicode engine ('xelatex'/'lualatex') unavailable; falling back to 'pdflatex' (may fail on fontspec/xeCJK).")
            return "pdflatex", notes
    elif pref == "lualatex":
        for cand in ("xelatex", "pdflatex"):
            if available.get(cand, {}).get("available"):
                notes.append(f"Preferred engine 'lualatex' unavailable; falling back to '{cand}'.")
                return cand, notes
    else:
        for cand in ("xelatex", "lualatex"):
            if available.get(cand, {}).get("available"):
                notes.append(f"Preferred engine 'pdflatex' unavailable; falling back to '{cand}'.")
                return cand, notes

    notes.append("No TeX engine (xelatex/lualatex/pdflatex) is installed in this environment.")
    return None, notes


# ---------------------------------------------------------------------------
# Log Parser: Root-Cause vs Cascade Diagnosis
# ---------------------------------------------------------------------------

def _match_error_rules(text: str) -> Optional[Tuple[str, str]]:
    m_cls = re.search(r"File `([^']+\.cls)' not found", text)
    if m_cls:
        return (
            "template_class_missing",
            f"Provide template class file '{m_cls.group(1)}' in the project directory or install its TeX package.",
        )

    m_pkg = re.search(r"File `([^']+\.(?:sty|def|clo|fd))' not found", text)
    if m_pkg:
        return (
            "missing_package",
            f"Install missing TeX package providing '{m_pkg.group(1)}' or replace it with an installed standard package.",
        )

    if re.search(r"fontspec Error|Font .* cannot be found|CJK font .* not found|Metric \(TFM\) file .* not found", text, re.I):
        return (
            "missing_font",
            "Check available system fonts via 'fc-list' and update \\setmainfont / \\setCJKmainfont to an installed font.",
        )

    if re.search(r"Extra alignment tab has been changed to \\cr|Misplaced \\noalign|Illegal character in array arg|Misplaced alignment tab character &", text):
        return (
            "table_alignment",
            "Check the tabular column specification against the number of '&' separators in this row, or escape literal '&' as '\\&'.",
        )

    if re.search(r"Missing \$ inserted|Display math should end with \$\$|Bad math environment delimiter|Command .* invalid in math mode|You can't use `macro parameter", text):
        return (
            "math_mode",
            "Verify balanced '$' / '\\[...\\]' delimiters; escape '_' or '^' in text mode or wrap math symbols in '$...$'.",
        )

    if re.search(r"File ended while scanning|Runaway argument|ended by \\end\{|Paragraph ended before .* was complete|Extra \}, or forgotten|Too many \}'s|Missing \} inserted", text):
        return (
            "unclosed_group_or_env",
            "Check for unclosed '{...}' braces or mismatched '\\begin{...}...\\end{...}' environments near or above this line.",
        )

    if re.search(r"Undefined control sequence|Environment .* undefined", text):
        return (
            "undefined_control_sequence",
            "Fix command/environment spelling or load the package that defines it (e.g., amsmath, booktabs, graphicx, hyperref).",
        )

    if re.search(r"File `([^']+)' not found", text):
        return (
            "missing_package",
            "Check the missing file name/path (image, \\input subfile, or style file) and restore it.",
        )
    return None


def classify_error(msg: str, context: str) -> Tuple[str, str]:
    """Return (error_category, fix_suggestion) prioritizing primary error message."""
    res = _match_error_rules(msg)
    if res is not None:
        return res
    res = _match_error_rules(f"{msg}\n{context}")
    if res is not None:
        return res
    return (
        "syntax_or_other",
        "Inspect the exact line and preceding lines in the referenced .tex file for LaTeX syntax errors.",
    )


def extract_package_versions(log_text: str) -> List[Dict[str, str]]:
    """Extract loaded package/class version snapshots from TeX .log."""
    pkgs: List[Dict[str, str]] = []
    seen = set()
    for m in re.finditer(
        r"^(Package|Document Class):\s+([A-Za-z0-9._-]+)\s+(\d{4}[/-]\d{2}[/-]\d{2}[^\n]*)",
        log_text,
        re.M,
    ):
        kind, name, ver = m.group(1), m.group(2), m.group(3).strip()
        key = (kind, name)
        if key not in seen:
            seen.add(key)
            pkgs.append({"type": kind, "name": name, "version": ver})
    return pkgs


def parse_latex_log(log_text: str, default_file: str = "main.tex") -> Dict[str, Any]:
    """
    Parse a LaTeX .log file into structured diagnostics, separating root-cause
    errors from cascading secondary errors, plus warnings and overfull hbox info.
    """
    lines = log_text.splitlines()
    raw_errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    overfull_hboxes: List[Dict[str, Any]] = []

    # Track paren-balanced TeX file stack for non-file-line-error logs
    file_stack: List[Optional[str]] = [default_file]
    fle_pat = re.compile(r"^([^\s:]+\.(?:tex|cls|sty|bbl)):(\d+):\s*(.+)$")

    def current_tex_file() -> str:
        for f in reversed(file_stack):
            if f and f.endswith(".tex"):
                return f
        return default_file

    def collect_ctx(start_idx: int, max_lines: int = 5) -> List[str]:
        out: List[str] = []
        for k in range(start_idx + 1, min(len(lines), start_idx + 1 + max_lines)):
            nxt = lines[k]
            if (
                nxt.startswith("! ")
                or fle_pat.match(nxt)
                or nxt.startswith("LaTeX Warning:")
                or nxt.startswith("Overfull \\hbox")
            ):
                break
            out.append(nxt)
        return out

    i = 0
    n = len(lines)
    while i < n:
        ln = lines[i]

        # Update file stack from '(' and ')' tokens on non-error lines
        if not ln.startswith("! ") and not fle_pat.match(ln):
            pos = 0
            while pos < len(ln):
                ch = ln[pos]
                if ch == "(":
                    m_fp = re.match(r"\((\.\/[^\s()]+|\\/[^\s()]+)", ln[pos:])
                    if m_fp:
                        cand = m_fp.group(1).lstrip("./")
                        file_stack.append(cand)
                        pos += len(m_fp.group(0))
                        continue
                    else:
                        file_stack.append(None)
                elif ch == ")" and len(file_stack) > 1:
                    file_stack.pop()
                pos += 1

        current_file = current_tex_file()

        # 1. Match -file-line-error style: ./main.tex:42: Undefined control sequence.
        m_fle = fle_pat.match(ln)
        if m_fle and not ln.startswith("LaTeX Warning") and not ln.startswith("Package "):
            fpath = m_fle.group(1).lstrip("./")
            lineno = int(m_fle.group(2))
            msg = m_fle.group(3).strip()
            ctx_lines = collect_ctx(i, 5)
            ctx = "\n".join(ctx_lines)
            cat, fix = classify_error(msg, ctx)
            raw_errors.append(
                {
                    "file": fpath,
                    "line": lineno,
                    "message": msg,
                    "context": ctx_lines[:3],
                    "error_category": cat,
                    "fix_suggestion": fix,
                }
            )
            i += 1
            continue

        # 2. Match classic TeX '! Error message'
        if ln.startswith("! "):
            msg = ln[2:].strip()
            ctx_lines = collect_ctx(i, 6)
            ctx = "\n".join(ctx_lines)
            lineno = None
            for cl in ctx_lines:
                ml = re.match(r"^l\.(\d+)\s", cl)
                if ml:
                    lineno = int(ml.group(1))
                    break
            cat, fix = classify_error(msg, ctx)
            raw_errors.append(
                {
                    "file": current_file,
                    "line": lineno,
                    "message": msg,
                    "context": ctx_lines[:3],
                    "error_category": cat,
                    "fix_suggestion": fix,
                }
            )
            i += 1
            continue

        # 3. Undefined references / citations
        m_ref = re.search(r"LaTeX Warning: Reference `([^']+)' on page (\S+) undefined on input line (\d+)", ln)
        if m_ref:
            warnings.append(
                {
                    "error_category": "undefined_ref_or_cite",
                    "file": current_file,
                    "line": int(m_ref.group(3)),
                    "message": f"Undefined reference '{m_ref.group(1)}' on page {m_ref.group(2)}.",
                    "fix_suggestion": f"Ensure \\label{{{m_ref.group(1)}}} exists and run another compilation pass.",
                }
            )
            i += 1
            continue

        m_cite = re.search(r"(?:LaTeX|Package natbib|Package biblatex) Warning: Citation `([^']+)'(?: on page \S+)? undefined(?: on input line (\d+))?", ln)
        if m_cite:
            warnings.append(
                {
                    "error_category": "undefined_ref_or_cite",
                    "file": current_file,
                    "line": int(m_cite.group(2)) if m_cite.group(2) else None,
                    "message": f"Undefined citation '{m_cite.group(1)}'.",
                    "fix_suggestion": f"Verify '{m_cite.group(1)}' exists in the .bib file and run bibtex/biber + 2 LaTeX passes.",
                }
            )
            i += 1
            continue

        # 4. Overfull \hbox
        m_oh = re.search(r"Overfull \\hbox \(([0-9.]+)pt too wide\) in paragraph at lines (\d+)--(\d+)", ln)
        if m_oh:
            pts = float(m_oh.group(1))
            overfull_hboxes.append(
                {
                    "error_category": "overfull_hbox",
                    "file": current_file,
                    "line": int(m_oh.group(2)),
                    "line_end": int(m_oh.group(3)),
                    "overflow_pt": pts,
                    "message": ln.strip(),
                    "fix_suggestion": "Reflow text, allow hyphenation, wrap long equations in align/multline, or use tabularx/p{} columns.",
                }
            )
            i += 1
            continue

        i += 1

    # -----------------------------------------------------------------------
    # Root-cause vs Cascading Error Separation
    # -----------------------------------------------------------------------
    root_causes: List[Dict[str, Any]] = []
    cascading_errors: List[Dict[str, Any]] = []

    has_missing_dep = None
    last_math_root: Optional[Dict[str, Any]] = None
    last_unclosed_root: Optional[Dict[str, Any]] = None
    last_table_root: Optional[Dict[str, Any]] = None

    for idx, err in enumerate(raw_errors, start=1):
        err_id = f"ERR-{idx:03d}"
        err["id"] = err_id
        msg_lower = err["message"].lower()
        cat = err["error_category"]
        is_cascade = False
        caused_by: Optional[str] = None
        cascade_reason: Optional[str] = None

        # Rule 1: Emergency stop / Fatal error is always secondary if any prior root cause exists
        if ("emergency stop" in msg_lower or "fatal error occurred" in msg_lower) and root_causes:
            is_cascade = True
            caused_by = root_causes[-1]["id"]
            cascade_reason = "TeX aborted compilation due to an earlier root-cause error."

        # Rule 2: Missing .cls or .sty causes downstream undefined control sequence errors
        elif has_missing_dep and cat == "undefined_control_sequence":
            is_cascade = True
            caused_by = has_missing_dep["id"]
            cascade_reason = f"Command is likely undefined because dependency failed in {has_missing_dep['id']}."

        # Rule 3: Unclosed group/env cascades into subsequent ended-by / runaway errors
        elif last_unclosed_root and cat == "unclosed_group_or_env":
            if err["file"] == last_unclosed_root["file"]:
                is_cascade = True
                caused_by = last_unclosed_root["id"]
                cascade_reason = f"Secondary structural mismatch triggered by unclosed group/environment in {last_unclosed_root['id']}."

        # Rule 4: Math mode error on line L cascades into math/brace/undefined errors within [L, L+3]
        elif (
            last_math_root
            and err["file"] == last_math_root["file"]
            and err["line"] is not None
            and last_math_root["line"] is not None
            and 0 <= (err["line"] - last_math_root["line"]) <= 3
            and cat in {"math_mode", "unclosed_group_or_env", "undefined_control_sequence"}
        ):
            is_cascade = True
            caused_by = last_math_root["id"]
            cascade_reason = f"Cascading math/delimiter error within 3 lines of {last_math_root['id']}."

        # Rule 5: Repeated table alignment errors on the exact same line
        elif (
            last_table_root
            and cat == "table_alignment"
            and err["file"] == last_table_root["file"]
            and err["line"] == last_table_root["line"]
        ):
            is_cascade = True
            caused_by = last_table_root["id"]
            cascade_reason = f"Repeated alignment tab overflow on the same row as {last_table_root['id']}."

        err["is_cascade"] = is_cascade
        err["caused_by"] = caused_by
        if cascade_reason:
            err["cascade_reason"] = cascade_reason

        if is_cascade:
            cascading_errors.append(err)
        else:
            root_causes.append(err)
            if cat in {"template_class_missing", "missing_package"} and has_missing_dep is None:
                has_missing_dep = err
            elif cat == "math_mode":
                last_math_root = err
            elif cat == "unclosed_group_or_env":
                last_unclosed_root = err
            elif cat == "table_alignment":
                last_table_root = err

    needs_rerun = bool(
        re.search(
            r"Rerun to get cross-references right|Label\(s\) may have changed|"
            r"Rerun to get citations correct|Please \(re\)run Biber",
            log_text,
        )
    )
    pdf_pages = None
    m_pages = re.search(r"Output written on .+?\((\d+)\s+page", log_text)
    if m_pages:
        pdf_pages = int(m_pages.group(1))

    return {
        "total_errors": len(raw_errors),
        "root_cause_count": len(root_causes),
        "cascading_error_count": len(cascading_errors),
        "warning_count": len(warnings),
        "overfull_hbox_count": len(overfull_hboxes),
        "needs_rerun": needs_rerun,
        "pdf_pages_reported": pdf_pages,
        "root_causes": root_causes,
        "cascading_errors": cascading_errors,
        "warnings": warnings,
        "overfull_hboxes": overfull_hboxes,
        "package_versions": extract_package_versions(log_text),
    }


def render_pdf_to_png(
    pdf_path: Path, preview_dir: Path, dpi: int = 150
) -> Tuple[List[str], Optional[str], Optional[str]]:
    """Render PDF pages to PNG previews using pdftoppm -> gs -> pypdfium2."""
    preview_dir.mkdir(parents=True, exist_ok=True)
    # Clean old previews
    for old in preview_dir.glob("page-*.png"):
        old.unlink()

    if shutil.which("pdftoppm"):
        prefix = preview_dir / "page"
        rc, _, err, _ = run_cmd(
            ["pdftoppm", "-png", "-r", str(dpi), str(pdf_path), str(prefix)],
            timeout=90,
        )
        pngs = sorted(preview_dir.glob("page-*.png"))
        if rc == 0 and pngs:
            return [str(p) for p in pngs], "pdftoppm", None

    if shutil.which("gs"):
        out_pat = str(preview_dir / "page-%02d.png")
        rc, _, err, _ = run_cmd(
            [
                "gs", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-sDEVICE=png16m",
                f"-r{dpi}", f"-sOutputFile={out_pat}", str(pdf_path),
            ],
            timeout=90,
        )
        pngs = sorted(preview_dir.glob("page-*.png"))
        if rc == 0 and pngs:
            return [str(p) for p in pngs], "gs", None

    try:
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(str(pdf_path))
        scale = dpi / 72.0
        out_files = []
        for idx in range(len(doc)):
            page = doc[idx]
            bitmap = page.render(scale=scale)
            pil_img = bitmap.to_pil()
            out_p = preview_dir / f"page-{idx + 1:02d}.png"
            pil_img.save(str(out_p))
            out_files.append(str(out_p))
        if out_files:
            return out_files, "pypdfium2", None
    except Exception as exc:
        return [], None, f"PNG rendering failed (no working pdftoppm/gs/pypdfium2): {exc}"

    return [], None, "No PDF renderer (pdftoppm/gs/pypdfium2) succeeded."


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Multi-pass LaTeX compiler, root-cause log diagnoser, PNG renderer, and manifest builder."
    )
    parser.add_argument("--main", help="Path to main .tex file")
    parser.add_argument("--engine", default="auto", choices=["auto", "xelatex", "lualatex", "pdflatex"])
    parser.add_argument("--out-dir", help="Directory to copy final PDF and outputs")
    parser.add_argument("--preview-dir", help="Directory to save rendered PNG previews")
    parser.add_argument("--report", help="Path to write compile_report.json")
    parser.add_argument("--manifest", help="Path to write build_manifest.json")
    parser.add_argument("--max-passes", type=int, default=4, help="Max LaTeX passes (default: 4)")
    parser.add_argument("--dpi", type=int, default=150, help="PNG preview DPI (default: 150)")
    parser.add_argument(
        "--parse-log-only",
        help="Offline mode: parse an existing .log file without running TeX",
    )
    args = parser.parse_args()

    env = probe_environment()

    # Offline / mock log diagnosis mode
    if args.parse_log_only:
        log_path = Path(args.parse_log_only)
        if not log_path.is_file():
            print(f"Error: log file not found: {log_path}", file=sys.stderr)
            return 2
        log_text = log_path.read_text(encoding="utf-8", errors="replace")
        diag = parse_latex_log(log_text, default_file=log_path.stem + ".tex")
        report = {
            "mode": "parse_log_only",
            "log_file": str(log_path.resolve()),
            "environment": env,
            "diagnosis": diag,
            "status": "passed" if diag["root_cause_count"] == 0 else "failed",
        }
        serialized = json.dumps(report, ensure_ascii=False, indent=2)
        if args.report:
            Path(args.report).parent.mkdir(parents=True, exist_ok=True)
            Path(args.report).write_text(serialized + "\n", encoding="utf-8")
        else:
            print(serialized)
        return 0 if diag["root_cause_count"] == 0 else 1

    if not args.main:
        parser.error("--main is required unless --parse-log-only is specified.")

    main_tex = Path(args.main).resolve()
    if not main_tex.is_file():
        print(f"Error: main .tex file not found: {main_tex}", file=sys.stderr)
        return 2

    work_dir = main_tex.parent
    jobname = main_tex.stem
    req = analyze_source_requirements(main_tex)
    engine, engine_notes = select_engine(env, req, forced_engine=args.engine)

    passes: List[Dict[str, Any]] = []
    bib_tool_used: Optional[str] = None
    compile_succeeded = False
    converged = False
    pdf_path = work_dir / f"{jobname}.pdf"
    log_path = work_dir / f"{jobname}.log"

    if engine is None:
        diag = {
            "total_errors": 1,
            "root_cause_count": 1,
            "cascading_error_count": 0,
            "warning_count": 0,
            "overfull_hbox_count": 0,
            "needs_rerun": False,
            "pdf_pages_reported": None,
            "root_causes": [
                {
                    "id": "ERR-001",
                    "file": main_tex.name,
                    "line": 1,
                    "message": "No TeX engine available in environment.",
                    "error_category": "missing_package",
                    "fix_suggestion": "Install TeX Live (pdflatex/xelatex/lualatex) in the runtime environment.",
                    "is_cascade": False,
                    "caused_by": None,
                }
            ],
            "cascading_errors": [],
            "warnings": [],
            "overfull_hboxes": [],
            "package_versions": [],
        }
    else:
        eng_cmd = [engine, "-interaction=nonstopmode", "-file-line-error", main_tex.name]

        # Pass 1: Initial LaTeX pass
        rc, _, _, dur = run_cmd(eng_cmd, cwd=work_dir)
        passes.append({"pass": 1, "tool": engine, "command": " ".join(eng_cmd), "exit_code": rc, "duration_sec": dur})

        # Bibliography pass if required and aux/bcf exists
        pref_bib = req["preferred_bib_tool"]
        if pref_bib:
            if env["bib_tools"].get(pref_bib, {}).get("available"):
                bib_tool_used = pref_bib
            elif pref_bib == "biber" and env["bib_tools"].get("bibtex", {}).get("available"):
                engine_notes.append("Preferred 'biber' unavailable; attempting 'bibtex' fallback.")
                bib_tool_used = "bibtex"
            else:
                engine_notes.append(f"Bibliography tool '{pref_bib}' unavailable; citations may remain unresolved.")

        if bib_tool_used:
            bib_cmd = [bib_tool_used, jobname]
            brc, _, _, bdur = run_cmd(bib_cmd, cwd=work_dir)
            passes.append(
                {
                    "pass": len(passes) + 1,
                    "tool": bib_tool_used,
                    "command": " ".join(bib_cmd),
                    "exit_code": brc,
                    "duration_sec": bdur,
                }
            )

        # Follow-up LaTeX passes for convergence (at least 2 total latex passes if bib or refs exist)
        latex_passes_done = 1
        while latex_passes_done < args.max_passes:
            log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
            cur_diag = parse_latex_log(log_text, default_file=main_tex.name)
            # Stop early if fatal root cause prevents PDF creation
            if cur_diag["root_cause_count"] > 0 and not pdf_path.is_file():
                break
            need_more = (
                cur_diag["needs_rerun"]
                or (bib_tool_used is not None and latex_passes_done < 3)
                or (latex_passes_done == 1 and cur_diag["warning_count"] > 0)
            )
            if not need_more:
                converged = True
                break
            rc, _, _, dur = run_cmd(eng_cmd, cwd=work_dir)
            latex_passes_done += 1
            passes.append(
                {
                    "pass": len(passes) + 1,
                    "tool": engine,
                    "command": " ".join(eng_cmd),
                    "exit_code": rc,
                    "duration_sec": dur,
                }
            )

        final_log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
        diag = parse_latex_log(final_log_text, default_file=main_tex.name)
        if not diag["needs_rerun"] and diag["root_cause_count"] == 0:
            converged = True
        compile_succeeded = pdf_path.is_file() and diag["root_cause_count"] == 0 and passes[-1]["exit_code"] == 0

    # Copy PDF to --out-dir if requested
    final_pdf_path = pdf_path
    if args.out_dir and pdf_path.is_file():
        out_dir = Path(args.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        final_pdf_path = out_dir / pdf_path.name
        if final_pdf_path.resolve() != pdf_path.resolve():
            shutil.copy2(pdf_path, final_pdf_path)

    # Render PNG previews
    previews: List[str] = []
    renderer_used: Optional[str] = None
    render_error: Optional[str] = None
    if final_pdf_path.is_file():
        pdir = Path(args.preview_dir) if args.preview_dir else (final_pdf_path.parent / "previews")
        previews, renderer_used, render_error = render_pdf_to_png(final_pdf_path, pdir, dpi=args.dpi)

    # Build reproducibility manifest
    input_hashes: Dict[str, str] = {}
    for ext in ("*.tex", "*.bib", "*.cls", "*.sty", "*.bst"):
        for fp in sorted(work_dir.rglob(ext)):
            if fp.is_file():
                rel = fp.relative_to(work_dir).as_posix()
                input_hashes[rel] = sha256_file(fp)

    output_hashes: Dict[str, str] = {}
    if final_pdf_path.is_file():
        output_hashes[final_pdf_path.name] = sha256_file(final_pdf_path)
    for png in previews:
        pp = Path(png)
        if pp.is_file():
            output_hashes[f"previews/{pp.name}"] = sha256_file(pp)

    manifest = {
        "schema_version": "1.0",
        "generated_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "main_file": main_tex.name,
        "selected_engine": engine,
        "engine_version": env["engines"].get(engine, {}).get("version") if engine else None,
        "bib_tool": bib_tool_used,
        "bib_tool_version": env["bib_tools"].get(bib_tool_used, {}).get("version") if bib_tool_used else None,
        "renderer_used": renderer_used,
        "os": env["os"],
        "python_version": env["python_version"],
        "compile_passes": passes,
        "converged": converged,
        "package_versions": diag.get("package_versions", []),
        "input_sha256": input_hashes,
        "output_sha256": output_hashes,
    }

    if args.manifest:
        mpath = Path(args.manifest)
        mpath.parent.mkdir(parents=True, exist_ok=True)
        mpath.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    report = {
        "mode": "compile_and_diagnose",
        "main_file": str(main_tex),
        "selected_engine": engine,
        "bib_tool": bib_tool_used,
        "engine_notes": engine_notes,
        "source_requirements": req,
        "compile_succeeded": compile_succeeded,
        "converged": converged,
        "pdf_path": str(final_pdf_path) if final_pdf_path.is_file() else None,
        "preview_pngs": previews,
        "renderer_used": renderer_used,
        "render_error": render_error,
        "passes": passes,
        "diagnosis": diag,
    }

    serialized = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        rpath = Path(args.report)
        rpath.parent.mkdir(parents=True, exist_ok=True)
        rpath.write_text(serialized + "\n", encoding="utf-8")
    else:
        print(serialized)

    return 0 if compile_succeeded else 1


if __name__ == "__main__":
    sys.exit(main())
