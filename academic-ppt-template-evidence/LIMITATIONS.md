# Risks, verification boundaries, and maintenance

## Runtime dependencies

- **LibreOffice availability and fidelity:** the exporter requires a working headless LibreOffice profile. Fonts, SmartArt, equations, animations and uncommon effects can render differently from desktop PowerPoint. The pipeline compares page counts, raster page diagnostics, image regions and PDF font names; it does not claim byte-identical rendering across Office suites. Keep the PPTX when export fails and mark the result partial.
- **Poppler and OCR:** native text is preferred. OCR runs only when native page text is sparse and Tesseract is available. OCR errors can alter numbers and headings; mismatches remain WARN and require source-image inspection. The OCR fallback is not a certified scientific transcription engine.
- **Figure targeting:** caption-bounding-box crops work best for conventional single- and two-column papers. Multi-panel figures, captions beside figures, rotated pages and drawings overlapping body text may need manual crop adjustment in `work/figure_map.json` followed by a rebuild. Vector extraction is attempted through Poppler; EMF insertion requires a working Inkscape conversion path. Otherwise the pipeline records its 240-dpi PNG fallback. The axis/legend check is a text-height proxy, not computer-vision recognition of every label.
- **Text metrics:** Pillow/fontconfig measurement approximates PowerPoint line breaking. A safety margin and render-edge checks reduce risk, but exact text layout remains renderer-dependent. Text is never reduced below the configured body floor.
- **Evidence scope:** numeric reconciliation performs decimal/unit-token normalization and exact source-page matching. It can miss equivalent notation (for example, scientific notation typesetting) and does not establish semantic equivalence. Page/section/quote anchors allow reviewers to adjudicate these cases.
- **Starting decks:** supplied slide text is extracted and retained in notes for adaptation. Unsupported deck claims are not promoted over the PDF. Complex tables and grouped vector drawings may require manual restructuring to remain editable.

## Resource and privacy boundaries

No network service, API key, account, external corpus, hidden case, or pre-extracted answer layer is required by the scripts. The formal input PDF is parsed directly. Do not send unpublished papers to external services. Keep `/app/work` and `/app/output` available for failure diagnosis.

## Maintenance and versioning

The package schema and rule set are versioned in `manifest.json` and `rules/defaults.json`. Runtime Python, `python-pptx`, platform, font inventory, input hashes and output hashes are recorded in `result.json`/`artifact_hashes.json`. After changing scripts or rules, rerun the public-paper self-test, the missing-template test, both independent reconciliation commands, and `check_submission.py`. Do not report platform comparison scores unless the organizer actually returns them.
