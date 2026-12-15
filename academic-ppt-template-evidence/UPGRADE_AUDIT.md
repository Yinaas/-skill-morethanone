# 三 Skill 深度审计与升级记录

审计基线：仓库提交 `3d70beecf0e900c8515d8243e56be2223613287a`。已逐个读取三个目录全部 73 个文件，包括全部 Python、Schema、规则、模板、示例、验证文档和依赖；没有仅阅读 `SKILL.md`。本文先记录升级前发现，最终结果在对应项和 `VALIDATION.md` 中回填。

## 1. 审计范围与真实证据等级

| 目录 | 文件数 | 已有工程优势 | 本次独立运行证据 |
|---|---:|---|---|
| `evidence-based-academic-presentations` | 24 | 结构化证据 lint、QA/备用页、动态结果契约、真实渲染 | 合成示例全链及定向负例；无正式固定案例 |
| `source-grounded-academic-slides` | 23 | PDF/图表解析、原图/数据定位、局部编辑、导出和快照 | 独立合成全链、局部编辑和对抗负例；无正式固定案例 |
| `academic-ppt-template-evidence` | 26 | 单母版继承、页级证据锚点、公开论文 smoke test、完整流水线 | arXiv:1706.03762 公开示例复现及篡改/POTX/长 token 负例；无正式固定案例 |

“代码存在”“历史 VALIDATION 声明”“本次实际运行”分别记录。公开论文示例不是组织方正式案例，也不构成基础 Agent 对照。

## 2. 功能矩阵

| 功能 | A: evidence-based | B: source-grounded | C: template-evidence | 最终处理 |
|---|---|---|---|---|
| PDF 解析 | 页文本/catalog；空文本回退有边界 | PyMuPDF 块/表格/图像最丰富；caption 有误杀 | 原生文本/OCR 基础可运行 | 以 C 为入口，吸收 B 的结构化定位；统一资源声明和页码 |
| 论文主线提取 | 仅文档 `mainline.json`，无执行闭环 | 抽取式章节计划 | `story.py` 可运行但启发式、可能截断尾部 | 新建 `mainline.json`、14 类研究策略和审计；Agent 判断、脚本验契约 |
| 页面规划 | Schema/QA 完整，权重算法未实现 | 保底+增强计划 | 固定页数故事和布局 | 统一 `page_plan.json`、页面类型、角色和相邻逻辑检查 |
| 图表提取 | 视觉 provenance lint 较强 | 原图/重绘/缺失路径完整但有绕过 | caption crop 可用，矢量是死实现 | 统一安全原图/panel/bbox/hash；默认关闭重绘与整页矢量 |
| 证据绑定 | 摘录/页码/强度/QA；章节和源哈希有缺口 | 逐条 quote，但页定位可伪造 | bullet 级锚点和反向索引较好 | S/P/F/T/C/E/SL ID、双向映射、物理/印刷页分离、独立审计 |
| 模板适配 | theme/master 比较不足 | 原字节恢复与非目标页保护 | 单母版继承链最成熟；POTX/多母版缺失 | 以 C 继承链为基础，扩多母版、POTX 转换和实际 layout 选择 |
| 讲稿备注 | 有备注但 claim 可丢失 | 原生 notes | notes+时间字段 | 六段式备注、时间预算、语速、QA 证据分级 |
| 数字审计 | 数字子串可误判 | 表格/chart 漏审、全局 token 无语义 | 锚点内对账最好，但读 spec 不读最终 deck | 最终 OOXML 全对象审计+变量/组别/统计语义记录 |
| PPT 构建 | 可编辑但有科学限定语丢失 | 可编辑、局部保护、任意图绕过 | 真实 layout/master，缺图路径不完整 | 统一原生对象 shape/media 身份、受控占位、禁止任意图 |
| PDF/PNG 导出 | LO/Poppler、字体修复 | 隔离 profile、哈希记录 | LO/Poppler、边缘修复过宽 | 保留真实导出，移除整页缩放修复，严格版本/字体/页面记录 |
| 视觉检查 | review 未绑当前 deck | 有逐页要求但记录可伪造 | 自动几何为主 | 当前 deck/PDF/PNG 哈希绑定的逐页审查；未测 PowerPoint 不声明 |
| 版本管理 | 过程 revision | 快照有基础但缺完整恢复 | manifest/resume，但可混新旧输入 | 全阶段 manifest、不可变快照、diff/restore/verify 和非目标页保护 |
| 失败恢复 | 结果原子写但 success 可绕过 | 有 checkpoint，状态血缘不足 | start-from 可混输入、覆盖具体错误 | 统一 fail-closed orchestrator，重算输入哈希，保留具体错误和最近检查点 |
| 测试体系 | 无自动测试 | self_check 仅包检查 | 公开论文 smoke test 最成熟 | 保留回归，新增单元/负向/对抗/集成/重复运行测试 |

