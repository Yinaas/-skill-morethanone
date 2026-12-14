---
name: editable-graphical-abstract
description: >-
  Create or source-preservingly edit an editable, single-page scientific graphical abstract (图形摘要、科研绘图、机制图、示意图、论文配图、graphical abstract) from /input/case.json, task.md, and real PDF/text/table/SVG materials. Use for graphical_abstract workorders requiring question→methods→results→conclusion coverage, primary-biological-source and actual-data fidelity, layered SVG, PDF/300-dpi PNG previews, element provenance, and reproducible layout. Do not use for manuscript writing, statistical fitting, experimental-design assessment, or a decorative infographic without source materials.
---

# Editable graphical abstract

Build the figure from **actual materials → source-bound IR → deterministic layout → editable SVG → checked exports → bidirectional audit**. The IR is the scientific source of truth for the drawing; an attractive arrangement is not evidence. Never infer content from filenames, domain labels, or expected mechanisms.

## Scope and runtime priorities

Read `/input/case.json`, `/input/task.md`, `docs/USAGE.md`, and all supplied materials. Work under `/app/work`; deliver under `/app/output`. Preserve the exact `case_id`, original `output_contract` object, and every field it declares. This Skill handles scientific expression, layout, editability, provenance, and export—not paper writing, statistical analysis, or experimental design.

1. Initialize an honest `result.json` before lengthy reasoning. Complete the minimum IR→SVG→PDF/PNG/readback→validation loop early, then improve it incrementally.
2. Prefer one model pass for extraction/IR and one for source/visual review. Use deterministic scripts for validation, layout, rendering, export, and hashing within the 64-request/900-second budget.
3. PDFs have no assumed answer layer. Extract text, render relevant pages, and inspect figures or scanned regions. For figure03-like workorders, read the primary biological sources; for charts, use actual source points.
4. Distinguish missing material, scientific ambiguity, and runtime failure. Never fabricate values, source locators, software status, human confirmation, formal-case outputs, or benchmark scores.

Set `SKILL_ROOT=/skills/weekly-skill`; resource paths below are relative to that root.

## Resource map

| Resource | Purpose |
|---|---|
| `docs/USAGE.md` | Full invocation, edit workflow, dependencies, and output fields. |
| `docs/FAILURE_MODES.md` | Detection, recovery, and recording rules for runtime failures. |
| `docs/LIMITATIONS.md` | Scientific and software boundaries. |
| `docs/VERIFICATION.md` | Synthetic, failure, reproducibility, and fair-comparison procedures. |
| `docs/MAINTENANCE.md` | Version and package-maintenance rules. |
| `resources/ir_schema.json` | JSON Schema 2020-12 for source-bound IR 2.0.0. |
| `resources/prompts/extract.md` | Entity/relation/value/constraint and four-section extraction rules. |
| `resources/prompts/layout.md` | Panel assignment and deterministic layout decisions. |
| `resources/prompts/audit.md` | Source, scientific, SVG, and preview audit. |
| `resources/layout_templates.md` | Fixed grid, typography, layers, and overflow rules. |
| `resources/glyph_library.md` | Entity/relation glyphs, activation arrows, inhibition bars, palettes, and legend encoding. |
| `resources/templates/figure_skeleton.svg` | Generic editable layer skeleton; contains no scientific answer. |
| `resources/export_checklist.json` | Machine-readable export checks loaded into each export report. |
| `resources/scripts/` | Runnable extraction, preflight, rendering, export, guarded edit, finalization, and package checks. |
| `resources/examples/` | Explicitly synthetic minimal interface example, never a formal case. |

## Phase 0 — Inventory and task boundary

**Input:** case, task, and actual material files.  
**Action:** run:

```bash
python3 "$SKILL_ROOT/resources/scripts/run_pipeline.py" \
  --input /input --case /input/case.json \
  --work /app/work --output /app/output --extract-only
```

Identify the requested figure/edit type, required dimensions, formats, color mode, and contract fields. Read `/app/work/material_manifest.json`, `/app/work/extraction_status.json`, and extracted text; inspect original PDF pages or source objects when extraction is incomplete.  
**Output:** `/app/output/inputs_manifest.json`, initial `result.json`, and `changelog.json`.  
**Pass:** every input is inventoried with path, type, size, SHA-256/version, extraction method, and warnings; missing material is explicit.

## Phase 1 — Source extraction and sourced IR

Following `resources/prompts/extract.md`, author `/app/work/ir.json` against `resources/ir_schema.json` with `schema_version=2.0.0`, `workorder=graphical_abstract`, and exactly one each of `question`, `methods`, `results`, and `conclusion`, in that order.

