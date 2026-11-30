# Reference & Citation Manager (`reference-and-citation-manager`)

面向 Bohrium Product Arena（写作04｜参考文献与引用管理）构建的高完成度、确定性、零外部依赖 Agent Skill 包。通过将多格式解析、可解释去重、正文-文末双向连锁重排、多规范格式化与一致性审计封装为可复现的 Python 3 引擎，显著降低大语言模型在长稿件引用管理中的断号、漏引、误合并与格式错乱风险。

---

## 1. 目录结构

```text
product-arena-03-429cc14d/
├── SKILL.md                                # Agent 编排指令与 Harbor 全链路工作流
├── README.md                               # 本说明文档
├── GITHUB_URL.txt                          # 仓库地址
├── scripts/
│   ├── parse_and_dedupe_refs.py            # 多格式文献解析与可解释去重引擎
│   ├── sync_and_format_citations.py        # 正文编号连锁重排与多规范格式化工具
│   └── audit_citations.py                  # 双向闭环、元数据、论断映射与 Harbor 契约审计器
├── references/
│   └── citation_styles_and_rules.md        # GB/T 7714-2015 / APA 7th / IEEE / BibTeX 规范与去重判据
└── examples/
    └── minimal_example.md                  # 合成示意示例（非正式评测案例）
```

---

## 2. 运行依赖与环境要求

- **Python 版本**：Python 3.8+（已在 Python 3.11.2 验证）
- **第三方依赖**：**零外部依赖**（100% 仅使用 Python 标准库：`argparse`, `datetime`, `difflib`, `json`, `os`, `pathlib`, `re`, `sys`, `typing`, `unicodedata`）
- **文件编码**：统一 UTF-8；对 CNKI GBK/GB18030 导出文件自动降级兼容并记录警告。

---

## 3. 核心能力一览

1. **多格式文献库解析（`parse_and_dedupe_refs.py`）**：
   - 支持 BibTeX (`.bib`)、RIS (`.ris`)、CSL-JSON (`.json`)、CNKI RefWorks/NoteExpress 导出及纯文本编号列表 (`.txt`)。
   - **可解释去重**：基于 DOI 精确匹配、arXiv ID 精确匹配、预印本-正式版自动归并（保留正式版为主记录）、规范化标题相似度 + 第一作者 + 年份交叉校验。
   - **防误合并守卫**：对同名作者不同年份文献显式隔离（`kept_separate_guards`），对不同 DOI 高相似标题、跨语种疑似重复或不确定预印本对标记 `needs_human_review` 而绝不强行误合并。
2. **双向连锁重排与多规范格式化（`sync_and_format_citations.py`）**：
   - 支持 Markdown、TXT、LaTeX 稿件中的 `[1]`、`[3,1]`、`[2-4]`、`[@key]`、`[ref_001]` 与 `\cite{key}`。
   - 同步扫描正文、图表注与附录，自动跳过并替换旧参考文献区；自动将合并后的重复键折叠为同一编号；支持连续区间压缩（`[1-3]`、`[1,4]`）。
   - 内置四大规范：**GB/T 7714-2015**（含 `[J]`/`[C]`/`[M]`/`[D]`/`[EB/OL]`、中英文标点与“等/et al”）、**APA 7th**（含著者-出版年正文转换与 `a/b` 同年消歧）、**IEEE**、**BibTeX**。
3. **确定性一致性与来源审计（`audit_citations.py`）**：
   - 100% 双向闭环检查：零孤儿引用、零未引条目、零断号、零重号、首次出现顺序检查。
   - 元数据完整性与 DOI 正则校验。
   - 论断-文献支撑映射表（`claims_map.json`）完整性与证据不足项汇总。
   - Harbor `result.json` 契约字段校验。

---

## 4. 快速自测命令

```bash
# 查看各脚本 CLI 帮助
python3 scripts/parse_and_dedupe_refs.py --help
python3 scripts/sync_and_format_citations.py --help
python3 scripts/audit_citations.py --help
```

完整端到端调用示例请参见 `examples/minimal_example.md`。

---

## 5. 已知限制与维护说明

- 纯文本非标准参考文献条目采用启发式正则解析，若原文本标点极不规范，会在 `parse_warnings` 中提示人工核对元数据。
- 本脚本包为离线确定性引擎，不直接发起在线 Crossref/PubMed API 网络请求；当环境中具备在线检索工具时，Agent 可先通过外部检索核验 DOI 真实性，再交由本流水线执行归并、重排与审计。
- 稿件中若为 Word (`.docx`)，建议先提取为 Markdown/文本完成引用核验与重排，再写回 `.docx` 并按 Harbor 要求渲染 PDF/PNG 预览。
