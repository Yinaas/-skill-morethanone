# 使用说明

## 1. 适用边界与运行路径

本 Skill 用于把科研材料转换为可追溯、可编辑的生物机制图／通路图，或在保留原 SVG 内容的前提下修改图稿。它不推断材料未支持的机制，不替代科研判断，也不包含正式案例答案或测评结果。

正式运行时只从实际输入读取事实：

- `/input/case.json`：案例标识、任务字段及原始 `output_contract`；必须保留其要求。
- `/input/task.md`：本次图稿要求、目标格式与编辑约束。
- `/input/` 中由案例清单引用的 PDF、数据表、SVG、图片等：必须打开并读取实际内容。PDF 不能凭文件名猜内容；数据映射必须读取列与单元格；源保留编辑必须解析实际 SVG 元素。若工具只能抽文本或渲染页面，应分别保存提取记录并检查图、表和页码。
- `/app/work`：解析结果、检查点、`mechanism.json`、中间 SVG 和运行报告。
- `/app/output`：最终 `result.json`、可编辑源文件、SVG/PNG/PDF 等实际导出件及验证记录。

安装后的资源根目录默认为 `/skills/weekly-skill`。不要引用作者机器路径或本提交中的合成示例作为正式案例事实。

## 2. 固定调用顺序

以下命令规定脚本接口顺序；`agent creates mechanism.json` 是模型依据实际材料生成 IR 的步骤，不是脚本，也不能用预制 JSON 代替。

```bash
export SKILL_ROOT=/skills/weekly-skill
mkdir -p /app/work /app/output

# 1) 预检：读取 case、task、实际材料清单、工具与字体能力
python3 "$SKILL_ROOT/scripts/preflight.py" \
  --input /input --work /app/work --output /app/output

# 2) Agent 读取真实 PDF/数据/SVG，生成 /app/work/mechanism.json。
#    每条实体、边、数据映射均填写可解析 source_ref；未知项进入 uncertainty。

# 3a) 从零绘制：render 与 edit_svg 二选一；SVG 与 render-record.json 在此目录
python3 "$SKILL_ROOT/scripts/render.py" \
  --ir /app/work/mechanism.json --style "$SKILL_ROOT/config/style.json" \
  --output /app/output/rendered

# 4) 导出：保留 rendered 中的 SVG 可编辑源，生成真实 PNG/PDF 和 export-record.json
#    排除源保留模式的原始备份，支持单图和多面板。
mapfile -t SVG_FILES < <(find /app/output/rendered -maxdepth 1 -type f -name '*.svg' ! -name 'source.original.svg' -print | sort)
python3 "$SKILL_ROOT/scripts/export.py" \
  --svg "${SVG_FILES[@]}" --output /app/output --dpi 300

# 5) 验证：结构、引用、语义样式、图例、数据和导出共同检查
python3 "$SKILL_ROOT/scripts/validate.py" \
  --ir /app/work/mechanism.json --style "$SKILL_ROOT/config/style.json" \
  --svg /app/output/rendered --export-record /app/output/export-record.json \
  --output /app/output/validation.json

# 6) 收尾：汇总原 output_contract 字段、状态、来源、不确定性和修改记录
python3 "$SKILL_ROOT/scripts/finalize.py" \
  --case /input/case.json --ir /app/work/mechanism.json \
  --validation /app/output/validation.json \
  --export-record /app/output/export-record.json \
  --output /app/output --status success \
  --reason "Completed requested workflow; see validation and export records."
```

导出失败或验证失败时不得跳过 5/6 或把状态写成完成；按 `FAILURE_HANDLING.md` 保留检查点并输出部分结果。若任务未要求 PNG/PDF，仍需真实渲染预览用于检查，且以 `output_contract` 为准命名。

## 3. 源保留编辑模式

仅当输入含待编辑 SVG 时使用。先由预检清单确定真实路径，复制到 `/app/work` 并解析其图层、文本、id、viewBox 与引用资源。下例的 `/app/work/input-source.svg` 是已复制输入的占位路径，不是假定存在的文件：

```bash
# 替代上述 3a；其余 1、2、4、5、6 顺序不变
python3 "$SKILL_ROOT/scripts/edit_svg.py" inspect \
  --source /app/work/input-source.svg --output /app/work/svg-inspection.json

# Agent 根据 mechanism.json 和实际 SVG 生成 /app/work/svg-operations.json；
# 每个操作含 target、旧值、修改值、reason 与 source_ref。
python3 "$SKILL_ROOT/scripts/edit_svg.py" apply \
  --source /app/work/input-source.svg \
  --operations /app/work/svg-operations.json \
  --style "$SKILL_ROOT/config/style.json" --output /app/output/rendered
```

