---
name: intro-and-related-work-writer
description: >
  学术论文引言（Introduction）与相关工作（Related Work）的高可核验写作与审计 Skill。
  当用户或科研任务要求撰写/改写论文引言、按技术路线分组整理相关工作、从文献局限推导研究空白、
  对齐本文贡献与实验图表、补全或核对引用覆盖与元数据、或交付可直接进入论文且附带证据映射表的
  中英文学术稿件时触发。核心工作流坚持“证据先行、写作与核对分离”，禁止空转套话、按时间流水账拼接、
  悬浮研究空白、无据夸大贡献与幻觉引用。不适用于无事实底稿的纯虚构创意写作或伪造实验/文献数据。
---

# 引言与相关工作写作 Skill（Intro & Related Work Writer）

本 Skill 面向科研论文的 **引言（Introduction）** 与 **相关工作（Related Work）** 写作、改写、引用补全与贡献核对任务，执行**“证据先行、写作与核对分离、确定性脚本审计”**的六步闭环流程，确保成稿同时满足四大核心质量标准：
- **立得住**：研究背景直指具体领域脉络、技术约束与未解决问题，杜绝“近年来受到广泛关注”式空转铺垫。
- **分得清**：相关工作按问题设定、方法路线、数据与评价方式分组比较，准确转述适用条件与局限，严禁逐篇摘要拼接或时间流水账。
- **说得实**：每条研究空白均由已引文献的具体局限或结论冲突严格推出；主观判断显式标注为作者判断。
- **对得上**：每条贡献与本文底稿中的真实方法、图表、指标或章节一一绑定；所有引用键 100% 源自真实文献池，元数据完整可核对。

---

## 目录与内置脚本

所有路径均相对于本 Skill 根目录（Harbor 评测环境下通常挂载于 `/skills/weekly-skill`，执行命令前请先用 `SKILL_DIR` 定位本文件所在目录）：
- `scripts/build_evidence_matrix.py`：解析输入文献（BibTeX / JSON / JSONL / CSV / Markdown / TXT / PDF）与本文实验/方法底稿，抽取真实引用键、元数据与本文可验证证据点，生成 `evidence_matrix_template.json` 与 `paper_claims_inventory.json`。
- `scripts/audit_intro_related_work.py`：确定性质量与可核验性审计脚本，自动检出空转套话、幻觉引用、大段无引用综述、时间流水账、空白推导缺口、贡献越界与 Harbor `result.json` 契约缺漏。
- `scripts/render_manuscript_package.py`：将审核通过的成稿与证据结构渲染为可直接进入论文的 `manuscript.md`、`manuscript.tex`、可独立复核的 `verification_appendix.md` 及合规的 `/app/output/result.json`。
- `references/writing_framework_and_rubric.md`：四要素写作骨架、多维分组模板、五大失败模式对照表、异常处理手册与 Harbor 输出契约说明。
- `examples/minimal_example.md`：最小端到端示意示例（非正式评测案例）。

---

## 标准六步执行流程

> **Harbor 运行约定与预算提醒**：
> - 真实输入位于 `/input/case.json` 与 `/input/task.md`（以及 `/input/` 下随附的论文底稿与文献材料）。务必**读取真实原始文件**，严禁仅凭文件名或领域标签臆测内容。
> - 中间文件一律写入 `/app/work/`；最终可编辑产物与 `result.json` 一律写入 `/app/output/`。
> - 遵循早保存、渐进优化原则：在完成初稿后即保存诚实的中间产物，再执行审计与自我迭代，确保在 64 次模型请求 / 900 秒预算内稳妥交付。

### Step 1：读取任务契约与真实原始材料

1. 完整阅读 `/input/case.json` 与 `/input/task.md`，提取并记录：
   - `case_id`、`output_contract`（最终 `result.json` 必须完整保留所有契约字段）。
   - 目标语言（中文 / 英文 / 双语）、目标期刊或会议风格、引用格式（如 `[1]`、`(Author, Year)`、`\cite{key}`、`[@key]`）、字数/篇幅要求与特殊约束。
   - 输入文件清单：本文方法/实验底稿路径、候选参考文献路径（可能包含 `.bib`、`.json`、`.md`、`.txt`、`.csv` 或 `.pdf`）。
2. 如输入包含 PDF 文件且无纯文本层，优先使用运行环境提供的 `pdftotext`（或 `pdf-text-tool`）抽取真实文本至 `/app/work/extracted/`，禁止编造未读到的内容。
3. 定位 Skill 目录并运行证据抽取脚本：

