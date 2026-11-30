# Minimal Invocation Example — 示意示例（非正式评测案例）

> **声明**：本文件仅为说明 `academic-language-polishing` 接口与完整流水线的**示意示例（非正式评测案例）**，不代表或冒充 Bohrium Product Arena 平台提供的正式测试案例与评测答案。

---

## 1. 示意输入（LaTeX 片段 `sample_draft.tex`）

```latex
\section{Introduction}
With the rapid development of clean energy, metal-organic framework (MOF) materials play a very important role in improving $\mathrm{CO_2}$ capture \cite{li2024mof}.
The experimental results shows that the adsorption capacity reached 4.2 mmol/g at 298 K.

\section{Methods}
In this section, the metal organic framework samples were dried at 120 °C for 6 h before testing, as shown in Fig. 1.
These observations may suggest that pore volume is associated with higher uptake.
```

存在的问题：
1. **中式英语与冗余**：`With the rapid development of...`、`play a very important role in improving`；
2. **语法错误**：`results shows` 主谓不一致；
3. **跨章节术语漂移**：引言为 `metal-organic framework (MOF)`，方法段漂移为 `metal organic framework`（且已定义缩写后未统一使用 `MOF`）；
4. **受保护要素（严禁改动）**：`$\mathrm{CO_2}$`、`\cite{li2024mof}`、`4.2 mmol/g`、`298 K`、`120 °C`、`6 h`、`Fig. 1`；
5. **限定词与相关性边界（严禁升级）**：`may suggest`（Tier 1 温和限定）与 `associated with`（相关性，不可改为因果 `causes`）。

---

## 2. 命令行调用步骤

```bash
# Step 1: 预处理切句、锁定受保护标记并抽取术语/缩写
python3 scripts/preprocess_manuscript.py \
  --input /tmp/example/sample_draft.tex \
  --output-dir /tmp/example/work \
  --format auto

# Step 2: Agent 按最小编辑原则生成 /tmp/example/work/edits.json 后，执行确定性审计
python3 scripts/audit_polishing.py \
  --sentences /tmp/example/work/sentences.json \
  --protected /tmp/example/work/protected_tokens.json \
  --edits /tmp/example/work/edits.json \
  --output /tmp/example/work/audit_report.json

# Step 3: 审计通过后，导出完整可编译稿件、逐句对照表、术语表与 Harbor result.json
python3 scripts/export_polished.py \
  --sentences /tmp/example/work/sentences.json \
  --edits /tmp/example/work/edits.json \
  --audit /tmp/example/work/audit_report.json \
  --output-dir /tmp/example/output
```

---

## 3. 示意输出（非正式评测结果）

### 3.1 润色后完整可编译文本（`polished_manuscript.tex`）

```latex
\section{Introduction}
Rapid advances in clean energy have highlighted metal-organic framework (MOF) materials for enhancing $\mathrm{CO_2}$ capture \cite{li2024mof}.
The experimental results show that the adsorption capacity reached 4.2 mmol/g at 298 K.

\section{Methods}
In this section, the MOF samples were dried at 120 °C for 6 h before testing, as shown in Fig. 1.
These observations may suggest that pore volume is associated with higher uptake.
```

### 3.2 逐句修改对照清单（节选自 `change_log.md`）

| ID | Section | Edit Type | Risk | Original | Revised | Reason |
|---|---|---|---|---|---|---|
| S001 | Introduction | `chinglish, conciseness` | `low` | With the rapid development of clean energy, metal-organic framework (MOF) materials play a very important role in improving $\mathrm{CO_2}$ capture \cite{li2024mof}. | Rapid advances in clean energy have highlighted metal-organic framework (MOF) materials for enhancing $\mathrm{CO_2}$ capture \cite{li2024mof}. | Replaced literal Chinglish framing ("With the rapid development of...", "play a very important role in") with concise academic phrasing while preserving formula and citation. |
| S002 | Introduction | `grammar` | `none` | The experimental results shows that the adsorption capacity reached 4.2 mmol/g at 298 K. | The experimental results show that the adsorption capacity reached 4.2 mmol/g at 298 K. | Corrected subject-verb agreement ("results shows" -> "results show"); preserved all numerical values and units. |
| S003 | Methods | `terminology` | `none` | In this section, the metal organic framework samples were dried at 120 °C for 6 h before testing, as shown in Fig. 1. | In this section, the MOF samples were dried at 120 °C for 6 h before testing, as shown in Fig. 1. | Unified drifted variant "metal organic framework" to the previously defined canonical abbreviation "MOF"; preserved temperature, duration, and Fig. 1 reference. |

*(S004 无错误且保持 `may suggest` 与 `associated with`，遵循最小编辑原则保留原文。)*

### 3.3 确定性审计报告摘要（`audit_report.json`）

```json
{
  "passed": true,
  "summary_metrics": {
    "total_sentences": 4,
    "changed_sentences": 3,
    "unchanged_sentences": 1,
    "avg_char_edit_ratio": 0.142,
    "avg_token_edit_ratio": 0.165,
    "critical_issues": 0,
    "high_issues": 0,
    "medium_issues": 0,
    "human_review_items_count": 0
  },
  "issues": [],
  "human_review_items": []
}
```
