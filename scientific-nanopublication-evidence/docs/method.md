# 原子断言、证据绑定与复核方法

## 1. 适用范围与事实边界

本方法面向科研论文及其明确附带的图注、表格、补充材料与勘误，统一支持解析、翻译、问答、提取、核验和知识结构化。任务类型只改变 Stage 6 的契约字段呈现，不改变断言与证据标准。

事实仅来自当次实际输入。文件名、领域标签、标题先验、模型记忆、检索摘要和常识均不得替代原文。来源元数据也只能取自当次案例、PDF 元数据或可定位的原文。外部检索不属于本运行流水线；无法访问原文时返回 `PDF_UNAVAILABLE`，不能依据相似论文生成答案。

## 2. 原子断言拆分

### 2.1 一断言一谓词

每条记录只能含一个可独立证伪的主谓宾关系。并列结论、不同结局和多个独立测量分别拆分：

- `A 升高且 B 降低` → `A increases …` 与 `B decreases …`，不写成一个 `has_property` 大字段。
- `A 在队列甲有效，在队列乙无效` → 两条断言，队列分别进入 `population`。
- 多个统计指标若各自对应独立结果，可拆为 `measured_as` 多条；指标只是同一结果的置信区间或 P 值时，保留在同一断言的 `magnitude`，不重复制造结论。
- 仪器、软件和实验步骤参数仅在题目要求或构成研究结论的必要限定时抽取，避免把方法细节批量断言化。

### 2.2 因果拆链

`A 通过激活 B 导致 C 下降` 至少拆为：

1. `A activates B`；
2. `B decreases C`，保留作者明确给出的中介/条件。

若另生成 `A causes C` 的间接断言，其 `linked_from` 指向上述两条断言，并在 `confidence.rationale` 中写明推理链。只有原文显式表述的复合因果关系才能用 `direct` 证据；纯拆链整合为 `indirect_inference`，`confidence=low`。`linked_from` 只能引用断言 ID，不能引用 DOI 或网址。

### 2.3 限定词是命题的一部分

人群、物种、细胞、数据集、剂量、时间、比较组、统计调整、实验条件、效应方向、幅度、区间、显著性和适用范围都应保留。带完整限定的单关系句仍是一条合法断言：

> X 在 Y 条件下使 Z 降低 30%（p<0.05）。

省略剂量或病例范围可能改变真值，不能把限定放入不支持该断言的“上下文注释”。同一限定来自相邻句且确有必要时，可绑定两条连续证据，`sufficiency=scattered`，置信度不高于 medium。

### 2.4 否定、不确定与冲突

- `未观察到显著差异` 保留为否定/未检出命题，不能表述成绝对不存在，也不能静默丢弃。
- `可能、提示、推测、suggest` 等强度不得升级为确定因果；直接引文可保留，但置信度与陈述应反映作者限定。
- 同一限定下证据值、方向或结论不相容时，双方断言和引文均保留，在 `/app/work/uncertainty.json` 写 `CONFLICTING_EVIDENCE` 及受影响 ID；不同条件导致的合理差异不是冲突。
- 材料未报告某个字段不等于该字段为 false；使用 `null` 并保留字段。无法解析代词、OCR 字符或图表结构时使用 `AMBIGUOUS_REFERENCE` 或相应不可读说明，不猜实体。

### 2.5 比较与关系方向

`A 优于 B` 是一条 `outperforms`：`subject=A`、`object=B`，指标与数据集保留在限定或客体上下文。禁止因领域常识、预期结果或数值大小重排主体客体。`A increases B` 与 `B increases A` 不互为等价写法。关系不在固定受控词表中时，保留 `relation_raw` 原动词，并选择最弱的 `reports` 或交 Stage 5 复核，而非自造闭集关系。

### 2.6 代词与实体规范化

抽取前先把 `it / this effect / the inhibitor / 该抑制剂` 回指到具体实体。《statement_text》仍保留原句，`subject.text` 使用证据片段中可定位的实体表面形式。如必须跨句回溯，需绑定含实体的充分证据并降级；回指无法唯一确定则登记而不抽成事实。`normalized` 只做稳定实体归一与去重，不声称已经完成外部本体消歧。

## 3. 最小充分证据

### 3.1 最小性

选择能够独立判断该断言真假的**最短连续原文片段**，通常 1–2 句。不得整段、整栏或整篇粘贴。片段必须覆盖主体、关系、客体和改变真值的限定；过短以致抽掉否定、比较对象、条件或数值单位的 quote 不合格。

### 3.2 充分性

- `minimal_sufficient`：单条 quote 独立覆盖完整命题；可获得 high 的必要条件之一。
- `partial`：覆盖部分命题或部分限定，整体至少 `partial`，不能用 high。
- `scattered`：需多个不同片段共同支撑，每片均逐字核验，整体置信度不高于 medium。

