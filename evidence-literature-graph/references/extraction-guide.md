# 语义抽取与对齐规则

## 实体

只使用 `researcher/material/method/task/metric/conclusion`。名称来自实际段落表面形式；规范化名称、别名和属性不得添加原文没有的数值或研究对象。研究者若只出现在元数据而没有正文 JATS 证据，不创建实质人物节点。

`identity_scope` 记录研究/样品/模型/数据集/条件作用域；它不是自由发挥的新事实。指标节点的 `attributes` 分别保留 `value/unit/subject/condition` 等原文值。同名而不同数值或条件者保持不同观测节点。结论保留 `certainty`，如 `stated`、`hedged_provisional`，不得把暂定结论改写为定论。

## 关系

只使用受控类型 `uses/performs/measures/compares/outperforms/supports/contradicts`。每条关系必须：

1. 端点已经通过实体证据校验；
2. `direction_verified=true`；
3. 短引直接支持类型与方向；
4. 保留条件与归属；
5. `direct` 只配 `direct_author_claim`，二手转述只用 `secondary`；
6. `tentative` 和 `co_occurrence_only` 不进入实边，而进入不确定性清单。

“X 高于 Y”不自动等于 `outperforms`，除非原文明确该方向是更优或上下文明确指标的有利方向并保留该限定。共同出现、参考文献罗列、作者身份、综述转述或模型常识都不能升级为直接实验关系。

## 对齐

全称—缩写应先在同一段或同一论文的显式定义中识别。跨篇合并必须写入 `alignment.input.json`，给出 `merge`、受控 `basis` 与针对证据的 `justification`。通用方法概念可以经审查合并，但物理样品、数据子集、模型实例、条件与数值观测不能由名称相似推出同一。

同名异物或不同作用域用 `keep_separate` 记录。无法判断用 `undetermined`，不要为了得到连通图而合并。保留所有成员 ID、原文短引和决策记录。

## 契约和保存

开始语义读取时检查 `output_contract`；不同字段名或嵌套形状用 `contract-values.json` 适配。未知、未报告与冲突分别表达。每篇完成即保存原始抽取；运行中断时保留恢复结果与失败原因，不用常识填补“看起来缺失”的字段。
