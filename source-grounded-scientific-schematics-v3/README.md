# Source-grounded scientific schematics

Executable Skill for mechanism/relationship figures, real-data charts and source-preserving SVG edits. The Agent writes semantic `extraction.json`; scripts compile the single `figure_spec.json`, calculate every coordinate, render layered true-text SVG, export real previews and enforce mechanical checks.

## Run

```bash
python3 scripts/init_run.py
# Agent creates /app/work/extraction.json using SKILL.md.
bash scripts/run_pipeline.sh
python3 scripts/finalize.py
```

Defaults are `/input`, `/app/work`, `/app/output`; local overrides are `SKILL_INPUT`, `SKILL_WORK`, `SKILL_OUTPUT`. No network is used during a case. Route A prefers Graphviz and has a stdlib fallback. Route B requires Matplotlib. Export tries CairoSVG, rsvg-convert and Inkscape before its real Matplotlib layout backend. PDF+PNG are the default exports; TIFF/EPS are opt-in. PDF/table/image support uses declared PyPDF, Poppler, openpyxl and OCR tools. `provenance.json` records input, script, dependency and artifact versions.

## Self-test

```bash
python3 -m py_compile scripts/*.py
bash tests/run_regression.sh
```

The tests are explicitly synthetic and are not benchmark answers. They cover the three-statement pathway, XLSX redraw, combined source edits, extended relation semantics, optional TIFF/EPS, malformed evidence, geometric intersections and DOCX/image limits. `docs/AUDIT.md` gives the evidence-based capability matrix; `docs/VALIDATION.md` records actual results and limitations.

## Maintenance

Change scientific semantics only in `assets/glyph_map.json` together with `build_spec.py`, rendering and `verify.py`. Change chart bindings in `stage2_spec.py` and their Matplotlib renderer together. Never introduce model-authored coordinates or a separately authored legend. Run all three route tests after changes. See `docs/METHOD.md` and `SKILL.md` for commands and degradation limits.

MIT licensed; see `LICENSE`.
