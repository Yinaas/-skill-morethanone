# 最小调用示例（示例，非正式案例结果）

以下输入、输出和文件名仅用于说明接口，不是组织方案例、真实运行记录或评分结果。示意论文内容不承担任何科研事实声明。

## 示意输入

```text
/input/
├── case.json
├── task.md
├── paper.pdf          # 示意：调用者提供的一篇真实论文
└── template.pptx      # 示意：调用者提供的可编辑模板
```

```json
{
  "case_id": "example-only",
  "output_contract": {
    "properties": {
      "presentation": {"type": "string"},
      "evidence_map": {"type": "string"},
      "status": {"type": "string"},
      "sources": {"type": "array"},
      "uncertainty": {"type": "array"}
    }
  }
}
```

`task.md` 示意写明“面向同行，10 分钟，不超过 6 页，仅使用所给论文和模板”。实际运行时由 `parse_case.py` 读取原文约束，不把本示例中的数字带入其他案例。

## 调用

```bash
python3 /skills/weekly-skill/scripts/parse_case.py
python3 /skills/weekly-skill/scripts/parse_pdf.py --pdf /input/paper.pdf
python3 /skills/weekly-skill/scripts/plan_deck.py
python3 /skills/weekly-skill/scripts/build_deck.py
python3 /skills/weekly-skill/scripts/snapshot.py create \
  --what "example baseline" --why "illustrate early recoverable output"
python3 /skills/weekly-skill/scripts/export_render.py
```

增强阶段由 Agent 从实际 `paper.json` 摘录证据并写 `plan_draft.json`，随后运行计划校验、图表提取、建稿、审计、导出、布局检查、逐页视觉复核、终版快照和 `make_result.py`。完整命令见 `README.md`。

## 示意输出

```text
/app/output/
├── result.json
├── deck.pptx
├── deck.pdf
├── pages/page-001.png
├── plan.json
├── evidence_map.json
├── audit_report.json
├── layout_report.json
├── render_report.json
├── visual_review.json
├── CHANGELOG.md
├── page_diff.json
└── version_manifest.json
```

单条数字审计记录的结构示意为：

```json
{
  "slide": 1,
  "value": "<页面中的原始数字>",
  "status": "matched",
  "source_matches": [{"page": 1, "source_value": "<同一原文数字>", "excerpt": "<原文上下文>"}]
}
```

若页面数字未在原文精确匹配，示例流程不会把它改成近似值；实际脚本将其标为 `unmatched`，最终状态不得为 `success`。
