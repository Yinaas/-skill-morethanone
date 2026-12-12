# 阅读15｜文献知识图谱构建：提交说明

作品：`evidence-literature-graph`  
公开目录：https://github.com/Yinaas/-skill-morethanone/tree/main/evidence-literature-graph

## 好任务

多篇科研阅读不仅需要摘要，还需要把原文中的研究者、材料、方法、任务、指标和结论转换为可计算、可审查的知识结构。跨篇时，同名方法可能是别名，同名材料却可能是不同样品；共现、转述和推测也不能冒充直接实验关系。

本作品针对这一证据治理问题，将节点、关系、来源和 JATS 段落短引共同管理，支持跨篇对齐审查、冲突并存、真实查询及结果子图回溯。它不把通用语言理解能力当作补充缺失数据或关系的依据，也不把文件数量当作独立论文数量。

## 好作品

### 能力主线

- **证据绑定的抽取**：节点和边均要求 `source_id + paragraph_id + 原文连续短引`，区分作者直接陈述和二手转述。
- **作用域对齐**：显式全称—缩写可经审查跨篇合并；物理样品、模型实例、指标观测和条件不同者保持分离。
- **受控关系**：支持使用、执行、测量、比较、优于、支持、矛盾；记录方向、条件、归属和证据强度。
- **真实查询**：提供实体定位、邻域、关系筛选、证据回查、最短路径和指定方向关系核验，返回结果子图与证据。
- **增量更新**：可接受旧图，保留可匹配 ID，并记录新增、保留、修改和移除。
- **一致导出**：生成 JSON、GraphML、按来源分簇的 PNG 预览和完整 Markdown 报告。

### 流水线

`prepare` 读取实际输入、建立独立来源与 JATS 段落索引、切分阅读批次，并先写恢复版结果。Agent 逐篇阅读原文后生成原始实体和关系候选。确定性脚本依次完成短引校验、实体对齐、关系 domain/range 校验、建图、查询、导出和结果契约适配。所有阶段写入 `/app/work/trace.jsonl`，最终产物写入 `/app/output`。

```bash
python3 /skills/weekly-skill/scripts/run_pipeline.py prepare \
  --input /input --work /app/work --output /app/output
# Agent 按批次阅读并写入原始候选与对齐决策后：
python3 /skills/weekly-skill/scripts/run_pipeline.py finalize \
  --input /input --work /app/work --output /app/output
python3 /skills/weekly-skill/checks/validate_outputs.py \
  --input /input --output /app/output
```

受控词表见 `schema/ontology.json`；动态 `output_contract` 适配见 `schema/result-contract.md`；完整说明见 `references/usage.md`；异常接管见 `references/failure-handling.md`。本语料没有 PDF 页码，输出仅使用 JATS 段落定位。

## 好效果

本目录的 `VALIDATION.md` 记录了实际命令检查结果及局限，`examples/` 提供明确标注的合成双论文最小调用。

- 合成完整运行得到 12 个有效原始实体、10 个有效原始关系，对齐后 11 个节点、10 条边。
- 实际执行 4 个查询，其中 3 个返回结果、1 个以 `undetermined` 表达指定方向关系无法确定；结果子图与证据均已落盘。
- 独立审计通过：原 output_contract 的 9 个字段齐全且非空，节点/边短引回查通过，GraphML 可解析，PNG 为真实渲染文件。
- 跨篇只合并经原文定义和审查支持的通用方法别名；不同样品、对象或条件的指标观测不合并。
- 使用上一版图谱复跑时，11 个节点 ID 与 10 个边 ID 全部保留，变更日志为保留记录。
- 材料缺失、模拟损坏 PDF、错误短引、同名异物、相反优劣关系和查询无结果均具有明确测试产物或回归记录。
- `skill-creator` 官方结构检查和本地 UTF-8 文本包检查通过；正式提交前以最终包检查结果为准。

这些数据仅证明本地合成接口、确定性行为和异常路径。**未运行组织方三个正式案例，未进行官方 DeepSeek Harness 的加载/不加载 Skill 同输入对照，因此不声称已产生平台质量增益、效率增益或具体得分。** 平台固定案例和白板仍应由实际评测生成。
