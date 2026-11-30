# Intro & Related Work Writer (`intro-and-related-work-writer`)

面向 **Bohrium Product Arena `product-arena-04-4b82ad21`（写作08｜引言与相关工作写作）** 的高可核验学术写作 Agent Skill。

本 Skill 采用 **“证据先行、写作与核对分离、确定性脚本审计”** 的工程化工作流，解决通用大模型在撰写论文引言与相关工作时常见的五大顽疾：空转套话开篇、按时间顺序逐篇摘要拼接、无文献依据的悬浮研究空白、脱离本文实验证据的夸大贡献，以及幻觉引用。

---

## 核心特性

1. **证据矩阵先行（`build_evidence_matrix.py`）**：自动解析 BibTeX / JSON / JSONL / CSV / Markdown / TXT / PDF 文献与本文方法/实验底稿，构建封闭文献白名单与本文可验证证据清单（图表、指标、章节、方法模块）。
2. **多维路线分组与空白推导链**：强制按问题设定、方法路线、数据与评价方式等维度分组比较；要求每条研究空白必须由 `>=1` 篇已引文献的具体局限或冲突推出，并与本文方法对应。
3. **贡献-证据强绑定**：每条贡献必须绑定本文真实存在的图表、实验数字或章节，并明确适用边界，杜绝越界夸大。
4. **确定性质量审计（`audit_intro_related_work.py`）**：零外部依赖的 Python 审计脚本，自动检查四大核心板块完整性、中英文空转套话、零幻觉引用、关键文献覆盖率、大段无引用综述、时间流水账、空白推导链、贡献越界与 Harbor `result.json` 契约。
5. **一键交付论文稿件与复核附录（`render_manuscript_package.py`）**：输出可直接进入论文的 `manuscript.md`、`manuscript.tex`、独立可核验的 `verification_appendix.md` 及合规 `/app/output/result.json`。

---

## 目录结构

```text
product-arena-04-4b82ad21/
├── SKILL.md                                 # Agent Skill 核心工作流与触发定义
├── README.md                                # 使用说明、依赖与自测指南
├── GITHUB_URL.txt                           # 源码仓库地址
├── scripts/
│   ├── build_evidence_matrix.py             # 文献与本文证据点抽取脚本
│   ├── audit_intro_related_work.py          # 确定性写作质量与可核验性审计脚本
│   └── render_manuscript_package.py         # 论文稿件、核查附录与 result.json 渲染脚本
├── references/
│   └── writing_framework_and_rubric.md      # 四要素骨架、分组模板、失败模式与异常处理手册
└── examples/
    └── minimal_example.md                   # 最小调用示意示例（非正式评测案例）
```

---

## 运行依赖与环境要求

- **Python 版本**：Python 3.8+（仅使用 Python 标准库，**零第三方 pip 依赖**）。
- **可选系统工具**：若输入包含 PDF 文件，脚本会自动尝试调用环境预装的 `pdftotext` 提取文本；若不可用则诚实提示并记录在 `intake_diagnostics` 中。
- **支持语言**：中文（`zh`）、英文（`en`）及双语学术材料。
- **支持引用格式**：数字方括号（`[1]`）、作者-年份（`(Author et al., 2023)`）、LaTeX（`\cite{key}`）以及草稿期统一键（`[@key]`）。
- **适用学科**：自然科学、工程技术、计算机与人工智能、材料化学、生物医学与社科实证论文。

---

## 快速自测命令

在任意临时目录（例如 `/tmp/skill_selftest`）中，可按以下三步验证脚本链路：

```bash
# 1. 查看各脚本参数帮助
python3 scripts/build_evidence_matrix.py --help
python3 scripts/audit_intro_related_work.py --help
python3 scripts/render_manuscript_package.py --help

# 2. 对输入材料构建证据矩阵模板与本文证据清单
python3 scripts/build_evidence_matrix.py \
  --case-json /path/to/case.json \
  --literature /path/to/refs.bib \
  --paper-draft /path/to/draft.md \
  --output-dir /tmp/skill_selftest/work

# 3. 运行确定性审计（带 --strict 时出现阻塞错误返回非零退出码）
python3 scripts/audit_intro_related_work.py \
  --manuscript /tmp/skill_selftest/work/draft_manuscript.md \
  --evidence-matrix /tmp/skill_selftest/work/evidence_matrix.json \
  --claims-inventory /tmp/skill_selftest/work/paper_claims_inventory.json \
  --case-json /path/to/case.json \
  --output /tmp/skill_selftest/work/audit_report.json \
  --strict

# 4. 渲染最终论文稿件、复核附录与 Harbor result.json
python3 scripts/render_manuscript_package.py \
  --manuscript /tmp/skill_selftest/work/draft_manuscript.md \
  --evidence-matrix /tmp/skill_selftest/work/evidence_matrix.json \
  --claims-inventory /tmp/skill_selftest/work/paper_claims_inventory.json \
  --audit-report /tmp/skill_selftest/work/audit_report.json \
  --case-json /path/to/case.json \
  --output-dir /tmp/skill_selftest/output \
  --citation-style bracket \
  --language zh
```

---

## 已知限制与维护说明

- **不执行联网文献检索**：本 Skill 严格以输入提供的真实文献池与底稿为事实边界，避免联网引入不可控或未经核验的引用；若文献覆盖不足，将在 `uncertainty` 与 `human_review_items` 中明确提示补充方向。
- **语义保真仍需 Agent 审慎阅读**：确定性脚本可高效拦截套话、幻觉引用、格式缺漏、未绑定的空白与越界数字，但对深层学术转述是否忠实于原文实验细节，仍依赖 Agent 在 Step 2–5 逐篇细读原文与人工复核附录。
- **扫描版 PDF**：若输入 PDF 为无文本层的扫描件且运行环境未配置 OCR，需先经 OCR 转为文本后再运行 `build_evidence_matrix.py`。
