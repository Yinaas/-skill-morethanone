# Validation record

These are local synthetic pipeline tests, not official case results or benchmark scores.

## Executed checks

- `bash examples/run_selftest.sh`: two synthetic figures completed with `status=success`; all contract, case ID, SVG, mapping, legend, redraw, PDF, PNG, and TIFF checks passed.
- Single-column variant: both figures retained 85 mm physical width and passed the export gate.
- Source-preserving SVG edit: existing IDs and coordinates retained; true-text edit completed with `status=success`.
- Unverifiable relation quote: affected relation omitted; remaining figures retained with `status=partial`, uncertainties, and limits.
- Real PDF test: a programmatically generated synthetic PDF was parsed by page and its exact source sentence recovered.
- PPTX order test: presentation relationships resolved `slide2.xml` before `slide1.xml` when that was the actual presentation order.
- Repeated render/export/verify/finalize: all non-log deliverables were byte-identical; PDF creation/modification timestamps were normalized metadata.
- Hash-bound resume: unchanged dependencies skipped a successful stage; changed dependencies invalidate reuse.

## Expected commands

```bash
bash /skills/weekly-skill/examples/run_selftest.sh
python3 /skills/weekly-skill/scripts/final_gate.py
```

When CairoSVG/rsvg/Inkscape, Pillow, PyPDF, and Poppler are available, the example must be `success` and the standalone gate must print `"pass": true`. Without a renderer, the expected honest result is `partial` with editable SVG and explicit export limitations.

No numerical score, official-case accuracy, or judge outcome is asserted.
