# IMRaD 归类与阅读卡

## 先保留原章，再归一化语义

Title、Abstract、Introduction、Methods、Results、Discussion、Conclusion、References、Supplementary 是归一化输出的相对条目，不是要求每篇论文都有这些标题。Materials and Methods、Patients and Methods、Experimental Section、Online Methods 等可映射 Methods；Results and Discussion 这类联合标题保留联合语义，不拆造层级。没有标题或非 IMRaD 文献可保留 `Unknown`，人工阅读原始目录后再建议归属。

`config/imrad.json` 记录角色和别名。解析器的初步分类是带置信度的结构候选，不是科学解释。

## 每张阅读卡的六项

1. `section_imrad`：原节的 IMRaD 归属，同时另存实际标题。
2. `section_role`：该节的语义职责一句话。Methods 用可复现的操作与参数，Results 用观察与统计结果，Discussion 用意义、比较和局限；不得把作者 Discussion 的推测写成 Results。
3. `source`：实际文件名、物理页码、`block_id` 和/或 bbox，必要时原印刷页另列。
4. `original_quote`：连续、逐字、至多 25 个 Unicode 字符的原文片段；不插入省略号或改写。需要保留完整语义时使用多个锚点，而不是扩大单条引文或截断数字。
5. `professional_explanation`：包含原文表述、便于读者理解的解释、标准定义与独立外部出处。无权威释义时标 `missing`，不得拿模型记忆冒充标准定义。
6. `relation_to_conclusion`：根据正文结论和邻近上下文判定支撑、限定或不相关，并把推理标为 `inferred`。证据不足以完成该判断时写 `missing`，不能依词共现直接宣称支撑。

## 结果呈现顺序

先用一句话总结当前可证结论，随后列结构化字段与阅读卡，再列证据锚点，最后列未报告、无法识别、冲突和推断边界。翻译和问答都要沿原章节组织；不能因用户只给一个名词就只产生脱离原文的解释。
