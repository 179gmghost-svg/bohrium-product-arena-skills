# Nanopublication Extractor (`nanopublication-extractor`)

Bohrium Product Arena — **阅读14｜Nanopublication** (`product-arena-09-0e8befd4`) 参赛 Agent Skill。

本 Skill 面向科研论文关键结论的结构化抽取与可核验知识构建，提供从原文段落索引、原子断言拆解、最小充分证据原文回溯、受控本体词表校验，到 W3C TriG 四图 RDF / JSON-LD / Harbor `result.json` 确定性导出的端到端能力。

---

## 核心特性

- **拆得细（原子断言粒度）**：强制将复合科研结论拆解为单一可判真假的命题，保留实验条件、限定范围与定量数值；校验器自动拦截段落硬塞、多句未拆分、复合连词并列命题。
- **对得上（最小证据原文回溯）**：逐条绑定原文逐字引用（`evidence_quote`）与精确位置（`paragraph_id`、`page`、`section`、`char_start`/`char_end`、`figure_or_table`），区分 `direct_evidence` 与 `indirect_inference`，确定性脚本回溯原文拦截伪造或改写引文。
- **追得回（完整四图溯源链路）**：完整保留论文 DOI、标题、作者、年份、版本、源文件与 SHA-256 哈希；对缺失字段诚实标注 `"unreported"`，绝不编造；自动识别扫描版无文本层 PDF。
- **读得懂（标准机器可读导出）**：确定性生成符合 W3C Nanopublication 规范的四图 `.trig`（Head / Assertion / Provenance / PublicationInfo，带 SHA-256 Trusty-style 稳定 URI）、`.jsonld`、人类可审计 Markdown 报告及 Harbor `result.json`。
- **零外部依赖**：全部脚本仅依赖 **Python 3 标准库**（Python 3.8+），无需 `pip install`；PDF 解析优先调用系统 `pdftotext`（或容器已装 PDF 库），并在无文本层时自动触发 `needs_ocr` 预警。

---

## 目录结构

```text
product-arena-09-0e8befd4/
├── SKILL.md                              # Agent Skill 主入口（YAML frontmatter + Harbor 工作流）
├── README.md                             # 使用说明、依赖、自测命令与能力边界
├── GITHUB_URL.txt                        # 公开 GitHub 仓库目录链接
├── references/
│   ├── relation_vocabulary.json          # 28 个受控科研关系词表（RO/CiTO/OBI/SIO URI、方向性、冲突对）
│   └── nanopub_schema_and_guide.md       # 字段字典、原子拆分准则、证据与置信度口径、异常处理与 Harbor 契约
├── scripts/
│   ├── prepare_source.py                 # 原文解析与段落索引（PDF/JSON/MD/XML/TXT）+ 元数据/哈希抽取
│   ├── validate_nanopubs.py              # 确定性质量核验（原子性/词表/原文回溯/元数据/去重冲突/Harbor契约）
│   └── export_nanopubs.py                # 确定性导出 W3C TriG（含语法自检）、JSON-LD、MD 报告与 result.json
└── examples/
    └── minimal_example.md                # 最小调用示意示例（非正式评测案例）
```

---

## 快速自测命令

确保本地已安装 Python 3.8+（零第三方依赖），可在任意临时目录（如 `/tmp/np_selftest`）运行以下自测：

```bash
SKILL_DIR="/working_dir/c_af60132163ac47dc/submissions/product-arena-09-0e8befd4"
mkdir -p /tmp/np_selftest

# 1. 验证全部 Python 脚本语法与帮助输出
python3 -m py_compile \
  "${SKILL_DIR}/scripts/prepare_source.py" \
  "${SKILL_DIR}/scripts/validate_nanopubs.py" \
  "${SKILL_DIR}/scripts/export_nanopubs.py"

python3 "${SKILL_DIR}/scripts/prepare_source.py" --help
python3 "${SKILL_DIR}/scripts/validate_nanopubs.py" --help
python3 "${SKILL_DIR}/scripts/export_nanopubs.py" --help

# 2. 验证受控关系词表 JSON 完整性
python3 -c "import json; d=json.load(open('${SKILL_DIR}/references/relation_vocabulary.json')); print('Loaded relations:', len(d['relations']))"
```

完整端到端运行步骤参见 `SKILL.md` 与 `examples/minimal_example.md`。

---

## 适用范围与已知限制

- **适用范围**：化学、材料、生物医学、计算科学等领域的科研论文结论抽取、证据对齐核验、知识图谱原子断言构建与可追溯科研问答。
- **已知限制**：
  1. 对纯扫描版无文本层 PDF，`prepare_source.py` 会输出 `needs_ocr: true`，需由运行环境配合 OCR 工具（如 `pdf-render-tool` + `ocr-tool`）先行识别文本。
  2. 对仅存在于复杂统计图表像素中、正文未报告具体数值的结论，本 Skill 会标注 `figure_or_table` 并将 `evidence_type` 设为 `indirect_inference`，不会凭空猜测精确数值。
  3. 导出器生成的 Trusty-style URI 采用规范化内容 SHA-256 哈希，确保同一断言与证据多次运行标识符完全一致，适用于去重与版本追踪。
