# Minimal invocation — synthetic four-section example only

This example demonstrates the implementation interface. It is not a formal case, prepared answer, scientific result, or benchmark result.

## Input

- `case.json`: `case_id=example-synthetic-ga-001` and three illustrative output fields.
- `task.md`: request a question → methods → results → conclusion graphical abstract.
- `materials.txt`: explicit synthetic question, method, result, conclusion, and two invented numeric observations.
- `ir.json`: schema 2.0.0 source-bound IR; every source hash/version/excerpt matches `materials.txt`.
- `contract-values.json`: illustrative values for the declared fields.

## Call

From the Skill root:

```bash
python3 resources/scripts/run_pipeline.py \
  --input resources/examples \
  --case resources/examples/case.json \
  --ir resources/examples/ir.json \
  --contract-values resources/examples/contract-values.json \
  --work /tmp/editable-ga-example-work \
  --output /tmp/editable-ga-example-output
```

A successful run creates `figure.svg`, `figure.pdf`, `figure.png` (300 dpi), a real PDF readback `preview.png`, `inputs_manifest.json`, `layout_plan.json`, `sources.json`, `export_report.json`, `changelog.json`, `validation.json`, `figure.ir.json`, and `result.json` in `/tmp/editable-ga-example-output`. Paths and hashes come from the actual run. Any local export/font/source/layout failure produces an honest `partial` or `failed` result instead of a success claim. No visual inspection is implied by these coded checks.
