---
name: paper-translation-bilingual
description: 文献翻译技能。把英文科研论文译成中文，输出双语段落对照，术语统一可查，支持整篇翻译、按句按段局部翻译、标记与格式解释、译后自动核验。触发词：文献翻译、论文翻译、双语对照、术语一致、划句翻译、段落翻译、标记解释、版式对照、paper translation、bilingual alignment、span translation、layout-faithful translation。
---

# 双语段落对照翻译 v5（掩码防改 + 术语台账 + 结构同构渲染 + 机械核验）

## 第 0 步 输入体检（先报告，再动手）

按顺序读 `/input/case.json`（**抄下 output_contract 每个字段名**，result.json 一个不能少）、
`task.md`、`environment/resources.yaml`、真实文件。**禁止按文件名/学科标签猜内容。**

`python3 $S/preflight.py <file> --out /app/work/preflight.json`

输出：格式路由（PDF→原生文字层或 OCR；DOCX→python-docx 样式；LaTeX→源码 \section；
HTML→DOM；纯文本→layout_available:false）、页数、逐页文字层覆盖率、扫描页、页宽页高、
图/表/公式/引用标记/参考文献计数、字号序列、文件哈希。扫描页→pdf-render-tool +
ocr-tool，写明工具/页码/置信度；公式为图片→标「公式为图片，未转录」，保留原图位置。

## 第 1 步 解析与分段（确定性）

`python3 $S/parse.py <pdf> --out /app/work --cache-dir /app/work/cache`

- 文字与结构取自 pdftotext -tsv（完整）；字号经 pdftohtml 坐标匹配（该通道会丢字，
  只用于字号）。字号聚类定层级（众数=正文 body_rank，最大=标题）。
- 每段两套属性（内容 + 版式：level/indent_chars/align/line_count/col/
  font_size_rank/list_marker/table_shape），**一次抽全**。
- block_type：title/author/affiliation/heading/abstract/keywords/body/
  figure_caption/table_caption/table_header/equation/reference/footnote/
  page_number。作者、单位、邮箱、首页版权是标识符，不译。
- 双栏：词坐标搜中缝，按「通栏页眉→左栏→右栏」重排；跨页/跨栏接续四条件合并。
- 题注与正文混排处按「句末+小写开头」切开；arXiv 印章/页码/版权剔除；
  字形乱码（非 ASCII>35% 或凯撒式全大写）打 extraction_warning。
- 按文件哈希缓存，重跑零成本。

## 第 2 步 术语台账（先定后译）

`build_glossary.py extract`（按 频次×n-gram 长度×章节分布 打分取 Top）→ 模型填
`candidates[{zh,basis,score}] + decision` → `term_lookup.py` 三级查询补依据 →
`build_glossary.py lock`。

- 字段：term_id/source/category/locked_zh/first_at/alias/candidates/decision/
  confidence/needs_human/locked。
- 冲突规则：一源多译拒绝（回填唯一 locked_zh）；**多源一译拒绝**（两词共用同一
  译名=混淆概念）；定不下来 → locked_zh 留空 + needs_human=true，列「未译术语」。
  空着比编一个强。
- 三级查询：第一层 原文语境+内置种子词表+用户词表（永远可用）；第二层 术语在线、
  WIPO Pearl 等公开库（有网才用，单次 3 s 超时、≤30 次，超时降级写「未做外部核验」）；
  第三层 知网等授权库（凭据只从环境变量读，未配置静默跳过，不假装查过）。

## 第 3 步 掩码（最关键，模型改不了数字）

`python3 $S/mask.py mask --structure structure.json --out segments.jsonl`

数字/百分比/区间/单位量、引用标记、图表编号、公式编号、上下标、k_B 类变量全部替换为
⟦T1⟧…⟦Tn⟧ 占位符，附对照表。模型只见占位符；`mask.py unmask` 回填时逐段核对：
**任一 ⟦Tn⟧ 缺失即 placeholder_dropped（error），重译该段，禁止手改最终文件。**

## 第 4 步 批量翻译（模型调用）

每批 8 段，只带本批术语 + 版式意图（layout_hint 随段下发：题注体/标题体/列表
(1) 保留/公式只译符号说明/摘要一段）。段号、章节号、列表标记原样；公式 LaTeX 保留；
表格只译表头与题注；参考文献默认不译；语言混杂只译源语言、其余标 copied。
强度阶梯：5 demonstrates→表明/证明；4 likely→很可能；3 may/suggests→可能/提示；
2 consistent with→与……一致；1 associated with→与……相关；升级=error。
高风险段（统计结论/否定/限定/剂量/情态/引用密集）单独发，可给双候选，差异大进
review_queue。segments/trans 只追加；中断从未译段续跑。

## 第 5 步 机械核验（脚本）

`verify.py`：20 检查码（内容 11 + 版式 9，见 resources/qa_checklist.md），每条
{code,severity,seg_id,detail}；同时产出 coverage.md（每类点数，缺项定位 seg_id）
与 review_queue.json。修复循环 ≤2 轮：改 trans.jsonl → 重跑 unmask+verify；
修到 error=0，或每条剩余 error 在 review_queue 写明原因。

## 第 6 步 结构同构渲染

