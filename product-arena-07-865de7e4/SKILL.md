---
name: latex-authoring-and-build
description: >
  End-to-end LaTeX academic authoring, template migration, static linting,
  multi-pass reproducible compilation, root-cause vs. cascade log diagnosis,
  visual PNG page inspection, and Harbor-compliant deliverable verification.
  Use whenever a task involves drafting, revising, debugging, migrating, or
  compiling LaTeX manuscripts (.tex/.bib/.cls/.sty), fixing math formulas,
  booktabs/longtable tables, cross-references, citations, bilingual CJK fonts,
  or producing verifiable, reproducible PDF + editable TeX deliverables under
  the Harbor runtime contract (/input/case.json, /input/task.md, /app/work,
  /app/output/result.json). Do not use for non-LaTeX office authoring or tasks
  that fabricate missing scientific data.
---

# LaTeX Authoring & Reproducible Build Skill

本 Skill 面向科研与学术场景下的 **LaTeX 写作、改稿、模板迁移、编译排错与可复现构建**，围绕四个核心目标构建工程闭环：
1. **编译得通**：自动识别 TeX 发行版、引擎与参考文献工具，执行标准多遍收敛编译，并区分**根因错误**与**级联次生错误**，精确定位到文件、行号与修复策略。
2. **改得对**：保障数学公式符号与编号、三线表/宽表列宽与对齐、`\ref`/`\cite` 交叉引用、模板必填项及正文事实与原始材料严格一致。
3. **交得可用**：交付结构清晰、可直接继续编辑维护的 `.tex` 源码工程、编译产物 `.pdf`、真实渲染的 `.png` 视觉预览图、改动 diff 与结构化 `result.json`。
4. **复现得了**：生成包含 TeX 版本、引擎、宏包版本快照、编译命令与轮次及全量 SHA-256 哈希的 `build_manifest.json`。

---

## 能力边界与核心原则

- **事实与来源一致**：一切数字、实验数据、公式含义、引用文献与模板约束必须以 `/input/case.json`、`/input/task.md` 及实际提供的原稿/PDF/模板文件为唯一事实依据。严禁凭领域标签补造数据，严禁新增材料外事实，严禁伪造文献条目或软件状态。
- **诚实标注缺口**：当原始材料存在信息缺失、前后冲突、缺失自定义 `.cls`/`.bst`/图片或环境缺少必要宏包/字体时，必须保留诚实的 `status`（`partial` 或 `failed`），并在 `uncertainty` 与正文注释中明确标出人工确认项。
- **预算与渐进保存**：在 Harbor 预算内（64 次模型请求、900 秒超时、单次 16384 tokens）尽早保存可编辑中间产物与 `result.json` 草稿，再迭代优化，避免超时无产出。

---

## 端到端执行工作流

### 第 1 步：读取输入契约与工程盘点
1. 读取 `/input/case.json`（提取 `case_id`、`output_contract` 及输入材料路径）与 `/input/task.md`（提取受众、文体、模板要求、具体改动点与格式约束）。
2. 将输入工程复制到工作目录 `/app/work/project/`，**绝不直接破坏原始 `/input/` 文件**，同时保留一份原始基线副本 `/app/work/baseline/` 用于生成精确改动 diff。
3. 盘点工程目录：确认主 `.tex` 文件（包含 `\documentclass` 与 `\begin{document}`）、`\input`/`\include` 子文件、`.bib` 文献库、`.cls`/`.sty`/`.bst` 模板文件及图片资源。若输入包含 PDF 原稿，使用实际文本提取与页面渲染工具读取内容，不臆测内容。

### 第 2 步：编译前静态检查（Pre-Compile Lint）
在首次编译前运行静态检查器，一次性发现高发结构与宏包问题，避免盲目编译浪费轮次：
```bash
python3 <SKILL_DIR>/scripts/lint_latex.py \
  --main /app/work/project/main.tex \
  --out /app/work/lint_report.json
```
重点处理 `lint_report.json` 中的 `error` 级问题：
- 未闭合花括号 `{}`、未闭合/错配的 `\begin{...}...\end{...}` 环境与数学定界符；
- 导言区宏包冲突与加载顺序（如 `hyperref` 应置于绝大多数宏包之后、仅在 `cleveref`/`bookmark` 之前；`xeCJK`/`ctex`/`fontspec` 需匹配 `xelatex`/`lualatex` 引擎）；
- 表格列声明与每行 `&` 数量不匹配（自动处理 `*{N}{spec}` 与 `\multicolumn`）；
- 正文模式下未转义特殊字符（`_`、`#`、`&` 等）；
- `\ref`/`\eqref`/`\cite` 未定义引用及重复 `\label`；
- 缺失图片文件或本地 `.cls`/`.bst` 模板依赖。

