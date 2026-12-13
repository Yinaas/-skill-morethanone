# Minimal invocation — synthetic example only

This example demonstrates the interface. It is not a formal evaluation case, prepared answer, scientific claim, or benchmark result.

## Input

- `case.json`: `case_id=example-synthetic-001` and three illustrative output fields.
- `task.md`: request an apparatus/process figure and disclose the unspecified pipe diameter.
- `materials.txt`: four synthetic entities, two directed flows, two numbered steps, and two synthetic observations.
- `ir.json`: the source-bound IR with actual example-file SHA-256 references.
- `contract-values.json`: illustrative values for the declared fields.

## Call

From the Skill root:

```bash
python3 resources/scripts/run_pipeline.py \
  --input resources/examples \
  --case resources/examples/case.json \
  --ir resources/examples/ir.json \
  --contract-values resources/examples/contract-values.json \
  --work /tmp/source-diagram-example-work \
  --output /tmp/source-diagram-example-output
```

## Illustrative output shape

A successful run returns `/tmp/source-diagram-example-output/result.json` with this shape; paths and hashes come from the actual run:

```json
{
  "case_id": "example-synthetic-001",
  "status": "success",
  "figure_path": "diagram.pdf",
  "editable_source": "diagram.svg",
  "provenance": ["materials.txt: line 2, apparatus"],
  "primary_results": {
    "editable_svg": "/tmp/source-diagram-example-output/diagram.svg",
    "pdf": "/tmp/source-diagram-example-output/diagram.pdf",
    "png_300dpi": "/tmp/source-diagram-example-output/diagram.png",
    "pdf_readback_preview": "/tmp/source-diagram-example-output/preview.png"
  },
  "uncertainty": [
    {"kind": "missing_parameter", "message": "Pipe diameter is not specified and is not drawn"}
  ]
}
```

The snippet is illustrative and intentionally abbreviated. It does not replace the real `sources`, `change_records`, `validation`, `export_checks`, original `output_contract`, or reproducibility manifest. A local export/font failure must instead produce `partial` with the specific limitation.
