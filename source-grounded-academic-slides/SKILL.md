---
name: source-grounded-academic-slides
description: "当需要把真实论文/科研材料按指定模板生成或局部编辑为学术 PPT 时使用；完成页序与证据规划、原生可编辑建稿、图表回源、数字审计、PDF/PNG 渲染和版本交付。不用于无原文问答、论文精读、跨文献综述、科研绘图算法或一般文字润色。"
---

# 学术 PPT：页面主线与证据必须同时成立

以实际文件为唯一事实依据。先读 `/app/environment/resources.yaml`（若存在）、`/input/case.json`、`task.md`，不得按文件名或领域标签猜科研内容。所有中间文件放 `/app/work`，最终产物放 `/app/output`。脚本位于 `/skills/weekly-skill/scripts`，规则位于 `assets/rules`，论文骨架位于 `assets/skeletons`。

**硬约束**：精确页数、页数上限、备用页计数口径、输出语言、受众、时长和证据范围不得被后续步骤覆盖；每页至多 5 条要点，标题为源支持的结论，所有页有原生备注；不改母版、版式、theme、页脚；不生成无出处图形或取整数字。脚本审计返回 1 通常表示已写出待修复报告，不等于脚本崩溃。

## 1. 解析输入并探测环境

```bash
mkdir -p /app/work /app/output
python3 /skills/weekly-skill/scripts/parse_case.py
```

读 `task_spec.json` 的 `constraints`、材料路径、`output_contract`、实际依赖探测和 `uncertainty`。`slide_count` 是精确数量，不与 `max_slides` 混用；备用页未说明是否计入页帽时采用保守总页帽并保持 partial。显式声明的材料缺失时停止扩展来源范围，不得改用目录中的无关 PDF。有起始 deck 时必须在其上适配，不能另起默认模板。多个 PDF 时只采用案例明确指定的主论文；其他材料保留来源并说明未自动合并。

## 2. 解析论文，保留页码和图注

```bash
python3 /skills/weekly-skill/scripts/parse_pdf.py --pdf <主论文绝对路径>
```

读 `paper.json` 的 `sections/paragraphs/figures/tables/warnings`。引用使用 `source_id + paragraph_id + page + quote`；quote 必须是所声明物理页原文的空白规范化子串，不能只在论文其他页面出现。位图没有数值文本层时只能引原图，不能估数。解析失败仍执行最后的 `make_result.py`，如实交付 `failed`。

## 3. 先落盘保底版

```bash
python3 /skills/weekly-skill/scripts/plan_deck.py
python3 /skills/weekly-skill/scripts/build_deck.py
python3 /skills/weekly-skill/scripts/snapshot.py create \
  --what "baseline source-excerpt deck" --why "preserve an early recoverable deliverable"
python3 /skills/weekly-skill/scripts/export_render.py
python3 /skills/weekly-skill/scripts/audit_numbers.py
python3 /skills/weekly-skill/scripts/check_layout.py
python3 /skills/weekly-skill/scripts/make_result.py
```

保底计划仅重排原文摘录，通用角色标题需后续增强。此时 `partial` 是诚实状态。保留该版本，不因后续增强失败而删除。

## 4. 用一次集中模型判断完成主线与页序

读 `task_spec.json`、`paper.json`、保底 `plan.json`、`assets/rules/plan_schema.json` 和适用的 `assets/skeletons/research_talk.md`，写 `/app/work/plan_draft.json`，再运行：

```bash
python3 /skills/weekly-skill/scripts/plan_deck.py --draft /app/work/plan_draft.json
```

每页字段：`role/page_class/assertion/assertion_type/bullets/figures/notes/evidence/symbols`。每条科学要点必须有 `statement_type` 和 `page/section/paragraph_id/quote`；页级主张也须有证据。`direct_result` 表示材料直接陈述，`author_interpretation` 表示作者解释，`presenter_interpretation` 必须明确标为汇报者解释，`undetermined` 表示材料不足并保持 partial。保留原文条件、否定、限制与数值精度，不新增引用编号。实验论文突出方法—主结果；综述按主题与证据分歧组织；理论论文突出假设—命题—证明直觉，不虚构实验验证。

内容超量时依次：移到带证据的备注 → 无损压缩 → 在页帽内拆分 → 合并低优先级页。校验报错时修复草稿，不能绕过脚本。

## 5. 图表制备与数据绑定

```bash
python3 /skills/weekly-skill/scripts/extract_figures.py
```

逐项读 `figure_report.json`：

- **原图**：优先在计划写 PDF 点坐标 `[x0,y0,x1,y1]`，或 `{x0,y0,x1,y1,normalized:true}`。自动区域和 full-page review 均须目检；`deck_safe=false` 时补显式 bbox 并重跑，严禁把 review 全页图塞入 deck。
- **重绘**：仅使用 `paper.json` 中实际表格或 JSON 节点的字面值，提供 `chart_spec`、`x_cells` 和逐系列 `cells`（优先）或 JSON pointer。数据、规格、`redraw.py` 和 PNG 必须落盘；映射不完整就不能入稿。
- **缺失**：`mode:missing`，保留可编辑“原图缺失”标记和 uncertainty；禁止占位图、装饰曲线和生成式科研图。

图注只取原 caption 的逐字摘录。完成后绑定安全文件并重建证据映射：

```bash
python3 /skills/weekly-skill/scripts/plan_deck.py \
  --draft /app/work/plan_draft.json --figure-report /app/work/figure_report.json
python3 /skills/weekly-skill/scripts/build_deck.py
```

