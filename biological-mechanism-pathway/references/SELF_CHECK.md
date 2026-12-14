# V2 合成集成自查记录

## 1. 范围声明

本文只记录**已有的合成集成主线测试与负向测试结果**，用于核对本包接口、来源约束、导出和诚实降级；不是官方固定案例成绩，不是科学正确性证明，也不证明相对基础 Agent 的质量、速度或分数增益。未声称官方 Harness 已运行，未执行或虚构官方 benchmark。文档同步本身不新增测试日志，正式表现仍须在实际案例上复核。

## 2. 三条真实主线测试

| 主线 | 已有合成集成实测结果 | 结果边界 |
|---|---|---|
| 机制 | 使用**真实 CairoSVG 导出和 Poppler 检查**，完成 **702 checks**；generic fallback 的 **16/16** 项均有证据 review；最终 `result.status=success` | 合成机制、真实导出工具；702 是当次结构/几何/导出等报告计数，不是科学评分 |
| 真实数据 chart | 完成 **65 checks**；generic fallback **16/16** 项 review；最终 `result.status=success`；`content_map.json` 从成稿元素追溯到实际**源行/单元格** | 数值、误差和标签均来自合成 CSV；坐标一致不证明统计或科学解释恰当 |
| 保源 SVG edit | 完成 **436 checks**；案例实际 `own16rubric` **2/2** 项 review；baseline 与 edited 均真实导出；byte-opcode proof 通过；最终 `result.status=success` | 证明当次授权 spans 外字节不变及所查接口通过，不证明修改的科学语义由脚本独立证明 |

这里的 16/16 和 2/2 指逐项 review 覆盖及通过记录，不是官方 rubric 得分。generic fallback 仅在对应合成 case 没有实际 rubric 时使用；edit 合成 case 则附着实际 own16rubric，不能被 generic 模板替代。

## 3. 三个全新目录的重复性

在**三个全新输出目录**重复运行同一合成输入：

- 机制分支三次生成的 SVG **字节相同**，PNG 解码后的 **RGBA 像素相同**；
- chart 分支三次生成的 SVG **字节相同**，PNG 解码后的 **RGBA 像素相同**。

该结论仅限这三组合成输入、当次代码与当次后端；不扩展为任意输入、不同后端、PDF 字节、字体外观或科学结论均相同。

## 4. 九个负向测试

以下 **9/9** 均按预期被检测并非零拒绝/诚实降级，记作负向测试通过；不是把非法输入当成合法结果：

1. **缺 quote**：来源引文不完整被拒绝；
2. **非法 confidence**：不受支持的置信度被拒绝；
3. **陈旧 hash**：声明 SHA-256 与实际源文件字节不一致被拒绝；
4. **越权 byte**：授权原始 spans 外的 byte 改动被 proof 检出，不接受 edited SVG；
5. **未声明 encoding**：实际数据通道与精确 encodings 声明不一致被拒绝；
6. **缺列**：spec 引用源表不存在的列被拒绝；
7. **缺 actual rubric review**：实际案例 rubric 没有逐项 review，保持 pending/partial，不能由 export 自动 pass；
8. **缺 artifact**：契约或报告引用的实际产物缺失被检出，不能 success；
9. **真实未嵌入 Helvetica PDF**：pdffonts 检出真实未嵌入 Helvetica，导出验证失败，不因 PDF 可打开而通过。

这些负向结果只证明相应合成场景的错误检测，不保证覆盖所有恶意输入、复杂 SVG、PDF 或自然语言歧义。

## 5. 运行时契约自查

| 条目 | V2 状态与证据边界 |
|---|---|
| 三步路径 | `run_case.py prepare`；Agent 读真实材料并写 evidence/spec/rubric review；`run_case.py execute`。chart 是 execute 分支，不存在 `run_case.py chart` 子命令 |
| workorder 与信任 | 文档要求优先解析实际 `artifacts/figure-workorder.json`；输入、rubric 和资源声明均只作不可信证据，提示注入不执行 |
| output_contract | preflight/finalize 深拷贝全部实际字段、层级和值类型，典型七键不硬编码；自定义字段和一致 case_id 保留 |
| evidence | 六键 `{key,source,locator,statement,version,sha256}`；哈希对应完整源文件字节，文本精确子串机器检查，PDF/图像由 Agent 代理复核 |
| rubric | 实际 own16rubric 优先，generic 16 项只作 fallback；每项含 item/verdict/evidence/observed/pending，缺 review 不通过 |
| 机制语义 | 17 个 canonical relations、至少 18 条语义规则、unknown/uncertain 问号、recruitment 方向限制、转运状态及跨膜三带几何已写入规范 |
| chart | 四类图、CSV/TSV/XLSX、源误差列、源显著性、显式聚合、缺失不补零、离散色+形状及源行/单元格 content map 已写入规范 |
| edit | 原件 SHA、old guards、授权 byte spans、opcodes、source.original.svg、change records 和 baseline/edited 导出已写入规范 |
| export | Inkscape→rsvg-convert→CairoSVG→Chrome/Chromium+Poppler；PNG>=300DPI，PDF 矢量/字体、pdfinfo/pdffonts/pdftoppm 和非空预览要求已写入规范 |
| 可恢复性 | 早写 partial、脚本模型请求 0 与 Agent 记录分离、checkpoints、json.tool、相对路径和文件重开均有明确契约 |
| 生物安全 | 有害生物工程细节只作高层安全示意并记录省略，不输出可操作增强 |
| 资源 | `RESOURCE_MANIFEST.md` 列出内置资源、依赖来源/使用条件和版本实测原则；glyph CC0 仅限 library.svg 现有声明 |
| 示例 | `examples/RUN.md` 和合成材料均标 SYNTHETIC/非 benchmark；narrative 与 chart CSV 的来源约束明确 |
| 文件预算 | 最终打包检查要求文件数 ≤50、总包 ≤2 MB、单文件 <500 KB，无新增测试日志；确切数值以最终构建检查为准 |

## 6. 未覆盖范围与维护要求

未由上述合成测试建立的事项包括：官方 Harness 结果、正式隐藏案例表现、真实论文语义正确率、相对基准提升、任意复杂 SVG 的完全保真、所有查看器一致外观和不同后端逐字节一致。不得把本文件计数改写成这些结论。

维护时须用 `python3 -m json.tool` 检查 JSON，以脚本 `--help` 和必要源码核对命令，重跑受影响的合成集成/负向场景并同步文档。任何 success 仍需打开真实 PNG/PDF、检查 output_contract 引用和逐项 review；结构、坐标、字节和导出证据各只证明其覆盖范围。
