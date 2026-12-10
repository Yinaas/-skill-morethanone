# 分段与版式规则（parse.py 实现的确定性约定）

## 段号

`seg_id` 形如 `S0012`，按文档阅读序全局递增，之后不变；译文与源段 1:1。
锚点三元组：`p{page}·{seg_id}·{section}`（如 p3·S0012·§2.1）。

## 两套属性

- 内容：seg_id / page / bbox / block_type / section / text / continued_from
- 版式（解析时一次抽全）：level / indent_chars / align / line_count / col /
  font_size_rank / list_marker / table_shape

## 文本与字号的双通道

- 文字与结构取自 pdftotext -tsv（词级，完整；实测 pdftohtml -xml 在部分内嵌
  字体上丢字，仅用于按坐标匹配字号，匹配不到的词继承所在行众数字号）。
- 字号聚类定层级：全文按字数加权取众数为 body_rank（正文）；最大为 rank 1。
- block_type：title / author / affiliation / heading / abstract / body /
  figure_caption / table_caption / table_header / equation / reference /
  footnote / page_number。作者与单位按不翻译清单处理，不当正文翻译。

## 双栏

词坐标在 [0.42W, 0.58W] 搜中缝（穿越词 <3%、两侧各 ≥20%）；双栏页按
「通栏页眉 → 左栏 → 右栏」排序，段内记录 col（0 通栏/1 左/2 右）。

## 噪声剔除

页码、页眉页脚、arXiv 页边印章、版权行不进正文。

## 跨页/跨栏接续（满足任一即合并）

上段末无句末标点，或停在 and/or/that/逗号/破折号；括号或引号未闭合；
下段首行小写、无缩进（indent_chars ≤ 1）。合并记 continued_from，不重不漏。

## 题注保护

图/表题注块若吞下后续正文（双栏交错特征），在「句末 + 小写开头」处切开，
题注与正文各归各位。

## 乱码识别

非 ASCII 占比 >35%，或凯撒移位式全大写（≥10 个字母、小写 <15%、最长词 ≥8）
→ extraction_warning=unreadable_glyph_text，不翻译，建议 OCR/人工。

## 缓存

structure_{file_hash}.json；同文件重跑直接命中，900 秒预算不浪费在解析上。
