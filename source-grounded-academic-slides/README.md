# Source-grounded Academic Slides

将真实论文、指定模板和可选起始 PPTX 组织为可编辑、可讲解、可回查的学术演示稿。核心不是自动排版，而是同时维持四条约束：页级叙事、原文证据、模板完整性、真实渲染复核。本包不包含正式案例答案或预生成演示稿。

## 适用条件与边界

适用于组会、开题、中期、答辩和项目汇报等基于固定科研材料的页面生成与局部编辑；支持实验、综述、理论/方法论文的不同叙事骨架。输入必须能被运行用户读取，精确页数、页数上限、备用页计数口径、输出语言、受众、时长和证据范围以 `/input/case.json` 与 `/input/task.md` 为准。

不用于论文精读、跨文献综述、科研绘图算法研究、一般文字润色或 PPT 软件开发。没有原文时不补造科研结论；位图不凭像素估数；没有把数据绑定到原表/原文时不重绘。

## 输入与输出

### 运行时输入

| 路径 | 含义 |
|---|---|
| `/input/case.json` | `case_id`、`output_contract`、材料路径及显式约束 |
| `/input/task.md` | 受众、时长、页数上限、模板与证据要求 |
| `/input/**/*.pdf` | 原始论文；结构化答案层不存在时自行解析 |
| `/input/**/*.pptx` | 模板和/或起始 deck；显式字段优先于文件名分类 |
| `/app/environment/resources.yaml` | 实际工具清单；存在时先读，可用性仍以探测为准 |

### 最终输出

`/app/output/` 包含：

- `result.json`：`output_contract` 全部字段、`case_id`、真实 `status`、`sources`、`uncertainty`、变更记录和最终版本。
- `deck.pptx`：原生文本、图片槽/图片、图注和 speaker notes 可编辑；不使用整页图片代替页面。
- `deck.pdf`、`pages/page-001.png` 等：LibreOffice 实际导出及逐页渲染。
- `plan.json`、`evidence_map.json`：页级金标准及页面/要点/图表到 PDF 页码、章节、段落、图表和原文摘录的映射。
- `audit_report.json`：每个可见数字/百分比/年份/声明符号的页面值、原文值与定位。
- `layout_report.json`、`render_report.json`、`semantic_review.json`、`visual_review.json`、`figure_report.json`：结构、容量、继承链、字体、导出与哈希绑定的逐页复核记录。
- `CHANGELOG.md`、`page_diff.json`、`version_manifest.json`、`hash_manifest.json`：版本、回退和文件完整性。
- `paper_index.json`、`build_report.json`、可用时的 `run_log.txt`：独立复核所需中间证据。

`/app/work/versions/vNNN/` 保存不可覆盖的快照；最终版由 `version_manifest.json` 的 `final_version` 显式指定。

## 快速调用

```bash
python3 /skills/weekly-skill/scripts/parse_case.py
python3 /skills/weekly-skill/scripts/parse_pdf.py --pdf /input/paper.pdf
python3 /skills/weekly-skill/scripts/plan_deck.py
python3 /skills/weekly-skill/scripts/build_deck.py
python3 /skills/weekly-skill/scripts/snapshot.py create \
  --what "baseline source-excerpt deck" --why "preserve a usable early deliverable"
python3 /skills/weekly-skill/scripts/export_render.py
```

随后由 Agent 根据 `paper.json` 和 `assets/rules/plan_schema.json` 写 `/app/work/plan_draft.json`，再运行：

```bash
python3 /skills/weekly-skill/scripts/plan_deck.py --draft /app/work/plan_draft.json
python3 /skills/weekly-skill/scripts/extract_figures.py
python3 /skills/weekly-skill/scripts/plan_deck.py \
  --draft /app/work/plan_draft.json --figure-report /app/work/figure_report.json
python3 /skills/weekly-skill/scripts/build_deck.py
python3 /skills/weekly-skill/scripts/audit_numbers.py
python3 /skills/weekly-skill/scripts/export_render.py
python3 /skills/weekly-skill/scripts/check_layout.py
```

