# 调研摘要

检索日期：2026-12-10。本文记录设计依据，不记录论文数据。

## 痛点、期望与实现落点

| 问题 | 用户期望的效果 | 需要的能力 | 在 Skill 里的落地 |
|---|---|---|---|
| 双栏/多栏串读与错行 | 先读完一栏再读下一栏，跨栏标题不混入栏正文 | 行内分段、栏检测、跨栏元素分带、阅读顺序审计 | `parse.py` 拆同基线行段，隔离宽元素并优先中央栏间切分；保留原生与校正序号 |
| 跨页表格错列、表头错位、续表无标题 | 同一逻辑表可连续处理，单元格能回原页；续表关系不丢失 | 行列坐标、续表配对、表头来源区分、歧义标注 | `tables.py` 按编号与 continued 关系连接；缺失表头复制只标为 `derived`，合并单元格不猜跨度 |
| 上下标、希腊字母、运算符、正负号和编号失真 | 原字符与编号都可回查，可安全转换时才给 LaTeX | 字体映射检查、同基线公式组合、保真转换、渲染复核 | `preflight.py` 查漏映射字体；`parse.py` 保留原式并只转换已存在字符，否则 `unreadable` |
| 扫描无文字层、OCR 错字、粘连与断行 | 识别哪些内容来自 OCR，低置信位置可接管 | 扫描筛选、渲染、可选 OCR、逐词置信度 | `preflight.py` 选页；`ocr_fallback.py` 缺工具时保留 `unreadable`，正文不需要时不调用 |
| 页眉页脚、脚注、参考文献编号混入正文 | 正文清洁，附加内容仍完整可查 | 页面区域与重复模式识别、角色分层、参考文献边界 | `parse.py` 独立输出 `extras.jsonl`，参考文献和脚注候选不删除 |
| 图注错位、子图混乱、图内文字缺失 | 题注与子图标签可定位；图内缺失不补写 | 题注标签、邻近关系、图像区域审计、可选局部识别 | `captions.jsonl` 保留题注与候选关联；图内不可读部分标 `unreadable`，局部识别另行求证 |
| 专业名词、术语、方法与缩写难理解 | 看到本文原词、易懂解释和标准定义的差别 | 术语检索、标准词表、外部证据账本 | `external_terms.py` 记录库、检索词、日期、命中 ID 和访问状态；只提供释义 |
| 拿着名词或结果不知在哪一节、如何理解 | 获得定位、章节职责、上下文和结论关系 | IMRaD 归一化、近邻检索、证据阅读卡、Agent 语义复核 | `reading_cards.py` 找原文锚点并生成六字段骨架；Agent 按上下文完成解释，缺上下文不猜 |

## 原文事实与外部释义的分层

唯一事实来源是当次用户提供的 PDF 及其明确附带的勘误、补充材料和附录。样本量、P 值、参数、数据与作者结论必须带原文证据。外部库只提供术语、规范名称、报告规范和元数据，绝不覆盖这些值。

医学与生命科学优先 PubMed、PMC 和 MeSH；跨库元数据可用 Web of Science、Scopus 与 Crossref/DOI；开放元数据与预印本可用 OpenAlex、Semantic Scholar、Europe PMC、arXiv、bioRxiv、medRxiv。方法学名称和报告规范可核对 ICMJE、CONSORT、STROBE、PRISMA 与 EQUATOR；术语可用 MeSH、Gene Ontology、HGNC、ChEBI、ICD、SNOMED CT 与 UMLS 的官方版本。选题相关性与机构访问权限决定实际使用哪个库。

每次外部检索必须记录 `database + query + retrieval_date_utc + hit_ids + access_status`，其中访问状态区分已访问、无权限、无此条和错误。有外部内容时才标为 `external`；只有检索元数据而没有定义时，定义仍标 `missing`。若外部内容与原文冲突，双方并列，标明 `conflicting`，不断言某一边自动取代另一边。检索不到、无权限、无此条分别表述，不补造 DOI 或引文。

