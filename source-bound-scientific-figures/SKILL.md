---
name: source-bound-scientific-figures
description: Create, edit, validate, and export publication-ready scientific figures from real case materials. Trigger for data-bound bar/line/scatter/box/heatmap or multipanel charts, biological schematic/mechanism diagrams, source-preserving SVG edits, journal styling, Chinese font fallback, editable SVG/PDF/PNG delivery, and element-to-source provenance validation.
---

# Source-bound scientific figures

## Purpose and non-negotiable rule

Use this Skill when a case asks for a scientific chart, biological schematic/mechanism, or an edit to an existing figure. The actual `/input/case.json`, `/input/task.md`, and source materials determine the science and the output contract. Never infer content from a case label or filename, never substitute domain memory for source evidence, and never invent missing values, software state, review, or scores.

The scripts perform deterministic parsing, rendering, readback, validation, and export. Spend model requests on scientific interpretation and specification, not on manual numeric transcription or repeated export attempts.

## Inputs, roots, and early-save contract

- Read-only inputs: `/input/case.json`, `/input/task.md`, and all supplied materials.
- Installed Skill root: `/skills/weekly-skill` (if developing elsewhere, set `SKILL_ROOT` to that root).
- Intermediate files: `/app/work`; final editable files, previews, mapping, records, and `result.json`: `/app/output`.
- Required final editable form: live-text SVG plus the JSON specification/operations needed to regenerate it. PDF and PNG must be real renders of that same figure, at least 300 dpi for PNG.
- `result.json` must contain `case_id`, every field declared by the original `output_contract`, honest `status`, `sources`, `uncertainty`, `change_records`, artifact/preview lists, and validation results.
- Save a partial result immediately after the first render and after every material improvement. Do not wait for a polished figure to create `result.json`.

Start with:

```bash
export SKILL_ROOT=${SKILL_ROOT:-/skills/weekly-skill}
mkdir -p /app/work /app/output
python3 "$SKILL_ROOT/scripts/ingest.py" --input /input --work /app/work
```

If ingestion reports an error, read the actual file with an available documented tool and record the limitation. Continue with readable materials rather than manufacturing a substitute.

## Budget-aware execution

Use no more than six model requests for reconnaissance and approximately fifteen for the case body; retain at least ten requests for recovery. Check elapsed time at phase boundaries. At low remaining time or budget, stop changing layout, rerun validation on the current version, finalize provenance and `result.json`, and report residual limitations. Do not restart from a new design.

### Phase 0 — Reconnaissance (at most six requests)

1. Read `environment/resources.yaml` when present, `/input/case.json`, `/input/task.md`, the complete material inventory, and `/app/work/data.json`.
2. Preserve the original `output_contract`; list each required field and how the final result will populate it.
3. Classify by the actual request and materials:
   - **Data chart**: `chart_factory.py`, including source-bound editing expressed as a revised chart specification.
   - **Biological schematic/mechanism**: `diagram_factory.py`; inspect primary PDF text and rendered figures/pages when scientific relations are figure-bound.
   - **Source-preserving edit**: `svg_edit.py` for an existing editable SVG. For a raster/PDF original, recreate only the requested content as a traceable specification and disclose that original vector structure was unavailable; do not claim preservation.
4. Write a short `/app/work/plan.md` identifying requested panels, source tables/pages/elements, labels and units, target style, and known gaps. Do not turn this planning step into a long literature review.

### Phase 1 — Evidence extraction

For tabular data, use the `dataset_id`, physical `__row__`, and exact column names emitted by `ingest.py`. Check missing columns, nulls, duplicate headers, row filters, and units before drawing. Do not silently drop nulls or coerce identifiers. Restrict the `rows` lists explicitly and record scientifically justified omissions in the change log.

For PDFs, use the page text extracted by `pdf-text-tool` and render relevant pages with `pdf-render-tool` when layout, mechanism arrows, or figure labels matter. `ingest.py` records OCR fallback and its failures. OCR text is uncertain until compared with the rendered page. Source references for biological content use `path`, `sha256` where available, `page`, and a specific `region`, `figure`, `table`, or `element_id`; a literal quotation is not required.

For an existing SVG, inspect its element IDs, text, groups, and source mapping. Modify only targets required by the task.

### Phase 2 — Minimum valid figure and immediate checkpoint

Create a case-specific specification from evidence, then run the appropriate renderer. The public files under `assets/examples/` are interface examples only, not case answers.

#### A. Data chart

Write `/app/work/chart_spec.json` with this structure:

```json
{
  "figure": {
    "style": "nature", "width_mm": 180, "height_mm": 100,
    "dpi": 300, "ncols": 1, "language": "auto",
    "title": "", "caption": "State error definitions and sample size when relevant."
  },
  "panels": [{
    "id": "a", "type": "bar", "dataset": "dataset_001",
    "x": {"column": "group"}, "xlabel": "Group", "ylabel": "Response (unit)",
    "y_unit": "unit", "legend": true,
    "series": [{"id": "response", "label": "Response", "column": "mean",
                "rows": [2, 3], "error_column": "sem", "error_definition": "SEM"}]
  }]
}
```

