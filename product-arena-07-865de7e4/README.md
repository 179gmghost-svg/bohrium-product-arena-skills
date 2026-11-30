# LaTeX Authoring & Reproducible Build Skill (`latex-authoring-and-build`)

面向 Bohrium Product Arena 赛题 `product-arena-07-865de7e4`（写作13｜LaTeX 写作与编译）构建的端到端 Agent Skill，聚焦**编译得通、改得对、交得可用、复现得了**四大工程目标。

## 核心能力

- **编译前静态检查 (`scripts/lint_latex.py`)**：递归扫描主 `.tex` 及所有 `\input`/`\include`/`\subfile` 子文件，在调用 TeX 引擎前一次性捕获未闭合花括号/环境/数学定界符、导言区宏包冲突与 `hyperref` 顺序问题、表格列数与 `&` 错位（支持 `*{N}{...}` 与 `\multicolumn`）、正文未转义特殊字符、未定义 `\ref`/`\eqref`/`\cite`、重复 `\label`、缺失图片与 `.cls`/`.bst` 依赖。
- **多遍收敛编译与根因日志解析 (`scripts/compile_and_diagnose.py`)**：
  - 自动探测环境中的 `xelatex`/`lualatex`/`pdflatex`/`latexmk` 与 `biber`/`bibtex`，依据源码是否含 CJK/`fontspec`/`xeCJK`/`ctex`/`luacode` 自动选型并在缺失时优雅降级；
  - 执行标准多遍收敛编译（`engine -> bibtex/biber -> engine -> engine` 并自适应补跑直至交叉引用收敛）；
  - 解析 `.log` 文件，**区分根因错误（`root_causes`）与级联次生错误（`cascading_errors`）**，输出精确文件、行号、错误类别与修复建议，并支持 `--parse-log-only` 离线解析；
  - 编译成功后自动通过 `pdftoppm` / `gs` / `pypdfium2` 渲染 PNG 视觉预览图，生成包含 TeX 版本、宏包版本快照、编译轮次与 SHA-256 哈希的 `build_manifest.json`。
- **交付物与 Harbor 契约核验 (`scripts/verify_latex_deliverable.py`)**：独立核验可编辑 `.tex` 源码、零致命错误、零未定义引用（或诚实标注）、PDF/PNG 产物有效性、`build_manifest.json` 哈希一致性、改动记录与 Harbor `/app/output/result.json` 字段合规性。

## 目录结构

```text
product-arena-07-865de7e4/
├── SKILL.md                                         # Skill 主体与完整执行工作流
├── README.md                                        # 项目说明、依赖、用法与自测方法
├── GITHUB_URL.txt                                   # 提交仓库路径
├── scripts/
│   ├── lint_latex.py                                # 编译前静态检查器（纯 Python 标准库）
│   ├── compile_and_diagnose.py                      # 多遍编译、根因解析、PNG 渲染与清单生成
│   └── verify_latex_deliverable.py                  # 最终交付与 Harbor 契约核验器
├── references/
│   └── latex_troubleshooting_and_templates.md       # 排错手册、公式/三线表规范与契约细则
└── examples/
    └── minimal_example.md                           # 最小示意示例（非正式评测案例）
```

## 环境依赖

- **必需**：Python 3.8+（三个核心脚本均仅依赖 Python 标准库，无强制第三方 pip 依赖）。
- **编译工具（按需自动探测）**：TeX Live（`pdflatex`、`xelatex` 或 `lualatex`）及 `bibtex`/`biber`。
- **视觉预览渲染（三选一自动回退）**：`pdftoppm`（poppler-utils）、`gs`（Ghostscript）或 Python `pypdfium2`。

## 快速使用与本地自测

详见 `examples/minimal_example.md`。可在任意临时目录（如 `/tmp/test_latex`）准备最小 `.tex` + `.bib` 工程后运行：

```bash
python3 scripts/lint_latex.py --main /tmp/test_latex/main.tex --out /tmp/test_latex/lint_report.json
python3 scripts/compile_and_diagnose.py \
  --main /tmp/test_latex/main.tex \
  --out-dir /tmp/test_latex/output \
  --preview-dir /tmp/test_latex/output/previews \
  --report /tmp/test_latex/compile_report.json \
  --manifest /tmp/test_latex/output/build_manifest.json
python3 scripts/verify_latex_deliverable.py \
  --output-dir /tmp/test_latex/output \
  --compile-report /tmp/test_latex/compile_report.json \
  --out /tmp/test_latex/verification_report.json
```

若当前环境未安装 TeX 发行版，可使用离线日志诊断模式验证根因/级联分离功能：

```bash
python3 scripts/compile_and_diagnose.py --parse-log-only /path/to/sample.log
```

## 适用范围与已知限制

- 适用于科研论文、技术报告、实验总结、学位论文片段的 LaTeX 撰写、模板迁移、公式/三线表/引用修复与可复现构建。
- `lint_latex.py` 为轻量级静态解析器，极度复杂的自定义 TeX 宏展开（如深度嵌套 `\def`/`\csname`）需以真实 TeX 编译 `.log` 诊断为准。
- 若运行容器缺少专有期刊 `.cls`、商业字体或 CJK 宏包且无网络安装权限，Skill 会如实报告阻塞原因并输出 `partial`/`failed` 状态，不伪造编译成功。
