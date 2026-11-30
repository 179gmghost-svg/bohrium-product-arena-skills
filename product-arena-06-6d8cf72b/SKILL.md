---
name: structured-literature-notes
description: Transform real academic papers (PDF, Markdown, JSON, TXT) into section-aligned summaries, unified 7-field paper cards with explicit enabling preconditions, deduplicated searchable knowledge items, and deterministically verified verbatim-quote source anchors (page/section/paragraph/figure). Trigger whenever a user or Harbor benchmark task asks to summarize a paper, build structured literature notes, extract paper cards or knowledge points, verify claims against original paper text, or produce reusable research reading artifacts. Do not use for fabricated content, speculative reviews without source files, or tasks unrelated to reading/structuring literature.
---

# Structured Literature Notes (`structured-literature-notes`)

本 Skill 围绕科研论文阅读的四个核心痛点——**对得上（章节对齐）**、**留得住（字段与前提条件完整）**、**找得回（锚点与逐字短引可核验）**、**用得上（可检索、可并排比较的笔记格式）**——提供可重复执行的解析、抽取、确定性核验与渲染闭环。

## 1. 核心原则（不可违反）

1. **只以真实输入文件为依据**：必须实际读取 `/input/` 下的真实论文与任务文件；绝不依据文件名、领域标签或先验知识补造任何数值、变量、方法细节或结论。
2. **严格对齐原文骨架**：禁止把论文硬塞进通用三段式模板；`section_summaries` 必须严格沿用 `parse_paper_structure.py` 提取的一级/二级原生章节 ID、标题与先后顺序。
3. **显式保留前提条件与未报告项**：每条主要发现与方法描述必须记录其成立的前提条件（样本范围、温度/压力、数据集划分、超参、假设边界）；原文未报告、图表/公式缺失或存在冲突的内容，必须写入 `unreported_or_uncertain` 与 `human_review_items`，严禁将无法判断的内容写成事实。
4. **每条关键笔记必带可核验锚点**：所有章节摘要、论文卡片核心字段、知识点条目必须附带 `anchors`（含 `page`、`section_id`、`paragraph_id`、可选 `figure_or_table` 及源文本中真实存在的 `verbatim_quote`），并通过 `verify_notes.py` 确定性校验。
5. **早落盘、诚实状态**：在 Harbor 执行预算（64 次请求 / 900 秒）内，先落盘诚实的中间/部分产物，再通过核验脚本迭代修复；若存在未解决异常（如扫描件缺 OCR、加密 PDF），必须如实报告 `partial` / `blocked` / `unverifiable` 状态及人工接管位置。

---

## 2. Harbor 与本地端到端执行流程

脚本默认位于当前 Skill 目录（Harbor 安装路径通常为 `/skills/weekly-skill/scripts/`，本地为 `<skill_dir>/scripts/`）。以下用 `$SKILL_DIR` 表示 Skill 根目录。

### Step 1：识别输入边界与 Harbor 契约

1. 检查并读取 `/input/case.json` 与 `/input/task.md`（本地调用时读取用户指定论文与任务要求）。
2. 从 `/input/case.json` 中提取：
   - `case_id`（必须原样写入 `/app/output/result.json`）
   - `output_contract`（记录全部必需输出字段及类型要求，绝不遗漏）
   - 论文文件实际路径（检查 `/input/` 目录下的 `.pdf`、`.md`、`.json`、`.txt` 等全部材料）。
3. 创建工作与输出目录：`mkdir -p /app/work /app/output`。

### Step 2：运行结构解析脚本，建立原生章节骨架与段落索引

```bash
python3 "$SKILL_DIR/scripts/parse_paper_structure.py" \
  --input "<ACTUAL_PAPER_PATH>" \
  --out-dir /app/work
```

