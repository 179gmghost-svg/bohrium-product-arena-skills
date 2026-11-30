---
name: literature-knowledge-graph
description: 构建可核验、防误合并的多篇科研文献知识图谱（Literature Knowledge Graph）。当用户或评测任务要求从两篇或多篇科研论文（特别是包含 corpus-manifest.json、material.json、primary-material.json、secondary-material.json、secondary-publisher.xml 的多篇 JATS 语料，或 JSON/Markdown/PDF 论文集合）抽取实体与关系、执行跨篇别名对齐与防误合并审计、绑定精确来源位置与原文短引、执行至少 3 个真实图谱查询（返回结果子图、支撑证据与无法确定关系）、支持增量纳入新论文并导出标准图谱文件（JSON/GraphML/JSON-LD/Mermaid）与 Harbor result.json 时触发。严禁凭常识补全未报告数据、严禁串用论文元数据、严禁将 JATS 段落 ID 冒充为 PDF 页码。
---

# 文献知识图谱构建工作流（Literature Knowledge Graph Skill）

本 Skill 用于将多篇独立科研论文转化为**严格绑定原文证据、隔离来源元数据、记录合并与防误合并依据、支持真实图谱查询与增量更新**的结构化知识图谱，并完整满足 Bohrium Product Arena / Harbor 运行时契约。

> 详细实体/关系受控词表、防误合并判据、JATS 定位与增量协议见同目录下的 `references/kg_schema_and_alignment_rules.md`。

## 1. 核心红线（执行前必读）

1. **独立论文元数据绝对隔离**：`corpus-manifest.json` 列出各篇独立的 `source_id`、`doi`、`title`、`authors`、`source_hash`、`license`。输入根级（如 `case.json` 或顶层字段）的 `doi`/`title`/`authors` 仅属于第一篇（`primary`），**绝不得套用到第二篇（`secondary`）或后续论文**。
2. **同篇多格式不算跨篇证据**：同一篇论文的 JSON、Markdown、XML 等多种格式文件具有相同的 `source_id`/`doi`/`source_hash`，**严禁**当作两篇独立文献或跨篇佐证。
3. **JATS 段落定位，严禁伪造 PDF 页码**：每个实质节点与边必须绑定 `source_id`、`paragraph_id`、`location_type` 和原文短引 `quote`。当输入为组织方提供的 JATS 段落结构时，`location_type` 必须为 `jats_paragraph_id`，**绝不得把自建页码 `1` 称为原 PDF 页**。
4. **反强行合并与实验条件隔离**：
   - 必须同时输出 `merge_decisions`（跨篇合并依据）与 `do_not_merge_conflicts`（不得合并的冲突/不同对象）。
   - 相同通用方法/材料术语**不代表**两篇使用了相同物理样品、模型实例、数据集或实验条件；绝不得将不同论文的样本、条件与数值结果揉合为单一结论。
5. **诚实边界与 XML 公式核对**：
   - 利用 `secondary-publisher.xml`（及附带 JATS XML）核对正文被线性化的行内公式、上下标。
   - 不提供图像像素、补充附件或底层实验/临床数据时，**绝不推断其中数值**；必须明确保留 `unreported`（未报告项）与 `intra_source_conflicts`（源内冲突）。
6. **必须执行至少 3 个真实图谱查询**：每次构建完成后，必须调用 `scripts/query_kg.py` 在真实生成的 `kg.json` 上执行至少 3 个跨类型查询，返回结果子图、完整证据链与 `undetermined_or_missing`。

## 2. 标准执行流程（Harbor 与通用目录兼容）

假设 Skill 安装在 `<SKILL_DIR>`（Harbor 环境中通常为 `/skills/weekly-skill`），输入在 `<INPUT_DIR>`（Harbor 中为 `/input`），工作目录为 `<WORK_DIR>`（Harbor 中为 `/app/work`），最终输出目录为 `<OUTPUT_DIR>`（Harbor 中为 `/app/output`）。

### 步骤 0：先读真实输入与任务契约
1. 检查 `<INPUT_DIR>/case.json` 与 `<INPUT_DIR>/task.md`（若存在），读取 `case_id`、`output_contract` 及具体任务问题或指定查询。
2. 列出 `<INPUT_DIR>` 中所有真实文件（如 `corpus-manifest.json`、`material.json`、`primary-material.json`、`secondary-material.json`、`secondary-publisher.xml` 等），**切勿根据外部领域标签猜测论文内容**。

