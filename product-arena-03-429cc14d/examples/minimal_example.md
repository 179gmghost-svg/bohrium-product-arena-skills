# 最小调用示例（示意示例，非正式评测案例）

> **声明**：以下全部输入稿件、文献条目与输出均为用于演示接口与完整调用流程的**合成示意示例（Illustrative Example）**，**并非** Bohrium Product Arena 正式评测案例或预制答案。

---

## 1. 示意输入文件

### 1.1 模拟稿件 `draft.md`（含乱序编号、预印本键、图表注与附录引用）
```markdown
# 催化反应中的机器学习势函数综述

近年来，等变图神经网络显著提升了分子能量预测精度[3, 1]。早期基于描述符的神经网络势函数已在大规模水体系中得到验证[@behler2007]。此外，预印本与正式发表版本常在同一综述中被混用[@batatia2022preprint; @batatia2022mace]。

图 1 不同势函数架构的力预测误差对比[1, 3, 2]。

## 附录 A：基准数据集说明
本附录沿用了文献[2]与[@zhang2021zh]的划分协议。

## 参考文献
[1] 旧列表占位...
```

### 1.2 模拟文献库 `refs.bib` 与 `cnki.ris`（含重复 DOI、预印本+正式版、同名作者不同年份）
`refs.bib`:
```bibtex
@article{behler2007,
  author = {Behler, Jorg and Parrinello, Michele},
  title = {Generalized Neural-Network Representation of High-Dimensional Potential-Energy Surfaces},
  journal = {Physical Review Letters},
  year = {2007},
  volume = {98},
  number = {14},
  pages = {146401},
  doi = {10.1103/PhysRevLett.98.146401}
}

@misc{batatia2022preprint,
  author = {Batatia, Ilyes and Kovacs, David Peter and Simm, Gregor N. C. and Ortner, Christoph and Csanyi, Gabor},
  title = {MACE: Higher Order Equivariant Message Passing Neural Networks for Fast and Accurate Force Fields},
  year = {2022},
  eprint = {2206.07697},
  archivePrefix = {arXiv}
}

@inproceedings{batatia2022mace,
  author = {Batatia, Ilyes and Kovacs, David Peter and Simm, Gregor N. C. and Ortner, Christoph and Csanyi, Gabor},
  title = {MACE: Higher Order Equivariant Message Passing Neural Networks for Fast and Accurate Force Fields},
  booktitle = {Advances in Neural Information Processing Systems},
  year = {2022},
  volume = {35},
  pages = {11423--11436}
}
```

`cnki.ris`:
```text
TY  - JOUR
ID  - zhang2021zh
AU  - 张伟
AU  - 李明
TI  - 机器学习势函数在多相催化中的应用进展
JF  - 物理化学学报
PY  - 2021
VL  - 37
IS  - 5
SP  - 2009042
DO  - 10.3866/PKU.WHXB202009042
ER  -

TY  - JOUR
ID  - 1
AU  - Behler, Jorg
AU  - Parrinello, Michele
TI  - Generalized Neural-Network Representation of High-Dimensional Potential-Energy Surfaces
JF  - Physical Review Letters
PY  - 2007
VL  - 98
IS  - 14
SP  - 146401
DO  - 10.1103/PhysRevLett.98.146401
ER  -
```

---

## 2. 三步 CLI 调用命令

```bash
# Step 1: 多格式解析与可解释去重
python3 scripts/parse_and_dedupe_refs.py \
  --inputs /tmp/demo/refs.bib /tmp/demo/cnki.ris \
  --out-refs /tmp/demo/deduped_refs.json \
  --out-log /tmp/demo/merge_log.json

# Step 2: 编号连锁重排与 GB/T 7714-2015 格式化
python3 scripts/sync_and_format_citations.py \
  --manuscript /tmp/demo/draft.md \
  --refs /tmp/demo/deduped_refs.json \
  --style gbt7714 \
  --out-manuscript /tmp/demo/draft_synced_gbt.md \
  --out-bibliography /tmp/demo/bib_gbt.md \
  --out-report /tmp/demo/sync_report.json

# Step 3: 双向一致性与元数据审计
python3 scripts/audit_citations.py \
  --manuscript /tmp/demo/draft_synced_gbt.md \
  --bibliography /tmp/demo/bib_gbt.md \
  --refs /tmp/demo/deduped_refs.json \
  --merge-log /tmp/demo/merge_log.json \
  --sync-report /tmp/demo/sync_report.json \
  --out-audit /tmp/demo/audit_report.json \
  --out-markdown /tmp/demo/audit_report.md
```

---

## 3. 示意输出（Illustrative Output Only）

### 3.1 去重摘要（`merge_log.json` 节选）
- `behler2007`（`.bib`）与 `1`（`.ris`）：因 `merge_exact_doi`（`10.1103/physrevlett.98.146401`）自动合并为 `ref_001`。
- `batatia2022preprint`（arXiv 预印本）与 `batatia2022mace`（NeurIPS 正式版）：因 `merge_preprint_to_published`（标题相似度 `1.0`、作者完全一致）自动合并为 `ref_002`，保留正式版为主记录，预印本信息归档。

### 3.2 同步后的正文与参考文献（GB/T 7714-2015 示意）
- 正文中的 `[@batatia2022preprint; @batatia2022mace]` 自动折叠去重为单一编号 `[2]`。
- 图表注与附录引用同步更新，连续编号压缩为 `[1-3]`。
- 文末参考文献示例：
```text
[1] BEHLER J, PARRINELLO M. Generalized Neural-Network Representation of High-Dimensional Potential-Energy Surfaces[J]. Physical Review Letters, 2007, 98(14): 146401. DOI:10.1103/physrevlett.98.146401.
[2] BATATIA I, KOVACS D P, SIMM G N C, et al. MACE: Higher Order Equivariant Message Passing Neural Networks for Fast and Accurate Force Fields[C]. //Advances in Neural Information Processing Systems. 2022: 11423-11436.
[3] 张伟, 李明. 机器学习势函数在多相催化中的应用进展[J]. 物理化学学报, 2021, 37(5): 2009042. DOI:10.3866/pku.whxb202009042.
```
- `audit_report.json` 输出 `bidirectional_closure.passed = true`，零孤儿引用、零断号、零重号。
