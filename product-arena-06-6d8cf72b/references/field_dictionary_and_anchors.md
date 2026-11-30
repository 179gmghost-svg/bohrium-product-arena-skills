# 字段字典、原文锚点规范与异常处理指南

本参考文档定义了 `structured-literature-notes` 的数据结构、锚点粒度、机器核验与人工确认边界、六类常见异常处置方式及 Harbor 运行契约。

---

## 1. 结构化笔记 JSON 字段字典（`paper_card.json`）

```json
{
  "case_id": "string (来自 /input/case.json，本地运行可用 'local')",
  "status": "success | partial | unverifiable | blocked | failed",
  "metadata": {
    "title": "论文原题",
    "authors": ["作者列表，未报告时为空数组"],
    "year": "发表年份或 'unreported'",
    "venue": "期刊/会议名或 'unreported'",
    "source_file": "输入文件路径",
    "languages": ["en", "zh"],
    "tags": ["领域/主题标签"]
  },
  "section_summaries": [
    {
      "section_id": "与 paper_outline.json 一致的原生章节 ID，如 S01、S02.1",
      "section_title": "原文真实章节标题",
      "level": 1,
      "purpose": "本节在全文论证中的目的",
      "methods_or_arguments": "本节采用的方法、实验设计或推理链条",
      "key_results": "本节核心数据或阶段性结果",
      "section_conclusion": "本节小结",
      "transitions_to_next": "与下一节的逻辑承接关系（如引出什么问题或验证什么假设）",
      "anchors": [/* Anchor 对象数组，至少 1 条 */]
    }
  ],
  "paper_card": {
    "research_question": {
      "summary": "研究要解决的核心科学或工程问题",
      "anchors": [/* Anchor */]
    },
    "data_and_materials": {
      "summary": "数据集、样本量、实验材料或仿真输入概况",
      "details": ["具体数据集/材料明细及来源"],
      "anchors": [/* Anchor */]
    },
    "methods_and_conditions": {
      "summary": "核心方法、模型架构或实验流程",
      "preconditions": [
        "让方法有效或结论成立的前提条件（如温度/压力/pH、训练集分布、边界假设、硬件/基线设定）"
      ],
      "anchors": [/* Anchor */]
    },
    "key_findings": [
      {
        "statement": "核心发现（客观陈述，避免夸大）",
        "quantitative_result": "原文报告的具体数值/置信区间/对比基线",
        "preconditions": ["该发现成立的具体条件与适用范围"],
        "anchors": [/* Anchor */]
      }
    ],
    "conclusions": {
      "summary": "作者给出的最终结论与意义",
      "anchors": [/* Anchor */]
    },
    "limitations": [
      {
        "statement": "作者自述或文本可证的局限性",
        "anchors": [/* Anchor */]
      }
    ],
    "unreported_or_uncertain": [
      {
        "item": "未报告字段、缺失图表/公式或材料冲突描述",
        "reason": "未在原文中报告 / 公式存在字体乱码 / 仅图像未给数值等",
        "location": "涉及页码或章节（如 p.5 / Fig. 3）"
      }
    ]
  },
  "knowledge_items": [
    {
      "item_id": "K01",
      "canonical_term": "规范术语名称（全文唯一）",
      "abbreviations": ["标准缩写，如 DFT、HER"],
      "aliases": ["同义词、中英文对应词或原文别称"],
      "category": "concept | variable | method | metric | finding | condition",
      "statement": "可独立检索的定义、作用或定量关系",
      "preconditions": ["适用条件或单位/范围"],
      "anchors": [/* Anchor */]
    }
  ],
  "human_review_items": [
    {
      "item": "需人工复核的具体事项",
      "location": "p.4 | S03.2 | Fig. 2",
      "reason": "例如：折线图数值仅在图中展示，正文未给出精确数字"
    }
  ]
}
```

---

## 2. 原文锚点格式约定（Anchor Object）

每条关键笔记、论文卡片字段与知识点条目必须通过 `anchors` 数组回链到 `paragraphs.json`：

```json
{
  "page": 3,
  "section_id": "S02.1",
  "paragraph_id": "P014",
  "figure_or_table": "Table 1",
  "verbatim_quote": "all catalysts were tested at 298 K in 0.5 M H2SO4"
}
```

