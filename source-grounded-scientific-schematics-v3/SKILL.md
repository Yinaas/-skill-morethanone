---
name: source-grounded-scientific-schematics
description: Generate and edit source-traceable 科研示意图、机制图、通路图、流程图、scientific diagram、mechanism、pathway、flowchart、figure editing and data-derived figures from real PDF/DOCX/PPTX/text/table/SVG/image inputs. Use for editable_relationship_schematic workorders requiring layered editable SVG, true PDF/PNG previews and evidence. Not for 统计方法选择、海报插画、论文写作、numerical fitting、decorative illustration or experimental-design adjudication.
---

# Source-grounded scientific schematics

Produce executable outputs, not drawing advice. The Agent may write semantic `extraction.json`; it must never write coordinates, SVG documents, paths, or colors. `figure_spec.json` is the sole source for rendering, legends, mappings and checks.

## 30-second command sequence

Run from `/skills/weekly-skill`. Overrides for local tests: `SKILL_INPUT`, `SKILL_WORK`, `SKILL_OUTPUT`.

```bash
python3 scripts/init_run.py
bash scripts/run_pipeline.sh
python3 scripts/finalize.py
```

Between commands 1 and 2, create `/app/work/extraction.json` using the schema below. Command 2 runs validation, spec compilation, routing, layout, rendering, export and mechanical repair. Command 3 always assembles evidence and replaces the initial `in_progress` result with `success|partial|failed`.

Runtime defaults: input `/input`, work `/app/work`, output `/app/output`; fixed seed 1729; no network. SVG/PDF/PNG files are copied incrementally before final JSON.

## Automatic case routing

`init_run.py` writes `route.json`; do not override it without new input evidence.

| Route | Input decision | Required semantic input | Engine |
|---|---|---|---|
| A mechanism/relationship, including `figure03` | Existing SVG absent; PDF/text plus mechanism/pathway wording | Entities and directed/undirected relations with exact quotes | Graphviz `dot`; pure-Python Sugiyama-lite fallback |
| B data chart | Actual CSV/TSV/XLSX and chart request, or table is primary material | One `data_series` binding `data_file/x/y/series`, units and sourced axis labels | Matplotlib with `svg.fonttype='none'`; data-driven legend and redraw |
| C source-preserving edit | Any input SVG | Existing `base_mapping`, exact `target_id`, old/new text and evidence | Parse IDs/layers/text; minimal edit, no coordinate changes |

If routing is `failed`, run `finalize.py`, report the missing readable material, and stop. Do not infer a case from its name alone.

## Extraction contract: the only substantive model task

Use 1–2 calls for extraction, at most one repair call after `validate_spec.py`, and optionally one final self-assessment; maximum 4 calls/case. Put only relevant extracted pages/table rows in prompts. Each response must fit 16384 tokens. All rendering, export, verification and evidence steps use zero model calls.

Write this JSON, not SVG:

```json
{
  "figure": {"id":"figure03","title":{"text":"exact source title","source":{"id":"title1","file":"paper.pdf","page":3,"quote":"exact source title"}}},
  "records": [
    {"id":"A","type":"entity","name":"Exact entity","attributes":{"kind":"protein"},"evidence":{"id":"e1","file":"paper.pdf","page":3,"quote":"Exact entity activates B."},"confidence":0.98},
    {"id":"B","type":"entity","name":"B","attributes":{"kind":"protein"},"evidence":{"id":"e1","file":"paper.pdf","page":3,"quote":"Exact entity activates B."},"confidence":0.98},
    {"id":"r1","type":"relation","name":"activates B","attributes":{},"relation":{"source":"A","target":"B","polarity":"activates"},"evidence":{"id":"e1","file":"paper.pdf","page":3,"quote":"Exact entity activates B."},"confidence":0.98}
  ],
  "uncertainties": []
}
```

Required record fields: `id`, `type(entity|relation|data_series)`, source-exact `name`, `attributes`, `evidence{file,page,quote}` and numeric `confidence`. Relations also require `relation{source,target,polarity}` and may declare `direction`; a declared direction must match the controlled semantics. Use `cell` for table evidence. Numeric attributes require units. `evidence_kind` is `direct|summarized|inferred`; inferred content requires `human_confirmed=true` or is rejected. `uncertainty_status` is `resolved|uncertain|conflicted`. A `normalized_name` absent from evidence also requires human confirmation. Missing values go to `uncertainties`; never guess them.

Route B record:

