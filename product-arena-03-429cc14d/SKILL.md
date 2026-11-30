---
name: reference-and-citation-manager
description: End-to-end academic reference and citation management workflow for manuscripts (Markdown, TXT, LaTeX) and multi-format reference libraries (BibTeX, RIS, CSL-JSON, CNKI, plain text). Use when inserting claim-level citations, deduplicating multi-source libraries with explainable rules, renumbering in-text citations and bibliography lists bidirectionally (numeric, author-year, LaTeX), converting between GB/T 7714-2015, APA 7th, IEEE, and BibTeX, or auditing citation consistency, metadata completeness, and claim-evidence alignment.
---

# Reference & Citation Manager (`reference-and-citation-manager`)

## 1. 适用范围与能力边界

本 Skill 面向学术写作中的全链路参考文献与引用管理，围绕四大核心质量目标构建确定性可复核流水线：
- **挂得对（论断级定位）**：将引用精确插入需要来源支撑的论断句/数据点，支持一句多引与多句一引，避免笼统堆放在段尾或图表注旁。
- **编得顺（双向连锁重排）**：插入、删除、调序或合并章节后，同步重排正文、图表注与附录中的引用编号及文末参考文献列表，支持顺序编码制（含连续区间压缩如 `[1-3]`、`[1,4]`）、著者-出版年制与 LaTeX `\cite{}`。
- **收得净（可解释多源去重）**：解析 `.bib` / `.ris` / `.json`（CSL-JSON）/ CNKI 导出 / 纯文本条目，通过 DOI 精确匹配、arXiv/预印本与正式版关联、规范化标题相似度与第一作者+年份交叉校验执行归并；对同名作者不同年份文献、疑似预印本冲突或中英文变体严格标注 `needs_human_review`，绝不强行误合并。
- **对得上（来源与一致性审计）**：确定性检验正文-文末 100% 双向闭环（零孤儿引用、零未引条目、零断号/重号）、必填元数据与 DOI 规范性、论断-文献支撑映射及证据不足项标注。

**能力边界与诚实原则**：
- 所有输出严格以 `/input/` 下的真实稿件、文献库与原论文为事实依据，严禁编造文献、补造不存在的 DOI/页码或虚构实验结论。
- 对缺失字段、DOI 格式异常、条目歧义或正文论断缺少文献支撑之处，必须明确标注 `needs_human_review` 或 `insufficient_evidence`，保留可编辑产物。

---

## 2. 标准执行流程（Harbor 运行时与通用 CLI）

> 脚本根目录为本 Skill 安装路径下的 `scripts/`（Harbor 评测环境通常位于 `/skills/weekly-skill/scripts/`；本地调用时使用相对 Skill 目录路径）。工作中间产物放在 `/app/work/`，最终可编辑产物与 `result.json` 输出到 `/app/output/`。

### Step 1：读取输入与任务契约
1. 读取 `/input/case.json` 与 `/input/task.md`（若在本地运行，读取用户指定的稿件与文献库路径）。
2. 提取关键约束：`case_id`、`output_contract` 必需字段、目标引用规范（`gbt7714` / `apa7` / `ieee` / `bibtex`）、引用制式（顺序编码制 / 著者-出版年制 / LaTeX）、受众与文体要求，以及所有实际输入文件路径（稿件、文献库、原论文 PDF 等）。
3. 若存在 PDF 原论文或附件，必须先读取真实文本内容再做论断核验，不得仅凭文件名或摘要猜测。
4. 建议尽早将初步解析结果与阶段性产物落盘至 `/app/work/`，避免预算耗尽前无输出。

### Step 2：多格式文献库解析与可解释去重
运行 `scripts/parse_and_dedupe_refs.py`：
```bash
python3 scripts/parse_and_dedupe_refs.py \
  --inputs /input/refs.bib /input/cnki_export.txt \
  --out-refs /app/work/deduped_refs.json \
  --out-log /app/work/merge_log.json
```
- **产物**：
  - `deduped_refs.json`：规范化去重文献库与 `key_alias_map`（将所有旧 cite key、原序号及被合并预印本键映射到唯一 `ref_XXX`）。
  - `merge_log.json`：逐条记录合并规则（`merge_exact_doi` / `merge_exact_arxiv` / `merge_preprint_to_published` / `merge_title_author_year`）、字段补齐决策、`needs_human_review` 疑似冲突项与 `kept_separate_guards`（防同名作者误合并记录）。
- **人工复核规则**：检查 `merge_log.json` 中的 `needs_human_review` 列表；若任务未提供额外原文证据以消歧，保留分离状态并在最终报告的 `uncertainty` 中显式列出。

### Step 3：论断级引用插入、定位与语义核对
针对需要“插入引用”或“核验正文论断与文献匹配度”的任务：
1. 逐段扫描稿件中的事实陈述、定量数据、方法来源与比较结论，识别需要文献支撑的句子。
2. 依据 `deduped_refs.json` 与原始论文材料，将对应规范键（如 `[ref_003]` 或 `[@smith2023]`）精确插入到**论断句末尾（句号前）或具体子句处**，而非整段末尾；处理一句多引（`[ref_001, ref_004]`）与多句一引。
3. 生成 `/app/work/claims_map.json`，逐条记录每个论断的映射与核验状态：
   ```json
   {
     "claims": [
       {
         "claim_id": "C01",
         "location": "Section 2, line 14",
         "sentence": "原文论断句...",
         "cited_refs": ["ref_001"],
         "support_status": "supported",
         "rationale": "与 ref_001 摘要/结果中披露的指标一致。"
       }
     ]
   }
   ```
   `support_status` 取值：`supported` | `partial` | `insufficient_evidence` | `mismatch` | `needs_human_review`。对于缺少文献支撑或与原文结论冲突的句子，明确标记 `insufficient_evidence` 或 `mismatch`，并在稿件注释或审计报告中提示。

