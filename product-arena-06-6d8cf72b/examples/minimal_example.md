# 最小调用示例

> **示意示例（非正式评测案例）**：本文件中的输入材料、运行命令与输出结果均为用于说明接口与完整流程的虚构示意示例，不代表也不冒充平台正式评测案例及答案。

---

## 1. 示例输入

### `/input/case.json`（示意）

```json
{
  "case_id": "demo-case-001",
  "paper_path": "/input/sample_catalyst_paper.md",
  "output_contract": {
    "required_fields": [
      "case_id",
      "status",
      "paper_card",
      "section_summaries",
      "knowledge_items",
      "sources",
      "uncertainty",
      "change_records"
    ]
  }
}
```

### `/input/task.md`（示意）

```markdown
请阅读 `/input/sample_catalyst_paper.md`，按原文真实章节结构生成章节对齐摘要、统一字段论文卡片（含前提条件与未报告项）和可检索知识点清单，确保每条关键论断均附带可核验的原文锚点与逐字短引，并输出 `/app/output/result.json` 与可复用 Markdown 笔记。
```

---

## 2. 调用命令流程

```bash
SKILL_DIR=/skills/weekly-skill

# Step 1: 解析原生章节骨架与段落索引
python3 "$SKILL_DIR/scripts/parse_paper_structure.py" \
  --input /input/sample_catalyst_paper.md \
  --out-dir /app/work

# Step 2: Agent 依据 /app/work/paper_outline.json 与 /app/work/paragraphs.json
#         生成 /app/work/notes_draft.json 与 /app/output/result.json

# Step 3: 确定性核验（检查章节对齐、7字段与前提条件、锚点/短引、术语去重、Harbor契约）
python3 "$SKILL_DIR/scripts/verify_notes.py" \
  --outline /app/work/paper_outline.json \
  --paragraphs /app/work/paragraphs.json \
  --notes /app/work/notes_draft.json \
  --result-json /app/output/result.json \
  --case-json /input/case.json \
  --report /app/work/verification_report.json

# Step 4: 若核验失败则按 verification_report.json 修复并重跑 Step 3；通过后渲染 Markdown
cp /app/work/notes_draft.json /app/output/paper_card.json
python3 "$SKILL_DIR/scripts/render_notes.py" \
  --notes /app/output/paper_card.json \
  --report /app/work/verification_report.json \
  --out /app/output/structured_notes.md
```

---

## 3. 示意输出片段（`/app/output/structured_notes.md`）

```markdown
---
title: "Porous Co-N-C Single-Atom Catalysts for Acidic Oxygen Reduction"
authors: ["L. Zhang", "M. Chen"]
year: "2025"
case_id: "demo-case-001"
status: "success"
verification_passed: true
anchor_hit_rate: 1.0
section_recall: 1.0
tags: ["electrocatalysis", "ORR", "single-atom-catalyst"]
generated_at: "2026-11-30T13:30:00Z"
---

# Porous Co-N-C Single-Atom Catalysts for Acidic Oxygen Reduction

- **运行状态**：`success` | **确定性核验**：`true`（锚点命中率 `1.0`，章节对齐召回率 `1.0`）

## 1. 统一字段论文卡片（Paper Card）

### 方法与前提条件（Methods & Preconditions）
采用 ZIF-8 前驱体热解法制备多孔 Co-N-C 单原子催化剂，并在旋转圆盘电极（RDE）上评估酸性氧还原反应（ORR）活性。

**前提条件 / 适用边界**：
- 测试电解液限定为 O2 饱和的 0.1 M HClO4，温度 298 K，转速 1600 rpm。
- 热解气氛需严格控制为 Ar，温度 900 °C 保持 2 h。

**原文依据**：`[p.2 | S02.1 | P005]` — “All RDE measurements were conducted in O2-saturated 0.1 M HClO4 at 298 K and 1600 rpm.”

## 3. 可检索知识点清单（Searchable Knowledge Items）

| ID | 规范术语 | 缩写/同义归一 | 类别 | 核心内容与前提条件 | 原文锚点与短引 |
|---|---|---|---|---|---|
| K01 | **Half-wave potential** | E1/2, 半波电位 | `metric` | Co-N-C 的半波电位达 0.84 V vs. RHE *(前提: 0.1 M HClO4, 298 K, 1600 rpm)* | `[p.3 | S03.1 | P009 | Fig. 2a]` — “Co-N-C achieved a half-wave potential (E1/2) of 0.84 V vs. RHE” |
```
