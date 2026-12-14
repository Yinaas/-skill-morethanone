---
name: evidence-based-academic-presentations
description: 将真实论文、补充材料和既有 deck 组织为可编辑、可渲染、逐页证据可追溯的学术汇报；用于学术汇报、组会报告、答辩幻灯片、评审演示、slides from paper、按听众与时长规划页面及准备问答时。每页形成结论式主张、来源定位和讲稿，并保留取舍记录。不用于无源材料的通用 PPT、代写论文、从原始数据重新分析或生成科研图。
---

# 有证据映射的学术汇报组织

## 1. 用途与边界

把已有科研材料转换为指定听众、时长和模板下可直接讲述的页面。交付必须形成五个闭环：可检查的报告目标、听众定位、叙事顺序、逐页重点、问答准备。核心不是压缩论文，而是决定哪些证据以何种顺序上页，并使每个科学论断可回查、每次取舍可复核。

不重新做研究，不用模型补画源图，不把摘要、目录或 Results 逐段搬成页面。没有真实可读材料时，只交付缺失说明和可复用空骨架，result 标 failed/partial；不伪造页面证据去满足正常 schema，也不编造科学内容。

## 2. 输入、输出与运行预算

### 输入事实顺序

1. 先读实际 `environment/resources.yaml`，再决定工具链；`parse_inputs.py` 的实时探测用于复核，不能把预装清单当作执行成功。
2. 读 `/input/case.json` 与 `/input/task.md`，取得真实 `case_id`、听众、时长、页数、模板、起始 deck（如有）和 `output_contract`。
3. 枚举并真实读取全部材料。case 显式声明 `source_files/material_files` 时只将这些真实引用作为科学来源，其他文件标为 unreferenced_input；未声明时才全目录发现。PDF 没有预提取答案层；文件名、领域标签和示例都不是内容证据。
4. 任务硬约束优先于默认模板。约束含义有歧义时采用较保守的页数/结论口径并记 uncertainty，不臆造补充条件。

### 输出

工作文件放 `/app/work`；最终文件放 `/app/output`，至少包括：

- 与模板同格式的可编辑演示文件，优先 `presentation.pptx`，含逐页讲稿/备注；正片后接模板一致的备用页。
- 本次真实渲染的多页 PDF 与逐页 PNG；不能把截图占位或旧文件记为本次导出。
- `page_plan.json`、`evidence_map.json`、`evidence_report.json`、`build_report.json`、`render_report.json`。
- `result.json`：原 `output_contract` 的全部字段（不得遗漏、改名或仅嵌套到别的字段）、`case_id`、`status`、`status_reason`、`sources`、`uncertainty`、`change_records`、`self_check`、`capability_evidence` 和 `export_chain`。
- 降级时仍保留可编辑 HTML/Markdown、证据映射、结构化失败报告和 result.json；无真实预览则明确 `preview_unavailable`，不得声称完整成功。

### 预算策略

64 次模型请求、900 秒、单次 16384 tokens 内运行。模型负责主线、取舍、语义/强度复核和 PNG 目检；脚本负责探测、提取、校验、组装、导出与结果落盘。初始化后立即写 partial result，此后每阶段原子更新。合并规划判断，避免逐页反复调用模型；接近时间上限时停止美化，保存当前最优结果并准确标 partial/failed。

## 3. 七阶段管线

### 阶段 0｜环境与输入读取

**操作**：设置 `SKILL_DIR` 为当前安装目录（正式评测是 `/skills/weekly-skill`），运行：

```bash
python3 "$SKILL_DIR/resources/scripts/result_emit.py" \
  --case /input/case.json --output /app/output/result.json --status partial
python3 "$SKILL_DIR/resources/scripts/parse_inputs.py"
python3 "$SKILL_DIR/resources/scripts/extract_sources.py" \
  --manifest /app/work/input_manifest.json --out /app/work/sources --images
```

逐个打开实际材料与提取文本；PDF 页码以提取目录的物理页序为准，若引用印刷页码须另注明。需要公式/缺图核对时，用实际可用的 `pdftoppm` 或 PyMuPDF 渲染对应源页；`--images` 只提取已有嵌入图，不生成科研素材。

**产物**：`work/input_manifest.json`、`work/sources/source_catalog.json`、逐源分页文本/JSON、early partial result。

**通过标准**：资源清单和输入已读，每个来源有真实路径、SHA-256、读取状态；模板与起始 deck 来自 case 引用或真实文件探测，工具选择与失败有记录。没有来源时转入异常分支而非继续编内容。

