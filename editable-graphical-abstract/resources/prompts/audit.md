# Graphical-abstract audit prompt template

Audit source fidelity, fixed layout, and actual exports; export success alone is not scientific validation.

1. Read material around every cited locator. Compare all claim text, entity names/quantities, endpoints, steps, flow direction, values, units, and data-point references.
2. Confirm exactly one question/methods/results/conclusion section, exact reading order, valid element references, and bidirectional IR/SVG coverage. Verify source hash, manifest version, excerpt, and locator for every element, claim, and data point.
3. Read `validation.json` and `export_report.json`. Confirm a fresh single-page PDF, embedded fonts when `pdffonts` exists, 300-dpi decodable nonblank PNG, independent PDF readback preview, dimensions/aspect ratio, minimum font, and canvas bounds.
4. Open `preview.png` when visual review is possible. Check missing glyphs, clipping, collisions, crossings, arrowheads, legend mapping, and charts. Never state that visual inspection occurred if only coded checks ran.
5. Confirm all 12 required output files and that `result.json` retains `case_id`, the original output contract and declared fields, status/reason, primary paths, element sources, uncertainty, change records, export/validation results, and hashes.

Never change failure status manually. Fix the cause and rerun, or deliver partial/failed output naming the limitation.
