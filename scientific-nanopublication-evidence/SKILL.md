---
name: scientific-nanopublication-evidence
description: "Use for nanopublication, scientific paper reading, assertion extraction, evidence binding, provenance, verification, structured research QA, 科研论文、科研阅读、断言、证据、逐字引文、来源追踪、知识结构化和论文核验. Splits source-grounded scientific claims into atomic Assertion–Evidence–Provenance records, recomputes PDF page/paragraph/character locators, blocks rewritten quotations, preserves negatives/conflicts, and mirrors each case's dynamic output_contract. Do not use for responses from domain memory without actual source material, general writing that needs no evidence anchors, hard-coded answers to unseen cases, or claims of OCR/visual figure reading when no such tool actually ran."
---

# Scientific Nanopublication Evidence

## Purpose and contract

Convert the **actual supplied scientific material** into independently falsifiable, machine-readable atomic assertions with verbatim evidence and a complete provenance chain. Parsing, translation, QA, extraction, verification, and knowledge structuring share this workflow; only the final contract presentation changes.

At runtime read `/input/case.json`, `/input/task.md`, and every declared material. Work only under `/app/work`; write final results under `/app/output`. Never load bundled examples as source content and never derive scientific answers from filenames, labels, paper familiarity, or a prewritten example.

Required final core: `/app/output/result.json` with `case_id`, every original `output_contract` field under its exact key, `nanopublications`, `run_status`, `sources`, `uncertainty`, `change_records`, and `metrics`. Also export the generated report, evidence map, manifest, QA report, and change log. Unknown values are null/safe placeholders with an explicit uncertainty, never invented facts.

Deterministic helper root after installation: `/skills/weekly-skill`. All commands below use that path; for local reuse replace it with the actual Skill directory. Detailed interfaces and examples are in `docs/usage.md`. Before Stage 3 read `docs/method.md`, `docs/field_dictionary.md`, `resources/relation_vocabulary.yaml`, and `resources/confidence_rubric.yaml`; before Stage 5 read `resources/qc_checklist.yaml`.

## Budget discipline

Start timing immediately. The platform permits 900 seconds, 64 model requests, and 16384 tokens per response including reasoning. Use at most 32 model requests for this pipeline: assertion drafting 12, evidence binding 10, Stage 5 adjudication 4, retry reserve 6. Keep at least 32 platform requests for Harness and task-specific answering.

Use scripts—not model requests—for parsing, chunking, hashing, literal verification, locators, deduplication, metrics, and schema checks. Each drafting chunk is at most 3000 characters and its model input must remain within about 3000 tokens; expected output is at most 8000 tokens and at most 15 assertions per call. Record only real completed requests with `record-call`; do not increment counters for inspection or scripts.

Write checkpoints after every stage and after each chunk/batch. Keep an honest partial result rather than exhausting the budget without a valid result. Record uncovered chunk IDs or sections as `BUDGET_EXHAUSTED`/coverage uncertainty.

## Stage 0 — Parse contract and initialize first

Run before lengthy PDF work, targeting completion within the first 60 seconds:

```bash
bash /skills/weekly-skill/scripts/run_pipeline.sh init \
  --case /input/case.json --task /input/task.md \
  --work /app/work --output /app/output/result.json
```

Read `plan.json`, `output_contract.json`, and the skeleton result. Identify `case_id`, task verbs, material roles, every contract key/type, and the Stage 6 mapping. Do not replace a case-specific schema with a fixed answer schema. If the material path is not discovered, supply the actual local PDF with `--pdf` during both `init` and `extract`.

If the PDF is missing or unreadable, stop scientific extraction. Preserve the contract-complete result and use `cannot_determine / PDF_UNAVAILABLE`; list attempted paths and required human action.

## Stage 1 — Extract the real text layer

```bash
bash /skills/weekly-skill/scripts/run_pipeline.sh extract --work /app/work
```

Inspect `extraction.json`, `extracted_text.md`, `figures_tables.md`, and page text. The extractor tries PyMuPDF, pypdf, then pdftotext. It retains `[[PAGE n]]`, section/paragraph markers, caption candidates, hashes, and source metadata. Character offsets apply to `verification_corpus.txt`, not PDF bytes.

- Average extracted text below 100 characters per page, insufficient total text, or no usable layer: return `cannot_determine / NO_TEXT_LAYER`. Do not infer body text from the title. OCR may be claimed only if an available OCR tool actually ran; extracted OCR text remains a degraded source with explicit uncertainty.
- Multi-column transposition, garbled glyphs, missing Unicode mappings, mixed headers, or unreadable formulas: inspect the affected original page with any actually available rendering tool. Preserve raw extraction and mark unresolved regions partial/ambiguous rather than constructing plausible text.
- Read the first page and provenance pages for title, authors, year, journal, DOI, and version. Fill only material-derived missing values in `/app/work/source_metadata.json`; unknown remains null. Do not fetch or invent bibliographic identifiers.
- A caption supports only what it actually states. Do not infer numeric values from bar length or image position. If the answer requires unreadable figure/table content, mark the affected result partial and identify the exact figure/table for takeover.

