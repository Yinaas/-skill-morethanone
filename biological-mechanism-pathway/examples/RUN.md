# 合成示例运行说明

**合成示例 / SYNTHETIC EXAMPLE — NOT A BENCHMARK RESULT**

本例只演示 IR、数据列、脚本接口和失败检测。Ligand-X、Receptor-X、Kinase-Y、TF-Z、GENE-Q 及其陈述和数值均为虚构，不对应隐藏案例、正式答案或真实通路。`illustrative-output.json` 仅是结果接口形状，**不是实际执行输出**；其中列出的 SVG/PNG/PDF 并未由该文件创建。

## 1. 示例内容

- `synthetic-mechanism.json`：含胞外配体、跨膜受体、胞质激酶／转录因子、细胞核基因和定位未知蛋白；含激活、磷酸化、间接激活、抑制性负反馈、跨区室转运和 unknown 关系。TF-Z 的胞质与核定位分别建模为 `tf_z` 和 `tf_z_nucleus` 两个位置状态，二者显示名相同但 id 不同；转运边连接这两个状态，不以自环代替位置变化。
- `synthetic-data.csv`：含 `entity_id,intensity,units,example_label` 实际列；Kinase-Y 的 `intensity=0.82` 用于演示连续颜色映射，数值没有实验意义。
- 同名 `gene_q`／`protein_q` 使用不同 id：人类合成基因斜体大写，蛋白正体大写；原始别名保留。
- 两个 synthetic source id 均有定位与逐字 quote；unknown 边保持问号和不确定虚线，不生成方向结论。
- `illustrative-output.json`：`status=illustrative`、所有验证为 `illustrative_not_run`，不得复制成正式 `result.json`。

## 2. 从零渲染的最小自检

安装后执行以下命令。自检使用示例 IR，不调用 preflight，也不读取正式 `/input/case.json`。正式案例的完整固定顺序见 `references/USAGE.md`，不得把本例 IR 复制给正式案例。

```bash
export SKILL_ROOT=/skills/weekly-skill
export DEMO_WORK=/app/work/synthetic-example
export DEMO_OUT=/app/output/synthetic-example
mkdir -p "$DEMO_WORK" "$DEMO_OUT"

# 1) 示例 IR 已在 examples/synthetic-mechanism.json；正式任务此步由 Agent 读真实材料创建。
# 2) render：SVG 和 render-record.json 位于 DEMO_OUT/rendered
python3 "$SKILL_ROOT/scripts/render.py" \
  --ir "$SKILL_ROOT/examples/synthetic-mechanism.json" \
  --style "$SKILL_ROOT/config/style.json" --output "$DEMO_OUT/rendered"

# 3) export：生成 PNG/PDF 与 export-record.json
python3 "$SKILL_ROOT/scripts/export.py" \
  --svg "$DEMO_OUT"/rendered/*.svg --output "$DEMO_OUT" --dpi 300

# 4) validate
python3 "$SKILL_ROOT/scripts/validate.py" \
  --ir "$SKILL_ROOT/examples/synthetic-mechanism.json" \
  --style "$SKILL_ROOT/config/style.json" --svg "$DEMO_OUT/rendered" \
  --export-record "$DEMO_OUT/export-record.json" \
  --output "$DEMO_OUT/validation.json"
```

成功时，实际运行应在 `rendered/` 产生可编辑 SVG 和 `render-record.json`，在示例输出目录产生 PNG/PDF、`export-record.json` 与 `validation.json`。应打开预览检查跨膜受体、P 标记、负反馈 T 形端点、转运 from/to、unknown 问号、基因斜体和图例色阶。是否成功以当次命令和报告为准；本说明不声称已运行或已通过。

`examples/illustrative-output.json` 展示 finalize 后的字段形状，而正式结果必须由 finalize 根据真实产物生成。正式 finalize 命令为：

```bash
python3 "$SKILL_ROOT/scripts/finalize.py" \
  --case /input/case.json --ir /app/work/mechanism.json \
  --validation /app/output/validation.json \
  --export-record /app/output/export-record.json \
  --output /app/output --status success \
  --reason "Completed requested workflow; see validation and export records."
```

## 3. 引用缺失的失败测试

下面的测试在 `/app/work` 生成一个临时损坏副本，删除一条边的 `quote`。validate 必须返回非零并报告 `source_quote` 或引用完整性错误；若返回零，说明校验器有缺陷，不能视为测试通过。

```bash
python3 - <<'PY'
import json
from pathlib import Path
root = Path('/skills/weekly-skill')
src = root / 'examples/synthetic-mechanism.json'
dst = Path('/app/work/synthetic-example/invalid-missing-quote.json')
data = json.loads(src.read_text(encoding='utf-8'))
del data['edges'][0]['source_ref']['quote']
dst.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
PY

if python3 "$SKILL_ROOT/scripts/validate.py" \
  --ir "$DEMO_WORK/invalid-missing-quote.json" \
  --style "$SKILL_ROOT/config/style.json" --svg "$DEMO_OUT/rendered" \
  --output "$DEMO_WORK/invalid-validation.json"; then
  echo "ERROR: invalid IR was unexpectedly accepted" >&2
  exit 1
else
  echo "Expected failure: missing quote detected; inspect invalid-validation.json"
fi
```

还可将 unknown 边改为 activation 而不改来源，用语义复核确认不会因关系词表或布局自动获得支持；该检查涉及原文语义，不能只依赖 schema。

## 4. 正式模式提醒

正式从零模式严格执行 **preflight → Agent 创建 mechanism.json → render → export → validate → finalize**；源保留模式仅以 edit_svg 替代 render。实际 PDF、数据表和 SVG 都必须读取。任何失败按 `references/FAILURE_HANDLING.md` 保留 partial 结果，不能用本合成输出代替。
