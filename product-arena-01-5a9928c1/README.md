# `literature-translation-verified` — 可核验科研文献翻译 Agent Skill

面向 **Bohrium Product Arena（阅读03｜文献翻译 / `product-arena-01-5a9928c1`）** 与真实科研阅读场景打造的可运行 Agent Skill。通过“**抽取分段 -> 术语锁定 -> 带上下文逐段翻译 -> 确定性脚本核验 -> 迭代修复 -> 双语对照与契约导出**”闭环，系统性解决科研论文翻译中的四大痛点：**术语漂移、长文漏段错位、公式/数字/单位/引用/否定词失真、译文不可溯源核验**。

---

## 目录结构

```text
product-arena-01-5a9928c1/
├── SKILL.md                                 # Skill 本体（YAML frontmatter + Harbor 运行编排 + 异常处理）
├── README.md                                # 使用说明、依赖、自测命令与限制
├── GITHUB_URL.txt                           # GitHub 公开作品链接
├── scripts/
│   ├── extract_and_segment.py               # 原文抽取、稳定段号切分、锚点保护与术语候选挖掘
│   ├── verify_translation.py                # 确定性译文核验（覆盖率/术语/数值单位/公式/引用/否定限定/契约）
│   └── export_bilingual.py                  # 双语对照 Markdown、结构化 JSON 与 Harbor result.json 导出
├── references/
│   └── translation_rubric_and_schema.md     # 术语表规范、段号对齐约定、未译标注规则、异常决策树、Harbor 字段字典
└── examples/
    └── minimal_example.md                   # 最小调用示意示例（非正式评测案例）
```

---

## 环境与依赖

- **核心依赖**：**Python 3.9+ 标准库零依赖**（3 个核心脚本均不强制依赖任何第三方 Python 包，开箱即用）。
- **可选 PDF / OCR 工具**（处理 PDF 文献时自动按优先级检测调用）：
  1. `PyMuPDF` (`fitz`，推荐，支持双栏阅读顺序启发式重排)
  2. `pypdf` / `PyPDF2`
  3. `pdftotext`（`poppler-utils`）
  4. `pdftoppm` + `tesseract`（仅在扫描件/无文本层 PDF 且传入 `--enable-ocr` 时启用）

---

## 快速自测命令

```bash
# 1. 查看各脚本 CLI 帮助
python3 scripts/extract_and_segment.py --help
python3 scripts/verify_translation.py --help
python3 scripts/export_bilingual.py --help

# 2. 对任意 Markdown / TXT / JSON / PDF 文献运行抽取
python3 scripts/extract_and_segment.py \
  --input /path/to/paper.md \
  --out-dir /tmp/lit_work

# 3. 运行确定性核验（带 --strict 以便在存在阻断错误时返回非零退出码）
python3 scripts/verify_translation.py \
  --segments /tmp/lit_work/segments.json \
  --translation /tmp/lit_work/translations.json \
  --glossary /tmp/lit_work/glossary_locked.json \
  --out-report /tmp/lit_work/verification_report.json \
  --strict

# 4. 导出双语对照与 Harbor 合规 result.json
python3 scripts/export_bilingual.py \
  --segments /tmp/lit_work/segments.json \
  --translation /tmp/lit_work/translations.json \
  --glossary /tmp/lit_work/glossary_locked.json \
  --verification /tmp/lit_work/verification_report.json \
  --case-json /input/case.json \
  --out-md /app/output/bilingual_review.md \
  --out-json /app/output/bilingual_structured.json \
  --out-result /app/output/result.json
```

---

## 核心能力与使用增益

1. **术语表强制执行而非“写在提示里”**：先抽取缩写定义与高频复合词并锁定 `glossary_locked.json`，再由 `verify_translation.py` 逐段检查标题、摘要、正文、图注与结论中的术语漂移，精确定位违规 `seg_id`。
2. **100% 段落覆盖与锚点溯源**：每段分配唯一 `seg_id`（`S001` 起）及页码/章节/类型锚点，严格检测漏段、重复段与顺序错位。
3. **高风险科研要素保护**：自动核对数值、SI 单位（支持常见等价写法如 `°C`/`℃`、`m²/g`/`m^2/g`）、LaTeX 公式、化学式、图表编号、数字/作者-年份引用标记，以及否定词与限定词（`not`/`never`/`only`/`may`/`suggests`/`at least`/`up to` 等）极性风险。
4. **诚实的不确定性治理**：对无文本层扫描页、图片公式/表格、残缺段落或 OCR 文本统一使用 `[UNVERIFIED: ...]` / `[UNTRANSLATED: ...]` 标注并汇总至**人工确认清单**，绝不编造缺失内容。

---

## 已知限制与边界

- **无文本层扫描 PDF**：若运行环境未安装 `pdftoppm` 与 `tesseract`，脚本不会伪造文本，而是标记空页为 `[IMAGE_ONLY_OR_EMPTY_PAGE]` 并在输出中如实将状态置为 `partial` 或 `cannot_determine`。
- **复杂多栏/跨页浮动表格**：PyMuPDF 启发式双栏重排适用于常规双栏期刊；对三栏或非规则混排页面会自动写入 `possible_multicolumn_pages` 提示人工复核。
- **否定与限定词核验**：采用基于规则的极性与限定词配对检测，能高召回率拦截“漏译否定词”或“把推测译成定论”的高风险错误，但极少数语义反讽或双重否定仍建议结合人工确认清单复核。
