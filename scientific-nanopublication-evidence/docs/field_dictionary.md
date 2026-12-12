# 字段字典（nanopub-deterministic-1.0.0）

## 1. 表示约定

- JSON 使用 UTF-8；`null` 表示当次材料未报告或无法可靠提取，不表示科学上的“无”“阴性”或数值零。
- 所有证据字符偏移都是 **0-based、end-exclusive** 的 Unicode 码点区间 `[char_start, char_end)`，指向 `/app/work/verification_corpus.txt` 经 Unicode NFC 与连续空白折叠后的文本。
- 物理页码从 1 开始，不等同于论文印刷页眉页码。`statement_text` 是断言来源的完整原句；`quote` 是支撑断言的连续原文片段，二者均不得凭记忆补写。
- 必备键即使未知也保留；数组未知时保留 `[]` 并登记原因，字符串未知保留 `null`，契约占位字符串可暂为 `""` 但必须有 `FIELD_MISSING`。
- 顶层先包含 `case_id`，再逐字镜像 `case.json.output_contract` 声明的字段；固定字段如下。实现中的 JSON 键按稳定顺序序列化，键序不承载科学语义。

## 2. 顶层结果

| 名称 | 类型 | 必填 | 定义 | 示例 |
|---|---|---:|---|---|
| `case_id` | string | 是 | 逐字复制输入案例标识，不从文件名推断 | `"case-reader-017"` |
| `<output_contract field>` | 按契约 | 是 | 每个声明字段均镜像键名、结构及类型，由 Stage 6 填入材料支持的答案或知识结构 | `"answer": "..."` |
| `nanopublications` | array[nanopublication] | 是 | 去重后的原子断言全集，按 `id` 稳定排序 | 见第 3 节 |
| `run_status` | object | 是 | 运行状态、覆盖阶段、真实时间与模型请求计数 | 见第 7 节 |
| `sources` | array[object] | 是 | 实际材料路径、SHA-256、抽取器、页数、状态及从材料获得的元数据 | 见第 8 节 |
| `uncertainty` | array[object] | 是 | 未报告、证据不足、冲突、模糊指代、范围遗漏和运行降级；无未决项时为 `[]` | 见第 9 节 |
| `change_records` | array[object] | 是 | Stage 0–6 的操作与产物审计链 | 见第 10 节 |
| `metrics` | object | 是 | 最终导出物上重算的质量与成本指标 | 见第 11 节 |

## 3. `nanopublication`

| 名称 | 类型 | 必填 | 定义 | 示例 |
|---|---|---:|---|---|
| `id` | string | 是 | `a-` + 语义规范文本 SHA-1 的前 8 位小写十六进制；同一 case、同一语义重复运行一致 | `"a-1f2e3d4c"` |
| `assertion` | object | 是 | 一个可独立判断真假的主谓宾关系及限定 | 见第 4 节 |
| `evidence` | array[evidence] | 是 | 支撑该断言的直接、图表、补充或间接证据；无证据时为空并降级 | 见第 5 节 |
| `provenance` | object | 是 | 断言—证据—论文—版本—运行来源链 | 见第 6 节 |
| `confidence` | object | 是 | 证据支持强度及一句可审计理由，不是统计显著性 | `{"level":"high","rationale":"..."}` |
| `status` | enum | 是 | `success / partial / cannot_determine / refused` | `"success"` |
| `status_reason` | string/null | 是 | 成功为 `null`；失败时使用规定 reason code，可含确定性 QC 组合原因 | `"EVIDENCE_NOT_VERBATIM"` |
| `merged_from` | array[string] | 合并时必有 | 被合并记录的原 ID；正常去重不降低状态 | `["a-1f2e3d4c"]` |
| `qc_flags` | array[string] | 有检查时 | 确定性检查或复核标志 | `["SUBJECT_NOT_IN_SUPPORTING_QUOTE"]` |

ID 的规范文本由 `case_id`、规范主体、`relation`、规范客体、六个规范限定键及 `negation` 组成；Unicode NFC、空白折叠、trim、casefold 后以排序键的紧凑 JSON 计算 SHA-1。`statement_text` 不进入 ID，因此同一断言的双Chunk证据不改变 ID；同一句的因果子断言因主体/关系/客体不同而有不同 ID。

## 4. `assertion`

### 4.1 主体与客体 `subject` / `object`

