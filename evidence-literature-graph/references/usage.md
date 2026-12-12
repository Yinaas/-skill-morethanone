# 使用与复跑说明

## 适用与不适用

适用于两篇或多篇具有稳定 `source_id`、正文 `paragraph_id` 和可读取原文的科研材料，目标是证据绑定、跨篇对齐、关系查询和可回溯图谱，而非一般摘要或无原文问答。若只有领域标签、文件名或摘要，不得据此生成实体关系。修订后的竞赛语料没有 PDF 页码；所有定位均为组织方 JATS 段落 ID。

## 官方运行目录

评测器把本作品安装为 `/skills/weekly-skill`，原始输入位于 `/input`。在其他位置复用时，把以下 `SKILL_DIR` 改为本目录的实际路径。

```bash
export SKILL_DIR=/skills/weekly-skill
mkdir -p /app/work /app/output
python3 "$SKILL_DIR/scripts/run_pipeline.py" prepare \
  --input /input --work /app/work --output /app/output
```

`prepare` 只解析材料并写恢复版结果，不会自动抽取科学事实。依次阅读 `reading-batches.json` 指向的 `paragraph-batches/*.json`，将实际候选写入：

- `/app/work/entities.raw.json`；
- `/app/work/relations.raw.json`；
- `/app/work/alignment.input.json`（有候选合并/不得合并决策时）；
- `/app/work/queries.request.json`（可选；未提供时自动生成图内查询）。

字段模板由 `prepare` 写入工作目录。所有 `entity_id` 和 `relation_id` 采用稳定、可移植的局部 ID；关系端点必须引用局部实体 ID。每读完一篇先保存已有记录，不要等待全部阅读结束后一次性保存。

## 执行后续阶段

```bash
python3 "$SKILL_DIR/scripts/run_pipeline.py" finalize \
  --input /input --work /app/work --output /app/output
python3 "$SKILL_DIR/checks/validate_outputs.py" \
  --input /input --output /app/output
```

若原始候选已存在，`all` 可一次执行解析和全部后续阶段：

```bash
python3 "$SKILL_DIR/scripts/run_pipeline.py" all \
  --input /input --work /app/work --output /app/output
```

## 增量更新

将上一版图谱作为 `--previous-graph` 传给 `finalize` 或 `all`。原始局部实体/关系 ID 必须在新增材料中继续重用。程序保留能匹配的旧节点/边 ID，并把新增、保留、修改和移除写入 `changes.json`。无法判定的新旧对象进入待审记录；旧对象在新输入中消失不等于原论文撤回。

```bash
python3 "$SKILL_DIR/scripts/run_pipeline.py" finalize \
  --input /input --work /app/work --output /app/output \
  --previous-graph /input/previous-graph.json
```

## 查询

复制 `templates/queries.json` 并替换 `queries` 数组为 `/app/work/queries.request.json`，然后单独执行：

```bash
python3 "$SKILL_DIR/scripts/query_graph.py" --work /app/work \
  --requests /app/work/queries.request.json
python3 "$SKILL_DIR/scripts/export_graph.py" \
  --work /app/work --output /app/output
```

至少执行三个查询。`pair_relation` 检查指定方向；未找到时状态为 `undetermined`，不能写成“没有关系”。同名多节点返回 `ambiguous`，需要以节点 ID 和作用域进一步查询。

## 输出

`/app/output/result.json` 是主结果，包含原 `output_contract` 字段、`case_id`、状态、证据、不确定性和变更记录。`graph.json` 与 `graph.graphml` 是可查询/可编辑图谱；`graph-preview.png` 是实际渲染预览；`query-results.json` 与 `query-subgraphs/` 保留查询证据；`report.md` 是完整表格报告；`output-validation.json` 是独立审计结果。

运行中 `/app/work/trace.jsonl` 记录阶段状态，`result.recovery.json` 用于中断恢复。时间戳、文件哈希和图 ID 用于运行审计，不应冒充科学证据。

## 适用范围与限制

确定性校验只保证字段、引用、图结构和查询执行有效，不能保证模型已穷尽所有重要实体或正确理解复杂语义。原始 PDF/OCR、无 ID 段落、跨段关系、省略指代、公式拆分和图表数字需要额外人工核对。对修订后的 JATS JSON 语料，不得另造 PDF 页码、图像数据、补充附件或底层实验结果。
