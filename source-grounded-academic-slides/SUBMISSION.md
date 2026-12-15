# 竞赛提交说明：证据约束下的学术 PPT 生成与局部编辑

## 好任务

科研人员需要把同一篇论文重排为组会、开题、答辩和评审演示。高频返工并非单纯排版问题，而是页面取舍、数字与图注一致性、模板继承、原图区域、局部修改和导出复核彼此耦合：一处压缩可能改变论断言强度，一次局部编辑可能影响母版，一次字体替换可能使已核对页面再次溢出。

本作品选择“证据约束下的整稿生成与页面/对象级局部编辑”作为明确问题。它把页级主张、原文定位、图表来源和版本回退放在同一流水线中，使成稿既能讲，也能由他人逐页核查。该任务具有稳定输入、可观察失败和可自动复核的中间产物，适合形成可复用 Skill。

## 好作品

运行时读取 `/input/case.json`、`task.md`、真实 PDF、模板及可选起始 deck。确定性脚本先完成任务解析、PDF 定位、保底计划和可编辑 PPTX，再由模型集中判断主线、页序和压缩文案。原图只按 PDF 页码与区域裁剪；重绘只接受绑定到原表/原文 JSON 的字面值；缺图显式披露。

交付包括 `deck.pptx`、真实 `deck.pdf`、逐页 PNG、`plan.json`、页级 `evidence_map.json`、本页证据锚定的数字审计、布局与字体报告、哈希绑定的逐页语义/视觉复核、逐页 diff、CHANGELOG 和不可覆盖快照。`result.json` 回填 `output_contract` 全部字段与 `case_id`，无法完成的环节以 `partial/failed` 和 `uncertainty` 表示。

八个明示失败模式分别由以下机制控制：精确页数/页帽和备用页计划校验；数字逐次绑定本页证据；caption 原文与资产哈希匹配；原图/数据绑定重绘/显式缺失三路径；逐页继承链及母版/theme 哈希断言；页面或对象编辑与非目标包部件字节保护；LibreOffice 导出、空白页筛查、静态容量和 PNG 复核；不可覆盖快照、逐页 diff 与最终版本指针。

### 评分点的可核验载体

- 任务完成度：PPTX、PDF、PNG、原生备注、页数检查。
- 结果正确性：数字逐次匹配、图注原文、图表来源绑定。
- 完整性与可核验性：主线计划、证据映射、渲染/运行日志、版本与 diff。
- 使用与创新增益：保底先行、硬约束计划、槽位填充、原图区域安全门、真实页面/对象级编辑。
- 可靠体验：依赖探测、显式异常表、重复运行稳定命名和固定数据流程。
- 生态贡献：独立脚本、JSON 计划规范、三类论文骨架、图表与局部编辑协议、包级自检。

## 好效果

平台固定案例与基础 Agent/加载 Skill Agent 的同输入对照是唯一正式效果依据。本提交不预填或虚构对照结果。建议按下表回填平台实际记录，并链接对应 attempt、原生 trace 和产物哈希。

| 指标 | 基础 Agent | 加载本 Skill | 证据位置 |
|---|---:|---:|---|
| 合规且完成渲染的页数 | {{BASELINE_COMPLIANT_PAGES}} | {{SKILL_COMPLIANT_PAGES}} | {{ATTEMPT_AND_PAGE_LINKS}} |
| 数字/图注未匹配项数 | {{BASELINE_AUDIT_FAILURES}} | {{SKILL_AUDIT_FAILURES}} | {{AUDIT_REPORT_LINKS}} |
| 返工页数 | {{BASELINE_REWORK_PAGES}} | {{SKILL_REWORK_PAGES}} | {{PAGE_DIFF_LINKS}} |
| 导出复查轮次 | {{BASELINE_RENDER_ROUNDS}} | {{SKILL_RENDER_ROUNDS}} | {{RENDER_LOG_LINKS}} |
| 模型请求数与墙钟时间 | {{BASELINE_BUDGET_USE}} | {{SKILL_BUDGET_USE}} | {{NATIVE_TRACE_LINKS}} |
| 三次重复运行内容一致性 | {{BASELINE_REPEATABILITY}} | {{SKILL_REPEATABILITY}} | {{REPEAT_RUN_HASHES}} |

创新证据应比较相同输入下的计划、槽位、图表数据绑定、局部编辑完整性及导出检查，而不是以自述代替运行结果。正式数据产生前，上述占位符不代表零、不代表提升，也不构成基准声明。