- `sections[].claims`: concise, source-faithful statements for each panel; `element_ids` assign scientific objects to exactly one panel.
- `entities[]`: exact names, types, hierarchy/attributes, quantities and ports. Do not silently resolve aliases or ambiguous candidates.
- `connections[]` and `flows[]`: sourced direction, endpoints, interface and relation kind. Activation uses `marker: arrow`; inhibition uses `marker: bar`; bidirectionality requires evidence. List order alone does not establish causality.
- `steps[]`: source numbering and only stated dependencies. Distinguish main, parallel, loop, and termination only when supported.
- `data_mappings[]`: annotation, bar, or line encoding with actual values, units, conditions, labels, and target. Every point has its own source reference; no interpolation or derived statistic is presented as observed data.
- `legend[]`: one exact `style_key`/color/line/marker mapping per used style. Use redundant text/line encoding rather than red-green opposition.
- `source_audit`: independently extracted expected entity names, step numbers, and numeric labels for two-way coverage checks.
- `uncertainty[]`: candidates, missing values, source conflicts, and whether they block success. Missing numbers remain unstated; show a concise limitation in the uncertainty layer.

Every claim, entity, relation, step, flow, legend, mapping, data point, and uncertainty reference requires `file`, precise page/line/row/cell/element `locator`, actual `sha256`, matching `version`, and verbatim `excerpt` or precise source-object description. If the case has custom output fields, write only their real values to `/app/work/contract-values.json`.

**Output:** source-bound IR and, during preflight, `figure.ir.json` plus `sources.json`.  
**Pass:** schema, hashes, versions, excerpts, section completeness, unique assignments, references, endpoints, and source-audit coverage pass before rendering. Ambiguity is disclosed, not silently chosen.

## Phase 2 — Deterministic panel and layout plan

Run the complete pipeline with the authored IR:

```bash
python3 "$SKILL_ROOT/resources/scripts/run_pipeline.py" \
  --input /input --case /input/case.json --ir /app/work/ir.json \
  --work /app/work --output /app/output
# Append when declared custom fields have real values:
# --contract-values /app/work/contract-values.json
```

The renderer selects the sole fixed template: four equal panels ordered `question → methods → results → conclusion`, left-to-right then top-to-bottom. Claims and assigned elements remain in their own panel; legend and uncertainty occupy the footer. Use `resources/prompts/layout.md` for source-faithful condensation or an explicitly revised fixed canvas when content does not fit.

**Output:** `layout_plan.json` with template/canvas, reading order, panel and content boxes, connection points, charts, text boxes, font discovery, minimum font size, and canonical IR hash.  
**Pass:** all content fits the fixed single page, no panel assignment is missing or duplicated, and the plan contains no random or timestamp-dependent geometry.

## Phase 3 — Render layered editable SVG

**Input:** validated IR and deterministic plan.  
**Action:** the pipeline renders real vector objects; do not replace them with a screenshot or text outlines. Use semantic ids such as `panel-results`, `claim-CQ`, `node-S`, `connection-CN1`, `chart-D1`, and `legend-L1`. Required layers are `layer-background`, `layer-panels`, `layer-apparatus`, `layer-connections`, `layer-annotations`, `layer-data`, `layer-legend`, and optional `layer-uncertainty`.

Text remains real `<text>` with `<tspan>` children and full `data-text`. Arrow endpoints and inhibition bars follow IR direction; line/color/marker styles agree with the legend. Numeric labels and chart geometry derive only from scoped `data_mappings`. Wrap text deterministically; never ellipsize scientific content or shrink below 10 SVG units to conceal overflow.

**Output:** `figure.svg`, with its IR hash embedded.  
**Pass:** unique ids, named layers, real editable text, correct relations/data encoding, and no raster image or clipped content.

### Source-preserving edit

For an existing/generated SVG, do not redraw unrelated content. Compute the current original SHA-256, write sourced operations (`update_text`, `set_attribute`, `translate`, or `remove`) with stable target ids, then run:

```bash
python3 "$SKILL_ROOT/resources/scripts/edit_svg.py" \
  --source /app/output/figure.svg --operations /app/work/edits.json \
  --output /app/work/figure.edited.svg --changes /app/work/source_edit_changes.json \
  --manifest /app/work/material_manifest.json
python3 "$SKILL_ROOT/resources/scripts/run_pipeline.py" \
  --input /input --case /input/case.json --ir /app/work/ir.json \
  --work /app/work --output /app/output \
  --edited --change /app/work/source_edit_changes.json
```

The second command regenerates and verifies the guarded original, exports `figure.edited.svg`, and validates in edited mode. The editor rejects stale hashes, missing/duplicate targets, unsafe attributes, unsupported edits, and source/output identity. Always retain the original and before/after XML. See `docs/USAGE.md` for operation fields and contract-value options.

## Phase 4 — Fresh export and preflight checks

