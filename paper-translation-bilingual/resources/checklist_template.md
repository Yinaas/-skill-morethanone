# 译后自查清单（每次运行结束前逐项过）

- [ ] preflight.json 已写：页数、文字层覆盖率、扫描页、图/表/公式/引用/文献计数、文件哈希
- [ ] structure.json 段号连续、block_type 覆盖 title..reference 全部类型
- [ ] glossary 锁定：无 locked_zh 为空且 needs_human=false 的条目；无多源一译
- [ ] segments.jsonl 全部段落有掩码；占位符计数合理
- [ ] trans.jsonl 覆盖全部 seg_id；unmask 退出码 0（placeholder_dropped=0）
- [ ] verify 退出码 0；剩余 warning 全部在 review_queue 里
- [ ] coverage.md 每类点数一致；不一致项定位到 seg_id
- [ ] layout_check.json：layout_fidelity 记录；失败项有解释
- [ ] style_report.json：机械格式项 0 或全部已修
- [ ] metrics.json 九项齐全；N/A 项有原因说明
- [ ] 三视图产出；width_selftest 通过才有 bilingual.layout.txt
- [ ] result.json：status 四选一且写原因；output_contract 字段一个不少
- [ ] change_log.json 记录每处修复（seq/change/why）
- [ ] 断网重跑术语查询：第一层可用、报告写「未做外部核验」
- [ ] 中断重跑：segments/trans 只追加，已完成段不重译
