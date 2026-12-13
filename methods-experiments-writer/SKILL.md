---
name: methods-experiments-writer
description: >-
  用于依据真实论文、配置、日志、代码、数据说明和半成稿撰写或修订「方法与实验章节」、Methods / Experiments section 的学术写作；特别适合参数表、来源追溯、复现清单、数据集划分、对照实验、冲突对齐与缺口追问。通过“抽取要素—对齐正文—发现缺口并追问”保证六类要素完整且数字可复核。不适用于无材料的泛化写作、凭常识补实验、纯文献检索或只需要语言润色而不需事实核验的任务。
---

# Methods & Experiments：来源驱动的章节写作

## 1. 用途、适用条件与判断规则

本 Skill 以**“参数与来源”驱动的全要素一致性写作**为定位：确定性脚本先抽取实际材料中的事实，Agent 再完成语义判断和成稿。必须覆盖六类要素：方法步骤、实验设置、参数与来源、数据集与划分、对照实验、可复现性与限制条件。材料未提供的类别写“材料未提供”并追问，不得为凑齐结构而编造。

适用前提是存在可读取的 `/input/case.json`、`/input/task.md` 和案例材料。输入可能包含 PDF 原文、配置、日志、代码、LaTeX/Markdown 草稿或 Office 文件；没有预抽取答案层。必须读取真实内容，文件名只可作为草稿识别提示，不可据文件名或领域标签推断科研事实。

本 Skill 不是填空模板。核心能力是：

1. 从配置、日志、代码和文档生成六类事实—来源映射；
2. 将草稿中的数值和版本与材料逐项对齐，区分 `consistent/conflict/unsourced`；
3. 把缺失、解析失败和冲突转化为有定位、有影响说明的作者问题；
4. 仅使用可回溯事实写作，保留修改记录和诚实状态。

## 2. 输入、资源与预算约定

- 默认输入：`/input/case.json`、`/input/task.md`、`/input/` 下真实材料。
- 工作目录：`/app/work`；最终产物：`/app/output`。
- 资源均相对本 Skill 根目录引用。先切换到本 Skill 根目录，再执行下文的 `python3 scripts/...`；不要复制资源到输入目录。
- 资源入口：`environment/resources.yaml`。详细接口见 `docs/USAGE.md`，失败经验见 `docs/FAILURE_MODES.md`。
- 禁止网络访问、预制答案、正式案例硬编码和虚构 benchmark。不要假设任何第三方工具存在；脚本会探测并降级。

预算守卫：官方单案例预算为 64 次模型请求、900 秒、单次响应 16384 tokens（含推理）。解析、对齐、校验、组装全部交给脚本；模型请求只用于语义补充、冲突问题与写作。每阶段完成立即组装检查点，避免最后才写结果。预算将尽时停止扩展性润色，优先保存契约字段、可用成稿、来源和限制。

## 3. 六阶段操作规程

### S0：输入解析与最早检查点

1. 读取实际 `case.json` 与 `task.md`，提取 `case_id`、体裁、受众、语言、格式、指定文件名和 `output_contract` 的全部原始键。
2. 创建 `/app/work` 和 `/app/output`。不要根据案例名称猜测学科或答案。
3. 立即运行：

```bash
python3 scripts/assemble_output.py --status partial --status-detail "S0 checkpoint: discovery and writing not completed"
```

组装器会保留所有契约键；尚无值的键为 `null` 或 schema 指定的空容器，并明确记为未填。不得用貌似合理的科学值填充。

### S1：材料清点与解析

```bash
python3 scripts/discover_inputs.py
```

输出 `/app/work/inventory.json` 和实际抽取文本。脚本递归扫描，按扩展名与真实内容嗅探类型，记录哈希、角色、解析器、行数与失败原因。PDF 依次尝试 `pdftotext`、`pypdf`；Office 使用本地 XML 解析。失败文件进入异常并在 S4 形成缺口，绝不推断其内容。

检查 `role`：自动草稿识别可能漏报或误报。Agent 必须查看实际文本后纠正调用参数；数据说明不得仅因是 Markdown 就当成草稿排除。

### S2：六类要素抽取

```bash
python3 scripts/extract_elements.py
```

