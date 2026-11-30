# 最小调用示例（示意示例，非正式评测案例）

> **声明**：以下输入数据与输出均为**虚构的最小示意示例（非正式评测案例）**，仅用于展示 `literature-knowledge-graph` Skill 的接口格式、防误合并逻辑与端到端命令调用流程，不冒充任何平台正式案例或答案。

## 1. 示意双论文输入结构

假设输入目录 `/tmp/demo_input/` 包含：
- `corpus-manifest.json`（列出两篇独立论文的 `source_id`、`doi`、`title`、`authors`、`source_hash`、`license`）
- `primary-material.json`（第一篇论文的 JATS 段落数组）
- `secondary-material.json`（第二篇论文的 JATS 段落数组）
- `material.json`（两篇段落汇总索引）
- `secondary-publisher.xml`（第二篇论文的 JATS XML，用于核对线性化公式与上下标）

`corpus-manifest.json` 片段示意：
```json
{
  "sources": [
    {
      "source_id": "paper_primary",
      "role": "primary",
      "doi": "10.9999/demo.primary.001",
      "title": "Aqueous TiO2 Photocatalysis under UV Irradiation",
      "authors": ["Alice Zhang", "Bob Li"],
      "license": "CC-BY-4.0",
      "source_hash": "sha256:demo_primary_hash_001",
      "material_file": "primary-material.json"
    },
    {
      "source_id": "paper_secondary",
      "role": "secondary",
      "doi": "10.9999/demo.secondary.002",
      "title": "Visible-Light Activity of N-Doped TiO2 Nanoparticles",
      "authors": ["Carol Wang", "David Chen"],
      "license": "CC-BY-4.0",
      "source_hash": "sha256:demo_secondary_hash_002",
      "material_file": "secondary-material.json",
      "xml_file": "secondary-publisher.xml"
    }
  ]
}
```

> 注意：两篇论文都使用了通用材料术语 `TiO2`，但第一篇为纯锐钛矿相样品（UV 365 nm），第二篇为氮掺杂样品（可见光 450 nm）。通用材料概念 `TiO2` 可在 `merge_decisions` 中对齐，而两篇各自的物理样品与实验条件**必须保持独立节点**并写入 `do_not_merge_conflicts`。

## 2. 完整命令行调用流程

### 步骤 1：语料入库与来源隔离索引
```bash
python3 scripts/ingest_corpus.py \
  --input-dir /tmp/demo_input \
  --output /tmp/demo_work/corpus_index.json
```

### 步骤 2：构建、确定性校验与多格式导出
（根据 `corpus_index.json` 抽取生成 `/tmp/demo_work/kg_draft.json` 后执行）
```bash
python3 scripts/build_and_validate_kg.py \
  --corpus-index /tmp/demo_work/corpus_index.json \
  --draft /tmp/demo_work/kg_draft.json \
  --output-dir /tmp/demo_output
```

### 步骤 3：执行真实图谱查询（>= 3 个查询）
```bash
python3 scripts/query_kg.py \
  --kg /tmp/demo_output/kg.json \
  --corpus-index /tmp/demo_work/corpus_index.json \
  --run-default-suite \
  --output-json /tmp/demo_output/query_results.json \
  --output-md /tmp/demo_output/query_results.md
```

### 步骤 4：生成 Harbor 契约 `result.json`
```bash
python3 scripts/build_and_validate_kg.py \
  --corpus-index /tmp/demo_work/corpus_index.json \
  --draft /tmp/demo_work/kg_draft.json \
  --query-results /tmp/demo_output/query_results.json \
  --output-dir /tmp/demo_output \
  --emit-result-json /tmp/demo_output/result.json
```

## 3. 示意输出片段（示意示例）

`validation_report.json` 示意：
```json
{
  "valid": true,
  "summary": {
    "nodes_count": 12,
    "edges_count": 14,
    "merge_decisions_count": 2,
    "do_not_merge_conflicts_count": 2,
    "evidence_checked": 30,
    "evidence_passed": 30,
    "errors_count": 0,
    "warnings_count": 0
  }
}
```

单条查询结果示意（`query_results.json`）：
```json
{
  "query_id": "Q1_cross_paper_compare",
  "query_type": "cross_paper_compare",
  "status": "answered",
  "answer_summary": "Found grounded relations for 'mat_tio2' across 2 paper(s), 1 merge decision(s), and 1 do-not-merge conflict(s).",
  "supporting_evidence": [
    {
      "source_id": "paper_primary",
      "paragraph_id": "p1-sec2-p1",
      "location_type": "jats_paragraph_id",
      "quote": "Anatase TiO2 achieved 91.2% degradation under 365 nm UV irradiation."
    }
  ],
  "undetermined_or_missing": [
    "1 do-not-merge boundary/conflict record(s) apply: shared terminology does NOT imply identical samples, model instances, or experimental conditions.",
    "Direct head-to-head ranking across papers cannot be inferred unless both papers share identical controlled conditions or an explicit comparative experiment."
  ]
}
```