### 阶段 1｜研究主线提取

从材料提取研究问题、方法、结果、限制。结果必须保留关键数字、单位、比较条件、样本/误差信息和图表编号；限制包含材料明确报告的不利结果与外推边界。写 `work/mainline.json`：

```json
{
  "case_id": "actual id",
  "research_question": [{"statement": "", "source_id": "S01", "source_locator": {"page": 1, "section": ""}, "source_excerpt": "verbatim", "evidence_strength": "moderate"}],
  "methods": [],
  "results": [],
  "limitations": []
}
```

四个数组均使用同一项结构；方法或结果通常有多项。`evidence_strength` 只能是 `strong/moderate/weak/speculative`，对应强/中/弱/推测。强度依据直接性、对照与统计/验证范围，不依据措辞气势。

**通过标准**：四要素齐全或明确标注材料未提供；每项有逐字摘录和定位，未把推断写成观察。

### 阶段 2｜目标—听众—约束解析

将目标写成听众能作出的判断或行动，例如“让评委判断创新是否被对照证据支持”，而非“介绍论文”。从 `narrative_templates/` 选择 `组会.md`、`答辩.md` 或 `评审.md`，显式记录听众先验知识、关注点、术语深度、证据深度和结论强度口径。

未指定页数时按 1.5–2 分钟/页，默认 `round(分钟/1.75)`；任务页数覆盖默认值。用所选模板权重和最大余数法分配叙事段，备用页不占正片时长。若固定总页数是否含备用页不明确，优先确保正片可按时讲完并记录解释。

**产物/通过标准**：page plan 的 `objective`、`audience`、`timing` 完整；核心页数和逐页秒数满足硬约束，目标能由至少一条 success criterion 检查。

### 阶段 3｜叙事规划与取舍

在“问题—方法—结果—结论”主骨架上按听众重排，不按论文目录复述。每页有且仅有一个主张；标题必须是结论句，不得只写“实验结果”“研究方法”。每个主张链接主线项和证据；每个叙事段回答模板规定的问题。

将保留、压缩、舍弃、移备用页的决定写入 `change_records`，字段为 `change_id/action/source_locator/reason/destination`。压缩不得删掉限制或改变强度；无内容被删也要记录 retain/压缩决策，不能留下无法复核的隐形取舍。

**产物**：`work/page_plan.json`，结构遵循 `schemas/page_plan.schema.json`。

**通过标准**：五件套中的目标、听众、叙事、逐页重点齐备；核心页连续且备用页为连续后缀；标题、页数、时间和来源链接通过 lint。

### 阶段 4｜页级内容与证据绑定

为每页填写：结论式标题、唯一 claim、必要 bullets、证据 ID、强/中/弱/推测、源图/表 visual、speaker_notes、timing_seconds。`evidence_map.json` 遵循对应 schema，每页至少一个 evidence；`source_excerpt` 必须是该源页提取文本的逐字片段，`verified_strings` 列出关键数字/符号。

- 数字、公式、上下标、希腊字母、引用编号与源材料逐字符核对；语义和强度还需打开源页人工复核，lint 不能替代。
- visual 绑定 `source_id + source_locator + actual path + caption`。可用/低清图另填 `source_page` 与实际文件的 `asset_sha256`；嵌入图须匹配 catalog asset，源页渲染/裁剪须声明 `derivation=source_page_render/source_page_crop`（裁剪另记 crop_box）并链接同页 `supports=[visual]` 的证据。只用源图；缺图用文字描述占位，低清图不放大伪造。
- 备注写导入、强调重点、解释、过渡和可能追问，不重复页面文字，不与页面结论冲突。页面回答“讲什么”，备注回答“怎么讲”。
- 图形表达建议可写入 visual caption/alt_text，但不得把建议当成已生成图。

运行：

```bash
python3 "$SKILL_DIR/resources/scripts/evidence_lint.py" \
  --plan /app/work/page_plan.json --evidence /app/work/evidence_map.json \
  --catalog /app/work/sources/source_catalog.json --case /input/case.json \
  --report /app/output/evidence_report.json --require-semantic-review
```

**通过标准**：lint 无 error；每条证据 `semantic_review=passed` 是已实际对照源页，而非批量填值。含数字页、关键结论页和全部备用页均完成语义抽查。

### 阶段 5｜问答预演

