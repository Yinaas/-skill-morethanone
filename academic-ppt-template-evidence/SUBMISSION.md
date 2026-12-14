# Submission — Academic PPT Template and Evidence Adaptation

Version: 1.0.1 · 2026-12-14

Format normalization: single-line YAML `name`/`description`; `GITHUB_URL.txt` points directly to the public `SKILL.md`. Scientific pipeline, thresholds and validation results are unchanged from 1.0.0.

## 好任务

科研汇报迁移的难点不是换配色，而是在保留论文事实、图表证据和讲解逻辑的同时，真实继承目标模板的母版、版式与占位符，并让最终 PPTX 与实际导出件一致。常见失败包括默认空白模板冒充套用、整段粘贴、压小字号隐藏溢出、图片拉伸、图号错位以及只修前几页。这些失败会直接进入科研沟通，因此需要一套可以从实际文件运行、逐页检查并独立复现的 Agent Skill。

本作品聚焦一个完整问题：**科研论文 PDF + 真实 PPTX/POTX 模板（可选起始 deck）+ 听众/时长/页数约束 → 可编辑、证据可追溯、可渲染复核的学术汇报。**

## 好作品

### 调用

```bash
python3 /skills/weekly-skill/scripts/run_pipeline.py \
  --input /input --work /app/work --output /app/output
```

输入读取实际 `/input/case.json`、`task.md` 和文件；显式 case 路径优先。多 PDF 且未指定 primary paper、无效页数或缺模板会明确失败，不擅自选择或改写约束。运行环境缺工具时保留 honest partial。依赖与系统工具见 `requirements.txt`、`SKILL.md` 和 `LIMITATIONS.md`。

输出包括：

- `deck.pptx`：真实 layout 实例化、可编辑文字、图表、页脚页码与 notes；
- `deck.pdf`、`previews/page-XX.png`：实际 LibreOffice/Poppler 导出；
- `evidence_map.json/.md`：页 ↔ 论文页码/章节/逐字引文/图表双向映射；
- `inheritance_report.json`、`reconciliation_report.json`、`consistency_report.json`、`render_report.json`；
- `result.json`：原 output_contract 映射、case_id、status、sources、uncertainty、change_records、metrics、字体/版本；
- `REPORT.md`、`page_cards.json`、`manifest.json`、`artifact_hashes.json`、`run.log`。

### 五阶段门禁

S1 解析真实论文/模板并建立 manifest；S2 形成有逐字锚点的页级故事与讲解时间；S3 继承真实 layout、容量排版、保真插图；S4 全册一致性、数字/图号对账和真实渲染闭环；S5 汇总证据、逐页卡片、指标、版本和哈希。`manifest.json` 是唯一状态源，支持 `--stop-after story` 与 `--start-from build|verify|deliver`。

### 五项创新及核验位置

| 能力 | 实现脚本 | 评审可直接核验的产物字段 |
|---|---|---|
| 继承证明链 | `inspect_template.py`、`verify_inheritance.py` | `inheritance_report.json` 每页 slide/layout/master/theme XML 路径与 SHA-256、占位符 idx；`metrics.inheritance_coverage` |
| 页级证据与数字对账 | `story.py`、`evidence.py`、`reconcile.py` | `evidence_map.json` 逐字引文和反向索引；`reconciliation_report.json` 每个标题/主张/要点自己的引文对账；`metrics.evidence_coverage`、`numeric_consistency_rate` |
| 容量感知排版 | `fit_text.py`、`build_deck.py`、`check_consistency.py` | `build_log.json` 精简/降档记录；一致性报告文本容量检查；`metrics.overflow_repairs`；正文不低于 14 pt |
| 图表保真 | `figures.py`、PPTX aspect lock | `figure_map.json` 题注页、裁切区域来源、DPI、尺寸、纵横比、哈希和可读性代理；`metrics.figure_number_consistency_rate`、`figure_embedding_rate` |
| 渲染差异闭环 | `render_export.py`、`repair_deck.py` | `render_report.json` 页数、空白页、图片区域、边缘墨迹、字体、迭代与修复；修复后重跑继承/一致性/对账，报告含同一 deck 哈希；`metrics.render_pass_rate` |

与“原文粘贴进默认模板”的边界是实质性的：没有输入模板继承哈希就不能取得继承 PASS；合成 fallback 句不得伪装成原文引文；跨页句子定位实际页；数字只能在各自证据引文内匹配，页内其他位置的同值不接受；证据不完整时最终状态不能为 complete。

## 好效果

本地端到端自测使用公开论文 Vaswani 等 *Attention Is All You Need*（arXiv:1706.03762v7）和示例脚本运行时生成的真实 PPTX 模板。正式案例、论文、模板和测试产物均未放入 Skill 包。

最终 10 页自测结果：

| 指标 | 实测值 |
|---|---:|
| 继承覆盖 | 10/10，100% |
| 科学页证据覆盖 | 8/8，100%（目录与 Q&A 为结构页） |
| 数字一致 | 32/32，100% |
| 图号/交叉引用一致 | 15/15，100% |
| 图片嵌入 | 4/4，100% |
| PPTX/PDF/PNG | 10/10/10 页，渲染通过 100% |
| 溢出修复 | 2 次字号降档；正文 floor 未突破 |
| 变更记录 | 6 条（4 次图表提取 + 2 次字号降档），续跑不增长 |
| 独立重校验 | 继承 PASS；数字和图号 PASS |

已人工查看全部 10 张预览。自测过程中修复了首页标题误识别、章节/题注边界、通栏图误裁、旧段落未参与容量测量、重复变更记录以及报告哈希一致性等问题。缺模板负例以 exit 2 返回 `status=failed`，并给出明确缺失原因。详见 `VALIDATION.md`。

这些数字是**公开示例上的实现自测，不是官方 3 案例成绩，也不是相对基础 Agent 的虚构增益**。平台正式对照和评分由组织方生成，本提交不预填基准分数。

## 异常、复用与维护

六类异常均有路径：版式替代、缺失占位符、容量降级、字体探测与回退记录、图表占位与 WARN、导出失败保留 PPTX/partial。任意阶段失败保存 manifest、日志、来源和不确定性。脚本均可独立执行，阈值集中在 `rules/defaults.json`。

文件树：

```text
SKILL.md
SUBMISSION.md
VALIDATION.md
LIMITATIONS.md
GITHUB_URL.txt
requirements.txt
rules/defaults.json
examples/case.example.json
examples/run.md
examples/run_selftest.py
scripts/{common,ingest,inspect_template,story,fit_text,figures,build_deck}.py
scripts/{verify_inheritance,reconcile,check_consistency,render_export,repair_deck}.py
scripts/{evidence,report,run_pipeline,check_submission}.py
```

运行限制和验证边界见 `LIMITATIONS.md`。维护时必须重跑公开论文示例、缺模板负例、独立检查器和打包检查；不得以放宽阈值制造 PASS。
