# 使用、方法与维护说明

版本：1.0.0。本作品只组织已有科研材料，不生成新的科学数据，不代替论文精读、论文代写或科研绘图素材生产。

## 环境与依赖

运行时第一步必须读取实际 `environment/resources.yaml`，再以 `parse_inputs.py` 的 executable/module 探测为准。不存在工具时不得把“未安装”写成“已安装”，也不得假设网络可用。

| 组件 | 要求与来源 | 用途 | 缺失时 |
|---|---|---|---|
| Python | 3.9+，脚本仅标准库即可启动 | 全部入口、JSON、HTML/Markdown | 无 Python 时由 Agent 按 schema 手工产出并记 runtime_failure |
| python-pptx | 可选，建议 0.6.21+；PyPI 包名 `python-pptx` | 保留 PPTX/POTX 母版、版式并写备注 | 可编辑 HTML/Markdown；status 至少 partial |
| LibreOffice | 可选，`soffice` 或 `libreoffice` | 实际 PPTX→PDF | 有 HTML+Chromium 时降级；否则保留源文件并记录 preview_unavailable |
| Poppler | 可选，`pdfinfo`/`pdftotext`/`pdftoppm` | PDF 分页提取、页数和 PNG | PyMuPDF 可替代部分功能；再缺则明确失败范围 |
| PyMuPDF | 可选，PyPI 包名 `PyMuPDF` | PDF 文本、原图提取、栅格化 | 使用 Poppler；两者都无则不能臆测 PDF |
| fontconfig | 可选，`fc-list` | 字体发现与回退核验 | 不声称字体检查通过 |
| jsonschema | 可选 | 额外 schema 校验 | 内置 lint 已覆盖关键规则，无网络时不安装 |

平台若允许安装且确有缺失，可使用 `python3 -m pip install python-pptx pymupdf`，但这不是默认前提；安装命令、版本和结果须写入 export_chain。900 秒预算内优先使用已提供工具，不为可选依赖耗费网络重试。

## 一次完整调用

1. 将 Skill 安装到评测指定目录；正式评测为 `/skills/weekly-skill`。
2. 读取 `/input/case.json`、`/input/task.md`、真实材料、真实模板和起始 deck（如有）。
3. 运行输入探测与来源提取，立即创建 partial `result.json`。
4. Agent 写 `mainline.json`，按听众模板生成 `page_plan.json`、`evidence_map.json` 和四类问答。
5. 运行证据 lint；对照真实源页完成语义与结论强度复核，将 `semantic_review` 置为实际状态。
6. 构建 PPTX，保留模板母版/版式；写 build report 和 change_records。
7. 实际渲染 PDF/PNG，修复后重渲染；逐页查看 PNG，将 `page_id/status/reviewer/observed` 写入 visual_review.json 并交给 render_check 复核完整性。
8. 更新 result.json，执行上台前清单。只有所有必需输出、语义复核、逐页目检与技术检查实际完成才标 `success`。跨 case 或 case 文件哈希变化时使用全新输出目录，脚本会拒绝复用旧 result。

输出契约中的字段名和嵌套结构以每个 case 的 `output_contract` 为唯一事实依据。本作品的 schema 是通用外壳，不覆盖或改名原字段。运行时二进制产物不计入 Skill 文本资源限额。

## 方法相对基础做法的可复核增量

| 基础 Agent 典型失败模式 | 本 Skill 的可执行对策 | 当次证据 |
|---|---|---|
| 按摘要/Results 搬运 | 听众模板、页数权重、最大余数分配、结论式标题和逐段取舍 | page_plan、change_records |
| 页数与时长脱节 | 1.5–2 分钟/页默认值、硬约束覆盖、逐页秒数与总时长 lint | timing、evidence_report |
| 页面结论没有证据 | 每页至少一个证据项，逐字摘录、页码范围、数字串与图表标签校验 | evidence_map、evidence_report |
| 强话超出证据 | 强/中/弱/推测标签和独立语义复核；材料不足写不能判断 | semantic_review、uncertainty |
| 图表错位或重画数据 | visual→source_locator→实际文件绑定；缺图只占位，原比例插图 | build_report、render_report |
| 备注复制页面 | 备注聚焦导入、解释、过渡、追问；lint 检查完全重复 | PPTX notes、page_plan |
| 被追问时临时编造 | 机制/数据/对照/局限四类问答，正片与备用页双向定位 | qa_preparation、备用页 |
| 模板和字体导出失控 | 母版保留、起始页复用、真实导出、字体/溢出/缺图/页数检查 | build_report、render_report |
| 超时丢失全部成果 | 初始化即写 partial，逐阶段原子更新 | result.json revision |

这些是设计和可执行检查能力，不是预先声称的 benchmark 提升。`capability_evidence.observed_this_run` 只能填写本次真实生成/检查记录，例如“lint 检查 12 页并发现 1 个不支持数字，已修复”；不得写虚构分数或相对百分比。

## 增益验证方法

组织方固定案例、相同输入和相同 Harness 下比较基础 Agent 与 Skill Agent。可复跑观察量包括：证据页覆盖率、不支持数字数、悬空图表数、核心页时间超限、四类问答覆盖、母版保留、PDF/PNG 页数一致、渲染修复次数、partial 原因和人工语义抽查结果。三次重复用于观察稳定性；本提交不携带自评 benchmark 数值。

## 适用范围与限制

适用于有真实论文/补充材料、明确听众与时长、需要模板化可编辑汇报的组会、答辩和评审场景。可处理 PDF/纯文本来源及 PPTX/POTX 模板；其他格式需先由运行时可用工具真实转换。case 显式列出 source_files 时，未引用文件不会自动成为科学来源。模板与起始 deck 同时提供时，脚本先核对页面尺寸、主题 XML 和母版数量；不兼容会明确失败，不静默丢弃模板。

不适用于从原始数据重新分析或制图、代写论文、没有源材料的空泛 PPT、仅凭标题猜测论文内容。自动 lint 不能证明主张与证据的语义等价，渲染脚本也不能发现全部视觉问题；两项都需要查看源页和实际 PNG。低分辨率图片不会被“增强”为虚假高清，缺失内容不会被生成模型补齐。

## 维护与贡献

维护对象为叙事权重、page/evidence schema、五个脚本和三份清单。修改 schema 时必须同步示例与 lint；修改脚本后至少运行合成成功样例和一个失败样例。资源无第三方案例、无隐藏测试、无个人文件、无凭据、无符号链接。问题报告应附工具版本、输入文件类型、结构化报告和脱敏最小复现，不应附口令或 token。