针对 `mechanism/data/control/limitation`（机制、数据、对照、局限）各至少一条，填写问题、口径一致的 answer_points、正片 page_id、备用 page_id 和 evidence_id。回答顺序为“结论—证据页—边界”；材料无法判断时直接说明，不能临场补造。备用页与正片一样有证据、备注和模板。

**通过标准**：lint 识别四类且无悬空页码/证据引用；问答中的数字和结论强度与正片一致。

### 阶段 6｜模板构建、实际导出与修复

先复制最终 plan/map 到 output，再构建。模板和起始 deck 参数仅在真实存在时使用：

```bash
cp /app/work/page_plan.json /app/output/page_plan.json
cp /app/work/evidence_map.json /app/output/evidence_map.json
python3 "$SKILL_DIR/resources/scripts/build_deck.py" \
  --plan /app/work/page_plan.json --evidence /app/work/evidence_map.json \
  --template /actual/template.pptx --start-deck /actual/start.pptx \
  --output /app/output/presentation.pptx --report /app/output/build_report.json
python3 "$SKILL_DIR/resources/scripts/render_check.py" \
  --deck /app/output/presentation.pptx --plan /app/work/page_plan.json \
  --out-dir /app/output/rendered --report /app/output/render_report.json \
  --evidence-report /app/output/evidence_report.json --expected-slides <实际总页数>
```

没有相应参数时省略该参数，不能创建虚假路径。构建器保留 master/layout/theme；起始 deck 按 `source_slide_index` 复用，必要时用 `slot_map` 指定真实槽位。模板与起始 deck 同时存在时，脚本核对页面尺寸、主题 XML 哈希和母版数量；不兼容则明确 failed，保留 HTML/MD，不得静默忽略模板。未计划页默认仅从输出副本移除并记录；`--keep-unplanned` 仅在任务要求保留时使用。模板槽位不足时压缩或移备用页，不撑出版面。

渲染器检查页数、PDF 文本缺失、估计溢出、对象越界、图片比例、PNG 解码/空白页、图片路径和字体。发现缺字体时，选择 `fc-list` 实际存在的回退字体，使用 `--repair-fonts --fallback-font <已安装字体>` 重跑并记录原/新字体，然后再次完整渲染。所有修复后重跑 lint/build/render；逐页打开 PNG 检查遮挡、溢出、公式和图表对应，将每页 `page_id/status/reviewer/observed` 写入 `work/visual_review.json`，最后一次 render 命令追加 `--visual-review /app/work/visual_review.json`。不以返回码代替目检；缺目检记录只能技术通过并带警告，不能最终 success。

**通过标准**：可编辑文件存在且可打开；母版/版式记录完整；PDF/PNG 为本次真实生成且页数一致；render report 无未解决 error，PNG 目检通过。技术通过不等于科学正确，二者分别记录。

### 阶段 7｜交付与自证

把来源、产物路径、实际命令/返回码、字体/模板、修复和降级写入 result。`sources` 每项含 `source_id/path/sha256/role/read_status`；`uncertainty` 每项区分 `missing_material/cannot_determine/runtime_failure` 等类型并列受影响页面与缓解措施。change_records 同时覆盖内容取舍、模板、字体和导出修复。

用 `result_emit.py --patch <实际补丁.json>` 填入原 output_contract 字段及最终记录，用 `--append` 递归追加事件；数组 patch 会替换，append 才追加。脚本固定 case_id/case_sha256，跨案例或 case 文件变化会拒绝复用旧 result，必须使用新输出目录。`capability_evidence.observed_this_run` 只写实际观察，例如 lint 页数、发现并修复的问题；不得虚构基础 Agent 分数或提升百分比。

最后执行 `checklists/上台前检查清单.md`。在 `export_chain` 填实际 `evidence_lint_status/render_status/visual_review_complete`，在 `self_check.overall` 填实际总评；最终 success 命令加 `--enforce-success`，由脚本拒绝空合同字段、无来源、未完成 lint/渲染/目检的错误成功。仅当合同字段有真实值、必需科学/语义/渲染检查全部完成时设 `success`；部分产物可用但有缺失时设 `partial` 并写范围；核心任务不可完成时设 `failed`，仍保留证据和失败原因。

## 4. 资源索引

