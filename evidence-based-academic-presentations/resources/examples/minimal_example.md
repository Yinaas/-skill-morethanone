# 最小调用示例（合成接口示意，非正式案例结果）

本目录的 `demo_case.json`、`demo_task.md`、`demo_source.txt`、`demo_plan.json` 和 `demo_evidence.json` 均为人工构造的合成输入，只用于检查接口与脚本，不是组织方固定案例、正式运行输出或 benchmark。真实运行时，Agent 必须从真实材料重新生成主线、page_plan 和 evidence_map，不能复用示例中的科学陈述。

## 输入

- case：`resources/examples/demo_case.json`
- 任务：`resources/examples/demo_task.md`
- 材料：`resources/examples/demo_source.txt`（两页，以换页符分隔）
- 约束：组会、4 分钟、2 页正片加 2 页备用页。

## 调用

将示例文件复制到临时工作区后运行；`SKILL_DIR` 是已安装 Skill 的路径。以下命令展示接口，不要求在提交包中保存生成物。

```bash
python3 "$SKILL_DIR/resources/scripts/parse_inputs.py" \
  --case demo_case.json --task demo_task.md --input-root . \
  --work work --output output
python3 "$SKILL_DIR/resources/scripts/result_emit.py" \
  --case demo_case.json --output output/result.json --status partial
python3 "$SKILL_DIR/resources/scripts/extract_sources.py" \
  --manifest work/input_manifest.json --out work/sources
python3 "$SKILL_DIR/resources/scripts/evidence_lint.py" \
  --plan demo_plan.json --evidence demo_evidence.json \
  --catalog work/sources/source_catalog.json --case demo_case.json \
  --report output/evidence_report.json --require-semantic-review
python3 "$SKILL_DIR/resources/scripts/build_deck.py" \
  --plan demo_plan.json --evidence demo_evidence.json \
  --output output/presentation.pptx --report output/build_report.json
python3 "$SKILL_DIR/resources/scripts/render_check.py" \
  --deck output/presentation.pptx --plan demo_plan.json \
  --out-dir output/rendered --report output/render_report.json \
  --evidence-report output/evidence_report.json
```

真实案例的 `parse_inputs.py` 通常使用默认 `/input`、`/app/work`、`/app/output`。若模板或起始 deck 由 case 指定，构建命令增加 `--template` / `--start-deck`。实际查看每张 PNG 后，将逐页 `page_id/status/reviewer/observed` 写入 `output/visual_review.json`，并在渲染命令追加 `--visual-review output/visual_review.json`；未提供时报告只会是带警告的技术通过，不能据此将最终 status 标为 success。环境没有 Office 工具链时，不执行虚假的渲染成功记录，而应使用 HTML/Markdown 降级件、保留失败报告并把结果标为 partial。

## 示意输出结构

```json
{
  "case_id": "DEMO-SYNTHETIC-NOT-A-BENCHMARK",
  "status": "partial",
  "editable_presentation": "output/presentation.pptx",
  "evidence_map": "output/evidence_map.json",
  "rendered_preview": "output/rendered/",
  "speaker_notes": "embedded in PPTX and duplicated in editable Markdown/HTML fallback",
  "uncertainty": [{"kind": "missing_material", "description": "合成示例没有实际图 1 文件。"}]
}
```

这段 JSON 只说明字段形状。实际值必须来自当次文件和工具状态；示例没有图片，因此不能声称视觉导出或科学结果通过正式验收。
