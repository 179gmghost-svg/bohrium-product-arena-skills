# 最小调用示意示例（非正式评测案例）

> **声明**：本文件仅为说明接口与完整调用流程的**最小示意示例（非正式评测案例）**，不包含也不冒充任何正式评测案例、白板或基准测试分数。

---

## 1. 示意输入工程（最小 `.tex` + `.bib`）

假设在 `/app/work/project/` 下有最小工程 `main.tex` 与 `refs.bib`：

**`main.tex`**
```latex
\documentclass[11pt]{article}
\usepackage[margin=2.5cm]{geometry}
\usepackage{amsmath,booktabs}
\usepackage{hyperref}

\title{Catalytic Kinetics Summary}
\author{Research Team}
\date{2026}

\begin{document}
\maketitle

\section{Model}
The Arrhenius rate constant is given in Eq.~\eqref{eq:arrhenius} \cite{arrhenius1889}:
\begin{equation}
  k(T) = A \exp\left(-\frac{E_{\mathrm{a}}}{R T}\right),
  \label{eq:arrhenius}
\end{equation}
where $E_{\mathrm{a}}$ is in $\mathrm{kJ\,mol^{-1}}$.

\begin{table}[htbp]
  \centering
  \caption{Representative kinetic parameters.}
  \label{tab:params}
  \begin{tabular}{lcc}
    \toprule
    Sample & $E_{\mathrm{a}}$ ($\mathrm{kJ\,mol^{-1}}$) & $R^2$ \\
    \midrule
    Cat-A & 42.5 & 0.998 \\
    Cat-B & 38.1 & 0.996 \\
    \bottomrule
  \end{tabular}
\end{table}

As summarized in Table~\ref{tab:params}, Cat-B exhibits a lower activation barrier.

\bibliographystyle{plain}
\bibliography{refs}
\end{document}
```

**`refs.bib`**
```bibtex
@article{arrhenius1889,
  author  = {Arrhenius, Svante},
  title   = {{\"U}ber die Reaktionsgeschwindigkeit bei der Inversion von Rohrzucker durch S{\"a}uren},
  journal = {Zeitschrift f{\"u}r Physikalische Chemie},
  year    = {1889},
  volume  = {4},
  pages   = {226--248}
}
```

---

## 2. 标准调用命令

```bash
# 1) 编译前静态检查
python3 scripts/lint_latex.py \
  --main /app/work/project/main.tex \
  --out /app/work/lint_report.json

# 2) 多遍收敛编译、根因诊断、PNG 预览与可复现清单生成
python3 scripts/compile_and_diagnose.py \
  --main /app/work/project/main.tex \
  --out-dir /app/output \
  --preview-dir /app/output/previews \
  --report /app/work/compile_report.json \
  --manifest /app/output/build_manifest.json

# 3) 最终交付物与 Harbor result.json 合规核验
python3 scripts/verify_latex_deliverable.py \
  --output-dir /app/output \
  --case-json /input/case.json \
  --compile-report /app/work/compile_report.json \
  --out /app/work/verification_report.json
```

---

## 3. 示意输出（非正式评测结果）

**`lint_report.json`（示意片段）**
```json
{
  "main_file": "/app/work/project/main.tex",
  "files_scanned": ["main.tex"],
  "has_cjk": false,
  "recommended_engine": "pdflatex",
  "summary": {
    "total_issues": 0,
    "errors": 0,
    "warnings": 0,
    "info": 0,
    "passed": true
  },
  "issues": []
}
```

**`compile_report.json`（示意片段）**
```json
{
  "mode": "compile_and_diagnose",
  "selected_engine": "pdflatex",
  "bib_tool": "bibtex",
  "compile_succeeded": true,
  "converged": true,
  "preview_pngs": ["/app/output/previews/page-1.png"],
  "renderer_used": "pdftoppm",
  "diagnosis": {
    "total_errors": 0,
    "root_cause_count": 0,
    "cascading_error_count": 0,
    "warning_count": 0,
    "needs_rerun": false
  }
}
```

**`verification_report.json`（示意片段）**
```json
{
  "passed": true,
  "summary": {
    "total_checks": 11,
    "passed_checks": 11,
    "failed_errors": 0,
    "failed_warnings": 0
  }
}
```
