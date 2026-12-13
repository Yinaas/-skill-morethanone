# 验证记录与交付自检

以下结果来自随包合成材料的实际运行，不是正式案例成绩、白板结果或评测分数。

## 实际测试

- 单元测试：12 项通过。覆盖 BibTeX、RIS、EndNote 标签/XML、CNKI、CSL JSON、真实 DOCX XML、真实 PDF 文本层、去重、GB/T、APA、三种引用形式、编号重排、DOI 离线降级和元数据冲突。
- 端到端：9 条混合来源原始记录，经自动合并和一次批量语义裁决后为 6 条规范记录；5/5 个论断完成判断；4 个引用点、5 次引用链接、3 条正文引用文献；未解析引用为 0。
- 证据边界：2 个论断被显式标记为证据待核，其中“必然适用于所有工业体系”的引用结论为“不支撑”。1200 个样本映射到来源，作者后续实验设定 550 °C 保持无外部引用。
- 断网：4 条有效 DOI 均为 `unverified`，1 条无效 DOI 为 `invalid_doi`，合并后 1 条无 DOI 记录为 `not_checked`；`verified=0`，所有记录 `network_attempted=false`，所以端到端结果诚实保持 `partial`。
- 幂等：同一阶段输入连续两次 `finalize` 后全部输出逐字节一致；`renumber.py` 对渲染后的 Markdown 再运行，稿件逐字节一致。
- 失败路径：非法 LLM 条目 ID 被拒绝且未进入稿件；损坏 RIS 文件产生 `FILE_UNREADABLE`，其余输入继续处理并保存部分结果。
- 安装路径：从 `/skills/weekly-skill/` 再次运行端到端测试通过，源目录与安装目录一致。
- 提交资源格式：EndNote 标签示例保存为 `examples/library_endnote.txt`，由内容而非扩展名识别；包审计禁止不受平台支持的 `.enw` Skill 资源。

## 复现命令

```bash
PYTHONDONTWRITEBYTECODE=1 python3 /skills/weekly-skill/tests/test_units.py
PYTHONDONTWRITEBYTECODE=1 python3 /skills/weekly-skill/tests/run_selftest.py
PYTHONDONTWRITEBYTECODE=1 python3 /skills/weekly-skill/scripts/self_check.py \
  --skill /skills/weekly-skill
```

## 自检清单

- [x] 用自建最小合成稿件与含重复条目的混合格式文献库端到端跑通六类动作。
- [x] 重跑两次产物逐字节一致，包括编号模块对自身输出的幂等检查。
- [x] 断网模拟下核验模块诚实降级，未出现伪造核验通过。
- [x] `result.json` 字段齐全、状态诚实、原始输出契约字段保留。
- [x] 包审计检查文件数、单文件/总大小、UTF-8、符号链接和缓存，均通过。
- [x] 无正式案例预制答案；合成材料仅位于 `examples/` 与测试代码中。
- [x] `SKILL.md` 宣称的六类能力均有对应脚本和测试入口。
