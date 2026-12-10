# 端到端示例（示例，非正式案例结果）

本目录为**最小调用示例**，用于说明接口与完整流程，不冒充平台正式案例成绩。
翻译步骤由编制者扮演模型角色完成（相当于正式运行中的模型调用），未使用任何
预写答案；脚本运行数据均为真实输出。

## 材料与复现

- 样例 A：arXiv:2305.10601v2《Tree of Thoughts》前 2 页（pdfseparate+pdfunite
  截取，未改内容）。
- 样例 B：arXiv:2009.11462v2《RealToxicityPrompts》（25 页 ACL 双栏），用于
  preflight/± 解释示例。
- 复现命令链见根 README.md「快速开始」。提示：本目录 `.txt` 后缀文件内容
  为 JSONL（提交包扩展名白名单不含 .jsonl）。

## 用法一 整篇（49 段，样例 A）

- preflight（example_preflight.json，含样例 B 双栏 25 页体检）：样例 A 2 页覆盖率 [1.0,1.0]，无扫描页，
  图 1 / 引用标记 8 / 双栏判定见 parse 输出。
- structure（example_structure.json）：段号 S0001 起，两套属性齐全；
  实测暴露图 1 内嵌文字乱码 28 段（extraction_warning）与 pdftohtml 丢字问题。
- 术语台账（example_glossary.json）：13 条，锁定零冲突；决策与依据可见。
- 掩码（example_segments.txt / example_trans_masked.txt）：⟦Tn⟧ 占位符对照表。
- 回填（example_trans.txt）：placeholder_dropped=0。
- verify（example_qa_report.json / example_coverage.md）：0 error / 0 warning，
  覆盖率 49/49 逐类 pass；review_queue 收录否定限定/截断类待人工项。
- stylecheck（style_report 0 违规，格式规范率 1.0，已并入 example_metrics.json 的统计说明）。
- 三视图（example_bilingual.md / .html / _layout.txt）：宽度自测通过，等宽
  视图输出；html 自包含、无外链（内容中 GitHub URL 为译文本体）。
- layout_check（example_layout_check.json）：12/12 通过，**layout_fidelity=1.0**。
- metrics（example_metrics.json）：九项指标；example_metrics_baseline.json
  展示同一尺子对「无术语表直译」的输出（术语一致率/版式保真率如实 N/A）。
- result（example_result.json）：status=success，contract 字段全部解析。

## 用法二 划段（--mode span）

- `--span "2:s1"` → S0049（第 2 节首段）；`--text "The literature on human cognition"` → S0014（两者在 example_scope.json），
  带 6 条命中锁定术语；全局表不被改动。

## 用法三 只解释（--mode inspect）

- `±`（example_explain_pm.json）：定位到 S0096 第 4 页左栏「11.7 ± 4.2
  tokens」，**原文无 SD/SEM 定义 → 按规则答「需人工确认」**，不猜。

## 负向验证（标注为测试）

- example_negative_tests.json：注入删 ⟦T22⟧ → unmask 退出码 2（placeholder_dropped）；
  图题改陈述句 → block_type_changed；删 [21, 22] → citation_mismatch（退出码 2）。

## 真实修复记录（change_log）

- seq1 S0014 占位符编号误用 → mask.py 拦截 → 重译清零；
- seq2 S0014 suggests(3级) 误译「表明」→ verify strength_shift(error) 拦截
  → 改译「提示」。

## 断网与续跑

- term_lookup 离线：13 条全部走第一层，0 查询，逐条「未做外部核验」
  （example_lookup_offline.json）；在线探针（前版已验证）可访问术语在线。
- mask --resume：已存在的 49 段不重掩码（0 new segments）。
- 同一输入两次 parse 输出 md5 一致；缓存命中返回 cache hit。
