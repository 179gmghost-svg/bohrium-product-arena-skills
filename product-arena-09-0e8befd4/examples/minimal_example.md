# 示意示例（非正式评测案例 / Illustrative Example Only）

> **重要声明**：本文件仅用于展示 `nanopublication-extractor` 的输入接口、调用流程、输出结构与质量核验机制。文中所用论文片段为虚构的合成示意材料，**并非** Bohrium Product Arena 正式评测案例，也不包含任何预制答案。

---

## 1. 示意输入材料（`sample_paper.md`）

```markdown
Title: Copper-Doped NiFe Layered Double Hydroxide Enhances Oxygen Evolution Activity in Alkaline Media
Authors: Wei Zhang; Elena Rostova; Kenji Sato
Year: 2025
Version: published
DOI: 10.1000/j.catal.2025.0419

## Results
Under 1.0 M KOH at 298 K, Cu-doped NiFe-LDH achieved an overpotential of 215 mV at 10 mA cm^-2, outperforming undoped NiFe-LDH (268 mV, p < 0.01, n = 5). In addition, Cu doping reduced the Tafel slope from 54 to 38 mV dec^-1. However, chronoamperometry at 50 mA cm^-2 showed no significant change in Faradaic efficiency (98.4% vs. 98.1%, p = 0.62). In situ Raman spectroscopy suggests that Cu incorporation may stabilize high-valent Ni3+/Ni4+ active sites during catalysis (Figure 3b).
```

---

## 2. 完整调用命令

```bash
SKILL_DIR="/skills/weekly-skill"

# Step 1: 解析原文与元数据，建立段落索引
python3 "${SKILL_DIR}/scripts/prepare_source.py" \
  --input "/app/work/sample_paper.md" \
  --output "/app/work/source_index.json"

# Step 2: 对抽取的候选原子断言进行确定性核验
python3 "${SKILL_DIR}/scripts/validate_nanopubs.py" \
  --nanopubs "/app/work/candidate_nanopubs.json" \
  --source-index "/app/work/source_index.json" \
  --output "/app/output/validation_report.json" \
  --strict

# Step 3: 导出 W3C TriG、JSON-LD、Markdown 审计报告与 Harbor result.json
python3 "${SKILL_DIR}/scripts/export_nanopubs.py" \
  --input "/app/work/candidate_nanopubs.json" \
  --source-index "/app/work/source_index.json" \
  --validation-report "/app/output/validation_report.json" \
  --output-dir "/app/output" \
  --write-result-json "/app/output/result.json"
```

---

## 3. 原子断言拆解示意输出（JSON 片段）

上述 1 个复合段落被拆解为 **4 条**独立可判真假的原子断言（而非将整段塞入单一字段），以下展示其中 2 条代表性条目（直接证据 vs 间接推论）：

```json
{
  "nanopub_id": "np_001",
  "assertion": {
    "statement": "Cu-doped NiFe-LDH outperforms undoped NiFe-LDH in oxygen evolution overpotential at 10 mA cm^-2 in 1.0 M KOH at 298 K.",
    "subject": "Cu-doped NiFe-LDH",
    "predicate": "outperforms",
    "predicate_uri": "http://semanticscience.org/resource/SIO_000738",
    "object": "undoped NiFe-LDH",
    "conditions": ["1.0 M KOH", "298 K", "10 mA cm^-2", "n = 5"],
    "quantitative_value": "215 mV vs. 268 mV (p < 0.01)"
  },
  "provenance": {
    "evidence_quote": "Under 1.0 M KOH at 298 K, Cu-doped NiFe-LDH achieved an overpotential of 215 mV at 10 mA cm^-2, outperforming undoped NiFe-LDH (268 mV, p < 0.01, n = 5).",
    "evidence_type": "direct_evidence",
    "location": {
      "paragraph_id": "P002",
      "page": null,
      "section": "Results",
      "figure_or_table": null,
      "char_start": 0,
      "char_end": 157
    },
    "source_metadata": {
      "doi": "10.1000/j.catal.2025.0419",
      "title": "Copper-Doped NiFe Layered Double Hydroxide Enhances Oxygen Evolution Activity in Alkaline Media",
      "authors": ["Wei Zhang", "Elena Rostova", "Kenji Sato"],
      "year": 2025,
      "version": "published",
      "source_file": "sample_paper.md"
    },
    "confidence": "high",
    "confidence_basis": "Direct replicated electrochemical measurement (n = 5) with explicit statistical significance (p < 0.01)."
  }
}
```

