# Graphical-abstract extraction prompt template

Read `/input/case.json`, `/input/task.md`, `/app/work/material_manifest.json`, and the actual extracted materials. Produce `/app/work/ir.json` conforming to `resources/ir_schema.json` with `schema_version=2.0.0`, `workorder=graphical_abstract`, and `diagram_type=graphical_abstract`.

1. Preserve the original `output_contract` fields. Build exactly four sections in this order: `question`, `methods`, `results`, `conclusion`; each occurs once and has `id`, `title`, `claims`, and `element_ids`.
2. Extract source-faithful question/method/result/conclusion claims. Every claim needs a unique `id`, `text`, and complete `source_ref`. Do not turn a generic section title into unsupported scientific content.
3. Retain real entities, connections, steps, flows, legend, data mappings, source audit, and uncertainty. Assign every non-legend element to exactly one section through `element_ids`; never reference a nonexistent id.
4. For every element, claim, data point, and uncertainty reference, copy `file`, `sha256`, and `version` from the manifest. Add an explicit page/line/row/cell/element locator and a verbatim excerpt. Missing evidence creates blocking uncertainty, not invented content.
5. Preserve source numbering, direction, values, units, and significant digits. Record independent expected entity names, step numbers, and numeric labels in `source_audit`.
6. For edits, preserve the original artifact hash and limit changes to sourced operations. Do not invent benchmark scores or claim visual inspection.

Return the IR path and unresolved uncertainties. Do not claim rendering or export before those processes finish.