Supported panel types are `bar`, `line`, `scatter`, `box`, and `heatmap`. Use multiple panel objects for multipanel figures. Each series must have stable `id`, `label`, `column`, and explicit `rows`. `transform: {"scale": 0.001, "offset": 0}` is permitted only when required and declared; use the matching displayed unit. A custom series label can be bound with `label_source: {"dataset_id": "dataset_001", "column": "group", "row": 2}`. Significance, sample-size, and error-definition annotations require `sources` and a `type` identifying their meaning. Heatmaps use `rows`, `matrix_columns`, and optionally `row_label_column`; boxplots use one raw-value series per group.

Run:

```bash
python3 "$SKILL_ROOT/scripts/chart_factory.py" \
  --data /app/work/data.json --spec /app/work/chart_spec.json \
  --output /app/output --work /app/work --basename figure
python3 "$SKILL_ROOT/scripts/export.py" \
  --svg /app/output/figure.svg --pdf /app/output/figure.pdf --png /app/output/figure.png \
  --report /app/work/export_report.json --dpi 300
python3 "$SKILL_ROOT/scripts/make_result.py" \
  --case /input/case.json --data /app/work/data.json --output /app/output --work /app/work
```

The renderer reads values from `data.json`, not from numbers embedded in the specification. It saves a minimal editable SVG, PDF/PNG, `figure_spec.json`, `source_data.json`, `mapping.json`, and actual artist readback. The first `make_result.py` call intentionally reports `partial` if validation is still pending.

#### B. Biological schematic or mechanism

Write `/app/work/diagram_spec.json` with `case_id`, `canvas` (`width`, `height`, `title`, `background`), `nodes`, and `edges`. Each node requires `id`, `label`, center `x/y`, `width/height`, shape (`round_rect`, `rect`, `ellipse`, or `diamond`), and `source`. Each edge requires `id`, `from`, `to`, `kind` (`arrow`, `activation`, `inhibition`, or `association`), and `source`; an optional label must also be supported by the cited evidence. Preserve directionality and distinguish inhibition from activation. Do not add a biologically plausible relation that the sources do not establish.

```bash
python3 "$SKILL_ROOT/scripts/diagram_factory.py" \
  --spec /app/work/diagram_spec.json --output /app/output --work /app/work --basename figure
python3 "$SKILL_ROOT/scripts/export.py" \
  --svg /app/output/figure.svg --pdf /app/output/figure.pdf --png /app/output/figure.png \
  --report /app/work/export_report.json --dpi 300
python3 "$SKILL_ROOT/scripts/make_result.py" \
  --case /input/case.json --data /app/work/data.json --output /app/output --work /app/work
```

#### C. Source-preserving SVG edit

Write `/app/work/edit_operations.json` as a list of `set_text`, `set_attribute`, `translate`, or `add_text` operations. Every operation needs a target ID and reason; scientific content changes need a source. ID mutation and unintended ID removal are rejected. Target an existing `tspan` separately rather than flattening structured text.

```bash
python3 "$SKILL_ROOT/scripts/svg_edit.py" \
  --svg /input/path/to/original.svg --operations /app/work/edit_operations.json \
  --output /app/output --work /app/work --basename figure
python3 "$SKILL_ROOT/scripts/export.py" \
  --svg /app/output/figure.svg --pdf /app/output/figure.pdf --png /app/output/figure.png \
  --report /app/work/export_report.json --dpi 300 --allow-raster
python3 "$SKILL_ROOT/scripts/make_result.py" \
  --case /input/case.json --data /app/work/data.json --output /app/output --work /app/work
```

Use `--allow-raster` only when the supplied original already contains a necessary raster layer. It does not make newly rasterized text acceptable.

### Phase 3 — Style and font normalization

Choose `default`, `nature`, `science`, `acs`, or `chinese` in `figure.style`. These presets are reusable layout rules, not claims of current publisher compliance; check task-specific dimensions and current journal instructions when supplied. `figure.style_overrides` may adjust declared YAML values without editing the renderer.

Inspect `/app/work/font_report.json`. The selected CJK chain is based on actual `font-discovery`/Matplotlib/fontconfig results, normally Noto Sans CJK → Source Han Sans → WenQuanYi → platform CJK fonts → DejaVu Sans. If any requested character is uncovered, select an installed font that covers it or use the environment's font-discovery resource; record an unresolved glyph problem as partial. Never replace Chinese labels with pinyin or English merely to hide a missing font.

Refine long labels with explicit wrapping/rotation, then rerender. For diagrams, change coordinates or sizes rather than allowing overlap. For multipanel charts, use stable panel IDs and a common figure grid. Keep all scientific values and mappings unchanged during purely stylistic revisions.

### Phase 4 — Validate, repair, and preserve the best version

Run validation after every substantive revision:

