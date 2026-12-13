# Audit prompt template

Audit both source fidelity and rendered output. Export success alone is not scientific validation.

1. Read the original material around every cited locator. Compare names, quantities, ports, from/to direction, step order, parallel/loop semantics, milestone dependencies, values, units, and chart points.
2. Compare `source_audit` with the IR and the SVG. Investigate both missing and extra elements. Confirm that all key sources include file, locator, hash version, and excerpt.
3. Read `validation.json`; every error must be fixed or disclosed as a blocking limitation. Warnings about excerpts, fonts, or OCR require actual inspection.
4. Open `preview.png`, which must be rendered back from the delivered PDF. Check missing CJK glyphs, clipping, crossings, arrowheads, label collisions, legend mapping, and blank charts. The coded checks do not prove visual or scientific correctness.
5. Confirm `result.json` retains every original output_contract field, `case_id`, honest status, sources, uncertainty, change records, export checks, and reproducibility hashes.

Never change a failure status manually. Fix the cause and rerun the relevant script, or deliver a partial result naming the limitation.