### Step 4：正文编号连锁重排与多规范格式化
运行 `scripts/sync_and_format_citations.py`（依据任务要求选择 `--style`：`gbt7714` / `apa7` / `ieee` / `bibtex`）：
```bash
python3 scripts/sync_and_format_citations.py \
  --manuscript /app/work/manuscript_inserted.md \
  --refs /app/work/deduped_refs.json \
  --style gbt7714 \
  --out-manuscript /app/output/manuscript_synced.md \
  --out-bibliography /app/output/references_formatted.md \
  --out-report /app/work/sync_report.json
```
- **关键特性**：
  - 自动按正文首次出现顺序（涵盖正文、图表注与附录，跳过原参考文献区）重排编号，压缩连续区间（如 `[1,2,3]` -> `[1-3]`，`[1,4]` 保持 `[1,4]`）。
  - 自动通过 `key_alias_map` 将被去重合并的旧键（如预印本键与正式版键）折叠为同一新编号。
  - 若目标为 `apa7`，自动将正文引用转换为著者-出版年制（如 `(Smith et al., 2023)`、`(张三等, 2022)`），并为同作者同年文献追加 `a`/`b` 消歧后缀，文末按第一作者姓氏字母排序。
  - 若目标为 `bibtex` 或 LaTeX 稿件，可用 `--citation-mode latex` 同步更新 `\cite{}` 键名并输出规范 `.bib`。
  - 格式细则与字段映射表详见 `references/citation_styles_and_rules.md`。

### Step 5：确定性一致性、元数据与 Harbor 契约审计
运行 `scripts/audit_citations.py`：
```bash
python3 scripts/audit_citations.py \
  --manuscript /app/output/manuscript_synced.md \
  --bibliography /app/output/references_formatted.md \
  --refs /app/work/deduped_refs.json \
  --merge-log /app/work/merge_log.json \
  --sync-report /app/work/sync_report.json \
  --claims /app/work/claims_map.json \
  --result-json /app/output/result.json \
  --case-json /input/case.json \
  --out-audit /app/output/audit_report.json \
  --out-markdown /app/output/audit_report.md
```
- 若 `bidirectional_closure.passed` 为 `false`（存在孤儿引用、断号、重号、未引条目），立即定位 `sync_report.json` 与原稿并修正后重新运行 Step 4–5，直至双向闭环通过（或将无法消解的真缺失条目诚实记录到 `uncertainty`）。

### Step 6：组装 `/app/output/result.json` 与最终交付
在 `/app/output/` 下保留全部可继续编辑产物：
- 同步更新后的可编辑稿件（如 `manuscript_synced.md` / `.tex` / `.txt`）
- 同步格式化后的参考文献表（如 `references_formatted.md` / `.bib`）
- 去重日志、重排变更表与核验报告（`merge_log.json`、`sync_report.json`、`audit_report.json`、`audit_report.md`）
- 符合 Harbor 契约的 `/app/output/result.json`：必须包含 `case_id`、原始 `output_contract` 要求的全部字段、诚实的 `status`（`completed` / `partial` / `failed`）、`outputs`（成品路径列表）、`sources`（原始稿件与文献库快照映射）、`changes`（去重与重排改动摘要）以及 `uncertainty`（缺失字段、疑似重复待确认项、证据不足论断与异常说明）。
- 若输出包含 Office 文档（`.docx`）或排版文档，按 Harbor 约定渲染 PDF/PNG 预览以便复核。

---

## 3. 异常处置速查

| 异常情形 | 检测方式 | 处置策略 |
|---|---|---|
| 文献库字段缺失（缺卷期页/年份/作者） | `parse_and_dedupe_refs.py` 的 `missing_fields` 与 `audit_citations.py` | 保留原记录、按规范降级输出占位（如 `n.d.`），在 `audit_report` 与 `uncertainty` 中逐条列出，绝不编造 |
| DOI 格式错误或解析失败 | `audit_citations.py` 正则校验 `^10\.\d{4,9}/...` | 标记 `invalid_doi`，不擅自篡改原字符串，提醒人工核对 |
| 同名作者不同年份/疑似预印本冲突 | `parse_and_dedupe_refs.py` 反误合并守卫 | 保持两条独立记录，写入 `needs_human_review` 或 `kept_separate_guards` |
| 正文孤儿引用（引用了库中不存在的键） | `sync_and_format_citations.py` 标记 `?token` 并写入 `orphan_citations` | 审计报告标红，要求人工补充文献条目或删除无效引用 |
| 编码非 UTF-8（如 GBK/GB18030 的 CNKI 导出） | `parse_and_dedupe_refs.py` 自动降级 `gb18030` | 正常解析并记录 `parse_warnings`，统一输出 UTF-8 |
| 文件损坏或不支持的格式 | 脚本返回清晰错误与警告 | 保存已完成的部分产物，`result.json` 标记 `status: "partial"` 或 `"failed"` 并如实说明限制 |
