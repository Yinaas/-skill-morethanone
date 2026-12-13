# Glyph and legend specification

Every visible scientific object must correspond to an IR element with `source_ref`. These glyphs encode semantics; they do not supply missing facts.

## Apparatus and entities

- Use a rounded rectangle for an apparatus unit, biological source, sample, or process resource. Put the exact source name first, the type second, and quantity as `× n` only when stated. Distinguish repeated units with source-supported ids such as `R1` and `R2`; never renumber a source silently.
- A small attached rectangle denotes a sensor or controller only when it is a distinct source entity. A port is identified by `entity:port`; its side is a layout choice, its label and pairing are source facts.
- Use a callout with a leader for a local enlargement. The callout must identify the source region and must not introduce geometry or interfaces absent from that region.
- Use chips for scientific entities in step-primary figures. The chip carries the same `data-entity-id` as the IR entity.

## Connections and flows

| Meaning | Default color | Line | Marker |
|---|---|---|---|
| Material | `#2171B5` | solid | one arrow at destination |
| Energy | `#E66101` | dashed | one arrow at destination |
| Information | `#CB181D` | dashed or dotted | one arrow at destination |
| Waste | `#666666` | dotted | arrow to a named waste endpoint |
| Step dependency | `#536878` | solid | arrow from prerequisite to dependent step |

A case may choose other source-supported colors, but the legend, IR, and SVG must use exactly the same `style_key`, color, line style, and marker. Color never carries meaning without a line-style or text redundant encoding.

- Draw a split as one incoming path to an explicit junction and separately sourced outgoing paths. Draw a join conversely. A crossing without a junction is not a connection.
- Draw recycle as a back edge below the ranked nodes, directed to the stated return unit. Do not turn a recycle into a new main-sequence step.
- A waste stream terminates at a sourced waste entity, not at empty canvas. Every connection has existing `from` and `to` endpoints.
- `forward` means IR `from → to`; `bidirectional` is used only when the material explicitly supports both directions. Do not infer flow from spatial proximity.

## Steps and routes

- Main, parallel, loop, and terminate steps use green, amber, purple, and red-tinted fills respectively, always with a textual `kind` or condition.
- Preserve source numbering verbatim. Parallel substeps may use hierarchical numbers such as `2.1`; no automatic renumbering of source content.
- Milestones, inputs, outputs, and termination conditions are text within step nodes or the step panel. Empty fields remain empty.

## Data and annotation

- Numeric labels preserve value, unit, significant digits, and target from `data_mappings`. No unit conversion unless the workorder requests it and both forms remain traceable.
- Bars and line points use only `data[]` values. Axes start at the actual encoded minimum/zero policy in the renderer; values are printed beside points. A chart is not a substitute for an apparatus or route requested by the task.
- Uncertainty is displayed in a separate layer with a concise limitation, not embedded as if it were an observed label.