```bash
SKILL_DIR="$(cd "$(dirname "${SKILL_PATH:-/skills/weekly-skill/SKILL.md}")" && pwd)"
mkdir -p /app/work /app/output

python3 "$SKILL_DIR/scripts/build_evidence_matrix.py" \
  --case-json /input/case.json \
  --task-md /input/task.md \
  --literature /input/references \
  --paper-draft /input/draft \
  --output-dir /app/work
```
（如文献或底稿为单个或多个文件路径，可直接向 `--literature` 和 `--paper-draft` 传入多个路径。）

4. 检查 `/app/work/evidence_matrix_template.json` 中的 `intake_diagnostics` 与 `/app/work/paper_claims_inventory.json`，确认已识别文献总数、关键文献、缺失元数据字段与本文可验证证据点（图表、指标、章节、方法模块）。

---

### Step 2：建立结构化文献证据矩阵与路线分组表

基于 `/app/work/evidence_matrix_template.json` 与逐篇阅读到的真实文献原文/摘要，生成完整填写的 `/app/work/evidence_matrix.json`：

1. **禁止按时间顺序流水账拼接**。必须将文献按至少 **2 个及以上**清晰的技术维度归入 `route_groups`（例如：按问题设定、方法路线、建模假设、数据与评价方式分组）。
2. 对文献池中每篇纳入综述的文献，准确填写以下字段（仅依据实际材料，缺失处标注 `"[待核实: 材料未提供]"` 并在 `uncertainty` 中记录）：
   - `route_group`：所属路线分组 ID。
   - `problem_setting`：解决的具体问题与场景假设。
   - `method_route`：核心方法与技术机制。
   - `data_and_evaluation`：使用的数据集、实验设定与评价指标。
   - `core_conclusion`：原文核心结论（忠实转述，不篡改数字与条件）。
   - `applicability_conditions`：适用边界或前提条件。
   - `limitation`：该方法在原文献中暴露或经跨文献对比显现的具体局限。
3. 在 `route_groups` 中总结每条路线的共同优势、核心取舍（trade-offs）与代表性文献键列表 `cite_keys`。

---

### Step 3：建立研究空白推导链（Gap Derivation Chain）

在 `/app/work/evidence_matrix.json` 的 `gap_derivation_chain` 字段中，逐条构造研究空白：

- 每条空白必须包含：
  - `gap_id`（如 `G1`, `G2`）
  - `gap_statement`：清晰、可检验的研究空白陈述
  - `supporting_cite_keys`：至少 **1 篇**（跨文献冲突或共性局限建议 >=2 篇）存在于 `literature_pool` 中的真实引用键
  - `derived_from_limitation`：明确说明该空白如何由上述文献的具体局限、未覆盖场景或相互冲突的结论推出
  - `addressed_by_method`：说明本文哪个具体方法模块或实验设计针对性地填补该空白
  - `is_author_judgment`：若包含超出文献明示范围的推论，设为 `true` 并在正文中显式标注为作者判断
- **严禁悬浮空白**：若某条拟写空白无法在输入文献中找到支撑，必须删除或降级为 `uncertainty` 中的待核查项，绝不强行写进正文。

---

### Step 4：建立贡献-证据对照表（Contribution-Evidence Alignment）

在 `/app/work/evidence_matrix.json` 的 `contribution_alignment` 字段中，逐条构造本文贡献：

- 每条贡献必须包含：
  - `contribution_id`（如 `C1`, `C2`, `C3`）
  - `contribution_statement`：精炼、可核对的贡献陈述（避免“首次彻底解决”“全面超越所有方法”等绝对化夸大词）
  - `evidence_ids`：至少 **1 个**真实存在于 `/app/work/paper_claims_inventory.json` 中的证据编号（如 `E01`, `E04`，对应本文实际图表、指标、章节或方法模块）
  - `evidence_summary`：简述对应图表/实验结果的具体数字或内容（与底稿完全一致）
  - `scope_boundary`：明确该贡献的适用条件与实验边界（如在何种数据集/规模/设定下成立）
- **严禁越界贡献**：底稿中未报告的指标提升、未做过的对比实验、未验证的泛化场景一律不得写入贡献条目。

---

### Step 5：起草结构承接严密的引言与相关工作

参照 `references/writing_framework_and_rubric.md` 的四要素骨架，按目标语言、受众与引用格式起草 `/app/work/draft_manuscript.md`：

