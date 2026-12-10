# 检查码表（verify.py 20 码 + 掩码 1 码，机器可读）

## 内容检查码（11）

| code | 级别 | 判定 |
|---|---|---|
| empty / missing | error | 该段没有译文 / 空译文 |
| number_mismatch | error | 数字集合与原文不一致（丢位或造位） |
| citation_mismatch | error | 引用标记、图表编号丢失或被改 |
| term_missing | error | 术语未用锁定译名 |
| untranslated / mostly_source_language | error | 译文等于原文，或中译文 ASCII 占比 >85% |
| strength_shift | error / warning | 论断强度跨级（升级=error，削弱=warning） |
| negation_maybe_lost | warning | 原文有 not/only/unless，译文没有 不/仅/除非 |
| scope_changed | warning | only/unless/at most 作用域疑似改变 |
| possibly_truncated | warning | 译文短于原文 25% |
| heading_number_lost | warning | 标题丢了 3.2 这类编号 |
| placeholder_dropped | error | 占位符 ⟦Tn⟧ 在译文中消失 |

## 版式检查码（9）

| code | 级别 | 判定 |
|---|---|---|
| block_type_changed | error | 图注被译成正文段落、标题被并入正文 |
| table_shape_changed | error | 列数、合并单元格、对齐方式变了 |
| equation_number_lost | error | 公式编号 (7) 丢失或改位 |
| order_inversion | error | 块顺序错乱 |
| heading_level_changed | warning | 标题层级升/降一级 |
| list_marker_lost | warning | (1)→1. 或标记消失 |
| indent_lost | warning | 首行缩进丢失（在渲染产物上核验） |
| punctuation_mixed | warning | 中文句子里出现半角句号、逗号 |
| unit_space_missing | warning | 10mg 应为 10 mg |

## 论断强度阶梯（strength_shift 的依据）

5 demonstrates/proves/shows → 表明/证明；4 likely/strongly suggests → 很可能/强提示；
3 may/might/could/suggests/indicates → 可能/提示；2 is consistent with/points to →
与……一致/指向；1 is associated with/correlates with → 与……相关。
原文 3 级译成“证明”=error；原文 5 级译成“可能”=warning。

## 修复规则

改 trans.jsonl → 重跑 unmask + verify，不手改最终文件；循环到 error 为 0，
或每条剩余 error 都在 review_queue 写明原因。
