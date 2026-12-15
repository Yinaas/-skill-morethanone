# V3 依赖、环境与版本声明

## 1. 核心要求

- **Python >=3.10** 是兼容要求，不是对当前环境已安装版本的声明。核心 JSON、CSV/TSV、XML、哈希、路径、diff 和子进程处理使用标准库，包括 `json`、`csv`、`xml.etree.ElementTree`、`pathlib`、`hashlib`、`difflib`、`subprocess`。
- 核心脚本不要求联网、私人目录、作者机器字体路径或未声明服务。路径来自 CLI、实际输入清单或安装后的 Skill 根目录。
- mechanism/chart/science_review schema 使用 JSON Schema draft 2020-12。V3 完整校验与科学审查门禁需要 jsonschema；无该模块时相关阶段 pending/failed，标准库核心检查不能替代完整验证。
- 资源版本和实际可用性只由当次 preflight/export 记录；本包不虚构依赖版本。完整来源与使用条件见 `RESOURCE_MANIFEST.md`。

## 2. Python 与系统依赖

| 依赖 | 用途 | 可用性与降级 |
|---|---|---|
| `jsonschema` | V3 完整 JSON Schema 与科学审查门禁 | 使用支持 draft 2020-12 的实测安装版本；缺失时相关验证阻断，不宣称成功 |
| CairoSVG | SVG→PNG/PDF 后端之一 | 包内兼容要求 **>=2.5**，不是已安装声明；仅在优先工具不存在时发现并调用 |
| Pillow (`PIL`) | PNG 解码、尺寸一致性、白底合成和非空像素检查 | export 完整验证所需；不可用时像素检查 pending，export 不称完整成功 |
| openpyxl | XLSX 只读、`data_only=True` 缓存值读取 | chart 的 XLSX 必需；CSV/TSV 不需要。不执行公式，缺依赖时失败/降级 |
| Inkscape | 首选 SVG→PNG/PDF 后端 | 仅实际发现时调用；版本从当次命令读取 |
| librsvg / `rsvg-convert` | 第二优先 SVG→PNG/PDF 后端 | 仅实际发现时调用；系统包名与 Python 包不是同一概念 |
| Poppler：`pdfinfo`、`pdffonts`、`pdftoppm` | PDF 页尺寸、字体嵌入和第一页 PNG 预览 | 完整 PDF 验证所需；`pdftoppm` 也参与 Chrome/Chromium fallback 的 PNG 生成。缺失检查 pending/失败 |
| Chrome 或 Chromium | 第四优先 headless print-to-PDF | 必须与 pdftoppm 同时可用；只有前三类均不可用时才选择 |

后端严格按 **Inkscape → rsvg-convert → CairoSVG → Chrome/Chromium+Poppler** 选择，只执行选中的后端，不把发现记录写成所有 fallback 均已测试。不同后端可能有字体、元数据和渲染差异，不承诺字节一致。

## 3. 环境声明与 PDF/图像工具

`pdf-text-tool`、`pdf-render-tool`、`ocr-tool`、`font-discovery` 及其他表格/图片提取工具，只有在运行时 `/input` 或平台 `environment/resources.yaml` 明确声明时才可调用。标准库 preflight 保存资源文本但不解析/执行 YAML；实际路径、参数和版本以当次记录为准。清单缺失或无法确认时写“无法确认”，不写“已安装”。

PDF/图像来源不能只做非空 quote 检查。Agent 须用实际可用工具打开页/区域并代理复核；OCR 必须标识，不能冒充原生文本。没有声明工具时保留 partial，不臆造内容。

## 4. 可选安装示例

仅在运行环境允许且任务/清单许可时安装，优先使用平台已有工具；不得静默绕过限制，也不要求联网：

```bash
python3 -m pip install jsonschema
python3 -m pip install 'CairoSVG>=2.5'
python3 -m pip install Pillow openpyxl

# Debian/Ubuntu 示例；只在有包管理器和权限时使用
apt-get install poppler-utils librsvg2-bin inkscape
```

安装失败按实际错误降级。未执行版本命令时不写版本号；SELF_CHECK 的合成测试版本只适用于其当次环境，不能外推为正式运行环境。

## 5. 字体与内置资源

逻辑字体栈为 `Noto Sans CJK SC, Source Han Sans SC, WenQuanYi Zen Hei, Microsoft YaHei, Arial, Liberation Sans, DejaVu Sans, sans-serif`。具体字体由实际后端/声明工具观察，缺字体时回退并记录，不下载来路不明字体。PDF 以 pdffonts 核验全部列出字体的嵌入状态，真实未嵌入 Helvetica 等必须失败。

`assets/glyphs/library.svg` 是内置原创简单矢量 symbol 库，无栅格或外部资源依赖；**仅这些图元按文件现有注释声明 CC0 1.0**。该声明不外推到脚本、schema、布局、文档、示例、字体或第三方依赖，其他资源不据此推定许可。

## 6. 可复现记录

preflight 记录实际 Python、命令/模块探测、资源文本和输入哈希；export 记录实际后端、可得版本、参数、返回码和验证证据；validate 区分完整 schema 与核心校验；finalize 重开文件并读回 result。运行记录中的实测版本优先于文档中的兼容要求，依赖缺失不得被写成检查通过。
