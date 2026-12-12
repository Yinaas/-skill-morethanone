# 好任务

科研阅读结果常以一个长段回答或摘要结束，读者难以逐条判断哪些命题来自原文、证据是否充分、结论适用于何种人群或实验条件。改写式引文、主体方向反转、缺失 DOI/页码以及静默丢弃阴性结果，进一步阻碍知识复核和下游机器利用。

本作品聚焦一个可独立验证的 Nanopublication 子场景：把任意真实科研材料转换为原子化的 Assertion–Evidence–Provenance 单元，并让每条证据可被程序重新定位和逐字核验。该任务直接服务科研知识结构化、审阅、可追溯问答与证据数据库建设；其价值不由生成文本的流畅度决定，而由命题粒度、证据忠实性和来源链完整性决定。

# 好作品

本 Skill 名称是 `scientific-nanopublication-evidence`，运行标识版本是 `nanopub-deterministic-1.0.0`。触发范围包括 nanopublication、科研论文断言抽取、证据绑定与来源追踪；不用于脱离实际材料的领域常识回答，也不替代需要专门视觉模型的图表识别。

## 七段运行流程

1. **契约解析**：读取 case/task，识别动态 `output_contract`，生成计划、输入哈希和 result 骨架。
2. **PDF 解析**：PyMuPDF → pypdf → pdftotext 回退；保留页、节、段、句、图表说明候选并检测无文本层。
3. **分段切块**：优先 Abstract/Results/Discussion/Conclusion，保留稳定定位，控制每次模型输入和输出。
4. **证据对齐**：模型拆原子断言并选择最小充分原文；脚本进行 NFC/空白归一化逐字匹配、位置回算和失败重试登记。
5. **质量复核**：确定性 QC 检查过宽断言、主体缺失、关系词表、provenance、置信度资格；按语义键去重并保留所有证据位置。
6. **契约导出**：镜像案例字段组装 result，重算指标，独立校验并生成可读报告。
7. **增量审计**：每个阶段写 checkpoint/change record，真实模型请求单独登记；预算不足时保留合法的已验证部分。

严格说，Stage 3 是断言拆解、Stage 4 是证据绑定，上述第 4 项概括两段模型—脚本协作。完整工作流以 `SKILL.md` 的 Stage 0–6 编号为准。

## 接口与资源

```bash
bash /skills/weekly-skill/scripts/run_pipeline.sh init \
  --case /input/case.json --task /input/task.md
```

Agent 按 `docs/usage.md` 在 Stage 3 写断言 JSONL、Stage 4 写证据绑定 JSONL，随后执行 verify/qc/finalize/validate。脚本不虚构自动模型调用；解析、定位、逐字核验、去重、metrics 和 schema 校验均不消耗模型请求。

交付包含字段字典、拆分/证据/去重规则、20 项关系词表、置信度量规、异常 QC 清单、JSON Schema、可独立运行脚本、最小输入输出示例，以及来自一篇 CC BY 开放论文的 20 条真实断言和配套 UTF-8 验证语料。无网络运行假设、依赖安装与维护规则见 `environment/resources.yaml`。

# 好效果

## 可复核的实现证据

- 真实 FAIR 论文样例共 20 个唯一断言 ID、20 条直接证据；提交时对随附语料重新计算，逐字命中率为 **1.0**，偏移约定和来源 URL/DOI 均写入样例。另用 PyMuPDF 实际抽取层完成 19 条候选的两遍端到端测试，19/19 逐字命中，QC 无标志且独立校验通过；1 条文本层不一致候选被显式排除出该次范围测试，没有改写 quote 迁就通过。上述均不是正式案例答案。
- 流水线对动态契约先生成骨架，再按 Stage 更新真实中间产物；单条 quote 的页、段和字符偏移由脚本从原始抽取层回算，而非引用 Agent 自报位置。
- 改写 quote、缺失 quote、无文本层、PDF 不可达、冲突、模糊指代和字段缺失都有专用去向；未验证引用不能标成 verified。
- 语义 ID 不含时间戳、随机数或绝对路径。两遍真实论文测试的 19 个 ID、排序、断言语义、quote 与定位投影完全一致，时间字段如实反映不同运行。异常测试还确认：19 条候选中一条改写 quote 与一条空证据分别触发 `EVIDENCE_NOT_VERBATIM/EVIDENCE_NOT_FOUND` 和重试记录；无文字层输入返回 `cannot_determine/NO_TEXT_LAYER`。

## 与基础 Agent 的公平比较边界

组织方使用相同 3 个固定案例、工具权限和重复条件比较基础 Agent 与加载 Skill 的 Agent；正式案例和白板未向作者提供，因此本文件**不声称已经取得隐藏对照分数或具体提升百分比**。平台运行应重点比较原子断言数、忠实关系比例、verified quote ratio、完整 locator/provenance 比例、人工返工点和模型调用数。

可独立执行的消融对照是在同一材料上比较启用逐字核验与绕过核验：前者对改写引文返回非零/部分状态，后者只能说明文本存在某个断言，无法证明引文忠实。这个对照证明的是机械守门能力，不等价于平台的基础 Agent 科学质量对照。

效率收益来自将 PDF 解析、字符定位、哈希、去重和格式检查移出模型调用，以及先保存 skeleton/partial 防止 900 秒预算结束时无合法结果。实际效率与质量增益以平台重复运行记录为准，文字说明不代替真实运行。

## 维护与复用

复用者可先验证 20 条真实样例，再用 `examples/example_input.json` 熟悉动态契约，按 `docs/usage.md` 接入自己的 Agent。修改关系词表、规范化、ID 或 schema 时必须同步提升版本、重跑异常/幂等测试并更新样例。作品公开发布于 `https://github.com/Yinaas/-skill-morethanone/tree/main/scientific-nanopublication-evidence`，`GITHUB_URL.txt` 第一行记录该目录链接，第二行指定主入口 `SKILL.md`。发布和提交均以不携带账号凭证的 HTTPS 请求核验公开可读性。
