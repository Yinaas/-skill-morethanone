---
name: intro-related-work-writer
description: 基于真实论文与引用材料撰写、改写或核验引言和相关工作，适用于“写引言”“整理相关工作”“补引用”“核对贡献”等中英双语指令；不用于无来源的自由综述或脱离材料的完整论文代写。
---

# 引言与相关工作写作：证据约束双循环

## 目标与新增能力

把实际案例材料转换为可编辑、可回溯的引言与相关工作，覆盖研究背景、分组比较、研究空白、贡献和引用。流程有两个相互分离的循环：写作循环负责形成四部分，独立核验循环以敌对审稿视角寻找事实、引用、结构和范围错误。

必须交付而不仅是口头说明的能力：

1. **论断级引用绑定**：正文 `CL-*` → `result.json.sources` → factsheet `F-*`/`R-*` → 原文位置。
2. **分组与空白痕迹**：保留分组依据、组内文献、比较轴和 `R-* → G-* → F-* → C-*` 推导链。
3. **贡献—证据对齐**：每条贡献可回查方法段落、图表、实验数字和适用范围。
4. **独立双循环**：写作者与核验者使用不同提示词和角色；每轮修订留下记录。

这些机制用于让对照评审从产物直接识别增益来源，不代表已经取得任何基准分数。通用对话模型可以自由生成相关文本，文献管理工具可以排列条目；本 Skill 的边界是约束科学论断不得超出实际材料，并把核验关系作为机器可检查的运行产物。

## 触发、适用范围与非触发

### 适用指令

- “根据这些论文写引言/研究背景”“整理相关工作并按方法比较”；
- “从已有工作推导研究空白”“把贡献与实验对齐”；
- “补引用/统一引用格式”“核对这些转述、数字或贡献”；
- 上述任务的改写、校对、结构化抽取及中英双语版本。

适用于材料足以支撑任务的各学科，支持中文、英文及双语；支持 GB/T 7714、APA 7 和 IEEE，优先服从任务指定格式。改写任务保留原稿中经材料核实的事实与不利结果，不为改善文风删除限定条件。

### 非触发与边界

- 无材料、只要求凭常识写领域综述时，不假装完成来源可核验的写作；先请求材料或明确降级。
- 单纯文献检索、无引言/相关工作/引用/贡献写作目标时，使用相应检索流程而非本 Skill。
- 不保证补全材料外文献，不编造元数据，不代替实验或系统综述检索，不把自动结构审计等同于科学事实正确。

## 输入、输出与资源

运行时读取 `/input/case.json`、`/input/task.md` 及平台实际挂载的材料。不得根据文件名、领域标签或本 Skill 的示例猜测论文内容。PDF 必须实际解析；有文本层时用 `scripts/extract_pdf.py` 或 `pdftotext`/PyMuPDF，无文本层时使用平台 OCR 并对关键数字渲染复核。抽取脚本返回 `empty_pages` 或 `low_text_pages_under_20_characters` 时，必须逐页 OCR/渲染复核，或根据实际页面内容说明无需文字的理由；未解决的页面覆盖问题进入 `uncertainty`，不得把全文存在部分文本当作所有页面均已读取。

工作文件写入 `/app/work`，最终可编辑文件和 `result.json` 写入 `/app/output`。资源入口为 `environment/resources.yaml`；下列相对路径均相对于本 SKILL.md 所在目录：

- 写作规则：`rules/background.md`、`grouping.md`、`gap.md`、`contribution.md`、`evidence.md`；
- 模板：`templates/factsheet.md`、`evidence_card.md`、`evidence_cards.md`、`grouping_rationale.md`、`gap_chains.md`、`alignment_table.md`、`review_report.md`、`reviewer_prompt.md`、`manuscript.md`、`result.json`；
- 核验与异常：`checklists/verification.md`、`quality_gates.md`、`failure_modes.md`；
- 承接与格式：`phrases/transitions_zh.md`、`transitions_en.md`，`formats/gbt7714.md`、`apa.md`、`ieee.md`；
- 示例：`examples/minimal_example.md`，仅为接口示意，不是正式案例结果。

脚本版本为 `1.0.0`，只需要 Python 3.8+ 标准库，不联网、不安装 Python 包。`pdftotext` 使用运行镜像已提供版本，首次调用时记录 `pdftotext -v` 的真实输出；不可用时按异常表降级。不得声称未实际安装的软件可用。Markdown 稿件通常无需预览；若任务要求预览，或产生 Office、幻灯片、图表等可编辑二进制产物，必须用实际渲染工具生成 PDF/PNG，并在 `artifacts.preview` 填真实路径。

