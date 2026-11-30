# 参考文献格式规范、去重判据与 Harbor 契约参考

本文档作为 `reference-and-citation-manager` Skill 的权威规则手册，供 Agent 与用户核查格式转换、去重决策、异常处置与 Harbor 输出契约。

---

## 1. 四大目标规范格式映射表

### 1.1 GB/T 7714-2015（顺序编码制为主）
- **文献类型标识**：
  - 期刊文章：`[J]`（联机期刊 `[J/OL]`）
  - 会议论文集析出文献：`[C]`
  - 专著/图书：`[M]`
  - 学位论文：`[D]`
  - 科技报告：`[R]`
  - 预印本/电子公告/网页：`[EB/OL]`
  - 其他未说明类型：`[Z]`
- **作者著录规则**：
  - 不超过 3 位作者全部列出，逗号分隔；超过 3 位作者仅列前 3 位，中文文献加 `, 等`，英文文献加 `, et al`。
  - 英文作者姓全大写、名取首字母不加缩写点（如 `SMITH J, DOE A`）；中文作者保留全名（如 `张三, 李四`）。
- **标点与模板**：
  - 期刊：`[序号] 主要责任者. 题名[J]. 刊名, 出版年, 卷(期): 起止页码. DOI:xxx.`
  - 会议：`[序号] 主要责任者. 题名[C]. //会议录名. 出版地: 出版者, 出版年: 起止页码.`
  - 专著：`[序号] 主要责任者. 题名[M]. 出版地: 出版者, 出版年: 页码.`
  - 预印本/联机：`[序号] 主要责任者. 题名[EB/OL]. 来源, 年份[引用日期]. URL. DOI:xxx.`
- **正文编号规则**：
  - 按正文（含图表注与附录）首次出现顺序从 `[1]` 连续编号。
  - 连续 3 篇及以上压缩为区间（如 `[1,2,3]` → `[1-3]`，`[1,2,3,5]` → `[1-3,5]`）；2 篇不压缩为连字符（`[1,2]`）。

### 1.2 APA 7th Edition（著者-出版年制）
- **正文引用**：
  - 1 位作者：`(Smith, 2023)` / `(张三, 2023)`
  - 2 位作者：`(Smith & Jones, 2023)` / `(张三和李四, 2023)`
  - 3 位及以上作者：`(Smith et al., 2023)` / `(张三等, 2023)`
  - 同作者同年多篇自动加后缀 `a`、`b` 区分（如 `2023a`、`2023b`）。
- **文末列表排序与模板**：
  - 按第一作者姓氏字母顺序升序排列，再按出版年升序排列。
  - 作者最多列 20 位，末位前加 `, & `；超过 20 位列前 19 位加 `, . . . ` 及末位作者。
  - 期刊：`Surname, F. M., & Surname, F. M. (Year). Title. *Journal Name*, *Volume*(Issue), pages. https://doi.org/xxx`
  - 会议：`Author, A. A. (Year). Title. In *Conference Proceedings* (pp. pages). Publisher. https://doi.org/xxx`

### 1.3 IEEE（顺序编码制）
- **作者著录**：名缩写加点在前、姓在后（`F. M. Surname`）；2 位用 `and`，3–6 位末位前用 `, and `，超过 6 位用 `F. M. Surname et al.`。
- **期刊模板**：`[N] F. M. Surname and F. M. Surname, "Title," *Journal*, vol. X, no. Y, pp. Z-W, Year. doi: xxx.`

### 1.4 BibTeX（LaTeX 生态）
- **类型映射**：`journal -> @article`、`conference -> @inproceedings`、`book -> @book`、`thesis -> @phdthesis`、`report -> @techreport`、`preprint/web/other -> @misc`。
- **页码规范**：单连字符 `-` 自动转为 BibTeX 双连字符 `--`；题名采用双花括号 `{{...}}` 保护专有名词大小写。

---

## 2. 文献去重可解释判据表

`scripts/parse_and_dedupe_refs.py` 按以下优先级执行成对评估，并在 `merge_log.json` 中输出完整证据信号（`doi_match`、`arxiv_match`、`title_similarity`、`first_author_match`、`author_jaccard`、`year_diff`、`preprint_flags`）：

