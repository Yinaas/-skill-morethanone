# V3 科研绘图与图面规则

## 1. 总体原则

图是来源约束的语义陈述，不是装饰。每个实体、边、定位、修饰、数据编码和显著性标签必须回到实际材料；不得为对齐、减少交叉或填满画布而颠倒方向、改区室、合并分子、补环路、隐藏未知或补数值。所有可见文字保留为 SVG live text，图层与元素 id 稳定；图例和图面共同消费 `config/style.json`，结构检查不证明科学正确。

## 2. 31 个 canonical relations 的视觉契约

下表列出 17 个旧 ID 的兼容视觉契约；V3 另注册 `deubiquitination/deacetylation/methylation/demethylation/sumoylation/glycosylation/degradation/dissociation/transcriptional_regulation/translation_regulation/complex_formation/secretion/endocytosis/feedback_regulation`，其父子关系、方向、marker、缩写与线型由 `config/relation_map.json` 和统一注册表给出。新增修饰不得合并成 P/Ub/Ac，dissociation 不当作 binding，complex_formation 不虚构成员，分泌/内吞仍需来源支持的方向与区室。

| relation | 中文语义 | 必要图面语义 |
|---|---|---|
| activation | 激活／促进 | 明确方向的箭头；不把表达上调自动当活性激活 |
| inhibition | 抑制／阻遏 | T 形端点；“无影响”不得画成抑制 |
| binding | 物理结合 | 无端点箭头，保存对称性；不以圆点/箭头暗示因果 |
| association | 缔合／非定向关联 | 无向点状关系；不升级为 binding/activation |
| phosphorylation | 磷酸化 | diamond 端点与 P；位点仅有源时写 |
| dephosphorylation | 去磷酸化 | diamond 端点与 deP；不并入 phosphorylation |
| ubiquitination | 泛素化 | diamond 端点与 Ub；不自动补降解或链型 |
| acetylation | 乙酰化 | diamond 端点与 Ac；不自动补位点 |
| modification | 一般修饰 | diamond 端点与 M；亚型仍未知 |
| recruitment | 募集 | 默认无箭头；仅 `modifier.direction=source_to_target` 时有箭头 |
| translocation | 转位 | Transloc 箭头、不同 from/to 和不同位置状态节点 |
| transport | 转运 | Transport 箭头、不同 from/to、被转运实体及不同位置状态节点 |
| expression | 表达产生 | Expr 箭头连接材料明确的来源与产物 |
| flow | 物质／通量流动 | Flow 箭头及独立线宽，不表示激活或区室转运 |
| cleavage | 切割／裂解 | diamond 端点与 Clv；不自动表示降解 |
| unknown | 类型或方向未知 | 虚线和可见 `?`，不画推定方向，不参与拓扑排序 |
| uncertain | 关系尚未确证 | 虚线、`? (uncertain)` 和不确定性，不画确定因果箭头 |

完整自然语言边界见 `config/relation_map.json` 与 `METHOD.md` 的 18 条语义规则。`evidence=direct` 为实线，indirect/uncertain 使用各自虚线；证据线型与 relation 类型独立，不能只用颜色区分。`directness` 是 evidence 的别名，同现必须一致。confidence 不从措辞换算为虚假的小数精度。

## 3. 实体、命名与区室

- 材料用法优先；人类基因斜体大写、蛋白正体，小鼠基因斜体首字母大写形式、蛋白正体。物种或角色不清时不自动转换，同名基因/蛋白使用不同 id。
- 原始标签和别名保留；复合物只列明确成员，家族不伪装成确定复合物，边作用于复合物时不能任意接到一个成员。细胞类型与区室容器分开。
- 区室按材料 order 与语义布局，定位未知放 unknown，不默认胞质。膜关联/膜结合不等于跨膜。
- 跨膜仅在 `membrane_spanning=true` 且来源支持时绘制；`spans` 必须恰好含两个不同已知非膜区室，另有独立 `membrane`。实体实际矩形必须与两个侧带和膜带三者均正面积相交，不能只让中心落在膜线上。
- 分支的每个端点只连接其目标；反馈极性有依据才标注。面板溢出先扩展再按完整语义单元拆分，保留同 id 连接符和全部交叉边。

## 4. 机制数据映射

每条映射明确实体、真实列、encoding、scale、domain、range、units、缺失规则和 source_ref。连续数据使用声明的连续色带，离散类别使用离散色并辅以形状、线型或文字。对数坐标不得静默包含非正值；缺失不等于零或低表达。无实际数据列就不新增表达量、显著性、置信度、热图或节点大小编码。

V3 直接支持 `fill/stroke/stroke_width/opacity/size/shape/label/marker/line_style` 九通道，并兼容 color、数值 stroke 与旧 missing-value 别名。size 在布局前进入节点几何；label 保持 live text；marker/line_style 同步实际边与图例。fill 仅用于实体；gray 仅用于 fill/stroke；hatch 对非 fill 通道显示带 `data-channels` 的缺失 `?`。omit/error 分别省略目标或阻断，不得静默退回默认样式。`validate_legend.py` 从实际 SVG 重算覆盖与视觉值。正文、表格与图示冲突时保留各来源，不静默平均或择一。

## 5. 真实数据 chart

1. 仅使用 bar、line、scatter、dose_response；chart.data_file 是 `/input` 内相对 CSV/TSV/XLSX，数值来自源行而非正文猜测或截图读数。
2. x/y/group/error/filter 列须实际存在；单位未知时显式记录，不把相对量、归一化量和百分比混写。
3. SD/SEM/CI/other 误差是源列的对称半宽；不从重复观测计算 SD/SEM，不推导置信区间。
4. 显著性 label 逐字来自证据；不计算 p 值、不把字母/星号换算为 p 值，也不添加源中没有的比较。
5. 不隐式聚合、平均、插值或补零。只有显式有证据的 sum 可用于无误差列的 bar，并保留所有贡献源行；默认 none。
6. 缺失/非有限值不画成零；被过滤、缺主值或缺误差的行进入记录。bar 的零基线只是坐标几何，不是对缺失数据补零。
7. 离散组同时使用离散色与 marker 形状；group 顺序和类别顺序须精确覆盖实际使用值。
8. content map 必须能从成稿 SVG 元素回到源行和 x/y/error 单元格；独立校验重读源文件并重算坐标，不只信 render record。

## 6. 图例与可访问性

图例列出本图实际使用的实体类别、关系、证据线型、反馈极性、修饰缩写、数据通道、单位、domain/range 和缺失值；chart 图例另列离散色+形状、误差定义和有来源的标注。未使用项无需罗列，unknown/uncertain 出现时必须可读。颜色不是唯一编码，关键文本保持足够对比且不被边或膜遮挡；缺字体时记录回退，不转曲或截图。

## 7. 可编辑源、保源与导出

从零 SVG 保留命名图层、live text、稳定 ID、marker 和可复用 symbol。保源 edit 另须保留原件 SHA、old guards、原始授权 byte spans、byte-opcode proof、`source.original.svg`、修改记录以及 baseline/edited 真导出；无关字节不变不等于新语义正确。

每个成稿 SVG 对应真实 PNG（至少 300 DPI）与矢量 PDF。核验 PNG 尺寸、pHYs、解码和非空，PDF 的 pdfinfo 页尺寸、pdffonts 字体嵌入、矢量证据及 pdftoppm 非空预览。打开实际 PNG/PDF 检查中文、基因斜体、裁切/重叠、节点接触、方向、T 端点、修饰缩写、from/to、问号、跨膜三带、误差和图例；只记录实际执行结果。
