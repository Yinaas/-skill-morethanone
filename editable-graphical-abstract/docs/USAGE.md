# Usage and runtime contract

## Scope and paths

`editable-graphical-abstract` uses IR `2.0.0` with `workorder=graphical_abstract` and `diagram_type=graphical_abstract`. It creates or edits a source-bound, four-panel graphical abstract. It does not infer scientific facts from filenames, rewrite scientific text automatically, perform visual recognition, fit data, or establish that a source claim is correct.

The installed Skill root is `/skills/weekly-skill`. Unless a runtime path is explicitly shown, paths in these documents are relative to that root.

- Read `/input/case.json`, `/input/task.md`, and every real source material under `/input`.
- Use `/app/work` for extraction, the Agent-authored IR, edit specifications, and intermediate files.
- Write final artifacts to `/app/output`; do not use it as an answer cache.

Scripts orchestrate checks and rendering. The Agent remains responsible for scientific extraction, source-faithful condensation or repair, and visual review.

## Required phases

### Phase 0 — Input inventory

From the Skill root, initialize the result and inventory the actual inputs:

```bash
cd /skills/weekly-skill
python3 resources/scripts/run_pipeline.py \
  --input /input --case /input/case.json \
  --work /app/work --output /app/output --extract-only
```

`extract_materials.py` recursively inventories files, records SHA-256 versions, reads supported UTF-8 text/table formats, and extracts PDF text with page markers. PDF extraction uses `pdftotext`, then `pypdf`, then optional `pdftoppm` + English `tesseract` OCR. Binary or unreadable material is disclosed, not interpreted from its name. Inspect `/app/work/material_manifest.json`, `/app/work/extraction_status.json`, and extraction warnings. The Agent must render and inspect relevant source pages or objects when text extraction is insufficient.

### Phase 1 — Source-bound four-component IR

Following `resources/prompts/extract.md`, the Agent authors `/app/work/ir.json` against `resources/ir_schema.json`. Set `schema_version=2.0.0`, preserve the input `case_id`, and build exactly one each of `question`, `methods`, `results`, and `conclusion`, in that order. Each section has `id`, `title`, `claims`, and `element_ids`.

Every element, claim, and data point requires a complete `source_ref`: input-root-relative `file`, explicit `locator`, material `sha256`, matching `version`, and verbatim `excerpt`. Uncertainty references use the same fields. Preserve names, direction, numbering, values, units, and significant digits. Populate `source_audit.expected_entity_names`, `expected_step_numbers`, and `expected_numeric_labels` independently from the materials. Missing or ambiguous evidence becomes uncertainty, not supplied content.

If the case declares custom output fields, write `/app/work/contract-values.json` containing only those fields and pass it with `--contract-values`. The original `output_contract` object and every declared field remain in `result.json`.

### Phase 2 — Deterministic four-panel layout

Run the full pipeline after the IR is ready:

```bash
cd /skills/weekly-skill
python3 resources/scripts/run_pipeline.py \
  --input /input --case /input/case.json --ir /app/work/ir.json \
  --work /app/work --output /app/output
```

Add `--contract-values /app/work/contract-values.json` when applicable. The pipeline repeats extraction, copies the IR to `figure.ir.json`, and requires source/schema preflight before rendering.

Phase 2 produces `layout_plan.json`: one fixed canvas, four equal panels in reading order `question → methods → results → conclusion` (left-to-right, then top-to-bottom), deterministic cards and charts, actual entity attachment points, a global legend, and an optional uncertainty footer. `auto_resize` must be `false`; positions are not random and page size does not adapt silently. The plan records geometry, text boxes, font discovery, minimum font size, and the canonical IR hash without timestamps or machine-specific output paths.

### Phase 3 — Layered editable SVG

Phase 3 produces `figure.svg` with real SVG `text`/`tspan` content, stable semantic ids, six-digit sRGB source colors, and Inkscape layers `layer-background`, `layer-panels`, `layer-apparatus`, `layer-connections`, `layer-annotations`, `layer-data`, `layer-legend`, and optional `layer-uncertainty`. Long text is wrapped, never ellipsized; rendering fails rather than shrinking below 10 SVG units or exceeding the fixed page. See `resources/layout_templates.md` and `resources/glyph_library.md`.

### Phase 4 — Export checks

