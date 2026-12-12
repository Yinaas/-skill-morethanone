# -skill-morethanone

本仓库按目录区分存放多个 Agent Skill，每个 Skill 独立自包含。

| 目录 | Skill | 说明 |
|---|---|---|
| `paper-translation-bilingual/` | 文献翻译双语对照 v5 | 英文学术 PDF → 双语段落对照；掩码防改数字/引用、术语决策台账、结构同构渲染三视图、20 检查码、九项度量、四态状态机 |
| `evidence-literature-graph/` | 证据绑定的文献知识图谱 | 双论文实体关系抽取、JATS 短引回溯、跨篇作用域对齐、真实查询、JSON/GraphML/PNG 导出及增量 ID 保留 |

每个目录包含 `SKILL.md` 及其所需的说明、确定性脚本、模板和明确标注的示例；具体结构以各作品的运行契约为准。`evidence-literature-graph` 的公开入口为 `evidence-literature-graph/SKILL.md`，合成验证见 `evidence-literature-graph/VALIDATION.md`。
