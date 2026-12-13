# 使用与方法说明

## 1. 用途与边界

`methods-experiments-writer` 以“参数与来源”为主线，完成“抽取要素 → 对齐正文 → 发现缺口并追问 → 受来源约束地写作”。流水线覆盖方法步骤、实验设置、参数、数据集与划分、对照实验、可复现性与限制条件六类要素。

公开仓库：`https://github.com/Yinaas/-skill-morethanone`；本 Skill 位于 `methods-experiments-writer/`。仓库中的其他目录属于各自 Skill，不是本包的运行依赖。

适用于依据真实论文、配置、日志、代码、数据说明和已有草稿撰写或修订 Methods / Experiments 章节。不是通用聊天、纯文献检索、实验结果生成器，也不应在没有材料时凭领域常识补全论文。结构化脚本提供候选事实和检查证据，Agent 负责语义归类、冲突裁决请求与章节表达；数值相等不自动等于语义相同。

## 2. 依赖与安装

Skill 本体仅需 Python 3 与标准库，不访问网络。将完整目录作为 Skill 安装，保持相对路径不变；资源入口为 `environment/resources.yaml`。官方评测安装目录由平台提供，本地使用时可放在任意目录。

以下工具按实际可用性降级，缺失不触发联网安装：

| 工具 | 用途 | 缺失时行为 |
|---|---|---|
| `pdftotext` | PDF 文本抽取 | 探测 `pypdf`；两者均不可用则记解析缺口 |
| PyYAML | 完整 YAML 解析 | 使用标量键值 fallback，并记录警告 |
| `pandoc` | Markdown/HTML 转换 | 使用本地简化 HTML 渲染器 |
| WeasyPrint 或 LaTeX | HTML 到 PDF | 保留真实 HTML，记 `html_only` |
| LibreOffice | Office 到 PDF | 记预览不可用，不声称已渲染 |
| `pdftoppm` | PDF 首页到 PNG | 保留 PDF，记录 PNG 未生成 |

版本必须由运行环境实际查询，文档不预填评测环境版本。可执行 `python3 --version`、`command -v pdftotext pandoc weasyprint libreoffice pdftoppm` 检查。

## 3. 输入与输出

默认输入：`/input/case.json`、`/input/task.md` 和 `/input/` 下实际材料。默认中间目录为 `/app/work`，最终目录为 `/app/output`。所有脚本都可用 `--help` 查看参数；本地测试可覆盖这些默认值。

若 `case.json` 含 `materials` 清单，字符串项默认视为必需，对象项可用 `path` 和 `required` 声明；必需文件不存在时生成 `missing_material`，而不是仅报告泛化的要素缺失。未声明的文件不会被凭空假定为必需。

每个脚本将机器可读摘要写到 stdout，将数据写入指定工作目录。参数错误、输入 JSON 损坏或补充事实无有效来源时写 stderr 并非零退出。可预期的单文件解析失败、渲染工具缺失则记录到结构化报告，让其余阶段继续。

`/app/output/` 的标准产物：

- `result.json`：`output_contract` 全部原键名、`case_id`、状态、产物、来源、不确定性、修改与异常；
- 成稿：以 `task.md` 为准，未指定时使用 `methods_experiments.md`；
- `fact_source_map.jsonl`：每行符合 `templates/source_map.schema.json`；
- `gaps_and_questions.md`：缺口、影响与一次集中追问；
- `change_records.md`：逐项修改理由与来源；
- 预览：实际生成的 HTML/PDF/PNG，及工作目录中的 `preview_report.json`。

## 4. 一次完整调用

以下命令从 Skill 根目录执行。评测时使用默认路径；本地 mock 测试应把路径改为 mock 的输入、工作和输出目录。

### S0：建立诚实检查点

读取实际 `case.json` 和 `task.md`，记录体裁、受众、格式和契约键。先运行：

```bash
python3 scripts/assemble_output.py --status partial --status-detail "S0 checkpoint: extraction and writing not completed"
```

### S1–S4：确定性处理

```bash
python3 scripts/discover_inputs.py
python3 scripts/extract_elements.py
python3 scripts/align_draft.py
python3 scripts/find_gaps.py
```

需要 Agent 补充语义步骤时，在 `/app/work/agent_elements.json` 写 `{"records": [...]}`，每条包含 `category/name/value/source.file/source.locator/evidence`，可含 `unit/applies_to/confidence`。`source.file` 必须是清点过的实际相对路径，定位不得为空；随后重跑 S2 和后续阶段。草稿未被自动识别时，用 `python3 scripts/align_draft.py --draft /actual/path/draft.md`。

每完成一个阶段均可再次运行 S0 的组装命令覆盖检查点；只有实际完成的证据才写入 `run_summary.json`，不得美化状态。

### S5：写作并准备契约值

依据 `templates/element_checklist.md` 和 `templates/param_table.template.md` 写成稿。正文中的数值、版本、比例、命令和关键事实必须能对应事实 ID；冲突和无来源内容转为具体 `〔待确认: …〕`，不得自行选择一个“合理值”。

