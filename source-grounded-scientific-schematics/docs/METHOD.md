# Method and verifiable gain

## Scientific model before drawing

Each entity and relation is a record with a stable identifier, exact source file, page, locator, verbatim quote, confidence, and verification state. Display labels must occur in their cited quote. Relations are canonicalized only through the controlled vocabulary. The layout consumes this model, so activation, inhibition, containment, and parallelism cannot become arbitrary decorative choices.

## Geometry and editability

Directed relations determine topological ranks; binding and parallel relations share ranks; containment creates nested containers. Stable sorting and barycentric ordering reduce edge crossings. SVG groups separate entities, edges, labels, legends, annotations, axes, and data. Text remains `<text>`, colors/fonts are centralized in `<defs>`, and source identifiers are attached to every key element. Existing SVG edit mode retains target IDs and coordinates and changes only sourced text.

## Data-to-legend invariant

Charts bind original CSV/TSV/XLSX columns to x, y, and series/category channels. The snapshot preserves source values, and provenance records original cell locators. Categories are sorted from the selected rows; legend labels and colors are generated from those categories. Stage 6 compares legend items with observed categories and performs a real synthetic data mutation/re-render under `work/redraw` without altering the formal figure.

## Baseline comparison protocol

A fair comparison uses the same case, source versions, export preset, model, and time budget. The baseline Agent receives no Skill; the treatment Agent receives this Skill. Compare: (1) verified entity/relation precision, (2) direction and containment errors, (3) unsupported labels/numbers, (4) legend-category agreement, (5) editable text/layers and mapping coverage, (6) export pass rate, (7) number of manual correction cycles. Evidence files are `entities.json`, `relations.json`, `mapping.json`, `verification.json`, `export_report.json`, `redraw_selfcheck.json`, and `run.log`. No benchmark score is claimed by this package.

## Failure evidence

A missing quote prevents the affected element from being drawn. Contradictory activation/inhibition records are logged and resolved by confidence, or retained as alternatives when tied. Missing fonts and exporters are recorded with the actual probe result. A case with some usable output is `partial`; a case with no editable SVG is `failed`. Both preserve logs and available intermediates.
