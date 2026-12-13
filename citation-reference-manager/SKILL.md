---
name: citation-reference-manager
description: 当用户提供真实稿件与文献库，并要求引用插入、编号更新、文献去重、格式转换、来源核验或正文—参考文献一致性检查时触发；支持 GB/T 7714—2015 顺序编码制/著者—出版年制、APA 6/7、脚注，以及 BibTeX、RIS、EndNote、CNKI、JSON 和 PDF/DOCX/Markdown 材料。用于逐句定位引用、同步正文与文献表、保留证据和修改记录；不适用于脱离实际文件的文献问答或凭空编写参考文献。
---

# 参考文献与引用管理

## 目标与边界

从实际 `/input/case.json`、`/input/task.md` 和其引用的真实材料生成可继续编辑的稿件、同步文献表及可回溯台账。六类动作均有脚本入口，语义判断通过批量请求完成；不得依据文件名、领域标签或常见论文信息补造内容。

适用于引用定位与增删调序、正文—列表重排、重复记录归并、书目格式转换、DOI 元数据核验和论断级支撑检查。仅整理独立文献库也可使用解析/格式化脚本，但完整案例没有稿件时应返回 `partial`。不代替系统综述检索，不在没有原文/摘要证据时断言文献支撑某结论。

## 运行契约

- 工作目录：`/app/work`；最终产物：`/app/output`。
- `result.json` 必须含 `case_id`、原 `output_contract` 声明的全部字段、`status`、`sources`、`uncertainty`、`change_records` 和产物路径。
- 先保存基线再增强。解析、去重、批次、最终稿均有阶段文件；中断后不得丢弃已保存结果。
- 默认最多 48 个语义批次，至少留 4 次模型请求用于最终自查与修正。单次响应不得超过运行时 token 上限。
- 不写时间戳、随机 ID、虚构软件状态、文献数据、核验结果或评测分数。重复 `finalize` 必须逐字节一致。

## 调用步骤

### 1. 读取要求并生成基线

先读实际任务与案例，确认目标规范、受众和输出要求，再执行：

```bash
python3 /skills/weekly-skill/scripts/run_pipeline.py prepare \
  --input /input --work /app/work --output /app/output
```

已知无网络或需严格离线复现时追加 `--offline`。需要非默认样式时用 `--config config.json`；字段见 `rules/default_config.json` 和 `references/USAGE.md`。

此步已经写出 `result.json`、未增加语义引用的基线稿、解析库、去重决策和核验报告。立即检查 `stage/batch_accounting.json` 与 `exceptions.json`，不要等全部模型判断后才保存。

### 2. 批量完成语义判断

依次读取：

1. `/app/work/stage/library_catalog.json`：全部规范条目目录；
2. `/app/work/llm/batch_manifest.json`：批次数量与覆盖对账；
3. 每个 `/app/work/llm/batches/batch_*.json`：论断、候选来源、摘要/本地全文证据及歧义去重对。

按 `rules/llm_response.schema.json` 将每批完整 JSON 写到 `/app/work/llm/responses/<batch_id>.json`，不要输出 Markdown 代码围栏。严格执行 `references/DECISION_PROTOCOL.md`：每条论断和每个候选对在同一批内裁决；引用只能选真实 `entry_id`；每项支撑结论必须有理由和证据定位。题名相似不能单独构成 `supported`。

时间不足时先完成全部已启动批次并进入下一步，不能省略未处理项的不确定性。

### 3. 应用、同步并落盘

```bash
python3 /skills/weekly-skill/scripts/run_pipeline.py finalize \
  --input /input --work /app/work --output /app/output
```

引擎拒绝未知 ID、重复论断、非法支撑等级和缺理由项；应用已审核合并并重映射旧 ID；按首现顺序更新正文、图表注、附录和文献表；生成证据缺口标记及全部台账。

### 4. 独立审计

```bash
python3 /skills/weekly-skill/scripts/self_check.py \
  --skill /skills/weekly-skill --work /app/work --output /app/output \
  --report /app/output/self_check.json
```

若审计失败，修复具体输入或响应后重跑 `finalize`。不得为获得 `success` 删除异常、隐藏未核验项或填入未知契约字段。

## 六模块流程