## 6. 零模型校验与最多三轮修复

```bash
python3 /skills/weekly-skill/scripts/audit_numbers.py
python3 /skills/weekly-skill/scripts/export_render.py
python3 /skills/weekly-skill/scripts/check_layout.py
```

按报告定位到页修复，顺序为数字/符号/图注 → 页数与模板 → 文字容量 → 图片边界 → 字体与导出。每轮修改计划后重建，再重跑上述全部检查。不要降低事实强度、静默替换数字或无限缩小字号。三轮后仍有错误时保留产物并记录 `partial`。

| 异常 | 必须去向 |
|---|---|
| 缺图/区域不确定 | 显式缺失或补 bbox；不插 review 图，记 uncertainty |
| 位图无法取数 | 只引原图；无表格/JSON 绑定就不重绘 |
| 槽位不足 | 内容入备注或合规分页；受控可编辑替代槽须记录，不动母版 |
| 字体缺失 | 读 `render_report.json` 的 Fontconfig 观察；不擅改 theme，回退未复核则 partial |
| 页数超限 | 按研究问题、主结果、必要方法、限制、结论优先级合并 |
| 数字不匹配 | 回源修正或披露；绝不凭印象取整 |
| 数字仅在论文其他位置出现 | 状态为 `unanchored`；补本页条件对应的证据，不得把全篇命中当作本页支持 |
| 导出失败 | 保留 PPTX/计划/命令日志，不伪称 PDF/PNG 成功 |
| 输入字段缺失 | 保守默认并披露；无科研材料时 failed |

## 7. 逐页语义、渲染复核与终版

先逐页对照源 PDF 与 `evidence_map.json`：检查主张含义、陈述类型、条件/否定/数值、图注与面板标签。写 `/app/work/semantic_review.json`，其中 `evidence_map_sha256` 必须是当前输出证据图的实际 SHA-256：

```json
{"status":"passed","evidence_map_sha256":"<actual-sha256>","reviewed_pages":[1],"pages":[{"page":1,"source_page_checked":true,"claim_type_checked":true,"caption_labels_checked":"not_applicable","decision":"passed"}],"uncertainty":[]}
```

再逐张检查 `pages/page-*.png`：文字溢出/截断、图片裁切与可读性、字体异常、模板页脚、图注对应和页序。写 `/app/work/visual_review.json`，绑定当前 deck、render report 和每页 PNG 的实际 SHA-256：

```json
{"status":"passed","deck_sha256":"<actual-sha256>","render_report_sha256":"<actual-sha256>","reviewed_pages":[1],"pages":[{"page":1,"png_sha256":"<actual-sha256>","overflow":false,"clipping":false,"figure_legible":true}],"accepted_font_fallbacks":[],"uncertainty":[]}
```

将 `[1]` 换成实际全部页码；发现问题则修复重渲染，未解决则 `status:"partial"` 并逐页记录。只有在实际确认字形与版面后，才把原请求字体加入 `accepted_font_fallbacks`；未接受的回退保持 partial，报告始终保留回退观察。无可用视觉检查能力时写 `status:"unavailable"` 和已覆盖范围，不得伪造页码或哈希；自动导出成功不等于语义或视觉复核完成。

```bash
python3 /skills/weekly-skill/scripts/snapshot.py create \
  --what "validated final deck" --why "source, layout, render and visual checks completed"
python3 /skills/weekly-skill/scripts/snapshot.py finalize --version <上一步实际版本>
python3 /skills/weekly-skill/scripts/make_result.py
```

确认 `/app/output` 至少有 `result.json/deck.pptx/deck.pdf/pages/*.png/plan.json/evidence_map.json/audit_report.json/semantic_review.json/visual_review.json/CHANGELOG.md/page_diff.json/version_manifest.json`。`result.json` 必须含合同全部原字段、`case_id`、真实状态、来源、不确定性、变更记录和由本次文件计算的 `self_check_metrics`；这些指标不是组织方评分。

## 局部编辑（只改第 N 页）

先快照，再改完整计划；保持页数一致：

```bash
python3 /skills/weekly-skill/scripts/snapshot.py create --what "before local edit" --why "rollback protection"
python3 /skills/weekly-skill/scripts/build_deck.py \
  --existing /app/output/deck.pptx --only-slide N --out /app/output/deck.pptx
```

对象级文本修改时，在目标页计划中加入带证据的 `object_edit:{shape,text,statement_type,evidence}`，并追加 `--only-shape "实际形状名"`。随后重跑数字审计、全稿布局/模板断言和导出，检查目标页与相邻页 PNG，再快照并标记终版。任何非目标既有包部件改变或丢失即失败，按快照 manifest 回退。详见 `assets/rules/local_edit_protocol.md`。

## 模型预算与确定性

脚本均为零模型调用。输入/主线至多 2 次、规划 1 次、图表判断 3 次、计划修复 6 次、视觉复核 3 次、局部编辑 4 次、最终一致性 2 次，总计至多 21 次，预留 43 次，不突破 64 次/900 秒/单响应 16384 tokens。不要为每个数字调用模型。固定文件命名与 JSON 顺序；除时间戳和渲染器元数据外，重复运行内容应一致。

## 完成前自检

```bash
python3 /skills/weekly-skill/scripts/self_check.py /skills/weekly-skill
```

逐项确认：8 类失败均有报告或规则闭环；所有合同字段存在；最终版本明确；任何未完成事项都在 `uncertainty`，没有将软件可用性、视觉质量或科研数据写成未验证的既成事实。
