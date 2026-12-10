# 有限修复指令模板（第 6 步用，≤2 轮）

仅在 check_translation.py 报出 blocking / error 后使用。把 qa_report.json 中待修
para_id 的 issue 列表、对应 segment（含 locked_terms 与 protected）和当前译文一起
发给模型：

---

以下段落的译文未通过机械核验。逐条修复，输出修正后的 JSONL 行（字段同翻译阶段）。
只改被核验标出的问题，不重写全段，不改变未报错的译法：

- citation_lost / citation_invented：按原文恢复或删除 [n] 标记；
- figtab_lost：补回图/表/公式编号；
- number_lost：把指定数字与单位原样放回译文对应语义位置；
- term_drift：把译名改成 locked 译名；
- missing_para / duplicate_para / extra_para / order_mismatch：由调用方（Agent）用
  脚本或手工在 bilingual.jsonl 层面增删排序，不消耗模型请求。

每处修改同时向 change_log.json 追加一条
`{"para_id","before","after","reason","round"}`。修复后必须重跑
check_translation.py；两轮后仍有 blocking 则停止修复，status 记 partial。
