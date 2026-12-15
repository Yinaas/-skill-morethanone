# Limitations and verification boundaries

## Scientific interpretation

- Paper-type classification and section/result selection are reviewable heuristics, not automated scientific reading. The Agent must inspect the full source when the draft omits a relevant population, design, comparison, outcome, negative result or limitation. Fourteen research strategies constrain review focus; they do not establish study quality.
- Numeric auditing proves occurrence-level agreement with the selected evidence plus presence of required semantic annotations. It does not independently prove that the Agent's variable/group/statistic interpretation is correct, nor establish causality, external validity, clinical significance or reproducibility.
- The current story builder uses one explicitly selected primary PDF. Additional PDFs are inventoried but are not automatically synthesized into a multi-paper narrative. Multi-source evidence synthesis requires an explicit extension and separate source-specific review.
- Table captions receive IDs and final PPTX tables are audited, but automatic source-table structuring/reconstruction is not implemented. Source figures remain independent pictures; unsafe redraw and automatic vector substitution are disabled. No editability claim is made for pixels inside a source figure.

## Extraction and layout

- Caption-anchored crops are most reliable for conventional single/two-column layouts. Rotated pages, captions beside figures, drawings overlapping body text and multi-panel figures may require an exact Agent-defined crop. A panel without one exact panel ID, normalized crop and `manual_panel_crop` method is refused.
- Source-crop replay assumes the same PDF bytes, recorded crop and compatible PyMuPDF rendering behavior. It detects arbitrary image substitution; it does not recognize every axis label or scientific symbol. Axis/legend text assessment remains a proxy plus visual review.
- Pillow/fontconfig measurement approximates renderer line breaking. Direct default-size checks prevent unapplied font reductions, but actual overflow remains renderer-dependent. Current PNG visual review is therefore mandatory for success.
- OCR is attempted only for sparse native text when Tesseract is available. OCR uncertainty can affect headings, symbols and numeric tokens. The public integration paper had a native text layer and did not exercise OCR.
- Complex starting-deck SmartArt, grouped vectors, equations and unclassified non-placeholder content are not automatically migrated. Edit mode refuses unsafe cases rather than deleting them. Protected non-target parts are checked, but this is not a guarantee of desktop-PowerPoint feature fidelity.

## Rendering, fonts and time

- PDF/PNG fidelity is established only for the recorded LibreOffice/Poppler environment. Microsoft PowerPoint, Keynote, animations, SmartArt and uncommon font effects were not verified and are not claimed compatible.
- Missing/substituted fonts are disclosed from requested-font inventory, fontconfig and `pdffonts`; a warning can remain in a successful run only after all other gates and visual review pass. No silent font embedding claim is made.
- Speaking-time estimates use configurable Chinese-character and English-word rates, with slower rates for key-result slides. They are not rehearsal measurements. Excess allocation or underestimated content remains visible as timing warnings; Q&A is excluded from presentation-speaking time.
- Repeated runs are expected to preserve reviewed content, source crops and rendered pixels in the tested environment. PPTX ZIP timestamps and PDF metadata can change binary hashes. Content determinism and binary byte identity are reported separately.

## State, recovery and privacy

- Resume is valid only for unchanged input hashes. A modified plan, deck, evidence map, render, preview or visual review invalidates dependent reports. Users must not treat an old immutable snapshot as approval of newer files.
- Snapshots capture current input/work/output files and support list/diff/verify/restore. Restore requires a separate empty target and never overwrites a live run in place. Deleted legacy implementations remain recoverable from Git history, not from the text-only package.
- Scripts require no network service, external corpus, API key, credential or organizer-case data. Do not send unpublished papers to external services. Keep runtime work/output directories available for diagnosis and remove sensitive materials according to the user's data-governance requirements.

After any method, schema or rule change, rerun `tests/run_tests.py`, the reviewed public-paper workflow, final snapshot verification and `check_submission.py`. Do not loosen thresholds merely to obtain PASS or report an official score that was not returned by the organizer.
