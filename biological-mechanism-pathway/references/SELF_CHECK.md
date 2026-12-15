# V3 合成集成自查记录

## 1. 范围声明

本文记录 V3 当前包的合成软件测试。全部实体、关系、数值、科学审查和 rubric review 都是测试夹具；它们不构成真实生物机制的科学确认、正式三例 Benchmark 完成记录、隐藏案例表现或比赛分数。V2 的历史集成结果保留在工作区 V2 交付证据中，不与本版计数混算。

机器可复核汇总见包外 `bohrium/v3/V3_TEST_REPORT.json`；包内复现入口为：

```bash
python3 tests/run_tests.py --output /app/work/v3-test-report.json
```

真实 PNG/PDF 导出回归需要运行环境提供 Inkscape、rsvg-convert、CairoSVG 或 Chrome/Chromium+Poppler 之一，以及完整导出验证依赖；缺失时必须诚实 pending/partial。

## 2. 当前测试输入、预期与实际结果

| 测试 | 合成输入与预期 | 实际结果与证据 |
|---|---|---|
| 注册表兼容 | 31 个关系包含 17 个旧 ID，九通道集合精确 | 通过；`test_semantics.py::test_registry_and_legacy_relations` |
| 复杂句语义 | direct/indirect、negated、condition、scope 原样保存，不生成额外生物事实 | 通过；语义检查零错误 |
| 九通道与缺失策略 | 映射绑定真实合成 CSV 行；fill/stroke/stroke_width/opacity/size/shape/label/marker/line_style 落入实际 SVG；gray/hatch/omit 可读出；隐藏缺失标记应拒绝 | 通过主校验和独立图例读回；omit 实体未绘制，display:none/空文本反例被拒绝 |
| 多面板拓扑 | 强制小面板拆分；每实体/边恰一次，跨页目标有外部端点 | 通过；多份 panel SVG 与两套读回均通过 |
| 缺失 error、来源行与表头 | 缺失必填数据阻断渲染；非逐字 statement、错误引用行和重复表头均被拒绝 | 均按预期非零/报错；结构化 data_cell 旧样例继续通过 |
| 新目录重复性 | 同一 V2 合成 spec 在三个全新包副本/输出目录生成相同 SVG 字节并通过 V3 校验 | 三次 SHA-256 相同，三次校验通过 |
| 科学审查门禁 | 无科学审查时 partial；完整合成审查与当前 spec/manifest 哈希绑定后才可 success；空/矛盾 locator 不得通过 | 两种状态均符合预期，locator 反例被拒绝；未将审查夹具当作真实科学结论 |
| 哈希恢复 | 未变输入复用阶段；篡改 SVG、rubric review 或 edit operations 后不得保留旧通过记录 | 通过；SVG 触发重渲染，rubric 始终重跑，operations 变化使科学审查哈希失效 |
| chart 完整编排与 Schema | 来源 CSV、显著性标签、科学审查、真实导出和 content map 全部完成；重复 missing-values 由 Schema 拒绝 | 正例通过，content map 的 SVG SHA 与当前 chart.svg 一致；renderer/validator 均拒绝反例 |
| edit 完整编排 | input 内源 SVG、operations 哈希、baseline/edited 导出、byte proof 和审查缺一不可 | 通过；原件备份、byte proof、baseline 和审查报告存在 |
| 防错编辑 | 属性值中的合法 `>` 不破坏扫描；错误 old_visual_value 原子拒绝 | 正例保留字节与属性，反例报 Old visual value mismatch |

测试运行汇总为 **6 个语义测试 + 6 个回归测试，12/12 通过**；统一入口另有 **10/10 包/测试检查通过**。这些数字是测试数量，不是科学评分。

## 3. 真实导出与读回边界

回归中的 mechanism/chart/edit 均调用真实导出器，生成 SVG、300-DPI PNG 和矢量 PDF，并检查 PNG 尺寸/pHYs/解码/非空、PDF 页尺寸/矢量证据、可提取文本、嵌入字体、PDF 预览及当前 SVG 哈希绑定。edit 同时验证 baseline 和授权 spans 外字节保持。

这些结果证明当次合成输入的结构、坐标、来源读回、导出与字节局部性符合断言；不证明材料内容真实、科学审查结论正确、所有查看器外观一致或任意复杂 SVG 都能保真。

## 4. 包结构实测

| 项目 | 实测 |
|---|---|
| 文件数 | 50，达到上限但未超限 |
| 总字节 | 924,346，小于 2,000,000 |
| 单文件 | 无 ≥500,000 字节文件 |
| 符号链接/缓存 | 均为 0 |
| UTF-8 / JSON / Python 编译 | 全部通过 |

## 5. 未覆盖范围

正式 Benchmark 输入及标准答案未提供，因此没有生成正式答案、Benchmark 完成声明或新分数。真实论文语义正确率、数据库在线查询成功率、不同导出器视觉等价、任意复杂原稿完全保真和相对基础 Agent 的增益仍需在相应真实条件下验证。任何后续 success 仍需打开实际 PNG/PDF，核对 output_contract、科学审查和实际 rubric。
