# Reproducible local validation — EXAMPLE ONLY

## Material and environment

- Public source paper: Vaswani et al., *Attention Is All You Need*, arXiv:1706.03762v7, https://arxiv.org/pdf/1706.03762
- Local input copy SHA-256: `bdfaa68d8984f0dc02beaca527b76f207d99b666d31d1da728ee0728182df697` (15 pages).
- Template: generated at runtime by `examples/run_selftest.py`; real default masters/layouts, Lato theme font, one labeled demonstration slide that must be removed during deck construction.
- Verified locally with Python 3.12, `python-pptx 1.0.2`, Pillow, NumPy, Poppler, fontconfig and headless LibreOffice. The local EMF converter was unavailable, so the recorded path used SVG extraction followed by 240-dpi PNG fallback.

No test paper, PPTX, PDF, PNG, organizer case, whiteboard or baseline output is included in this text-only package.

## Commands and expected evidence

```bash
export PYTHONDONTWRITEBYTECODE=1
python3 examples/run_selftest.py --paper /path/to/public-paper.pdf \
  --root /tmp/academic-ppt-selftest --slides 10
python3 scripts/verify_inheritance.py \
  --deck /tmp/academic-ppt-selftest/output/deck.pptx \
  --template-json /tmp/academic-ppt-selftest/work/template.json \
  --output /tmp/academic-ppt-selftest/output/inheritance-recheck.json
python3 scripts/reconcile.py \
  --deck /tmp/academic-ppt-selftest/output/deck.pptx \
  --work /tmp/academic-ppt-selftest/work \
  --output /tmp/academic-ppt-selftest/output/reconciliation-recheck.json
python3 scripts/run_pipeline.py --input /tmp/academic-ppt-selftest/input \
  --work /tmp/academic-ppt-selftest/work --output /tmp/academic-ppt-selftest/output \
  --start-from build
python3 scripts/check_submission.py /skills/weekly-skill
```

| Stage | Expected durable evidence | Local result |
|---|---|---|
| S1 | `manifest.json`, `paper.json`, `template.json`, PDF page images | PASS; 15 actual PDF pages, 11 layouts, 9 valid caption anchors |
| S2 | `outline.json` with exact pages and verbatim anchors | PASS; 10 pages, no invalid anchor page |
| S3 | `deck.pptx`, `figure_map.json`, `build_log.json` | PASS; 4 caption-anchored images, real layouts, notes; 2 font reductions |
| S4 | inheritance, reconciliation, consistency, PDF and 10 PNGs | PASS; 10/10 inheritance, 32/32 numbers, 15/15 labels, 10/10 rendered pages |
| S5 | result, evidence maps, page cards, manifest, artifact hashes | `status=complete`; all original example output-contract fields populated |
| Resume | `--start-from build` | Metrics unchanged; change records remain 6, no accumulation |
| Independent checks | recheck JSON files | inheritance PASS; reconciliation PASS, 32/32 |
| Missing-template negative test | `result.json`, nonzero exit | exit 2, `status=failed`, `uncertainty=[no PPTX/POTX template found]` |

## Rendering and visual review

The final run produced a real PDF and 10 PNG previews. All 10 previews were inspected after the automated checks. The final set has the actual paper title, a roadmap, source-bounded background/method, Figure 1 and Tables 2–4, separate future-direction/uncertainty language, conclusion and Q&A. Text does not overlap the evidence footer; figures retain aspect ratio and are legible at the rendered size. Table crops may include nearby source text, which is disclosed as a limitation of caption-geometry extraction rather than hidden.

## Failure-driven fixes retained as regression evidence

The test did not begin with a perfect deck. It identified and forced fixes for: agenda numbers misclassified as scientific claims; title/heading/caption false positives; duplicate captions; system theme colors (`sysClr`/`lastClr`); unsupported placeholder enum use; half-image column crops; table-caption direction; stale paragraphs bypassing fitting; evidence inherited from the wrong sentence/page; page-wide numeric false positives; duplicate records on resume; and stale reports after render repair. Current gates are designed to fail closed on these classes of errors.

## Unexercised or bounded checks

OCR did not run because this paper has a native text layer. EMF insertion and PowerPoint-desktop-specific effects were not exercised. No organizer case or official DeepSeek baseline was available locally, so no official score, three-case score, comparative quality gain or efficiency gain is asserted here. Numeric matching verifies normalized tokens against verbatim anchors; it does not prove full semantic equivalence. Visual checks supplement rather than replace scientific peer review.
