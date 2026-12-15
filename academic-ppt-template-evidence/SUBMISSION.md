# Submission — Academic PPT Template and Evidence Adaptation

Version: 2.0.0 · 2026-12-15

公开目录：`https://github.com/Yinaas/-skill-morethanone/tree/academic-ppt-evidence-v2/academic-ppt-template-evidence`

相对入口：`SKILL.md`

## 好任务

本作品解决一个完整的科研沟通任务：**真实论文 PDF + 真实 PPTX/POTX 模板（可选起始 deck）+ 听众/时长/页数约束 → 研究主线明确、文字可编辑、证据可回查、讲稿进入原生备注、可由真实 PDF/PNG 独立复核的学术汇报。**

难点不在换配色，而在同时约束五类风险：论文贡献和结果被页面模板淹没；数字只有字符串匹配而缺少变量、组别、单位和统计语义；原图、图注或 panel 被错配；模板看似继承但实际是空白重绘；最终 PPTX、导出件、视觉审查和版本快照不是同一批文件。本作品把这些风险纳入同一条可执行证据链，而不是只生成一份更美观的 PPT。

## 好作品

### 唯一入口与调用

```bash
python3 /skills/weekly-skill/scripts/run_pipeline.py \
  --input /input --work /app/work --output /app/output --stop-after plan
# Agent 审阅 mainline.json/page_plan.json，完成科学语义和过渡复核
python3 /skills/weekly-skill/scripts/run_pipeline.py \
  --input /input --work /app/work --output /app/output \
  --start-from build --stop-after render
# Agent 逐页打开 PNG，记录当前哈希与观察
python3 /skills/weekly-skill/scripts/run_pipeline.py \
  --input /input --work /app/work --output /app/output \
  --start-from build --visual-review /app/work/visual_input.json
```

统一流水线为 `ingest → plan → build → audit → render → visual → deliver`。`manifest.json` 保存输入哈希、阶段状态和变更记录；续跑拒绝混合新旧输入。`result.json.status` 仅允许 `success/partial/failed`，旧成功文件、自报状态或 output_contract 中的状态字段不能绕过门控。

### 统一数据结构

- `mainline.json`：研究类型、贡献、背景、问题、设计、关键/阴性结果、局限和结论；区分 `reported/inferred/unsupported`。
- `page_plan.json`：固定页数、页面类型、单一主张、真实 layout ID、证据 ID、图 ID、六段式 notes、时间和相邻页逻辑。
- `evidence_map.json`：slide→evidence 与 source→slides 双向回查，保留物理页、印刷页、章节、段落和逐字摘录。
- 五组可执行 Schema：mainline、page_plan、evidence_map、manifest、result。ID 体系统一为 S/P/F/T/C/E/SL。

### 六项工程能力

| 能力 | 实现与可核验产物 |
|---|---|
| 真实模板继承 | `inspect_template.py` 枚举全部 master/layout/theme；`build_deck.py` 实例化真实 layout；`verify_inheritance.py` 校验逐页关系链。支持真实 POTX 转换、双 master 枚举和受控 edit 模式 |
| 研究主线与页面规划 | `story.py` 生成有锚点草稿，`narrative_audit.py` 检查关键/阴性结果、局限、重复主张、因果强度、密度和过渡；Agent 负责科学判断 |
| 来源图与防替换 | `figures.py` 进行 caption 锚定裁剪、空白收紧、panel 限制和 Agent 确认；构建与证据审计重放 PDF→caption→crop→trim，伪造 figure_map/hash 不能授权任意 PNG |
| 最终对象数字审计 | `numeric_audit.py` 读取最终 PPTX 的标题、逐段正文、表格、chart cached `<v>`、图注和 notes；要求 occurrence-specific 变量、组别、单位、统计量、效应、调整状态和结局层级 |
| 原生 notes 与真实局部编辑 | `script_timing.py` 检查六段备注、八类 QA 和中英文时间估算；`editable_audit.py` 在独立 pristine copies 上实际修改 title/body/caption/notes/picture，并证明非目标 slide/notes 未变 |
| 真实渲染、视觉与恢复 | LibreOffice→`rendered.pdf`、Poppler→逐页 PNG；`visual_review.py` 绑定当前预览哈希；`versioning.py` 支持 create/list/diff/verify/restore，恢复只允许独立空目录 |

