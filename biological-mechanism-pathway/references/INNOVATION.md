# V3 设计增量、证据与边界

以下是与“直接把材料交给通用绘图生成器”的概念基线相比的**设计能力**，不是已测得的质量、效率或基准增益。本提交不声称官方 Harness 已运行、科学正确性已被证明或分数已有提升；相对效果只能在相同真实案例、权限和重复条件下另行验证。

## 1. 两阶段编排与来源绑定 spec

**能力**：`run_case.py prepare/execute` 把预检、证据解析、机制/chart/edit 分支、真实导出、独立校验、科学审查、rubric 和 finalize 串成可恢复流程。Agent 阅读真实材料并写 evidence/spec/science review/rubric review，脚本不调用模型。`workflow-state.json` 持久保存状态，`--resume` 以命令、输入和输出哈希门禁复用。

**可核验证据**：input manifest、实际源字节 SHA-256、逐字 statement、结构化 locator、resolved IR、content map、checkpoints 和 request ledger。文本可精确子串检查；PDF/图像必须保留代理复核。

**边界**：证据字段和哈希不能证明材料本身真实，PDF/图像引文仍可能误读；输入提示注入只作不可信证据，不执行。

## 2. 物种身份、31 类关系与显式不确定性

**能力**：物种感知的 gene/protein/complex/family/isoform 身份登记与可选权威标识符映射不自动合并实体或导入通路关系。31 类关系保留 17 个旧 ID，并区分直接/间接/不确定、因果、否定、条件和 scope。unknown/uncertain 保留问号，recruitment 只有显式 source_to_target 才有箭头，跨膜有三带实际几何检查。九种数据通道落实到真实 SVG，缺失策略可独立读回。

**可核验证据**：ontology/relation_map、entity registry、schema/style、IR source/target/modifier、SVG marker/虚线/标签、实际映射几何与 validate/validate_legend 报告；至少 18 条语义规则见 METHOD。

**边界**：词表不是完整自然语言理解，无法代替句法、共指和实验推断。结构一致性不等于科学正确，冲突和含混必须保留。

## 3. 真实源行 chart 与独立坐标读回

**能力**：bar/line/scatter/dose_response 直接消费 CSV/TSV/XLSX；SD/SEM 等对称误差来自源列，显著性标签来自源证据；默认不聚合，离散组使用颜色+形状。validate_chart 独立重读源文件、重算坐标，content map 绑定成稿元素到源行/单元格。

**可核验证据**：chart.schema、实际表头/单元格、源文件 SHA、SVG data-row/data-cell-*、validation 和 content_map。

**边界**：不计算 p 值、不隐式聚合/补零；坐标读回不证明实验设计、误差定义或统计解释恰当。XLSX 依赖 openpyxl 和缓存值，不执行公式。

## 4. 原字节授权的 SVG 保源编辑

**能力**：在首次修改前由原始 ID 固定原始 UTF-8 授权 spans，以 old guards 限定操作；用完整 byte opcodes、equal 字节、最终重建和非 equal hunk 包含关系证明 spans 外不变，并保留原件、baseline 与 edited 导出。

**可核验证据**：source.original.svg、edit-map、change-records、byte-preservation.json、原件/成稿 SHA、baseline/export-record 和实际预览。

**边界**：set_relation/set_data 仅支持 renderer-compatible SVG；普通 SVG 只能安全执行明确的标签/属性小改。byte locality 不证明新关系科学恰当，复杂原稿失败须原子回退并标 partial。

## 5. 真实多后端导出与可重开产物

**能力**：按 Inkscape → rsvg-convert → CairoSVG → Chrome/Chromium+Poppler 选择实际后端；PNG 至少 300 DPI、可解码且非空，PDF 检查矢量证据、pdfinfo、pdffonts 字体嵌入及 pdftoppm 非空预览。finalize 重开文件、规范化相对路径、json.tool 并读回。

**可核验证据**：export-record 中实际后端/版本/命令/返回码、PNG pHYs 与像素检查、PDF 工具输出、产物 SHA 和 result checks。

**边界**：只声称选中的后端已执行；缺 Pillow/Poppler 等验证能力会 pending/partial。不同后端不承诺字节或视觉完全相同，真实未嵌入字体不得通过。

## 6. 实际 rubric 优先的可审计 review

**能力**：独立科学审查按当前 spec/manifest/operations 哈希精确覆盖实体、关系、定位、映射、chart 组件和编辑操作；结构校验不能复制其 verdict。own16rubric 等实际案例条目优先，generic 16 项仅作无实际 rubric 时 fallback。`verification.items` 每项保留 item/verdict/evidence/observed/pending；实际科学项须显式、逐项、有证据的 review，缺 review 不自动通过。

**可核验证据**：rubric_source、actual_case_rubric、review coverage/errors、每项真实文件/locator/SHA 和 finalize 降级原因。

**边界**：review 是材料约束的代理判断，不是独立实验证明；export 通过不能替代科学 review，pending 必须进入最终状态。

## 7. 类型保持契约、早期 partial 与诚实预算

**能力**：深拷贝实际 output_contract 的全部字段/层级/值类型，不硬编码典型七键；prepare 早写 partial，检查点可恢复。request ledger 把脚本模型请求 0 与 Agent 实际记录分开。

**可核验证据**：前后 result 的自定义字段及类型、产物相对路径、checkpoints、request_ledger、失败/限制列表和原子读回。

**边界**：检查点不会补全科学事实，空 Agent 记录不证明总请求为零；合成集成测试只证明其覆盖的接口行为，不是官方 benchmark。

## 综合验证原则

“能力存在”可由代码、配置和合成接口测试核验；“对真实案例有效”需逐案材料复核；“相对增益”只能来自正式同条件对照。文档自述、单次成功、SVG/PNG 可打开、预先制作图稿或 SELF_CHECK 中的合成计数都不能替代这些证据。
