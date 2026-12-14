# Fixed graphical-abstract layout

The schema 2.0.0 renderer has one deterministic template: a fixed single page with four equal panels in reading order `question → methods → results → conclusion`, arranged left-to-right and then top-to-bottom. The IR `sections` array uses that same order. No random positions or automatic page resizing are permitted.

## Section content

- Every section has a stable `id`, display `title`, sourced `claims`, and `element_ids`.
- Every non-legend entity, connection, step, flow, and data mapping is assigned to exactly one section. Claims remain inside their owning panel.
- Entities, steps, flows, relationships, annotations, and claims use deterministic full-width cards. Charts use a fixed-height source-mapped frame. Connection paths attach to the actual rendered entity boxes.
- The global legend and uncertainty region remain below the four panels. Units and values come only from `data_mappings`.

## Overflow and text

Text wraps deterministically using East Asian character widths and real SVG `text`/`tspan` elements. No scientific string is truncated with an ellipsis. If claims, nodes, charts, or titles exceed the fixed panel/canvas, rendering fails and asks for source-faithful editing or a larger explicitly fixed canvas. Fonts never shrink below 10 SVG units to conceal overflow.

`layout_plan.json` records canvas, reading order, panel boxes, claims, nodes, connection points, charts, text boxes, minimum font size, font discovery, and canonical IR hash. It intentionally excludes timestamps and machine-specific output paths so identical IR and environment produce byte-identical SVG and layout JSON.

## Layers and editing

Layers are `layer-background`, `layer-panels`, `layer-apparatus`, `layer-connections`, `layer-annotations`, `layer-data`, `layer-legend`, and optional `layer-uncertainty`. Stable semantic ids include `panel-results`, `claim-CQ`, `node-S`, `connection-CN1`, `chart-D1`, and `legend-L1`.

Use `edit_svg.py` for source-preserving `update_text`, `set_attribute`, `translate`, and `remove` operations. Its original SHA-256 guard rejects stale edits, writes a separate file, retains real tspans, and records before/after XML. Export and validation must be rerun afterward.