### 交付物

运行时交付包括 `deck.pptx`、`rendered.pdf`、`previews/page-XX.png`、原生 Speaker Notes、`evidence_map.json`、`evidence_audit.json`、`numeric_audit.json`、`slide_time_budget.json`、`inheritance_report.json`、`consistency_report.json`、`editable_object_audit.json`、`render_report.json`、`visual_review.json`、`page_cards.json`、`REPORT.md`、运行时 `CHANGELOG.md`、`manifest.json`、`result.json`、`artifact_hashes.json` 和 `version.json`。缺失材料、工具或视觉复核时保留具体 uncertainty，不伪造成功。

## 好效果

### 自动化测试

最终测试命令：

```bash
python3 -B tests/run_tests.py \
  --root /tmp/academic-ppt-tests-final \
  --complete-run /tmp/academic-ppt-v2/public-run
```

实测 **39/39 通过，0 失败**。覆盖数字词法、长 token、多 master、真实 POTX、编辑模式、缺材料、失效续跑、panel 负例、任意 PNG、最终 PPTX 数字篡改、媒体替换、chart cache 数字、stale plan/render、缺字体、重复运行和快照恢复/篡改检测。两次重复运行的 mainline/page-plan/source-figure 哈希及九页 PNG 像素一致；PPTX/PDF 的元数据二进制差异单列，不混称内容不一致。

合成集成流程没有 Agent 视觉输入，因此最终必须为 `partial`；所有非视觉门控通过。该结果证明失败关闭，而不是把合成 fixture 伪装成完成作品。

### 公开论文端到端复核

公开示例为 Vaswani 等 *Attention Is All You Need*，15 页，输入 SHA-256 `bdfaa68d8984f0dc02beaca527b76f207d99b666d31d1da728ee0728182df697`。最终 8 页运行 `status=success`：

| 指标 | 实测值 |
|---|---:|
| PPTX / PDF / PNG 页数 | 8 / 8 / 8 |
| 科学主张证据覆盖 | 1.0 |
| 数值语义检查 | 5/5，0 mismatch |
| 真实继承 | 8/8，coverage 1.0 |
| 全册一致性 / 渲染 | 8/8 PASS / PASS |
| 当前哈希视觉复核 | 8/8 PASS |
| QA 主题 | 8 类 |
| 时间分配 / 估算 | 600 s / 194 s，保留 timing warnings |
| 最终不可变版本 | `2026-12-15T131900.727582+0000-50135774` |

全部八张最终 PNG 已实际打开检查。早期版本中的重复截断 bullet、正文溢出、Figure 1 过小、placeholder 高度归零和视觉页码哈希错位均被拒绝并修复，未计入成功结果。详见 `VALIDATION.md`。

上述数字是**公开论文与合成 fixture 的实现验证**，不是组织方固定案例成绩，也不是相对基础 Agent 的对照增益。未运行正式固定案例，未声称官方分数或 PowerPoint 桌面兼容性。

## 维护与比赛格式

唯一 Skill 入口为 `academic-ppt-template-evidence/SKILL.md`；另外两套重复目录和三个遗留脚本已在吸收与回归后移除，历史版本可从 Git 恢复。包内仅 UTF-8 文本，无运行时二进制、论文、凭证、缓存或符号链接。

```bash
python3 scripts/check_submission.py academic-ppt-template-evidence
```

维护时须重跑完整测试、公开论文 reviewed workflow、最终快照 verify 和打包检查；不得通过放宽阈值制造 PASS。模块 I/O 见 `ARCHITECTURE.md`，原三目录逐项缺陷及解决结果见 `UPGRADE_AUDIT.md`，剩余边界见 `LIMITATIONS.md`。