| 名称 | 类型 | 必填 | 定义 | 示例 |
|---|---|---:|---|---|
| `text` | string | 是 | 原文表面形式；代词已回溯时使用该实体的原文名称 | `" inhibitor X"`（实际值不含人为首尾空格） |
| `normalized` | string | 是 | 用于稳定比较与去重的规范名，不要求外部数据库检索 | `"inhibitor x"` |
| `entity_type` | string/null | 是 | 紧凑场景使用 `gene / drug / disease / method / metric / material / organism / other`；跨领域案例允许更精确的本体标签，未知为 `null` | `"drug"` |
| `object.value` | any/null | 是 | 数值或布尔测量值；描述性客体用 `null`，不可用 0/false 填补未知 | `30.0` |
| `object.unit` | string/null | 是 | 原文单位，保留 `%`、`nM` 等形式 | `"%"` |

`subject` 与 `object` 均有 `text/normalized/entity_type`；只有 `object` 另有 `value/unit`。主体必须是证据中的施事、比较对象或被描述实体，而非仅凭共现猜定的实体。

### 4.2 关系与限定

| 名称 | 类型 | 必填 | 定义 | 示例 |
|---|---|---:|---|---|
| `relation` | string | 是 | `relation_vocabulary.yaml` 的 20 个闭集关系之一 | `"decreases"` |
| `relation_raw` | string | 是 | 原文动词或短动词短语，供映射审计 | `"reduced"` |
| `qualifiers` | object | 是 | 影响命题真值的所有范围限定；六个键始终存在 | 见下表 |
| `negation` | boolean | 是 | 命题是否带否定/未检出意义；“未观察到显著差异”不能丢成阳性结论 | `true` |
| `statement_text` | string | 是 | 来源完整原句；跨Chunk去重时保留首个非空稳定值 | `"X reduced Y by 30% in Z."` |
| `linked_from` | array[string] | 是 | 因果链或间接推论所依赖的其他 **断言 ID**；无链接为 `[]`，不得填 DOI | `["a-ab123456"]` |

| qualifier 键 | 类型 | 定义 | 示例 |
|---|---|---|---|
| `population` | string/null | 人群、动物、细胞、材料体系、数据集或样本范围 | `"adults with type 2 diabetes"` |
| `condition` | string/null | 实验/分析条件、对照、模型、调整变量和适用范围 | `"after covariate adjustment"` |
| `dose` | string/null | 剂量、浓度、暴露、处理方式 | `"5 mg/kg"` |
| `time` | string/null | 时点、持续时间、随访或预测时域 | `"12 weeks"` |
| `magnitude` | string/null | 效应大小、百分比、相关强度、置信区间、显著性 | `"-30%; 95% CI ...; p<0.05"` |
| `direction` | enum/null | `increase / decrease / null`；相关极性等无法安全映射时保留原文于 `magnitude/condition` | `"decrease"` |

## 5. `evidence[]`

| 名称 | 类型 | 必填 | 定义 | 示例 |
|---|---|---:|---|---|
| `quote` | string | 是 | 能独立支撑断言的最短充分连续原文；只做空白银范化等价匹配，不改写词、数、符号 | `"X reduced Y by 30% in adults with Z."` |
| `evidence_type` | enum | 是 | `direct / indirect_inference / figure / table / supplementary` | `"direct"` |
| `locator` | object | 是 | 由脚本回算的真实位置；Agent 提供值只作重复引文消歧提示 | 见下表 |
| `verified` | boolean | 是 | 只有通过逐字连续子串与定位复核才为 `true` | `true` |
| `sufficiency` | enum | 是 | `minimal_sufficient / partial / scattered` | `"minimal_sufficient"` |
| `verification_status` | enum | 核验后有 | 单条证据核验状态 | `"success"` |
| `status_reason` | string/null | 核验后有 | 单条证据失败原因 | `null` |

| locator 键 | 类型 | 必填 | 定义 |
|---|---|---:|---|
| `page` | integer/null | 是 | 物理页码，从 1 开始；核验成功的文本证据必须有值 |
| `section` | string/null | 是 | 原章节标题或 `Unknown`，不强造 IMRaD 标题 |
| `paragraph_id` | string/null | 是 | `p{page}-k{page_paragraph_sequence}`，如 `p3-k2` |
| `sentence_id` | string/null | 是 | `{case_id}-p{page}-s{page_sentence_sequence}`；跨句证据记录首个重叠句 |
| `char_start` | integer/null | 是 | 规范语料中起点，0-based；核验成功必须有值 |
| `char_end` | integer/null | 是 | 规范语料中终点，不包含在引文内 |
| `figure_id` | string/null | 是 | 图表结论对应已检测的图或图注 ID；非图表为 `null` |
| `table_id` | string/null | 是 | 表格证据的表或表注 ID；非表格为 `null` |

