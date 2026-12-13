# Failure catalog and recovery

| Condition | Detection | Required handling |
|---|---|---|
| Material missing/unreadable | Empty input, missing manifest entry, PDF extraction warning | Record `missing_material`; stop scientific extraction or render/OCR the actual file. Do not infer from filename. |
| Component parameter missing | Source has no quantity, size, setpoint, or port detail | Leave attribute empty/null and add nonblocking `missing_parameter`; blocking if the workorder requires it. Never use a typical value. |
| Process description ambiguous | Multiple defensible step orders, branch semantics, or targets | Add `ambiguous_description` with relevant source refs. Avoid unsupported arrows; mark blocking if no usable route remains. |
| Interface conflict | Different sources disagree on port pair or direction; connection and flow endpoints disagree | Coded endpoint/flow check fails. Preserve evidence in `interface_conflict`, resolve only from stronger explicit source, otherwise deliver partial. |
| Dangling/reversed flow | Unknown SVG/IR endpoint, mismatched flow endpoints, bad path | Fix IR from source and rerender. Do not add a destination merely to make the arrow end. |
| Step discontinuity/omission | Main numbers not continuous; source_audit diff | Restore source numbering and coverage. Do not renumber parallel or loop steps into a false main sequence. |
| Legend mismatch | Used, IR legend, and SVG legend style-key sets differ | Add/remove only the incorrect mapping, keeping source semantics; rerun SVG and export. |
| Numeric mismatch | Display text or data point absent/different | Correct target/value/unit/display text from actual data; rerun numeric checks. |
| Font missing/Chinese boxes | Font discovery has no CJK evidence; `pdffonts` fails; preview inspection shows boxes | Select an actually discovered CJK font. If none or embedding fails, disclose export failure/partial; never claim glyph success. |
| Export failure | Backend attempts, missing/empty files, PDF/PNG decode failure | Inspect `export_checks.json`; try the next declared backend through the exporter. Preserve SVG/IR and deliver partial if unresolved. |
| Canvas overflow | data-bbox or route outside viewBox | Enable auto-resize or enlarge required canvas, improve ranks/routes, rerender. Do not merely reduce text until unreadable. |
| Blank render | PNG signature/decode or pixel-variance check fails | Inspect PDF conversion and preview; preserve source and report failed export. |
| Source edit hash mismatch | Original SHA-256 differs from operations guard | Stop the edit, reread the current source, regenerate targeted operations; never overwrite the original. |
| Contract/case mismatch | IR case_id differs; declared output fields missing; unknown values fields | Stop final success, restore exact case id and all original fields, map values only to declared names. |
| Timeout/interruption | Last completed stage in incremental result | Resume from saved manifest/IR/SVG. Status remains honest partial/failed until validation and export actually pass. |

A failure status is changed only by rerunning the responsible script successfully. Human confirmation is recorded only when it actually occurred.