## 启动、最小产物与断点恢复

平台安装目录为 `/skills/weekly-skill`；本地或其他安装位置先修改 `SKILL_ROOT`，并确认入口存在：

```bash
export SKILL_ROOT=/skills/weekly-skill
test -f "$SKILL_ROOT/SKILL.md"
python3 "$SKILL_ROOT/scripts/scaffold.py" --case /input/case.json --app-root /app
```

该命令在 `/app/work` 和 `/app/output` 创建不覆盖既有文件的骨架、`result.json` 草稿和 `run_state.json`。初始化后立即开始填充 factsheet，不等全部写作结束才落盘。`/app/work` 是工作版本，阶段完成或每次实质修订后同步到 `/app/output`；采用临时文件后替换的方式，避免中断留下半个 JSON。

恢复运行时先核对 result 与 run_state 中 `case_id` 的值及类型，读取现有 factsheet、稿件和核验报告，从最后一个证据完整的阶段继续。不得用模板覆盖已有较新版本。`run_state.json` 包含绝对截止时间、当前阶段和已完成阶段；每阶段更新已用秒数，调用 PDF 工具前以剩余秒数限制其超时。`result.json` 从运行开始即存在，最终再补全；即使被中断，也应留下 `status=partial` 的可编辑产物。若 case 损坏或缺少字符串型 `case_id`，初始化脚本会保留骨架并写出 `case_id=null`、`status=failed` 和真实错误；已有 result/run_state 会先备份到 work，再更新为失败状态，恢复有效输入后只能以 partial 继续并重新核验。这是无法原样读取标识时唯一的契约例外。

## 六阶段流水线

请求预算是上限而非必须耗尽的指标。每阶段结束更新 `run_state.json` 的实际用量、已完成阶段和降级状态。

| 阶段 | 输入 | 必须落盘的输出 | 请求上限 | 失败降级 |
|---|---|---|---:|---|
| 1 材料解析与事实清单 | case、task、真实材料 | factsheet、材料解析状态、四部分骨架、result 草稿 | 8 | 无文本层则 OCR；仍不可读则保留骨架，记 errors/uncertainty 并 partial |
| 2 研究背景 | factsheet、背景规则、证据卡 | 背景段、CL 映射、work 中背景检查 | 5（写作 4 + 证据 1） | 缺技术约束则缩小背景并披露，不用空泛重要性填充 |
| 3 相关工作分组比较 | R 条目、证据卡、分组规则 | 相关工作、`grouping_rationale.md`、更新的 CL/R 映射 | 13（写作 8 + 证据 5） | 文献不足时按可得路线保守分组；无法比较则标缺口，不逐篇编造 |
| 4 研究空白推导 | 组级局限、F/R 条目 | 空白段、`gap_chains.md`、G→C 预映射 | 6（写作 4 + 证据 2） | 证据不足则标作者判断或删除；影响核心任务则 partial |
| 5 贡献与证据对齐 | F 条目、图表实验、空白链 | 贡献段、贡献对齐表、参考文献、完整 sources | 6（写作 4 + 证据 2） | 缺基线/消融/统计时降低措辞；不得虚构证据填表 |
| 6 独立核验与修订 | 原稿、原素材、全部证据表、核验清单 | review_report、修订稿、change_records、最终 result | 20（核验 12 + 修订 8） | 预算不足按降级策略；保留失败项，不伪报通过 |
| 缓冲 | 运行状态 | 重试、渲染、最终同步 | 6 | 不用于扩大材料范围或新增未核验内容 |

### 阶段 1：建立唯一事实来源

1. 提取体裁、受众、语言、篇幅、引用格式、指定动作和特殊约束；`case_id` 原样复制。
2. 遍历材料并记录每个文件的实际解析方法、页数和失败状态。文本抽取保留页标，表格记录页码与表号，不能只读摘要便声称读完整篇。
3. 按 `templates/factsheet.md` 建 `F-01, F-02, …` 和 `R-01, R-02, …`。每条事实必须有来源定位；无法定位的一律不进入 factsheet。
4. 参考文献逐字段保存原始元数据及其结论、条件和局限。需要单篇比较时填写证据卡。冲突与缺口单列，不能静默消解。
5. 立即同步 factsheet 与四部分骨架到 output。后续写作只从 factsheet 取材。

### 阶段 2：四拍收束背景

