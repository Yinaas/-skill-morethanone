# 调用示例

示例命令从 Skill 目录执行；PDF、缓存和运行结果统一写到 Skill 外的 `../research-pdf-runtime/`。

## 非科研的合成 PDF

`case.synthetic.json` 是用于验证结构的案例，明确含 `synthetic: true`。`make_synthetic_pdf.py` 在本地生成两页非重叠双栏，以及同编号的跨页续表。第二页不重复表头，用于检验派生表头的标识；字母、数字和单位都只是版式 token，不代表任何真实实验。

运行：

```bash
python3 examples/make_synthetic_pdf.py --out ../research-pdf-runtime/synthetic.pdf
python3 scripts/reproduce.py \
  --case examples/case.synthetic.json \
  --pdf ../research-pdf-runtime/synthetic.pdf \
  --output ../research-pdf-runtime/output \
  --work ../research-pdf-runtime/cache
```

测试生成器使用 Matplotlib，仅用于现场验证，产品运行不依赖它。生成后的 PDF 和 PNG 放在工作目录，不进入文本交付目录。

## 机器生成的样本

`sample-output/` 不是手写结果。它是上述真实流水线输出的文本筛选副本：

- `result.json`：实际案例标识、契约字段、运行状态和结构断言；
- `preflight.json`、`parse-quality.json`、`audit.json`：真实预检与机械审计；
- `blocks.json`、`captions.json`、`formulas.json`、`extras.json`、`tables.json`：真实 JSONL 逐值转换后的数组，以便文本封装；
- `outline.json`、`table-index.json`、`reading-cards.json`、`ocr-run.json`：实际模块结果；
- `native-text.txt`、`run-log.txt`：原始提取和运行的文本证据；
- `provenance.json`：输入哈希、实际命令、运行阶段与文本转换关系；
- `path-portability.json`：将原生成环境绝对路径改成可移植路径的逐项计数，以及文本、页码、bbox、公式和短引保持一致的实际比较范围；
- `authoring-visual-review.json`：另行查看两张渲染 PNG 后补充的实际观察，不改写此前机械审计。

样本没有 OCR 输出，因为该 PDF 文字层正常且运行环境缺少 Tesseract。没有实际科学结论可提取，契约中相应字段保持 `missing`，不能用表中的 token 数值填科学回答。

## 外部检索示例

`../references/external-search.example.json` 是执行以下真实检索后输出的账本：

```bash
python3 scripts/external_terms.py \
  --database mesh \
  --query 'sample size' \
  --out ../research-pdf-runtime/mesh-ledger.json
```

它记录的是术语释义，不是任何论文样本量。只有将该账本通过 `--external-ledger` 交给总入口后，匹配查询的阅读卡才可引用这些外部条目。
