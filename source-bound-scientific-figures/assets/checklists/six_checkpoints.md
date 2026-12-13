# Six scientific-figure checkpoints

A checkpoint passes only when its evidence is present in the delivered files. Visual plausibility and successful file export are insufficient.

## 1. Scientific entities

- Entity, gene/protein/species/compound, group, and condition names agree with the cited source.
- Every node, relationship, category, value, and scientific annotation has a registered source path.
- Diagram edges preserve source direction and activation/inhibition semantics.
- Significance, sample-size, and error-definition annotations identify supporting evidence.
- OCR-derived names are checked against the rendered source page.

## 2. Spatial relationships

- Panels, nodes, labels, legends, and annotations remain inside the intended canvas.
- Nodes and text do not overlap; multipanel alignment is stable.
- Requested spatial relationships and edge endpoints are preserved.
- Source-preserving edits retain original element IDs and do not move unrelated elements.

## 3. Data encoding

- Rendered bar heights, line/scatter coordinates, heatmap cells, and boxplot statistics are compared with the referenced source cells.
- Error-bar segment length and midpoint agree with the source error magnitude and central value.
- Every numeric reference identifies file, table, column, and physical row/record index.
- Nulls are not converted to zero; omissions and transformations are explicit.
- Axis scale, unit prefix, and extreme magnitudes are reviewed.

## 4. Legend and annotation

- Actual legend text, order, and series IDs agree with the plotted series.
- Custom labels bound by `label_source` match that source exactly.
- Declared units occur in the corresponding axis label.
- Category ticks match source categories after whitespace wrapping is normalized.
- Error bars, significance, and sample size have consistent definitions and evidence.
- The selected font chain covers every requested character; CJK labels remain live text.

## 5. Editable source

- SVG contains live `<text>` elements and stable IDs; new figures do not substitute raster images.
- `mapping.json` contains both `by_element` and `by_source` indexes.
- The JSON chart/diagram specification or local SVG edit operations regenerate the delivered figure.
- Source hashes, software versions, export parameters, and actual change records are delivered.
- No human review is claimed unless a real change record documents it.

## 6. Export format

- PDF and PNG are real renders consistent with the editable SVG.
- PNG resolution metadata is at least 300 dpi and color mode is RGB/RGBA or declared grayscale.
- PDF is valid and `pdffonts`, when available, confirms embedded fonts.
- SVG has no duplicate IDs or unresolved external images; any allowed raster layer is inherited from a source-preserving edit.
- Export errors remain in `export_report.json` and produce an honest partial result.
