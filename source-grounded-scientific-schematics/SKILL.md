---
name: source-grounded-scientific-schematics
description: >-
  Create or edit traceable scientific diagrams from actual source materials. Trigger for 科研示意图、机制图、通路图、实验流程图、科学图表编辑、scientific diagram, mechanism, pathway figure, experimental workflow, figure editing, layered SVG, and journal export. Use when entities, relations, hierarchy, legends, editable text, source mapping, or PDF/PNG/TIFF compliance matter. Not for statistical method selection, numerical statistical analysis, poster or artistic illustration, image beautification, manuscript writing, or literature review.
---

# Source-grounded scientific schematic generation and editing

## Purpose and applicability

Build a **source-bound entity–relation model first**, then render it as an editable scientific figure. Use this Skill for mechanism/pathway diagrams, experimental workflows, containment/structure diagrams, source-preserving SVG text edits, and charts whose columns are bound directly to supplied data. Every scientific label, relation, value, unit, axis, and legend item must be traceable to the supplied material or explicitly marked as derived from it.

Do not infer content from a filename, domain label, expected pathway, or visual convention. Do not invent genes, concentrations, time points, units, annotations, software availability, or benchmark results. Do not perform statistical method selection, imputation, manuscript writing, poster design, or artistic illustration.

The installed Skill root is `/skills/weekly-skill`. Runtime inputs are read-only. Use `/app/work` for intermediates and `/app/output` for deliverables. Rendering, verification, and export scripts make **zero model calls** and require no network.

## Input contract

```text
/input/
  case.json                 required: case_id and original output_contract
  task.md                   required when supplied: figure/edit instructions
  environment/resources.yaml  or another declared resources.yaml location
  ...actual source PDFs, tables, text, images, Office files, or SVG...
```

Read `/input/case.json` and `/input/task.md` before interpreting materials. Preserve every original `output_contract` field in the final `result.json`, in addition to `case_id` and the standard fields below. Case-specific filenames in the task are requirements, not evidence of scientific content.

Stage 0 extracts PDF pages with PyPDF or Poppler, table cells from CSV/TSV/XLSX, text from TXT/MD/JSON/YAML/SVG/XML, and OOXML text from DOCX/PPTX. Image-only PDFs use OCR only when the required tools are actually available. Unsupported or failed material is reported; its filename is never used as a substitute for content.

## Mandatory startup sequence

Set deterministic paths and run the first five operations in this order. Stage 0 implements and logs them:

1. `ls -laR /input` — list all inputs, including materials not mentioned in the prompt.
2. Parse `case.json` and `task.md`; extract `case_id` and the complete `output_contract` field list into `/app/work/input_summary.json`.
3. Read the available `environment/resources.yaml` (also accepts `/input/resources.yaml` for local tests).
4. Probe each dependency with `python3 -c "import ..."` and `which ...`; inspect fonts with `fc-list`.
5. Write `/app/work/env_summary.json` with actual availability and fallback decisions before material interpretation.

Exact command:

```bash
export PYTHONDONTWRITEBYTECODE=1
python3 /skills/weekly-skill/scripts/stage0_inputs.py
python3 /skills/weekly-skill/scripts/budget.py status
```

If Stage 0 cannot create `materials.json`, run Stage 7 to preserve the log and a failed result. Do not proceed with imagined extraction.

## Model and time budget

The hard limits are 64 model requests, 900 seconds, and 16384 tokens per response. Keep actual model use to **1–4 calls** when possible. Combine entity, relation, and FigureSpec drafting into one or two responses after reading the extracted material. Suggested model-call ceilings are parsing 9 (15%), extraction 12 (20%), verification 9 (15%), and summary 6 (10%); reserve at least 40% of wall-clock work for rendering/export, which itself uses no model calls.

After each Agent model response used for parsing, extraction, verification, or summary, record its actual count:

```bash
python3 /skills/weekly-skill/scripts/budget.py consume --stage extraction --calls 1
```