```json
{
  "nanopub_id": "np_004",
  "assertion": {
    "statement": "Cu incorporation may stabilize high-valent Ni3+/Ni4+ active sites during oxygen evolution catalysis.",
    "subject": "Cu incorporation",
    "predicate": "increases",
    "predicate_uri": "http://purl.obolibrary.org/obo/RO_0002213",
    "object": "stability of high-valent Ni3+/Ni4+ active sites",
    "conditions": ["during catalysis", "in situ Raman spectroscopy"],
    "quantitative_value": null
  },
  "provenance": {
    "evidence_quote": "In situ Raman spectroscopy suggests that Cu incorporation may stabilize high-valent Ni3+/Ni4+ active sites during catalysis (Figure 3b).",
    "evidence_type": "indirect_inference",
    "location": {
      "paragraph_id": "P002",
      "page": null,
      "section": "Results",
      "figure_or_table": "Figure 3b",
      "char_start": 351,
      "char_end": 486
    },
    "source_metadata": {
      "doi": "10.1000/j.catal.2025.0419",
      "title": "Copper-Doped NiFe Layered Double Hydroxide Enhances Oxygen Evolution Activity in Alkaline Media",
      "authors": ["Wei Zhang", "Elena Rostova", "Kenji Sato"],
      "year": 2025,
      "version": "published",
      "source_file": "sample_paper.md"
    },
    "confidence": "medium",
    "confidence_basis": "Hedged mechanistic interpretation ('suggests', 'may') supported by spectroscopic Figure 3b without direct quantitative stability metric in text."
  }
}
```

---

## 4. W3C TriG RDF 四图结构示意输出（`nanopublications.trig` 片段）

```turtle
@prefix np: <http://www.nanopub.org/nschema#> .
@prefix dct: <http://purl.org/dc/terms/> .
@prefix pav: <http://purl.org/pav/> .
@prefix prov: <http://www.w3.org/ns/prov#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix npe: <https://w3id.org/nanopub-extractor/schema#> .
@prefix ent: <https://w3id.org/nanopub-extractor/entity/> .

<https://w3id.org/np/RA_EXAMPLE_TRUSTY_HASH#Head> {
  <https://w3id.org/np/RA_EXAMPLE_TRUSTY_HASH> a np:Nanopublication ;
    np:hasAssertion <https://w3id.org/np/RA_EXAMPLE_TRUSTY_HASH#assertion> ;
    np:hasProvenance <https://w3id.org/np/RA_EXAMPLE_TRUSTY_HASH#provenance> ;
    np:hasPublicationInfo <https://w3id.org/np/RA_EXAMPLE_TRUSTY_HASH#pubinfo> .
}

<https://w3id.org/np/RA_EXAMPLE_TRUSTY_HASH#assertion> {
  ent:Cu_doped_NiFe_LDH_a1b2c3d4 rdfs:label "Cu-doped NiFe-LDH" ;
    <http://semanticscience.org/resource/SIO_000738> ent:undoped_NiFe_LDH_e5f6a7b8 .
  ent:undoped_NiFe_LDH_e5f6a7b8 rdfs:label "undoped NiFe-LDH" .
}
```

---

## 5. 核验报告示意输出（`validation_report.json`）

```json
{
  "passed": true,
  "summary": {
    "total_nanopubs": 4,
    "error_count": 0,
    "warning_count": 0,
    "duplicate_count": 0,
    "conflict_count": 0
  },
  "errors": [],
  "warnings": [],
  "duplicates": [],
  "conflicts": []
}
```
