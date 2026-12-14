---
name: academic-ppt-template-evidence
description: >-
  Build or adapt an editable academic presentation from an actual research PDF plus a real PPTX/POTX template, especially for /input/case.json and task.md tasks with fixed audience, duration, slide count, source-evidence and uncertainty rules. Use when slide-master/layout/placeholder inheritance, figure adaptation, speaker notes, page-level evidence, PDF/PNG rendering, numeric reconciliation, or reproducible verification is required. Do not use for a generic presentation with no research source or template, brochure design, or scientific image generation unrelated to source figures.
---

# Academic PPT template and evidence adaptation

Turn the **actual source files** into `deck.pptx`, `deck.pdf`, `previews/page-XX.png`, a bidirectional evidence map, page cards, and `result.json`. Never infer paper content from filenames, labels, or the examples in this package. Examples are interface demonstrations, not answers to organizer cases.

## 1. Read the runtime contract first

1. Read `/input/case.json`, `/input/task.md`, and the actual `environment/resources.yaml` when present. Enumerate `/input`; identify the research PDF, target template, and optional starting deck by explicit case paths and file inspection. The PDF is the scientific source of truth; an existing deck is supplemental content to adapt, not permission to carry unsupported claims.
2. Copy every original `output_contract` field into the final result. The scripts preserve unknown fields and populate common deck/evidence/render fields; if a case uses different semantics, map them explicitly before delivery. Never discard `case_id`, `status`, `sources`, `uncertainty`, `change_records`, or `metrics`.
3. Work only in `/app/work`; deliver runtime artifacts to `/app/output`. Keep `manifest.json` as the single state source. Do not put binaries in the Skill directory.
4. Required defaults: Python 3, `python-pptx`, Pillow, NumPy, Poppler (`pdftotext`, `pdftoppm`, `pdfinfo`, `pdffonts`, `pdftocairo`), LibreOffice, and fontconfig. Python requirements are in `requirements.txt`. Probe tools instead of claiming availability. If a tool is absent, follow the exception matrix and retain an honest partial result.

## 2. Default end-to-end run

```bash
python3 /skills/weekly-skill/scripts/run_pipeline.py \
  --input /input --work /app/work --output /app/output
```

The command resumes deterministically from actual files when repeated. It writes an honest `result.json` during S1, checkpoints each stage, and returns nonzero on unresolved gate failures while preserving diagnostics. A typical run needs no additional model requests. Use model judgment only to improve story selection, condense language without changing facts, and adjudicate unusual source/layout conflicts.

For deliberate story review, split at the S2 checkpoint:

```bash
python3 /skills/weekly-skill/scripts/run_pipeline.py --stop-after story
# Review /app/work/outline.json against paper.json and any starting_deck.json.
# Preserve each anchor and keep the exact required slide count; then continue:
python3 /skills/weekly-skill/scripts/run_pipeline.py --start-from build
```

When editing an outline, each slide needs `page_type`, one-sentence `claim`, concise `bullets`, `figure_ids`, `evidence`, `notes`, `time_seconds`, and the assigned real `layout_index`. Cover, roadmap, research problem, method, result figure/table, limitations, conclusion, and Q&A should all be covered when the page budget permits. Do not paste paragraphs or add a limitation that the source does not support.

## 3. Gates and implementation

| Stage | Deterministic work | Gate and durable evidence |
|---|---|---|
| S1 Ingest | `ingest.py`, `inspect_template.py`: native PDF text by page, OCR fallback when available, section/caption extraction, page rendering, template and optional starting-deck inspection | Inputs exist and template parses. `manifest.json`, `paper.json`, `template.json`; otherwise `status=failed/partial` with reason |
| S2 Story | `story.py`: source-bounded page claims, bullets, layout assignment, notes and timing | Exact slide count; every numeric bullet has an anchor. `outline.json` |
| S3 Build | `figures.py`, `fit_text.py`, `build_deck.py`: caption crops, 240-dpi fallback, vector attempt, real layout instantiation, capacity fitting, aspect locking, notes | Every page resolves slide → layout → master → theme. `deck.pptx`, `build_log.json`, `figure_map.json` |
| S4 Verify | `verify_inheritance.py`, `reconcile.py`, `check_consistency.py`, `render_export.py`, `repair_deck.py`: numeric/figure reconciliation, all-slide consistency, PDF/PNG export and bounded repair | No unresolved FAIL. WARN remains visible in `uncertainty`; never hide it |
| S5 Deliver | `evidence.py`, `report.py`: bidirectional evidence, page cards, hashes, runtime/font inventory, metric card | `result.json`, `REPORT.md`, `evidence_map.*`, `artifact_hashes.json`, `run.log` |

