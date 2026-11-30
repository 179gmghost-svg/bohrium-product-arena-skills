# 最小端到端调用示例

> **示意示例（非正式评测案例）**：本文件仅用于演示 `intro-and-related-work-writer` Skill 的输入接口、脚本调用命令、证据结构与输出样式，全部输入材料与数字均为教学示意，不代表也不替代 Bohrium Product Arena 平台正式评测案例。

---

## 1. 模拟输入材料

### 1.1 `/input/case.json`（示意）
```json
{
  "case_id": "demo-cat-catalyst-01",
  "title": "物理引导图神经网络用于电催化析氢过电位预测",
  "language": "zh",
  "citation_style": "bracket",
  "output_contract": {
    "required_fields": [
      "case_id",
      "status",
      "manuscript_markdown_path",
      "verification_appendix_path",
      "sources",
      "uncertainty",
      "change_records"
    ]
  }
}
```

### 1.2 本文实验底稿片段（`/input/draft/paper_draft.md` 示意）
- **方法模块**：提出双支路物理引导图网络 `PhysGNN-HER`，在消息传递层嵌入 d 带中心先验约束（Section 3.2）。
- **实验结果**：
  - 在公开双金属催化剂数据集（1,850 个表面构型）上，MAE 降至 `0.041 eV`，较纯数据驱动 GNN 基线降低 `26.8%`（Table 1）。
  - 在 200 条小样本跨元素测试集上，MAE 为 `0.068 eV`，显著优于无物理先验模型（Figure 3）。
  - 局限说明：当前实验仅覆盖过渡金属二元合金，尚未验证多主元高熵合金体系。

### 1.3 候选参考文献（`/input/references/refs.bib` 示意，3 篇）
1. `norskov2005` — Norskov et al. (2005), *J. Electrochem. Soc.*：提出氢吸附自由能作为析氢活性描述符；依赖高精度 DFT 计算，高通量筛选算力开销大。
2. `xie2018cgcnn` — Xie & Grossman (2018), *Phys. Rev. Lett.*：提出晶体图卷积网络（CGCNN）实现端到端性质预测；纯数据驱动，在小样本或跨元素分布外场景误差显著上升。
3. `tran2018active` — Tran & Ulissi (2018), *Nat. Catal.*：结合主动学习与机器学习代理模型加速催化剂筛选；代理模型未显式编码电子结构物理先验，跨族迁移稳定性有限。

---

## 2. 执行命令序列

```bash
SKILL_DIR="/skills/weekly-skill"

# Step 1: 抽取文献池与本文可验证证据点
python3 "$SKILL_DIR/scripts/build_evidence_matrix.py" \
  --case-json /input/case.json \
  --literature /input/references/refs.bib \
  --paper-draft /input/draft/paper_draft.md \
  --output-dir /app/work

# Step 2-5: Agent 基于 evidence_matrix_template.json 与 paper_claims_inventory.json
# 完成 /app/work/evidence_matrix.json 与 /app/work/draft_manuscript.md

# Step 6a: 运行确定性审计脚本
python3 "$SKILL_DIR/scripts/audit_intro_related_work.py" \
  --manuscript /app/work/draft_manuscript.md \
  --evidence-matrix /app/work/evidence_matrix.json \
  --claims-inventory /app/work/paper_claims_inventory.json \
  --case-json /input/case.json \
  --output /app/work/audit_report.json \
  --strict

# Step 6b: 渲染最终稿件、可复核附录与 Harbor 合规 result.json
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

---

## 3. 示意输出片段（仅演示格式）

### 3.1 引言与相关工作成稿片段（`manuscript.md` 示意）
> **1. 引言**
>
> 在电催化析氢反应（HER）的高通量催化剂筛选中，精确评估表面氢吸附自由能与过电位是缩短实验试错周期的核心环节 [1]。传统基于密度泛函理论（DFT）的描述符筛选方法虽具备明确物理可解释性，但单次构型计算耗时高，难以直接覆盖数万级双金属合金组合空间 [1]。为降低计算成本，数据驱动的晶体图神经网络与主动学习代理模型被引入催化剂性质预测，在数据充足的分布内基准上取得了较高精度 [2, 3]。
>
> 然而，综合上述两类路线可见一个突出研究空白：纯数据驱动图网络在跨元素小样本迁移场景下缺乏电子结构先验约束，易发生分布外误差放大 [2]；而现有主动学习代理框架虽减少了标注需求，但同样未将 d 带中心等物理描述符显式嵌入消息传递机制 [3]（上述跨路线瓶颈归纳为作者综合判断）。针对该空白，本文提出双支路物理引导图网络 `PhysGNN-HER`（见 Section 3.2），在消息传递层引入 d 带中心先验约束，以兼顾计算效率与跨元素泛化能力。本文主要贡献如下：
> 1. **物理引导图网络架构**：设计融合 d 带中心先验的双支路消息传递层 `PhysGNN-HER`（见 Section 3.2），在过渡金属二元合金体系中实现物理约束与图表示学习的协同建模。
> 2. **精度与小样本迁移验证**：在 1,850 个双金属表面构型数据集上将预测 MAE 降至 `0.041 eV`（较纯数据驱动 GNN 基线降低 `26.8%`，见 Table 1），并在 200 条小样本跨元素测试集上取得 `0.068 eV` 的 MAE（见 Figure 3）；当前结论限定于过渡金属二元合金体系。
>
> **2. 相关工作**
>
> **2.1 基于第一性原理描述符的机理建模路线**  
> 以氢吸附自由能为核心描述符的 DFT 建模路线建立了催化活性与电子结构之间的清晰物理映射 [1]，其优势在于物理可解释性强、无需大规模历史数据；但在多组分合金高通量搜索中面临严峻的计算开销瓶颈 [1]。
>
> **2.2 数据驱动图网络与主动学习代理路线**  
> 晶体图卷积网络（CGCNN）将原子拓扑直接编码为图表示，显著提升了材料性质预测速度，但在小样本与跨元素外推设定下预测误差明显升高 [2]。后续主动学习工作通过迭代选样降低 DFT 标注成本 [3]，但其代理模型仍以纯数据拟合为主，未显式融入电子结构物理先验 [3]。相较上述两类路线，本文在图消息传递中直接嵌入 d 带中心约束，以缓解小样本跨元素泛化退化。

### 3.2 审计报告摘要（`audit_report.json` 示意）
```json
{
  "passed": true,
  "errors": [],
  "warnings": [],
  "metrics": {
    "four_pillars_complete": true,
    "boilerplate_violations": 0,
    "hallucinated_citations": 0,
    "key_literature_coverage": 1.0,
    "uncited_related_work_paragraphs": 0,
    "route_group_count": 2,
    "verified_gaps": 1,
    "verified_contributions": 2
  }
}
```
