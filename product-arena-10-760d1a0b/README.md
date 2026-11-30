# Literature Knowledge Graph Skill (`literature-knowledge-graph`)

面向 **Bohrium Product Arena（阅读15｜文献知识图谱构建）** 与 Harbor 运行时契约的可运行 Agent Skill。将两篇或多篇独立科研论文转化为**严格证据绑定、元数据来源隔离、记录跨篇对齐与防误合并依据、支持真实多模式图谱查询与增量更新**的结构化知识图谱。

## 目录结构

```text
product-arena-10-760d1a0b/
├── SKILL.md                                    # Skill 本体（YAML frontmatter + 完整编排流程）
├── README.md                                   # 使用说明、依赖、架构与自测指南
├── GITHUB_URL.txt                              # 作品公开 GitHub 链接
├── references/
│   └── kg_schema_and_alignment_rules.md        # 实体/关系受控词表、防误合并规范、JATS 与增量协议
├── examples/
│   └── minimal_example.md                      # 最小示意示例（非正式评测案例）
└── scripts/
    ├── ingest_corpus.py                        # 多篇语料入库、来源隔离与 JATS XML 公式核对
    ├── build_and_validate_kg.py                # 确定性校验、增量合并、多格式导出与 result.json 组装
    └── query_kg.py                             # 5 类真实图谱查询引擎与证据溯源报告生成
```

## 运行依赖

- **Python 3.8+**（**100% 仅使用 Python 标准库**，零第三方包依赖，无需 `pip install`）。
- 可选系统工具：若需直接解析原始 PDF 文件，脚本会自动检测系统 `pdftotext`；若输入为组织方提供的 JATS JSON/XML 语料包，则无需任何外部二进制工具。

## 核心能力与设计保障

1. **严格来源元数据隔离 (`ingest_corpus.py`)**
   - 自动识别 `corpus-manifest.json`、`material.json`、`primary-material.json`、`secondary-material.json`、`secondary-publisher.xml`（并兼容通用 JSON / Markdown / TXT / PDF）。
   - 严格隔离各篇独立 `source_id`、`doi`、`title`、`authors`、`source_hash`、`license`，杜绝根级/第一篇元数据串用到第二篇。
   - 自动检测同篇多格式重复（`same_paper_multi_format`），防止将同一篇论文的 JSON 与 Markdown 误当跨篇证据。
   - 自动解析 JATS XML 中的 `<sub>`、`<sup>`、`<inline-formula>`、`<disp-formula>`、`<tex-math>`，供核对正文线性化公式与上下标。
   - 明确标记 `location_type: "jats_paragraph_id"`，绝不伪造原 PDF 页码。

2. **确定性证据校验与防误合并审计 (`build_and_validate_kg.py`)**
   - **逐字证据回溯**：检查所有实质节点和边的 `source_id`、`paragraph_id` 与原文短引 `quote` 是否真实存在于 `corpus_index.json`。
   - **页码伪造拦截**：语料无真实 PDF 页码时，拒绝任何 `location_type == "pdf_page"` 或伪造页码字段。
   - **元数据串篇拦截**：检测 Paper 1 的 DOI/title 是否误挂到 Paper 2 节点或来源记录。
   - **反强行合并检查**：审计 `merge_decisions`（要求跨 >=2 篇独立论文，拦截同篇多格式伪合并）与 `do_not_merge_conflicts`；对跨篇合并 `sample`/`model_instance`/`experimental_condition`/`finding` 等高风险类型直接报错。
   - **受控词表与方向性检查**：校验 12 类实体、16 类有向关系、`attribution_type`（区分作者自述 `author_claim` 与转述他人 `cited_literature`）及 `evidence_strength`。
   - **增量更新 (`--base-kg`)**：新论文加入时完整保留既有节点 ID，并记录 `change_records`。
   - **标准多格式导出**：`kg.json`、`kg.graphml`、`kg.jsonld`、`kg_overview.mmd`、`validation_report.json` 及 Harbor 契约 `result.json`。

3. **真实图谱查询引擎 (`query_kg.py`)**
   - 支持 5 类真实图谱查询：`entity_lookup`、`cross_paper_compare`、`multi_hop_path`、`conflict_audit`、`evidence_trace`。
   - 支持自定义查询集（`--queries-file`）或内置 4 查询套件（`--run-default-suite`）。
   - 每条查询均返回 `subgraph`（命中节点与边）、`supporting_evidence`（完整来源定位与短引）和 `undetermined_or_missing`（明确声明图谱无法确定的关系或未报告项）。

## 快速自测方法

```bash
# 1. 语料入库
python3 scripts/ingest_corpus.py --input-dir <INPUT_DIR> --output <WORK_DIR>/corpus_index.json

# 2. 构建与校验图谱
python3 scripts/build_and_validate_kg.py \
  --corpus-index <WORK_DIR>/corpus_index.json \
  --draft <WORK_DIR>/kg_draft.json \
  --output-dir <OUTPUT_DIR>

# 3. 执行 >=3 个真实图谱查询
python3 scripts/query_kg.py \
  --kg <OUTPUT_DIR>/kg.json \
  --corpus-index <WORK_DIR>/corpus_index.json \
  --run-default-suite \
  --output-json <OUTPUT_DIR>/query_results.json \
  --output-md <OUTPUT_DIR>/query_results.md

# 4. 组装 Harbor result.json
python3 scripts/build_and_validate_kg.py \
  --corpus-index <WORK_DIR>/corpus_index.json \
  --draft <WORK_DIR>/kg_draft.json \
  --query-results <OUTPUT_DIR>/query_results.json \
  --case-json <INPUT_DIR>/case.json \
  --output-dir <OUTPUT_DIR> \
  --emit-result-json <OUTPUT_DIR>/result.json
```

## 适用范围与已知限制

- 本 Skill 聚焦**可核验的科研文献实体/关系抽取、跨篇对齐防误合并、证据回溯、查询与增量更新**，不推断未提供的图像像素、补充附件或底层实验/临床原始数据。
- `ingest_corpus.py` 负责确定性解析、来源隔离与公式核对；语义级实体/关系抽取由调用本 Skill 的 Agent 结合 `corpus_index.json` 与 `references/kg_schema_and_alignment_rules.md` 完成，再交由 `build_and_validate_kg.py` 进行确定性硬校验。