The pipeline removes stale PDF/PNG/preview files before export. It attempts declared SVG→PDF backends in order: CairoSVG, `rsvg-convert`, Inkscape, LibreOffice/`soffice`. It never silently installs software.

| Item | Required specification/check |
|---|---|
| Canvas | Fixed IR `width × height`, one single-page figure; no clipping or automatic page growth. |
| SVG | Layered vector source, real text/tspans, stable ids, sRGB hexadecimal colors. |
| PDF | Fresh valid PDF from current SVG; exactly one page; real text fonts embedded as verified by `pdffonts`. `unknown` font status is not success. |
| PNG | Fresh PDF raster at exactly 300 dpi; valid PNG chunks/CRC and decode, nonblank pixels, pHYs resolution, expected dimensions and aspect ratio. |
| Preview | Independent nonblank 144-dpi `preview.png` rendered back from delivered PDF, not copied from the 300-dpi PNG. |
| Typography | Minimum explicit SVG font 10 units; inspect actual preview for font substitution, CJK glyph loss, overflow, and collisions. |
| Color | Valid sRGB values; legend/data/line encodings agree; meaning remains readable without red-green discrimination. |

**Output:** `figure.pdf`, `figure.png`, `preview.png`, and `export_report.json` containing the loaded checklist, backend attempts, freshness, hashes, dimensions, DPI, font rows, and errors.  
**Pass:** every coded export check passes. Then the Agent must open the real preview; coded export success is not scientific or visual approval.

Repair only the responsible IR text, font, layout box, or sourced edit and rerun the relevant pipeline stage. Do not erase failure evidence or redraw the whole figure manually.

## Phase 5 — Bidirectional audit and delivery

Follow `resources/prompts/audit.md`:

1. **Source→figure:** every must-show claim/entity/relation/step/value/unit and independent `source_audit` item appears in the intended panel; every figure03 biological depiction uses the primary source.
2. **Figure→source:** every visible scientific label, number, relationship, chart point, legend entry, and edit has a current `sources.json` mapping. Extra unsupported content is removed or disclosed, never retained as decoration.
3. **Data↔legend:** values are checked per mapping and point index, not against a global pool of matching numbers; units, labels, line ends, colors and markers agree.
4. **Preview:** inspect clipping, collisions, missing glyphs, crossings, arrowheads/inhibition bars, chart shape and legend. Record actual human confirmation only when it occurred.
5. **Contract:** confirm `case_id`, all original contract fields, status/reason, uncertainty, changes, export/validation reports, and actual artifact hashes.

`success` requires a valid editable SVG, passing full/edited validation and export, all required outputs and contract fields, and no blocking uncertainty. An SVG with unresolved checks is `partial`; no editable figure is `failed`. Partial results name their limits. Never promote status manually.

### Output file contract

| `/app/output/` file | Content |
|---|---|
| `figure.svg` | Original layered editable vector source. Edited runs additionally retain `figure.edited.svg` as the exported edit. |
| `figure.pdf` | Real single-page target export. |
| `figure.png` | Real 300-dpi target export from PDF. |
| `preview.png` | Real lower-resolution PDF readback for inspection. |
| `figure.ir.json` | Exact sourced IR used for rendering and data mappings. |
| `inputs_manifest.json` | Input identity, path/type/size, extraction and SHA-256 versions. |
| `layout_plan.json` | Deterministic panel/geometry/typography plan. |
| `sources.json` | `case_id`, status, IR hash, and element/claim/data-point/edit `sources[]` with file, locator, hash, version, excerpt. |
| `export_report.json` | Checklist and actual backend/export/font/DPI/readback results. |
| `changelog.json` | Stage records and guarded source-edit before/after records; no invented human approval. |
| `validation.json` | Preflight/full/edited checks, errors, warnings, IR hash and case id. |
| `result.json` | Input id, primary results, source locations, honest status/reason, uncertainty, change records, validation/export results, reproducibility hashes, original `output_contract` and all declared fields. |

## Exception handling

| Condition | Detection signal | Required disposition and record |
|---|---|---|
| Material missing/unreadable | Missing file/manifest entry or extraction failure | Mark `missing_material`; do not infer from labels. Deliver structured failed/partial state and available manifest. |
| Required value absent | No sourced value/unit/condition | Leave value unstated, display sourced limitation in uncertainty layer, set blocking when required; record in `result.json`. |
| Entity/relation ambiguity | Competing names, candidates, directions or conflicting sources | List candidates and evidence; do not silently choose. Block if no valid figure route remains. |
| Text/panel overflow | Renderer fit check or preview collision | Use existing wrapping; source-faithfully condense or explicitly enlarge fixed canvas, then rerender. Never ellipsize or hide text. |
| Font missing/unembedded | Discovery warning, `pdffonts` fail/unknown, preview glyph loss | Select an actually discovered fallback and rerender; otherwise partial with exact font status. |
| Canvas/route overflow | Bounds/route validation | Correct local layout/canvas and rerun; do not use unreadable scaling. |
| Numeric/legend mismatch | Scoped point or style/marker check | Correct only the inconsistent mapping/legend from actual source; rerun validation. |
| Export/blank readback failure | Backend attempts, stale/freshness, decode/pixel checks | Try next declared backend; retain IR/SVG and report `partial` if unresolved. |
| Stale source edit | Original SHA-256 mismatch | Stop edit, reread current source, create new guarded operations; never overwrite original. |
| Timeout/interruption | Last completed stage in result/changelog | Resume from saved manifest/IR/SVG; retain honest partial/failed status until checks really pass. |