```bash
# Chart: use the compact delivered source snapshot.
python3 "$SKILL_ROOT/scripts/validate.py" \
  --data /app/output/source_data.json --spec /app/output/figure_spec.json \
  --mapping /app/output/mapping.json --render-state /app/output/render_state.json \
  --export-report /app/work/export_report.json --svg /app/output/figure.svg \
  --report /app/work/validation_report.json

# Diagram or SVG edit: omit --spec and use the full ingest registry.
python3 "$SKILL_ROOT/scripts/validate.py" \
  --data /app/work/data.json --mapping /app/output/mapping.json \
  --render-state /app/output/render_state.json --export-report /app/work/export_report.json \
  --svg /app/output/figure.svg --report /app/work/validation_report.json
```

Repair failures in this order:

1. **Scientific entities**: unresolved source path/cell, unsupported significance/sample annotation, or entity mismatch.
2. **Data encoding**: numeric readback mismatch, wrong row/column, error interval mismatch, nonpositive log value, or unannounced scale. Never “fix” this by editing `render_state.json`; regenerate from corrected source mapping.
3. **Legend/annotation**: label order or series-ID mismatch, omitted declared unit, font glyph failure, or missing evidence.
4. **Spatial relationships**: text clipping/overlap, panel collision, node overlap, or node outside canvas.
5. **Editable source/export**: no live text, absent bidirectional mapping, raster substitution, duplicate IDs, missing preview, low dpi, wrong color mode, or nonembedded PDF font.

`render_state.json` is validator input generated by the renderer, not an editable answer file. A numerical or legend repair must change the source specification or renderer input and rerender.

When all checks pass, preserve this version in `/app/work/best/`:

```bash
mkdir -p /app/work/best
cp -a /app/output/. /app/work/best/
cp /app/work/validation_report.json /app/work/export_report.json /app/work/best/
```

Later changes are incremental. If they fail, restore the known best files rather than continuing from a broken draft. Automated validation is not human scientific review.

### Phase 5 — Provenance and final result

Record each actual manual/agent scientific or layout change in `/app/work/change_records.jsonl`, one JSON object per line, with `operation`, `target_id`, `reason`, and `source` where applicable. `svg_edit.py` creates structured records automatically. Do not record unperformed review.

```bash
python3 "$SKILL_ROOT/scripts/provenance.py" \
  --data /app/work/data.json --mapping /app/output/mapping.json \
  --spec /app/output/figure_spec.json --output /app/output --work /app/work --basename figure
```

For diagrams and edits, omit `--spec` unless the relevant reproduction path is explicitly chart-based. If the original contract requires fields beyond the standard payload, write `/app/work/contract_values.json` containing only truthful completed values and add `--contract-values /app/work/contract_values.json` to the final command. Unknown fields otherwise remain `null`, with an explicit limitation.

```bash
python3 "$SKILL_ROOT/scripts/make_result.py" \
  --case /input/case.json --data /app/work/data.json --output /app/output --work /app/work \
  --contract-values /app/work/contract_values.json
```

Do not pass a nonexistent contract-values file; omit that option when no extra fields exist. Status rules are:

- `ok`: editable source, real previews, all declared fields populated, export audit and six checkpoints pass, and no unresolved case-specific gap.
- `partial`: a usable artifact exists but validation, a required field, source evidence, glyphs, or a requested component remains incomplete; `status_reason`, `uncertainty`, and `limitations` identify exactly what is missing.
- `failed`: no usable figure/preview or the case cannot be identified; retain parsed evidence, errors, and change records rather than deleting the attempt.

## Failure handling

- **Missing column/row**: inspect actual headers and row registry; do not fuzzy-match silently. Correct the mapping only when exact evidence supports it.
- **Null/nonfinite value**: retain null in ingestion, exclude only through explicit rows with a recorded reason, or report partial. Never replace with zero.
- **Magnitude anomaly**: confirm unit prefix and declared transform. Values above 1e6 or nonzero values below 1e-6 trigger review warnings.
- **Long label**: wrap or rotate and rerender; do not truncate entity names.
- **Missing font/glyph**: use font discovery and the fallback chain; unresolved missing glyphs prohibit `ok`.
- **PDF without text**: use the recorded OCR fallback and page rendering; flag unresolved OCR uncertainty.
- **Export failure**: retain SVG and the failed export report, try one different available backend, then finalize partial. Do not claim a preview exists.
- **Overlap/clipping**: change the specification layout and rerender; do not conceal labels.
- **Service/tool failure**: save the current result and error, then use remaining budget on a verified best version.

## Final self-check

Use `assets/checklists/six_checkpoints.md`. Confirm that all required output-contract keys occur at the top level of `result.json`, all artifact paths exist, SVG text remains text, source hashes and reproduction commands are recorded, and no example file is represented as a case result. The Skill's own toy/injected-fault test can be rerun with:

```bash
python3 "$SKILL_ROOT/scripts/self_test.py" --output /app/work/skill-self-test
```

That test is development evidence only and must never be copied into a formal case output.