```json
{"id":"series1","type":"data_series","name":"value","attributes":{"data_file":"data.csv","x":"condition","y":"value","series":"group","unit":"dimensionless","chart_type":"bar"},"evidence":{"id":"c1","file":"data.csv","page":1,"cell":"C1","quote":"value"},"confidence":1.0}
```

Also supply sourced `figure.x_label` and `figure.y_label`. Route C supplies `figure.base_svg`, top-level `edits` and `base_mapping`. Text edits use `{target_id,old_text,new_text,evidence}` and must target true `<text>` nodes. Style edits use `{target_id,old_style,new_style,evidence}` with non-geometric properties only. Relation edits use `{target_id,old_type,new_polarity,evidence}` and support activation/inhibition/binding/upstream glyph changes without moving geometry. Every base-mapped SVG text must occur in its cited source quote.

## Seven executable steps

### 1. Initialize and probe

```bash
python3 scripts/init_run.py
```

Lists all inputs, extracts `case_id/output_contract`, reads `environment/resources.yaml`, probes Graphviz/renderers/PDF tools/fonts/modules, writes `env_summary.json`, performs real PDF/table/OOXML parsing, selects route and immediately writes minimal `output/result.json`.

### 2. Extract and validate semantics

The Agent writes `work/extraction.json`; then run:

```bash
python3 scripts/validate_spec.py
```

On exit 2, correct only `spec_validation.json.issues` with at most one model repair and rerun. Checks cover endpoints, polarity—quote agreement, source-exact names, units, isolated entities, duplicate IDs and actual source quotes.

### 3. Compile the single FigureSpec

```bash
python3 scripts/build_spec.py
```

Compiles extraction into `figure_spec.json`, verifies text sources and chart bindings, records fonts, snapshots chart rows and preserves uncertainties. The IR includes schema/Skill versions, input and extraction hashes, export formats and validation metadata. No geometry is accepted from the Agent. Optional top-level `formats:["tiff","eps"]` requests those exports; default exports are PDF+PNG. `color_space` defaults to RGB.

### 4. Compute layout

```bash
python3 scripts/layout.py
```

A uses left-to-right Graphviz ranks, clusters for `contains` and same-rank groups for `parallel`; DOT/plain outputs are retained. Missing/failed Graphviz invokes `layout_fallback.py`. B computes data geometry and C reads existing geometry without changing it.

### 5. Render, export and incrementally save

```bash
python3 scripts/render.py
python3 scripts/export.py
```

Every figure gets `<g id="layer:nodes|edges|labels|legend|annotations">`, stable IDs, `data-source*`, true `<text>`, editable vector marks and a mapping derived from the same spec. B uses actual Matplotlib SVG and automatic data-driven legends. Exports are real PDF and PNG at requested DPI (≥300); TIFF/EPS are generated only when requested and are independently checked. RGB is the verified backend color space; CMYK/grayscale requests remain noncompliant pending actual conversion.

### 6. Mechanical verify and repair, at most three rounds

```bash
python3 scripts/verify.py
```

Checks XML/IDs/layers, entity presence in both directions, polarity glyph and direction, mapping quotes, legend/category agreement, overlap/overflow, edge–text and edge–unrelated-node intersections, crossing counts, font ≥6 pt, line ≥0.5 pt, actual export reports and output-contract fields. It also reloads a mutated CSV and compares mark geometry. Repair recomputes layout/render/export; software absence is not retried blindly. Residual issues produce `partial` with limits.

### 7. Evidence and final result

```bash
python3 scripts/finalize.py
```

Writes `mapping.json`, `export_report.json`, `change_log.md`, `figure_manifest.md`, `extraction.json`, `figure_spec.json`, `provenance.json`, geometry metrics, `run.log` and `result.json`. Provenance includes input/script/artifact hashes, dependency versions, export parameters and unresolved issues. `case_id` is the first JSON field; every `output_contract` field is merged with the declared value and type. `status=partial|failed` always includes actionable `limits`. Rerun changed downstream stages; checkpoint hashes bind resumes to dependencies.

## Fixed graphical semantics

