# 使用、配置与维护

## 安装与依赖

将完整目录复制为 `/skills/weekly-skill/`。运行引擎仅需 Python 3.10+ 标准库；PDF 文本提取调用系统 `pdftotext -layout`。无 Python 包安装、个人文件或作者手工步骤。网络仅用于 DOI 元数据解析；离线时全部功能仍可运行，但相关条目保持“未核验”。本版本不生成 Office 文件，因此没有伪造 Office 渲染预览；统一交付可编辑 Markdown。

## 调用

```bash
python3 /skills/weekly-skill/scripts/run_pipeline.py prepare \
  --input /input --work /app/work --output /app/output
# Agent 读取 /app/work/stage/library_catalog.json 和 llm/batch_manifest.json，
# 批量判断后写入 llm/responses/<batch_id>.json。
python3 /skills/weekly-skill/scripts/run_pipeline.py finalize \
  --input /input --work /app/work --output /app/output
python3 /skills/weekly-skill/scripts/self_check.py \
  --skill /skills/weekly-skill --work /app/work --output /app/output \
  --report /app/output/self_check.json
```

`prepare --offline` 禁止所有网络请求。`--config /path/to/config.json` 可覆盖 `rules/default_config.json` 中的配置；配置文件不属于输入事实来源。`finalize` 可在任何已完成批次上重复执行，未提供判断的部分保持原样并显式标为未评估。

## 输入发现

案例路径引用只能解析到 `/input` 内实际文件。引擎读取 `case.json`、`task.md`、案例内嵌稿件/文献文本及目录中的实际材料。文献格式由内容识别，不由文件名判断。明确稿件字段优先；无明确角色时只按文本结构选择唯一高置信候选，多稿件歧义不会静默任选。非稿件 PDF 在 DOI 或完整题名匹配唯一条目时用作本地全文证据，无法匹配则仅登记来源。

## 配置项

- `reference_style`：`gbt7714-2015` 或 `apa`。
- `citation_mode`：`numeric`、`author-date`、`footnote`。
- `numeric_style`：`bracket` 或 `superscript`。
- `apa_version`：`6` 或 `7`。
- `claim_batch_size`、`candidate_entries_per_claim`、`dedup_pairs_per_batch`：批处理规模。
- `max_model_batches`：默认 48；另保留至少 4 次模型请求用于最终检查。
- `network`：`auto` 或 `offline`；`doi_timeout_seconds` 与 `network_budget_seconds` 限制核验开销。
- `mark_evidence_gaps` 与 `evidence_marker`：配置正文中的证据缺口标记。

任务说明明确指定 APA、顺序编码、著者—出版年、脚注或上标时会覆盖默认值；显式配置文件最后生效。

## 输出

`manuscript.md` 含同步引用和参考文献；`references.md` 是独立文献表；`uncited_references.md` 保留未被正文引用但未从库中删除的条目。`canonical_library.json` 保存全部规范条目及旧 ID 别名。`evidence_ledger.json`、`fact_source_map.json`、`consistency_report.*`、`dedup_decisions.json`、`verification_report.json`、`change_records.json` 和 `sources.json` 提供逐条回溯。`result.json` 汇集状态、契约字段、覆盖率、异常、不确定性和人工确认项。

数字引用的 HTML 注释 `<!--cite:entry_id-->` 是可编辑的稳定审计锚点，不是额外文献事实；删除引用时连同注释删除，再运行编号脚本即可重排。

## 维护与复用

当前引擎版本 `1.0.0`。字段映射、类型标识、去重阈值和默认配置均位于 `rules/`，可独立复用。修改规则后运行：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 /skills/weekly-skill/tests/test_units.py
PYTHONDONTWRITEBYTECODE=1 python3 /skills/weekly-skill/tests/run_selftest.py
```

维护者应保留测试中的失败路径，不能用提高阈值或省略不确定性来换取表面成功率。示例全部是合成材料，不含正式案例、白板或评测分数。
