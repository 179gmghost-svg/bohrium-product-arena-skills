# LaTeX 排错、排版最佳实践与 Harbor 契约参考手册

## 1. 常见编译错误根因分类与级联识别

在排错时务必先修**根因错误（Root Cause）**，不要被紧随其后的**级联次生错误（Cascading Error）**误导。

| error_category | 典型日志特征 | 常见级联次生表现 | 标准修复动作 |
|---|---|---|---|
| `template_class_missing` | `File 'xxx.cls' not found.` | 后续大量 `Undefined control sequence` 与 `Emergency stop` | 检查模板目录是否遗漏 `.cls`；若缺失且环境未安装，不得伪造，诚实记录于 `uncertainty` 或在允许时迁移至标准类。 |
| `missing_package` | `File 'xxx.sty' not found.` | 依赖该宏包的命令/环境报 `Undefined control sequence` | 检查宏包拼写；优先替换为 TeX Live 标准等价宏包（如 `subcaption` 替代 `subfigure`）。 |
| `unclosed_group_or_env` | `Runaway argument?` / `File ended while scanning` / `\begin{X} ended by \end{Y}` | 文末报 `\begin{document} ended by...` 或 `Emergency stop` | 使用 `lint_latex.py` 定位最早未闭合的 `{` 或 `\begin{...}` 行号并补全闭合。 |
| `math_mode` | `Missing $ inserted.` / `Display math should end with $$` | 同行及后 1–3 行连续出现 `Extra }`、`Missing }`、`Undefined control sequence` | 检查正文中是否出现未转义的 `_`、`^` 或在文本模式下调用了 `\alpha`、`\times` 等数学命令；多行公式使用 `align` 而非 `$$`。 |
| `table_alignment` | `Extra alignment tab has been changed to \cr.` / `Misplaced \noalign` | 同行重复报多次 `Extra alignment tab` | 核对列格式声明（如 `{lccc}`）与该行 `&` 个数是否一致；检查正文中的 `&` 是否忘记转义为 `\&`；`\hline`/`\midrule` 之前必须有 `\\`。 |
| `missing_font` | `fontspec Error: The font "..." cannot be found.` / `CJK font ... not found` | 后续字体切换命令连锁失败 | 运行 `fc-list :lang=zh` 或 `fc-list` 查询真实可用字体，替换为系统已安装字体（如 Noto Serif CJK SC / FandolSong / TeX Gyre）。 |
| `undefined_control_sequence` | `Undefined control sequence.` / `Environment ... undefined` | 若缺少 `amsmath`/`booktabs`，后续公式/表格持续报错 | 核对命令拼写并补全所需宏包（如 `\toprule` 需 `booktabs`，`\text{}`/`\eqref{}` 需 `amsmath`）。 |
| `undefined_ref_or_cite` | `Reference '...' undefined` / `Citation '...' undefined` | 正文显示 `??` 或 `[?]` | 确认 `\label` 或 `.bib` 条目存在（严禁编造文献），执行标准多遍编译 `engine -> bibtex/biber -> engine -> engine`。 |
| `overfull_hbox` | `Overfull \hbox (XX.Xpt too wide)` | 文字/表格/公式越出右页边距 | 改写过长行、使用 `microtype`、长公式改用 `align`/`multline` 折行、宽表改用 `tabularx` 或 `p{...}` 列。 |

---

## 2. 数学公式规范（amsmath / mathtools / siunitx）

- **单行与多行公式**：
  - 单行编号公式用 `equation`，不编号用 `\[ ... \]`（避免过时的 `$$ ... $$`）。
  - 多行对齐公式用 `align`（`&=` 对齐）或 `equation` + `split`（多行共用一个编号）。
  - 分段函数用 `cases` 环境。
- **正斜体与单位规范**：
  - 标量变量用斜体（默认数学模式，如 $T$、$E_a$）；
  - 物理单位、化学元素、数学算符与描述性文字下标必须用正体：`\mathrm{max}`、`\text{eff}`、`siunitx` 的 `\qty{298.15}{\kelvin}`、`\unit{\kilo\joule\per\mole}`。
- **交叉引用一致**：公式标签统一使用 `\label{eq:...}`，正文引用使用 `\eqref{eq:...}`（需 `amsmath`），保证编号与上下文叙述完全对应。

---

## 3. 三线表与浮动体规范（booktabs / tabularx / longtable）

