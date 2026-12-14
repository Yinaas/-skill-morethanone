# Fixed-layout prompt template

Use only preflight-passed IR as scientific input. The layout is the deterministic four-panel question → methods → results → conclusion template, not an adaptive apparatus or process canvas.

- Keep `canvas_constraints.auto_resize=false` and choose an explicit fixed single-page width/height. All sections, claims, elements, charts, legend, and uncertainty must fit.
- Every used flow style needs one legend entry. Every connection endpoint must be assigned and rendered. Keep values and units in their own data mappings.
- Run `validate_ir.py --preflight` before `render_svg.py`. Rendering must fail rather than truncate long text or shrink below the minimum font.
- Inspect SVG structure and, when available, the actual PDF readback preview. Coded checks are not a substitute for visual review.
- For an existing SVG, use guarded `edit_svg.py`, retain the original, then export and validate the edited figure.

Report layout/edit changes in `changelog.json` and `change_records`. Never alter scientific names, values, relations, numbering, or sources for aesthetic convenience.