See `docs/FAILURE_MODES.md` for the complete catalog.

## Determinism and verifiable gain over a base Agent

- Use one fixed template and section order; sort claims/elements by stable ids, prohibit random seeds/positions, timestamps and answer caches in SVG/layout. `auto_resize=false`.
- Bind every visible scientific element to a source hash/version and independent coverage list; a direct-draw base Agent has no equivalent coded provenance gate.
- Map data to visual channels in the IR and validate scoped values plus legend color/line/marker consistency; this prevents legend/data drift.
- Render and export deterministically, with preflight overflow/font/DPI/readback checks; this avoids unverified cross-software copying and full redraws.
- Preserve IR, sources, layout, guarded edit operations, changelog and hashes so another reviewer can reproduce and diff the result.

These are mechanisms to be tested, not claimed score improvements. Quality/efficiency/innovation gains and fair base-Agent comparisons come only from the platform's same-case, same-model/harness repetitions. Local synthetic passes are interface evidence, not benchmark evidence.

## Delivery self-check

- [ ] Real case/task/materials were read; figure03 and charts use the required primary sources/data.
- [ ] Four sections are complete, sourced, and read in the required order; aliases and relations were checked against source context.
- [ ] Every figure number/label maps bidirectionally to `sources.json`; all must-show items appear.
- [ ] SVG is layered, semantically named, text-editable, and free of rasterized/outline-only text.
- [ ] Same IR/environment reproduces SVG and `layout_plan.json`; no uncontrolled randomness or prepared answer cache.
- [ ] Legend, units, values, activation/inhibition line ends and data mappings agree; uncertainty remains visible.
- [ ] PDF/PNG/preview are fresh real exports; PDF is one page with embedded fonts and PNG is 300 dpi.
- [ ] Actual preview was inspected; any uninspected or failed item remains disclosed.
- [ ] All output files, original contract fields, `case_id`, status/reason, changes and hashes are present and truthful.
- [ ] Package has at most 50 UTF-8 text files, ≤500 KB each, ≤2 MB total, and no symlinks.

## Minimal invocation — synthetic example only

The invented input in `resources/examples/` contains an explicit synthetic question, method, two observations, conclusion, case contract, and matching IR. Run:

```bash
python3 "$SKILL_ROOT/resources/scripts/run_pipeline.py" \
  --input "$SKILL_ROOT/resources/examples" \
  --case "$SKILL_ROOT/resources/examples/case.json" \
  --ir "$SKILL_ROOT/resources/examples/ir.json" \
  --contract-values "$SKILL_ROOT/resources/examples/contract-values.json" \
  --work /tmp/editable-ga-example-work \
  --output /tmp/editable-ga-example-output
```

**Illustrative output shape, not a formal result or score:**

```json
{
  "case_id": "example-synthetic-ga-001",
  "status": "success only if actual source/layout/export checks pass",
  "primary_artifact": "/tmp/editable-ga-example-output/figure.pdf",
  "output_contract": "the original example object is retained, not this string"
}
```

Inspect the generated files and `preview.png`; do not copy this schematic JSON as a run result. Full input/output explanation is in `resources/examples/run.md`.

## Limitations and maintenance

The conservative interpretation is that fixed-canvas scientific fidelity takes precedence over decorative density: overflow fails rather than truncating or silently resizing. Automatic checks establish internal consistency, not the truth of a source claim; native/LLM source review remains required. OCR and multi-column reading order can be incomplete. Dense mechanisms may need source-faithful condensation or a larger explicitly fixed canvas. Guarded editing supports only the four declared operations; unsupported Office/geometry edits must be disclosed. Export availability depends on declared local tools, and unavailable font/readback checks cannot be called successful.

Skill/IR version: `2.0.0`. Maintain schema, renderer, prompts, and docs together. Validate with `python3 resources/scripts/check_package.py /app/submission` and the actual synthetic/failure/repetition procedures in `docs/VERIFICATION.md`. Do not add credentials, formal cases, prepared formal outputs, caches, binary resources, or invented evaluation results.