- 检查输出的 `/app/work/paper_outline.json` 中的 `diagnostics`：
  - 若 `is_encrypted: true`：立即停止编造，生成诚实的 `/app/output/result.json`（`status: "blocked"`）并说明需用户提供解密版本。
  - 若 `needs_ocr: true`：追加 `--ocr` 参数重试；若环境无 OCR 或识别率极低，标明 `status: "partial"` 并将低置信度页码记入 `human_review_items`。
  - 若 `is_long_document: true`（>30 页或 >60,000 字符）：严格按 `paper_outline.json["chunk_plan"]` 分块阅读 `/app/work/paragraphs.json`，避免截断遗漏后半部分实验与局限性章节。
  - 若 `formula_or_figure_gaps` 非空：将受影响页码记录到 `unreported_or_uncertain` 与 `human_review_items`，不猜测缺失公式或图表数值。

### Step 3：生成结构化笔记 JSON（`/app/work/notes_draft.json`）

通读 `/app/work/paper_outline.json` 与 `/app/work/paragraphs.json`（长文按 `chunk_plan` 逐块读取），严格按照 `references/field_dictionary_and_anchors.md` 的字段定义生成 `/app/work/notes_draft.json`，必须包含：

1. `metadata`：`title`, `authors`, `year`, `venue`, `source_file`, `languages`, `tags`（原文未写明的字段标 `"unreported"`，不猜测）。
2. `section_summaries`：严格按 `paper_outline.json` 中非 boilerplate 的 H1/H2 章节顺序逐节输出：`section_id`, `section_title`, `level`, `purpose`, `methods_or_arguments`, `key_results`, `section_conclusion`, `transitions_to_next`, `anchors`。
3. `paper_card`（统一 7 大必填字段，支持跨论文并排比较）：
   - `research_question`（含 `summary`、`anchors`）
   - `data_and_materials`（含 `summary`、`details`、`anchors`）
   - `methods_and_conditions`（含 `summary`、**必填 `preconditions`**、`anchors`）
   - `key_findings`（条目列表，每条含 `statement`、`quantitative_result`、**必填 `preconditions`**、`anchors`）
   - `conclusions`（含 `summary`、`anchors`）
   - `limitations`（条目列表，含 `statement`、`anchors`）
   - `unreported_or_uncertain`（条目列表，记录原文未报告项、材料冲突、缺失公式/图表或解析受限项）
4. `knowledge_items`：将重要概念、变量、方法、指标与结论拆成可检索原子条目，含 `item_id`, `canonical_term`, `abbreviations`, `aliases`, `category`, `statement`, `preconditions`, `anchors`。**同一概念的缩写、中英文别名与同义表述必须归一到同一条目**，严禁重复建条或缩写冲突。
5. `human_review_items`：明确列出机器无法独立判定的内容（如正文未报数值的纯图片曲线、存在 `(cid:...)` 乱码的公式推导、作者隐含假设）。

同时根据 `/input/case.json` 的 `output_contract` 组装 `/app/output/result.json`，包含：
- `case_id`、`status`（`success` / `partial` / `unverifiable` / `blocked` / `failed`）
- `sources`（实际读取的文件路径与解析方式）
- `uncertainty`（未报告项、解析告警与人工确认清单）
- `change_records`（记录解析、核验与迭代修复日志）
- `/input/case.json` 中 `output_contract` 声明的所有任务专属字段，以及指向 `structured_notes.md` 与 `paper_card.json` 的路径。

### Step 4：运行确定性核验脚本并自我迭代修复

```bash
python3 "$SKILL_DIR/scripts/verify_notes.py" \
  --outline /app/work/paper_outline.json \
  --paragraphs /app/work/paragraphs.json \
  --notes /app/work/notes_draft.json \
  --result-json /app/output/result.json \
  --case-json /input/case.json \
  --report /app/work/verification_report.json
```

