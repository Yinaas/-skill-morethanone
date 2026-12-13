# Layout prompt template

Use the validated IR as the sole scientific input. Choose entity-primary layout for apparatus/material flow and step-primary layout for process/technical route; use composite when both are required.

- Check that every connection has a `flow_id` when flow semantics are required and that every used style has one legend entry. Remove only genuinely unused legend entries; never delete a used scientific relation to satisfy layout.
- Prefer automatic ranks. Add manual positions/routes only to resolve overlap or preserve source-specified geometry. Keep arrow direction unchanged.
- Ensure charts use sourced `data[]`, annotations target the correct entity, and all entities/steps remain visible. Expand an adaptive canvas rather than clipping.
- Run `render_svg.py`, then inspect the SVG structure and actual preview after export. If editing an existing SVG, use `edit_svg.py` and preserve its original.

Report layout changes in `change_records`. Do not alter names, values, connections, numbering, or sources for aesthetic reasons.
