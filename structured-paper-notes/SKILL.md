---
name: structured-paper-notes
description: >-
  Turn a scientific paper (PDF/TXT/MD) into structured, section-aligned,
  evidence-anchored reading notes: six-field paper card, per-section notes in
  the paper's own order, deduplicated key points, glossary, search index, and
  a verifiable anchor (page + block_id + bbox + verbatim quote) for every key
  note. Use whenever the task is to read/summarize/parse a paper, produce
  structured notes or a paper card, extract knowledge points, or answer
  questions about a document with traceable evidence — especially when notes
  must be checked against the original text later. Includes a deterministic
  three-stage pipeline (scripts/notes_pipeline.py) with anchor re-sourcing,
  number/citation fidelity checks, hedge-drop detection, and honest
  success/partial/failed status.
license: CC-BY-4.0
version: 1.0.0
---

# Structured Paper Notes — 文献总结与结构化笔记

## 1. 定位 (What this skill is for)

This skill converts one scientific paper into notes that stay usable after the
reading session ends. It targets the four failure modes of flat summaries:

- **对得上 (structure)**: notes follow the paper's own sections and argument
  order, never a generic summary template. Section detection cross-validates
  up to four signals (numbered pattern, known heading names, font-size
  outliers, PDF outline/bookmarks).
- **留得住 (retention)**: a six-field card records research question, data,
  methods, findings, conclusions, limitations — including the preconditions
  that make conclusions valid. Missing fields are recorded as the sentinel
  `not reported` and listed in `meta.uncertainty`; nothing is fabricated.
- **找得回 (traceability)**: every key note carries a four-tuple anchor
  `{page, block_id, bbox, quote}` and is re-sourced by code: the quote must
  actually occur in the cited block, else the note is downgraded or marked
  ungrounded.
- **用得上 (reuse)**: outputs include a deduplicated key-point list with a
  controlled point-type vocabulary, a glossary, a token→notes search index,
  and a Markdown rendering, so the next reading or writing session can query,
  compare and extend the notes directly.

## 2. 适用条件 (When to use / not use)

Use it when the input is a readable paper-like document (PDF with a text
layer, TXT, or MD) and the deliverable is structured notes, a paper card,
section summaries, knowledge points, or evidence-anchored answers.

Do not expect it to: read minds of figure pixels (bitmaps inside PDFs have no
text layer), OCR scanned documents without an OCR tool available, or merge
many papers into a review (it processes one main document per run; additional
files are recorded as supplementary sources).

## 3. 调用方式 (How to run)

All paths below are relative to the installed skill directory unless absolute.
The pipeline is standard-library only; it opportunistically uses `pdfminer`,
`pypdf`, or the `pdftotext` CLI when present, and never calls a model or the
network.

```bash
SKILL_DIR=/skills/weekly-skill   # install location during evaluation
# Stage 1 — deterministic prepare (writes placeholder result.json first)
python3 "$SKILL_DIR/scripts/notes_pipeline.py" --mode prepare \
    --input /input --work /app/work --output /app/output
# Stage 2 — model judgment (the agent writes work/generated/*.json, see §6)
# Stage 3 — deterministic finalize (validation, grounding, contract reflection)
python3 "$SKILL_DIR/scripts/notes_pipeline.py" --mode finalize \
    --input /input --work /app/work --output /app/output
```

Fallback when the model phase cannot run (no budget left, tool failure):

```bash
python3 "$SKILL_DIR/scripts/notes_pipeline.py" --mode all \
    --input /input --work /app/work --output /app/output
```

`--mode all` prepares, and if no generated files exist, degrades to a
deterministic extractive baseline (notes marked `point_type=BASELINE`), then
finalizes; status is honestly `partial`.

Defaults when flags are omitted: input is searched in `/input`, `/app/input`,
`./input`, cwd; work in `/app/work`, `./work`; output in `/app/output`,
`./output`, with a real write probe and fallback to `<work>/output`.

## 4. 字段字典 (Field dictionary)

### 4.1 Paper card (six fields, `resources/note_fields.json`)