核验脚本执行 5 项确定性检查：
- `(a)` 章节骨架与原生 H1/H2 对齐度及顺序；
- `(b)` 论文卡片 7 字段完整性与 `preconditions` 强制检查；
- `(c)` 每条锚点的 `paragraph_id`、`page`、`section_id` 与 `verbatim_quote` 真伪匹配（区分错位页码 `MISPLACED_QUOTE_ANCHOR` 与幻觉短引 `FABRICATED_OR_UNVERIFIED_QUOTE`）；
- `(d)` 知识点术语/缩写去重与冲突检测；
- `(e)` Harbor `result.json` 与 `case.json` 的 `output_contract` 合规检查。

**自我迭代修复循环（最多 3 轮）**：
- 若退出码非 0（`passed: false`）：逐条阅读 `verification_report.json` 中的 `errors`：
  - `MISPLACED_QUOTE_ANCHOR`：按 `suggested_anchor` 核对 `paragraphs.json` 后修正页码/段落号。
  - `FABRICATED_OR_UNVERIFIED_QUOTE`：回查 `paragraphs.json` 原文，改用真实逐字短引；若原文确无依据，删除该论断或移入 `unreported_or_uncertain`。
  - `MISSING_PRECONDITIONS` / `FINDING_MISSING_PRECONDITIONS`：回查方法与实验段落补全前提条件（若原文确实未报告，显式写 `"原文未报告前提条件"` 并同步写入 `unreported_or_uncertain`）。
  - `DUPLICATE_CANONICAL_TERM` / `SYNONYM_FRAGMENTATION` / `CONFLICTING_ABBREVIATION`：合并同义条目并统一缩写映射。
  - `OUTPUT_CONTRACT_VIOLATION` / `DISHONEST_SUCCESS_STATUS`：补齐契约字段，或将未解决问题的状态诚实降级为 `partial`。
- 每次修复后将修改摘要追加至 `result.json["change_records"]`，重新运行 `verify_notes.py` 直至通过或达到迭代上限。

### Step 5：渲染最终可复用产物

```bash
cp /app/work/notes_draft.json /app/output/paper_card.json
python3 "$SKILL_DIR/scripts/render_notes.py" \
  --notes /app/output/paper_card.json \
  --report /app/work/verification_report.json \
  --out /app/output/structured_notes.md
```

交付前最终确认 `/app/output/` 包含：
1. `/app/output/result.json`（通过 Harbor 契约校验）
2. `/app/output/paper_card.json`（完整结构化 JSON 论文卡片与知识点库）
3. `/app/output/structured_notes.md`（带 YAML frontmatter、章节对齐摘要、可检索知识点表、锚点与人工确认清单的可复用 Markdown 笔记）

---

## 3. 异常处理速查表

详细规则见 `references/field_dictionary_and_anchors.md`。

| 异常场景 | 检测信号 | 处置动作 | 最终状态 |
|---|---|---|---|
| **加密/权限受限 PDF** | `diagnostics.is_encrypted == true` | 停止解析，不编造内容，说明需解密版 | `blocked` |
| **扫描件/纯图 PDF** | `diagnostics.needs_ocr == true` | 加 `--ocr` 尝试 Tesseract；仍低质则输出可见部分并标注人工核对页码 | `partial` / `unverifiable` |
| **双栏错序 PDF** | `diagnostics.two_column_detected == true` | 解析脚本自动启用分栏块排序；若仍发现跨栏断句，在 `human_review_items` 标注 | `success` / `partial` |
| **图表/公式缺失或乱码** | `diagnostics.formula_or_figure_gaps` 非空 | 严禁脑补数值或公式；逐项写入 `unreported_or_uncertain` 与 `human_review_items` | `partial`（或 `success` 附显式边界） |
| **超长文（>30 页）** | `diagnostics.is_long_document == true` | 严格按 `chunk_plan` 分块抽取并尽早保存中间 JSON，最后全局去重与核验 | `success` / `partial` |
| **非中文/多语种论文** | `diagnostics.detected_languages` 含 `en`/混合 | `verbatim_quote` **严格保留原文语种逐字片段**；摘要与解释按任务要求语言（默认中文）输出并保留关键英文术语原词 | `success` |
