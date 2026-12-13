---
name: biological-mechanism-pathway
description: 从真实论文、机制文字、源数据或既有 SVG 生成和保源编辑可回溯的生物机制图、通路图与机制示意图；适用于 biological_mechanism_pathway、pathway diagram、mechanism figure、figure redraw/edit、图谱数据编码及 SVG/PNG/PDF 交付。不用于脱离材料的通路常识补全、单纯统计检验或只美化无来源的装饰图。
---

# 生物机制与通路图

把实际材料先转为来源绑定的机制 IR，再由确定性脚本生成或编辑图稿。LLM 负责阅读、语义判断和复核，不直接手写整幅 SVG；`config/style.json` 同时驱动图面与图例。任何未知、冲突、失败均保留并报告，不能凭实体名称或常见通路补机制。

## 交付物与检查点

正式输入为 `/input/case.json`、`/input/task.md` 及清单列出的实际材料。使用 `/app/work` 处理，最终写入 `/app/output`：

- `rendered/mechanism.svg` 或 `panel-*.svg`：分层、live text、稳定 ID 的可编辑源；保源模式另有 `source.original.svg`、`edit-map.json` 和 `change-records.json`。
- 每个成稿 SVG 对应的真实 PNG（默认至少 300 DPI）与矢量 PDF，以及 `export-record.json`。
- `validation.json`、`result.json`；结果保留原 `output_contract` 的全部字段并加入完全一致的 `case_id`。
- 诚实填写 `status`、`reasons`、`sources`、`uncertainty`、`change_records`、产物哈希、版本和导出参数。`success` 不表示结构脚本已经证明科学正确，仍须完成语义与预览复核。

按以下顺序尽早落盘：`input-manifest.json`/`preflight.json` → `extracted-evidence.json` → `mechanism.json` → SVG/render record → 导出记录 → 验证记录 → `result.json`。中断或失败时保留最近的诚实 partial，不从头反复消耗预算。

## 1. 预检与读取真实材料

```bash
export SKILL_ROOT=/skills/weekly-skill
mkdir -p /app/work /app/output
cd /app/work
python3 "$SKILL_ROOT/scripts/preflight.py" --input /input --work /app/work --output /app/output
```

1. 阅读实际的 `environment/resources.yaml`（若存在）和 `preflight.json`，只调用清单声明且探测可用的工具。预检记录资源文本，不假装解析 YAML。
2. 阅读完整 `case.json` 和 `task.md`，提取目标实体/分支/反馈、编辑对象、文件格式和原 `output_contract`。
3. 打开材料本体。PDF 先用声明的文本工具，再渲染相关页检查图、表、阅读顺序和页码；扫描页才在声明时使用 OCR。不得按文件名或领域标签猜内容。数据表读取实际表头、行、列、单位与单元格；既有 SVG 先解析，不以截图代替。
4. 把来源版本/哈希、页/段/表/单元格定位、逐字 quote 和提取局限写入 `/app/work/extracted-evidence.json`。OCR 文本必须标记 OCR，不能与原生文本混淆。

## 2. 建立并复核机制 IR

按 `schema/mechanism.schema.json` 创建 `/app/work/mechanism.json`，先保存覆盖任务核心内容的最小完整版本，再增量补充。字段细则见 `references/METHOD.md`。

- 每个实体、边和数据映射必须有可解析的 `source_ref`（`source_id`、结构化 `locator`、逐字 `quote`）及有依据的置信等级；不得生成虚假的小数置信度。
- 同名基因和蛋白使用不同 ID。遵循材料命名与 `config/naming_rules.json`：基因斜体、蛋白正体，物种规则只在物种明确时应用。复合物列材料明确的成员；家族、细胞类型、区室不得混用。
- 按 `config/relation_map.json` 判定施事、受事、关系、否定和证据范围。激活、抑制、结合、修饰和转运不可互换；未知类型或方向使用 `relation=unknown`、问号与 uncertainty，绝不猜箭头。
- 转运用不同区室状态节点连接，或提供可解析且不同的 `modifier.from/to`；同一蛋白的不同位置状态使用不同 ID，不能把位置变化省略为无目标自环。
- 跨膜必须有材料依据；膜关联不等于跨膜。区室未知就放 unknown，不默认胞质。
- 每个数据编码对应实际列和 `data_mappings` 的 scale/domain/range/units/source_ref。没有数据就不增加表达量、显著性或数值色阶。冲突不静默择一。
- 对照任务逐项复核并行分支、反馈极性、省略条件和目标实体是否齐全。Schema/脚本检查不能替代这一语义复核。

## 3. 从零生成或保源编辑

### A. 从零生成

```bash
python3 "$SKILL_ROOT/scripts/render.py" \
  --ir /app/work/mechanism.json \
  --style "$SKILL_ROOT/config/style.json" \
  --output /app/output/rendered
```

布局按区室语义与材料 order 排列，默认胞外—膜—胞质—核；跨膜受体跨膜带，分支稳定扇出，反馈走曲线回边。超过每面板实体上限时保留所有实体/边并拆面板，不删困难内容。线性、分支、反馈、多区室约束见 `assets/layouts/`。

### B. 既有 SVG 保源编辑

仅在输入确有待编辑 SVG 时使用。先检查，再写最小 operations；每项含目标、预期旧值、新值、理由和 source_ref，并同步更新 IR 与 change records。

```bash
python3 "$SKILL_ROOT/scripts/edit_svg.py" inspect \
  --source /app/work/input-source.svg --output /app/work/svg-inspection.json
python3 "$SKILL_ROOT/scripts/edit_svg.py" apply \
  --source /app/work/input-source.svg \
  --operations /app/work/svg-operations.json \
  --style "$SKILL_ROOT/config/style.json" --output /app/output/rendered
```