| field | content | when absent |
|---|---|---|
| `research_question` | aim, hypothesis, question addressed | `not reported` |
| `data` | datasets, samples, cohorts, data conditions | `not reported` |
| `methods` | method, model, protocol, experimental conditions | `not reported` |
| `findings` | main quantitative/qualitative results | `not reported` |
| `conclusions` | conclusions with their preconditions | `not reported` |
| `limitations` | stated limitations, caveats, threats to validity | `not reported` |

For each field the prepare stage scores candidate sentences (≥1 field keyword
required; +section affinity +number/citation presence) and keeps the top 6 in
`work/prepared/facts.json`. The model selects/copies wording from candidates;
finalize fills missing card fields from the top candidate **verbatim** or
keeps the sentinel — never paraphrases into existence.

### 4.2 Note object

```json
{"note_id": "n12", "seg_id": "s9", "section_id": "sec-6",
 "section_title": "3.2 Multi-Head Attention", "point_type": "METHOD",
 "text": "...", "anchor": {"page": 4, "block_id": "p4-b5",
                           "bbox": [56.7, 420.1, 306.2, 431.9],
                           "quote": "...verbatim substring..."},
 "anchor_level": "exact|normalised|block_only|page_only|missing",
 "baseline": false, "grounded": true}
```

- `bbox` is PDF user space `[x0, y0, x1, y1]`, origin bottom-left, y up, in
  points; `null` when the extractor has no coordinates (pdftotext/OCR path).
- `quote` is copied **verbatim** from the segment text: no ellipses, no
  rewording, numbers/units/hedges preserved.
- `anchor_level`: `exact` (verbatim in one block) and `normalised`
  (NFKC/whitespace/case-normalised match, incl. cross-block) count as
  **located**; `block_only`/`page_only`/`missing` do not.
- `grounded` = located ∧ supported ∧ no fabricated number/citation.

### 4.3 Controlled point types (`resources/point_types.json`)

`RQ, DATA, METHOD, RESULT, CONCLUSION, LIMITATION, DEFINITION, RELATION, GAP,
NOTE`. `BASELINE` is reserved for script-generated extractive notes; any
out-of-vocabulary type from the model is relabelled `NOTE` and recorded in
`meta.uncertainty`.

### 4.4 result.json (driven by the case `output_contract`)

Top level: `case_id`, then every declared contract field in declared order
(alias mapping in `resources/contract_aliases.json`, e.g.
`structured_card→paper_card`, `chapter_notes→section_notes`,
`knowledge_points→key_points`, `caveats→limitations`,
`coverage_report→coverage`, `evidence_anchors→evidence`,
`note_markdown→notes_markdown`, `terminology→glossary`,
`search_index→index`). Undeclared produced outputs go to
`meta.additional_outputs`. Unmatched declared fields get a type-shaped
placeholder (`array→[]`, `object→{}`, `string→""`) and are listed in
`meta.contract_fields_not_reported` / `meta.placeholders`.

`meta` always carries: `status` (`success|partial|failed`),
`status_reasons`, `sources` (path, role, sha1, pages, extractor),
`uncertainty`, `change_records`, `evidence.grounding` (with
`grounding_rate`, `located`, `supported`, `grounded`, `total`),
`metrics.number_fidelity`, `metrics.coverage`, `issues`.

Side files in the output directory: `evidence.json` (per-claim anchor
verdicts), `run_report.json` (phases, extractor, issues, batch ledger,
change records, elapsed seconds), `notes.md` (human-readable rendering).

### 4.5 Status rule (deterministic)

`success` requires: ≥1 model-written note, all six card keys present,
`grounding_rate ≥ 0.85`, `section_coverage_rate ≥ 0.6` (navigation sections
— references, acknowledgments, appendices — and sparse fragments < 25 body
chars excluded from the denominator), all worksheet batches answered, and
zero fabricated numbers/citations. Otherwise `partial` with machine-readable
`status_reasons`. No usable text layer → `failed` (nothing is fabricated to
look complete).

## 5. 锚点格式 (Anchor specification)

- `page`: 1-based PDF page number.
- `block_id`: `p<page>-b<n>`, stable within one extraction run.
- `bbox`: `[x0, y0, x1, y1]` PDF user space (bottom-left origin, y up, pt).
- `quote`: verbatim substring of the segment text as printed.
- Verification ladder (finalize): `exact` → `normalised` → `block_only`
  (segment found, quote not) → `missing` (unknown seg_id). Only the first
  two levels make a note `located`.
