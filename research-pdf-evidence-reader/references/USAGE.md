# 调用与维护

## 适用范围

本 Skill 从用户提供的科研 PDF、补充材料或勘误中提取文字、坐标、章节、表格、公式和题注，并组织为可追溯的阅读卡。论文数据只来自当次材料；外部检索仅用于术语与元数据。只有 PDF 而没有可用关键页面渲染结果时，仍须保留视觉复核待办。

本 Skill 不用于没有可访问原文的论文问答或根据学科常识补造实验参数。环境没有 OCR 或公式模型时，应明确降级，而不是虚构识别结果。

## 环境与依赖

核心实现只依赖 Python 3.10 以上标准库和 Poppler。实际测试环境为 Python 3.12.4、Poppler 24.02.0；`pdfinfo`、`pdftotext`、`pdftoppm`、`pdffonts`、`pdfimages` 均可用。

Tesseract、PyMuPDF、pdfplumber、MinerU、Docling、Marker、PaddleOCR 在当前运行环境中没有可用安装。它们属于可选增强，不是随包附带的依赖。安装尝试和扫描预检边界另见 `INSTALLATION_STATUS.md`。工具许可、离线和资源取舍见 `RESEARCH.md`。

依赖说明保存在 `DEPENDENCIES.txt`，无需运行 `pip install -r requirements.txt`。

## 总入口

在 Skill 目录运行，所有结果写到相邻工作目录：

```bash
python3 scripts/reproduce.py \
  --case ../research-pdf-runtime/case.json \
  --pdf ../research-pdf-runtime/article.pdf \
  --output ../research-pdf-runtime/output \
  --work ../research-pdf-runtime/cache
```

`case.json` 使用真实 `case_id`、`output_contract` 和实际本地材料路径。多篇资料重复传入 `--pdf`。如果没有显式给出 `--case`，程序优先寻找运行环境提供的 `/input/case.json`，否则寻找调用者当前目录下的 `case.json`。未给出 `--output` 和 `--work` 时，结果写入调用者当前目录下的 `output/` 与 `work/`。

程序先初始化能够明确识别的契约顶层字段，再逐份文档处理。复杂或嵌套契约只保留父字段并提供提示，未知科学内容保持 `null` 和 `missing`。不能把 `0` 或 `false` 用于代替未报告的结果。

## 术语释义

```bash
python3 scripts/external_terms.py \
  --database mesh \
  --query 'sample size' \
  --out ../research-pdf-runtime/mesh-ledger.json

python3 scripts/reproduce.py \
  --case ../research-pdf-runtime/case.json \
  --pdf ../research-pdf-runtime/article.pdf \
  --external-ledger ../research-pdf-runtime/mesh-ledger.json \
  --output ../research-pdf-runtime/output \
  --work ../research-pdf-runtime/cache
```

每个查询写数据库名、原始检索词、UTC 检索日期、命中 UID/PMID/DOI 和访问状态。存在编号不代表取得了摘要或定义；实际没有返回的字段保持 `missing`。`external-search.example.json` 是一次真实 MeSH 查询的机器输出，只支持术语释义，不代表任何论文数据。

MeSH 已做联网验证；PubMed 和 Crossref 适配器存在，但本次未留下在线实例。其他数据库按权限与研究类型另行选择，实际检索之前不能声称已查询。

## 各阶段

| 文件 | 实际职责 |
|---|---|
| `scripts/reproduce.py` | 契约初始化、PDF 材料发现、分阶段运行、汇总与日志 |
| `scripts/preflight.py` | 页数、加密、文字层、字体映射、图片面积 heuristic 和疑似扫描页 |
| `scripts/parse.py` | 原始层、行内分段、栏序、IMRaD、题注、公式、辅文与预览 |
| `scripts/ocr_fallback.py` | 仅对预检选定页运行 OCR；保存逐词坐标与置信度或缺工具状态 |
| `scripts/tables.py` | 表格候选、续表、重复/派生表头、逐格证据与歧义标记 |
| `scripts/reading_cards.py` | 查询与真实块匹配、逐字短引、六字段阅读卡骨架 |
| `scripts/external_terms.py` | 可选 MeSH、PubMed、Crossref 释义账本 |
| `scripts/audit.py` | 契约、bbox、锚点、数值邻域、等距抽样和待复核事项 |
| `scripts/pdf_common.py` | Poppler 子进程、XHTML 坐标、哈希和 JSON 写入 |

独立阶段可用 `--help` 查看参数。一个阶段的失败不会自动被另一个阶段的成功覆盖。

## 输出解释

主运行目录含 `result.json`、`audit.json`、`execution/run.log` 和 `documents/document-0001/`；各文档存预检、解析块、章节树、题注、公式、辅文、表格、OCR 运行状态和阅读卡。原文字字段不被重排文本覆盖。

- `blocks.jsonl`：文件、物理页、PDF point bbox、原块关系、原生/校正顺序、状态与置信度。
- `tables.jsonl`：逐格证据；续表补入表头标 `derived` 并记录来源页，未知跨度不补造。
- `formulas.jsonl`：原式与受限候选 LaTeX；不是原文时不标 `reported`。
- `reading-cards.json`：六字段与 ≤25 Unicode 字符的连续短引；缺上下文时解释和结论关系可保持 `missing`。
- `audit.json`：机械检查，不等同于科学复算或整页视觉复核。

字段定义见 `../schema/output.schema.json`；具体角色、别名和异常处理见 `IMRAD.md`、`FAILURE_MODES.md`、`../config/imrad.json`。

## 实际样例与维护

`../examples/EXAMPLES.md` 解释生成明确标注的合成双栏测试 PDF。测试生成器需要 Matplotlib，产品运行不需要。`../examples/sample-output/` 是先前流水线的真实文本输出，不能当作真实科研结论。

合成案例有 2 页、41 个文本块、1 个跨页合并表、1 个公式和 1 张阅读卡；9 项结构断言均通过。它只表明这些实现路径运行过，不构成复杂论文或扫描件的识别准确性结论。

升级后端前记录真实工具、模型和词表版本，保留旧原始产物并逐页比较。多种证据状态、置信度和流程状态不可混为一谈。
