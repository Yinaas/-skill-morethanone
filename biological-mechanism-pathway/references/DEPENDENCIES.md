# 依赖与环境声明

## 1. 核心要求

- **Python >= 3.10**。核心 IR、JSON、CSV、XML、哈希、路径和子进程处理使用标准库，包括 `json`、`csv`、`xml.etree.ElementTree`、`pathlib`、`hashlib`、`subprocess`。
- 核心脚本不得要求联网、私人目录、作者机器字体路径或未声明服务。所有路径来自命令行、实际材料清单或安装后的 Skill 根目录。
- `schema/mechanism.schema.json` 使用 JSON Schema draft 2020-12。无第三方库时仍可做基本字段和引用检查，但不能声称完成完整 draft 2020-12 验证。

## 2. 可选 Python／转换器

| 依赖 | 用途 | 要求与降级 |
|---|---|---|
| `jsonschema` | 完整 JSON Schema 校验 | 可选；导入可用时使用支持 draft 2020-12 的安装版本。缺失时明确报告仅执行核心校验。 |
| CairoSVG **>= 2.5** | SVG 到 PNG/PDF | 可选转换后端之一；实际可用版本由 preflight 读取，不预设已安装。 |
| `rsvg-convert` | SVG 到 PNG/PDF | 可选系统工具；仅在预检发现时使用。 |
| Inkscape | SVG 转换与检查 | 可选系统工具；仅在预检发现时使用，不依赖个人配置。 |

转换器至少有一个才能生成相应 PNG/PDF；没有时保留有效 SVG 并标 partial。后端输出可能存在字体和元数据差异，因此验证实际产物，不承诺不同后端逐字节一致。

## 3. 环境声明工具

`pdf-text-tool`、`pdf-render-tool`、`ocr-tool`、`font-discovery` 以及表格／图片提取工具，**只有在运行时 `/input` 或平台提供的 `environment/resources.yaml` 明确声明时才可调用**。路径、参数和可用版本以该文件及 preflight 探测为准；本资源包不断言它们存在，也不把工具名当作可执行文件假调用。

本编写快照未提供可核验的 `environment/resources.yaml` 内容，因此这里不列任何上述工具的版本或可用性。正式运行必须由 preflight 读取实际声明；若清单缺失，记录“无法确认”而不是“已安装”。

## 4. 明确可选的安装示例

以下仅是运行环境允许安装且清单／任务许可时的示例，不是预装声明，也不要求联网。优先使用平台已提供工具：

```bash
# 可选：完整 schema 校验
python3 -m pip install jsonschema

# 可选：CairoSVG 后端；版本下限是本 Skill 的兼容要求
python3 -m pip install 'CairoSVG>=2.5'
```

系统包示例（仅适用于有相应包管理器和权限的镜像）：

```bash
# Debian/Ubuntu 可选后端，二选一，不是必需安装步骤
apt-get install librsvg2-bin
apt-get install inkscape
```

不得为了绕过环境限制而静默安装；安装失败按失败处理文档降级。未实际执行版本命令时，不在结果中写版本号。本文件不对 `jsonschema`、系统转换器、PDF/OCR 工具或字体作虚构的版本声明。

## 5. 字体与 SVG 资源

逻辑字体栈固定为 `Noto Sans CJK SC, Source Han Sans SC, WenQuanYi Zen Hei, Microsoft YaHei, Arial, Liberation Sans, DejaVu Sans, sans-serif`。具体可用字体由声明的 font-discovery 工具或本地后端探测；缺字体时回退并记录，不下载来路不明字体。`assets/glyphs/library.svg` 是提交自带的可编辑矢量 symbol 库，无栅格和外部资源依赖；其简单几何图元按文件注释以 CC0 提供。

## 6. 可复现检查

preflight 应记录 Python 实际版本、可用模块／命令、字体回退、材料清单与缺失能力；export 记录实际后端和命令；validate 区分“完整 schema 校验”和“核心校验”。依赖缺失不应导致伪造检查通过，也不应抹掉已完成的可编辑结果。
