# Validation record

These are local synthetic tests, not competition scores.

| Test | Observed result |
|---|---|
| Script compilation | 21 Python scripts passed `py_compile` before SKILL rewrite. |
| A: three-line pathway, no Graphviz, Matplotlib export fallback | `success`; all PDF/PNG/TIFF, font, text, mapping and geometry checks passed. |
| A: Graphviz 2.43 primary layout | `success` after margin-aware coordinate mapping; engine recorded as `graphviz-dot`. |
| Injected polarity error | Changing relation `r3` from tee to arrow produced `glyph_polarity`; original file was restored after the assertion. |
| A: nested `Nucleus N contains Effector E` | Graphviz produced one container and one containment mapping; final `success`. |
| B: grouped bars from real CSV | Matplotlib route `success`; legend/category, snapshot, per-cell mapping and changed-data redraw passed. |
| C: text, style and activation→inhibition edits | `success`; `text_old`, `shape_old`, `edge_old` and all coordinates preserved; fill became `#FFEECC`, glyph became tee, and every edit entered the change log. |
| Determinism | Repeated nested-cluster run produced identical hashes for all non-log, non-result artifacts, including PDF/PNG/TIFF. |
| Failure handling | Initial malformed test contracts and missing render geometry produced structured issues/partial output; no failed check was relabeled as pass. |

The build environment used Python, Matplotlib, Pillow, PyPDF and Poppler. CairoSVG was absent during the recorded fallback runs. Graphviz was installed only after the fallback test to exercise the primary branch. Official runtime capabilities are always reprobed by `init_run.py`; these local installations are not package assumptions.
