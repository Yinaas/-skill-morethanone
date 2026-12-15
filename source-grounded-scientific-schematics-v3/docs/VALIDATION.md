# Validation report

All entries are synthetic internal regressions, not official competition cases. Command: `bash tests/run_regression.sh`. The latest complete run compiled all scripts, passed six unittest cases and passed the standalone pathway/glyph example.

| Test and input | Expected result | Actual result | Status |
|---|---|---|---|
| Python compilation: all `scripts/*.py` and `tests/regression.py` | No syntax/import compilation error | `py_compile` completed | PASS |
| A: three-line pathway, default formats | Success; SVG/PDF/PNG; no unrequested TIFF/EPS; complete evidence | Success, 18 declared artifacts, `evidence_package=true` | PASS |
| A: same input rerun | Identical figure artifact bytes | SVG/PDF/PNG hashes unchanged | PASS |
| A: injected inhibitory arrow | Mechanical `glyph_polarity` rejection | Injection detected; original restored | PASS |
| B: real XLSX with four rows and two groups | True-text chart, `*_data_snapshot.csv`, matching legend, changed-data geometry | Success; `redraw_pass`, `legend_consistent`, `data_snapshots` true | PASS |
| C: text + fill + activation→inhibition edit | Preserve IDs/coordinates, change tee/style/text, log three edits | `text_old`, `shape_old`, `edge_old` preserved; all assertions passed | PASS |
| Extended relations: promote, transport, regulate, cause, precede, correlate, transform, depend | Correct directed/undirected glyphs; transport/correlation dash rules; optional TIFF/EPS | Success; correlation has no arrow and is dashed; TIFF/EPS reopened | PASS |
| Missing quote | `evidence_not_found` | Rejected with the expected issue code | PASS |
| Activation declared undirected | `direction_semantics_mismatch` | Rejected with the expected issue code | PASS |
| Unconfirmed inferred evidence | `unconfirmed_inference` | Rejected with the expected issue code | PASS |
| Activation polarity with a non-activation quote | `polarity_quote_mismatch` | Rejected with the expected issue code | PASS |
| Geometry injection: segment through text and unrelated node | Structured intersection issues and metrics | Both issue codes and nonempty metrics observed | PASS |
| DOCX plus invalid PNG | Extract DOCX sentence; do not invent PNG scientific content | DOCX text extracted; PNG had no pages and explicit issues | PASS |

## Environment and degradation

The current build environment provided Python, Matplotlib, Pillow, PyPDF, openpyxl and Poppler. CairoSVG and Graphviz were absent in this run, so mechanism layout used the included Python fallback and exports used the real Matplotlib backend. TIFF/EPS were generated only in the explicit optional-format test. Earlier local runs separately exercised Graphviz 2.43 and nested containment.

## Unresolved limitations

- No official fixed cases or itemized judge rationales are available; official performance is not claimed.
- Broad PDF/PPTX visual fidelity and arbitrary SVG transforms remain incompletely verified.
- Native editable PPTX output, arbitrary local node addition/deletion and verified CMYK/grayscale conversion are not implemented.
- OCR text does not establish image-only scientific relationships.
- Multi-panel compositions are supported by data structures but not comprehensively regression-tested.

See `docs/AUDIT.md` for baseline evidence, A–E capability classification and corrected defects.