1. **引用插入与定位**：实际稿件 → 保留原始行/段/页定位 → 句子边界与已有引用转换 → 批量判断需引句和条目 → 在目标句末标点前插入稳定令牌 → 记录目标句、理由、形式与条目。支持同句多 ID 和多句复用同一 ID。
2. **编号更新**：稳定令牌/带审计注释的已渲染引用 → 汇总正文、图表注、附录首现顺序 → 连续编号或著者—年份/脚注渲染 → 重建文献表 → 未引用条目另表保留。数字渲染注释使 `renumber.py` 对自身输出也幂等。
3. **文献去重**：多格式解析 → DOI/arXiv/题名/作者/年份/版本关系分块 → 自动合并、保留分离或批量复核 → 字段互补与冲突保留 → 输出逐对信号、结论和理由。有效 DOI 冲突及题名否决防止同作者误并。
4. **格式转换**：BibTeX/RIS/EndNote 标签或 XML/CNKI/JSON → 统一条目与逐字段来源 → GB/T 7714—2015 或 APA 6/7 → 保留 DOI、卷期页和类型标识。中文条目使用中文标点与“等”，英文条目使用英文标点与 `et al.`。
5. **来源核验**：DOI 规范化与语法检查 → DOI/Crossref 元数据请求（可离线）→ 题名、作者、年份及次要字段比较 → 已核验/警告/冲突/无效/未核验。语法合法不等于真实存在，远程冲突不自动覆盖。
6. **一致性检查**：全部非标题句 → 已有与新增引用集合 → 摘要/全文证据批量裁决 → 支撑/部分支撑/不支撑/无法判断 → 正文证据待核标记、逐句报告和人工确认清单。

## 输入与输出

| 输入 | 处理 |
|---|---|
| `case.json`、`task.md` | 实际读取；保留案例 ID 和输出契约 |
| Markdown/TXT/LaTeX/HTML | 按行保留文本与定位 |
| DOCX | 读取真实段落 XML；输出可编辑 Markdown，不宣称保留复杂 Office 结构 |
| PDF | 调用 `pdftotext -layout`；记录页码；无文本层则要求 OCR |
| BibTeX/RIS/EndNote/CNKI/JSON | 内容识别、逐字段来源、统一条目模型 |
| 其他真实 PDF | 唯一 DOI/题名匹配后作为全文证据，否则登记未分配 |

主要输出为 `manuscript.md`、`references.md`、`uncited_references.md`、`canonical_library.json`、`fact_source_map.json`、`evidence_ledger.json`、`consistency_report.*`、`dedup_decisions.json`、`verification_report.json`、`change_records.json`、`sources.json`、`coverage.json` 和 `result.json`。未被正文引用的条目不会从规范库删除。

## 异常处理

| 异常 | 必须动作 |
|---|---|
| 字段缺失 | 互补字段，缺失项留空并列人工确认；不得猜测 |
| DOI 失败/断网 | 标 `unverified`，记录是否实际请求及缓存来源 |
| 条目歧义 | 批量裁决；未裁决保持分离 |
| 编号冲突/旧引用无法映射 | 不分配猜测编号，标未解析并设 `partial` |
| 稿件不支持或文件损坏 | 隔离该文件，继续其他输入并记录 |
| PDF 无文本层 | 声明需 OCR，不生成正文事实 |
| 非法 LLM 响应 | 拒绝对应项，其他批次继续 |
| 契约字段无法映射 | 保留字段、置空并显式报告 |

完整识别方式与记录字段见 `references/EXCEPTIONS.md`。任何单条异常不得中断整体流程；致命异常也须写出诚实失败结果。

## 交付前自查

- [ ] 全部章节、图表注、附录和文献条目已计数对账，未批处理项已列出。
- [ ] 引用在目标论断句，不在段末笼统堆放；一句多引为同一组标记。
- [ ] 编号连续，首现顺序与文献表一致，交叉引用及样式一致；连续两次运行一致。
- [ ] 每组去重有信号、理由和结论；同作者不同文献未误并。
- [ ] 目标规范、类型标识、DOI、卷期页和中英文标点已检查。
- [ ] 未联网条目没有伪装成已核验；疑似无效/冲突记录单列。
- [ ] 每个论断均有台账；证据不足处在稿件和报告中显式标记。
- [ ] `result.json` 契约字段完整，状态、来源、不确定性和修改记录诚实。
- [ ] `self_check.py` 通过；Skill 不超过 50 个 UTF-8 文本文件、单文件 500KB、总计 2MB，无符号链接或缓存。

## 限制与维护

引擎仅验证 DOI 元数据，不把元数据匹配等同于全文结论核验。PDF 扫描件需外部 OCR；复杂 DOCX 不保证保留表格、图片或字符样式。著者—出版年文献表采用确定性 Unicode 作者键排序，不实现完整中文拼音排序。APA 渲染保留输入题名大小写，避免误改专名。网络结果受解析器覆盖范围影响，所有缓存均可审计。

安装、配置、独立脚本调用和维护测试见 `references/USAGE.md`。规则表可独立复用；修改后必须运行 `tests/test_units.py` 与 `tests/run_selftest.py`。`examples/` 全为合成示例，不是正式测试答案。