### 步骤 1：语料入库、元数据隔离与 XML 核对
运行 `scripts/ingest_corpus.py`，自动探测语料结构并生成按 `source_id` 严格隔离的 `corpus_index.json`：

```bash
python3 <SKILL_DIR>/scripts/ingest_corpus.py \
  --input-dir <INPUT_DIR> \
  --output <WORK_DIR>/corpus_index.json
```

检查 `corpus_index.json` 中的：
- `sources`：确认两篇（或多篇）论文各自的 `source_id`、`doi`、`title`、`authors`、`source_hash`、`license` 独立无污染。
- `warnings`：检查是否存在同篇多格式重复文件（`same_paper_multi_format`）或缺失字段提示。
- `xml_formula_checks`：核对 `secondary-publisher.xml` 提取的精确公式、上下标表示，避免线性化文本导致的符号误读。

### 步骤 2：基于原文证据抽取实体、关系与跨篇对齐草稿
通读 `corpus_index.json` 中各独立论文的段落，严格遵循 `references/kg_schema_and_alignment_rules.md` 撰写 `<WORK_DIR>/kg_draft.json`：
1. **节点 (`nodes`)**：
   - 为每篇独立论文建立唯一 `paper` 节点（`id` 如 `paper_primary`、`paper_secondary`），携带独立元数据。
   - 抽取真实出现的科研实体（`concept`、`method`、`material`、`sample`、`dataset`、`model_instance`、`experimental_condition`、`task`、`metric`、`finding`、`researcher`）。
   - 每个实质节点必须包含 `evidence` 数组（至少 1 条），每条含 `source_id`、`paragraph_id`、`location_type`（JATS 语料为 `"jats_paragraph_id"`）、原文逐字短引 `quote`（建议 12–180 字符）。
   - 跨篇共享的抽象概念节点须在 `mentions` 中按 `source_id` 分别保留各自表述与证据。
2. **边 (`edges`)**：
   - 仅使用受控词表中的 `relation_type`（`uses`、`compares`、`outperforms`、`underperforms`、`supports`、`contradicts`、`measured_by`、`evaluated_on`、`reported_in`、`derived_from`、`part_of`、`causes`、`correlates_with`、`cites_claim`、`applies_to`、`conditioned_on`）。
   - 明确方向性 `source -> target`、`attribution_type`（`author_claim` / `cited_literature` / `hypothesis`）、`evidence_strength`（`direct` / `indirect`）、适用条件 `conditions`（如适用）及原文 `evidence`。
3. **跨篇对齐与防误合并记录**：
   - `merge_decisions`：记录每个跨篇合并节点的 `canonical_id`、`merged_mentions`（涉及 >=2 篇独立 `source_id`）、`merge_rationale` 与双方 `evidence`。
   - `do_not_merge_conflicts`：记录所有表面术语相似但**禁止合并**的对象对（如相同材料/方法术语下的不同样品、不同模型实例、不同数据集、不同实验条件或同名异义缩写），写明 `entity_a`、`entity_b`、`surface_similarity`、`conflict_reason` 与双方 `evidence`。
4. **诚实边界记录**：
   - `unreported`：记录任务关注但原文未报告的指标、参数、图像底层数值或补充附件内容。
   - `intra_source_conflicts`：记录单篇论文内部存在的数值或表述不一致。

### 步骤 3：确定性校验、图谱构建与多格式导出
运行 `scripts/build_and_validate_kg.py`，对 `kg_draft.json` 执行确定性审计并导出标准产物：

```bash
python3 <SKILL_DIR>/scripts/build_and_validate_kg.py \
  --corpus-index <WORK_DIR>/corpus_index.json \
  --draft <WORK_DIR>/kg_draft.json \
  --output-dir <OUTPUT_DIR>
```

