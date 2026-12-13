# 异常分类、降级与状态

| 异常 | 识别方式 | 处置 | 主要记录字段 |
|---|---|---|---|
| 字段缺失 | 规范条目必填字段为空 | 格式渲染跳过缺失项；从重复记录互补，不从空白推断 | `SOURCE_NO_DOI`、`MERGED_FIELD_CONFLICT`、条目 `field_sources` |
| DOI 解析失败/断网 | 超时、HTTP 服务错误、无效响应或网络预算耗尽 | 保留条目并标为 `unverified`；使用缓存时不冒充新请求 | `DOI_NETWORK_UNAVAILABLE`、`DOI_BUDGET_EXHAUSTED`、`network_attempted` |
| DOI 不存在或语法无效 | 解析器 404/410 或 DOI 正则失败 | 列入疑似问题记录，要求源数据库/人工复核，不直接断言文献必然编造 | `invalid_doi`、`suspect_records` |
| 元数据矛盾 | DOI 返回题名/第一作者不一致，或次要字段不同 | 不自动覆盖原字段；输出远程元数据和差异 | `metadata_mismatch`、`METADATA_FIELD_DIFFERENCE` |
| 条目歧义 | 跨语言、版本或相似题名未达到自动合并条件 | 批量裁决；未裁决时保留分离 | `needs_review`、`DEDUP_REVIEW_MISSING` |
| 同作者不同文献 | 题名否决或有效 DOI 冲突且无版本关系 | 保留分离并记录判据 | `kept_separate`、`title_veto`、`doi_conflict` |
| 编号冲突/旧引用无法映射 | 原参考文献匹配为空/多条，或稳定 ID 不在库中 | 不分配猜测编号；保留可见未解析标记并降级 | `UNRESOLVED_CITATION`、`REFERENCE_ITEM_UNMATCHED` |
| LLM 响应非法 | 未知/重复 ID、缺理由、非法支撑等级、批次错配 | 拒绝相应项，其他合法项继续 | `LLM_*` 异常和 `CLAIM_RESPONSE_MISSING` |
| 稿件格式不支持 | 非 Markdown/文本/LaTeX/HTML/DOCX/PDF | 跳过该文件，保留其他产物 | `MANUSCRIPT_FORMAT_UNSUPPORTED` |
| 文件损坏/编码错误 | ZIP/XML/PDF/UTF-8 解析失败 | 隔离文件并继续其他输入 | `FILE_UNREADABLE`、`*_READ_ERROR` |
| 多稿件歧义 | 多个显式稿件或无唯一内容候选 | 不依据文件名任选；请求任务级选择 | `MANUSCRIPT_AMBIGUOUS` |
| PDF 无文本层 | `pdftotext` 无输出 | 声明需 OCR/人工提取，不臆造正文 | `MANUSCRIPT_READ_ERROR` 或 `REFERENCE_PDF_READ_ERROR` |
| 批次超预算 | 论断或候选对超过 48 批 | 保存已批处理部分，其余未评估 | `claims_unbatched`、`dedup_pairs_unbatched` |
| 未知输出契约字段 | 无法安全映射字段语义 | 保留原始字段并置空，显式降级 | `OUTPUT_CONTRACT_UNPOPULATED` |

`success` 表示确定性检查和所需语义批次均完成，且没有未解析引用、失败/未完成 DOI 核验或未填契约字段；仍可包含已明确标记的证据不足论断。`partial` 表示存在上述边界，但已有可用产物。`failed` 仅用于稿件和规范条目均不可用的致命情况，或编排器无法继续的异常。任何状态都必须保留已保存来源、不确定性和修改记录。
