# Bohrium Product Arena Agent Skills

本仓库包含面向 **Bohrium Product Arena**（科研阅读与学术写作赛道）制作的 8 个高完成度、遵循 Harbor 运行契约的 Agent Skill。
每个子目录均为独立可提交的 Skill 包，包含 `SKILL.md`、零外部依赖（Python 3 标准库优先 + 可选系统工具自动降级）的处理/核验/导出脚本、`references/` 规范词表、`examples/minimal_example.md` 最小示例、`README.md` 与 `GITHUB_URL.txt`。

## 赛题目录总览

| 赛题 ID | 赛题名称 | Skill 名称 | 目录链接 |
|---|---|---|---|
| `product-arena-01-5a9928c1` | 阅读03｜文献翻译 | `literature-translation-verified` | [product-arena-01-5a9928c1](https://github.com/179gmghost-svg/bohrium-product-arena-skills/tree/main/product-arena-01-5a9928c1) |
| `product-arena-06-6d8cf72b` | 阅读10｜文献总结与结构化笔记 | `structured-literature-notes` | [product-arena-06-6d8cf72b](https://github.com/179gmghost-svg/bohrium-product-arena-skills/tree/main/product-arena-06-6d8cf72b) |
| `product-arena-09-0e8befd4` | 阅读14｜Nanopublication | `nanopublication-extractor` | [product-arena-09-0e8befd4](https://github.com/179gmghost-svg/bohrium-product-arena-skills/tree/main/product-arena-09-0e8befd4) |
| `product-arena-10-760d1a0b` | 阅读15｜文献知识图谱构建 | `literature-knowledge-graph` | [product-arena-10-760d1a0b](https://github.com/179gmghost-svg/bohrium-product-arena-skills/tree/main/product-arena-10-760d1a0b) |
| `product-arena-02-7051d92d` | 写作02｜学术语言润色 | `academic-language-polishing` | [product-arena-02-7051d92d](https://github.com/179gmghost-svg/bohrium-product-arena-skills/tree/main/product-arena-02-7051d92d) |
| `product-arena-03-429cc14d` | 写作04｜参考文献与引用管理 | `reference-and-citation-manager` | [product-arena-03-429cc14d](https://github.com/179gmghost-svg/bohrium-product-arena-skills/tree/main/product-arena-03-429cc14d) |
| `product-arena-04-4b82ad21` | 写作08｜引言与相关工作写作 | `intro-and-related-work-writer` | [product-arena-04-4b82ad21](https://github.com/179gmghost-svg/bohrium-product-arena-skills/tree/main/product-arena-04-4b82ad21) |
| `product-arena-07-865de7e4` | 写作13｜LaTeX 写作与编译 | `latex-authoring-and-build` | [product-arena-07-865de7e4](https://github.com/179gmghost-svg/bohrium-product-arena-skills/tree/main/product-arena-07-865de7e4) |

## 使用与提交方式

每个子目录可直接作为对应赛题的提交目录（满足 Harbor 技术提交约定：UTF-8 文本文件 <= 50 个、单文件 <= 500 KB、总计 <= 2 MB、无符号链接），且根路径已内置 `GITHUB_URL.txt`。
