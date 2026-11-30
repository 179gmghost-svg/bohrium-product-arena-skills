# 文献知识图谱 Schema、跨篇对齐与防误合并规范

本参考规范供 `literature-knowledge-graph` Skill 的实体抽取、关系约束、跨篇对齐、JATS 定位绑定、增量更新与 Harbor 输出交付使用。

## 1. 实体类型受控词表（Entity Types）

每个节点必须从下列受控类型中选择 `entity_type`，禁止凭常识补造原文未出现的实体：

| `entity_type` | 定义与范围 | 跨篇合并风险等级 |
|---|---|---|
| `concept` | 通用科研概念、物理/化学/生物现象或理论机制 | 中（需语义一致） |
| `method` | 算法、实验技术、表征手段或分析流程（如 XRD、DFT、Transformer） | 中（仅通用方法名可对齐，具体变体/参数实例不可合并） |
| `material` | 通用材料类别或化学物质名称（如石墨烯、LiFePO4） | 高（通用化学式可作上位概念，具体合成批次/样品禁止合并） |
| `sample` | 特定论文中的物理样品、合成批次、受试者队列或临床样本 | **极高（默认禁止跨篇合并）** |
| `dataset` | 基准数据集、数据库或特定划分/子集 | **高（仅明确指向同一公开版本基准时可合并，自建数据集禁止合并）** |
| `model_instance` | 特定训练权重、超参数配置、架构变体或实验装置实例 | **极高（默认禁止跨篇合并）** |
| `experimental_condition` | 温度、压力、溶剂、载荷、训练步数、评估协议等具体实验条件 | **极高（禁止跨篇合并为同一结论条件）** |
| `task` | 科研任务、预测目标或应用场景 | 中 |
| `metric` | 评价指标、物理量或统计量（如 F1、比容量、p-value） | 低-中（需量纲与定义一致） |
| `finding` | 论文得出的具体定量或定性结论、观察结果 | **极高（禁止跨篇合并不同论文的数值结果）** |
| `researcher` | 论文作者或被引研究者 | 中（需注意同名消歧，优先结合机构/DOI） |
| `paper` | 文献本身（每个独立 `source_id` 对应唯一 `paper` 节点） | **严禁合并不同独立论文** |

## 2. 关系类型受控词表与方向性（Relation Types）

每条有向边 `(source_node_id -> target_node_id)` 必须使用以下受控 `relation_type`，禁止将单纯共现、综述转述或模型推测写成直接实验证据：

| `relation_type` | 方向语义 (`source -> target`) | 必填属性要求 |
|---|---|---|
| `uses` | 论文/方法/实验 使用了 某材料、方法、数据集或工具 | `evidence`、`attribution_type` |
| `compares` | 方法A/样品A 与 方法B/样品B 进行对比（须注明对比维度/条件） | `conditions`、`evidence` |
| `outperforms` | 方法A/样品A 在特定指标和条件下优于 方法B/样品B | `conditions`、`metric`（建议）、`evidence` |
| `underperforms` | 方法A/样品A 在特定指标和条件下劣于 方法B/样品B | `conditions`、`evidence` |
| `supports` | 某发现/证据 支持 某假设、理论或另一发现 | `evidence`、`evidence_strength` |
| `contradicts` | 某发现/结论 与 另一发现/结论 存在直接冲突或矛盾 | `conflict_scope`、`evidence` |
| `measured_by` | 某材料/样品/方法 的性能由 某指标 衡量 | `value`（如有）、`conditions`、`evidence` |
| `evaluated_on` | 某方法/模型 在 某数据集/任务 上评估 | `conditions`、`evidence` |
| `reported_in` | 某实体/发现 报告于 某独立论文 (`paper` 节点) | `source_id`、`paragraph_id`、`quote` |
| `derived_from` | 某样品/方法/数据集 衍生自或改进自 另一实体 | `evidence` |
| `part_of` | 某组件/子步骤/子集 属于 某系统/流程/整体 | `evidence` |
| `causes` | 明确因果机制（须原文明确陈述因果，不可用相关性冒充） | `conditions`、`evidence` |
| `correlates_with` | 统计相关或趋势伴随（非因果） | `conditions`、`evidence` |
| `cites_claim` | 作者转述他人文献的观点（必须与作者自述严格区分） | `attribution_type: "cited_literature"` |
| `applies_to` | 某方法/模型/结论 适用于 某任务或对象 | `conditions`、`evidence` |
| `conditioned_on` | 某发现或指标结果 依赖于 特定实验条件 | `evidence` |

### 归因类型 (`attribution_type`) 与证据强度 (`evidence_strength`)
- `attribution_type`：
  - `author_claim`：当前论文作者基于本文实验/分析直接得出的陈述。
  - `cited_literature`：当前论文在引言/讨论中转述的他人文献结论（绝不可与本文实验结果混淆）。
  - `hypothesis`：作者提出的推测、假设或未来工作设想。
- `evidence_strength`：
  - `direct`：原文段落明确陈述该实体或关系。
  - `indirect`：需结合同篇相邻段落（均须列出证据）才能完整确认适用条件。
  - 禁止使用无原文依据的 `inferred` 或模型常识补全作为正式边。

## 3. 跨篇对齐与禁止误合并判据（Alignment & Anti-False-Merge）