- **标准三线表**：始终使用 `booktabs` 提供的 `\toprule`、`\midrule`、`\bottomrule`，避免竖线 `|` 与双横线 `\hline\hline`。
- **宽表与跨页表**：
  - 宽度超出单栏时，使用 `tabularx`（`\begin{tabularx}{\textwidth}{l X r r}`）或指定 `p{...}` 自动换行，必要时配合 `\small` 或 `\setlength{\tabcolsep}{4pt}`；**禁止用 `\resizebox{\textwidth}{!}{...}` 强行缩放掩盖列宽问题**（会导致字号失真且不可读）。
  - 跨页长表使用 `longtable` 并声明 `\endfirsthead`、`\endhead`、`\endfoot`、`\endlastfoot`。
  - 表格脚注使用 `threeparttable` 的 `tablenotes` 环境。
- **标题位置与浮动约束**：表格 `\caption{...}` 与 `\label{tab:...}` 置于表格**上方**；插图 `\caption{...}` 与 `\label{fig:...}` 置于插图**下方**；浮动位置推荐 `[htbp]` 而非强制 `[H]` 造成大面积留白。

---

## 4. 宏包加载顺序与冲突矩阵

推荐导言区加载顺序：
1. 编码与字体（`pdflatex` 用 `inputenc`/`fontenc`；`xelatex`/`lualatex` 用 `fontspec`/`xeCJK`/`ctex`，**二者勿混用**）
2. 页面版式（`geometry`、`setspace`、`fancyhdr`）
3. 数学与单位（`amsmath`、`amssymb`、`mathtools`、`amsthm`、`siunitx`）
4. 图表与颜色（`graphicx`、`booktabs`、`tabularx`、`longtable`、`multirow`、`subcaption`、`xcolor`）
5. 参考文献（`natbib` 或 `biblatex`，**勿同时加载 `cite` + `natbib` + `biblatex`**）
6. 超链接与智能引用（`hyperref` 置于绝大多数宏包之后；仅 `cleveref`、`bookmark`、`glossaries` 可在其后加载）

---

## 5. 中文与双语字体处理

- **首选方案**：使用 `xelatex`（或 `lualatex`）+ `\usepackage[UTF8]{ctex}`（或 `\documentclass{ctexart}`）。
- **无中文字体/无 xelatex 时的排查与降级**：
  1. 先运行 `fc-list :lang=zh` 查明容器内真实中文字体名称，并通过 `\setCJKmainfont{...}` 显式指定（如 `Noto Serif CJK SC`、`FandolSong`、`AR PL UMing CN`）。
  2. 若 `xelatex` 缺失但 `lualatex` 可用，`compile_and_diagnose.py` 会自动回退到 `lualatex`（兼容 `ctex`/`luatexja`）。
  3. 若容器仅安装了 `pdflatex` 且无 CJK 宏包与字体，**不得伪造中文 PDF 成功状态**，应保留诚实 `status: "partial"` 并在 `uncertainty` 中记录环境缺口与复现所需依赖。

---

## 6. Harbor 运行时契约与 `result.json` 规范

- **输入路径**：`/input/case.json`、`/input/task.md` 及随附原始材料。
- **工作目录**：`/app/work`（放置副本、中间日志、`lint_report.json`、`compile_report.json`、`verification_report.json`）。
- **输出目录**：`/app/output`
  - `/app/output/result.json`（必需）
  - `/app/output/source/`（完整可编辑 `.tex` / `.bib` 及配套源码）
  - `/app/output/<jobname>.pdf`（编译生成的 PDF）
  - `/app/output/previews/page-*.png`（真实渲染的 PNG 页面预览）
  - `/app/output/build_manifest.json`（可复现构建清单与 SHA-256 哈希）
  - `/app/output/changes.diff`（与输入基线的统一 diff 改动记录）

`result.json` 最小推荐结构（同时必须合并 `/input/case.json` 中 `output_contract` 声明的所有字段）：

```json
{
  "case_id": "<from /input/case.json>",
  "status": "completed",
  "summary": "简明总结完成的写作、修复、编译与视觉核验结果。",
  "artifacts": {
    "editable_source_dir": "/app/output/source",
    "main_tex": "/app/output/source/main.tex",
    "compiled_pdf": "/app/output/main.pdf",
    "preview_pngs": ["/app/output/previews/page-1.png"],
    "build_manifest": "/app/output/build_manifest.json",
    "changes_diff": "/app/output/changes.diff"
  },
  "sources": [
    {
      "claim_or_edit": "公式 (1) 活化能参数与表 1 实验数据",
      "source_file": "/input/materials/manuscript_draft.tex",
      "location": "Section 2, lines 45-62"
    }
  ],
  "change_records": [
    {
      "file": "main.tex",
      "line": 28,
      "type": "bugfix",
      "description": "补全未闭合花括号并修正表 1 列数与 & 对齐"
    }
  ],
  "uncertainty": []
}
```