The exporter removes stale PDF/PNG/preview files and attempts SVG→PDF in this order: CairoSVG, `rsvg-convert`, Inkscape, then LibreOffice/`soffice` (`office-renderer`). It requires a fresh, valid, exactly one-page PDF. Page count comes from `pdfinfo` or the declared `pypdf` fallback.

`pdffonts` checks real PDF text fonts. Missing `pdffonts` gives `font_embedding.status=unknown`, which cannot yield export or result success; a `pdffonts` error, no detected text fonts, or any non-embedded font also fails. `pdftoppm` renders `figure.png` at 300 dpi and independently reads the PDF back to the lower-resolution `preview.png` at 144 dpi. PNG signature/chunks/CRC, decode, nonblank pixels, pHYs dpi, dimensions, and aspect ratio are checked. These are coded checks, not visual inspection.

### Phase 5 — Bidirectional verification and delivery

The Agent must audit sources→IR and IR→sources, including every claim, entity, endpoint, step, value, unit, and uncertainty. `validate_ir.py` then compares IR↔SVG coverage and semantics, layout bounds, legends/markers, scoped data points, current export hashes, and required outputs. The Agent must open the actual `preview.png` to review clipping, collisions, glyph loss, line ends, legends, and charts; never claim this review when only code ran.

Deliver `result.json` and the available artifacts with an honest `success`, `partial`, or `failed` state. Fix the IR or sourced edit and rerun rather than editing status JSON. Scientific correctness and platform gain remain subject to official fixed-case evaluation.

## Synthetic interface example

The following uses only the invented inputs in `resources/examples`. It is not a formal case, prepared formal answer, scientific result, or benchmark:

```bash
cd /skills/weekly-skill
python3 resources/scripts/run_pipeline.py \
  --input resources/examples \
  --case resources/examples/case.json \
  --ir resources/examples/ir.json \
  --contract-values resources/examples/contract-values.json \
  --work /tmp/editable-ga-example-work \
  --output /tmp/editable-ga-example-output
```

See `resources/examples/run.md`. A local synthetic pass demonstrates only the implementation interface.

## Source-preserving edit order

First generate a fresh, validated `/app/output/figure.svg` with the full command above. Then compute its current SHA-256 and create `/app/work/edits.json` with that value as `original_sha256` and a nonempty `operations` list. Each operation requires `op`, an existing unique `target_id`, `reason`, and a complete current `source_ref`; `update_text`, `set_attribute`, `translate`, and `remove` also require their operation-specific values. Use source evidence for every scientific or layout change.

Run the guarded editor second, writing a separate intermediate SVG and change record:

```bash
cd /skills/weekly-skill
sha256sum /app/output/figure.svg
python3 resources/scripts/edit_svg.py \
  --source /app/output/figure.svg \
  --operations /app/work/edits.json \
  --output /app/work/figure.edited.svg \
  --changes /app/work/source_edit_changes.json \
  --manifest /app/work/material_manifest.json
```

Run the full pipeline third, with the same IR and any original `--contract-values` option:

```bash
python3 resources/scripts/run_pipeline.py \
  --input /input --case /input/case.json --ir /app/work/ir.json \
  --work /app/work --output /app/output \
  --edited --change /app/work/source_edit_changes.json
```

The pipeline regenerates `figure.svg`, verifies the guarded original and edited hashes plus operation source references, copies the edit to supplemental `/app/output/figure.edited.svg`, exports that edited SVG, and validates in `edited` mode. The original `figure.svg` is never overwritten by `edit_svg.py`. A stale hash, failed source verification, missing/duplicate target, unsafe attribute, or identical source/output path rejects the edit. Do not substitute a direct exporter call for this sequence.

## The 12 required success outputs and their fields

A fully successful original run writes exactly these 12 files to `/app/output`. An edited run additionally writes `figure.edited.svg`. Failed or partial runs can lack artifacts; `result.json.required_output_check` reports what is missing.

