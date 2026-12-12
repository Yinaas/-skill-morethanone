# 使用、运行边界与独立复核

## 1. 安装与输入

评测平台将本目录安装为 `/skills/weekly-skill`。本地等价使用时，把 `<SKILL>` 替换为本目录绝对路径；提交资源内部引用均为相对路径。

运行依赖见 `environment/resources.yaml`：Bash、Python 3.10+；PDF 按 PyMuPDF → pypdf → `pdftotext` 顺序回退。只有 Python 标准库即可执行契约、核验、QC 和结构校验；至少一种 PDF 抽取器才能读取 PDF。可选 `jsonschema` 提供额外 JSON Schema 检查，缺失不会禁用标准库校验。

输入契约：

```text
/input/case.json       含 case_id、output_contract、材料路径等真实输入
/input/task.md         当次任务说明
<input PDF>             真实原文，无预抽取答案层
/app/work/             可写中间目录
/app/output/           可写最终目录
```

不访问网络，不调用私有脚本，不需要 Token。句子/单词可在 OCR 不可用时不可读，不能伪造 OCR 结果。

## 2. Agent 完整调用顺序

### 2.1 Stage 0：立即初始化

```bash
bash <SKILL>/scripts/run_pipeline.sh init \
  --case /input/case.json --task /input/task.md \
  --work /app/work --output /app/output/result.json
```

产物：`plan.json`、`output_contract.json`、`run_context.json` 和已含全部动态契约键的 `result.json` 骨架。骨架状态为 `partial`，不会被误当成完整答案。

### 2.2 Stage 1–2：实际抽取和切块

```bash
bash <SKILL>/scripts/run_pipeline.sh extract --work /app/work
bash <SKILL>/scripts/run_pipeline.sh prepare --work /app/work --max-chars 3000
```

如自动路径识别失败，在 `init` 与 `extract` 均传 `--pdf /input/article.pdf`。先检查 `extraction.json` 和 `figures_tables.md`，再读 `chunks.jsonl`。平均文字量不足时返回 `cannot_determine/NO_TEXT_LAYER`；不应继续根据标题猜正文。若首页书目信息未被 PDF 元数据覆盖，Agent 可将**实际读到的**标题、作者、年、期刊、DOI、版本写入 `/app/work/source_metadata.json`，未知值留 `null`，不可根据记忆填补。

### 2.3 Stage 3：模型拆断言

逐块读取 `chunks.jsonl`，读取相邻上下文解决代词，按 `docs/method.md` 拆分。每次真实模型响应后登记：

```bash
bash <SKILL>/scripts/run_pipeline.sh record-call --work /app/work --stage 3
```

每块写入 `/app/work/assertion_drafts/c000001.jsonl`（文件名与 chunk ID 对应），一行一条：

```json
{"assertion":{"subject":{"text":"X","normalized":"x","entity_type":"drug"},"relation":"decreases","relation_raw":"reduced","object":{"text":"Y","normalized":"y","entity_type":"metric","value":30,"unit":"%"},"qualifiers":{"population":null,"condition":"under condition C","dose":null,"time":null,"magnitude":"30%; p<0.05","direction":"decrease"},"negation":false,"statement_text":"X reduced Y by 30% under condition C.","linked_from":[]}}
```

每块至多 15 条，保留阴性结果和限定。完成一块可执行一次 `merge` 增量保存，无需等待全文：

```bash
bash <SKILL>/scripts/run_pipeline.sh merge --work /app/work
```

`merge` 生成语义 ID、真实 provenance、`assertions.jsonl` 和 `stage4_request.json`。如果再次执行是为了新增块，保留已有 JSONL；不要静默删除未处理断言。Stage 3 软上限 12 次真实模型请求。

### 2.4 Stage 4：模型选证据，脚本核验

阅读 `assertions.jsonl`、必要 chunk 和 corpus，为每个 ID 写 `/app/work/evidence_bindings.jsonl`：