Use stage names `parsing`, `extraction`, `verification`, or `summary`. When fewer than two calls or fewer than 20 seconds remain, stop improving and run Stage 7. A stage approaching 80% of its allocation must use the degradation table rather than start another expensive extraction. The budget state is `/app/work/budget.json`.

## Seven-stage pipeline

Every stage writes `/app/work/run.log` and `/app/work/checkpoint_<stage>.json` with status, artifacts, elapsed time, and dependency hashes. Stage artifacts are listed below. If a dependent stage fails, do not execute later dependent stages; run Stage 7 to retain the best available output. For interruption recovery within the **same case workdir**, prefix commands with `SKILL_RESUME=1` to skip stages only when their checkpoint succeeded, artifacts exist, and dependency hashes are unchanged. If a draft or source changed, the affected and downstream stages rerun rather than reusing stale output.

### Stage 0 — Input parsing and environment probe

Run the startup command above. Outputs:

- `work/env_summary.json`, `input_summary.json`, `materials.json`, `budget.json`;
- `work/extracted/*.txt` for extracted pages;
- source SHA-256 hashes and extraction issues.

Read `work/materials.json` and, where needed, the actual source and extracted page files. Confirm that the requested figure identifiers, output formats, dimensions, units, and panel labels come from `task.md`/`case.json`.

### Stage 1 — Entity and relation extraction (实体—关系抽取)

Write `/app/work/entities.draft.json` and `/app/work/relations.draft.json`, then validate:

```bash
python3 /skills/weekly-skill/scripts/stage1_validate.py
```

Entity draft schema:

```json
{"entities": [{"id": "stable_entity_id", "label": "Exact source label", "kind": "protein|compartment|process|other", "confidence": 0.95, "source": {"file": "relative/source.pdf", "page": 2, "locator": "section or sentence", "quote": "Verbatim contiguous source sentence containing the label"}}]}
```

Relation draft schema (关系类型、方向与证据):

```json
{"relations": [{"id": "stable_relation_id", "source": "upstream_or_container_id", "target": "downstream_or_child_id", "type": "activation|inhibition|binding|phosphorylation|localization|contains|parallel|upstream|sequence", "confidence": 0.95, "evidence": {"file": "relative/source.pdf", "page": 2, "locator": "sentence", "quote": "Verbatim sentence supporting this direction and relation"}}]}
```

Use only `references/relation_vocabulary.json`. Activation/upstream/sequence/phosphorylation point source→target; inhibition has a T bar at target; binding is undirected; contains means source container→child target; parallel means peers, not causality; localization is dashed and directed. The validator checks normalized exact quotes, table locators, endpoint validity, relation types, duplicate IDs, and containment cycles. Unverified elements remain in the evidence files but are omitted from rendering and entered in `uncertainties.json`.

For conflicting activation/inhibition statements, record both drafts with their own evidence. The higher-confidence relation wins; equal-confidence alternatives are retained on distinguishable dashed routes and the case remains scientifically flagged for review.

Outputs: `entities.json`, `relations.json`, `uncertainties.stage1.json`, `uncertainties.json`, and `conflicts.json`.

### Stage 2 — FigureSpec and visual-channel binding

Write `/app/work/figure_spec.draft.json`, then run:

```bash
python3 /skills/weekly-skill/scripts/stage2_spec.py
```

Use `figures[]` with `id`, `kind` (`mechanism`, `flow`, `structure`, or `chart`), and `mode` (`generate` or `edit`). Global fields are `preset` (`single_column`, `double_column`, `presentation`), optional `width_mm`, `height_mm`, `dpi`, and `font_family`. See the complete synthetic `examples/agent/figure_spec.draft.json`.

For generated schematics, set `entity_ids` and `relation_ids` to the verified records. `title`, each `annotations[]` item, `x_label`, and `y_label` are objects `{text, source}`, never bare strings. Structural panel labels may cite the task instruction. Every display/edit text string must occur in its cited quote; otherwise it is rejected as unsupported. Omit any title or annotation lacking a source.

