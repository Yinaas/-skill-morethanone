# Build self-check record

These are local synthetic implementation checks dated 2026-12-14, not formal-case results, baseline comparisons, or platform scores. Earlier implementation evidence is in `/tmp/ga_impl_report.md`; later release checks used the directories listed below.

## Actual results

| Item | Executed result |
|---|---|
| Package contract | `python3 resources/scripts/check_package.py . --allow-github-placeholder` passed after final assembly: 31 UTF-8 text files, 214839 bytes, no symlinks, within 50-file/500-KiB/2-MiB limits. Placeholder allowance was used only because publication was pending. |
| Skill structure | The external `check_skill.py` initially rejected the assembly directory basename `submission`; copying the unchanged package to a temporary directory named `editable-graphical-abstract` resolved that path-name mismatch and the check returned `OK: 31 files, 214839 bytes`. |
| Synthetic end-to-end | `/tmp/ega-final-mUPnmm`: full pipeline and an immediate second finalization both returned `success`. Source preflight, full validation, fresh export and required-output checks passed. Repeated finalization did not duplicate records. |
| Real export | The successful environment used LibreOffice SVG→PDF, Poppler `pdfinfo`/`pdffonts`/`pdftoppm`, and real PDF readback. PDF was one page with embedded/subset Unicode DejaVuSans and UMingCN. PNG was 5004×3441 px with 299.9994-dpi pHYs metadata (300 within rounding), valid decode/CRC and nonblank pixels; independent preview was 2402×1652 px and nonblank. |
| Visual review | The primary Agent opened `/tmp/ega-final-mUPnmm/output/preview.png`. The four panels, real text, chart labels/values, arrow, legend and uncertainty footer were visible without observed clipping, missing glyphs or overlap. This observation concerns only the synthetic example. |
| Three-run determinism | `/tmp/ega-final-mUPnmm`, `/tmp/ega-repeat-HVd7Ht/output-1`, and `/tmp/ega-repeat-HVd7Ht/output-2` all succeeded. All `figure.svg` files had SHA-256 `af1bf9c46866785ffcb3a2da7d04f65bd0e393dd996172d19872ee078595c5ed`; cross-run SVG and `layout_plan.json` `cmp` checks passed. PDF byte identity was not required or claimed. |
| Inhibition terminal bar | A temporary synthetic IR copy set `marker: bar` solely to exercise terminal-bar mechanics. `/tmp/ega-bar-NtTHjm` completed full validation/export. SVG contained two `data-marker="bar"` attributes (connection and legend) and two `url(#bar-material)` uses. Scientific meaning was not inferred from this mechanics test. |
| Strict font gate | The final success run exercised `font_embedding.status=pass`. In `/tmp/ega-font-unknown-nBwMpw`, only the `pdffonts` discovery function was monkeypatched to unavailable while real export tools remained; the exporter exited 1 with `font_embedding.status=unknown`, `export_report.status=fail`, and SVG retained. Unknown therefore cannot produce export success. |
| Bad source preflight | Earlier `/tmp/ga_impl_report.md`: bad claim SHA-256 exited 1 with `status=failed` and `sources.complete_hashes`; no SVG was rendered. |
| Bad endpoint preflight | Earlier report: dangling endpoint `MISSING` exited 1 with `connections.endpoints_interfaces`; no SVG was rendered. |
| Fixed-canvas overflow | Earlier report: a long conclusion exited 1 with a named overflow at claim `CC`; no ellipsis, silent omission or font shrink occurred. |
| Guarded edit | Earlier report: stale original hash was rejected with original retained and no edited output. A valid sourced `update_text` then passed `--edited --change` export/validation; original `figure.svg`, supplemental `figure.edited.svg`, operation provenance and before/after XML were retained. |
| Missing export backend | Earlier report: restricted PATH without declared backends/Poppler yielded `partial`, retained `figure.svg`, recorded every unavailable backend, and created no false PDF/success. |
| Source coverage | Synthetic `sources.json` contained 14 element/claim/data-point/uncertainty mappings with actual material hashes; edited runs additionally retained `edit_operation` mappings. |

CairoSVG, `rsvg-convert`, and Inkscape were unavailable in the recorded environment and appeared as unavailable export attempts. No network installation, formal-case answer, binary package resource, fabricated human confirmation, or benchmark result was added.

## Evaluation boundary

The tests above establish local interface behavior only. Scientific correctness on the three official cases and quality/efficiency/innovation gains relative to the base Agent remain for the platform's same-case evaluation. Additional cross-material scientific cases remain useful maintenance tests, not claimed evidence.