输出 `/app/work/elements.json`，顶级键为 `steps/setup/parameters/datasets/baselines/reproducibility`。每条记录含 `fact_id/value/unit/applies_to/source.file/source.locator/evidence/confidence`。配置优先使用键路径，文本使用行号，PDF/Office 使用页与行。`confirmed` 指材料直接记载，`inferred` 指需要语义解释；它不是科学结论可靠性的评分。

语义步骤或表格关系未被脚本识别时，写 `/app/work/agent_elements.json`：

```json
{"records": [{"category": "steps", "name": "semantic_step", "value": "实际步骤陈述", "source": {"file": "实际相对路径", "locator": "实际行/页/章节"}, "evidence": "原文片段", "confidence": "confirmed"}]}
```

补充必须引用清点过的实际文件并给出定位。写完重跑 S2；不得直接手改 `elements.json`，否则断点续跑会丢失补充。脚本不会把语义抽取当作完整证明，Agent 应抽查原始上下文和 `applies_to`。

### S3：正文对齐

```bash
python3 scripts/align_draft.py
# 自动识别不可靠时：
python3 scripts/align_draft.py --draft /实际路径/草稿.md
```

输出 `/app/work/alignment_report.json`。逐条处理：

- `consistent`：数值可匹配，但仍须核对名称、阶段、作用对象与单位；数值相同不自动证明语义相同。
- `conflict`：同名上下文存在不同材料值。不得擅自改材料值或静默选一个；列出候选事实 ID，交作者确认。
- `unsourced`：没有材料依据。不得保留为成稿事实；删除或改为具体 `〔待确认: …〕`，并记录修改。

脚本主要对齐数值和版本。Agent 必须另做语义论断检查：数据集名称、基线身份、同预算声明、指标方向、统计显著性和限制条件均需来源，不得因“没有数字”而跳过。

### S4：缺口与一次集中追问

```bash
python3 scripts/find_gaps.py
```

输出 `gaps.json` 与 `questions_for_author.md`。每条包含缺口类别、具体影响、证据和可直接发给作者的问题。类别为空时写“材料未提供”，不得写成“不适用”；只有作者明确确认后才能写“不适用”。

优先处理会使实验无法复做或结论失真的问题：数据版本/划分、环境/命令、同名参数冲突、基线预算、重复次数、种子与统计方式。追问应一次问全，不用“请补充细节”代替具体字段。

### S5：受来源约束地写作

1. 按 `task.md` 指定体裁、受众、语言和格式写成稿；未指定文件名时使用 `/app/output/methods_experiments.md`。
2. 用 `templates/element_checklist.md` 逐项核对，用 `templates/param_table.template.md` 汇总参数。章节通常包括：
   - 有序方法步骤：输入、操作、输出，以及材料明确给出的判断条件；
   - 实验设置：训练/验证/测试分离，硬件、软件、环境、种子、重复次数；
   - 参数表：名称、原始取值、单位、作用对象、来源与置信度；
   - 数据集：名称、版本、规模、预处理、划分、随机方式和子集用途；
   - 对照：基线版本、实现来源、预算一致性、指标与统计方式；
   - 复现清单：代码版本、环境、数据获取、从预处理到评测的命令；
   - 限制：仅写材料支持的具体失效场景，不写“结果可能不泛化”等无定位套话。
3. **成稿中的每一个数字、版本、比例、命令与关键事实必须能在 `elements.json` 或补充事实中找到来源。** 找不到的一律不写成事实，转为 `〔待确认: 具体事项〕` 并进入缺口。参数表来源列写事实 ID；正文其他数字在句末、表注或并排的修改记录中给事实 ID，确保可回查。
4. 对冲突保持开放，不能用“以配置为准”自行覆盖，除非 `task.md` 明确指定权威优先级或作者已确认。对无来源草稿内容的删除/待确认化写修改记录。
5. 在 `/app/work/contract_values.json` 逐键填写 `output_contract` 要求的值，键名原样、类型相符。契约值应指向真实成稿/映射或包含任务要求的实际内容；不要新增替代键。
6. 在 `/app/work/change_records.json` 写修改数组，每项含 `location/before/after/reason/source`。必要时写 `run_summary.json` 记录实际异常和不确定性。
7. 立即保存检查点：

```bash
python3 scripts/assemble_output.py --manuscript /app/output/methods_experiments.md --status partial
```

### S6：组装、预览与最终核验