| Extraction polarity | Required rendering | Mechanical assertion |
|---|---|---|
| `activates` | Solid arrow source→target | `marker-end=url(#arrow)` and source/target orientation |
| `promotes`, `regulates`, `causes`, `upstream_of` | Labeled directed arrow preserving the specific verb | Arrow, direction and exact semantic label |
| `inhibits` | T-shaped flat end source→target | `marker-end=url(#tee)`; arrow is rejected |
| `binds` | Undirected plain line | No arrow marker |
| `phosphorylates` | Arrow plus source-grounded `P` label | Arrow and label mapping |
| `degrades` | Arrow plus `degrades` label | Arrow and label mapping |
| `transports`, `depends_on` | Labeled dashed directed arrow | Arrow, dashed line and label mapping |
| `precedes`, `transforms_to` | Labeled directed sequence/transformation arrow | Source→target order and label |
| `correlates`, `associates_with` | Dotted undirected association line | No arrow; never converted to causation |
| `contains` | Parent cluster nested around children | Container and containment mapping |
| `parallel` | Same-rank aligned boxes | Shared rank, no invented arrow |

Glyph definitions are fixed in `assets/glyph_map.json`; colors come from `assets/palettes.json`. Category count equals legend count. More than eight categories require an explicit facet request or an uncertainty, never an indistinguishable manually added legend.

## Degradation decisions

| Condition | Exact script behavior |
|---|---|
| Graphviz missing/fails | `layout.py` logs the failure and calls `layout_fallback.py`; layout issues remain gated. |
| CairoSVG, rsvg and Inkscape missing | `export.py` uses the real Matplotlib PDF/PNG backend from layout; report names `matplotlib-layout-backend`. |
| All SVG renderers and Matplotlib missing | Preserve SVG and extraction; export fails; finalize as `partial` with installable renderer in limits. |
| Requested font missing | Stage 2 probes `fc-list/fc-match`, selects an actual fallback, records font uncertainty; no font is claimed without verification. |
| PDF extraction fails | Stage 0 tries PyPDF→Poppler→available OCR; unreadable pages produce limits/uncertainties, never invented text. |
| PNG/TIFF/JPEG material supplied | Stage 0 uses Tesseract only when probed; OCR failure or no OCR leaves an explicit issue and no visual scientific inference. |
| CMYK/grayscale requested | Current verified backend remains RGB; export is marked noncompliant and requires real color conversion/manual review. |
| Export/font/DPI/text check fails | Keep real files and `export_report.json`; retry only repairable geometry, otherwise finalize partial. |
| Source quote/entity missing | Validation fails or records high-severity uncertainty; unverified records are not rendered as facts. |
| Contradictory descriptions | Stage 1 records high-severity conflict and alternative relation; do not silently choose a polarity. |
| Data/legend conflict | Stage 2 regenerates legend from actual data, records conflict, and redraw check reloads changed data. |
| Complex SVG transform without full renderer | Source-preserving Matplotlib fallback rejects unverifiable transforms; retain edited SVG and mark partial. |

## Required output

```text
result.json
figures/<case_id>_<figure>.editable.svg
figures/<case_id>_<figure>.pdf
figures/<case_id>_<figure>.png
figures/<case_id>_<figure>.tiff              # only when requested
figures/<case_id>_<figure>.eps               # only when requested
figures/<case_id>_<figure>_data_snapshot.csv # route B
evidence/mapping.json
evidence/export_report.json
evidence/change_log.md
evidence/figure_manifest.md
evidence/extraction.json
evidence/figure_spec.json
evidence/provenance.json
evidence/geometry_metrics.json
evidence/run.log
```

## Self-check

```bash
python3 -m py_compile scripts/*.py
bash tests/run_regression.sh
```

The synthetic three-line example must finish `status=success`; its injected inhibitory-arrow mutation must be detected. The regression suite also covers XLSX redraw, combined edits, extended relations, optional TIFF/EPS, semantic rejection, geometry intersections and DOCX/image limits. Before packaging, verify YAML frontmatter, ≤50 UTF-8 files, each ≤500 KB, total ≤2 MB and zero symlinks. Put the public, anonymous-access GitHub URL on line 1 of root `GITHUB_URL.txt`.

## Known limitations

Mechanical geometry/glyph checks do not establish biological correctness; exact quotes and confidence remain necessary. OCR is unavailable unless declared and does not replace reading image-only scientific content. Matplotlib edit fallback supports untransformed SVG primitives and rejects unverifiable transforms. C edits existing text/style/supported polarity; arbitrary node addition/deletion and rewiring require regeneration from revised extraction. Layered SVG, not native PPTX, is the editable deliverable. CMYK/grayscale conversion requires an actual verified external workflow. Axis tick placement is a rendering choice; bound cell values and semantic marks govern redraw. No benchmark cases, answers, fonts, software or network access are bundled or presumed.
