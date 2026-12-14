# Maintenance

## Version and sources of truth

- Skill implementation: `editable-graphical-abstract`; maintenance/IR version: `2.0.0`; `workorder=graphical_abstract`; `diagram_type=graphical_abstract`.
- Runtime entry point: `resources/scripts/run_pipeline.py`. Schema: `resources/ir_schema.json` (JSON Schema draft 2020-12). Layout and visual semantics: `resources/layout_templates.md` and `resources/glyph_library.md`.
- The actual input material and its SHA-256 manifest are the scientific source of truth. The Agent-authored `figure.ir.json` is the rendering baseline. Keep schema, renderer, validator, exporter, prompts, examples, and documentation synchronized.
- Stable section order, element ids, semantic attributes, layer names, and the 12-file output contract are compatibility surfaces. `result.json` must retain the input `case_id`, the original `output_contract` object, and every declared field.

## Package constraints

All package files must be UTF-8 text with no symlinks. Limits are 50 files, 500 KiB (500 × 1024 bytes) per file, and 2 MiB (2 × 1024 × 1024 bytes) total; these implement the stated 500 KB/2 MB package caps. Do not add formal-case answers, cached generated figures, credentials, environment files, or binary assets.

Run the static checker from the Skill root:

```bash
python3 resources/scripts/check_package.py .
```

Its default expected Skill name is `editable-graphical-abstract`; a concrete public GitHub URL is required unless `--allow-github-placeholder` is explicitly used during local assembly.

## Change rules

- Preserve source-first preflight: no rendering before schema, source hash/version/excerpt/locator, section, endpoint, flow, and audit checks pass.
- Keep the fixed four-panel canvas and honest overflow behavior. Do not introduce automatic scientific rewriting, silent truncation, auto-resize, or unreadable font shrink as a repair.
- New glyphs need sourced semantics, redundant text/marker encoding, exact legend mapping, validator coverage, and synthetic positive/negative tests. An inhibition relation uses a perpendicular terminal bar (`marker: bar`), not color alone.
- Exporters must use declared discovered tools, remove stale outputs, prove a fresh one-page PDF, check embedded text fonts, create a real 300-dpi PNG and independent PDF readback, and fail when evidence is unavailable. `pdffonts=unknown` is never success.
- Optional Python modules remain optional unless runtime declarations change. Do not add network installation or undeclared services.
- Guarded edits must retain the original, verify current hashes and operation sources, write a separate edited SVG and change record, and rerun the complete `--edited --change` pipeline.
- Record only executed test outcomes. Code presence is not test evidence, and coded inspection is not Agent visual inspection.

## Maintenance test set

Use synthetic copies outside the package for destructive tests:

1. Dependency-free compilation of all nine scripts, JSON parsing, and package limits.
2. Synthetic end-to-end run with all 12 outputs and original contract fields.
3. Bad source hash and dangling endpoint preflight failures before SVG creation.
4. Fixed-canvas long-text overflow without truncation or font shrink.
5. Guarded edit hash mismatch and a valid sourced edit/export/validation sequence.
6. Missing export backend and strict font states: pass, non-embedded, failure, and `unknown`.
7. Activation, inhibition-bar, bidirectional, legend, and scoped numeric consistency checks.
8. Three complete runs in fresh work/output directories; compare SVG and `layout_plan.json`, not PDF bytes.
9. Agent source-to-IR/IR-to-source audit and actual `preview.png` visual review.

Scientific correctness and platform gain remain official fixed-case evaluation outcomes, not maintenance assertions.
