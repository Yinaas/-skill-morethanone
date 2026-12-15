# V3.0.0 迁移与兼容记录

## 版本边界

V3 在原 `biological-mechanism-pathway` 上升级，保留 V2 的证据账本、来源绑定 IR、保源编辑、真实导出、SHA-256、检查点和实际 rubric 复核。V2 发布点仍为 `v2.0.0`；本文件不声称正式 Benchmark 已执行或分数提升。

## 数据模型

- `scripts/ontology.py` 是实体类型、区室、31 个关系、9 个视觉通道、marker、线型和缺失策略的统一注册表。17 个旧 relation ID 保持有效；新增 14 个关系见 `SKILL.md`。
- 实体新增 `entity_type/canonical_name/original_label/species/database_id/database_source/database_version/identity_confidence` 等字段。`species` 可用 V3 对象 `{scientific_name,common_name,taxon_id}`，V2 名称数组仍可解析。未知身份保持 `unverified`，不自动合并别名、家族、复合体或 isoform。
- 边保留 `relation/source/target`，另可显式记录 `directness/evidence/causal/negated/condition/scope/polarity/feedback` 及 transport `modifier.from/to`。旧 `directness` 与 `evidence` 字段归一到同一证据等级。
- 区室扩展至膜、线粒体、ER、Golgi、内体、溶酶体、分泌泡、细胞壁等注册类型。跨膜校验仍要求两个不同侧区室、一个膜和实际三带相交。
- `data_mappings` 保留 V2 `color`、数值 `stroke` 和旧 missing-value 别名；规范输出使用 `fill/stroke_width` 与 `gray/hatch/omit/error`。`source_ref` 仍为必填来源对象，`evidence_refs` 用于账本链接，二者不可互相替代。

## 执行接口

V2 的 prepare/execute 命令、render/edit/export/validate 参数和输出文件名继续有效。机制渲染和校验新增可选 `--input`，用于源文件哈希、locator 与 CSV/TSV/XLSX 单元格读回；`run_case.py execute` 自动传入。

```bash
python3 "$SKILL_ROOT/scripts/run_case.py" execute \
  --input /input --work /app/work --output /app/output \
  --spec /app/work/mechanism.spec.json \
  --science-review /app/work/science-review.json \
  --rubric-review /app/work/rubric-review.json \
  --status success
```

新增 `--science-review` 与 `--resume`。缺少科学审查时旧 V2 spec 仍可渲染、导出和结构校验，但 `finalize.py` 会降级为 `partial`；这是有意收紧的成功门槛。`--resume` 只复用命令、输入哈希和输出哈希完全一致的检查点，不沿用陈旧审查或篡改输出。

## 科学审查与 rubric

`science-review.json` 按 `schema/science_review.schema.json` 编写，必须绑定 spec 和 input-manifest 的 SHA-256，编辑分支另绑定 operations 哈希。机制 subject 覆盖每个实体、关系、实体定位和数据映射；chart 覆盖图表、encoding、significance、filter 和 aggregation；编辑另覆盖每个 operation。每个 subject 需要真实 evidence_refs、locator_checks、rationale 和 verdict。

`science_review.py` 仅验证审查产物结构、覆盖、引用、独立性和一致性，不自动判断生物结论。`rubric-review.json` 仍逐项对应实际 `own16rubric`；两项审查职责不同，均需保留。

## 渲染、编辑与导出

- 九个通道均在实体/边允许范围内落实到实际 SVG 样式、几何、文本或 marker；`size` 在布局前解析，边标签进行碰撞规避。`validate_legend.py` 独立读回成稿，拒绝只有声明而无图形的映射。
- 缺失值 `gray` 仅对 fill/stroke 使用 `#BDBDBD`；`hatch` 对 fill 使用实际 pattern，对其他通道显示带 `data-channels` 的缺失 `?`；`omit` 删除目标及相关边，`error` 阻断渲染。fill 仅适用于实体。
- SVG 保留 `layer:compartments/entities/edges/annotations/legend`、稳定 ID、live text 和完整 IR metadata。编辑器支持带引号的合法 `>` 属性扫描，`set_data` 必须匹配 `old_value` 和 `old_visual_value`。
- 真实 SVG/300-DPI PNG/矢量 PDF 导出及哈希绑定规则不变；无字体行、未嵌字体、不可提取文本、错误尺寸或陈旧 SVG 哈希均不能通过。

## 测试与结果解释

`tests/test_semantics.py` 覆盖关系注册、复杂句限定、九通道、缺失策略和来源篡改反例；`tests/test_regression.py` 覆盖 V2 样例、新目录三次字节一致性、科学审查门禁、真实导出、恢复篡改和保源编辑。`tests/run_tests.py` 同时检查包限制、UTF-8、JSON 和 Python 编译。

这些测试均为合成软件验证。它们不构成真实生物机制的科学验证，不替代正式三例 Benchmark，也不产生或预测比赛分数。