`manifest.json` is read and updated at each checkpoint. `run_pipeline.py --start-from build|verify|deliver` reuses the corresponding upstream checkpoint; do not resume if input hashes changed. In that case, rerun from `ingest`.

## 4. Non-negotiable quality rules

- **Inheritance:** instantiate `prs.slide_layouts[layout_index]`; do not imitate a template with a blank deck. The independent verifier compares layout/master/theme XML paths and SHA-256 values with the actual input template.
- **Evidence:** map claims and bullets to source filename, PDF page, section and verbatim quote; map figure/table IDs in both directions. A numeric mismatch becomes WARN, not a rewritten source value.
- **Capacity:** measured text follows concise wording → split at story time when allowed → font steps → clause-boundary ellipsis at the fixed-page/font-floor boundary. Body text never goes below 14 pt. Any unresolved fit is WARN.
- **Figures:** use caption geometry to locate source regions. Try vector extraction; absent a working EMF path, use 240-dpi PNG (minimum 200 dpi). Scale proportionally, lock aspect ratio, and never stretch. Record low-resolution or small-text proxy warnings.
- **Whole deck:** titles, evidence footers, page numbers, margins, font hierarchy and theme colors are checked on every page, not only the first three.
- **Render:** LibreOffice exports the actual PPTX; Poppler renders every PDF page. Detect blank pages, missing page counts, blank picture regions, edge ink and font substitutions. Repair only conservatively, re-render at most the configured limit, and log every change.
- **Science:** numeric and figure-token checks are not semantic peer review. Inspect previews and source anchors visually when image/tools permit; report remaining ambiguity instead of inventing certainty.

All thresholds are in `rules/defaults.json`. Changing a threshold is a methodological change: record it in `change_records` and rerun verification. Do not loosen a threshold merely to make a case pass.

## 5. Exception matrix

| Exception | Required action |
|---|---|
| Preferred layout missing | Choose highest-scoring compatible layout; record `layout-substitution` with selected name/index |
| Title/body/picture placeholder missing | Add an editable text box or contained picture using theme font/color and grid; record `placeholder-substitution` |
| Text overflow | Run the documented capacity chain; keep font floor; record condensation, font reduction, ellipsis or unresolved overflow |
| Requested font missing | Detect with fontconfig and PDF font inventory; use only documented metric-compatible fallback when justified; record family and residual WARN |
| Figure source/extraction fails | Insert a labeled editable placeholder and explanation; retain caption anchor and mark the figure/page WARN |
| Export fails | Retry with isolated LibreOffice profile when useful; preserve PPTX and logs; use Poppler only on a real PDF, never fabricate previews; set partial status |
| Any earlier input/tool failure | Save current manifest, sources, logs, and honest partial/failed `result.json`; do not skip silently or manufacture later artifacts |

## 6. Independent checks before delivery

```bash
python3 /skills/weekly-skill/scripts/verify_inheritance.py \
  --deck /app/output/deck.pptx --template-json /app/work/template.json \
  --output /app/output/inheritance-recheck.json
python3 /skills/weekly-skill/scripts/reconcile.py \
  --deck /app/output/deck.pptx --work /app/work \
  --output /app/output/reconciliation-recheck.json
python3 /skills/weekly-skill/scripts/check_submission.py /skills/weekly-skill
```

Read `result.json` and `REPORT.md`; confirm PPTX/PDF/PNG page counts, original contract fields, source hashes, per-page statuses and uncertainty. `status=complete` requires no unresolved inheritance, consistency, or render FAIL. Numeric/figure/font WARN can remain only when explicitly disclosed. A partial result must name precisely what is missing and why.

For a local interface test, follow `examples/run.md` and run `examples/run_selftest.py --paper /path/to/public-paper.pdf`. That script generates a template at runtime and is explicitly an **example**, not a formal case or baseline result.