```json
{"assertion_id":"a-1f2e3d4c","evidence":[{"quote":"X reduced Y by 30% under condition C.","evidence_type":"direct","locator":{},"sufficiency":"minimal_sufficient"}],"confidence":{"level":"high","rationale":"The complete sentence directly gives agent, outcome, magnitude and condition."},"status":"success","status_reason":null}
```

quote 从实际抽取文本复制，不手工翻写。`locator:{}` 合法，因为真实定位由脚本回算；重复 quote 可填 page/paragraph 提示。图表证据另外填 figure/table ID。间接证据必须写推理链和 linked assertions，不能仅凭无证据断言选择 indirect 通过。

每次真实绑定响应用 `record-call --stage 4`；软上限 10 次。随后：

```bash
bash <SKILL>/scripts/run_pipeline.sh bind --work /app/work
bash <SKILL>/scripts/run_pipeline.sh verify --work /app/work
```

查看 `verification_report.json` 与 `retry_queue.jsonl`。仅对失败断言修改绑定文件中的 quote，重跑 `bind/verify` 一次；仍失败保留 partial，禁止为了 verified=1.0 擅改原文。

### 2.5 Stage 5：QC、去重和有限的语义裁决

```bash
bash <SKILL>/scripts/run_pipeline.sh qc --work /app/work
```

脚本生成 `qc_assertions.jsonl`、`qc_report.json` 和 `retry_queue_qc.jsonl`。主体/关系方向、原子性警告需要语义判断时，以原文和 QC 标志为依据批量复核，不调用脚本正则直接猜测科学含义。每次真实 Stage 5 响应用 `record-call --stage 5`，软上限 4 次。修改后必须重跑 merge/bind/verify/qc；若只是确认无修改，不需额外模型请求。

若原子性正则确属误报，可写 `/app/work/qc_adjudications.json` 后重跑 `qc`。每项必须为 `{"assertion_id":"a-...","code":"PARALLEL_CONCLUSION_REVIEW","decision":"false_positive","rationale":"...","source_quote":"对应逐字原文"}`。仅 `PARALLEL_CONCLUSION_REVIEW/OVERWIDE_ASSERTION/MULTI_PREDICATE` 可裁决；证据、主体、关系词表、来源和定位硬错误不可消除，理由与原文会写入 `qc_report.json`。

未决冲突、模糊指代、图表不可读与覆盖缺口写入 `/app/work/uncertainty.json`，例如：

```json
[{"item":"CONFLICTING_EVIDENCE","description":"Pages 3 and 7 report opposite directions under the same condition; both quotes are retained.","affected_assertion_ids":["a-1f2e3d4c"]}]
```

### 2.6 Stage 6：镜像契约并导出

按原任务将答案/翻译/结构化字段写入 `/app/work/contract_values.json`，使用原契约键名和类型，例如 `{"answer":"...supported answer..."}`。然后：

```bash
bash <SKILL>/scripts/run_pipeline.sh finalize --work /app/work
bash <SKILL>/scripts/run_pipeline.sh validate --work /app/work --case /input/case.json
```

最终输出包括 `result.json`、`report.md`、`evidence_map.json`、`run_manifest.json`、`qa_report.json`、`change_log.md`。核心验收文件是 `/app/output/result.json`；其余文件为人工复核与复现入口。

可用 `all` 编排确定性步骤：

```bash
bash <SKILL>/scripts/run_pipeline.sh all --case /input/case.json --task /input/task.md
```

缺 Stage 3/4 文件时 `all` 以码 3 等待 Agent；它**不会伪造自动模型调用**。正常无人值守开发测试可以先准备 JSONL，再运行 `all`。

## 3. 独立校验

任何获得 result 与抽取文件的人都能运行：

```bash
python3 <SKILL>/scripts/validate_result.py \
  --result /app/output/result.json \
  --case /input/case.json \
  --contract /app/work/output_contract.json \
  --corpus /app/work/verification_corpus.txt \
  --paragraphs /app/work/paragraphs.jsonl
```

返回 0 表示结构、动态契约、ID、指标和可访问引用定位通过；非 0 需读错误项，修复产物或诚实降级。`--require-success` 可额外排除 partial。校验通过不等于科学结论已被复算，也不等于视觉图表已经人工查看。