| 优先级 | 判据代码 | 触发条件 | 动作 | 主记录选择策略 |
|---|---|---|---|---|
| 1 | `merge_exact_doi` | 规范化 DOI 非空且完全一致 | **自动合并** | 优先保留正式版及字段更完整者，合并全部 `cite_keys` 与缺失字段 |
| 2 | `merge_exact_arxiv` | 规范化 arXiv ID 非空且一致 | **自动合并** | 同上 |
| 3 | `merge_preprint_to_published` | 一条为预印本、一条为正式版；标题相似度 ≥ 0.95 且第一作者匹配（或作者 Jaccard ≥ 0.5）且年份差 ≤ 2 | **自动合并** | 强制以**正式版为主记录**，原预印本信息归档至 `merged_preprint_version`，所有预印本 cite key 映射至正式版 |
| 4 | `review_suspected_preprint_published` | 一条为预印本、一条为正式版；标题相似度 0.78–0.95 或年份差 > 2 | **不强行合并**，写入 `needs_human_review` | 保持两条独立，交由人工确认 |
| 5 | `review_conflicting_dois` | 两条正式版 DOI 不同，但标题相似度 ≥ 0.95 且第一作者匹配 | **不强行合并**，写入 `needs_human_review` | 防止合并勘误版、续篇或数据库错标条目 |
| 6 | `merge_title_author_year` | 无冲突 DOI；标题相似度 ≥ 0.86 且第一作者匹配且年份一致 | **自动合并** | 保留字段更完整者并补齐缺失字段 |
| 7 | `review_possible_bilingual_duplicate` | 第一作者匹配 + 同年份 + 一中一英不同语种 | **不强行合并**，写入 `needs_human_review` | 提醒人工核查是否为双语版/译文重复 |
| 8 | `guard_same_author_different_work` | 第一作者匹配但年份不同或 DOI/题名明显不同 | **显式隔离**，写入 `kept_separate_guards` | 证明防误合并守卫生效，严防合并同名作者不同文献 |

---

## 3. 异常处置指南

1. **缺失必填字段**：期刊缺 `venue`/`volume`/`pages`（且无 DOI）、专著缺 `publisher`、任意条目缺 `authors`/`title`/`year` 时，不编造数据；记录到 `missing_fields` 与 `audit_report.json`。
2. **DOI 规范性异常**：不匹配 `^10\.\d{4,9}/[-._;()/:A-Za-z0-9]+$` 的 DOI 标为 `invalid_doi`，保留原始值供人工核查。
3. **正文孤儿引用**：若稿件中出现文献库不存在的编号或键（如 `[99]`、`[@missing2024]`），`sync_and_format_citations.py` 在正文中标注 `[?99]` 并写入 `orphan_citations`，`audit_citations.py` 判定双向闭环失败。
4. **编码异常**：CNKI 导出文件常见 GBK/GB18030 或 UTF-8 BOM 编码；解析器自动按 `utf-8-sig` → `gb18030` 尝试读取，记录警告并统一输出 UTF-8。

---

## 4. Harbor `result.json` 契约说明

在 Harbor 评测环境中，最终 `/app/output/result.json` 须包含以下核心结构（同时兼容 `/input/case.json` 中 `output_contract` 指定的任何附加字段）：

```json
{
  "case_id": "<exact case_id from /input/case.json>",
  "status": "completed",
  "target_style": "gbt7714",
  "outputs": {
    "editable_manuscript": "/app/output/manuscript_synced.md",
    "formatted_bibliography": "/app/output/references_formatted.md",
    "merge_log": "/app/output/merge_log.json",
    "sync_report": "/app/output/sync_report.json",
    "audit_report": "/app/output/audit_report.json"
  },
  "sources": [
    {"path": "/input/manuscript.md", "role": "source_manuscript"},
    {"path": "/input/refs.bib", "role": "reference_library"}
  ],
  "changes": {
    "raw_references": 12,
    "deduped_references": 9,
    "merged_pairs": 3,
    "renumbered_citations": 15
  },
  "uncertainty": {
    "needs_human_review": [],
    "metadata_issues": [],
    "insufficient_evidence_claims": [],
    "limitations": []
  }
}
```
- `status` 必须诚实反映执行结果：全部闭环通过且产物齐备为 `completed`；存在无法自动消解的缺口或部分步骤受阻为 `partial`；关键输入损坏无法执行为 `failed`。