严格执行 `rules/background.md`：研究脉络 → 具体问题 → 技术约束 → 有依据时才写研究时机。删除无指代的“广泛关注”“重要意义”等空转词。背景最后的具体问题将作为后三部分承接的同一对象。

### 阶段 3：先分组，后写相关工作

严格执行 `rules/grouping.md`。按固定优先级选择 1–2 个维度，在 `grouping_rationale.md` 留下选择依据、组内 R 条目、比较轴和组级局限；正文显式声明分组依据。每组写共同思路、同维度取舍和局限，不写编年体。单篇转述保留条件，缺槽位标材料未提供。所有 R 条目的证据卡汇总到 `evidence_cards.md`；分组依据与证据卡同时同步到 work/output，并登记进 `artifacts`。

### 阶段 4：显式推导空白

严格执行 `rules/gap.md`，在 `gap_chains.md` 为每条空白保存：

```text
已引工作 [R-*] 均假设/受限于 X（正文组与原文位置）
→ 因此 Y 场景/问题仍未解决
→ 本文通过 [F-*] 直接针对 Y
→ 对应 [C-*]
```

“均”要求链中每篇都有证据。证据不足时写“作者判断：……；现有材料不足以完全证实，需人工确认”，不得把未阅读误认为无人研究。完整 `gap_chains.md` 同步到 work/output 并登记进 `artifacts`，最终交付不得依赖评审不可见的 work 文件。

### 阶段 5：贡献、引用和成稿

严格执行 `rules/contribution.md` 与 `rules/evidence.md`，完成贡献对齐表。正文贡献句的范围不得超过表内证据；无对比不写“优于”，无消融不写“关键在于”，无统计检验不写统计“显著”，无系统检索不写“首次”。

四部分必须使用同一具体问题和条件术语承接，可从 `phrases/` 选择句式但替换全部槽位。按任务指定格式生成文内引用和文后条目；格式转换不修补缺失元数据。

每个数字、术语定义、比较、他人结论、空白和本文结果按出现顺序标 `CL-01, CL-02, …`，采用不破坏渲染的 HTML 注释：

```markdown
<实际有来源的论断> <实际引用>。 <!-- CL-01 -->
```

在 `sources` 中，一条记录的 `fact_id` 只填一个 `F-*` 或 `R-*`；一个论断需多个来源时重复同一 `claim_id` 写多条。`location` 必须是实际文件名加具体编号的页码/章节/图表/段落（不接受 `page unknown` 等无编号定位），并与该 F/R 在 factsheet 中的定位一致（仅空白和标点可差异）。每条 `CL-*` 至少一条映射，每个映射必须对应稿中实际论断；稿内编号从 CL-01 连续递增且每个编号只用于一个论断，不得复用或只留下无正文的裸编号。每条贡献在对齐表中只有一个以 `C-*` 开头的主行，索引或说明不得伪装成额外表行。

### 阶段 6：写作—核验双循环

1. 将 `templates/reviewer_prompt.md` 作为独立核验提示词。优先在新的 reviewer 子会话中，仅提供原材料、factsheet、稿件、证据表和清单；不提供写作者的推理或预期结论。没有子会话能力时，结束写作角色后，以该提示词启动独立角色的新核验轮次，并在报告注明上下文限制。
2. 核验者按 `checklists/verification.md` 全量执行 A 事实回溯、B 引用与转述、C 结构、D 承接，填写 `review_report.md`，并按 `quality_gates.md` 记录内部 0/1/2 门槛及依据（这不是平台得分）。报告写入当前 manuscript 与 factsheet 的 SHA-256；每次修订后更新哈希。必须打开必要的原文位置，不能只比较 factsheet 与稿件形成循环自证。
3. 运行结构审计：

```bash
python3 "$SKILL_ROOT/scripts/audit.py" --app-root /app --case /input/case.json --json-out /app/work/audit.json
```

4. 将失败项交回写作角色修订，逐项记录 `round/issue/action`。修订后由核验角色复核失败项及受影响映射。预算允许且首轮有实质失败时执行第二轮；通常 1–2 轮，避免无意义润色。
5. 自动审计通过只说明其覆盖的结构与映射检查通过，不能证明科学语义或核验者真实独立。只有任务完成、A–D 语义核验通过、无未解决占位符、work/output 字节一致且报告哈希对应当前版本后，才可写 `status=complete`。

## 预算与降级

以已用模型请求数/64 和已用秒数/900 中较高的消耗比例判断剩余预算，并保留 6 次缓冲。先保证 factsheet、四部分骨架、对齐表和 result 草稿存在，再扩展覆盖和润色。