- Fidelity assertions on every note: each number token must occur in the
  full-text corpus (else `fabricated_number`); each `[n]` citation must occur
  as `[n]` in the corpus and each `(Author, Year)` pair must have both
  surname and year present (else `fabricated_citation`); every hedge
  (`may/might/about/approximately/...`, `resources/hedge_words.json`) present
  in the quote must survive in the note text (else `hedge_dropped`, recorded
  in `meta.uncertainty`).

## 6. 操作协议 (Agent protocol — what the model does)

The deterministic stages do all mechanical work. The model only judges and
writes; it must not re-parse the PDF.

1. Run `--mode prepare` (§3). Read `work/prepared/extraction_report.json` for
   extractor, page/section/segment/batch counts and issues.
2. Read `work/prepared/facts.json` and write `work/generated/card.json`:
   six keys (§4.1); copy wording from candidates where possible; `not
   reported` when genuinely absent.
3. For each `work/worksheet/batch-XX.json` (each ≤ ~5000 chars, segments in
   document order with section titles), write
   `work/generated/batch-XX.json`:
   `{"batch_id": "batch-XX", "notes": [{"seg_id", "point_type", "text",
   "quote"}]}`. Rules: 0–3 notes per segment, one note per distinct point;
   `quote` copied verbatim (no `...`); keep every number, unit, citation
   marker and hedge exactly as printed; do not merge two segments into one
   note; do not invent numbers, citations or section names. The full schema
   is in `work/generated/_README.json` (files starting with `_` are ignored).
4. Run `--mode finalize`. Read `run_report.json`: if `batches.unanswered` is
   non-empty, answer those batches and re-run finalize; if
   `status=partial` with `grounding_rate_below_0.85`, fix the ungrounded
   notes listed in `evidence.json` (`grounded=false`) and re-run finalize.

Budget discipline (64 model requests / 900 s / 16384 tokens per response):
prepare+finalize cost zero model requests. Typical papers yield ≤ 12 batches;
one response per batch plus card plus one finalize loop stays well inside
budget. If budget runs out mid-way, finalize still completes with the batches
answered so far plus baseline fill for the rest, and reports `partial`.

## 7. 工作流 (Pipeline architecture)

```
prepare (deterministic)                model (judgment)        finalize (deterministic)
─────────────────────────────          ───────────────────     ───────────────────────────
discover inputs (case.json,            card.json               card normalisation
  task.md, materials, fixed order)     batch-XX.json           note validation + dedup
placeholder result.json FIRST          (writes only            anchor re-sourcing
layered text extraction:                 these two kinds        (exact→normalised→
  pdfminer → pypdf(+coords,             of files)                block_only→missing)
  column-aware order) →                                       number/citation fidelity
  pdftotext → OCR(if tools) →                                 hedge-drop detection
  honest failure                                            uncovered sections →
boilerplate line removal                                       extractive baseline fill
section split (4-signal                                       metrics (grounding,
  cross-validation)                                            coverage, number_fidelity)
segments inherit section_id                                   status decision
field candidates → facts.json                                 output_contract reflection
worksheet batches ≤5000 chars                                 result.json / evidence.json /
                                                              run_report.json / notes.md
```

Quality gates that make the gain over a base agent measurable:
`grounding_rate` (grounded/total), `section_coverage_rate`,
`number_fidelity`, `fabricated_items`, per-claim verdicts in
`evidence.json` — all recomputed by code on every run, all comparable
between base-agent and skill-agent runs of the same case.

## 8. 异常处理 (Exception handling)