审计或布局脚本返回 `1` 表示发现需要修复/披露的问题，返回 `2` 表示输入或依赖等灾难性失败。不要在循环外用 `set -e` 将审计结果误判为脚本未运行。每轮修复后重新执行全部检查；最多三轮，未解决项进入 `uncertainty` 并将状态保持为 `partial`。

逐页对照源文件后写 `semantic_review.json`，逐页检查 PNG 后写 `visual_review.json`；完整字段见 `SKILL.md`。前者绑定当前 `evidence_map.json` 哈希并记录主张、陈述类型和图注/标签检查，后者绑定当前 deck、render report 和每张 PNG 的哈希。

`reviewed_pages` 必须覆盖实际全部页面；有问题或无视觉能力时使用 `partial/unavailable` 并记录已覆盖范围。`accepted_font_fallbacks` 只能在实际检查字形和版面后填写，未列入的回退仍阻止 `success`；所有回退无论是否接受都保留在 `render_report.json`。最后创建终版快照、标记版本并汇总：

```bash
python3 /skills/weekly-skill/scripts/snapshot.py create \
  --what "validated final deck" --why "source, layout and render checks completed"
python3 /skills/weekly-skill/scripts/snapshot.py finalize --version v002
python3 /skills/weekly-skill/scripts/make_result.py
```

实际版本号以命令输出为准，不要照抄 `v002`。

## 关键方法

1. **保底先行**：`plan_deck.py` 在无模型草稿时仅用原文摘录生成基础计划。建稿和快照发生后，再进行结论式标题、页序和压缩增强。
2. **断言—证据页面**：每页一个源支持的结论，默认至多 5 条要点、每条 180 字符、标题 110 字符。超量内容先放备注，再合并低优先级页，不突破页数上限。
3. **图注原文**：图号和 caption 必须匹配唯一解析图注；页面图注只能为原文摘录。
4. **原图优先**：自动区域仅供复核，`deck_safe=false` 的图不能入稿。显式 bbox 裁图、表格/JSON 数据绑定重绘、显式缺失是三且仅有的处理路径。
5. **数字零取整**：审计采用 Unicode 和空白规范化后的词法精确匹配，并要求命中本页证据摘录；只在论文其他位置出现时列为 `unanchored`。不设置数值容差，不把 `1.0` 当作 `1`，不自动“修成”看似合理的数。
6. **模板保护**：母版、版式和 theme XML 使用规范化哈希断言并恢复原字节；逐页解析 slide→layout→master→theme 关系链；页脚、日期和页码槽不填内容。起始 deck 在其自身页面上适配。
7. **真实局部编辑**：`--existing` 与 `--only-slide` 同时使用时，非目标既有包部件原字节恢复并校验；追加 `--only-shape` 时仅修改计划指定的现有文本形状。编辑后仍检查全稿。
8. **诚实状态**：缺输入、缺图、数字未匹配或未锚定、导出失败、字体检索到回退、语义/视觉复核不完整或哈希陈旧、合同字段无法回填均阻止 `success`。

## 参数与脚本入口

所有路径参数均有题目约定的绝对默认值；下表只列常用覆盖项。

| 脚本 | 主要参数 | 输出 |
|---|---|---|
| `parse_case.py` | `--input`、`--out` | `task_spec.json` |
| `parse_pdf.py` | `--pdf`、`--out`、`--text-out` | `paper.json`、带页码文本 |
| `plan_deck.py` | `--draft`、`--figure-report`、`--out`、`--evidence-out` | 计划和证据映射 |
| `extract_figures.py` | `--paper`、`--plan`、`--out-dir`、`--report` | 原图/重绘、区域与数据绑定报告 |
| `build_deck.py` | `--plan`、`--task-spec`、`--out`、`--report`、`--existing`、`--only-slide`、可选 `--only-shape` | PPTX 与建稿报告 |
| `audit_numbers.py` | `--deck`、`--plan`、`--paper`、`--out` | 数字/符号/图注审计 |
| `check_layout.py` | `--deck`、`--render-report`、`--out` | 页数、容量、图片、备注、模板与导出件检查 |
| `export_render.py` | `--deck`、`--out-dir`、`--work-dir`、`--out` | 真实 PDF、PNG、字体和命令记录 |
| `snapshot.py` | `create/diff/finalize`，见 `--help` | 快照、逐页 diff、CHANGELOG、最终指针 |
| `make_result.py` | `--task-spec`、`--work`、`--output`、`--out` | 合同完整的 `result.json` |
| `self_check.py` | 可选包根路径 | 文件树、UTF-8、语法、限额和凭证模式检查 |

