# 示例输出（非正式案例、非 benchmark）

本例仅展示输出形态。下列成稿使用虚构材料；`128` 与 `32` 的冲突被显式保留，不由 Agent 擅自裁决。

## 成稿示意

### Methods

示例流程依次载入 MOCK-DATA、执行归一化，再运行虚构流水线并计算 `mock_score`（来源：`mock_run.txt`，第 1–3 行）。数据集版本为 v0.1，划分为 60/20/20，采用带种子的打乱（来源：`mock_config.yaml`，`dataset.*`）。

学习率为 0.01（来源：`mock_config.yaml`，`training.learning_rate`）。批大小为〔待确认：半成稿第 4 行为 128，而配置 `training.batch_size` 为 32；须作者确认权威记录〕。

### Reproducibility and limitations

示例运行命令为 `python3 mock_pipeline.py --config mock_config.yaml`，随机种子为 7，重复次数为 3；代码版本标识为 `mock-commit-abc123`（来源：`mock_config.yaml`，`experiment.*`）。虚构材料声明其不适用于超过 300 条 mock 记录的输入（来源：`mock_config.yaml`，`limitation.fails`）。

## result.json 结构示意

```json
{
  "manuscript": "示例：填入实际成稿文本或按契约要求填写其路径",
  "source_manifest": ["fact_source_map.jsonl"],
  "reproducibility_notes": "示例：开放批大小冲突，因此状态为 partial",
  "case_id": "EXAMPLE-MOCK-NOT-EVALUATION",
  "status": "partial",
  "status_detail": "示例：草稿与配置的批大小冲突，等待作者确认。",
  "artifacts": [{"path": "/actual/runtime/output/fact_source_map.jsonl", "kind": "fact_source_map", "description": "示例路径，实际运行时由真实文件替换"}],
  "fact_source_map": [{"fact_id": "示例-ID", "category": "parameters", "value": "0.01", "source_file": "mock_config.yaml", "source_locator": "key: training.learning_rate", "confidence": "confirmed", "status": "confirmed"}],
  "uncertainties": ["示例：批大小冲突未解决"],
  "change_records": [{"location": "批大小", "before": "128", "after": "〔待确认〕", "reason": "草稿与配置冲突", "source": "mock_draft.md / mock_config.yaml"}],
  "human_confirmation_needed": ["示例：请确认批大小的权威来源与正确取值"],
  "errors": []
}
```

实际运行还应生成完整的 `fact_source_map.jsonl`、`gaps_and_questions.md`、`change_records.md` 和真实渲染预览；本示例不声称已执行正式案例或获得任何分数。