## 3. 架构冲突与统一决策

1. **入口冲突**：三个 `SKILL.md` 均声明主流程，Agent 无法可靠选择。最终仅保留 `academic-ppt-template-evidence/SKILL.md` 为标准入口；吸收完成后移除另外两个重复 Skill 目录，审计记录保留在本文件。
2. **结构冲突**：`demo_plan`、`plan_schema`、`story slide_spec` 的页面/证据字段不同。统一为 `mainline.json + page_plan.json + evidence_map.json`，以 `SL/C/E/S/P/F/T` ID 连接。
3. **命名冲突**：`evidence-map`/`evidence_map`、render/check/report 名称不同。正式输出固定为任务书要求的下划线文件名，并保留 `deck.pptx`、`rendered.pdf`、`previews/`。
4. **质量冲突**：A 的全文数字匹配、B 的全局 token、C 的锚点匹配不一致。最终采用“锚点原文匹配是必要条件，最终 PPTX 实际对象匹配是交付条件，语义字段是独立人工/Agent 复核对象”。
5. **状态冲突**：`complete/passed/success` 与 WARN 的语义不同。最终 `result.json.status` 仅使用 `success/partial/failed`，所有 success 必须经统一 manifest/hash/schema/视觉门控。

## 4. P0 问题

| 文件与位置 | 实际表现与影响 | 修改方案 | 修改结果 |
|---|---|---|---|
| A `result_emit.py` 成功检查与 patch | 空合同/空来源、自报状态可 success；patch 可绕过 enforce | 废弃独立自报成功，统一最终验证器直接读取产物和报告 | 已解决：运行开始即作废旧结果；`report.py` 独立重算 Schema、hash 和各门控；最终 deck 篡改测试只能得到 partial |
| B `plan_deck.py`/`build_deck.py` 图片路径 | 任意 PNG 无提取报告也可插入 | builder 仅接受本次 figure_map 签发且哈希匹配的图片 | 已解决并加强：builder/evidence audit 重放 PDF→caption→crop→trim；任意红图及伪造 map/hash 的对抗测试被拒绝 |
| B `extract_figures.py` 重绘 | 图内标题/系列/轴单位可无来源，位图绕数字审计 | v2 默认禁用重绘；只允许源图/panel crop，后续另行设计全文本证据重绘 | 已解决：重绘与矢量替换默认禁用；panel 缺精确 ID/归一化 crop/manual 方法即失败；负例通过 |
| B `audit_numbers.py` | PPTX 表格/chart 可见数字漏审 | 遍历 shapes、graphicFrame/table/chart/notes OOXML | 已解决：最终文本、段落、表格、chart cached `<v>`、caption、notes 全审；注入 987654 的 chart 对抗测试被拦截 |
| B `check_layout.py`/`make_result.py` | 替换 deck 后旧渲染/快照仍 success | 统一 manifest 绑定当前所有哈希 | 已解决：plan/mainline/deck/evidence map/PDF/PNG 分别绑定；stale plan、deck、render reuse 和 snapshot tamper 均实测失败关闭 |
| C `reconcile.py`/`evidence.py` | 修改最终 deck 数字仍 32/32、complete；图片只数数量 | 从最终 PPTX shape/run/media 读取实际内容并比对预期和证据 | 已解决：旧脚本已移除；`numeric_audit.py`/`evidence_audit.py` 读取最终对象、media bytes 和来源 crop；数字与媒体替换负例均通过 |

## 5. P1 问题