For a chart, set:

```json
{"id": "chart01", "kind": "chart", "x_label": {"text": "source label with unit", "source": {}}, "y_label": {"text": "source label with unit", "source": {}}, "chart": {"type": "bar|line|scatter", "data_file": "original/table.csv", "x": "condition", "y": "value", "series": "optional_group", "filters": {"optional_column": ["kept value"]}}}
```

`data_file` must be an original CSV/TSV/XLSX under `/input`; do not supply a manually retyped table. The stage writes a filtered but value-preserving `<case>_<figure>_data.csv` snapshot and cell-level `<figure>_chart_provenance.json`. The x/y/series columns are the visual-channel binding (列→视觉通道). Categories, colors, and legend items are generated from observed data. A conflicting supplied legend is discarded, regenerated from the data, and recorded. More than eight categories require a faceted/grouped specification; the script stops rather than reusing indistinguishable colors.

For source-preserving SVG editing, use:

```json
{"id": "figure03", "kind": "mechanism", "mode": "edit", "base_svg": "relative/original.svg", "edits": [{"target_id": "existing_text_id", "text": "New exact label", "source": {}}], "base_mapping": [{"element_id": "existing_key_id", "element_type": "entity|relation|legend_item|label|axis", "source": {}, "confidence": 1.0}]}
```

Supply `base_mapping` for every existing key/source-annotated element. Editing retains original IDs, coordinates, and groups; it changes only targeted true text and its source attributes. If no editable SVG exists, reconstruct with `mode=generate` rather than claiming a source-preserving edit.

Stage 2 also applies `references/export_presets.json` and performs actual font fallback. Outputs: `figure_spec.json`, chart snapshots/provenance, optional `font_fallback.json`, and legend-conflict records.

### Stage 3 — Semantic layout (层级与布局)

```bash
python3 /skills/weekly-skill/scripts/stage3_layout.py
```

The deterministic layered layout assigns ranks from directed edges, keeps binding/parallel peers on the same rank, nests containment, and uses stable barycentric ordering to reduce crossings. Structure diagrams use containment depth. Orthogonal routes receive deterministic lanes. Charts receive numeric scales, ticks, marks, axes, and legend positions from their bound data. Node overlap, label overlap, crossings, and overflow are reported in `layout.json`; no model call is used.

Inspect `layout.json` issues. If geometry is wrong, revise FigureSpec or source relations and rerun Stages 2–3. Do not manually hide an issue in the exported image.

### Stage 4 — Layered editable SVG rendering

```bash
python3 /skills/weekly-skill/scripts/stage4_render.py
```

The renderer writes `<case_id>_<figure_id>.editable.svg` and immediately copies it to `/app/output/figures`. Later improvements overwrite it atomically. The source contains:

- top-level `layer:entities`, `layer:edges`, `layer:labels`, `layer:legend`, `layer:annotations`, plus chart axes/data layers;
- true `<text>` elements, never text converted to paths and never a bitmap as the main figure;
- IDs `<case>_<type>_<slug>`, except preserved IDs in edit mode;
- `data-source`, `data-source-file`, and `data-source-page` on key elements;
- relation type and endpoint attributes on edges;
- centralized fonts, palette variables, and compatible class rules in `<defs>`.

`mapping.json` links every key element to source, confidence, verification, and optional derivation. A label occurs once in the SVG and can be edited in one place.

### Stage 5 — Export and compliance gate (导出合规门禁)

```bash
python3 /skills/weekly-skill/scripts/stage5_export.py
```

Export each SVG to vector PDF, true raster PNG, and RGB LZW TIFF using the first actually available renderer: CairoSVG → `rsvg-convert` → Inkscape. Do not install or download software during a case run. PNG/TIFF use the requested DPI (300/600 according to preset or task); PDF metadata timestamps are normalized when PyPDF is available.

