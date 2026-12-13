# 最小调用示例（仅为接口示意，未作为正式案例运行）

本例展示输入、调用和输出结构，不含真实论文、真实文献元数据、实验结果或预写答案。所有尖括号均须由 Agent 在实际运行时替换；不能将本文件复制为案例产物。

## 示意输入

```text
/input/case.json       # 含 case_id、体裁、受众、语言、篇幅和引用格式
/input/task.md         # 指定写作、改写、补引用或核对贡献动作
/input/materials/      # 实际 PDF、文本或表格；以平台挂载为准
```

`case.json` 的读取约束：

```json
{
  "case_id": "EXAMPLE-ONLY",
  "language": "<从实际任务读取>",
  "citation_style": "<GB/T 7714 | APA | IEEE | 实际指定格式>"
}
```

## 调用方式

Agent 收到“请依据材料写引言并整理相关工作，保留引用来源”或“核对贡献与实验是否对得上”等指令时加载本 Skill。初始化命令：

```bash
export SKILL_ROOT=/skills/weekly-skill  # 其他安装位置须改为实际目录
test -f "$SKILL_ROOT/SKILL.md"
python3 "$SKILL_ROOT/scripts/scaffold.py" \
  --case /input/case.json \
  --app-root /app
```

随后按 `SKILL.md` 的六阶段流程执行。PDF 有文本层时（若返回页级警告，须完成 OCR/渲染复核或披露覆盖限制）：

```bash
python3 "$SKILL_ROOT/scripts/extract_pdf.py" \
  /input/materials/<实际文件名>.pdf \
  /app/work/<实际文件名>.txt
```

独立核验后执行：

```bash
python3 "$SKILL_ROOT/scripts/audit.py" \
  --app-root /app \
  --case /input/case.json \
  --json-out /app/work/audit.json
```

## 示意输出

```text
/app/output/manuscript.md
/app/output/factsheet.md
/app/output/contribution_alignment.md
/app/output/grouping_rationale.md
/app/output/gap_chains.md
/app/output/evidence_cards.md
/app/output/review_report.md
/app/output/result.json
```

稿件中的论断标记形式（非科学内容示例）：

```markdown
<仅由实际材料支持的事实句> [<按实际格式生成的引用>]。 <!-- CL-01 -->
```

`result.json` 的映射形式（非实际运行结果）：

```json
{
  "case_id": "EXAMPLE-ONLY",
  "status": "partial",
  "sources": [
    {
      "claim_id": "CL-01",
      "fact_id": "R-01",
      "location": "<实际材料文件名+页码/段落>"
    }
  ],
  "uncertainty": ["<仅列实际材料缺口或作者判断>"],
  "change_records": [],
  "errors": []
}
```

此处省略了 `artifacts` 的完整展示；正式输出必须包含契约规定的全部字段。自动审计通过仅表示结构与映射完整，引用语义仍须通过独立核验。
