# 最小合成调用示例

> **示例声明**：本目录所有论文、DOI、作者、对象、数值和结论均为接口测试而虚构，不是真实文献，不是组织方正式案例，也不是预生成的正式答案。

`case.json`、`primary-material.json` 和 `secondary-material.json` 构成两个独立合成来源。`entities.raw.json`、`relations.raw.json`、`alignment.input.json` 是模拟 Agent 阅读这些合成段落后的候选记录，用于测试跨篇方法别名合并、同名不同样品保持分离、同名不同指标观测保持分离。

## 调用

```bash
export SKILL_DIR=/path/to/evidence-literature-graph
export TEST_ROOT=/tmp/evidence-graph-example
mkdir -p "$TEST_ROOT/work" "$TEST_ROOT/output"
cp "$SKILL_DIR/examples/entities.raw.json" "$TEST_ROOT/work/"
cp "$SKILL_DIR/examples/relations.raw.json" "$TEST_ROOT/work/"
cp "$SKILL_DIR/examples/alignment.input.json" "$TEST_ROOT/work/"
python3 "$SKILL_DIR/scripts/run_pipeline.py" all \
  --input "$SKILL_DIR/examples" --work "$TEST_ROOT/work" --output "$TEST_ROOT/output"
python3 "$SKILL_DIR/checks/validate_outputs.py" \
  --input "$SKILL_DIR/examples" --output "$TEST_ROOT/output"
```

在真实 Agent 场景应先执行 `prepare`，阅读实际批次后再写候选，不应复制示例候选。本示例将候选与输入同置只是为了可重复测试脚本。

## 预期示意结果

当前实现运行这一合成输入应得到 12 个原始实体记录、11 个对齐节点、10 条有效边和 4 个实际查询；其中 3 个回答查询、1 个指定方向无法确定查询。两个 `Material X` 节点因样品 P/S 不同保持分离，三个 `Metric Q` 观测因对象或条件不同保持分离，只有经证据审查的通用方法 `Method Alpha`/`MA` 合并。

`illustrative-output.json` 是这一合成运行的实际 `result.json` 副本，并显式增加示例声明。它在真实再次运行时可能出现新的时间戳和局部显示差异；这不能替代其他材料的实际执行。PNG 不放入文本 Skill 提交包，正式运行时由导出脚本真实生成。