1. **引言（Introduction）**——严格遵循 `研究背景 -> 现有工作脉络与具体局限 -> 研究空白 -> 本文方法与可核对贡献` 四段式承接：
   - **开篇立得住**：第一句即切入具体科学/工程问题、核心指标或真实技术约束，并锚定具体文献或事实依据；严禁出现无引用支撑的“近年来受到了广泛关注 / In recent years, X has attracted widespread attention”类空转句。
   - **空白说得实**：自然承接既有路线的共性瓶颈或冲突，引出 `gap_derivation_chain` 中的研究空白；非文献直接给出的判断显式注明（如“据此我们判断 / Based on this contrast, we argue that...”）。
   - **贡献对得上**：概述本文方法如何精准回应上述空白，并以编号条目列出 `contribution_alignment` 中的贡献，每条内嵌可核对的章节/图表/实验范围指引，不夸大适用边界。
2. **相关工作（Related Work）**——严格按 `route_groups` 分组组织：
   - 为每条技术路线设置明确的子标题（如 `### 2.1 ...`、`### 2.2 ...`）。
   - 在同一比较维度（问题设定、方法机制、数据与评价、适用条件与局限）上横向对比组内代表工作，所有事实转述与数字均将引用直接落在具体论断处。
   - 在相关工作末尾以简短小结收束各路线共同取舍，并与本文定位形成清晰对照。
3. **引用格式统一**：
   - 草稿阶段建议统一使用 `[@cite_key]`（或与任务指定的 `\cite{cite_key}` / `[1]` 保持一致），确保每个引用键均可与 `literature_pool` 精确匹配。

---

### Step 6：确定性审计、自我迭代与合规打包

1. 运行审计脚本对初稿与证据矩阵进行确定性核验：

```bash
python3 "$SKILL_DIR/scripts/audit_intro_related_work.py" \
  --manuscript /app/work/draft_manuscript.md \
  --evidence-matrix /app/work/evidence_matrix.json \
  --claims-inventory /app/work/paper_claims_inventory.json \
  --case-json /input/case.json \
  --output /app/work/audit_report.json
```

2. 阅读 `/app/work/audit_report.json` 中的 `errors`、`warnings` 与 `fix_suggestions`：
   - 若存在任何阻塞性错误（空转套话、幻觉引用、大段无引用综述、时间流水账、空白无引用支撑、贡献无证据绑定、越界夸大或数字不符），逐条定点修改 `/app/work/draft_manuscript.md` 或 `/app/work/evidence_matrix.json`，并记录到 `change_records`。
   - 重新运行 `audit_intro_related_work.py` 直至 `passed: true`（或所有无法由材料解决的缺口已诚实转入 `uncertainty` 与 `human_review_items`）。
3. 运行渲染脚本生成最终交付包与合规 `/app/output/result.json`：

```bash
python3 "$SKILL_DIR/scripts/render_manuscript_package.py" \
  --manuscript /app/work/draft_manuscript.md \
  --evidence-matrix /app/work/evidence_matrix.json \
  --claims-inventory /app/work/paper_claims_inventory.json \
  --audit-report /app/work/audit_report.json \
  --case-json /input/case.json \
  --output-dir /app/output \
  --citation-style bracket \
  --language zh
```
（按任务要求将 `--citation-style` 调整为 `bracket` / `author_year` / `latex`，将 `--language` 调整为 `zh` / `en`。）

4. **最终契约复检**：再次调用 `audit_intro_related_work.py --result-json /app/output/result.json --case-json /input/case.json --strict` 验证最终 `/app/output/result.json` 与全部产物 100% 满足 Harbor 契约。

---

## 异常处理与边界策略

详细处置表见 `references/writing_framework_and_rubric.md`，核心原则如下：
- **文献库为空或极少（<2 篇）**：不虚构任何参考文献；基于本文底稿起草引言骨架，将相关工作标记为 `[待补充文献]`，输出 `status: "partial"` 并在 `uncertainty` 与 `human_review_items` 中列出所需补充的文献方向。
- **引用查不到原文或元数据不全（缺作者/年份/来源）**：保留已有信息，严禁补造 DOI/页码/期刊名；在参考文献表与 `human_review_items` 中显式标注缺失字段。
- **本文实验/方法底稿缺失或数据不完整**：仅基于已有方法框架撰写结构化贡献占位，绝不编造实验指标或提升幅度，`status` 设为 `"partial"` 或 `"needs_human_review"`。
- **目标期刊格式或语言未指定**：默认沿用输入底稿主语言，采用通用学术标准格式（Markdown + LaTeX 双输出、数字方括号引用），并在 `uncertainty` 中提示作者按目标期刊模板微调。
- **研究空白缺乏文献依据**：拒绝写入无依据空白，向作者明确标注需补充对比文献的具体维度。