- 剩余预算低于 **40%**：停止扩展文献与新增贡献，核验压缩为单轮 A–B；报告明确 C–D 未独立核验。必需环节未完成时 `status=partial`。
- 剩余预算低于 **20%**：冻结新修订，同步最后一致版本，整理已有 sources、uncertainty、change_records 和 errors；写明缺失环节。不得为追求 complete 隐瞒未执行步骤。
- 工具失败不消耗时间反复重试同一策略；改用已声明的可用工具，仍失败则记录并降级。

## 输出契约

`/app/output/result.json` 始终包含以下字段。路径默认相对于 `/app`，因此主稿为 `output/manuscript.md`；如使用绝对路径必须指向实际文件。

```json
{
  "case_id": "<从 case.json 原样读取>",
  "status": "complete | partial | failed",
  "artifacts": {
    "manuscript": "output/manuscript.md",
    "preview": null,
    "factsheet": "output/factsheet.md",
    "contribution_alignment": "output/contribution_alignment.md",
    "grouping_rationale": "output/grouping_rationale.md",
    "gap_chains": "output/gap_chains.md",
    "evidence_cards": "output/evidence_cards.md",
    "review_report": "output/review_report.md"
  },
  "sources": [
    {"claim_id": "CL-01", "fact_id": "F-01", "location": "<实际文件名+页码/段落>"}
  ],
  "uncertainty": ["<材料缺口、冲突与作者判断>"],
  "change_records": [{"round": 1, "issue": "<实际核验问题>", "action": "<实际修订>"}],
  "errors": ["<实际运行失败环节与原因>"]
}
```

`preview` 不适用时为 `null`，适用时必须为真实 PDF/PNG 路径。`sources` 覆盖稿中全部编号论断；`uncertainty`、`status`、`errors` 分别表达材料问题、完成程度和运行失败，不得混用。空数组表示确实没有，不得把未检查写成没有。

## 针对基础失败的强制对策

| 失败模式 | 可执行对策 | 可复核痕迹 |
|---|---|---|
| F1 空转开头 | 四拍收束；删除空泛词；删除句测试 | 背景段与 CL 来源 |
| F2 逐篇罗列 | 先证据卡、按维度分组、同轴比较、共同局限 | `grouping_rationale.md` |
| F3 空白凭空宣称 | 每条空白绑定已引局限并连接本文方法 | `gap_chains.md` |
| F4 贡献夸大或脱离实验 | 贡献措辞上限与逐项证据对齐 | `contribution_alignment.md` |
| F5 引用错配或元数据编造 | R 条目逐字段核对、CL 级绑定、三种格式卡 | sources、参考文献、B 组报告 |
| F6 转述失真 | 保留限定词、禁止动词升级和错误合并引用 | 证据卡、A/B 核验记录 |
| F7 材料外“合理想象” | factsheet 唯一事实来源，无定位不入表，缺口显式化 | factsheet、uncertainty |
| F8 四部分互不承接 | 同一对象术语检查、双向 G/C 回查、中英承接槽位 | D 组报告与 G/C 映射 |

## 异常处理与限制

详细处置见 `checklists/failure_modes.md`。材料不足、文献库为空、引用查不到原文、期刊格式未知、语言切换、空白缺乏依据、OCR 失败和预算中断均有明确降级路径。双语质量受底稿与实际材料限制；两种语言必须共享同一事实与标识体系，不在翻译中新增结论。外部文献补全只在任务允许且实际获取来源后执行，不能联网或找不到原文时如实披露。

## 使用者自查与维护

1. 打开 `result.json`：确认 `case_id`、状态、全部 artifact 项（含 preview 键）和所有数组存在；材料缺口与运行错误没有混写。
2. 任取一条 `CL-*`：从稿件跳到 sources、factsheet，再打开原文位置；然后全量运行 `scripts/audit.py`，不能只做抽查。
3. 查看 `grouping_rationale.md` 与 `gap_chains.md`：确认正文分组一致、每条空白可反查文献并连接到贡献。
4. 查看贡献对齐表：核对方法、图表、数字、范围和禁用措辞。
5. 阅读独立核验报告与 change records：确认失败项确实修订，自动审计未被当作语义核验。

最小调用输入、命令和示意输出见 `examples/minimal_example.md`，其中内容明确是接口示例而非正式案例结果。维护时保持 Skill、模板、脚本与 `environment/resources.yaml` 的版本一致；修改脚本后必须测试正常输入和失败输入，不提交缓存、正式案例答案或编造的文献元数据。
