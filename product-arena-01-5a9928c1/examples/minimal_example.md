# 示意示例（非正式评测案例）

> **声明**：本文件为合成的**最小调用示意示例**，仅用于演示接口格式、脚本调用链路与核验输出结构，**绝非**平台正式评测案例或预制答案。

---

## 1. 示意输入 (`sample_excerpt.md`)

```markdown
# Selective CO2 Hydrogenation over Metal-Organic Framework Catalysts

## Abstract

Metal-organic framework (MOF) catalysts achieved a methanol selectivity of 84.5% at 240 °C and 3.0 MPa [1, 2]. However, the reaction did not proceed without Cu nanoparticle confinement, suggesting that interfacial sites may only activate CO2 under reductive conditions (Zhang et al., 2023).

Fig. 1. Temperature-dependent conversion and $\Delta G^\ddagger = 68.4\text{ kJ/mol}$ profile for MOF-Cu.
```

---

## 2. 完整调用步骤

```bash
# Step 1: 抽取段落与候选术语
python3 scripts/extract_and_segment.py \
  --input sample_excerpt.md \
  --out-dir ./work

# Step 2: 锁定术语表（将 ./work/glossary_candidates.json 审核并保存为 ./work/glossary_locked.json）
# Step 3: 逐段翻译并保存为 ./work/translations.json

# Step 4: 确定性核验（检查段落覆盖、术语一致、数字单位、公式、引用、否定与限定词）
python3 scripts/verify_translation.py \
  --segments ./work/segments.json \
  --translation ./work/translations.json \
  --glossary ./work/glossary_locked.json \
  --out-report ./work/verification_report.json \
  --strict

# Step 5: 导出双语对照 Markdown、结构化 JSON 与 Harbor result.json
python3 scripts/export_bilingual.py \
  --segments ./work/segments.json \
  --translation ./work/translations.json \
  --glossary ./work/glossary_locked.json \
  --verification ./work/verification_report.json \
  --out-md ./output/bilingual_review.md \
  --out-json ./output/bilingual_structured.json \
  --out-result ./output/result.json
```

---

## 3. 示意双语对照输出片段

### S001 | Title (Page 1, Type: `title`) — ✅ PASS
- **原文 (Source)**: `Selective CO2 Hydrogenation over Metal-Organic Framework Catalysts`
- **译文 (Target)**: `金属有机框架催化剂上的选择性 CO2 加氢反应`
- **译法依据 (Rationale)**: 应用锁定术语 `T001 (metal-organic framework -> 金属有机框架)`；原样保留化学式 `CO2`。

### S003 | Abstract (Page 1, Type: `abstract`) — ✅ PASS
- **原文 (Source)**: `Metal-organic framework (MOF) catalysts achieved a methanol selectivity of 84.5% at 240 °C and 3.0 MPa [1, 2]. However, the reaction did not proceed without Cu nanoparticle confinement, suggesting that interfacial sites may only activate CO2 under reductive conditions (Zhang et al., 2023).`
- **译文 (Target)**: `金属有机框架（MOF）催化剂在 240 °C 和 3.0 MPa 下实现了 84.5% 的甲醇选择性 [1, 2]。然而，若没有 Cu 纳米颗粒限域作用，该反应并未发生，这表明界面活性位点可能仅在还原条件下活化 CO2 (Zhang et al., 2023)。`
- **译法依据 (Rationale)**: 首次出现按规范标注“金属有机框架（MOF）”；严格保留数值与单位 `84.5%`、`240 °C`、`3.0 MPa`；保留否定关系 `did not proceed without -> 若没有……并未发生` 与限定词 `suggesting / may / only -> 表明 / 可能 / 仅`；原样保留引用 `[1, 2]` 与 `(Zhang et al., 2023)`。

### S004 | Abstract (Page 1, Type: `caption`) — ✅ PASS
- **原文 (Source)**: `Fig. 1. Temperature-dependent conversion and $\Delta G^\ddagger = 68.4\text{ kJ/mol}$ profile for MOF-Cu.`
- **译文 (Target)**: `图 1. MOF-Cu 的温度依赖转化率及 $\Delta G^\ddagger = 68.4\text{ kJ/mol}$ 曲线。`
- **译法依据 (Rationale)**: 保留图号 `Fig. 1 -> 图 1`、允许缩写 `MOF` 与 LaTeX 公式 `$\Delta G^\ddagger = 68.4\text{ kJ/mol}$`。

---

## 4. 示意核验报告摘要 (`verification_report.json`)

```json
{
  "passed": true,
  "error_count": 0,
  "warning_count": 0,
  "total_source_segments": 4,
  "covered_segments": 4,
  "segment_coverage_rate": 1.0,
  "glossary_checks": 3,
  "glossary_consistency_rate": 1.0,
  "number_unit_checks": 5,
  "number_unit_retention_rate": 1.0,
  "formula_checks": 3,
  "formula_retention_rate": 1.0,
  "citation_checks": 3,
  "citation_retention_rate": 1.0,
  "negation_qualifier_alerts": 0,
  "contract_valid": true
}
```