随附真实样例可独立核验：`examples/sample_assertions_20.json` 中全部偏移指向同目录 `fair_verification_corpus.txt`。20 条断言来自 Wilkinson 等 2016 年 FAIR 论文，DOI `10.1038/sdata.2016.18`；原文许可与来源 URL 写入样例。它们不是隐藏案例答案，也不应在正式运行中加载为输出。

## 4. 异常与人工接管

| 场景 | 状态/原因 | 处置与人工入口 |
|---|---|---|
| PDF 路径不存在、不可读或加密未授权 | `cannot_determine / PDF_UNAVAILABLE` | 保留契约骨架、已尝试路径；补交合法可读原件后从 extract 重跑 |
| 无文字层或平均文字过少 | `cannot_determine / NO_TEXT_LAYER` | 查看 `extraction.json`；只有真实 OCR 成功后才能建立 OCR 语料并降级 |
| quote 是改写/位置不一致 | `partial / EVIDENCE_NOT_VERBATIM` | `retry_queue.jsonl`；重选一次，仍失败不得放行 |
| 无材料支撑 | `partial / EVIDENCE_NOT_FOUND` | 记录未支撑断言，或从最终主答案排除并解释 |
| 图内数值/图注不足 | partial，常用 `AMBIGUOUS_REFERENCE` 或 uncertainty | `figures_tables.md`；使用实际视觉工具复核，不能推算柱长数值 |
| 断言与材料冲突 | `partial / CONFLICTING_EVIDENCE` | 保留双方证据与 ID；按明确勘误规则处理，不静默调和 |
| 主体代词不清 | `partial / AMBIGUOUS_REFERENCE` | 回看邻段；仍不唯一则拒绝实体化 |
| 元数据/动态字段未报告 | `partial / FIELD_MISSING` | null/安全占位加 uncertainty；禁止编造 DOI、作者、页码 |
| 时间/请求/token 将耗尽 | `partial / BUDGET_EXHAUSTED` | 保存已验证断言、未覆盖 chunk 列表、可续跑 checkpoint |
| 违法绕过访问控制或伪造证据请求 | `refused` | 写明拒绝边界，不生成貌似科学的答案 |

## 5. 效率与预算纪律

- Stage 0 落地优先于长 PDF 解析；Stage 3/4/5 每完成明确步骤都更新 result 与 checkpoint。
- 单块至多 3000 字符且 Agent 控制模型输入约 3000 tokens 以内；响应目标约 8000 tokens 以内，绝不超过平台 16384 tokens（含 reasoning）。
- 模型软预算为拆解 12、绑定 10、QC 4、重试 6，共 32；总平台预算 64，预留 Harness/附加任务至少 32。
- 页码定位、哈希、quote 检查、字符偏移、去重、metrics 和 schema 校验均不调用模型；`model_calls_used` 不统计这些脚本。
- 任务完成度不以产出数量替代覆盖质量。无法完整阅读时报告具体未覆盖块，不把已读 Abstract 伪装全篇覆盖。

## 6. 重复运行与维护自查

1. 在独立 work/output 目录对同一输入跑两次，比较 nanopublication ID、排序、语义字段与证据位置；时间和运行产物 hash 可因真实时间字段不同而不同。
2. 运行所有脚本的 `--help` 与独立 validator；修改词表/规范后重新验证 20 条真实样例。
3. 构造一个改写 quote，确认 validator 非零且没有证据被自动改写。
4. 构造无文本层 PDF，确认 `NO_TEXT_LAYER` 而非科学回答。
5. 确认无 PDF/二进制、符号链接、Token、私有路径和隐藏案例答案进入提交包。

限制：本提交不内置 OCR、视觉公式/图表识别、多栏人工视觉校正或任意 YAML 契约解析。双栏阅读顺序依赖实际抽取器及 Agent 对定位上下文的检查；复杂图版需 partial 或人工接管，而不是声称已视觉复核。题目正式隐藏案例与基础 Agent 白板由平台统一提供，本说明不声称预先获得对照分数。