| 资源 | 用途与调用时机 |
|---|---|
| `resources/narrative_templates/组会.md` | 阶段 2–3：进度、方法、风险和同行讨论导向的页数骨架 |
| `resources/narrative_templates/答辩.md` | 阶段 2–3：贡献—实现—验证—边界链条 |
| `resources/narrative_templates/评审.md` | 阶段 2–3：决策判据、证据强度、相对价值与风险 |
| `resources/schemas/page_plan.schema.json` | 阶段 2–5：五件套、逐页内容、问答和取舍结构 |
| `resources/schemas/evidence_map.schema.json` | 阶段 4：页级定位、逐字摘录、数字串和强度 |
| `resources/schemas/result.schema.json` | 阶段 0/7：通用诚实结果外壳；动态合同仍以 case 为准 |
| `resources/scripts/parse_inputs.py` | 阶段 0：资源、工具、约束、材料、模板与起始 deck 探测 |
| `resources/scripts/result_emit.py` | 阶段 0 起每阶段：保留合同字段、原子写 partial/增量结果 |
| `resources/scripts/extract_sources.py` | 阶段 0：分页文本、来源哈希、可选 PDF 原图提取 |
| `resources/scripts/evidence_lint.py` | 阶段 4–5 及修复后：结构、数字、定位、时间、问答 lint |
| `resources/scripts/build_deck.py` | 阶段 6：模板内构建 PPTX、备注、证据页脚及 HTML/MD 降级 |
| `resources/scripts/render_check.py` | 阶段 6：实际 PDF/PNG 导出、字体修复和技术检查 |
| `resources/checklists/上台前检查清单.md` | 阶段 7：最终闭环与合同检查 |
| `resources/checklists/导出渲染检查清单.md` | 阶段 6：机器报告后的逐页技术目检 |
| `resources/checklists/证据一致性抽查清单.md` | 阶段 4/7：源页语义、数字与强度复核 |
| `resources/USAGE.md` | 依赖版本/来源、安装、限制、维护、失败处理和增益验证方法 |
| `resources/examples/minimal_example.md` | 合成接口示例的输入、命令和示意输出；非正式案例 |

## 5. 异常处理矩阵

| 异常 | 检测 | 必须动作 |
|---|---|---|
| 材料缺失 | manifest/实际打开显示不存在或不可读 | `missing_material`；列出缺失范围，保留空骨架，不从文件名补内容 |
| 无法判断 | 材料未给结论、对照不足或约束歧义 | `cannot_determine`；页面/问答明确“不足以判断”，降低强度，不作事实断言 |
| 运行失败 | 命令非零、异常或依赖缺失 | `runtime_failure`；记录命令/返回码，保住当前产物，不能与其他两类混写 |
| 论文缺图/图提取失败 | 图位为空、extract images 警告或文件不存在 | 页面标“源图缺失”，仅用源材料文字描述占位，记 uncertainty；禁止生成替代科研图 |
| 图表分辨率不足 | 原图像素/尺寸和渲染 PNG 检查 | 保留原图和纵横比，页面加注并记 uncertainty；禁止放大伪造清晰度 |
| 公式/符号丢失 | 提取乱码、PDF 文本核对或 PNG 目检异常 | 回退到真实源页截图或保守文字转述，标不确定性并核对上下标/负号 |
| 模板与内容冲突 | 槽位容量、build overflow risk、PNG 目检 | 优先保模板，压缩或移备用页，记 change_records 后重渲染 |
| 字体缺失 | fc-list 对比及 render report | 选实际安装字体回退，记录原/新字体和页面，重新导出检查 |
| 导出失败 | soffice/browser 非零或 PDF 不存在 | 同一路径重试一次；再用可用 HTML+Chromium 降级；始终保可编辑源文件和 result |
| 超时风险 | 900 秒时钟和剩余阶段检查 | 立即写当前最优 partial，停止非必要美化，说明未完成项 |
| 重复/长材料运行 | 哈希、分页目录、固定排序和原子写 | 复用当次真实提取，不跨案例复用答案；确定性重建并覆盖当次输出 |

## 6. 最终自查

- 五件套闭环且每页一个结论式主张、强度标签、证据和非重复备注。
- 所有数字、图表和公式与真实来源一致；语义/强度复核有实际记录。
- 页数与时长符合约束，四类问答都有正片和备用页定位。
- 模板母版/版式保留，真实 PDF/PNG 存在，技术报告和 PNG 目检无未解决错误。
- 取舍、字体、模板、导出和降级均入 change_records；不确定性三类分开。
- result.json 原合同字段无遗漏/改名，状态与证据一致，无虚构软件状态、科学数据或 benchmark 分数。

## 7. 最小调用示例

见 `resources/examples/minimal_example.md`。其中所有科学内容均为**合成接口示例**，不是正式测试输入、正式案例输出或得分证据。真实案例必须重新读取并生成所有页级内容。
