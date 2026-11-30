#!/usr/bin/env python3
"""
Pre-compile static linter for LaTeX projects.

Recursively scans a main .tex file and all referenced \\input/\\include/\\subfile
files to detect:
  1. Unclosed/mismatched braces, environments, and math delimiters
  2. Preamble package conflicts, deprecated packages, loading order (e.g., hyperref),
     and engine/package mismatches (xeCJK/ctex/fontspec vs pdflatex)
  3. Table column count vs '&' separator mismatches (handling *{N}{...} & \\multicolumn)
  4. Unescaped special characters in prose mode (_, #, &)
  5. Undefined \\ref/\\eqref/\\cite targets and duplicate \\label definitions
  6. Missing image assets and missing local .cls/.bst/.sty dependencies

Outputs structured JSON (lint_report.json). Pure Python 3 standard library.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


VERBATIM_ENVS = {
    "verbatim", "verbatim*", "lstlisting", "minted", "comment",
    "filecontents", "filecontents*", "Verbatim", "BVerbatim", "LVerbatim",
}
MATH_ENVS = {
    "equation", "equation*", "align", "align*", "alignat", "alignat*",
    "gather", "gather*", "multline", "multline*", "flalign", "flalign*",
    "eqnarray", "eqnarray*", "math", "displaymath", "split", "cases",
    "pmatrix", "bmatrix", "Bmatrix", "vmatrix", "Vmatrix", "matrix", "array",
}
TABLE_ENVS = {"tabular", "tabular*", "tabularx", "tabulary", "longtable", "array"}

PACKAGES_ALLOWED_AFTER_HYPERREF = {
    "cleveref", "glossaries", "glossaries-extra", "bookmark", "hypcap",
    "algorithm", "algorithm2e", "algpseudocode", "ellipsis", "orcidlink",
    "cite", "natbib", "biblatex", "geometry",
}

IMAGE_EXTS = [".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg"]

CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")


def strip_comment(line: str) -> str:
    """Remove unescaped LaTeX comments starting with %."""
    out = []
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "\\":
            if i + 1 < n:
                out.append(line[i : i + 2])
                i += 2
                continue
        if ch == "%":
            break
        out.append(ch)
        i += 1
    return "".join(out)


def kpsewhich_exists(filename: str) -> Optional[bool]:
    """Return True/False if kpsewhich is available, else None."""
    if not shutil.which("kpsewhich"):
        return None
    try:
        res = subprocess.run(
            ["kpsewhich", filename],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return res.returncode == 0 and bool(res.stdout.strip())
    except Exception:
        return None


def resolve_tex_path(base_dir: Path, ref: str) -> Optional[Path]:
    """Resolve an \\input or \\include target path."""
    ref = ref.strip()
    candidates = [base_dir / ref]
    if not ref.endswith(".tex"):
        candidates.append(base_dir / f"{ref}.tex")
    for c in candidates:
        if c.is_file():
            return c.resolve()
    return None


def parse_column_spec_count(spec: str) -> Optional[int]:
    """Count declared columns in a tabular column spec (e.g., 'l|*{3}{c}p{2cm}')."""
    if not spec:
        return None

    def strip_balanced(s: str, pos: int) -> int:
        if pos >= len(s) or s[pos] != "{":
            return pos
        depth = 0
        while pos < len(s):
            if s[pos] == "\\" and pos + 1 < len(s):
                pos += 2
                continue
            if s[pos] == "{":
                depth += 1
            elif s[pos] == "}":
                depth -= 1
                if depth == 0:
                    return pos + 1
            pos += 1
        return pos

    # Expand *{N}{...} iteratively
    s = spec
    for _ in range(10):
        m = re.search(r"\*\{(\d+)\}\{", s)
        if not m:
            break
        count = int(m.group(1))
        body_start = m.end() - 1
        body_end = strip_balanced(s, body_start)
        body = s[body_start + 1 : body_end - 1]
        s = s[: m.start()] + (body * count) + s[body_end:]

    cols = 0
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch.isspace() or ch in "|":
            i += 1
        elif ch in "@!><":
            i += 1
            if i < n and s[i] == "{":
                i = strip_balanced(s, i)
        elif ch in "lcrXSY":
            cols += 1
            i += 1
        elif ch in "pmb":
            cols += 1
            i += 1
            if i < n and s[i] == "{":
                i = strip_balanced(s, i)
        elif ch == "D":
            # dcolumn D{in}{out}{digits}
            cols += 1
            i += 1
            for _ in range(3):
                if i < n and s[i] == "{":
                    i = strip_balanced(s, i)
        elif ch == "{":
            i = strip_balanced(s, i)
        else:
            # Custom column type (e.g., C, L, R, M defined via \newcolumntype)
            if ch.isalpha():
                cols += 1
                i += 1
                if i < n and s[i] == "{":
                    i = strip_balanced(s, i)
            else:
                i += 1
    return cols if cols > 0 else None


def extract_balanced_arg(text: str, start_idx: int) -> Tuple[Optional[str], int]:
    """Extract {...} starting at or after start_idx (skipping leading whitespace)."""
    n = len(text)
    i = start_idx
    while i < n and text[i].isspace():
        i += 1
    if i >= n or text[i] != "{":
        return None, start_idx
    depth = 0
    begin = i + 1
    while i < n:
        if text[i] == "\\" and i + 1 < n:
            i += 2
            continue
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[begin:i], i + 1
        i += 1
    return None, start_idx


def skip_optional_arg(text: str, start_idx: int) -> int:
    """Skip optional [...] argument if present."""
    n = len(text)
    i = start_idx
    while i < n and text[i].isspace():
        i += 1
    if i >= n or text[i] != "[":
        return start_idx
    depth = 0
    while i < n:
        if text[i] == "\\" and i + 1 < n:
            i += 2
            continue
        if text[i] == "[":
            depth += 1
        elif text[i] == "]":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return start_idx


class LatexLinter:
    def __init__(self, main_file: Path) -> None:
        self.main_file = main_file.resolve()
        self.root_dir = self.main_file.parent
        self.files_scanned: List[str] = []
        self.visited: Set[Path] = set()
        self.issues: List[Dict[str, Any]] = []
        self._issue_counter = 0

        # Project-wide aggregates
        self.labels: Dict[str, List[Tuple[str, int]]] = {}
        self.refs: List[Tuple[str, str, int, str]] = []  # (key, file, line, cmd)
        self.cites: List[Tuple[str, str, int, str]] = []  # (key, file, line, cmd)
        self.bib_files: List[Tuple[str, str, int]] = []  # (raw_name, file, line)
        self.packages: List[Tuple[str, str, str, int]] = []  # (pkg, opts, file, line)
        self.doc_classes: List[Tuple[str, str, int]] = []  # (cls, file, line)
        self.bst_styles: List[Tuple[str, str, int]] = []  # (bst, file, line)
        self.graphics_paths: List[str] = [""]
        self.graphics_refs: List[Tuple[str, str, int]] = []
        self.has_cjk = False
        self.has_documentclass = False
        self.has_begin_document = False
        self.has_end_document = False

    def add_issue(
        self,
        severity: str,
        category: str,
        file_path: str,
        line: int,
        message: str,
        suggestion: str,
    ) -> None:
        self._issue_counter += 1
        self.issues.append(
            {
                "id": f"LINT-{self._issue_counter:03d}",
                "severity": severity,
                "category": category,
                "file": file_path,
                "line": line,
                "message": message,
                "suggestion": suggestion,
            }
        )

    def rel(self, p: Path) -> str:
        try:
            return str(p.relative_to(self.root_dir))
        except ValueError:
            return str(p)

    def scan(self) -> Dict[str, Any]:
        if not self.main_file.is_file():
            self.add_issue(
                "error",
                "missing_file",
                str(self.main_file),
                1,
                f"Main LaTeX file not found: {self.main_file}",
                "Verify the --main path points to an existing .tex file.",
            )
            return self._build_report()

        self._scan_file(self.main_file)
        self._check_document_skeleton()
        self._check_preamble_and_packages()
        self._check_references_and_citations()
        self._check_external_assets()
        return self._build_report()

    def _scan_file(self, path: Path) -> None:
        resolved = path.resolve()
        if resolved in self.visited:
            return
        self.visited.add(resolved)
        rel_name = self.rel(resolved)
        self.files_scanned.append(rel_name)

        try:
            raw_text = resolved.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            self.add_issue(
                "error",
                "encoding_error",
                rel_name,
                1,
                "File is not valid UTF-8.",
                "Convert the .tex file to UTF-8 encoding without BOM.",
            )
            raw_text = resolved.read_text(encoding="latin-1", errors="replace")

        if CJK_RE.search(raw_text):
            self.has_cjk = True

        lines = raw_text.splitlines()
        cleaned_lines = [strip_comment(l) for l in lines]

        # Track environments, braces, math, and tables line-by-line
        env_stack: List[Tuple[str, int]] = []
        brace_stack: List[int] = []
        in_verbatim: Optional[str] = None
        in_display_bracket_math: Optional[int] = None
        in_inline_paren_math: Optional[int] = None
        in_double_dollar: Optional[int] = None
        in_document_body = False

        # For table checking: list of (env_name, start_line, declared_cols, buffer_lines)
        table_stack: List[Dict[str, Any]] = []

        for lineno, line in enumerate(cleaned_lines, start=1):
            # Handle verbatim mode
            if in_verbatim is not None:
                end_pat = rf"\\end\{{{re.escape(in_verbatim)}\}}"
                if re.search(end_pat, line):
                    in_verbatim = None
                continue

            # Check for verbatim start
            m_verb_begin = re.search(r"\\begin\{([^}]+)\}", line)
            if m_verb_begin and m_verb_begin.group(1) in VERBATIM_ENVS:
                in_verbatim = m_verb_begin.group(1)
                continue

            # Strip inline \verb|...| before structural analysis
            line_no_verb = re.sub(r"\\verb\*?(.)(?:(?!\1).)*\1", "", line)

            # Document class
            for m in re.finditer(r"\\documentclass(?:\[[^\]]*\])?\{([^}]+)\}", line_no_verb):
                self.has_documentclass = True
                self.doc_classes.append((m.group(1).strip(), rel_name, lineno))

            # Packages
            for m in re.finditer(r"\\usepackage(?:\[([^\]]*)\])?\{([^}]+)\}", line_no_verb):
                opts = (m.group(1) or "").strip()
                for pkg in m.group(2).split(","):
                    pkg = pkg.strip()
                    if pkg:
                        self.packages.append((pkg, opts, rel_name, lineno))

            # Graphicspath
            m_gp = re.search(r"\\graphicspath\{(.+)\}", line_no_verb)
            if m_gp:
                for gp in re.findall(r"\{([^}]+)\}", m_gp.group(1)):
                    self.graphics_paths.append(gp.strip())

            # Bibliography files and styles
            for m in re.finditer(r"\\bibliography\{([^}]+)\}", line_no_verb):
                for bf in m.group(1).split(","):
                    bf = bf.strip()
                    if bf:
                        self.bib_files.append((bf, rel_name, lineno))
            for m in re.finditer(r"\\addbibresource(?:\[[^\]]*\])?\{([^}]+)\}", line_no_verb):
                bf = m.group(1).strip()
                if bf:
                    self.bib_files.append((bf, rel_name, lineno))
            for m in re.finditer(r"\\bibliographystyle\{([^}]+)\}", line_no_verb):
                self.bst_styles.append((m.group(1).strip(), rel_name, lineno))

            # Labels
            for m in re.finditer(r"\\label\{([^}]+)\}", line_no_verb):
                lbl = m.group(1).strip()
                self.labels.setdefault(lbl, []).append((rel_name, lineno))

            # Cross-references
            for m in re.finditer(
                r"\\(ref|eqref|pageref|autoref|cref|Cref|nameref|vref)\{([^}]+)\}",
                line_no_verb,
            ):
                cmd, keys = m.group(1), m.group(2)
                for k in keys.split(","):
                    k = k.strip()
                    if k:
                        self.refs.append((k, rel_name, lineno, cmd))

            # Citations
            for m in re.finditer(
                r"\\(cite[a-zA-Z]*|parencite|textcite|autocite|footcite|nocite)(?:\[[^\]]*\]){0,2}\{([^}]+)\}",
                line_no_verb,
            ):
                cmd, keys = m.group(1), m.group(2)
                if keys.strip() == "*":
                    continue
                for k in keys.split(","):
                    k = k.strip()
                    if k:
                        self.cites.append((k, rel_name, lineno, cmd))

            # Graphics
            for m in re.finditer(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}", line_no_verb):
                self.graphics_refs.append((m.group(1).strip(), rel_name, lineno))

            # Environments (\begin / \end)
            for m in re.finditer(r"\\(begin|end)\{([^}]+)\}", line_no_verb):
                kind, env = m.group(1), m.group(2).strip()
                if kind == "begin":
                    if env == "document":
                        self.has_begin_document = True
                        in_document_body = True
                    env_stack.append((env, lineno))
                    if env in TABLE_ENVS:
                        # Extract column spec
                        idx = m.end()
                        if env in {"tabularx", "tabulary", "tabular*"}:
                            _, idx = extract_balanced_arg(line_no_verb, idx)
                        idx = skip_optional_arg(line_no_verb, idx)
                        col_spec, after_spec = extract_balanced_arg(line_no_verb, idx)
                        declared = parse_column_spec_count(col_spec) if col_spec else None
                        table_stack.append(
                            {
                                "env": env,
                                "start_line": lineno,
                                "declared_cols": declared,
                                "col_spec": col_spec,
                                "rows": [(lineno, line_no_verb[after_spec:])],
                            }
                        )
                else:
                    if env == "document":
                        self.has_end_document = True
                        in_document_body = False
                    if table_stack and table_stack[-1]["env"] == env:
                        tbl = table_stack.pop()
                        # Append portion before \end{env}
                        before_end = line_no_verb[: m.start()]
                        if tbl["rows"] and tbl["rows"][-1][0] == lineno:
                            # Same line start and end
                            tbl["rows"][-1] = (lineno, before_end[before_end.rfind("}") + 1 :] if "}" in before_end else before_end)
                        else:
                            tbl["rows"].append((lineno, before_end))
                        self._check_table(tbl, rel_name)

                    if not env_stack:
                        self.add_issue(
                            "error",
                            "unclosed_environment",
                            rel_name,
                            lineno,
                            f"Unexpected \\end{{{env}}} with no matching \\begin{{{env}}}.",
                            f"Remove the stray \\end{{{env}}} or add the missing \\begin{{{env}}}.",
                        )
                    elif env_stack[-1][0] != env:
                        open_env, open_line = env_stack[-1]
                        self.add_issue(
                            "error",
                            "mismatched_environment",
                            rel_name,
                            lineno,
                            f"Mismatched environment: found \\end{{{env}}} while \\begin{{{open_env}}} (line {open_line}) is still open.",
                            f"Close \\begin{{{open_env}}} with \\end{{{open_env}}} before closing {env}, or fix the environment name.",
                        )
                        # Pop until match if present in stack
                        if any(e == env for e, _ in env_stack):
                            while env_stack and env_stack[-1][0] != env:
                                env_stack.pop()
                            if env_stack:
                                env_stack.pop()
                    else:
                        env_stack.pop()

            # Collect table body lines
            if table_stack and not re.search(rf"\\(begin|end)\{{{re.escape(table_stack[-1]['env'])}\}}", line_no_verb):
                table_stack[-1]["rows"].append((lineno, line_no_verb))

            # Brace balance & math delimiter check
            in_inline_dollar: Optional[int] = None
            i = 0
            n = len(line_no_verb)
            while i < n:
                ch = line_no_verb[i]
                if ch == "\\":
                    if i + 1 < n:
                        nxt = line_no_verb[i + 1]
                        if nxt == "[":
                            if in_display_bracket_math is not None:
                                self.add_issue(
                                    "error",
                                    "math_delimiter",
                                    rel_name,
                                    lineno,
                                    f"Nested \\[ inside unclosed \\[ from line {in_display_bracket_math}.",
                                    "Close the previous display math block with \\] before starting a new one.",
                                )
                            in_display_bracket_math = lineno
                        elif nxt == "]":
                            if in_display_bracket_math is None:
                                self.add_issue(
                                    "error",
                                    "math_delimiter",
                                    rel_name,
                                    lineno,
                                    "Found \\] without matching \\[.",
                                    "Add matching \\[ or remove stray \\].",
                                )
                            else:
                                in_display_bracket_math = None
                        elif nxt == "(":
                            in_inline_paren_math = lineno
                        elif nxt == ")":
                            if in_inline_paren_math is None:
                                self.add_issue(
                                    "error",
                                    "math_delimiter",
                                    rel_name,
                                    lineno,
                                    "Found \\) without matching \\(.",
                                    "Add matching \\( or remove stray \\).",
                                )
                            else:
                                in_inline_paren_math = None
                        i += 2
                        continue
                if ch == "{":
                    brace_stack.append(lineno)
                elif ch == "}":
                    if not brace_stack:
                        self.add_issue(
                            "error",
                            "unclosed_brace",
                            rel_name,
                            lineno,
                            "Extra closing brace '}' with no matching '{'.",
                            "Remove the extra '}' or add the missing opening '{'.",
                        )
                    else:
                        brace_stack.pop()
                elif ch == "$":
                    if i + 1 < n and line_no_verb[i + 1] == "$":
                        if in_double_dollar is None:
                            in_double_dollar = lineno
                        else:
                            in_double_dollar = None
                        i += 2
                        continue
                    else:
                        if in_inline_dollar is None:
                            in_inline_dollar = lineno
                        else:
                            in_inline_dollar = None
                i += 1

            # Check unclosed single-$ on the same line (outside multiline math)
            in_math_env = any(e in MATH_ENVS for e, _ in env_stack)
            if in_inline_dollar is not None and not in_math_env and in_double_dollar is None:
                self.add_issue(
                    "error",
                    "math_delimiter",
                    rel_name,
                    lineno,
                    "Unclosed inline math delimiter '$' on this line.",
                    "Close inline math with '$' or escape literal dollar signs as '\\$'.",
                )

            # Check unescaped special characters in prose text mode
            in_table = bool(table_stack)
            if (
                in_document_body
                and not in_math_env
                and in_display_bracket_math is None
                and in_double_dollar is None
                and in_inline_paren_math is None
            ):
                self._check_unescaped_specials(line_no_verb, rel_name, lineno, in_table)

            # Recurse into \input / \include / \subfile
            for m in re.finditer(r"\\(input|include|subfile)\{([^}]+)\}", line_no_verb):
                target = m.group(2).strip()
                resolved_sub = resolve_tex_path(self.root_dir, target) or resolve_tex_path(
                    resolved.parent, target
                )
                if resolved_sub is None:
                    self.add_issue(
                        "error",
                        "missing_include",
                        rel_name,
                        lineno,
                        f"Referenced subfile '\\{m.group(1)}{{{target}}}' not found.",
                        f"Create or restore '{target}.tex' or correct the path.",
                    )
                else:
                    self._scan_file(resolved_sub)

        # End-of-file unclosed checks
        for env, open_line in reversed(env_stack):
            self.add_issue(
                "error",
                "unclosed_environment",
                rel_name,
                open_line,
                f"Unclosed environment '\\begin{{{env}}}' opened at line {open_line}.",
                f"Add matching '\\end{{{env}}}' before end of file.",
            )

        if brace_stack:
            for open_line in brace_stack[:5]:
                self.add_issue(
                    "error",
                    "unclosed_brace",
                    rel_name,
                    open_line,
                    f"Unclosed opening brace '{{' from line {open_line}.",
                    "Close the brace group with '}'.",
                )

        if in_display_bracket_math is not None:
            self.add_issue(
                "error",
                "math_delimiter",
                rel_name,
                in_display_bracket_math,
                f"Unclosed display math '\\[' opened at line {in_display_bracket_math}.",
                "Add matching '\\]'.",
            )
        if in_double_dollar is not None:
            self.add_issue(
                "error",
                "math_delimiter",
                rel_name,
                in_double_dollar,
                f"Unclosed '$$' display math opened at line {in_double_dollar}.",
                "Close with '$$' or prefer '\\[...\\]' / 'equation' environment.",
            )

    def _check_unescaped_specials(
        self, line: str, rel_name: str, lineno: int, in_table: bool
    ) -> None:
        """Detect unescaped _, #, & in prose outside math and command arguments."""
        # Mask out inline math $...$, \(...\), and safe commands whose args contain _ or & or #
        masked = re.sub(r"\$(?:\\.|[^$])+\$", " ", line)
        masked = re.sub(r"\\\((?:\\.|[^)])+\\\)", " ", masked)
        masked = re.sub(
            r"\\(?:label|ref|eqref|pageref|autoref|cref|Cref|cite[a-zA-Z]*|parencite|textcite|"
            r"url|href|path|includegraphics|input|include|subfile|bibliography|addbibresource|"
            r"texttt|lstinline|hypertarget|hyperlink|newcommand|renewcommand|def|definecolor)"
            r"(?:\[[^\]]*\])?\{[^}]*\}",
            " ",
            masked,
        )
        # Skip macro parameter lines (#1, #2)
        if re.search(r"\\(?:new|renew|provide)(?:command|environment)|\\def\\|\\Declare", line):
            return

        # Unescaped underscore in prose
        for m in re.finditer(r"(?<!\\)_", masked):
            self.add_issue(
                "warning",
                "unescaped_special_char",
                rel_name,
                lineno,
                "Unescaped underscore '_' in text mode.",
                "Escape as '\\_' in text mode or wrap the expression in math mode '$...$'.",
            )
            break

        # Unescaped hash in prose
        for m in re.finditer(r"(?<!\\)#", masked):
            self.add_issue(
                "warning",
                "unescaped_special_char",
                rel_name,
                lineno,
                "Unescaped '#' in text mode.",
                "Escape as '\\#' in text mode.",
            )
            break

        # Unescaped ampersand outside tables/alignment environments
        if not in_table:
            for m in re.finditer(r"(?<!\\)&", masked):
                self.add_issue(
                    "error",
                    "unescaped_special_char",
                    rel_name,
                    lineno,
                    "Unescaped '&' outside a table or alignment environment.",
                    "Escape literal ampersands as '\\&'.",
                )
                break

    def _check_table(self, tbl: Dict[str, Any], rel_name: str) -> None:
        declared = tbl["declared_cols"]
        if declared is None:
            return

        # Reconstruct logical rows split by \\ (ignoring \\[...])
        logical_rows: List[Tuple[int, str]] = []
        cur_line = tbl["start_line"]
        cur_buf: List[str] = []
        rule_prefix_re = re.compile(
            r"^(?:\\(?:hline|toprule|midrule|bottomrule|cline\{[^}]*\}|"
            r"cmidrule(?:\([^)]*\))?\{[^}]*\}|addlinespace(?:\[[^\]]*\])?)|\s)*$"
        )
        for lineno, text in tbl["rows"]:
            parts = re.split(r"\\\\(?:\s*\[[^\]]*\])?", text)
            for idx, part in enumerate(parts):
                stripped_part = part.strip()
                if stripped_part and not rule_prefix_re.match(stripped_part):
                    if not cur_buf or all(rule_prefix_re.match(x.strip()) for x in cur_buf):
                        cur_line = lineno
                cur_buf.append(part)
                if idx < len(parts) - 1:
                    row_str = " ".join(cur_buf).strip()
                    if row_str:
                        logical_rows.append((cur_line, row_str))
                    cur_buf = []
                    cur_line = lineno
        if cur_buf:
            tail = " ".join(cur_buf).strip()
            if tail:
                logical_rows.append((cur_line, tail))

        rule_only_re = re.compile(
            r"^(?:\\(?:hline|toprule|midrule|bottomrule|endfirsthead|endhead|endfoot|endlastfoot|"
            r"cline\{[^}]*\}|cmidrule(?:\([^)]*\))?\{[^}]*\}|addlinespace(?:\[[^\]]*\])?|"
            r"rowcolor\{[^}]*\}|caption(?:\[[^\]]*\])?\{[^}]*\}|label\{[^}]*\})|\s)*$"
        )

        for rline, row in logical_rows:
            if rule_only_re.match(row):
                continue
            # Remove leading rule commands before cell content
            cleaned_row = re.sub(
                r"\\(?:hline|toprule|midrule|bottomrule|cline\{[^}]*\}|"
                r"cmidrule(?:\([^)]*\))?\{[^}]*\}|addlinespace(?:\[[^\]]*\])?)\s*",
                "",
                row,
            ).strip()
            if not cleaned_row:
                continue

            # Count unescaped & at brace depth 0
            amp_count = 0
            depth = 0
            i = 0
            n = len(cleaned_row)
            while i < n:
                ch = cleaned_row[i]
                if ch == "\\" and i + 1 < n:
                    i += 2
                    continue
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth = max(0, depth - 1)
                elif ch == "&" and depth == 0:
                    amp_count += 1
                i += 1

            # Account for \multicolumn{span}{align}{content}
            extra_span = 0
            for m in re.finditer(r"\\multicolumn\{(\d+)\}", cleaned_row):
                span = int(m.group(1))
                if span > 1:
                    extra_span += span - 1

            effective_cols = amp_count + 1 + extra_span
            if effective_cols > declared:
                self.add_issue(
                    "error",
                    "table_column_mismatch",
                    rel_name,
                    rline,
                    f"Table row in '{tbl['env']}' has {effective_cols} columns ({amp_count} '&' separators), exceeding declared {declared} columns ('{tbl['col_spec']}').",
                    "Remove extra '&' separators, add column specifiers, or adjust \\multicolumn span.",
                )
            elif effective_cols < declared and amp_count > 0:
                self.add_issue(
                    "warning",
                    "table_column_mismatch",
                    rel_name,
                    rline,
                    f"Table row in '{tbl['env']}' has {effective_cols} columns, fewer than declared {declared} columns ('{tbl['col_spec']}').",
                    "Verify whether trailing empty cells are intentional or a '&' separator is missing.",
                )

    def _check_document_skeleton(self) -> None:
        main_rel = self.rel(self.main_file)
        if not self.has_documentclass:
            self.add_issue(
                "error",
                "document_structure",
                main_rel,
                1,
                "Missing \\documentclass declaration.",
                "Add \\documentclass{...} at the top of the main .tex file.",
            )
        if not self.has_begin_document or not self.has_end_document:
            self.add_issue(
                "error",
                "document_structure",
                main_rel,
                1,
                "Missing \\begin{document} or \\end{document}.",
                "Ensure the document body is wrapped in \\begin{document} ... \\end{document}.",
            )

    def _check_preamble_and_packages(self) -> None:
        pkg_names = [p[0] for p in self.packages]
        pkg_map = {p[0]: p for p in self.packages}
        cls_names = [c[0] for c in self.doc_classes]

        # 1. hyperref load order
        if "hyperref" in pkg_map:
            h_idx = pkg_names.index("hyperref")
            late_pkgs = [
                p for p in self.packages[h_idx + 1 :]
                if p[0] not in PACKAGES_ALLOWED_AFTER_HYPERREF
            ]
            if late_pkgs:
                names = ", ".join(sorted({p[0] for p in late_pkgs}))
                _, _, f, ln = pkg_map["hyperref"]
                self.add_issue(
                    "warning",
                    "package_order",
                    f,
                    ln,
                    f"'hyperref' is loaded before packages ({names}) that typically should precede it.",
                    "Move \\usepackage{hyperref} to the end of the preamble (before cleveref/bookmark only).",
                )

        # 2. Engine / CJK package matching
        needs_unicode_engine = (
            any(p in pkg_map for p in ("xeCJK", "fontspec", "ctex"))
            or any(c.startswith("ctex") for c in cls_names)
        )
        if needs_unicode_engine and "inputenc" in pkg_map:
            _, _, f, ln = pkg_map["inputenc"]
            self.add_issue(
                "warning",
                "package_conflict",
                f,
                ln,
                "'inputenc' is unnecessary and may conflict with XeLaTeX/LuaLaTeX (fontspec/xeCJK/ctex).",
                "Remove \\usepackage[utf8]{inputenc} when compiling with xelatex or lualatex.",
            )
        if self.has_cjk and not needs_unicode_engine and "CJKutf8" not in pkg_map:
            self.add_issue(
                "warning",
                "cjk_support",
                self.rel(self.main_file),
                1,
                "CJK characters detected in source, but neither ctex/xeCJK/fontspec nor CJKutf8 is loaded.",
                "Add \\usepackage{ctex} (or \\usepackage{xeCJK}) and compile with xelatex/lualatex.",
            )

        # 3. Known incompatible package pairs
        conflict_pairs = [
            ("subfigure", "subfig", "Use 'subcaption' alone instead of mixing deprecated 'subfigure' and 'subfig'."),
            ("subfigure", "subcaption", "Remove deprecated 'subfigure' and keep 'subcaption'."),
            ("subfig", "subcaption", "Do not load both 'subfig' and 'subcaption'; prefer 'subcaption'."),
            ("cite", "natbib", "Do not load both 'cite' and 'natbib'; use one citation package."),
            ("cite", "biblatex", "Do not load 'cite' together with 'biblatex'."),
            ("natbib", "biblatex", "Do not load 'natbib' together with 'biblatex' (use biblatex's natbib=true option if needed)."),
            ("algorithm2e", "algorithmic", "Avoid mixing 'algorithm2e' with 'algorithmic'."),
            ("algorithm2e", "algpseudocode", "Avoid mixing 'algorithm2e' with 'algpseudocode'."),
        ]
        for p1, p2, fix in conflict_pairs:
            if p1 in pkg_map and p2 in pkg_map:
                _, _, f, ln = pkg_map[p2]
                self.add_issue(
                    "error",
                    "package_conflict",
                    f,
                    ln,
                    f"Conflicting packages loaded together: '{p1}' and '{p2}'.",
                    fix,
                )

        # 4. ulem without normalem
        if "ulem" in pkg_map and "normalem" not in pkg_map["ulem"][1]:
            _, _, f, ln = pkg_map["ulem"]
            self.add_issue(
                "info",
                "package_option",
                f,
                ln,
                "'ulem' loaded without [normalem] overrides \\emph to underline (breaking bibliography italics).",
                "Load as \\usepackage[normalem]{ulem}.",
            )

    def _check_references_and_citations(self) -> None:
        # Duplicate labels
        for lbl, locs in self.labels.items():
            if len(locs) > 1:
                loc_str = ", ".join(f"{f}:{ln}" for f, ln in locs)
                self.add_issue(
                    "warning",
                    "duplicate_label",
                    locs[1][0],
                    locs[1][1],
                    f"Duplicate \\label{{{lbl}}} defined at {loc_str}.",
                    "Ensure every \\label key is unique across the project.",
                )

        # Undefined \ref
        for key, f, ln, cmd in self.refs:
            if key not in self.labels:
                self.add_issue(
                    "error",
                    "undefined_reference",
                    f,
                    ln,
                    f"Undefined cross-reference '\\{cmd}{{{key}}}' (no matching \\label{{{key}}}).",
                    f"Add \\label{{{key}}} to the target section/equation/figure/table or fix the typo.",
                )

        # Parse .bib files
        bib_keys: Set[str] = set()
        found_any_bib = False
        candidate_bib_paths: List[Path] = []
        for raw_name, f, ln in self.bib_files:
            p = self.root_dir / raw_name
            if not p.is_file() and not raw_name.endswith(".bib"):
                p = self.root_dir / f"{raw_name}.bib"
            if p.is_file():
                candidate_bib_paths.append(p)
                found_any_bib = True
            else:
                self.add_issue(
                    "error",
                    "missing_bib_file",
                    f,
                    ln,
                    f"Referenced bibliography file '{raw_name}' not found.",
                    f"Ensure '{raw_name}' exists in the project directory or fix the path.",
                )

        # Also check inline \bibitem keys
        for rel_f in self.files_scanned:
            try:
                txt = (self.root_dir / rel_f).read_text(encoding="utf-8", errors="replace")
                for m in re.finditer(r"\\bibitem(?:\[[^\]]*\])?\{([^}]+)\}", txt):
                    bib_keys.add(m.group(1).strip())
                    found_any_bib = True
            except Exception:
                pass

        for bp in candidate_bib_paths:
            try:
                btxt = bp.read_text(encoding="utf-8", errors="replace")
                for m in re.finditer(r"@\s*[a-zA-Z]+\s*\{\s*([^,\s]+)\s*,", btxt):
                    entry_type = m.group(0).split("{")[0].strip().lower()
                    if entry_type not in {"@comment", "@preamble", "@string"}:
                        bib_keys.add(m.group(1).strip())
            except Exception:
                pass

        for key, f, ln, cmd in self.cites:
            if found_any_bib and key not in bib_keys:
                self.add_issue(
                    "error",
                    "undefined_citation",
                    f,
                    ln,
                    f"Undefined citation '\\{cmd}{{{key}}}' not found in referenced .bib/\\bibitem entries.",
                    f"Add entry '{key}' to the .bib file (from verified source materials only) or fix the citation key.",
                )
            elif not found_any_bib:
                self.add_issue(
                    "warning",
                    "missing_bibliography",
                    f,
                    ln,
                    f"Citation '\\{cmd}{{{key}}}' found, but no \\bibliography / \\addbibresource / \\bibitem was detected.",
                    "Add a .bib file and \\bibliography{...} (or \\addbibresource{...}) command.",
                )

    def _check_external_assets(self) -> None:
        # Images
        for img, f, ln in self.graphics_refs:
            found = False
            for gp in self.graphics_paths:
                base = (self.root_dir / gp / img) if gp else (self.root_dir / img)
                if base.is_file():
                    found = True
                    break
                if not base.suffix:
                    for ext in IMAGE_EXTS:
                        if base.with_suffix(ext).is_file():
                            found = True
                            break
                if found:
                    break
            if not found:
                self.add_issue(
                    "error",
                    "missing_image",
                    f,
                    ln,
                    f"Image file '{img}' referenced by \\includegraphics not found.",
                    "Verify the image filename/path and \\graphicspath setting, or provide the missing asset.",
                )

        # Document classes
        std_classes = {
            "article", "report", "book", "letter", "slides", "proc",
            "minimal", "beamer", "standalone", "memoir", "scrartcl",
            "scrreprt", "scrbook", "ctexart", "ctexrep", "ctexbook",
            "IEEEtran", "revtex4-2", "elsarticle", "acmart", "llncs",
        }
        for cls, f, ln in self.doc_classes:
            cls_file = f"{cls}.cls"
            if (self.root_dir / cls_file).is_file():
                continue
            kpse = kpsewhich_exists(cls_file)
            if kpse is False:
                self.add_issue(
                    "error",
                    "missing_template_class",
                    f,
                    ln,
                    f"Document class '{cls_file}' not found locally or in TeX distribution.",
                    f"Place '{cls_file}' in the project directory or install the required template package.",
                )
            elif kpse is None and cls not in std_classes:
                self.add_issue(
                    "warning",
                    "unverified_template_class",
                    f,
                    ln,
                    f"Custom class '{cls_file}' not found locally (kpsewhich unavailable to check system install).",
                    f"Verify '{cls_file}' is installed in the target TeX environment.",
                )

        # Bibliography styles
        for bst, f, ln in self.bst_styles:
            bst_file = f"{bst}.bst" if not bst.endswith(".bst") else bst
            if (self.root_dir / bst_file).is_file():
                continue
            kpse = kpsewhich_exists(bst_file)
            if kpse is False:
                self.add_issue(
                    "error",
                    "missing_bst_style",
                    f,
                    ln,
                    f"Bibliography style '{bst_file}' not found locally or in TeX distribution.",
                    f"Place '{bst_file}' in the project directory or switch to an available style (e.g., plain, unsrt, IEEEtran).",
                )

    def _recommend_engine(self) -> str:
        pkg_names = {p[0] for p in self.packages}
        cls_names = {c[0] for c in self.doc_classes}
        if "luacode" in pkg_names or "luatexbase" in pkg_names:
            return "lualatex"
        if (
            self.has_cjk
            or any(p in pkg_names for p in ("xeCJK", "fontspec", "ctex", "polyglossia"))
            or any(c.startswith("ctex") for c in cls_names)
        ):
            return "xelatex"
        return "pdflatex"

    def _build_report(self) -> Dict[str, Any]:
        errors = [i for i in self.issues if i["severity"] == "error"]
        warnings = [i for i in self.issues if i["severity"] == "warning"]
        infos = [i for i in self.issues if i["severity"] == "info"]
        return {
            "main_file": str(self.main_file),
            "files_scanned": self.files_scanned,
            "has_cjk": self.has_cjk,
            "recommended_engine": self._recommend_engine(),
            "summary": {
                "total_issues": len(self.issues),
                "errors": len(errors),
                "warnings": len(warnings),
                "info": len(infos),
                "passed": len(errors) == 0,
            },
            "issues": self.issues,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="Pre-compile static linter for LaTeX projects.")
    parser.add_argument("--main", required=True, help="Path to main .tex file")
    parser.add_argument("--out", help="Path to write JSON lint report (default: stdout)")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Return non-zero exit code if warnings exist as well as errors",
    )
    args = parser.parse_args()

    linter = LatexLinter(Path(args.main))
    report = linter.scan()
    serialized = json.dumps(report, ensure_ascii=False, indent=2)

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(serialized + "\n", encoding="utf-8")
    else:
        print(serialized)

    if report["summary"]["errors"] > 0:
        return 1
    if args.strict and report["summary"]["warnings"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