保留所有未涉及的文本、ID、几何、样式和图层，禁止整图重序列化或重绘后冒充保源。普通 SVG 支持带旧值核验的唯一目标标签编辑；renderer-compatible 图稿可用高层 `set_relation`／`set_data`。其他 SVG 可用 `set_attribute` 对既有视觉属性做最小修改：必须提供精确 `target_id`、允许属性名、预期 `old`、`new`、理由和 source_ref；`old=null` 仅用于明确断言属性原不存在。关系或数据变化涉及的边、标签和图例须分别列出操作，不能自动假定原图例已同步。所需 marker 不存在或目标歧义时保留原稿并标 partial。

## 4. 真实导出、校验与预览

```bash
mapfile -t SVG_FILES < <(find /app/output/rendered -maxdepth 1 -type f -name '*.svg' ! -name 'source.original.svg' -print | sort)
python3 "$SKILL_ROOT/scripts/export.py" --svg "${SVG_FILES[@]}" --output /app/output --dpi 300
python3 "$SKILL_ROOT/scripts/validate.py" \
  --ir /app/work/mechanism.json --style "$SKILL_ROOT/config/style.json" \
  --svg /app/output/rendered --export-record /app/output/export-record.json \
  --output /app/output/validation.json
```

保源模式将 validate 改为增加 `--mode edit --edit-map /app/output/rendered/edit-map.json`，并把 `--svg` 指向编辑后的单个 SVG。完整命令见 `references/USAGE.md`。

脚本返回非零时仍保存报告并进入收尾，不能用 shell `&&` 让 finalize 被跳过。无导出后端时，只有在环境允许且任务许可时才安装 `CairoSVG>=2.5`；否则交付已有 SVG 并标 partial。不得伪造 PNG/PDF 或软件状态。

打开实际 PNG/PDF 预览，检查：中文字形、基因斜体、文本裁切/重叠、节点与箭头接触、方向、T 形端点、修饰缩写、转运 from/to、反馈极性、未知问号、跨膜/区室、图例刻度和面板连接符。若需修改，从零模式改 IR/style 后重渲染；保源模式改 operations。重跑受影响的 export 和 validate。

## 5. 诚实收尾

```bash
python3 "$SKILL_ROOT/scripts/finalize.py" \
  --case /input/case.json --ir /app/work/mechanism.json \
  --validation /app/output/validation.json \
  --export-record /app/output/export-record.json \
  --output /app/output --status success \
  --reason "Requested workflow completed; structural and export evidence are recorded."
```

仅在任务语义、必需源文件、目标导出及验证均完成时请求 success；保源模式可追加实际存在的 `--change-record /app/output/rendered/change-records.json`，从零模式不引用该不存在的文件。finalize 会在验证或导出缺失/失败时把 success 降为 partial。部分完成必须具体写明已完成、缺失、失败及恢复检查点。

## 异常处置

| 情况 | 必须动作 |
|---|---|
| 缺方向/关系 | unknown + 问号 + uncertainty；不按布局猜方向 |
| 同名基因/蛋白或别名歧义 | 分角色 ID；不能判定则保留候选并披露，不静默合并 |
| 数据、正文、图示冲突 | 保存各自来源和值；无任务优先级就不擅自选择，至少 partial |
| 字体/图元缺失 | 用 style 的可替换字体栈与简单同类几何后备，记录替换；不转曲或截图 |
| 导出失败 | 保留 SVG 和实际错误；尝试已声明备用后端，失败格式不称成功 |
| 元素过多 | 先扩展行/高度，再按完整分支、环路或区室拆面板；保留交叉边 |
| PDF/数据/SVG/工具缺失 | 记录实际缺失；不臆造科学内容或源保留操作，按影响标 partial/failed |

详见 `references/FAILURE_HANDLING.md`。

## 资源索引与最小示例

- `schema/mechanism.schema.json`：机制 IR 结构。
- `config/`：唯一样式源、双语关系语义表、命名与同义词规则。
- `assets/glyphs/library.svg`：可复用原创简单几何图元，按文件注释以 CC0 提供；`assets/layouts/`：四类布局约束。
- `scripts/`：预检、渲染、保源编辑、导出、独立校验和结果汇总；依赖与安装条件见 `references/DEPENDENCIES.md`。
- `references/METHOD.md`、`DRAWING_RULES.md`、`INNOVATION.md`：方法、科学绘图规范、五项以上能力的边界与可核验证据；`SELF_CHECK.md` 记录交付自查及未测范围。
- `examples/RUN.md`：**明确标注的合成示例**，含输入、调用、接口形状和失败测试；不是正式案例结果，不得复制到正式输出。

## 维护与自查

当前资源契约版本为 1.x。修改 schema/style/脚本时同步更新文档与合成测试；新增关系或实体类别必须同时更新 schema、style、渲染和校验，不能只改图例。维护时运行 `python3 -m py_compile scripts/*.py`、合成端到端导出、缺失 quote/非法 confidence 的失败测试、多面板重复关系测试及同一 IR 重跑结构比较。

交付前逐项确认：来源可回溯；方向与关系正确；基因/蛋白和复合物/家族未混用；跨膜与区室正确；数据列、编码和图例一致；SVG 文本可编辑且 ID 唯一；PNG/PDF 真实可打开；所有限制和修改进入 result.json。结构检查只证明其报告覆盖的项目，不构成科学正确性或基准增益声明。