`export_report.json` records each format, DPI, physical size in mm, font embedding, computed minimum line width in pt, RGB color space, selectable PDF text, overflow, overlap, renderer, pass state, and issues. Missing verification tools produce `null`/issues rather than a fabricated pass. PDF must have pages, embedded fonts, and selectable text; raster output must have real dimensions and DPI metadata; all formats must satisfy geometry and line-width checks.

### Stage 6 — Traceability, legend, redraw, and change verification

```bash
python3 /skills/weekly-skill/scripts/stage6_verify.py
```

This stage parses each SVG and checks that mapping IDs exist in their intended figure and every source-annotated element is mapped. It requires `legend item count == observed data category count` and exact category-label agreement. For each generated chart, it mutates one numeric value in a snapshot under `work/redraw`, reloads that mutated CSV, recomputes layout and SVG, and requires changed data-mark geometry with unchanged data-driven categories. This synthetic mutation is only a self-check and never replaces the formal figure. Non-chart cases explicitly record legend/redraw checks as not applicable.

Outputs: `verification.json`, `redraw_selfcheck.json`, and `change_log.md` with source hashes/versions, visual mappings, conflicts, font decisions, modifications, and human confirmation points. Inspect actual PNGs for visual defects as well as the automatic reports.

### Stage 7 — Output assembly and final gate

```bash
python3 /skills/weekly-skill/scripts/stage7_finalize.py
# Optional standalone audit; returns 1 on failure:
python3 /skills/weekly-skill/scripts/final_gate.py
```

Stage 7 tolerates missing upstream artifacts, preserves partial work, merges all original contract fields, copies evidence and chart snapshots, reopens actual outputs through `final_gate.py`, and writes `result.json`. Exit code 0 means success; 2 means an honest partial/failed result has been saved. Do not convert a partial result to success manually.

## Output directory and fields

```text
/app/output/
  result.json
  figures/
    <case_id>_<figure_id>.editable.svg
    <case_id>_<figure_id>.pdf
    <case_id>_<figure_id>.png
    <case_id>_<figure_id>.tiff
    <case_id>_<chart_id>_data.csv             chart cases
  evidence/
    mapping.json
    export_report.json
    change_log.md
    entities.json
    relations.json
    verification.json
    redraw_selfcheck.json
    <case_id>_<chart_id>_chart_provenance.json
    final_gate.json
    run.log
```

All generated filenames use a `<case_id>_` prefix, no spaces, and safe slug characters. `result.json` starts by preserving every field in the case's original `output_contract`, then supplies:

```json
{"case_id": "...", "status": "success|partial|failed", "artifacts": [{"path": "...", "type": "editable_source|export|preview|evidence", "format": "..."}], "sources": [{"element_id": "...", "source": {"file": "...", "page": 1, "quote": "..."}}], "uncertainties": [{"element": "...", "reason": "...", "severity": "low|medium|high"}], "limits": ["..."], "checks": {"export_pass": true, "legend_consistent": true, "traceability_complete": true, "redraw_pass": true}, "notes": "..."}
```

`limits[]` is mandatory for `partial`: each item states what is missing, why, and which stage/action remains. `failed` still retains `run.log` and any completed intermediates. Mapping rows have `{element_id, element_type, source{file,page,locator,quote}, confidence, verified}`. Chart data snapshots and cell provenance accompany the chart so another user can change data, rerun Stages 2–7, and obtain a synchronized legend.

The final gate checks JSON loading, original contract field presence and declared value types, exact case ID, artifact existence, XML parsing and per-document ID uniqueness, required layers, no embedded raster main image, per-figure mapping IDs, legend consistency, and redraw success. It independently reopens every expected PDF/PNG/TIFF: PDF pages, embedded fonts, and selectable text; PNG dimensions/DPI/mode; TIFF dimensions/DPI/RGB/LZW compression. Export reports must agree with the actual files.

## Degradation and exception decision table

