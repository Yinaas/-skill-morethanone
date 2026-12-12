# 依赖、版本与来源

- Skill 版本：`1.0.0`。
- Python：需要 3.10+；本地合成测试使用 3.12.4。所有解析、校验、对齐、建图、查询、GraphML 和结果适配代码为本作品自包含 Python 标准库脚本，位于 `scripts/`。
- Matplotlib：PNG 预览需要；本地合成测试使用 3.10.9。建议 `matplotlib>=3.8,<4`，优先使用题目声明的 `scientific-python` 固定环境。确需安装时：`python3 -m pip install 'matplotlib>=3.8,<4'`。无需联网调用科学数据。
- GraphML：使用与 Cytoscape 等工具兼容的 GraphML XML 数据字段，但 Cytoscape 不是本 Skill 的运行依赖。
- PDF/OCR：修订后的两份 JATS 文本流水线不依赖 PDF 或 OCR。其他场景所需 PDF 工具由运行环境的资源配置提供，不能把未执行安装或解析写成已完成。
- `checks/check_package.py` 检查 UTF-8 文本、文件数量/大小、符号链接、常见凭据模式与环境专属绝对路径；提交前还需人工检查链接与内容。

没有 NumPy、NetworkX、pandas、外部知识库或在线 API 的运行依赖。版本号仅记录实际本地测试状态，不声称平台官方镜像与此完全一致，也不声称已通过官方 DeepSeek Harness。