| 文件与位置 | 实际表现与影响 | 修改方案 | 修改结果 |
|---|---|---|---|
| A `parse_inputs.py` | 显式来源缺失时退回全目录，扩大证据范围 | 显式范围失败即停止；缺失逐项报告 | 已解决：显式缺失 PDF 返回 exit 2；不再回退到未声明材料 |
| A `evidence_lint.py` | 137% 可支持 37%；虚构 section 通过 | 完整数字 token、页/段/section 定位验证 | 已解决：完整 token 边界、引文/locator 区分、页/段/section/excerpt 绑定；137% 对 37% 子串问题有单元回归 |
| A `build_deck.py` | bullets 存在时 claim 限定条件消失 | claim 独立对象并做最终文本完整性检查 | 已解决：claim 独立原生段落，重复截断 bullet 不再生成；最终文本与 plan 对账 |
| B `plan_deck.py` | page=999/伪造 paragraph 可计划 | 页内 quote 和 paragraph/source 哈希绑定 | 已解决：Schema 与 narrative/evidence audit 校验引用、页内 quote、paragraph、source hash；plan 改动使全部下游报告失效 |
| B `snapshot.py` | 快照缺 PDF/PNG/figure，不能真正恢复 | 全交付不可变快照、diff/restore/verify | 已解决：输入/work/output 全量哈希快照；公开与合成 run 均实际 restore，篡改后 verify 失败 |
| C `ingest.py`/模板读取 | 真实 POTX 不能打开 | 声明 Office 转换为 PPTX并记录输入/转换哈希 | 已解决：真实 template.main+xml POTX 经隔离 LibreOffice 转换并解析，测试得到 11 个 layouts |
| C `run_pipeline.py` | resume 混用新旧输入；具体 failed 被覆盖；stop-after 可假成功 | 每阶段核对上游哈希；保留结构化错误；任何 gate FAIL 非零 | 已解决：输入 hash resume、fatal/independent stage 分离、旧结果失效和 stop-after 非零；stale-resume 测试返回 2 |
| C `fit_text.py` | 200 个连续 X 被判 fits | 增加字体/宽度/长 token/中英文/行距容量估计与负例 | 已解决：真实字体测量和强制换行；10,000 字符长 token 产生 overflow-unresolved，构建不应用虚假缩字号结果 |
| C `render_export.py`/`repair_deck.py` | 字体 WARN 汇总丢失；整页所有 shape 被缩放 | 汇总全部字体异常；移除整页修复，仅受控重排/拆页 | 已解决：旧 repair 脚本移除；字体按实际 pdffonts 列汇总；缺字体 WARN、stale reuse exit 3；图片仅按比例 DPI 降尺寸 |
| C `inspect_template.py`/`build_deck.py` | 仅第一母版和第一主题 | 遍历全部 master/layout 并绑定关系链 | 已解决：遍历所有 masters/layouts/themes 并稳定 layout ID；双 master fixture 枚举 2 masters/22 layout references |

## 6. P2 问题

- 三套预算常量、图 ID 规范化、几何函数和完整性检查重复且阈值漂移。统一 `rules/defaults.json` 和 `common.py`，规则哈希进入 manifest。
- A 的叙事权重和最大余数法只在文档；B 的 `plan_schema.json` 未执行；C 多个 defaults 键未接线。最终 Schema 必须被实际调用，未实现能力在 LIMITATIONS 明示。
- A HTML/MD 忽略低清图、B 提取失败进程仍 0、C 有效 DPI 记录偏乐观。统一警告/返回码和有效 DPI 计算。
- C `story.py` 结果选择和方法图选择启发式，可能突出次要结果；最终由 mainline 类型策略、证据权重和 Agent 复核共同约束，不宣称自动科研精读。
- 历史验证文档缺完整 fixture/日志/非确定性排除规则。新增可重复测试报告，区分内容哈希与渲染二进制哈希。

P2 回填：五组 JSON Schema 已在 story/narrative/report 中实际执行；共享阈值和 ID/hash 函数已集中。`tests/run_tests.py` 最终 39/39 通过，重复运行的 mainline/page-plan/source-figure 哈希及九页渲染像素一致，PPTX/PDF 元数据导致的二进制差异单列。未实现的自动表格结构化、科研语义自动判定和 PowerPoint 桌面兼容性已在 `LIMITATIONS.md` 明示，未以代码名称冒充能力。

## 7. 统一架构冻结

标准入口：`academic-ppt-template-evidence/SKILL.md`。

执行链：输入清单与证据范围 → 统一材料解析 → `mainline.json` → `page_plan.json` → figure map → 原生 PPTX → 最终对象/证据/数字/叙事/讲稿/可编辑性审计 → 真实导出 → 哈希绑定视觉复核 → 不可变版本和最终结果。

统一原则：LLM 负责论文类型、贡献、主张、语义和口头表达；解析、ID、哈希、数字词法、OOXML、导出、时间和版本由确定性脚本完成。任何材料缺失、语义未决或工具失败均保留具体 uncertainty，不得以静态文档或旧报告替代真实执行。