| File | Required content and principal fields |
|---|---|
| `figure.svg` | Editable vector original. Root `width`, `height`, `viewBox`, `data-case-id`, `data-ir-sha256`, `data-font-family`; metadata for IR hash/schema/workorder/reading order; named layers; semantic element/claim/connection/chart ids; full `data-text` and real tspans. |
| `figure.pdf` | Fresh single-page PDF rendered from the current SVG. Page count, size, hash, backend attempts, and font evidence are recorded in `export_report.json`. |
| `figure.png` | Fresh `pdftoppm` raster of the PDF at 300 dpi, with pHYs metadata; decodable, nonblank, and consistent with PDF/SVG dimensions and aspect ratio. |
| `preview.png` | Independent 144-dpi PDF readback, not a copy of the 300-dpi PNG; decodable and nonblank. |
| `inputs_manifest.json` | Copy of the material manifest: `schema_version`, `input_root`, `materials[]`, `scientific_content_inference_from_filenames`, `notes`. Each material records `material_id`, `file`, `absolute_path`, `sha256`, `version`, `bytes`, `suffix`, `extraction_method`, `text_path`, `page_count`, `warnings`. |
| `layout_plan.json` | `schema_version`, `workorder`, `diagram_type`, `width`, `height`, `canvas`, `fixed_canvas`, `auto_resized`, `reading_order`, `panels`, `nodes`, `connections`, `charts`, `claims`, `text_boxes`, `minimum_font_size`, `font`, `ir_sha256`. |
| `sources.json` | `schema_version`, `case_id`, `status`, normally `ir_sha256`, and `sources[]`. Each mapping has `element_type`, `element_id`, `file`, `locator`, `sha256`, `version`, `excerpt`. Sourced edit operations are added as `element_type=edit_operation`. |
| `export_report.json` | `status`, `source_svg`, `source_sha256`, `requested_dpi`, `stale_outputs_removed`, `color_checks`, `svg_to_pdf`, `pdf`, `pdf_page_checks`, `font_embedding`, `pdf_to_png_300dpi`, `pdf_readback_preview`, `png`, `preview`, `outputs`. Nested records retain commands/attempts, freshness, hashes, dimensions, dpi, font rows, and errors where applicable. |
| `changelog.json` | `schema_version`, `case_id`, `records[]`. Pipeline records contain `change_id`, `action`, `stage`, `status`, optional `process_returncode`, and failure `stderr`; guarded edit records retain mode, source/edited paths and hashes, operations with before/after XML, and source-verification/original-retention evidence. |
| `validation.json` | `status`, `mode` (`preflight`, `full`, `edited`, or an internal-error state), `case_id`, `ir_sha256`, `checks[]`, `error_count`, `warning_count`. Each check has `id`, `status`, `message`, and check-specific evidence. |
| `figure.ir.json` | Exact Agent-authored IR used for the run: `schema_version`, `case_id`, `workorder`, `title`, `diagram_type`, `sections`, `entities`, `connections`, `steps`, `flows`, `legend`, `data_mappings`, `canvas_constraints`, `source_audit`, `uncertainty`, plus optional `source_version`. `resources/ir_schema.json` defines all nested fields. |
| `result.json` | `case_id`, unchanged original `output_contract`, every originally declared contract field, `status`, `reason`, `primary_results`, `primary_artifact`, `sources`, `uncertainty`, `change_records`, `export_checks`, `validation`, `reproducibility_manifest`, `contract_check`, `required_output_check`, `last_completed_stage`. |

`primary_results` points only to existing artifacts and can include `editable_svg`, `original_svg`, `pdf`, `png_300dpi`, `pdf_readback_preview`, `ir`, `inputs_manifest`, `layout_plan`, `element_sources`, `changelog`, `validation_report`, and `export_report`. `reproducibility_manifest` records actual `path`, `bytes`, and `sha256` for those artifacts. `contract_check` contains `original_fields` and `all_original_fields_present`; `required_output_check` contains `required`, `missing_before_result_write`, and `complete`.

Final `success` requires an SVG, passing `full` or `edited` validation, passing export including strict font status, all 12 outputs, all original contract fields, and no blocking uncertainty. An existing SVG with unresolved checks yields `partial`; no SVG yields `failed`. Never promote these states manually.

## Dependencies and reproducibility

Python 3 and the standard library are the baseline. `jsonschema`, `pypdf`, Pillow, and CairoSVG are optional Python capabilities with explicit reduced checks, fallbacks, or unavailable records. External capabilities include Poppler tools (`pdftotext`, `pdfinfo`, `pdffonts`, `pdftoppm`), fontconfig (`fc-match`/`fc-list`), optional `tesseract`, and the declared SVG→PDF backends. There is no silent network installation.

For identical IR and font/layout environment, SVG and `layout_plan.json` are intended to be byte-identical. PDF metadata and bytes can vary by backend and run; do not require byte-identical PDFs. See `docs/VERIFICATION.md`.