## 6. `provenance`

| 名称 | 类型 | 必填 | 定义 |
|---|---|---:|---|
| `paper_title` | string/null | 是 | 来自案例元数据、PDF 元数据或首页真实标题，不从文件名猜测 |
| `authors` | array[string]/null | 是 | 原作者列表；只能获得首作者时不得伪装成完整列表，应记 uncertainty |
| `year` | integer/null | 是 | 原文出版年；预印本版本年份与正式出版年不同时保留版本说明 |
| `journal` | string/null | 是 | 实际期刊、会议或预印本平台名称 |
| `doi` | string/null | 是 | 原文或可信当次输入出现的 DOI；未出现则为 `null`，不据标题补造 |
| `version` | string/null | 是 | 版本、修订、预印本 vN、勘误状态；未知为 `null` |
| `extracted_at` | string/null | 是 | 本次实际 PDF 抽取的 ISO 8601 UTC 时间，不用于生成断言/run ID |
| `skill_version` | string | 是 | 本提交为 `nanopub-deterministic-1.0.0` |
| `pipeline_run_id` | string/null | 是 | 由 `case_id + skill_version + 输入 SHA-256` 确定性派生的运行标识 |

## 7. `run_status`

| 名称 | 类型 | 必填 | 定义 |
|---|---|---:|---|
| `status` | enum | 是 | 整体 `success / partial / cannot_determine / refused` |
| `reason` | string/null | 是 | 整体成功为 `null`；部分完成/失败为首要 reason code |
| `stages_completed` | array[integer] | 是 | 0–6 去重升序；等待模型文件时不得把 Stage 3/4 伪记为完成 |
| `started_at` | string | 是 | 实际开始时间，ISO 8601 |
| `finished_at` | string/null | 是 | 实际导出时间；骨架阶段为 `null` |
| `model_calls_used` | integer | 是 | 仅统计 Agent 用 `record-call` 登记的真实已完成模型请求，不由脚本虚增 |
| `elapsed_seconds` | number | 是 | 实际运行秒数，未发生系统暂停另行由平台记录 |
| `pipeline_run_id` | string | 运行后有 | 与 provenance 相同的确定性运行 ID |

## 8. `sources[]`

每项至少可能含 `path`、`sha256`、`status`、`reason`、`extractor`、`page_count`、`metadata`。`sha256` 是实际 PDF 二进制内容的 64 位小写 SHA-256；不可读文件为 `null` 并记录 `PDF_UNAVAILABLE`。`metadata` 只来自 PDF 元数据、首页确定性识别或当次案例，不凭外部记忆补作者、年份或 DOI。

## 9. `uncertainty[]`

题定公共字段为：

| 名称 | 类型 | 必填 | 定义 |
|---|---|---:|---|
| `item` | string | 是 | 未决项代码或简短名称 |
| `description` | string | 是 | 缺口、已尝试路径、影响及人工接管位置 |
| `affected_assertion_ids` | array[string] | 是 | 受影响断言列表；材料级问题为 `[]` |

实现同时保留同义审计字段 `code/message/fields/assertion_ids`，便于确定性校验和字段级定位；它们与公共字段指向同一事项，不重复计数。常见 `item/code` 为 `NO_TEXT_LAYER`、`PDF_UNAVAILABLE`、`EVIDENCE_NOT_FOUND`、`EVIDENCE_NOT_VERBATIM`、`CONFLICTING_EVIDENCE`、`FIELD_MISSING`、`BUDGET_EXHAUSTED`、`AMBIGUOUS_REFERENCE`。

## 10. `change_records[]`

每项含 `stage`（0–6）、`at`（实际 ISO 8601 时间）、`action`（完成操作）、`artifact_path`（产物路径），并有 `name/pipeline_run_id/detail` 补充语义。每个 Stage 完成后写入；同一 Stage 的重跑更新实际产物而不伪造模型调用。中间产物在 `/app/work`，最终结果在 `result.json`。

## 11. `metrics`

| 名称 | 类型 | 定义 |
|---|---|---|
| `assertion_count` | integer | 最终去重导出断言数 |
| `verified_quote_ratio` | number | 最终全部证据中 `verified=true` 的证据数 / 全部证据数；无证据为 0 |
| `direct_evidence_ratio` | number | `evidence_type=direct` 的证据数 / 全部证据数；无证据为 0 |
| `qc_flags` | array[string] | 最终 QC 的唯一标志代码，稳定排序 |
| `model_calls_used` | integer | 与 `run_status.model_calls_used` 一致 |
