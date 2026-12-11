# Research PDF Evidence Reader

面向科研 PDF 的证据化解析与阅读 Skill：保留文字和坐标原文，修正双栏阅读顺序，生成跨页表格候选、公式原式与受限 LaTeX、IMRaD 阅读卡和机械审计结果。论文事实与外部释义分开处理。

适用输入是用户实际提供的论文、补充材料或勘误。没有可访问原文时，不根据文件名、领域标签或外部检索摘要补造研究数据。

## 功能与文件

- `scripts/reproduce.py`：案例识别、契约初始化、材料发现与完整流水线。
- `scripts/preflight.py`、 `parse.py`：文字层、字体、图像和加密检查；行段和双栏阅读顺序。
- `scripts/tables.py`：同编号续表、重复/派生表头和逐格来源；不推测未知合并跨度。
- `scripts/ocr_fallback.py`：仅对需要识别的页面调用 OCR，缺少引擎或低置信时明确降级。
- `scripts/reading_cards.py`、`external_terms.py`：证据定位和独立的外部释义账本。
- `scripts/audit.py`：契约、坐标、短引、数值邻域与抽样检查。
- `references/`：调用、失败分支、IMRaD 职责、安装状态、调研与外部来源边界。
- `examples/`：明确标注的合成案例和真实机器输出的文本副本，不是预写的科研答案。

## 环境与快速调用

核心执行只要求 Python 3.10+ 标准库和 Poppler，详见 `references/DEPENDENCIES.txt`。核心代码没有必需的 pip 依赖；PDF 测试生成器使用 Matplotlib，但产品运行不依赖它。

从本目录执行，将输入和输出放在作品目录之外：

```bash
python3 scripts/reproduce.py \
  --case ../research-pdf-runtime/case.json \
  --pdf ../research-pdf-runtime/article.pdf \
  --output ../research-pdf-runtime/output \
  --work ../research-pdf-runtime/cache
```

`--pdf` 可重复传入。`--case` 缺省时先检查运行环境的 `/input/case.json`，再检查当前目录的 `case.json`。没有显式 `--output`、`--work` 时写入当前目录的 `output/`、`work/`。调用者应使用可写的独立工作目录，不把缓存、PDF 或运行产物写回本作品目录。

具体参数、术语账本、产物结构与验收步骤见 [调用与维护](references/USAGE.md)。最小样例见 [调用示例](examples/EXAMPLES.md)。

## 实际验证与限制

实际两页合成文本型 PDF 流水线产生 41 个文本块、1 个跨页合并表、1 个公式和 1 张阅读卡，9 项结构断言均通过，整体状态保持 `partial`。项目另行保留两张渲染页的视觉复核记录、MeSH 查询账本、机械检查和样例来历；这些不代表正式论文或复杂扫描件的效果已经得到测量。

当前制作环境没有可用 Tesseract。APT 与 Conda 安装尝试均未形成可执行文件，相关过程见 [OCR 安装与验证记录](references/INSTALLATION_STATUS.md)。另一个图像型合成 PDF 已验证被正确送入降级路径，状态为 `partial/unreadable`，没有虚构 OCR 词和置信度。

复杂合并单元格、多层表头、物理重叠栏、复杂公式排版、图内文字及结论语义关系需要相应后端或人工复核。初始阅读卡是证据候选，自动关键词匹配不能代替 Agent 阅读上下文。

## 许可与外部数据

本目录的原创代码和说明采用 [Apache License 2.0](LICENSE)，保留原始声明与修改记录。

`references/external-search.example.json` 是 2026-12-10 实际 MeSH 查询的快照，不属于本项目原创词表。NLM 是该数据来源，本项目没有 NLM 背书。该快照用于证明查询接口和释义账本的输出格式，不表示之后仍是最新 MeSH 数据，也不代表某篇论文采用了相应术语或数值。

详细归属、检索日期及独立性说明见 [NOTICE](NOTICE)。MeSH 数据遵循 [NLM MeSH Terms and Conditions](https://www.nlm.nih.gov/databases/download/terms_and_conditions_mesh.html)，其他外部工具的代码和模型许可在 `references/RESEARCH.md` 中分别说明。可选集成的名称不意味着它们已随项目安装或获得所需模型。
