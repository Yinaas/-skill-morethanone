# Usage and runtime contract

## Trigger and scope

Use this Skill for source-bound experimental apparatus, mechanism/process, material-flow, technical-route, chart-bearing diagram generation, and source-preserving SVG edits. It applies when inputs are `/input/case.json`, `/input/task.md`, and actual source files, especially the `apparatus_and_technical_route` workorder. It does not perform numerical fitting, assess whether an experimental design is advisable, or adapt a manuscript to journal layout.

At evaluation the Skill root is `/skills/weekly-skill`. Work only in `/app/work` and write final artifacts to `/app/output`.

## Four-stage run

Set the root explicitly in the shell:

```bash
SKILL_ROOT=/skills/weekly-skill
python3 "$SKILL_ROOT/resources/scripts/run_pipeline.py" \
  --input /input --work /app/work --output /app/output \
  --case /input/case.json --extract-only
```

This initializes `result.json`, inventories every actual input, records SHA-256 versions, extracts PDF text with layout/page markers, reads text/table formats, and attempts declared OCR only when needed. Warnings are in `material_manifest.json`. Render relevant original PDF pages with `pdf-render-tool` and inspect them when figures, scanned regions, or extraction warnings matter.

Follow `resources/prompts/extract.md` to author `/app/work/ir.json`. Use `resources/ir_schema.json`; all scientific elements require source references. The optional `source_audit` is an independent extraction checklist and should always be populated for nontrivial materials.

Run the full pipeline:

```bash
python3 "$SKILL_ROOT/resources/scripts/run_pipeline.py" \
  --input /input --work /app/work --output /app/output \
  --case /input/case.json --ir /app/work/ir.json
```

If the case declares custom output fields, create `/app/work/contract-values.json` containing only those declared fields and append `--contract-values /app/work/contract-values.json`. The initializer/finalizer retains the original `output_contract` object and every declared field even when the run is partial.

Open `/app/output/preview.png` and follow `resources/prompts/audit.md`. Correct the IR or guarded edit operations and rerun; do not edit status JSON to conceal a failure.

## Source-preserving SVG edit

Create an operations JSON with the actual source hash and sourced operations. The following is a complete **synthetic example** that translates `node-R1` by 10 SVG units; its guard is the SHA-256 of the example SVG in the documented Linux test run. For any other source, compute a fresh guard with `sha256sum`, select an existing target id, and copy the supporting reference from that case's IR.

```json
{
  "original_sha256": "ba3d3b1000592baf959c58f3b96b6da33b176d5afd86bec904ca2d5e25034567",
  "operations": [
    {
      "op": "translate",
      "target_id": "node-R1",
      "dx": 10,
      "dy": 0,
      "reason": "synthetic source-preserving layout edit",
      "source_ref": {"file": "materials.txt", "locator": "line 2, R1 clause", "sha256": "9ff73554977c1be166936dad09fa1764f53ab13b61dce9c84096a13817c79470", "version": "sha256:9ff73554977c1be166936dad09fa1764f53ab13b61dce9c84096a13817c79470", "excerpt": "one jacketed reactor R1"}
    }
  ]
}
```

Supported operations are `update_text`, `set_attribute`, `translate`, and `remove`. The editor rejects stale hashes, missing targets, duplicate targets, unsafe event attributes, and attempts to overwrite the original.

```bash
python3 "$SKILL_ROOT/resources/scripts/edit_svg.py" \
  --source /input/original.svg --operations /app/work/edits.json \
  --output /app/output/diagram.svg --changes /app/output/source_edit_changes.json
python3 "$SKILL_ROOT/resources/scripts/export_diagram.py" \
  --svg /app/output/diagram.svg --outdir /app/output \
  --report /app/output/export_checks.json --dpi 300
```

Build/update the IR to represent the edited figure, run `validate_ir.py` with SVG, manifest, PDF, PNG, and preview arguments, then call `finalize_result.py` with `--change /app/output/source_edit_changes.json`. Never overwrite the input original.

## Output tree

```text
/app/output/
├── result.json
├── diagram.ir.json
├── diagram.svg
├── diagram.layout.json
├── diagram.pdf
├── diagram.png          # 300 dpi, rendered from PDF
├── preview.png          # PDF readback preview
├── material_manifest.json
├── validation.json
└── export_checks.json
```

`result.json` contains `case_id`, original contract and all fields, `status`/`reason`, primary paths, element-level `sources`, `uncertainty`, `change_records`, validation/export results, and output hashes. `success` requires a sourced SVG, passing final validation and exports, all contract fields, and no blocking uncertainty. Otherwise the result is `partial` when editable/structured work exists or `failed` when no sourced figure/IR exists.

## Deterministic interfaces

All scripts use Python standard library plus discovered declared tools. `jsonschema`, `pypdf`, CairoSVG, and PIL are optional accelerators/checkers with explicit fallbacks; missing capabilities are reported. Scripts return nonzero on failure. SVG and IR are deterministic for the same IR and environment. PDF metadata can differ by backend; reproducibility is based on source IR, SVG, hashes, and rerendered content rather than a claim of byte-identical PDFs.