证据角色除支持外还需注意矛盾材料。不得删除不支持其预期结论的原文。只有作品明确提供的勘误规定替换关系时，才按勘误和原文分别记录版本与结论。

### 3.3 直接与间接

`direct` 表示原文显式陈述该命题；`indirect_inference` 表示由多条证据推理而来。间接断言必须有 `linked_from` 和 rationale 推理链、置信度 low，且不得伪装成原文结论。问答任务若引用间接断言，还应能通过 ID 回到支撑它的直接断言。

### 3.4 图、表与补充材料

结论来自图表时，quote 应来自实际可抽取的图注、表注或单元格原文，`evidence_type=figure/table` 并填 `figure_id/table_id`。图注提及趋势不等于图内数值已被读取；不能凭柱长、点位置或图像面积推算未报告值。没有可靠视觉工具时保留 `unreadable` 或 partial 说明。补充材料证据须标 `supplementary` 并记录实际补充文件，不混入正文页码。

### 3.5 主体一致性硬检查

至少一条已核验支持 quote 必须含 `subject.text` 的规范化表面形式；脚本不以此替代语法角色判断。Agent 还需核对 quote 中谁施事、谁受事、谁是比较基准。缺主体通常意味着主体混淆、抽取了隐式论断或 quote 太短，应退回 Stage 3/4，而不是强行通过。

## 4. 逐字核验与定位回算

`pdf_extract.py` 保留页、节、段、句和原始文本派生层，`verification_corpus.txt` 是证据偏移的唯一基准。核验对 corpus-recovered quote 同时做 Unicode NFC 与连续空白折叠；词序、数字、正负号、单位、拼写均不得变化。

脚本在规范化 corpus 中查找 quote 的全部出现位置，仅接受落在同一源段内的连续命中。重复 quote 可用 Agent 提供的 page/paragraph 提示消歧，随后**重新计算** page、section、paragraph、sentence 和 `[char_start,char_end)`；不信奉手工偏移。匹配失败时不改词修复文件，只把原候选和断言 ID 写入 `retry_queue.jsonl`。

Agent 最多重新选 quote 一次。仍失败则标 `EVIDENCE_NOT_VERBATIM`；没有材料支撑则标 `EVIDENCE_NOT_FOUND`，仅在确实存在间接推理时使用 indirect_inference。`verified_quote_ratio` 由最终导出证据重算，不能由 Agent 自报代替。

## 5. 去重与合并

去重键为：

```text
(normalized_subject, relation, normalized_object, all_six_normalized_qualifiers)
```

键相同且 `negation` 一致时合并，选择稳定的最小 ID，按 page/paragraph/offset/quote/type 排序并保留全部不同证据位置；原 ID 进入 `merged_from`。正常证据合并不是 QC 错误，不应把成功结果降级。

若同键但否定不同，保留 `DEDUP_NEGATION_CONFLICT` 并复核谓词、条件和原文极性；不得静默覆盖任一方。两个断言若只是文字相似，但剂量、队列、对象、关系方向或时间不同，不得合并。下游字段仍引用被合并 ID 时，须同步更新引用记录，不留下悬空 ID。

## 6. 契约化答案与翻译

- 所有案例均先生成 nanopublication 集合；问答/翻译只是 Stage 6 的附加呈现。
- `contract_values.json` 仅使用 `output_contract` 中的原键名与类型；不得用固定 `answer` schema 替代原契约。
- 答案中的关键事实应能通过 nanopublication ID、原文 quote 和 locator 回查。
- 译文保留原命题的数值、单位、条件、否定和作者不确定强度；证据 quote 保持源语言原文，不以译文充当逐字证据。
- 材料不能回答时，契约值为安全空值/`cannot_determine` 形式（以原类型为准），并附 `FIELD_MISSING` 或具体 reason，不借常识补答。

## 7. 覆盖、预算与降级

Abstract、Results、Discussion、Conclusion 切块优先，其次其他正文与 Methods，References 最后。默认块长 3000 字符，实际调用还需保证任务 token 不高于 3000、预期输出不高于 8000 tokens，单次草稿至多 15 条断言。长文按块顺序覆盖，未覆盖块必须列出。

模型调用软预算：拆解 12、证据绑定 10、QC 裁决 4、重试预留 6，合计不超过 32；至少留 32 给 Harness 与附加任务。PDF 解析、分段、核验、定位、去重、导出和 schema 检查不花模型调用。接近 900 秒或 64 请求上限时，保留已核验产物并列明未完成范围，诚实 partial 优于全量崩溃。

## 8. 可重复性

同一 case 与材料指纹应产生相同语义 ID、去重次序和断言排序。运行/抽取时间真实记录但不进入断言或 run ID。重复自检至少比较 ID 集、subject/relation/object、限定、否定、quote、定位与 result hash；内容或 Skill 版本改变时，允许并解释结果差异。
