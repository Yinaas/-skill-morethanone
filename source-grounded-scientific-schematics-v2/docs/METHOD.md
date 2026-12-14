# Method and boundaries

## Single source of truth

The Agent supplies semantic records and literal evidence in `extraction.json`. `validate_spec.py` rejects missing endpoints, unsupported polarity, quote/polarity disagreement, absent units and unverifiable evidence. `build_spec.py` deterministically compiles the final `figure_spec.json`; layout, legends, source mappings, redraw checks and manifests derive from it. Deterministic repair rounds append their history to that spec rather than creating side-channel drawing instructions.

## Geometry without model coordinates

Route A invokes Graphviz `dot` when probing finds it. Node and spline geometry is parsed from `plain` output and mapped into a margin-aware physical canvas. `contains` is compiled into clusters and `parallel` into same-rank groups. If Graphviz is absent or fails, `layout_fallback.py` calls the included pure-Python rank/layout implementation. Route B uses Matplotlib true-text SVG; stable IDs and source attributes are assigned to actual artists before vector post-processing. Route C retains source IDs and coordinates and permits evidence-bound true-text, non-geometric style and supported relation-polarity edits.

## Mechanical assurance

The verifier checks bidirectional entity presence, glyph polarity, relation direction, source quotes, per-figure mappings, data-derived legends, font size, line width, overlap, overflow and output-contract fields. Export checks reopen the actual PDF/PNG/TIFF. Chart redraw mutates a copy of the original CSV, rebuilds its binding and requires semantic mark geometry to change. Up to three repair rounds handle repairable issues; unavailable software and unverifiable transforms remain explicit limits.

## Innovation boundary

The reusable contribution is the binding of semantic evidence, deterministic geometry, editable vector structure and reproducible mechanical checks. It is not a new biological relation taxonomy, a statistical method, a generative image model or a claim of benchmark performance. Mechanical correctness does not replace expert scientific review. The package contains no official-case material or prepared answers.
