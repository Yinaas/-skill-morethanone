# Verification method

This document specifies procedures, not unexecuted results. The only recorded local outcomes are in `docs/SELF_CHECK.md`. All commands start from `/skills/weekly-skill`; package paths are relative to that root.

## Static and synthetic integration checks

```bash
cd /skills/weekly-skill
python3 - <<'PY'
from pathlib import Path
import json
for path in sorted(Path('resources/scripts').glob('*.py')):
    compile(path.read_text(encoding='utf-8'), str(path), 'exec')
for path in [Path('resources/ir_schema.json'), *sorted(Path('resources/examples').glob('*.json'))]:
    json.loads(path.read_text(encoding='utf-8'))
print('syntax and JSON parsing completed')
PY
python3 resources/scripts/check_package.py .
python3 resources/scripts/run_pipeline.py \
  --input resources/examples \
  --case resources/examples/case.json \
  --ir resources/examples/ir.json \
  --contract-values resources/examples/contract-values.json \
  --work /tmp/editable-ga-verify-work \
  --output /tmp/editable-ga-verify-output
```

The example is synthetic and is not a formal case, prepared formal answer, scientific result, or benchmark. During local assembly only, `--allow-github-placeholder` may be used until the real public repository URL is available; the release check must use the concrete URL.

For a proposed successful run, verify all of the following:

1. `result.json` has the input `case_id`, unchanged original `output_contract`, every declared field, and `contract_check.all_original_fields_present=true`.
2. All 12 required outputs exist. `validation.json` is passing in `full` or `edited` mode, `export_report.json.status=pass`, and no blocking uncertainty remains.
3. `sources.json` maps every element, claim, data point, and sourced edit to `file`, `locator`, `sha256`, `version`, and `excerpt`. The Agent reads the surrounding source and audits both sources→IR and IR→sources.
4. SVG and IR coverage match bidirectionally in full mode. Check four-section order, stable unique ids, named layers, real text/tspans, fixed bounds, minimum font, endpoints, legend/color/marker mapping, and mapping-scoped values/labels/units.
5. PDF is fresh and exactly one page. Inspect `export_report.json.pdf_page_checks` and `font_embedding`. `pdffonts` unavailable/`unknown`, no text fonts, or any non-embedded font cannot be called success.
6. `figure.png` is a fresh decodable nonblank 300-dpi PDF raster with valid dimensions/aspect ratio. `preview.png` is an independent lower-resolution PDF readback, not a copied PNG.
7. The Agent opens `preview.png` and checks clipping, collisions, missing glyphs, line ends, legends, and chart readability. Coded pixel/XML/PDF checks do not constitute visual review.

## Negative and edit checks

Use temporary copies of the synthetic IR and temporary directories. Never place formal answers or generated test artifacts in the package.

- Change a source hash/version/excerpt or cited locator: preflight must fail before rendering.
- Replace a connection endpoint with an unknown id: `connections.endpoints_interfaces` must fail before rendering.
- Repeat a sourced conclusion until the fixed panel overflows: rendering must fail without ellipsis, silent omission, auto-resize, or sub-minimum font shrink.
- Run without any SVG→PDF backend: preserve `figure.svg`, record failed export, and do not return success. Separately exercise unavailable `pdffonts`; `font_embedding=unknown` must not return success.
- Give `edit_svg.py` a stale `original_sha256`: reject the edit, retain the original hash, write no edited SVG, and save a failure record.
- For a valid edit, first generate a fresh `figure.svg`, then run `edit_svg.py` to a separate output and change record, then run `run_pipeline.py --edited --change <record>`. Confirm original retention, `figure.edited.svg`, operation source rechecks, edited-mode validation, fresh exports, and `edit_operation` provenance.

## Three fresh-directory determinism runs

Use the same synthetic inputs, IR, contract values, and environment. Each run gets new work and output directories:

```bash
cd /skills/weekly-skill
base=$(mktemp -d /tmp/editable-ga-determinism.XXXXXX)
for n in 1 2 3; do
  mkdir "$base/work-$n" "$base/output-$n"
  python3 resources/scripts/run_pipeline.py \
    --input resources/examples \
    --case resources/examples/case.json \
    --ir resources/examples/ir.json \
    --contract-values resources/examples/contract-values.json \
    --work "$base/work-$n" --output "$base/output-$n" || exit 1
done
sha256sum "$base"/output-{1,2,3}/figure.svg \
  "$base"/output-{1,2,3}/layout_plan.json
cmp "$base/output-1/figure.svg" "$base/output-2/figure.svg"
cmp "$base/output-1/figure.svg" "$base/output-3/figure.svg"
cmp "$base/output-1/layout_plan.json" "$base/output-2/layout_plan.json"
cmp "$base/output-1/layout_plan.json" "$base/output-3/layout_plan.json"
```

All pipeline runs and all four `cmp` commands must succeed before claiming this check passed. The comparison covers byte-identical `figure.svg` and `layout_plan.json` for the same IR/environment. Do not require or claim byte-identical PDF files: backend metadata can differ. Inspect each export semantically and review the actual readback. `result.json` also contains run-specific paths, so it is not a byte-equality target.

## Official comparison boundary

Only the platform can create a fair with-Skill/without-Skill comparison using the same official fixed cases, inputs, model/harness conditions, repetitions, and judges. The platform evaluates native/judge outcomes and actual artifacts, including scientific accuracy, completeness, traceability, editability, repair rounds, and runtime.

Do not manufacture a local baseline or insert scores into artifacts. A synthetic integration pass does not establish scientific correctness or platform gain; both remain official fixed-case evaluation outcomes.
