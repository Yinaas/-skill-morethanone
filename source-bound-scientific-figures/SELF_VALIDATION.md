# Mandatory self-validation report

Validation date: 2026-12-13. All tests used the synthetic public interface example or additional synthetic all-chart-type data. No formal evaluation case, whiteboard, prepared answer, or benchmark score was used.

| # | Required check | Result | Evidence |
|---|---|---|---|
| 1 | Legal triggering frontmatter | PASS | `SKILL.md` has YAML `name: source-bound-scientific-figures` and a description naming data charts, biological diagrams, source-preserving SVG edits, journal styling, CJK fonts, editable export, and provenance. Python/YAML parsing succeeded in the final audit. |
| 2 | Toy end-to-end chain | PASS | `scripts/self_test.py --extended` completed ingest → chart → export → early result → validate → provenance → final result. The toy source cell `mean` at physical CSV row 2 was parsed as 1.2, and six checkpoints passed. |
| 3 | Result contract and status branches | PASS | The final toy result was `ok` and contained `case_id`, `status`, `sources`, `uncertainty`, `change_records`, and every declared contract field. Before validation it was saved as `partial`; an empty-output run returned `failed` with the missing-SVG reason. Unknown fields are retained as null with limitations. |
| 4 | Deliberate numeric and legend faults | PASS | Adding 0.5 to the first actual bar-height readback produced a data-encoding failure against source `mean@2`. Replacing actual legend text with `Wrong series` produced a legend/order failure. The valid renderer state was then restored and passed again. |
| 5 | CJK fallback and garbling prevention | PASS | Runtime discovery selected installed Noto Sans CJK SC/JP followed by other installed fonts. A real Chinese toy chart had no uncovered cmap characters, retained `平均响应` as live SVG text, rendered PDF/PNG, and passed all six checkpoints. |
| 6 | Editable SVG and consistent previews | PASS | SVG contained live text and no raster layer for new figures. PDF had a valid `%PDF` header; PNG metadata was 299.9994 dpi (the standard integer-pixel encoding of 300 dpi) and PDF fonts were embedded. Diagram/edit previews were newly rendered through LibreOffice and `pdftoppm`. |
| 7 | Resource limits and no prepared answers | PASS | The final packaging audit found only UTF-8 text files, no symlinks or caches, each file below 500KB, fewer than 50 files, and total size below 2MB. Examples are explicitly marked synthetic and no formal case outputs are included. Exact counts and hashes are in `FILE_MANIFEST.tsv`. |
| 8 | Documentation completeness | PASS | `README.md` and `SKILL.md` cover purpose, conditions, calls, input/output, dependencies and tested versions, font/template provenance, configuration, failure handling, limitations, and self-checks. Reusable styles, export presets, a six-checkpoint checklist, and a complete labelled minimal example are included. |
| 9 | Executable early-save workflow | PASS | `SKILL.md` Phase 2 gives chart, diagram, and edit commands that call `make_result.py` immediately after first render/export. Phase 4 preserves a passing best version; Phase 5 incrementally finalizes provenance and the original output contract. |

## Additional chart-type verification

A separate synthetic four-panel figure exercised line, scatter, boxplot, and heatmap paths. It produced 20 source-bound elements and 20 numeric readback comparisons, with zero layout warnings, zero uncovered glyphs, and all six checkpoints passing. Heatmap cells and the colorbar use vector geometry rather than embedded raster images.

## Reproduction

```bash
python3 /skills/weekly-skill/scripts/self_test.py \
  --extended --output /app/work/skill-self-test
```

The development run completed with 12/12 checks PASS: ingestion, early partial save, valid chart, numeric fault detection, legend fault detection, final contract, editable/previews, failed branch, font discovery, Chinese fallback, sourced diagram, and source-preserving edit.

## Limits of this evidence

These tests establish software behavior on synthetic interfaces, not scientific correctness on unseen cases or superiority to the base agent. Scientific judgments remain case-specific and are evaluated by the platform. Complex PDF table structures, unavailable fonts, missing previews, and unpopulated contract fields must produce disclosed uncertainty or `partial`, not inferred success.
