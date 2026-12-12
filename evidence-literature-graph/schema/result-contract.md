# Result contract adapter

`result.json` always contains the built-in fields below and every top-level field named by the actual `case.json.output_contract`. The organizer contract wins for field presence and case-specific shape.

| Built-in field | Meaning |
|---|---|
| `case_id` | Exact case identifier from parsed input |
| `status`, `status_reason` | `success`, `partial`, `undetermined`, or a documented refusal; no silent coercion to success |
| `reading_result` | Counts and actual output artifact paths |
| `sources` | Independent per-paper metadata; root case metadata is primary-only |
| `entities` | Aligned graph nodes with source scope and evidence |
| `relations` | Directed edges with conditions, attribution, strength and evidence |
| `alignment_decisions` | Merge, keep-separate and undetermined decisions with rationale |
| `conflicts` | Homonyms, different scopes, rejected decisions and source conflicts |
| `queries` | Actual query executions, answers, result-subgraph paths and evidence |
| `evidence_index` | Flat owner–source–JATS paragraph–verbatim quote index |
| `uncertainties` | Unreported, unresolved and quarantined items with handoff location |
| `change_records` | Baseline declaration or prior-graph incremental changes |

## Case adaptation

1. Inspect `work/input-inventory.json.output_contract` and `work/contract-values.template.json` immediately after parsing.
2. Let `finalize_result.py` infer common semantic field names such as `entities`, `relations`, `queries`, `evidence_index`, and `report_path`.
3. If the case requires a different field name or nested shape, create `work/contract-values.json` from actual completed results. Only fields present in the original contract are accepted from this adapter.
4. Never write a placeholder as a completed scientific value. If an honest value cannot be produced, use `null` in the adapter, explain the limit, and let the finalizer set `status=partial`.
5. Run `checks/validate_outputs.py`; it checks presence and unresolved `null` separately. A synthetic example is never a substitute for the formal case.

## Evidence invariant

Every substantive node and edge contains one or more evidence objects. Each object has `source_id`, `paragraph_id`, and a contiguous verbatim `quote` from the indexed paragraph. No PDF page is implied. A whitespace-normalized substring check is mandatory but does not by itself establish semantic correctness.
