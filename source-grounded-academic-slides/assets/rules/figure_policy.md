# Figure and table evidence rules

## Decision order

1. Match the planned identifier to exactly one parsed caption. Copy the caption as a verbatim excerpt; do not rewrite its numbering, symbols, conditions, or units.
2. Use `mode: original` by default. Crop the source PDF by one-based page and a PDF-point or normalized bounding box. The crop is deck-safe only after the region is checked against the rendered source.
3. Automatic geometry is a review aid, not approval. `needs_region_review=true`, `review_only=true`, or `deck_safe=false` forbids insertion into the deck. Inspect the review PNG, write an explicit `bbox` into the plan, and rerun extraction.
4. Use `mode: redraw` only when every literal is bound to an extracted paper table or a JSON node inside `paper.json`. Prefer zero-based `x_cells` and per-series `cells`, or explicit JSON pointers. Exact scalar membership without coordinates remains uncertain and is not deck-safe.
5. If neither path is available, use `mode: missing`. The deck shows an editable “原图缺失 / source figure unavailable” label and `result.json` records the limitation. Never substitute a placeholder, decorative curve, generated scientific image, or values read by visual guesswork.

## Bitmap and vector figures

A bitmap without a numeric text layer is not a data table. Do not infer coordinates from pixel positions. Both bitmap and vector figures may be cited as original crops; only traceable table/JSON values may be redrawn. OCR output, when separately authorized for reading a scan, still requires source verification and is not automatic permission to redraw.

## Multi-panel and legibility checks

- A crop must contain every panel referenced by its caption or by the slide claim. If the intended subpanel cannot be identified without guesswork, retain the full figure or mark it unresolved.
- Do not crop away panel labels, axis titles, units, legends, scale bars, condition labels, or caption context required to interpret the claim. A caption/label mismatch fails the source audit and semantic review.
- Review at the placed slide size, not only in a zoomed source window. Below 150 effective DPI is flagged for visual review; below 96 effective DPI fails automated layout checks. Upscaling pixels does not make missing labels legible.
- Record source path/hash, source page, crop coordinates, and asset hash. Semantic review must state whether caption and labels support the displayed claim.

## Redraw reproducibility

A successful redraw directory contains `chart_spec.json`, `data.json`, `redraw.py`, and the PNG. The script uses a fixed plotting backend and no random state. Preserve the source table/page/cell locators in the figure report and evidence map. Changing chart type does not permit changing values, error bars, units, or caption meaning.