在工作目录写入：

- `contract_values.json`：JSON 对象，逐一包含 `case.json/output_contract` 的原始键名，不多改名；值遵守其类型和任务语义。
- `change_records.json`：数组，或 `{"change_records": [...]}`；每项建议含 `location/before/after/reason/source`。
- `run_summary.json`（可选）：`uncertainties`、`errors` 和 `status_detail` 等实际运行信息。

保存一次可用成稿检查点：

```bash
python3 scripts/assemble_output.py --manuscript /app/output/methods_experiments.md --status partial
```

### S6：真实预览与最终组装

```bash
python3 scripts/render_preview.py --input /app/output/methods_experiments.md
python3 scripts/assemble_output.py --manuscript /app/output/methods_experiments.md --status partial
```

仅当成稿和全部契约字段存在、开放缺口为零且已人工复核语义对齐时，才把 `--status` 改为 `success`。主任务无法完成时用 `failed`；已有部分成稿、解析失败、契约字段未填或待确认项存在时用 `partial`。

## 5. 动态 output_contract 处理

组装器支持以下常见声明形式：字段名数组；含 `name`/`key`/`field` 的字段对象数组；`{"fields": ...}`；JSON Schema 风格的 `properties + required`；或直接以输出键为成员的对象。契约声明的键一律保留，`case_id` 以输入为准。未提供的值以 `null`（数组/对象 schema 则为空容器）落盘并触发 `partial`，不会编造科学值。

契约之外的元字段为 `status/status_detail/artifacts/fact_source_map/uncertainties/change_records/human_confirmation_needed/errors`。若契约已占用同名键，Agent 必须在 `contract_values.json` 按契约类型填入同等真实信息；`case_id` 始终由实际输入回填。

## 6. 断点续跑与幂等

S1 根据实际文件重建清点；S2 由清点结果和独立补充文件重建要素；S3–S6 只读取检查点，因此可从最近有效阶段继续。相同文件内容、补充事实、契约值和参数下，记录顺序由路径、键和行号确定，不使用随机数或时间戳。预览转换固定时间戳，并将新生成 PDF 的随机 trailer ID 规范化为内容派生值；用户提供的原始 PDF 不被修改。修改材料后应从 S1 全量重跑，避免沿用旧来源。

## 7. 失败处理与人工确认

详见 `FAILURE_MODES.md`。基本原则：解析失败不等于内容为空，无法判断不等于失败，部分成稿不等于成功。冲突需作者确认权威来源；缺失需补充材料或明确“不适用”；权限不足需记录具体文件和操作，不能假设读取成功。

## 8. 自查与维护

1. 对 `result.json` 检查 `case_id`、契约键集合和必需元字段。
2. 抽查成稿每个数字，定位 `fact_source_map` 的文件、行/键/页与原文。
3. 检查冲突是否保持开放，无来源数字是否已删除或标待确认。
4. 删除一份非必要材料做降级测试，确认状态为 `partial` 且缺口指向该文件。
5. 用相同输入运行两次，比较 `result.json`、JSONL 和成稿的哈希。
6. 检查所有预览真实存在；`html_only` 不得描述为 PDF 渲染成功。
7. 修改脚本后同步更新本文、`FAILURE_MODES.md` 和 mock 示例，再运行全部脚本的 `--help` 与端到端测试。

维护版本：`1.0.0`。维护重点是解析器兼容性、来源定位准确性、跨领域关键词误判和动态契约适配；不得通过加入正式案例答案来提高表面成绩。

## 9. 随附 mock 的实际验证记录

以下仅是本提交自建虚构 mock 的执行记录，不是正式案例或 benchmark：

- 正常输入：抽取 49 条候选事实；草稿 4 个数值/版本断言中 3 个一致、1 个冲突；组装后来源映射为 50 条。成稿 21 个数字片段均通过同行事实 ID/原文证据回溯，3 个契约字段和 `case_id` 完整，7 个实际产物存在。
- 删除必需 `mock_config.yaml` 的副本：`G0001` 记录 `missing_material` 并指向该文件；最终为 `partial`，15 个开放缺口，契约字段仍完整。
- 重复运行：正常 mock 连续执行两次，结果、成稿、来源、缺口、修改记录、预览报告及 HTML/PDF/PNG 共 9 个文件字节一致。
- 渲染：实际生成 HTML、PDF 和首页 PNG；中文字体警告已通过本机 CJK 字体选择消除。
- 材料形态与契约变体：真实两页 PDF 可解析且定位覆盖第 2 页；无草稿时对齐返回空断言；数组形式契约保留全部字段并对未填值报告 `partial`。
- 补充事实校验：引用不存在文件的 `agent_elements.json` 被 S2 以退出码 2 拒绝，不进入成稿。

这些测试证明接口、失败降级和确定性行为，不证明固定科研案例上的相对质量分数；后者只能由平台对照运行给出。
