# Source-bound Scientific Figures Skill

A deterministic plotting, diagram, source-preserving edit, validation, and export toolkit for agent-run scientific figure cases. The governing agent workflow and runtime contract are in [SKILL.md](SKILL.md).

## Capabilities

- Ingest CSV, TSV, Excel, rectangular JSON, text, PDF, and existing SVG while registering SHA-256 source versions and physical row locations.
- Generate bar, line, scatter, box, heatmap, and multipanel charts without transcribing source numbers into presentation specifications.
- Generate editable biological/scientific node-and-relation SVG diagrams with evidence on every node and edge.
- Apply local SVG text/attribute/translation edits while retaining original IDs and unaffected structure.
- Record element-to-source and source-to-element indexes, actual change records, software versions, and reproduction commands.
- Read back actual Matplotlib artist geometry to verify values and error bars; verify actual legend text and series order.
- Discover fonts, check cmap coverage, render Chinese labels with an installed fallback chain, and retain live SVG text.
- Render or audit PDF/PNG at 300 dpi or higher, inspect color mode and PDF font embedding, and save honest partial results early.
- Apply reusable journal-inspired layout YAML and export presets. These presets do not replace current target-journal instructions.

## File map

- `scripts/ingest.py`: real file parsing, source registry, PDF text/OCR fallback, unified `data.json`.
- `scripts/chart_factory.py`: editable source-bound charts, live SVG, PDF/PNG, mapping and renderer readback.
- `scripts/diagram_factory.py`: sourced scientific entities and relations in editable SVG.
- `scripts/svg_edit.py`: local source-preserving edits with before/after records.
- `scripts/style.py`: style loading, installed-font discovery, glyph coverage, Matplotlib parameters.
- `scripts/validate.py`: six-checkpoint validation using source cells and actual render state.
- `scripts/export.py`: preview rendering, export presets, SVG/PDF/PNG/font/color/dpi audits.
- `scripts/provenance.py`: source versions, artifact hashes, changes, and rerun commands.
- `scripts/make_result.py`: original output-contract preservation and honest `ok`/`partial`/`failed` result.
- `scripts/self_test.py`: synthetic end-to-end, Chinese, diagram/edit, and intentional-fault tests.
- `assets/styles/*.yaml`: reusable default, Nature-inspired, Science-inspired, ACS-inspired, and Chinese layouts.
- `assets/export_presets.yaml`: `publication` and `source_edit` export configurations.
- `assets/checklists/six_checkpoints.md`: review and validation checklist.
- `assets/fonts.md`: font fallback and missing-glyph handling.
- `assets/examples/`: a complete synthetic public interface example, explicitly not a test-case answer.
- `SELF_VALIDATION.md`: mandatory self-check evidence and known limits.

## Runtime and dependency conditions

The intended environment is the challenge's `scientific-python`, `pdf-text-tool`, `pdf-render-tool`, `ocr-tool`, `office-renderer`, and `font-discovery` toolset. No network installation is performed by the scripts.

Required Python packages: Matplotlib, NumPy, PyYAML, Pillow, and lxml. openpyxl is required only for Excel input; fontTools enables independent cmap coverage checks. External commands are discovered rather than assumed:

- `pdftotext` for PDF text; `pdftoppm` for PDF rendering and 300 dpi PNG.
- `tesseract` for OCR fallback when a PDF has no text layer.
- `fc-list` as an additional font-discovery source.
- `pdffonts` for PDF embedding inspection.
- SVG-to-PDF backend, in order: cairosvg if installed, `rsvg-convert`, Inkscape, then LibreOffice. Charts already receive direct Matplotlib PDF/PNG renders, so a separate SVG converter is normally needed only for generic diagrams and edited SVG.

The complete suite was exercised with Python 3.12.4, Matplotlib 3.10.9, NumPy 2.3.2, PyYAML 6.0.2, openpyxl 3.1.5, lxml 6.1.0, Pillow 12.2.0, and fontTools 4.62.1. These are tested versions, not fabricated runtime claims for other environments. Actual case versions are collected by `provenance.py`.

## Calling convention

At case runtime, follow `SKILL.md` rather than invoking renderers with guessed data. The common sequence is:

1. `ingest.py --input /input --work /app/work`.
2. Read actual sources and write a chart/diagram/edit JSON specification with exact evidence references.
3. Render to `/app/output`, audit export, and immediately call `make_result.py`.
4. Refine style and layout, rerun `validate.py`, and repair source mapping rather than editing readback evidence.
5. Run `provenance.py` and final `make_result.py`; supply case-specific contract fields through a truthful JSON object with `--contract-values`.

Example export preset:

```bash
python3 /skills/weekly-skill/scripts/export.py \
  --svg /app/output/figure.svg --pdf /app/output/figure.pdf --png /app/output/figure.png \
  --preset publication --report /app/work/export_report.json
```

For source-preserving edits that inherit a raster layer, use `--preset source_edit`. This permission is recorded and does not allow newly rasterized text.

## Provenance model

Each chart value stores `element_id`, panel/series identity, source `path`, `sha256`, `dataset_id`, `table`, `column`, and `row`. `mapping.json` indexes both directions. Numeric validation reloads each cell and compares it with actual bar height, point offset, heatmap array, boxplot median, or error-bar segment geometry. `render_state.json` is generated evidence and must never be manually repaired.

Diagram sources use file plus page/region/figure/element evidence. Edit records contain operation, target, reason, before/after values, and new evidence when applicable. `provenance.json` records source and artifact hashes and actual interpreter/library versions; automated checks are explicitly distinguished from human scientific review.

## Scope and limitations

- The Skill verifies presentation and provenance; it does not decide whether a statistical test, significance claim, causal mechanism, or experimental design is scientifically valid.
- Biological relations are limited to those specified from actual evidence. The deterministic renderer does not infer mechanisms.
- PDF table extraction is not a universal table-structure recognizer. Complex tables require agent inspection of extracted layout and rendered pages, with unresolved ambiguity reported.
- Raster/PDF originals do not permit truthful claims of original SVG structure preservation. A recreated vector is marked as such.
- Generic overlap detection uses renderer bounding boxes for charts and node boxes for diagrams; it does not replace visual scientific review.
- A style name is not a publisher compliance certification. Dimensions and current journal instructions take precedence.
- Unknown output-contract fields remain null and force `partial` unless populated by truthful case-specific values.

## Verification

Run:

```bash
python3 /skills/weekly-skill/scripts/self_test.py --extended --output /app/work/skill-self-test
```

The test uses only synthetic public examples. It verifies early partial save, six-checkpoint success, deliberate numeric and legend fault detection, original contract fields, failed/partial branches, live text, 300 dpi previews, Chinese font fallback, sourced diagrams, and source-preserving edits. See `SELF_VALIDATION.md` for the recorded results.
