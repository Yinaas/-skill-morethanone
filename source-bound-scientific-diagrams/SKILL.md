---
name: source-bound-scientific-diagrams
description: >-
  Generate or edit source-traceable experimental apparatus diagrams, mechanism/process figures, material-flow charts, and technical-route figures from /input/case.json, task.md, and real PDF/text/table/SVG materials. Use for apparatus_and_technical_route workorders requiring layered editable SVG, PDF/300-dpi PNG previews, primary-biological-source or actual-data fidelity, element provenance, and source-preserving edits. Do not use for numerical fitting, judging experimental design soundness, or journal manuscript formatting.
---

# Source-bound scientific diagrams

Convert actual research materials into an editable, reviewable figure through **material extraction → sourced IR → deterministic layout/rendering → coded checks/export**. The IR—not an aesthetic sketch—is the scientific source of truth. Never infer scientific content from filenames, domain labels, or likely apparatus conventions.

## Runtime priorities

1. Read `/input/case.json`, `/input/task.md`, and this Skill's `docs/USAGE.md`. Preserve every original `output_contract` field and the exact `case_id`.
2. Save an honest partial result before lengthy reasoning. Use at most one model pass for IR extraction and one for source/visual review when possible; validation, rendering, export, and hashing are deterministic scripts.
3. Read the real input. PDFs have no assumed answer layer: extract text, render relevant pages, and use OCR only when needed. For figure03-like requests, read the primary biological sources. For charts, use actual source data points.
4. Complete the minimum loop early: IR → SVG → PDF/PNG/readback → validation → `result.json`. Improve layout only after this loop exists. Each stage is saved under `/app/output`; work files belong under `/app/work`.
5. Missing material, ambiguity, and runtime failure are different states. Record them explicitly. Never fabricate data, sources, software state, human confirmation, or baseline scores.

Set the installed root in shell commands:

```bash
SKILL_ROOT=/skills/weekly-skill
```

## 1. Extract and checkpoint

```bash
python3 "$SKILL_ROOT/resources/scripts/run_pipeline.py" \
  --input /input --case /input/case.json \
  --work /app/work --output /app/output --extract-only
```

Read `/app/work/material_manifest.json` and the extracted material files. Every manifest entry has the actual relative file, SHA-256 version, extraction method, and warnings. Inspect rendered source pages where text extraction is incomplete or figures carry relations. Follow `resources/prompts/extract.md`.

## 2. Author the structured IR

Create `/app/work/ir.json` conforming to `resources/ir_schema.json`. Read `resources/glyph_library.md` and `resources/layout_templates.md` before choosing relations and layout.

- `entities[]`: exact names, types, quantities, attributes, ports, and `source_ref`.
- `connections[]`: existing from/to entities, paired ports, interface, direction, optional flow, and `source_ref`.
- `steps[]`: source number, main/parallel/loop/terminate kind, explicit dependencies, inputs/outputs/milestone/termination, and `source_ref`.
- `flows[]`: material/energy/information/waste, style key, anchored ordered path, and `source_ref`.
- `legend[]` and `data_mappings[]`: exact visual mapping, displayed values/units or sourced chart points, and element/data-point sources.
- `source_audit`: independently extracted expected entity names, step numbers, and numeric labels for bidirectional coverage checks.
- `uncertainty[]`: missing parameters, ambiguity, and interface conflicts with evidence and an honest blocking flag.

Every `source_ref` requires manifest-relative `file`, page/line/row/cell/element `locator`, actual `sha256`, `version`, and verbatim excerpt or precise source-object description. Unsupported content belongs in uncertainty, not in the drawing. Do not invent dependency arrows from list order.

Validate before a long layout iteration:

```bash
python3 "$SKILL_ROOT/resources/scripts/validate_ir.py" \
  --ir /app/work/ir.json --manifest /app/work/material_manifest.json \
  --report /app/work/ir.validation.json
```

A nonzero exit requires an IR correction or a disclosed limitation.

## 3. Render or preserve an existing source