`edit_svg apply` 只执行 operations 中明确列出的元素；这些操作必须与 IR `change_records` 对应。它保留未涉及的文本、图层、id、几何和样式，原文件另存为 `source.original.svg`，实际差异在 `edit-map.json` 和 `change-records.json`。删除或替换原元素必须给出 before/after 与来源。不得将整图栅格化后冒充源保留编辑，也不得以从零重绘掩盖差异。普通 SVG 可做有唯一目标和旧值核验的标签编辑；renderer-compatible 图稿支持高层 `set_relation`／`set_data`。其他 SVG 可用 `set_attribute` 修改 `fill`、`stroke`、`stroke-width`、`stroke-dasharray`、`opacity`、`marker-end` 或 `marker-start`：每项要求精确目标、预期旧值、新值、理由和 source_ref，旧值不符或目标歧义会原子失败。它只保证指定视觉属性改变，关系语义和图例仍须用独立的来源约束操作逐项同步；marker 不存在或无法安全操作时标 partial，不得重绘后冒充保源。

保源模式使用独立校验命令，不强制原稿具有生成器的图层或 ID 约定：

```bash
python3 "$SKILL_ROOT/scripts/validate.py" \
  --ir /app/work/mechanism.json --style "$SKILL_ROOT/config/style.json" \
  --mode edit --edit-map /app/output/rendered/edit-map.json \
  --svg /app/output/rendered/mechanism.svg \
  --export-record /app/output/export-record.json \
  --output /app/output/validation.json
```

该校验核对原稿与成稿哈希、操作理由和来源、目标新文本、XML/ID、live text 及是否新增栅格元素；它不证明科学语义正确，仍须对照材料和预览复核。

## 4. 结果契约

`/app/output/result.json` 至少应包含：

- `case_id`：与输入完全一致；`status` 为 `success`、`partial` 或 `failed`，不能用导出成功替代科学内容完成。finalize 在验证或导出缺失／失败时会把请求的 success 降为 partial。
- `editable_sources`：实际存在的分层 SVG／其他可编辑源，含相对路径、格式与版本。
- `exports`：每个实际导出件的路径、格式、尺寸、PNG DPI、字体与色彩检查结果；不存在的格式不填写成功。
- `sources`：材料 id、版本／哈希（能获得时）、页／段／表／数据单元格与逐字引文。
- `data_mappings`：数据列到颜色、大小、线宽等的映射及单位、定义域、缺失值规则。
- `uncertainty`、`change_records`：开放问题与人工／自动修改；无则空数组。
- `validation`：结构、引用完整性、图例一致性、可编辑性、渲染和导出检查的状态与问题列表。
- 原 `case.json` 的 `output_contract` 要求的其他字段：字段名和层级原样满足，不以本清单覆盖原契约。

最终文件须实际存在、可打开，路径相对于 `/app/output` 可解析。部分结果必须具体列出已完成、缺失和失败项；不得声称未运行的检查已通过。

## 5. 资源使用与复查

`config/style.json` 是渲染器和图例的唯一视觉样式源；关系语义查 `config/relation_map.json`，命名查 `naming_rules.json` 与 `synonyms.json`。布局模板只提供约束，不提供任何真实案例坐标。合成例仅用于接口自检，详见 `examples/RUN.md`。

复查至少包括：每个实体和边能回溯；基因／蛋白、复合物／家族、细胞类型／区室未混用；未知方向没有箭头；跨膜位置有依据；图例与实际映射、数据列一致；SVG 文本和图层可编辑；相同 IR 重跑的结构与样式稳定。

## 6. 公开作品链接

提交根目录的 `GITHUB_URL.txt` 初始为占位符。发布到公开 GitHub 仓库后，将第一行整体替换为无需登录即可访问的本作品仓库、目录或文件 URL；若一个仓库包含多个作品，第二行保留本提交内相对路径 `SKILL.md`，也可改为实际子目录入口。不要用仓库私有链接、跳转短链或与本作品无关的主页。发布后在未登录 GitHub 的浏览器窗口打开第一行，确认能读取完整 Skill；提交前不得保留 `REPLACE_OWNER` 或 `REPLACE_REPO`。