- `page`（必填，整数）：1-indexed 页码，必须与 `paragraphs.json` 中对应 `paragraph_id` 的 `page` 完全一致。
- `section_id`（必填，字符串）：对应 `paper_outline.json` 中的章节 ID。
- `paragraph_id`（必填，字符串）：对应 `paragraphs.json` 中的段落 ID（如 `P014`）。
- `figure_or_table`（可选，字符串）：涉及图表或公式时填写原文编号（如 `Fig. 2a`、`Table 1`、`Eq. (3)`、`图 1`）。
- `verbatim_quote`（必填，字符串）：长度建议 15–160 字符，必须直接截取自目标段落的**原文逐字片段**（非中文论文保持原文语种），禁止改写或拼接跨段句子。`verify_notes.py` 采用“精确子串 -> 规范化子串 -> 滑窗模糊匹配（默认阈值 0.85）”校验，并在失配时自动全文检索以区分**锚点错位**与**伪造短引**。

---

## 3. 机器可判 vs 人工确认边界

| 维度 | 机器确定性判定（`verify_notes.py`） | 必须人工确认（`human_review_items`） |
|---|---|---|
| **章节骨架** | 原生 H1/H2 召回率、先后顺序、未知章节 ID 检出 | 扫描件或无编号排版导致的标题误切分 |
| **字段与前提** | 7 大必填字段非空、`preconditions` 存在性校验 | 作者隐含未明写的领域默认前提条件 |
| **来源锚点** | `paragraph_id` 存在性、页码/章节一致性、`verbatim_quote` 文本匹配 | 仅存在于矢量图/位图中的曲线数值与显微图像判读 |
| **术语规范** | 重复 `canonical_term`、别名与规范词碰撞、缩写多义冲突 | 跨学科近义词是否应合并（语义等价判断） |
| **公式与数值** | 检出 `(cid:...)` 或 `\ufffd` 乱码页码 | 复杂数学公式符号下标、单位换算与实验复现合理性 |
| **Harbor 契约** | `case_id`、`status` 合法性、`output_contract` 字段齐全、禁止带错标 `success` | 针对特定科研子领域的专业结论深度评估 |

---

## 4. 六类常见异常处置指南

1. **扫描件 / 纯图 PDF**：`parse_paper_structure.py` 检测到平均每页非空白字符 < 40 时标记 `needs_ocr: true`。尝试 `--ocr` 调用 `pdftoppm + tesseract`；若环境无 OCR 工具或识别噪点高，诚实输出 `status: "partial"` 或 `"unverifiable"`，并记录需人工处理的页码区间。
2. **加密或权限受限 PDF**：`diagnostics.is_encrypted == true` 时脚本返回非 0 退出码。禁止猜测内容，直接输出 `status: "blocked"` 的 `result.json` 说明文件受密码/权限保护。
3. **双栏错序 PDF**：脚本优先使用 PyMuPDF（按左右栏 x 坐标重排）或 `pdfplumber` 左右裁剪提取。如遇跨栏表格或浮动图注打断段落，在 `human_review_items` 中标出受影响段落 ID。
4. **图表与公式缺失**：解析器自动扫描 `(cid:\d+)` 与 `\ufffd` 乱码。严禁补造缺失公式或读不出数字的图像数据，统一记入 `unreported_or_uncertain` 与 `human_review_items`。
5. **超长文（>30 页或 >60,000 字符）**：依据 `paper_outline.json["chunk_plan"]` 分块读取与增量写入草稿，优先保证各主要章节覆盖与早期诚实落盘，最后执行全局术语去重与全量锚点核验。
6. **非中文 / 多语种论文**：`verbatim_quote` 与专有术语原词保持原文语种（如英文）以保证 100% 可回溯；总结性字段按任务要求语种（默认中文）撰写，并在 `knowledge_items.aliases` 中同时收录中英文表述。

---

## 5. Harbor 运行契约（`/app/output/result.json`）

Harbor 评测执行时：
- 输入位于 `/input/case.json` 与 `/input/task.md`（以及同目录科研材料）。
- 中间产物放 `/app/work/`，最终交付物放 `/app/output/`。
- `/app/output/result.json` 必须包含：
  - `case_id`（与 `/input/case.json` 一致）
  - `status`（`success` | `partial` | `unverifiable` | `blocked` | `failed`）
  - `sources`（实际读取的输入文件清单及解析后端）
  - `uncertainty`（未报告项、解析警告与人工确认事项）
  - `change_records`（解析、核验与自我修复轮次记录）
  - `/input/case.json` 中 `output_contract` 定义的所有任务字段
  - `artifacts`（指向 `/app/output/paper_card.json` 与 `/app/output/structured_notes.md`）
