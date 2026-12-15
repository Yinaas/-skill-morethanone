# 统一架构与执行契约

## 唯一入口

`academic-ppt-template-evidence/SKILL.md` 是 Agent 的唯一标准入口。原另外两个 Skill 的成熟能力已按 `UPGRADE_AUDIT.md` 审计吸收，不再提供平行运行入口。

## 模块和依赖

| 阶段 | 模块 | 输入 | 输出 | 判断责任 |
|---|---|---|---|---|
| S1 | `ingest.py` | case/task/resources、真实论文与模板 | `paper.json`、`template.json`、输入 manifest | 确定性解析；角色歧义即失败 |
| S2 | `story.py` | paper、研究类型规则、模板 | `mainline.json`、`page_plan.json` | Agent 可审阅/重写；脚本只生成有锚点草稿 |
| S3 | `narrative_audit.py` | mainline、page plan、研究类型规则 | `narrative_audit.json` | 类型覆盖、主线证据、相邻页逻辑和强度检查 |
| S4 | `figures.py` | 原 PDF、page plan、源页图 | `figure_map.json`、原图/panel crop | 脚本裁剪与哈希；Agent 确认图文和 panel 语义 |
| S5 | `build_deck.py` | 模板、page plan、figure map | `deck.pptx`、`build_log.json` | 原生对象和真实 layout/master；禁止任意图片 |
| S6 | `evidence_audit.py`、`numeric_audit.py` | 最终 deck、page plan、paper、figure map | `evidence_map.json`、`evidence_audit.json`、`numeric_audit.json` | 页内摘录、双向映射、实际文本/表格/备注数字与语义元数据 |
| S7 | `script_timing.py` | page plan、总时长、语速 | `slide_time_budget.json` | 六段备注完整性、时间分配和中英文语速估算 |
| S8 | `verify_inheritance.py`、`check_consistency.py`、`editable_audit.py` | 最终 deck、模板、build log | `inheritance_report.json`、`consistency_report.json`、`editable_object_audit.json` | 实际继承链、全册几何、独立对象、备注和局部修改隔离 |
| S9 | `render_export.py` | 最终 deck | `rendered.pdf`、PNG、`render_report.json` | 真实工具、版本、DPI、页数、字体和文件哈希 |
| S10 | `visual_review.py` | 当前 deck/PDF/PNG | `visual_review.json` | Agent 必须实际打开每页；哈希变化即失效 |
| S11 | `versioning.py`、`report.py` | 全阶段文件和 manifest | 不可变版本、`manifest.json`、`result.json`、`CHANGELOG.md` | 完整版本链、diff/restore/verify、fail-closed 状态 |

## 统一 ID 与文件契约

- `S###`：原始材料；`P###`：PDF 物理页；`F###`/`T###`：图表，panel 另用 `panel_id`。
- `C###`：页面 claim/文本主张；`E###`：证据条目；`SL###`：PPT 页面。
- `mainline` 字段通过 `evidence_refs` 引用 E；页面通过 `claim_evidence_ids` 和 bullet `evidence_ids` 引用 E。
- 每条 E 通过 `source_id` 绑定 `sources[]` 中的源文件 SHA-256，并记录 physical_page、printed_page、section、paragraph_id、figure/table/panel、caption、source_excerpt、evidence_type 和 verification_status。
- `evidence_map.json` 同时提供 slide→evidence 与 source→slides，禁止只支持单向回查。

## 数据真实性和状态

主线与 QA 的每个判断标记为 `reported`、`inferred` 或 `unsupported`。`unsupported` 不得作为科学结论展示。数字匹配仅是必要条件；变量、组别、单位、统计量、调整状态、结局层级和效应指标必须另填语义字段。推测、相关和因果措辞不得互相提升。

最终 `success` 要求：Schema、主线、证据、数字、讲稿、可编辑对象、模板继承、导出和视觉审查均通过，manifest 哈希链与当前文件一致。缺少任一必要条件为 `partial`；无可交付 PPTX 为 `failed`。本地测试、公开论文测试、正式固定案例和基础 Agent 对照在报告中分别列示。
