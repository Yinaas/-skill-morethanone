---
name: evidence-literature-graph
description: >-
  从两篇或多篇带 source_id 与正文 paragraph_id 的科研原文构建可查询、证据可回溯的知识图谱；适用于 /input/case.json、corpus-manifest.json、primary-material.json、secondary-material.json 等输入，要求实体关系抽取、跨篇别名对齐、JATS 段落证据、GraphML/PNG 和实际查询。不用于一般论文摘要、无原文问答或仅凭领域常识补全科研事实。
---

# 证据绑定的文献知识图谱

## 必须实现的运行结果

读取实际 `/input/case.json`、`task.md` 和材料，按 **解析 → 抽取 → 对齐 → 建边校验收束 → 建图 → 查询 → 导出** 执行。每个实质节点和边必须包含 `source_id + paragraph_id + 原文连续短引`。本语料的位置是组织方 JATS 段落 ID，不是 PDF 页码；严禁编造页码、图片像素、补充材料、底层实验数据或文献未报告的关系。

最终写入 `/app/output`：

- `result.json`：真实 `case_id`、原 `output_contract` 的全部字段、运行状态、证据、不确定性和变更记录；
- `graph.json`、`graph.graphml`、`graph-preview.png`；
- `query-results.json`、`query-subgraphs/`、`report.md`；
- `uncertainties.json`、`changes.json`、`conflicts.json`、`output-validation.json`。

全部中间产物写入 `/app/work`，阶段状态追加到 `trace.jsonl`。尽早落盘：未开始语义抽取前也要有恢复版结果；每篇论文读完立即保存该篇候选。

## 1. 解析与输入识别

从本 Skill 所在目录执行一次：

```bash
export SKILL_DIR=/skills/weekly-skill
mkdir -p /app/work /app/output
python3 "$SKILL_DIR/scripts/run_pipeline.py" prepare \
  --input /input --work /app/work --output /app/output
```

在其他安装位置将 `SKILL_DIR` 改为实际目录。

检查 `input-inventory.json`、`sources.json`、`reading-batches.json` 和原 `output_contract`。按批次读取 `paragraph-batches/*.json`，不要根据错误领域标签猜内容。

- 根级 DOI/title/authors 只属于第一篇，不能复制给第二篇。
- 两个格式或两个文件不自动构成两篇论文；用独立来源及其元数据验证。
- 优先采用各来源自身的 `primary-material.json`、`secondary-material.json` 与 manifest 元数据。
- 若解析后没有可引用段落，运行 `finalize` 生成诚实的失败/部分产物，然后按 `references/failure-handling.md` 请求人工接管，不生成科学实体。

## 2. 原文实体与关系抽取

先读 `references/extraction-guide.md`。从工作目录模板复制并实际填写：

- `entities.validated` 的**输入**必须是 `entities.raw.json`，不是预先拼接的最终图谱；
- `relations.validated` 的输入是 `relations.raw.json`；
- 每个局部 `entity_id/relation_id` 在重复运行中保持稳定，关系端点引用这些局部 ID。

实体仅用 `researcher/material/method/task/metric/conclusion`，关系仅用 `uses/performs/measures/compares/outperforms/supports/contradicts`。定义见 `schema/ontology.json`。

原文规则：

1. 名称、数值、单位、样品、条件和结论均源于原文，不凭常识扩展。
2. 短引必须是相应段落内连续、逐字的短文本；省略号拼接无效。
3. 区分 `direct_author_claim` 与 `authors_report_about_others`。后者只能作为 `secondary`，并保留转述归属。
4. 共现和推测分别使用 `co_occurrence_only`、`tentative` 留在候选/不确定性中，不得成为实边。
5. `direction_verified=true` 前必须实际阅读原文并确认方向。“优于”还需明确的有利方向和条件；数值大小本身不自动证明更优。
6. 指标观测分开记录对象、值、单位和条件。不同论文的条件、样本和数值不得拼成一个结论。
7. 未报告写未报告，源内冲突保留双方；不要为了字段齐全而补值。

## 3. 审查对齐候选

先运行原文校验并生成对齐候选：

```bash
python3 "$SKILL_DIR/scripts/validate_extractions.py" --work /app/work
python3 "$SKILL_DIR/scripts/align_entities.py" --work /app/work
```

阅读 `uncertainties.json`、`alignment.pending.json` 和 `alignment.conflicts.json`。不能纠正时保留隔离状态。将每项跨篇合并或“不得合并”写入 `alignment.input.json`：列出实体 ID、`merge/keep_separate/undetermined`、受控 `basis` 和具体 `justification`。

- 显式全称—缩写可以支持概念合并，但附全部成员证据。
- 相同名称不足以证明同一物理样品、模型实例、数据集或实验条件。
- 同名不同条件必须 `keep_separate`；证据不足必须 `undetermined`，不得追求表面连通而强并。

## 4. 建边、建图、真实查询与导出

完成候选后执行：

```bash
python3 "$SKILL_DIR/scripts/run_pipeline.py" finalize \
  --input /input --work /app/work --output /app/output
python3 "$SKILL_DIR/checks/validate_outputs.py" \
  --input /input --output /app/output
```

默认真实执行至少 3 个图内查询，并在可行时增加指定方向的未知关系检查。也可按照 `templates/queries.json` 创建 `/app/work/queries.request.json` 后单独运行查询与导出。查询结果必须有结果子图和支撑证据；空图内结果只能写 `empty/undetermined`，不能声称论文否定该关系。

查询完成后再导出，不能先以空图报告代替执行。实际打开预览检查节点不重叠、来源分簇、完整标签、类型颜色、边关系标签和图例。JSON/GraphML 节点与边数应一致。

## 5. 输出契约、状态和增量

立即对照 `schema/result-contract.md` 检查字段；特殊字段名或嵌套结构使用 `/app/work/contract-values.json` 适配，值必须来自真实运行结果。不得用示例代替正式案例。

运行状态只允许据实填写：

- `success`：两来源均有实质证据，存在有效边，至少 3 个查询，PNG 成功，必需字段与校验通过；
- `partial`：有可复核成果但存在未完成阶段、隔离记录、未解决关系冲突、缺图或契约缺项；
- `undetermined`：没有证据有效的实体，不能形成科学图谱；
- 拒答必须记录具体依据与人工接管点，不能伪装为上述成功状态。

加入新论文时传入 `--previous-graph /input/previous-graph.json`。保留可匹配旧 ID，在 `changes.json` 记录新增、保留、修改和移除。没有旧图只能写建立基线。旧边在新输入中消失不等于论文撤回。

## 预算与收尾

执行预算为 64 次模型请求、900 秒、单次响应 16384 token。避免重复打印全文：依据批次读取，先保存完整初稿，再只修复校验报告指出的问题。不要为追求覆盖率在无证据时继续生成事实。

收尾检查：

1. `output-validation.json.passed=true`；若不通过，修复真实原因或保留部分状态。
2. `result.json.case_id` 与输入一致，`output_contract` 无意外缺项/空值。
3. 主/次论文标题、DOI、作者没有串用；两份材料都在图中保留来源。
4. 节点和边全部通过短引回查，合并与不得合并有证据依据。
5. 至少 3 个实际查询及其子图存在，未知关系未被表述为否定。
6. `report.md` 覆盖概览、实体、关系、合并/冲突、查询、证据索引、未报告项与变更记录。
7. 检查 `examples/` 仅为明确标注的合成接口示例，不混入正式案例结果或凭据。

依赖、版本和安装见 `references/dependencies.md`；独立调用见 `references/usage.md`；最小调用见 `examples/run.md`。
