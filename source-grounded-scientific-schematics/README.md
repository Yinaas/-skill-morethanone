# Source-grounded scientific schematics

A reusable Agent Skill for traceable mechanism, pathway, experimental-flow, structure, and bound-data chart generation/editing. The runtime package contains only instructions, scripts, controlled vocabularies, presets, templates, and a clearly labeled synthetic example. It contains no official case answers.

## Entry point

Follow `SKILL.md`. The default runtime paths are `/input`, `/app/work`, and `/app/output`; local tests may override them with `SKILL_INPUT`, `SKILL_WORK`, and `SKILL_OUTPUT`.

```bash
python3 /skills/weekly-skill/scripts/stage0_inputs.py
# Agent reads work/materials.json and actual sources, then writes the three drafts.
python3 /skills/weekly-skill/scripts/stage1_validate.py
python3 /skills/weekly-skill/scripts/stage2_spec.py
python3 /skills/weekly-skill/scripts/stage3_layout.py
python3 /skills/weekly-skill/scripts/stage4_render.py
python3 /skills/weekly-skill/scripts/stage5_export.py
python3 /skills/weekly-skill/scripts/stage6_verify.py
python3 /skills/weekly-skill/scripts/stage7_finalize.py
```

## Runtime dependencies

No runtime installation or network access is required or permitted. Stage 0 probes the actual environment and records fallbacks. Python 3 standard-library code performs extraction, validation, layout, SVG generation, and checks. PDF extraction uses PyPDF or Poppler; XLSX uses openpyxl; DOCX/PPTX use direct OOXML parsing; OCR requires Poppler rendering and Tesseract. Export requires one of CairoSVG, `rsvg-convert`, or Inkscape. Pillow writes DPI metadata and TIFF; Poppler or PyPDF verifies PDF pages, and `pdffonts` verifies font embedding.

If a dependency is unavailable, the result states exactly which operation was not performed. SVG is saved before export so renderer failure does not erase the main editable deliverable.

## Reuse

- `references/relation_vocabulary.json`: relation direction, hierarchy, glyphs, and synonyms.
- `references/color_legend.json`: categorical palette and legend consistency rules.
- `references/export_presets.json`: 85/178 mm journal widths, DPI, font, and line-width presets.
- `templates/layered_svg_template.svg`: standard editing layers.
- `scripts/`: deterministic pipeline and independent final gate.
- `examples/`: synthetic minimal input, Agent interface drafts, invocation, and illustrative output.

## Verification and maintenance

Run `bash examples/run_selftest.sh` from any working directory. For a clean environment without an exporter, expect an explicit `partial` result rather than fabricated exports. Changes to relation semantics require updating the vocabulary, renderer, tests, and this documentation together. Changes to output fields must preserve the original runtime `output_contract`; do not hard-code a fixed case schema.

## Known boundary

The Skill does not choose statistical methods, impute missing values, infer biomedical facts from domain priors, write manuscripts, or create artistic posters. Automatic checks establish structural and export properties; scientific interpretation remains subject to source review and the platform judge.
