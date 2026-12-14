# Source-grounded scientific schematics

Executable Skill for mechanism/relationship figures, real-data charts and source-preserving SVG edits. The Agent writes semantic `extraction.json`; scripts compile the single `figure_spec.json`, calculate every coordinate, render layered true-text SVG, export real previews and enforce mechanical checks.

## Run

```bash
python3 scripts/init_run.py
# Agent creates /app/work/extraction.json using SKILL.md.
bash scripts/run_pipeline.sh
python3 scripts/finalize.py
```

Defaults are `/input`, `/app/work`, `/app/output`; local overrides are `SKILL_INPUT`, `SKILL_WORK`, `SKILL_OUTPUT`. No network is used during a case. Route A prefers Graphviz and has a stdlib fallback. Route B requires Matplotlib. Export tries CairoSVG, rsvg-convert and Inkscape before its real Matplotlib layout backend. Optional PDF/table support uses declared PyPDF, Poppler, openpyxl and OCR tools.

## Self-test

```bash
python3 -m py_compile scripts/*.py
bash examples/run_selftest.sh
```

The example is explicitly synthetic and is not a benchmark answer. It tests a three-statement pathway and rejects an injected activation arrow on an inhibitory relation. `docs/VALIDATION.md` records additional chart, edit, nesting, fallback and determinism tests.

## Maintenance

Change scientific semantics only in `assets/glyph_map.json` together with `build_spec.py`, rendering and `verify.py`. Change chart bindings in `stage2_spec.py` and their Matplotlib renderer together. Never introduce model-authored coordinates or a separately authored legend. Run all three route tests after changes. See `docs/METHOD.md` and `SKILL.md` for commands and degradation limits.

MIT licensed; see `LICENSE`.