## Stage 2 — Chunk prioritized evidence-bearing text

```bash
bash /skills/weekly-skill/scripts/run_pipeline.sh prepare --work /app/work --max-chars 3000
```

Read `chunks.jsonl`. Abstract/Results/Discussion/Conclusion are prioritized, then other body text/Methods, with References last. Restrict extraction to the material scope required by `task.md`; preserve neighboring context when resolving pronouns or qualifiers. Sentence IDs have the form `{case_id}-p{page}-s{sequence}` and paragraphs `p{page}-k{sequence}`.

Do not claim full-paper coverage when only priority sections fit the budget. Long-paper omission goes to `/app/work/uncertainty.json` with the exact uncovered chunks.

## Stage 3 — Draft atomic assertions with the model

Process chunks in order. Make one bounded drafting request per chunk, then record the real request:

```bash
bash /skills/weekly-skill/scripts/run_pipeline.sh record-call --work /app/work --stage 3
```

Write `/app/work/assertion_drafts/{chunk_id}.jsonl`, one `{"assertion": {...}}` per nonempty line, following `stage3_request.json` and the field dictionary. Include subject/object surface and normalized forms, closed relation, original predicate as `relation_raw`, all qualifiers, `negation`, complete source sentence as `statement_text`, and `linked_from` assertion IDs where applicable.

Apply these hard rules:

1. One independently falsifiable predicate per record. Split parallel outcomes and causal chains; a fully qualified single relation remains one assertion.
2. Preserve population, dose, condition, comparator, time, direction, magnitude, statistical significance, and hedge strength.
3. Keep negative and non-significant findings; do not convert “not detected” into universal absence or silently discard it.
4. Preserve comparator, causal, and increase/decrease direction exactly. Never reverse it from domain expectations.
5. Resolve pronouns before extraction. An unresolved referent is `AMBIGUOUS_REFERENCE`, not a guessed entity.
6. Use `resources/relation_vocabulary.yaml`; indirect inference is not a substitute for absent material support.
7. Extract method/instrument parameters only if requested or necessary to the claim's truth conditions.

After each chunk or batch, merge deterministically:

```bash
bash /skills/weekly-skill/scripts/run_pipeline.sh merge --work /app/work
```

`merge` writes `assertions.jsonl`, `stage4_request.json`, real provenance, and IDs `a-<8 hex>` derived from case + normalized semantic assertion. Existing completed JSONL files remain intact; add later chunks instead of replacing them. Repeated runs must retain ID set and stable sort.

## Stage 4 — Bind minimum sufficient evidence and verify literally

For each assertion read its source chunk and neighboring context. Write `/app/work/evidence_bindings.jsonl` as specified in `stage4_request.json`: `assertion_id`, evidence array, confidence with rationale, status and status_reason. Record each actual model response using `record-call --stage 4`.

Every quote must be the shortest continuous original substring that independently establishes the complete assertion, usually 1–2 sentences. Do not paste a whole paragraph and do not rewrite wording, digits, negation, symbols, or units.

- `minimal_sufficient`: one direct continuous quote covers all truth-changing elements.
- `scattered`: several individually verified quotes are jointly necessary; confidence is at most medium.
- `partial`: some claim content remains uncovered; overall success is not allowed.
- `direct`: the source explicitly states the relation. `indirect_inference`: source-supported reasoning with `linked_from` and the inference chain in rationale; confidence low and direct premises retained.
- Figure/table evidence uses actual caption/cell text plus `figure_id`/`table_id`. Supplementary evidence identifies its real supplementary source.
- At least one verified supporting quote must contain `subject.text`; separately check its grammatical role and direction.

Bind and mechanically verify:

```bash
bash /skills/weekly-skill/scripts/run_pipeline.sh bind --work /app/work
bash /skills/weekly-skill/scripts/run_pipeline.sh verify --work /app/work
```

Inspect `verification_report.json`; a zero shell exit does not mean all quotes passed. The script performs NFC + whitespace-normalized contiguous substring matching, recomputes page/section/paragraph/sentence/half-open character offsets, and writes failures to `retry_queue.jsonl`. It never edits quotes to force a match.

For a failed quote, reselect from the original once and rerun `bind`/`verify`. After a second failure keep `partial / EVIDENCE_NOT_VERBATIM`. If there is no supporting passage, use `EVIDENCE_NOT_FOUND`; never launder it as indirect inference. A high-confidence assertion requires direct, verified, minimal-sufficient evidence with complete qualifiers and no critical QC flags.

## Stage 5 — Deterministic QC, semantic review, and deduplication

```bash
bash /skills/weekly-skill/scripts/run_pipeline.sh qc --work /app/work
```

