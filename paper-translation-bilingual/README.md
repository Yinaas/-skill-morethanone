# 文献翻译双语对照 Skill v5 — 使用说明

一句话：把英文论文译成「原文一段、中文一段」的双语对照；段号对得上、每段能跳回
原文位置；**数字和引用翻译前换成占位符，模型根本改不了**；术语先定后译、定不下来
留空；交的不只是译文，还有能对账的覆盖率、检查码、度量数字；译文与原文结构同构。

## 依赖与版本

| 依赖 | 版本（自测环境） | 用途 |
|---|---|---|
| Python | ≥3.8（仅标准库） | 全部 13 个脚本 |
| poppler | pdftotext / pdftohtml / pdfinfo / pdftoppm（24.02.0） | 文本结构、字号、页信息、OCR 渲染 |
| 平台工具 | pdf-render-tool / ocr-tool 等（运行时读 resources.yaml） | 扫描件、图片公式 |
| 网络（可选） | 无硬依赖 | 第二层公开术语库（3 s 超时降级） |
| 凭据（可选） | 仅环境变量 CNKI_USER / CNKI_PASSWORD | 第三层授权库；未配置静默跳过 |

## 快速开始（整篇）

```bash
S=scripts; W=/app/work
python3 $S/preflight.py paper.pdf --out $W/preflight.json            # 0 体检
python3 $S/parse.py paper.pdf --out $W --cache-dir $W/cache          # 1 解析+版式
python3 $S/build_glossary.py extract $W/structure.json --out $W/glossary.json
python3 $S/term_lookup.py --glossary $W/glossary.json --out $W/lookup_report.json \
    --seed resources/seed_glossary.json [--online]                   # 2 术语三级查询
#   …模型填 candidates/decision 后…
python3 $S/build_glossary.py lock $W/glossary.json
python3 $S/mask.py mask --structure $W/structure.json --out $W/segments.jsonl   # 3 掩码
#   …模型按批翻译 masked_text（指令见 resources/translation_prompt.md）…
python3 $S/mask.py unmask --segments $W/segments.jsonl --trans $W/trans_masked.jsonl \
    --out $W/trans.jsonl                                             # 3 回填
python3 $S/verify.py --structure $W/structure.json --glossary $W/glossary.json \
    --trans $W/trans.jsonl --out $W/qa_report.json --coverage $W/coverage.md \
    --review-queue $W/review_queue.json                              # 5 核验
python3 $S/stylecheck.py --trans $W/trans.jsonl --out $W/style_report.json --fixed $W/trans.jsonl
python3 $S/render.py --structure $W/structure.json --glossary $W/glossary.json \
    --trans $W/trans.jsonl --out-dir $W                              # 6 三视图
python3 $S/layout_check.py --structure $W/structure.json --trans $W/trans.jsonl \
    --out $W/layout_check.json                                       # 9 版式指纹
python3 $S/metrics.py --structure $W/structure.json --trans $W/trans.jsonl \
    --glossary $W/glossary.json --layout $W/layout_check.json \
    --style $W/style_report.json --stats-json $W/stats.json --out $W/metrics.json
python3 $S/assemble_result.py --case /input/case.json --workdir $W --out /app/output/result.json
```

## 三种用法

```bash
# 整篇（默认）         见上
# 划段 --mode span
python3 $S/select_scope.py --structure $W/structure.json --glossary $W/glossary.json \
    --out $W/scope.json --span "p3:s2"        # 或 "2.1:s1-s3" / "S0012" / --text "The yield was"
# 只解释 --mode inspect
python3 $S/explain_marker.py --structure $W/structure.json --symbol "±" --out $W/evidence.json
```

## 度量口径（metrics.py，同一把尺子，对基线直译同样可算）

- 术语一致率 = 1 − 违规次数 ÷ 术语出现总次数（无锁定术语表 → N/A 并注明）
- 段落完整率 = 已译段数 ÷ 应译段数
- 数字保真率 = 1 − 不匹配数字项 ÷ 数字总项
- 引用完整率 = 1 − 丢失或改动数 ÷ 引用总数
- 标记保有率 = 保留标记数 ÷ 原标记总数（† ‡ ± (A)(B)）
- 版式保真率 = 通过版式检查项 ÷ 版式检查总项（layout_check.py）
- 格式规范率 = 1 − 格式违规数 ÷ 可检查字符组总数（stylecheck.py）
- 平均长度比 = 译文字符数 ÷ 原文字符数（发现漏译与啰嗦）
- 模型请求数 / 耗时秒 = 由 --stats-json 提供；请求结构 ≈ 1（术语）+⌈N段/8⌉（翻译）+≤2（修复）

## 关键约定

- 段号 S0001 起；锚点 p{page}·{seg_id}·{section}；译文与源段 1:1。
- 占位符 ⟦Tn⟧：数字/引用/图表/公式编号/上下标；丢失即 error，重译不手改。
- 术语决策台账（glossary_template.json）：candidates+decision 可见选择过程；
  多源一译冲突；定不下留空 + needs_human。
- 未译标注：乱码段写【源文乱码…】+ uncertainty；原文未定义标记答「需人工确认」。

## 适用条件与限制

带文字层的英文学术 PDF（单/双栏）；扫描件走平台 OCR；换学科只重抽术语表。
限制：极端多栏/文本框可能块序错乱（order_inversion 暴露）；参考文献在部分版式
过细切分；断字不自动还原；数字核对为字面匹配（刻意禁止改写）；图片表格/公式
不猜写；第三层凭据需用户自行配置。

## 目录

```
SKILL.md          Skill 本体（合法 YAML 头 + 第 0-13 步 + 自包含附录）
scripts/          preflight / parse / build_glossary / term_lookup / mask /
                  verify / stylecheck / layout_check / render / metrics /
                  assemble_result / select_scope / explain_marker
resources/        检查码表、强度阶梯、术语表模板、标记四列表、分段规则、
                  翻译指令、自查清单、三视图模板、种子词表
examples/         端到端示例（三种用法 + 掩码/版式负测 + 离线降级 + 续跑）
```
