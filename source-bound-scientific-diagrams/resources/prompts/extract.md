# Extraction prompt template

Read `/input/case.json`, `/input/task.md`, `/app/work/material_manifest.json`, and the actual extracted/rendered materials. Produce `/app/work/ir.json` conforming to `resources/ir_schema.json`.

1. State the requested diagram type and output_contract fields. Read the primary biological sources for figure03-like requests and actual source tables for charts. Do not use a domain label as evidence.
2. Build independent coverage lists before drawing: exact entity names/quantities, source step numbers, interfaces, flow endpoints, numeric labels/units, and required edits. Store them in `source_audit`.
3. For every IR element, copy `file`, `sha256`, and `version` from the manifest. Supply a page/line/row/cell/element locator and a verbatim text excerpt or precise source-object description. A missing source means an `uncertainty` entry, not a new entity or relation.
4. Preserve source numbering and direction. Distinguish main, parallel, loop, and terminate only when supported. Put conflicts in `uncertainty` with all conflicting references.
5. For source-preserving edits, record the original artifact hash and restrict changes to the workorder. Do not silently redraw unrelated elements.
6. Do not perform numerical fitting, judge whether the experimental design is scientifically advisable, or invent benchmark scores.

Return the IR file path and a concise list of unresolved uncertainties. Do not claim rendering or export before those processes actually finish.