## 依赖与版本

运行目标为 Python 3.10+。脚本只在相应功能被调用时导入可选依赖：

- `PyMuPDF`：PDF 几何、位图/矢量证据、表格提取、原图裁剪；缺失时文本解析可回退到 Poppler `pdftotext`，但不能声称获得 bbox 或表格数据。
- `python-pptx`：可编辑 PPTX 和原生备注；缺失时不能建稿，返回明确依赖错误。
- `matplotlib`：仅用于已验证数据源的确定性重绘。
- LibreOffice/`soffice`：真实 PDF 导出；Poppler `pdftoppm`、`pdfinfo` 或 PyMuPDF：页数与 PNG 验证。
- Fontconfig `fc-list`、`fc-match`：实际字体声明与匹配观察。匹配结果不证明每个 glyph 的实际使用。

平台预装工具以 `environment/resources.yaml` 为准，本包不 vendoring 二进制，也不假设网络可安装依赖。实际探测路径、命令返回码和版本写入报告；README 不把未观察的软件版本写成运行状态。若运行环境允许自行补依赖，可安装 `PyMuPDF python-pptx matplotlib`，安装后重新探测。

## 失败处理

| 情况 | 处置 |
|---|---|
| 输入字段缺失 | 保守默认并记录；科研内容不从标签补造 |
| 缺图或区域不可靠 | 显式“原图缺失”，不插占位图；补充 bbox 后重跑 |
| 位图无法取数 | 只引原图；没有表格/JSON 绑定就不重绘 |
| 槽位不足 | 保持模板，使用受控可编辑槽位替代并记录；内容优先入备注/分页，不硬塞 |
| 字体缺失 | 记录 Fontconfig 回退；不擅自改母版，未确认字形与版式前保持 partial |
| 页数超限或不等于精确数量 | 按问题—主结果—必要方法—限制—结论优先级合并；备用页按案例口径计数 |
| 数字不匹配或仅在论文他处出现 | 回源修正、补本页证据或列入 uncertainty，不静默通过 |
| 导出失败 | 保留 PPTX、计划和命令日志，PDF/PNG 不伪称成功 |
| 局部编辑影响他页 | 完整性检查失败；从编辑前快照回退 |
| 900 秒内无法完成 | 交付最近保底快照和真实 partial 结果，说明未完成环节 |

## 确定性与预算

脚本不调用模型、不使用随机内容；JSON 键排序，文件命名固定，重绘固定后端且不依赖随机状态。时间戳和外部渲染器可能产生的二进制元数据不属于内容确定性承诺。同一输入下计划文本、证据映射和审计判定应一致。

典型模型判断分配为：输入/主线 2 次、页序规划 1 次、图表判断至多 3 次、计划修复至多 6 次、逐页视觉复核至多 3 次、局部编辑至多 4 次、最终一致性 2 次，合计至多 21 次，保留 43 次余量，低于每案例 64 次硬上限。确定性脚本不消耗模型请求。

## 自查与已知问题

```bash
python3 /skills/weekly-skill/scripts/self_check.py /skills/weekly-skill
python3 /skills/weekly-skill/scripts/audit_numbers.py
python3 /skills/weekly-skill/scripts/check_layout.py
```

已知限制：双栏阅读顺序和跨页 caption 仍依赖 PDF 文本质量；自动表格提取可能不存在或需要单元格映射复核；静态溢出估计不能替代 PNG 目检；多 PDF 不会自动合并为一篇证据语料；起始 deck 中非占位符装饰与旧内容需要渲染复核；Fontconfig 回退观察不能单独证明实际 glyph 缺失。上述限制均应体现在相应报告，而不是由文字说明掩盖运行失败。