### 第 3 步：学术写作、公式/表格规范化与模板迁移
依据任务要求在 `/app/work/project/` 中完成内容编写、改稿或模板迁移，并遵循 `references/latex_troubleshooting_and_templates.md` 规范：
- **事实与来源追踪**：记录每项关键修改对应的原始材料出处（文件名、章节/页码/行号），写入 `sources` 与 `change_records`。
- **数学公式**：使用 `amsmath`/`mathtools` 的 `align`/`split`/`cases`；物理量与变量用斜体，单位与算符/下标文字用正体（`\mathrm{...}` 或 `siunitx` 的 `\qty`/`\unit`）；保证公式编号与正文 `\eqref{...}` 一致。
- **表格与浮动体**：优先采用 `booktabs` 三线表（`\toprule`/`\midrule`/`\bottomrule`），宽表使用 `tabularx`（`X` 列）或 `longtable` 跨页，禁止用 `\resizebox` 强行压缩导致字体失真；表标题置上、图标题置下。
- **中文与双语排版**：优先检测系统字体（`fc-list :lang=zh`），使用 `ctex` 或 `xeCJK` + `fontspec`，并配合 `xelatex` 或 `lualatex`；若环境无中文字体或缺少 `xelatex`，按参考手册执行降级并诚实记录。
- **模板迁移**：保留原模板必填元数据（作者、单位、摘要、关键词、基金、参考文献样式等），不擅自覆盖模板自带版式参数。

### 第 4 步：多遍收敛编译与根因闭环修复
调用编译与诊断脚本执行标准多遍收敛编译、日志根因解析、PNG 预览渲染与构建清单生成：
```bash
python3 <SKILL_DIR>/scripts/compile_and_diagnose.py \
  --main /app/work/project/main.tex \
  --out-dir /app/output \
  --preview-dir /app/output/previews \
  --report /app/work/compile_report.json \
  --manifest /app/output/build_manifest.json
```
**闭环修复纪律（最多 5 轮）**：
1. 仅针对 `compile_report.json` 中的 **`root_causes`** 进行修复，**忽略标记为 `is_cascade: true` 的级联次生错误**（修复根因后级联错误会自动消失）。
2. 每轮修复后重新运行 `lint_latex.py` 与 `compile_and_diagnose.py`，验证错误归零且交叉引用/参考文献收敛（无 `Rerun` 警告、无 `Undefined reference/citation`）。
3. 若遇到环境硬阻塞（缺失 `.cls`、缺失系统宏包或字体且无权安装）：不要伪造编译成功，尝试最小侵入式兼容方案（如替换等价标准宏包或系统已有字体）；若仍无法解决，停止盲目重试，记录精确错误日志与复现环境缺口，将状态设为 `partial` 或 `failed`。

### 第 5 步：视觉预览检查
检查 `/app/output/previews/page-*.png`（由 `pdftoppm`/`gs`/`pypdfium2` 自动渲染）：
- 核查是否存在文本/表格/公式越界裁切（结合 `overfull_hbox` 警告，阈值 > 10pt 须重点处理）；
- 核查公式编号、三线表对齐、图表标题、中文字符渲染（无豆腐块/乱码）及页码连续性；
- 如发现版式瑕疵，回到第 3–4 步微调源码并重新编译渲染。

### 第 6 步：生成改动记录、组装 Harbor 输出并执行最终核验
1. 生成可复核改动 diff：
   ```bash
   diff -ruN /app/work/baseline /app/work/project > /app/output/changes.diff || true
   ```
2. 将最终可编辑 `.tex` 源码工程（含 `.bib` 及必要配套文件）同步至 `/app/output/source/`，确保编译产物 `.pdf`、`previews/page-*.png`、`build_manifest.json`、`changes.diff` 均位于 `/app/output/`。
3. 编写 `/app/output/result.json`，严格包含：
   - `case_id`（与 `/input/case.json` 一致）
   - 所有原始 `output_contract` 要求的字段
   - `status`（`"completed"` | `"partial"` | `"failed"`）
   - `summary`（本次写作/修复摘要）
   - `artifacts`（可编辑源码路径、PDF 路径、PNG 预览列表、`build_manifest.json`、`changes.diff`）
   - `sources`（逐条事实/数字/引用的原始来源映射）
   - `change_records`（逐条改动的文件、位置、原因与依据）
   - `uncertainty`（材料缺口、冲突、未验证项或环境限制清单；无则为空数组 `[]`）
4. 运行最终交付核验脚本，确认全部检查通过：
   ```bash
   python3 <SKILL_DIR>/scripts/verify_latex_deliverable.py \
     --output-dir /app/output \
     --case-json /input/case.json \
     --compile-report /app/work/compile_report.json \
     --out /app/work/verification_report.json
   ```
   若核验发现任何缺失项（如未定义引用、SHA-256 不一致、缺少 PNG 预览或 `result.json` 缺字段），必须先修复并重跑核验，再结束任务。

---

## 配套资源索引

- `scripts/lint_latex.py`：编译前静态检查器（支持 `\input`/`\include` 递归扫描，输出 `lint_report.json`）。
- `scripts/compile_and_diagnose.py`：环境探测、引擎自动选择、多遍收敛编译、根因/级联日志解析（支持 `--parse-log-only` 离线解析）、PNG 渲染与 `build_manifest.json` 生成。
- `scripts/verify_latex_deliverable.py`：最终交付物与 Harbor `result.json` 合规性核验脚本。
- `references/latex_troubleshooting_and_templates.md`：编译错误根因手册、公式/三线表规范、宏包顺序矩阵、中文字体处理与 Harbor 契约细则。
- `examples/minimal_example.md`：最小可运行示意示例（明确标注为非正式评测案例）。