当前总入口只实测了 MeSH 的公开 E-utilities 适配；Crossref/PubMed 有独立适配器但未做联网示例。其余库只有通过官方接口实际查询后才能写入账本。MeSH 是 NCBI 的受控词表，E-utilities 是其公开查询通道。[NLM MeSH](https://www.nlm.nih.gov/mesh/meshhome.html) [NCBI APIs](https://www.ncbi.nlm.nih.gov/home/develop/api/) EQUATOR 用于按研究类型寻找报告规范。[EQUATOR Network](https://equator-network.org/)

## 公开提交的工程调研边界

Playground CLI 明确把 `attempt list` 限定为当前账号自己的尝试，公开作品下载需要预先知道作品 ID；本次网页检索未找到本题可读的作品页。因而没有可核验的公开工程样例可供细读，本 Skill 不声称分析了其他参赛者提交，也不复制其结构、代码或输出。

本项目采用的通用工程拆分均可独立检查：预检、解析、OCR 回退、表格、外部释义、审计分别运行；每个阶段先保存错误与部分结果；输出保留输入标识、状态机、证据字段、相对路径和变更记录。该做法来自本次需求分析与工具边界，不冒充第三方作品调研结果。

## 开源工具的取舍

| 工具 | 适合的作用 | 许可与离线边界 | 资源与失败降级 |
|---|---|---|---|
| MinerU | 复杂版面、OCR 和结构化文档 | 当前官方检索显示为带附加条件的 MinerU Open Source License，不能直接当作纯 Apache 2.0；模型就位后可本地运行 | 当前运行档建议至少预留较大内存；本机未安装时不作为核心依赖，退回 Poppler。许可是 2026 年官方页面信息。[MinerU](https://github.com/opendatalab/mineru) [运行档位](https://opendatalab.github.io/MinerU/usage/tiers/) |
| Docling | 版面模型、OCR、表格与后续文档处理 | 代码 MIT，单个模型需单独核对许可；可预取模型后离线 | Python 与模型额外开销较大；缺模型时不启动，避免下载假设。[Docling](https://github.com/docling-project/docling) [离线选项](https://docling-project.github.io/docling/usage/advanced_options/) |
| Marker | 深度学习版面转 Markdown/JSON | 当前官方检索显示代码 Apache 2.0、权重为修改的 AI Pubs Open Rail-M，商用边界需分开核查 | 深度模型推理成本较高；本机未安装时不假定可运行。[Marker](https://github.com/datalab-to/marker) |
| PaddleOCR | 多语种 OCR 与文档结构识别 | 官方检索显示 Apache 2.0，可离线 | 需要相应模型和推理库，资源随模型而变；不作为 Tesseract 的“已安装替身”。[PaddleOCR](https://github.com/PADDLEPADDLE/PADDLEOCR) |
| GROBID | 论文头、正文边界、参考文献、TEI XML | Apache 2.0；可部署本地 Java 服务 | 服务和模型部署比纯 Python 提取重；不可用时保留坐标层章节候选，不臆造 TEI。[GROBID](https://github.com/grobidOrg/grobid) [文档](https://grobid.readthedocs.io/en/latest/Introduction/) |
| PyMuPDF | 快速文本/字符/图像与坐标处理 | GNU AGPL v3 或商业许可；完全离线 | C 引擎性能好但引入前要做许可评估；本 Skill 不强依赖。[PyMuPDF](https://github.com/pymupdf/PyMuPDF) |
| pdfplumber | 字符、线、矩形、表格细节复核 | MIT；可离线 | 纯 Python 与 pdfminer 链路在大页面上可能较慢；用于局部增强而非必需依赖。[pdfplumber](https://github.com/jsvine/pdfplumber) [许可](https://github.com/jsvine/pdfplumber/blob/stable/LICENSE.txt) |
| LaTeX-OCR / pix2tex | 公式图像转 LaTeX | 官方检索确认其为 ViT+PyTorch 方案；本次未能核实其当前代码与权重许可，因而不集成、不分发 | 缺模型时使用受限字符转换并保留原式；复杂排版标 `unreadable`。[LaTeX-OCR](https://github.com/lukas-blecher/LaTeX-OCR) |
| pypdf-table-extraction（原 Camelot） | 文本型 PDF 的表格结构 | 官方文档限定 text-based PDF；扫描件必须先可靠识别 | 只可作为已安装后的表格增强，跨列不清仍回退人工坐标核验。[官方文档](https://pypdf-table-extraction.readthedocs.io/) |

这些工具未被写成“已经随本包提供”。最终默认实现仅依赖 Python 标准库和现有 Poppler，复杂模型全部是关键位置的可选步骤。