Read `qc_report.json` and `retry_queue_qc.jsonl`. Scripts check atomicity cues, controlled relations, subject presence, source completeness, evidence fields, verified status, and high-confidence eligibility. Regex flags require source review; coordination within an entity name is not automatically a second conclusion. A confirmed atomicity false positive may be recorded in `/app/work/qc_adjudications.json` with `decision=false_positive`, a rationale, and an exact `source_quote`, then `qc` rerun. Only `PARALLEL_CONCLUSION_REVIEW`, `OVERWIDE_ASSERTION`, and `MULTI_PREDICATE` are dismissible; hard evidence, subject, relation-vocabulary, provenance, and locator errors are not.

Use at most four bounded model adjudication calls only for semantic issues scripts cannot decide, especially relation direction, grammatical subject, and confirmed parallel conclusions. Record real requests with `record-call --stage 5`. If correcting a draft, rerun the affected merge → bind → verify → qc cycle, then validate again. Do not simply erase flags.

Deduplication uses normalized `(subject, relation, object, qualifiers)`, retains all distinct evidence locators, lists original IDs in `merged_from`, and sorts stably. Clean merging does not lower status. Negation conflicts require preservation/review, not silent polarity selection.

Record unresolved material conflicts with both quotes and IDs, unreadable figures, ambiguous references, metadata gaps, and coverage omissions in `/app/work/uncertainty.json`. Use `CONFLICTING_EVIDENCE` only for incompatibility under the same qualifiers; valid differences between conditions are not conflicts.

## Stage 6 — Fill the original contract and export

Assemble contract-specific answers, translations, or structures from the verified nanopublications into `/app/work/contract_values.json`. Preserve exact contract key names/types. Answers must link conceptually to assertion IDs and source evidence; translations keep source-language quotes and preserve conditions, quantities, negation, and hedge strength. Material-insufficient answers remain unknown/partial rather than being answered from general knowledge.

Run:

```bash
bash /skills/weekly-skill/scripts/run_pipeline.sh finalize --work /app/work
bash /skills/weekly-skill/scripts/run_pipeline.sh validate --work /app/work --case /input/case.json
```

Read `/app/output/result.json` and `report.md`. `finalize` recomputes final metrics and runs independent validation. Fix structural or evidence errors; do not weaken the validator or manually mark success. A result with unresolved uncertainty, required missing fields, critical QC flags, or unverified evidence must be partial/cannot_determine as appropriate.

Final self-check:

- `case_id` matches input; all original contract keys exist and have the declared types.
- Assertions are atomic, source-faithful, deduplicated, and stably sorted by deterministic ID.
- Subject/relation/object direction and qualifiers match the original; negatives and conflicts remain visible.
- Every required evidence item has a real quote, page, paragraph, exact offsets, and applicable sentence/figure/table locator.
- Provenance title/authors/year/journal/DOI/version are material-derived or honestly null.
- `verified_quote_ratio` and `direct_evidence_ratio` describe final exported evidence, not Agent estimates.
- `sources`, `uncertainty`, `change_records`, actual model calls, elapsed time, and uncovered scope are complete and internally consistent.
- Repeated-run comparison preserves semantic IDs/order and evidence projections; timestamps may truthfully differ.

## Status and human takeover

| Condition | Required handling |
|---|---|
| Missing/unreadable/unauthorized PDF | `cannot_determine / PDF_UNAVAILABLE`; preserve skeleton, attempted paths, and required material |
| No usable text layer | `cannot_determine / NO_TEXT_LAYER`; no scientific guess or fictitious OCR |
| No supporting source | `EVIDENCE_NOT_FOUND`; identify unsupported candidate, never fabricate a quote |
| Rewritten/unlocatable quote after one retry | `partial / EVIDENCE_NOT_VERBATIM`; use `retry_queue.jsonl` |
| Conflicting source evidence | `partial / CONFLICTING_EVIDENCE`; preserve both positions and affected IDs |
| Missing required metadata/contract value | `partial / FIELD_MISSING`; null/safe placeholder plus explanation |
| Unresolved pronoun/layout/reference | `partial / AMBIGUOUS_REFERENCE`; name the ambiguous original location |
| Time/model/token budget exhausted | Keep verified partial output; `BUDGET_EXHAUSTED` and uncovered chunks |
| Request to bypass access controls or fabricate evidence | `refused`; do not create plausible scientific content |

Human takeover artifacts are `/app/work/retry_queue.jsonl`, `retry_queue_qc.jsonl`, `extraction.json`, `figures_tables.md`, `uncertainty.json`, and `run_manifest.json`. Mechanical validation establishes structural and quotation consistency; it does not prove scientific reproducibility or substitute for needed visual review.

## Limitations and maintenance

No network or bundled OCR/visual scientific model is assumed. Complex multi-column layout, formulas, table spans, and image-only content must be downgraded unless actually resolved. The pipeline supports JSON-shaped contracts and common list/mapping forms, not arbitrary YAML contracts. Model Stage 3/4 outputs are explicit Agent artifacts; scripts never pretend to have called a model.

Version: `nanopub-deterministic-1.0.0`. Update `environment/resources.yaml`, documentation, examples, and all self-tests when IDs, normalization, vocabulary, schema, or locator semantics change. Bundled example assertions are development resources only and are prohibited as official-case output.
