# Structured Literature Notes (`structured-literature-notes`)

> Bohrium Product Arena 赛题 `product-arena-06-6d8cf72b`（阅读10｜文献总结与结构化笔记）参赛 Skill。

## 1. 设计目标与核心改进

基础 Agent 在科研论文阅读中常出现四类失败：套用通用三段式模板丢失原文论证骨架、遗漏结论成立的前提条件、给出笼统出处甚至伪造引用、同一概念因中英文或缩写不同产生重复/冲突条目。

本 Skill 通过**“原生结构解析 → 字段化抽取 → 确定性核验与自我修复 → 可复用渲染”**四步闭环，针对性解决：
1. **对得上（章节对齐）**：`parse_paper_structure.py` 提取论文真实 H1/H2 标题层级与顺序，`verify_notes.py` 强制检验章节召回率与顺序一致性。
2. **留得住（字段与前提条件）**：统一 7 字段论文卡片（研究问题、数据/材料、方法与前提条件、主要发现、结论、局限性、未报告项），硬性校验 `preconditions` 字段，避免脱离条件谈结论。
3. **找得回（精确锚点与逐字短引）**：每条关键笔记与知识点绑定 `page + section_id + paragraph_id + verbatim_quote`，由 `verify_notes.py` 进行精确+模糊子串校验，自动区分**页码/段落错位**与**幻觉短引**。
4. **用得上（可检索与可复用）**：对知识点执行术语/缩写去重与冲突检查，并渲染为带 YAML frontmatter 的 Markdown 论文卡片（兼容 Obsidian / Notion / Git）与标准 JSON。

---

## 2. 目录结构

```text
product-arena-06-6d8cf72b/
├── SKILL.md                                   # Agent 触发规则与 Harbor 执行编排
├── README.md                                  # 使用说明、依赖、自测命令与局限说明
├── GITHUB_URL.txt                             # GitHub 公开作品链接
├── scripts/
│   ├── parse_paper_structure.py               # PDF/MD/JSON/TXT 原生章节与段落索引解析
│   ├── verify_notes.py                        # 5 项确定性核验脚本（零 LLM 依赖）
│   └── render_notes.py                        # 结构化 JSON -> Markdown 论文卡片渲染
├── references/
│   └── field_dictionary_and_anchors.md        # 字段字典、锚点约定、人工确认边界与异常处理
└── examples/
    └── minimal_example.md                     # 示意示例（非正式评测案例）
```

---

## 3. 环境与依赖

- **必需**：Python 3.9+（仅使用标准库即可运行 `verify_notes.py`、`render_notes.py` 及 Markdown/JSON/TXT 解析）。
- **PDF 解析（按优先级自动降级，安装任意一个即可）**：
  - `PyMuPDF` (`pip install pymupdf`) —— 首选，支持双栏布局块排序
  - `pdfplumber` (`pip install pdfplumber`) —— 支持双栏裁剪提取
  - `pypdf` (`pip install pypdf`) —— 轻量纯 Python 提取
  - 系统工具 `pdftotext`（`poppler-utils`）
- **扫描件 OCR（可选）**：系统安装 `pdftoppm`（`poppler-utils`）与 `tesseract`。

---

## 4. 快速使用

### Harbor 容器内自动执行
平台将本目录安装至 `/skills/weekly-skill`，Agent 读取 `/input/case.json` 与 `/input/task.md` 后按 `SKILL.md` 自动执行解析、抽取、核验修复与渲染，最终产物写入 `/app/output/result.json`、`/app/output/paper_card.json` 与 `/app/output/structured_notes.md`。

### 本地命令行分步运行与自测

```bash
# 1. 解析论文结构与段落索引
python3 scripts/parse_paper_structure.py \
  --input /path/to/paper.pdf \
  --out-dir /tmp/work_notes

# 2. 确定性核验（检查章节对齐、7字段与前提条件、锚点短引、术语一致、Harbor契约）
python3 scripts/verify_notes.py \
  --outline /tmp/work_notes/paper_outline.json \
  --paragraphs /tmp/work_notes/paragraphs.json \
  --notes /tmp/work_notes/notes_draft.json \
  --result-json /tmp/out_notes/result.json \
  --case-json /path/to/case.json \
  --report /tmp/work_notes/verification_report.json

# 3. 渲染可复用 Markdown 论文卡片
python3 scripts/render_notes.py \
  --notes /tmp/work_notes/notes_draft.json \
  --report /tmp/work_notes/verification_report.json \
  --out /tmp/out_notes/structured_notes.md
```

---

## 5. 已知局限与边界

1. **纯图像数据**：对于正文未给出精确数值、仅以折线图/柱状图呈现的数据，脚本不会伪造读数，而是引导 Agent 将其写入 `unreported_or_uncertain` 与 `human_review_items` 供人工复核。
2. **复杂数学公式**：PDF 文本层若存在 `(cid:...)` 字体映射缺失，解析器会记录受影响页码并提示人工校验，不替代专用 LaTeX OCR 模型。
3. **无编号自由排版文档**：若论文既无 Markdown 标题、也无数字/罗马数字/中文编号或标准学术标题词，可能仅生成基础分段索引，需人工确认章节边界。
