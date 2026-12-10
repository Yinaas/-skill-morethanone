# 最小调用示例 (Minimal worked example)

> **说明**：本示例的输入是 `tests/run_selftest.py` 在运行时生成的**合成两页
> PDF**（文本为虚构，明确不是真实论文），输出仅用于说明接口与流程，
> **是示意输出，不是平台正式案例的结果**。

## 1. 输入

```
input/
  case.json               # case_id + output_contract（本例使用别名字段名）
  task.md                 # 任务说明
  synthetic_paper.pdf     # 合成测试文档（虚构文本，非真实文献）
```

`case.json`（节选）：

```json
{
  "case_id": "synthetic-selftest-01",
  "output_contract": {
    "structured_card": "object",
    "chapter_notes": "array",
    "knowledge_points": "array",
    "caveats": "array",
    "evidence_anchors": "array",
    "note_markdown": "string",
    "coverage_report": "object",
    "terminology": "array",
    "search_index": "object"
  }
}
```

注意契约故意使用了别名字段名（`structured_card`、`chapter_notes`、
`knowledge_points` …），用于演示契约反射；隐藏案例的真实字段名运行时
才会知道，脚本按 `resources/contract_aliases.json` 映射，无法映射的字段
按声明类型占位并记入 `meta.contract_fields_not_reported`。

## 2. 调用

```bash
# 三阶段（评测时的标准用法）
python3 scripts/notes_pipeline.py --mode prepare  --input input --work work --output output
# … Agent 按 SKILL.md 第 6 节写 work/generated/card.json 与 batch-XX.json …
python3 scripts/notes_pipeline.py --mode finalize --input input --work work --output output

# 或一行兜底（无模型生成内容时降级为确定性抽取式基线，状态标 partial）
python3 scripts/notes_pipeline.py --mode all --input input --work work --output output
```

本示例在 prepare 后由测试脚本模拟「模型阶段」写入生成文件，再 finalize。

## 3. 示意输出（节选，非正式案例结果）

`output/result.json`（节选；声明字段按声明顺序输出，`undeclared_custom_field`
是契约中故意声明但无对应产物时的占位演示）：

```json
{
  "case_id": "synthetic-selftest-01",
  "structured_card": {
    "research_question": "We investigate whether deterministic pipelines improve note quality.",
    "data": "We propose a layered extractor and evaluate it on a corpus of 120 synthetic documents.",
    "methods": "We use a deterministic pipeline with three stages: prepare, generate, finalize.",
    "findings": "Our method achieves 92.5% grounding, an improvement of 12 points over the baseline.",
    "conclusions": "We conclude that section-aligned notes are more verifiable than flat summaries.",
    "limitations": "The study is limited to synthetic documents, and future work should test real papers."
  },
  "chapter_notes": [
    {
      "section_id": "sec-3", "title": "Introduction", "order": 3,
      "navigation": false, "page_start": 1, "page_end": 1,
      "notes": [
        {"note_id": "n2", "point_type": "RESULT",
         "text": "This work asks whether section-aligned extraction retains evidence.",
         "anchor": {"page": 1, "block_id": "p1-b7",
                    "bbox": [72.0, 511.0, 372.0, 523.0],
                    "quote": "This work asks whether section-aligned extraction retains evidence."},
         "baseline": false, "grounded": true}
      ]
    }
  ],
  "undeclared_custom_field": [],
  "meta": {
    "status": "success",
    "status_reasons": [],
    "evidence": {"grounding": {"grounding_rate": 1.0, "located": 5,
                               "supported": 5, "grounded": 5, "total": 5}},
    "contract_fields_not_reported": ["undeclared_custom_field"],
    "placeholders": ["undeclared_custom_field"]
  }
}
```

`output/` 同时包含 `evidence.json`（逐条论断的锚点回源判定）、
`run_report.json`（抽取器、批次台账、变更记录、异常）、`notes.md`
（按论文章节顺序组织的可读笔记，含页码与块号）。

## 4. 自测

```bash
python3 tests/run_selftest.py
# 覆盖：完整运行、重复运行 result.json 字节一致、坏引文/编造数字/限定词丢失捕获、
# 无材料时诚实 failed；临时目录建在 tests/_tmp 并在 finally 清理。
```