| situation | detection | handling | status marker |
|---|---|---|---|
| scanned PDF (no text layer) | all extractors yield < 20 chars | OCR via `pdftoppm`+`tesseract` if both exist; otherwise fail honestly | `scanned_no_text_layer_and_no_ocr_tools` → `failed` |
| encrypted / restricted PDF | extractor raises password/encryption error | report, do not bypass | `pdf_encrypted_or_restricted` → `failed` |
| two-column misorder | x-position distribution shows left+right bands | column-aware reading order in the pypdf extractor; banded by full-width lines | `two_column_layout_detected_on_N_pages_reading_order_reconstructed` |
| running headers/footers | identical line on ≥3 pages and ≥30% of pages | removed before segmentation, count logged | `boilerplate_lines_removed:N` |
| floating tables/figures | table captions sit above their section heading | kept in stream order (may attach to the previous section); recorded limitation | — |
| figure fragments as pseudo-sections | section body < 25 chars | excluded from coverage denominator and baseline fill; listed in sections.json | — |
| very long papers | batch count would exceed 24 | batch char budget raised adaptively (5000→40000) so all sections stay covered — no silent truncation | `batch_char_budget` in extraction_report |
| missing batches from model | worksheet ids vs generated ids | answered batches kept; remaining sections baseline-filled | `batches_unanswered` → `partial` |
| non-English paper | keywords are English-oriented | structure, anchors, fidelity checks are language-neutral; field candidates degrade to `not reported` + model writes card from full text | card fields may be `not reported` → `partial` |
| multiple material files | >1 PDF/TXT/MD found | largest is main; others recorded as supplementary sources; policy logged | `multiple_materials_detected` |
| timeout kill at any point | placeholder written before heavy work | last consistent result.json survives | `partial` with `phase` |
| any unhandled exception | top-level `BaseException` guard | `result.json` written with honest failure | `failed`, `unhandled_exception:<type>` |

## 9. 限制 (Known limitations)

- Table cell geometry is not parsed: table text enters notes as extracted
  lines; row/column alignment is not reconstructed.
- Floating objects (tables/figures at a page top) are attributed in stream
  order and can land in the preceding section.
- Formulas are preserved only as their extracted text (often partial for
  display math); the verbatim quote keeps them citable but not semantic.
- Field-candidate keywords are English-centric; non-English papers rely on
  the model phase for the card (structure/anchor/fidelity machinery is
  unaffected).
- `supported` uses a token-overlap heuristic (≥ 0.35 against the source
  segment); it catches off-segment notes but is not an entailment model.
- Only the largest material file is processed per run.

## 10. 最小示例与维护 (Minimal example & maintenance)

- Minimal end-to-end example (synthetic input, illustrative output clearly
  marked as such): `examples/minimal_example.md`.
- Self-test suite (synthetic 2-page PDF generated at runtime; covers full
  run, determinism byte-identity, fabrication/bad-quote/hedge-drop capture,
  no-material failure): `python3 tests/run_selftest.py`.
- Configuration files (all optional, mirrored by in-code defaults):
  `resources/note_fields.json`, `point_types.json`, `contract_aliases.json`,
  `hedge_words.json`, `section_keywords.json`.
- Dependencies: Python ≥ 3.9 standard library; optional `pdfminer.six` or
  `pypdf` or poppler `pdftotext`; optional `pdftoppm`+`tesseract` for OCR.
  No network access at any stage.
- Version: 1.0.0 (2026-12). Maintenance: extend the JSON vocabularies for new
  fields/point types; keep `tests/run_selftest.py` green after any change to
  `scripts/notes_pipeline.py`.

## 常见做法 vs 本 Skill (innovation evidence)

| aspect | common approach (base agent / summary templates) | this skill |
|---|---|---|
| structure | flat whole-paper summary, generic template | sections detected from the paper itself (numbered + known-name + font-size + outline cross-validation); notes grouped and ordered by section |
| fields | ad-hoc prose | six-field card; candidates pre-scored deterministically; `not reported` sentinel instead of invention |
| evidence | "see Section 3" or nothing | per-note `{page, block_id, bbox, quote}`; code re-sources every quote (exact/normalised ladder) |
| numbers/citations | unchecked | every number token and citation marker must exist in the corpus; violations flip the note to ungrounded and force `partial` |
| hedges | dropped silently | `hedge_dropped` flag + uncertainty record |
| robustness | one parser, one shot | layered extractors, boilerplate removal, column-aware order, adaptive batching, placeholder-first output, baseline fallback |
| verifiability | prose claims | machine-checkable metrics per run: `grounding_rate`, `section_coverage_rate`, `number_fidelity`, per-claim verdicts in `evidence.json` |