### 3.1 允许合并的条件（写入 `merge_decisions`）
仅当同时满足以下条件时，才可将不同论文中的表述合并为同一规范节点（canonical node），并在 `merge_decisions` 中记录依据：
1. 跨篇来源独立：涉及至少两篇不同的真实独立论文（`source_id` 不同，且 `doi` 与 `source_hash` 均不同；**同篇的 JSON/Markdown/XML 多格式文件绝不算跨篇证据**）。
2. 实体层级匹配：属于通用概念（`concept`）、通用方法族（`method`）、通用评价指标（`metric`）、通用任务（`task`）或明确相同版本公开基准（`dataset`）。
3. 语义等价证据：两篇论文的原文短引均明确支持该全称/简称、大小写或别名指向同一抽象对象。
4. 保留来源隔离：合并后的规范节点必须在 `mentions` 中按 `source_id` 分别记录各自论文的原表述、位置与短引；与具体实验条件、样品、数值结果相连的边必须保留各篇独立的 `source_id` 与条件节点，**绝不把两篇的条件、样本和数值结果合成一个结论**。

### 3.2 禁止合并的条件（必须写入 `do_not_merge_conflicts`）
出现以下任一情形时，**必须保持独立节点**（建议在节点 ID 中带上论文前缀如 `p1_sample_...`、`p2_sample_...`），并在 `do_not_merge_conflicts` 中显式记录：
1. **同名不同物理对象**：两篇都提到相同通用材料/方法术语（例如都使用 "TiO2"、"PBMC"、"BERT"、"XRD"、"对照组"），但分别对应各自的物理样品、制备批次、细胞系/患者队列、训练权重实例或仪器配置。
2. **同名不同实验条件**：相同方法或材料在不同温度、pH、溶剂、剂量、数据集划分或评估协议下运行。
3. **同名缩写歧义（Homonym/Acronym Collision）**：同一缩写在不同论文中含义不同（例如 "PC" 在一篇指 Polycarbonate，另一篇指 Principal Component）。
4. **数值或结论冲突**：两篇论文对同一指标测得不同数值或得出相反方向结论，必须通过独立 `finding` 节点 + `contradicts` 边表达，禁止平均化或强行合并。

## 4. JATS 段落定位、元数据隔离与 XML 核对规范

1. **严格元数据隔离**：
   - `corpus-manifest.json` 列出每篇独立论文的 `source_id`、`doi`、`title`、`authors`、`source_hash`、`license`。
   - 输入顶层（如 `case.json` 或根级字段）的 `doi`/`title`/`authors` 属于第一篇（`primary`），**严禁套用到第二篇（`secondary`）或后续论文**。
2. **位置标识与禁止伪造页码**：
   - 组织方提供的 `material.json`、`primary-material.json`、`secondary-material.json` 使用的是 **JATS 段落 ID**（例如 `p001`、`sec2-p3`、`abs-p1` 等），其 `location_type` 必须标注为 `jats_paragraph_id`。
   - **本数据包不含原 PDF 页码，严禁将自建页码 `1` 或推断页码标注为 `pdf_page` 或称作“原 PDF 页”**。
3. **线性化公式与 XML 核对**：
   - 正文 JSON 中的行内公式、上下标可能被线性化（例如 `H2O`、`CO2`、`x2`、`10-3`）。
   - `ingest_corpus.py` 自动解析 `secondary-publisher.xml`（及任何附带的 JATS XML）中的 `<sub>`、`<sup>`、`<inline-formula>`、`<disp-formula>`、`<tex-math>`，供实体抽取与校验阶段核对符号与量纲。
4. **未提供数据的诚实边界**：
   - 不提供图像像素、补充附件、底层临床或实验原始数据表时，**严禁推测或反推未报告数值**；须在 `unreported` 与查询的 `undetermined_or_missing` 字段中明确声明。
   - 若单篇论文内部出现前后数据不一致或自我矛盾，须如实保留在 `intra_source_conflicts` 中，不得静默“修正”。

## 5. 增量更新协议（Incremental Update Protocol）

当新论文（例如第 3 篇论文）加入已有图谱 `kg.json` 时：
1. **ID 不可变原则**：既有图谱中所有节点的 `id` 必须原样保留，不得重新编号或覆盖。
2. **变更日志 (`change_records`)**：必须显式记录：
   - `added_sources`：新增的独立 `source_id` 及其元数据。
   - `preserved_node_ids`：保留未变的既有节点 ID 数量与列表摘要。
   - `added_nodes` / `added_edges`：新论文引入的新节点与新边。
   - `updated_merges`：新论文与既有规范节点产生的有依据合并（追加至 `merge_decisions` 与节点 `mentions`）。
   - `new_conflicts`：新论文引入的 `do_not_merge_conflicts` 或 `contradicts` 边。

## 6. Harbor 运行时契约映射

- 输入路径：`/input/case.json`、`/input/task.md` 及 `/input/` 下的语料文件（`corpus-manifest.json`、`material.json`、`primary-material.json`、`secondary-material.json`、`secondary-publisher.xml` 等）。
- 工作目录：`/app/work/`（存放 `corpus_index.json`、中间抽取草稿 `kg_draft.json`、校验日志等）。
- 最终输出目录：`/app/output/`：
  - `result.json`：包含 `case_id`、原始 `output_contract` 所有字段、`status`（`success` / `partial` / `undetermined` / `failed`）、`sources`、`kg_summary`、`merge_decisions`、`do_not_merge_conflicts`、`queries`（至少 3 个真实执行的查询结果）、`uncertainty`（包含 `unreported`、`intra_source_conflicts`、`limitations`）、`change_records` 与产物路径索引。
  - `kg.json`：完整结构化知识图谱。
  - `kg.graphml`：标准 GraphML 图谱文件（可用 Gephi/Cytoscape/NetworkX 打开）。
  - `kg.jsonld`：JSON-LD 语义图谱文件。
  - `kg_overview.mmd`：Mermaid 可视化子图源码。
  - `query_results.json` 与 `query_results.md`：真实图谱查询结果及证据溯源报告。
  - `validation_report.json`：确定性校验审计报告。