校验器会自动执行以下硬检查并输出 `<OUTPUT_DIR>/validation_report.json`：
- **证据逐字回溯**：验证每个实质节点/边的 `source_id` 和 `paragraph_id` 真实存在，且 `quote` 能在 `corpus_index.json` 对应段落中逐字匹配（允许空白符规范化）。
- **页码伪造检测**：若语料无真实 PDF 页码，发现任何 `location_type == "pdf_page"` 或将 JATS 段落标注为第 1 页即报 `ERROR`。
- **元数据串篇检测**：检查 Paper 1 的 DOI/title 是否误挂到 Paper 2 的节点、来源或元数据上。
- **反强行合并审计**：检查是否存在跨篇合并但实际仅来自单篇多格式、或无依据合并 `sample`/`dataset`/`model_instance`/`experimental_condition`/`finding` 节点的情况。
- **词表与方向性检查**：检查 `entity_type`、`relation_type`、`attribution_type` 与悬空边。

> 若 `validation_report.json` 存在任何 `ERROR`，必须修正 `<WORK_DIR>/kg_draft.json` 并重新运行本步骤，直至 `errors == 0`。

### 步骤 4：执行至少 3 个真实图谱查询
运行 `scripts/query_kg.py` 在已校验的 `<OUTPUT_DIR>/kg.json` 上执行查询（支持从 `<WORK_DIR>/queries.json` 读取针对当前案例定制的 >=3 个问题，或使用 `--run-default-suite` 自动构造并执行 4 类真实查询）：

```bash
python3 <SKILL_DIR>/scripts/query_kg.py \
  --kg <OUTPUT_DIR>/kg.json \
  --corpus-index <WORK_DIR>/corpus_index.json \
  --queries-file <WORK_DIR>/queries.json \
  --output-json <OUTPUT_DIR>/query_results.json \
  --output-md <OUTPUT_DIR>/query_results.md
```

确保每个查询输出包含：
- `subgraph`（命中节点与边）；
- `supporting_evidence`（每条证据含 `source_id`、`paragraph_id`、`location_type`、`quote`）；
- `undetermined_or_missing`（明确指出图谱无法确定或原文未报告的关系/数值）。

### 步骤 5：（可选）增量更新新论文
若任务要求在既有图谱上增量纳入新论文，保留既有节点 ID 并生成变更记录：

```bash
python3 <SKILL_DIR>/scripts/build_and_validate_kg.py \
  --corpus-index <WORK_DIR>/corpus_index_v2.json \
  --base-kg <OUTPUT_DIR>/kg.json \
  --draft <WORK_DIR>/kg_draft_new_paper.json \
  --output-dir <OUTPUT_DIR>
```

校验器会验证所有既有节点 ID 未被破坏，并在 `kg.json` 与 `validation_report.json` 中写入完整 `change_records`。

### 步骤 6：生成 Harbor 标准 `result.json` 并早保存可核验交付物
使用 `--emit-result-json` 将图谱摘要、校验结果、真实查询结果、不确定性与变更记录汇总写入 `<OUTPUT_DIR>/result.json`（自动合并 `<INPUT_DIR>/case.json` 中的 `case_id` 与 `output_contract` 字段）：

```bash
python3 <SKILL_DIR>/scripts/build_and_validate_kg.py \
  --corpus-index <WORK_DIR>/corpus_index.json \
  --draft <WORK_DIR>/kg_draft.json \
  --query-results <OUTPUT_DIR>/query_results.json \
  --case-json <INPUT_DIR>/case.json \
  --output-dir <OUTPUT_DIR> \
  --emit-result-json <OUTPUT_DIR>/result.json
```

## 3. 异常处理与降级策略

| 异常情形 | 处置方式 |
|---|---|
| 某篇论文文件缺失、损坏或 PDF 无法解析 | 在 `corpus_index.json` 与 `result.json` 的 `status` 中标注 `partial` 或 `failed`，明确指出缺失文件及原因，绝不补造内容 |
| 仅有单篇论文的多种格式（如 JSON + Markdown） | `ingest_corpus.py` 标记 `same_paper_multi_format`，按单篇建图，明确声明缺少跨篇对比条件 |
| 正文公式线性化导致歧义 | 对照 `secondary-publisher.xml` 中的 `xml_formula_checks` 恢复上下标/公式；若 XML 也缺失则在 `uncertainty` 中说明 |
| 查询在图谱中无匹配结果或证据不足 | `query_kg.py` 返回 `status: "no_match"` 或 `"partial"`，在 `undetermined_or_missing` 中说明原因，绝不编造关系 |
| 预算紧张（接近模型调用或时间上限） | 优先保存已完成校验的 `kg.json`、`query_results.json` 与 `result.json`，在 `status` 中如实标注 `partial` 及未完成范围 |