| Condition | Required deterministic action | Result/evidence |
|---|---|---|
| Source or exact quote missing | Do not draw the affected element; record high-severity uncertainty | `partial` if other figures exist; `limits[]` names the missing evidence and rerun step |
| Material cannot be read | Use alternate parser; PDF: PyPDF → Poppler → full-page OCR if available; otherwise declare extraction failure | `materials.json` issues, `run.log`; no filename-based inference |
| Descriptions contradict | Retain both evidence records; higher confidence wins, equal-confidence alternatives use distinguishable dashed routes | `conflicts.json`, uncertainty, change log, human review point |
| Data and supplied legend disagree | Treat original data table as authoritative; regenerate categories/colors/legend | legend-conflict record, mapping, change log |
| Requested font missing | Use an actually installed fallback from export presets | `font_fallback.json`, medium uncertainty, export report |
| SVG export fails | Try CairoSVG → `rsvg-convert` → Inkscape according to probes; if all fail, retain SVG only | export failure issues, `partial`, no fake PDF/PNG |
| Font/DPI/page/text check unavailable or fails | Set the specific check to `null` or false and record the limitation | export report and final gate; never assume compliance |
| Layout crossing, overlap, overflow, or cycle remains | Keep the best editable SVG, report the exact geometry issue; revise FigureSpec if budget permits | `layout.json`, `verification.json`, `limits[]` |
| Model/time reserve reached | Stop optional improvements and jump directly to Stage 7 | budget/run log plus current best output |
| Existing SVG edit target absent | Stop the edit; do not regenerate and call it source-preserving | error log; Stage 7 preserves prior output |

## Preflight checklist

- [ ] `/input` was fully listed; `case_id`, task requirements, and every original contract field were extracted.
- [ ] `resources.yaml` and actual module/tool/font probes are in `env_summary.json`.
- [ ] PDF/table/text content was genuinely extracted; all source hashes and failures are recorded.
- [ ] Every entity label occurs in its quote; every relation has direction, type, endpoints, evidence, and confidence.
- [ ] Activation/inhibition, containment, parallelism, and upstream order follow the controlled vocabulary.
- [ ] FigureSpec uses sourced text; chart data is an original input table with column bindings and cell provenance.
- [ ] Each stage wrote artifacts, a checkpoint, and run-log records; Stage 4 SVG was copied immediately.
- [ ] SVG has true text, required layers, stable IDs, centralized styles, and `data-source` metadata.
- [ ] PDF/PNG/TIFF were actually opened and checked; mapping, legend, redraw, and final gates passed or limitations were stated.
- [ ] `result.json` preserves all original contract fields and uses honest `success`, `partial`, or `failed` status.
- [ ] No network, runtime installation, unreported personal dependency, formal-case answer, or invented score was used.

## Minimal synthetic self-test

The example contains four synthetic pathway statements and four synthetic data rows; it is not an official case. Run:

```bash
bash /skills/weekly-skill/examples/run_selftest.sh
```

Expected with a renderer, Pillow, and Poppler: mechanism and chart SVG/PDF/PNG/TIFF, chart CSV, complete evidence, intentional font-fallback uncertainty, successful redraw, and final `pass=true`. Without a renderer: editable SVG/evidence remain and the status is `partial`. See `examples/README.md` and `examples/illustrative_result.json`.

## Known limitations

- Automatic exact-quote validation establishes textual support, not whether a biological interpretation is complete; scientific judgement remains with the Agent and evaluator.
- The layout engine is deterministic and suitable for small/medium schematics, but dense graphs can retain crossings or require a larger canvas; such issues are reported rather than concealed.
- Chart support is direct-value bar/line/scatter rendering. It deliberately does not compute statistics, fit models, impute missing values, or select statistical methods.
- OCR quality depends on available tools and source resolution. Unsupported image-only content with no OCR remains unavailable.
- Edit mode currently targets existing SVG text. It does not claim to convert path-outlined text or raster figures into faithful editable semantics.
- PDF font and text checks depend on actual Poppler/PyPDF availability. A missing checker is reported as unverified, not as a pass.