若产物为 Markdown、Office、幻灯片或图示，运行真实渲染；其他格式按 `task.md` 调整输入：

```bash
python3 scripts/render_preview.py --input /app/output/methods_experiments.md
python3 scripts/assemble_output.py --manuscript /app/output/methods_experiments.md --status partial
```

渲染结果可能是 `rendered/html_only/unavailable`。只列实际存在的文件；工具不可用时保留限制，不能声称 PDF/PNG 成功。Office 或图示若由任务指定其他实际路径，应把 `--input` 指向该文件。

最终 `result.json` 必须包含：

- `case.json/output_contract` 的全部原始字段及 `case_id`；
- 契约未占用时的 `status/status_detail/artifacts/fact_source_map/uncertainties/change_records/human_confirmation_needed/errors`；
- 真实产物路径和每条事实的文件、定位、置信度与 `confirmed/inferred/missing/conflict` 状态。

`success` 仅用于全部契约字段有值、成稿存在、自动检查无开放缺口且 Agent 已完成语义复核的情况。部分成稿、解析失败、开放冲突、未确认缺项或契约空值均为 `partial`；主任务未完成才为 `failed`。`status_detail` 必须写具体限制。

## 4. 异常处理表

| 异常 | 必做行为 | 状态与降级 |
|---|---|---|
| 材料缺失 | 指明缺哪类、影响哪个要素、向作者问什么 | 有部分成稿则 `partial`；无法主写则 `failed` |
| 配置/草稿冲突 | 保留双方来源和候选事实 ID，不静默选值 | 正文具体待确认，`partial` |
| 参数无来源 | 删除或待确认，记录修改，不补默认值 | 进入缺口与人工确认，`partial` |
| 数据集版本不明 | 不写版本；追问名称、修订、规模、划分、获取方式 | 明确复现限制，`partial` |
| 权限不足 | 记录实际文件、操作和系统错误；不假设已读取 | 其余材料继续，结果 `partial` 或 `failed` |
| PDF/Office/结构化解析失败 | 尝试已实现的本地 fallback；记录 parser 与错误 | 请求文本/重导出，内容留空而非猜测 |
| 预算将尽或中断 | 停止润色，运行组装器保存最佳检查点 | 保留 `partial`、来源、缺口、异常 |
| 预览工具不可用 | 保留可编辑成稿和真实 HTML（若能生成） | 记 `html_only/unavailable`，不伪造 PDF/PNG |
| 补充事实无有效来源 | S2 非零退出；修正文件路径和定位后重跑 | 禁止把该补充带入成稿 |
| output_contract 字段未填 | 保留原键和空值，列出缺键 | 自动保持/降为 `partial` |

## 5. 人工确认与修改约定

人工确认项必须可执行，例如“请确认 `training.batch_size` 的权威记录：草稿第 4 行与配置键不同”，而不是“请检查实验”。作者回复若成为新事实，应保存为案例提供的实际材料或明确标识的作者确认记录，再进入来源映射；不要在 Skill 内硬编码回复。

修改记录至少覆盖：无来源内容删除、冲突待确认化、经来源支持的草稿修正、格式/结构调整。语言润色若没有改变事实可概括记录；任何参数变化必须逐项记录 before/after/reason/source。

## 6. 最终自查

1. **契约**：比较 `output_contract` 键集合与 `result.json`，检查 `case_id` 原样一致；无缺键、无改名。
2. **六类完整性**：逐类检查成稿或“材料未提供”说明，不跳过空类别。
3. **逐数追溯**：抽取成稿全部数字、版本、比例和命令，逐一定位事实 ID；数值匹配后再核语义和单位。
4. **冲突与缺口**：`conflict/unsourced` 均已进入 `gaps_and_questions.md`，没有擅自裁决或残留无来源数值。
5. **复做性**：读者能按步骤、环境、种子、命令和数据版本复做；缺哪项就有对应追问。
6. **修改与边界**：`change_records.md` 与实际差异一致，限制指向具体场景，无套话。
7. **状态与预览**：状态与开放问题一致；产物路径真实存在，预览状态与 `preview_report.json` 一致。
8. **稳定性**：相同输入重复运行结果一致；材料变化时从 S1 重建，不混用旧检查点。

满足这些检查后仍应保留实际局限；自动脚本不能证明科学论断的语义正确性，也不能替代作者确认。