`render.py` 三视图同一份数据：**A bilingual.md**（块式对照，永不错位）；
**B bilingual.layout.txt**（等宽版式镜像：全角=2/ASCII=1 显示宽度、居中按
显示宽度对半留白、正文缩进 2 全角、表格画框，行尾 L142 S0012 锚点）——仅
width_selftest 通过才输出；**C bilingual.html**（自包含无外链，左右同列，
锚点 p{page}·{seg_id}·{section}，若 /app/output/pages/ 有渲染图则可跳页）。
渲染规则：heading 保层级与编号；abstract 加粗标题接排；图/表题注编号在粗体内；
equation 独立成行保 (n)；reference 逐条编号；footnote 页末标注。

## 第 7-9 步 stylecheck / coverage / layout_check

`stylecheck.py` 机械格式体检（标点、数字单位空格、范围号、引用还原，发现即修并
记 style_report.json）；`verify --coverage` 对账；`layout_check.py` 版式指纹
→ layout_check.json（block_count/type_sequence/heading_levels/list_markers/
indent_match/equation_numbers/order_inversions），**layout_fidelity = 通过项/总项**。

## 第 10 步 度量（同一把尺子）

`metrics.py` 九项：术语一致率、段落完整率、数字保真率、引用完整率、标记保有率、
版式保真率、格式规范率、平均长度比、模型请求数/耗时秒。**同一脚本可给「直接翻译」
基线打分**——平台对照两边同尺，增益才是事实。口径见 README。

## 第 11 步 结果与状态机

`assemble_result.py`：status 四选一并写原因（success/partial/cannot_determine/
refused）；result.json = case_id + output_contract 全部字段 + status/status_reason/
sources/coverage/metrics/layout/review_queue/uncertainty/change_log/artifacts。

## 第 12 步 三种用法

- **整篇 --mode full**：完整流程（默认）。
- **划段 --mode span**：`--span "p3:s2"`（页 3 第 2 段）/ `"2.1:s1-s3"` /
  `"S0012"` / `--text "The yield was"`（模糊命中，失效退回 bbox 交叉）；带前后
  各一段上下文与全局术语；符号取当前位置之前最近的定义；版式意图照搬（划到
  图题就译成图题体）；局部新术语默认不进全局表（--promote T018 手动提升）；
  结果合并回原稿同位置，不产生第二套段号。
- **只解释 --mode inspect**：`explain_marker.py --symbol "±"` 收集出现+定义语境，
  只给位置与依据，不输出译文；原文未定义答「原文未定义，需人工确认」。
  `--indexes` 另出符号/缩写/不翻译三索引；resources/marker_table.md 是四列处理表。

## 第 13 步 预算与停止

64 次请求 / 900 s / 16384 tokens 每次；3 案例 × 3 重复。机械活全脚本；批量 8 段；
外部查询 3 s 超时降级；**800 s 或第 58 次请求时停止新增翻译，立即写 partial +
result.json**；渲染纯本地不耗请求；每次写盘增量。

## 异常处理与人工接管点

| 异常 | 处置 |
|---|---|
| 扫描页/文字层缺失 | pdf-render-tool+ocr-tool，preflight/报告写工具、页码、置信度；仍失败 status=partial/cannot_determine |
| 公式/表格为图片 | 题注照译，本体标「公式为图片，未转录」，保留原图位置 |
| 字形乱码 | extraction_warning，不翻译；28 段实测见 examples |
| 外部查询超时/无凭据 | 降级第一层，报告写「未做外部核验」 |
| 术语定不下来 | locked_zh 留空 + needs_human=true → 未译术语 |
| 占位符丢失 | placeholder_dropped=error，重译该段 |
| QA 两轮未清 | 保留原文标「未解决」，status=partial |
| 文件错/加密无密码 | status=refused，写原因 |

## 依赖与限制

poppler（pdftotext/pdftohtml/pdfinfo/pdftoppm）、Python ≥3.8 仅标准库；OCR/浏览器
用平台工具。限制：极端多栏/文本框版式可能块序错乱（order_inversion 检查暴露）；
参考文献列表在部分版式下过细切分（计数偏大，不影响不译策略）；断字（deploy- ment）
不自动还原以免误伤真连字符；表格线框还原依赖 text-cell 提取，图片表格不猜。

## 自包含附录（只加载本文件也能跑）

- **20 检查码**：empty/missing、number_mismatch、citation_mismatch、term_missing、
  mostly_source_language、strength_shift（升级 error/削弱 warning）、
  negation_maybe_lost、scope_changed、possibly_truncated、heading_number_lost、
  placeholder_dropped ｜ block_type_changed、table_shape_changed、
  equation_number_lost、order_inversion、heading_level_changed、list_marker_lost、
  indent_lost（渲染产物上核验）、punctuation_mixed、unit_space_missing。
- **术语表模板**：见 resources/glossary_template.json（决策台账格式）。
- **段号规则**：S0001 全局递增；锚点 p{page}·{seg_id}·{section}。
- **渲染规则表**：resources/bilingual_template.md 与 layout_template.txt。
- **result.json 模板**：case_id + output_contract 字段 + status/status_reason/
  sources/coverage/metrics/layout/review_queue/uncertainty/change_log/artifacts。
