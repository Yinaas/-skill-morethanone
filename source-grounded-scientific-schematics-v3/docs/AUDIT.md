# Repository audit and optimization record

Audit baseline: local `main` at `a3d7d8a`, corresponding to GitHub v2 before this revision. The conclusions below are based on executable files, not only `SKILL.md`. All tests are synthetic internal regressions, not official cases.

## Entry and technology stack

- Entry: `SKILL.md` → `scripts/init_run.py` → Agent `extraction.json` → `scripts/run_pipeline.sh` → `scripts/finalize.py`.
- Intermediate representation: `stage2_spec.py` writes `figure_spec.json`; `build_spec.py` compiles semantic extraction and `assets/glyph_map.json` into it.
- Parsing: `stage0_inputs.py` uses PyPDF/Poppler, OOXML ZIP/XML, CSV, openpyxl and probed Tesseract.
- Geometry: `layout.py` uses Graphviz; `stage3_layout.py` supplies the stdlib fallback. Charts use Matplotlib in `render.py`.
- Source/editing/export: `stage4_render.py`, `stage5_export.py`, `matplotlib_backend.py`.
- Verification: `validate_spec.py`, `verify.py`, `stage6_verify.py`, `final_gate.py`.

## Capability matrix

| Class | Capability | Code and verification evidence |
|---|---|---|
| A | Real PDF/text/table/OOXML extraction with explicit failure records | `stage0_inputs.py`; PDF/PPTX were exercised in earlier local tests, DOCX and XLSX are covered by `tests/regression.py`. |
| A | A/B/C routing and deterministic execution | `init_run.py:detect_route`, `run_pipeline.sh`; pathway, XLSX chart and SVG-edit integration tests. |
| A | Editable layered SVG, true text and stable IDs | `stage4_render.py`, `render.py`; final gate rejects raster images and missing layers. |
| A | Entity/relation IR, source quotes and per-element mapping | `validate_spec.py`, `stage1_validate.py`, `build_spec.py`; bidirectional entity and mapping checks in `verify.py`. |
| A | Graphviz and pure-Python layout; Matplotlib data charts | `layout.py`, `stage3_layout.py`, `render.py`; integration tests cover mechanisms, charts, containment and redraw. |
| A | Text, non-geometric style and relation-polarity edits preserving IDs/coordinates | `stage2_spec.py`, `stage4_render.py`; combined edit regression checks all three modifications and the change log. |
| A | Real PDF/PNG plus optional TIFF/EPS export and independent reopening | `stage5_export.py`, `final_gate.py`; optional-format regression checks actual files. |
| A | Data-driven legends and changed-data redraw | `stage2_spec.py:bind_chart`, `stage6_verify.py`; XLSX regression asserts both. |
| A | Provenance and required evidence package | `finalize.py:build_provenance`, `stage7_finalize.py`; final gate requires mapping, manifest, extraction, FigureSpec, provenance and logs. |
| B | Complex real-world PDF layouts and PPTX reading order | Implementations exist in `stage0_inputs.py`; official materials are unavailable, so broad fidelity is not claimed. |
| B | Complex SVG with arbitrary transforms | Full renderer can handle more cases, but the Matplotlib edit fallback intentionally rejects unverifiable transforms. |
| B | Multi-panel/multi-figure scientific compositions | Data structures allow multiple figures, but the regression suite focuses on one figure per route. |
| D | Local addition/deletion of arbitrary nodes and rewiring while preserving all other geometry | Not implemented. Current C route edits existing text/style/supported polarity; substantive graph changes require regeneration from revised extraction. |
| D | Native PPTX editable output | Not implemented; layered SVG is the editable source. PPTX is accepted only as input material. |
| D | Verified CMYK or grayscale publishing conversion | Not implemented. Requests are detected and reported as noncompliant instead of being mislabeled RGB success. |
| D | Scientific interpretation of image-only content without OCR or a full source renderer | Not implemented and not inferred. Image OCR is limited to declared Tesseract availability. |
| E | Statistical fitting/method selection, poster design, paper writing and generic illustration | Explicitly outside this Skill and not scheduled. |

## Baseline defects found and corrected

1. `assets/glyph_map.json` collapsed causal/upstream/degradation semantics and omitted transport, regulation, correlation, transformation and dependency. These now have distinct internal types, glyphs/labels and verification.
2. `validate_spec.py` did not check declared direction, evidence kind, unconfirmed inference or unsupported normalized names. Structured rejection tests now cover these paths.
3. `stage7_finalize.py` did not copy `figure_manifest.md` or `extraction.json` despite documenting them. They are now copied, declared and required by `final_gate.py`.
4. TIFF was generated unconditionally and the final gate always required it. Export formats now come from the contract/extraction; EPS is supported on request.
5. PDF selectable-text checks sampled only five strings. Both export and final gates now check all expected labels.
6. No unified provenance manifest recorded script/dependency versions and artifact hashes. `provenance.json` now provides them.
7. Layout checks did not measure edge–text or edge–unrelated-node intersections. `verify.py` now records these metrics and rejects actual intersections.
8. Environment fallback text ignored the available Matplotlib exporter; image inputs ignored declared OCR. Both behaviors are corrected.

## Optimization priorities applied

- **P0 scientific correctness:** relation vocabulary, direction/evidence constraints, correlation versus causation, glyph checks and geometric intersections.
- **P1 delivery and review:** evidence completeness, provenance, format negotiation, full text checks, snapshot naming and standalone regressions.
- **P2 maintainability:** explicit audit matrix, updated commands and limitations; no new general-purpose drawing framework or unnecessary dependency.

## Remaining test boundary

No official fixed cases or itemized judge rationales are available. The previous submitted baseline scored 61.3333 with no Harbor execution error; this is a historical platform result, not evidence that the new revision passes official cases. New claims are limited to the executed synthetic regressions recorded in `docs/VALIDATION.md`.
