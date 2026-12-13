# Deterministic layout templates

The renderer computes positions from the IR. Manual positions are optional; scientific relations never come from coordinates.

## Apparatus structure

Use entities as primary nodes and connections as edges. Topological ranks place upstream units left of downstream units; nodes of equal rank form parallel rows. Ports select the actual edge attachment side. Reverse and cyclic connections route below nodes and are marked as back edges in the layout record. Use an explicit `route` only to avoid collisions or represent a sourced spatial path.

## Numbered process

For an entity-primary composite figure, place the source-numbered step panel below the apparatus. Main numbering is checked against an independent extraction list. For a step-primary process, nodes are steps; only explicit `depends_on` relations create dependency edges. The renderer intentionally does not invent dependencies from list order.

## Material flow

Reuse the apparatus ranks. Assign each connection a sourced `flow_id`; the flow supplies its `style_key`. Splits, joins, recycle, and waste remain explicit IR paths and anchored endpoints. Direction is `from → to`, not an aesthetic choice. Flow and connection endpoints must agree.

## Technical route

Use steps as primary nodes. A stage/step node contains its source number, name, milestone or outputs, and an optional termination condition. `depends_on` establishes progression; parallel dependencies share a rank; loops route backward. Entity chips retain biological or material sources above the route. List-only routes without stated dependencies remain list-only and disclose that progression is unspecified rather than fabricating arrows.

## Canvas and legibility

- Default node size is 190×104 SVG units, horizontal gap 86, vertical gap 64. Text wraps deterministically by approximate East Asian character width and remains real SVG text.
- `auto_resize: true` expands width/height to ranked content, charts, legend, and uncertainty. `false` preserves a required canvas and the overflow check fails if content exceeds it.
- The layout record contains node boxes, edge points, chart boxes, cyclic nodes, canvas, font discovery, and IR hash. The validator checks declared boxes and routes against the canvas.
- Use the smallest legible canvas; do not downscale fonts to hide overflow. Add ranks or height, then rerender and recheck.

## Layers and editing

SVG layers are `layer-background`, `layer-apparatus`, `layer-connections`, `layer-annotations`, `layer-data`, and `layer-legend`, plus `layer-uncertainty` when needed. Element ids are stable and semantic (`node-R1`, `connection-CN1`, `legend-L1`). Do not flatten them into an image.

For an existing SVG, prefer guarded element-level edits in `edit_svg.py` over regenerating the whole figure. Its original hash prevents stale edits and its record preserves before/after XML.