For new figures, follow `resources/prompts/layout.md` and run the complete pipeline:

```bash
python3 "$SKILL_ROOT/resources/scripts/run_pipeline.py" \
  --input /input --case /input/case.json \
  --work /app/work --output /app/output --ir /app/work/ir.json
```

If the case declares custom output fields, provide their real values with `--contract-values /app/work/contract-values.json`. Unknown field names are rejected; the original contract object and all declared fields remain in `result.json`.

For an existing SVG edit, do not regenerate unrelated content. Follow `docs/USAGE.md`: create sourced operations guarded by the actual original hash, run `resources/scripts/edit_svg.py`, export the edited source, validate an IR representing the edited figure, and finalize with its change record. Always retain the original. Unsupported Office or geometry edits must be disclosed rather than simulated.

The generated SVG has named background, apparatus/steps, connections, annotations, data, legend, and optional uncertainty layers. It contains real text, semantic ids, stable endpoints, and an IR hash. Automatic ranks handle progression and parallel rows; back edges represent returns/loops. Adaptive canvas expansion is preferred over clipping.

## 4. Audit, export, and deliver

`run_pipeline.py` calls `export_diagram.py` and `validate_ir.py`. The required files are:

```text
/app/output/result.json
/app/output/diagram.ir.json
/app/output/diagram.svg
/app/output/diagram.layout.json
/app/output/diagram.pdf
/app/output/diagram.png       # 300 dpi, rendered from PDF
/app/output/preview.png       # real PDF readback
/app/output/material_manifest.json
/app/output/validation.json
/app/output/export_checks.json
```

The export pipeline discovers an available declared SVG→PDF backend, renders PDF→PNG at exactly 300 dpi, writes PNG resolution metadata, renders the PDF back to `preview.png`, checks PNG decoding/nonblank pixels, and checks PDF font embedding with `pdffonts`. Missing capabilities or failed checks are not reported as success.

Follow `resources/prompts/audit.md`: compare source locators with the IR, inspect the actual preview for CJK glyph loss, overflow, label collisions, arrowheads, and legend/data fidelity, then correct and rerun. Export validity does not establish scientific correctness; native/LLM source review remains required.

`result.json` must contain `case_id`, original `output_contract` and all original fields, `status` and `reason`, primary source/export/preview paths, element-level `sources`, `uncertainty`, `change_records`, validation/export results, and reproducibility hashes. `success` requires passing validation/export and no blocking uncertainty. Saved IR/SVG with unresolved checks is `partial`; no sourced IR/figure is `failed`.

## Exceptions

| Condition | Required response |
|---|---|
| Missing parameter | Leave it unstated; add sourced uncertainty. |
| Ambiguous process or interface conflict | Do not choose silently; cite alternatives and mark blocking when it prevents a valid route. |
| Dangling/reversed connection, missing step, numeric mismatch | Fix from actual source; rerun coded validation. |
| Missing CJK font or unembedded PDF font | Select a discovered font and rerender; otherwise partial with exact check failure. |
| Export failure/blank preview | Preserve IR/SVG, inspect backend attempts, use another declared backend, or deliver partial. |
| Canvas overflow | Enable adaptive resize or enlarge/reroute; never hide overflow by unreadable scaling. |
| Source hash mismatch | Stop stale edit and reread the current source. |

See `docs/FAILURE_MODES.md` for the complete catalog and `docs/LIMITATIONS.md` for method boundaries.

## Reuse and verification

The explicitly synthetic interface example is in `resources/examples/run.md`; it is not a formal case answer or benchmark result. Static package validation:

```bash
python3 "$SKILL_ROOT/resources/scripts/check_package.py" /app/submission
```

Use `docs/VERIFICATION.md` to rerun the synthetic success/failure paths and three fresh-directory repetitions. Quality/efficiency gains are evaluated by the platform's same-case base-Agent/Skill-Agent comparison; do not invent scores. The reusable gain mechanism is independent IR coverage, deterministic layout, source/version binding, guarded editing, and executable six-element/export checks.
