---
name: academic-language-editing
description: "Performs evidence-preserving academic language polishing with minimal edits, sentence-level change records, terminology governance, and semantic-conservation audits (学术语言润色、语义保持、最小编辑、术语一致性). Use when the user asks to polish, edit, proofread, copyedit, revise language, 润色, 校对, 学术语言修改, or bilingual academic language alignment for supplied text in plain text, Markdown, LaTeX, chapters, abstracts, grants, or reviewer responses. Do NOT use for pure content Q&A, factual explanation without an editing request, generation of new research claims/results/references, or unconstrained rewriting of scientific claims."
---

# Academic Language Editing

## 1. Purpose and trigger boundary

Produce a **complete polished manuscript plus auditable sentence-level edits**, not writing advice and not a wholesale rewrite. The methodological core is semantic preservation and minimal editing (语义保持与最小编辑); the engineering control is a glossary-driven full-text consistency sweep (术语表驱动的全篇回扫).

Use this Skill for grammar, syntax, terminology, abbreviation, punctuation, academic register, and Chinese-influenced English correction in supplied academic text. Handle English, Chinese, or explicitly requested bilingual editing. Preserve the author's claims and evidence strength even when a stronger or weaker statement would sound more natural.

Do not activate for pure content questions, literature explanations, factual lookups, or requests to generate new scientific findings. If a larger request contains a clearly bounded polishing subtask, apply this Skill only to that subtask. Do not edit quoted scientific evidence or claims outside the requested scope.

## 2. Runtime contract and source precedence

At evaluation time the Skill is installed at `/skills/weekly-skill`. Read actual inputs; never infer content from filenames, discipline labels, or the synthetic example.

1. Read `/input/case.json` and `/input/task.md` (or the runtime-supplied `task.md`). Extract `case_id`, requested sections, audience, genre, language, formatting, and every `output_contract` field and type.
2. Inspect `/input` for the actual manuscript, glossary, style guide, source data, PDF, and supplemental materials named by the case. Read every material needed for the requested claims. Do not assume that a listed file exists or is readable.
3. Use `/app/work` for staging and `/app/output` for final artifacts. Do not modify `/input` or the installed Skill.
4. Save `/app/output/result.json` with `case_id` and all required fields. Also save the editable polished artifact requested by the case; when no separate filename is specified, use `/app/output/polished.md` for Markdown/plain text or `/app/output/polished.tex` for LaTeX.
5. Editable Office, slide, or diagram outputs, when explicitly requested, must also have genuine rendered PDF/PNG previews. Do not claim that a renderer ran if it did not.

Apply this precedence order:

1. Case `output_contract` and explicit case/task instructions.
2. Actual input manuscript and supplied scientific materials.
3. Supplied terminology glossary and target style guide.
4. This Skill's controlled rules, style profiles, and conservative fallback.

The case contract controls field names and types. Include the mandatory base fields in Section 8 as well as every case-declared field. If the contract defines a different representation for the same information, follow it exactly rather than creating ambiguous duplicate values. Never let a generic rule override an explicit case requirement.

External lookup is not part of ordinary polishing. Do not add facts, citations, reference metadata, terminology expansions, or domain interpretations from outside the supplied materials unless the case explicitly authorizes and supplies a lookup mechanism.

## 3. Accepted inputs and early deliverable

Accepted editable forms are plain text, Markdown, LaTeX, chaptered manuscripts, abstracts, grant sections, reviewer responses, and bilingual manuscripts. PDF and other source documents are evidence inputs; read their actual content using available PDF text/render/OCR tools. For PDFs, check reading order, columns, page transitions, tables, formulas, and garbled glyphs; use page-level rendering/OCR when extraction is unreliable. Record page references where available. Do not silently turn extraction artifacts into language edits.

If the target genre is unstated, select `conservative-journal` from `references/style-profiles.md`, add a `genre-inferred` uncertainty item, and continue. If optional material is missing, process the available requested text and mark the precise limitation. Stop only when no editable source text can be recovered or the case requires an unavailable artifact essential to every requested output.

### Save an honest partial result first

Before detailed editing, create `/app/work` and `/app/output`, then save:

- `case_id` and all contract fields;
- `status=partial` and `status_reason=intake complete; editing in progress`;
- `polished_text` equal to the recovered source text, or an empty string if no text was recovered;
- empty or intake-derived `edits`, `terminology_glossary`, `sources`, and `uncertainty` arrays;
- `limits` listing all requested sections as not yet processed.

Also create `/app/work/section-ledger.json` with ordered section IDs, source locations, sentence counts where known, and states `pending/in-progress/verified`. Store each completed section's polished text, edits, glossary additions, and source occurrences in a separate UTF-8 JSON fragment under `/app/work/sections/`. After every section, update the ledger and merge fragments into `result.json` programmatically; do not spend a model request rewriting an increasingly large JSON file. Unprocessed text remains verbatim in a partial deliverable; do not describe it as polished.

This checkpoint protocol is mandatory. If time, model calls, parsing, or a tool fails later, the latest verified partial result must remain valid and honestly bounded.

## 4. Deterministic processing plan

Use a fixed order and no randomness:

1. Requested sections in original document order.
2. Paragraphs and sentences in source order.
3. Rule priority in `references/editing-rules.md`; within the same priority, choose the smallest edit, then rule ID lexical order. If the choice remains unclear, retain the original and record uncertainty.
4. Edit IDs `EDIT-001`, `EDIT-002`, ... in final document order; source IDs `SRC-001`, ... and uncertainty IDs `UNC-001`, ... likewise.
5. Glossary entries in first-occurrence order, with supplied entries first when they define later concepts.
6. Stable wording for repeated corrections: the same source error and context receives the same rule, type, reason template, and correction unless a stated local constraint differs.

Do not use random paraphrases, current-time-dependent choices, or iterative synonym sampling. Re-running the same sentence with the same context should produce the same output.

For long documents, process one section at a time and append verified changes incrementally. Grammar errors and required deliverables take priority over optional elegance improvements. Use the audit script's occurrence offsets plus the section/sentence ledger to generate source-map candidates in deterministic batches; never spend one model request per numeric token or citation.

Apply explicit budget thresholds for the 900-second/64-request runtime:

- At **540 seconds or 38 model requests**, whichever comes first, stop optional `ST-*`/`CE-*` improvements and complete only required grammar, preservation, and contract work.
- At **675 seconds or 48 model requests**, whichever comes first, stop starting new editing batches and enter the mandatory final phase: source-map assembly, terminology rescan, complete artifact reconstruction, JSON validation, and status/limits.
- Preserve at least the final 20% of time and calls for that final phase. If a threshold is crossed during a sentence, finish or revert that sentence, checkpoint it, and finalize. Unfinished sections remain verbatim and produce `partial`; never silently skip the conclusion, references, glossary sweep, or source map.

## 5. Editing pipeline

### Step 1 — Intake and detection (摄入与侦测)

Record in `/app/work/intake.json`:

- input file inventory and which files were actually read;
- requested versus available sections;
- text format and language by structural unit;
- genre/profile and target audience;
- supplied glossary/style rules and any internal conflicts;
- editable text extraction status and PDF page mapping where applicable;
- all requested output artifacts and contract fields.

For mixed documents, assign separate profiles to reviewer quotations, author responses, and manuscript excerpts. For mixed Chinese/English/Japanese text, process only requested languages and spans. Leave other-language spans unchanged and identify them in the coverage record rather than guessing.

### Step 2 — Protective parsing (保护性解析)

Before sentence segmentation or editing, identify protected spans:

- numeric values, signs, decimal precision, ranges, inequalities, uncertainty intervals, percentages, and units;
- inline/display mathematics, LaTeX commands/environments, labels, and equation content;
- numeric/author-year citations, citation keys, reference entries, and reference order;
- Figure/Table/Equation/Section pointers and cross-reference targets;
- chemical formulae, gene/protein nomenclature, symbols, URLs, DOIs, file paths, and proper names;
- abbreviation-definition content, direct quotations, reviewer comments, and titles inside reference lists.

These spans are preserved verbatim. Only an explicit case-authorized formatting rule or a tightly guarded TM rule may alter their presentation; values and referents never change. Protect delimiters while segmenting sentences so that decimals, abbreviations, citations, and initials do not create false sentence boundaries.

Assign stable source locations such as `filename#Section:p2:s3` or `filename.pdf#page=4:s2`. Sentence numbering is continuous within the requested section unless the case contract defines another scheme. Keep a source-to-output sentence map for unchanged as well as edited sentences.

### Step 3 — Build or load the terminology glossary (术语表)

Follow `references/glossary-template.md`.

1. Load supplied entries first. They are authoritative unless internally inconsistent or explicitly overridden by the case.
2. Scan requested editable prose for technical terms, explicit abbreviation definitions, symbols, case/hyphenation variants, and bilingual pairs.
3. Record concept ID, exact source form, canonical form, abbreviation, first occurrence, count, ordered locations, variants, scope, status, and rationale.
4. Merge forms only when a supplied glossary, explicit source definition, or evident typographical variation establishes the same concept. Never merge technical near-synonyms by intuition.
5. Detect one-to-many abbreviation mappings, multiple canonical forms, conflicting translations, and scope conflicts. Preserve affected wording and add an uncertainty item; do not resolve by frequency.

The illustrative `references/example-glossary.md` demonstrates format only. Never copy its entries into a case unless those concepts actually occur and are validated against that case.

### Step 4 — Sentence-level minimal editing (分句级最小编辑)

For each sentence, apply four checks in order:

1. **Grammar hard errors:** use `GR-*`, `SY-*`, and `PN-*` rules.
2. **Terminology and abbreviation consistency:** use `TM-*` rules and the glossary.
3. **Genre/register and Chinese-influenced English:** use `ST-*`, `CE-*`, `references/style-profiles.md`, and `references/chinglish-patterns.md`.
4. **Semantic conservation:** apply every relevant `SP-*` rule before accepting any proposed change.

Default to **no edit**. A change requires a specific controlled rule, a satisfied guard, and a concise reason quoting the triggering source fragment. Prefer one word over two, a local phrase over sentence recasting, and sentence recasting over division. Never rewrite a whole paragraph to hide a local error. Do not replace valid technical wording merely because a synonym is more familiar.

A long sentence is not automatically faulty. Divide only under SY-01, and keep conditions, hedges, negation, comparison baselines, and citations attached to the claims they qualify. If a needed agent, comparator, antecedent, or intended relation is not explicit, retain the original and flag it rather than inventing content.

For ordinary polishing, an unsupported absolute or promotional claim is flagged under SP-09, not silently converted into a different empirical claim. Hedge adjustment is permitted only when the task explicitly requests evidence alignment and SP-02's direct-source conditions hold.

### Step 5 — Two-channel post-edit validation (双通道改后校验)

Use `references/hedging-taxonomy.md` for every edited sentence and every key claim.

**Channel A: source-to-revision readback and protected-token audit**

Compare numbers/units, equations, citations, cross-references, agent/action/object, negation, quantifier/frequency, modality, hedge/evidential verb, causal/associational relation, condition/exception, population, time frame, comparison set, and source attachment. Run the optional script in Section 10 when practical. A lexical pass does not prove semantic equivalence; a mismatch requires inspection even if the new wording seems preferable.

Close every raw mismatch in exactly one of two ways: (1) revert the unauthorized change and rerun/verify, or (2) for an explicitly case-authorized formatting exception, document the rule ID, exact before/after token, case authorization, and manual semantic review in the corresponding edit record and uncertainty item. An unresolved mismatch blocks `success`. Agreement-only third-person/base inflection of the same evidential lexeme, such as `indicates → indicate`, is normalized by the script and is not a hedge-level change; tense and lexeme changes remain mismatches.

**Channel B: key-claim paraphrase or back-translation**

For each result, conclusion, numerical finding, causal/associational statement, comparison, limitation, grant aim, or reviewer-response commitment, privately paraphrase original and revision, or back-translate for bilingual work. Confirm identical actor, proposition, scope, certainty, relation, and evidence target. Record `semantic_check=pass` only when both channels pass.

On failure, revert the affected sentence to the original and record the unresolved problem in `uncertainty`. A reverted record, if retained for audit, must use `status=reverted`, identical original/revised text, and a reason; it is not an applied improvement. If the source sentence still contains a known error, coverage of that sentence is unresolved and the final status must not claim full success.

### Step 6 — Full-text terminology rescan (全篇回扫)

After all sections are edited, rescan the entire requested scope using the glossary:

- remaining noncanonical variants and synonym drift;
- capitalization and hyphenation drift;
- abbreviation first occurrence, definition scope, later duplicate definitions, and collisions;
- cross-section and bilingual alignment;
- protected occurrences in quotations/reference titles, reported separately rather than forcibly normalized.

Apply only TM-authorized corrections, then rerun both validation channels for each newly changed sentence. Update glossary counts and locations. Add a compact terminology consistency report to the case-designated field or artifact; if none is designated, use `/app/output/terminology-report.md` and retain the complete glossary in `result.json`.

### Step 7 — Assemble, read back, and deliver (组装交付)

1. Reconstruct the complete document in original order with original Markdown/LaTeX structure. Do not return only excerpts or a list of suggestions.
2. Read the final polished text once as continuous prose to catch edit-induced agreement, punctuation, reference, or duplication errors. Any new correction follows the same controlled-rule and audit process.
3. Regenerate edit IDs in final document order if incremental processing changed their order. Ensure every `original` and `revised` string exactly matches the corresponding source/final text.
4. Complete source mappings, uncertainties, glossary, terminology report, and limits. Validate UTF-8 JSON parsing and editable artifact readability.
5. Run `references/self-checklist.md`. Replace the checkpoint with the final result only after validation. If checks cannot be completed, preserve the verified partial result and state exactly what remains.

## 6. Required change-record format

Every applied modification has one record. Use this human-readable schema when a change log is requested, and the equivalent JSON object in `edits[]`:

```text
[EDIT-001] section=Abstract, sentence=3
  original  : "The results indicates a trend."
  revised   : "The results indicate a trend."
  type      : grammar
  reason    : "GR-01: plural subject 'results' requires 'indicate'; no qualifier or claim term changed."
  severity  : error
  confidence: high
  status    : applied
  semantic_check: pass
```

JSON field names are `edit_id`, `section`, `sentence`, `original`, `revised`, `type`, `reason`, `severity`, `confidence`, `status`, and `semantic_check`. The case contract may add fields or define a different exact schema; follow that contract.

Use only the controlled type vocabulary in `references/editing-rules.md`: `grammar`, `syntax`, `terminology`, `abbreviation`, `punctuation`, `style`, `register`, `chinglish`, `hedging`, `absolute-claim-softening`, `consistency`, `formatting`, `other-reviewed`.

`reason` must cite a rule ID and quote or identify the triggering text. Write reasons in the task language when specified; otherwise use the manuscript/task language while retaining rule IDs and controlled labels. `severity` is `error` or `improvement`; `confidence` is `high` or `needs-review`.

Every `needs-review` change must also appear in `uncertainty` with its location and the exact human decision needed. Never hide an uncertain modification in a confident general reason. Semantically uncertain changes are reverted rather than applied.

For a sentence with several independent local fixes, one record may cover the complete sentence if the reason enumerates each changed span and rule. Do not create fabricated records for unchanged sentences. Coverage is demonstrated by the sentence/source map and ledger, not by `original=revised` pseudo-edits.

## 7. Source and uncertainty records

### Source mapping

Map **each retained occurrence** of a number/unit, citation, figure/table/equation/section pointer, and key claim to the actual original location and its output location. Include edited and unchanged occurrences. Use this base structure unless the case contract specifies another:

```json
{
  "source_id": "SRC-001",
  "type": "number-unit",
  "original": "12.4 ± 1.3 days",
  "original_location": "source.md#Results:p1:s2",
  "output_location": "polished.md#Results:p1:s2",
  "action": "retained",
  "edit_ids": []
}
```

Allowed source types include `number-unit`, `citation`, `figure-reference`, `table-reference`, `equation-reference`, `section-reference`, `term`, `key-claim`, and `material`. Add a material record for each scientific source actually consulted. Do not list unread files as evidence. A source map proves retention and location; it does not prove that a claim is scientifically true.

### Uncertainty mapping

Each uncertainty item includes `uncertainty_id`, `category`, `location`, `description`, `action_taken`, and `related_edit_ids`. Distinguish at least:

- `missing-source-text`, `missing-supplement`, `unreadable-material`, `extraction-problem`;
- `genre-inferred`, `terminology-conflict`, `translation-ambiguous`, `unsupported-claim`;
- `semantic-validation-failed`, `needs-human-review`, `tool-failure`, `budget-limited`.

State what was retained or left incomplete. Do not use a generic disclaimer in place of locations and actions.

## 8. `result.json` base contract

Include all fields declared by the case `output_contract`, exactly matching their names and types, plus `case_id`. Unless the case contract overrides the representation, include:

```json
{
  "case_id": "actual-case-id",
  "status": "success | partial | failed",
  "status_reason": "specific coverage and validation state",
  "polished_text": "complete editable document preserving source structure",
  "edits": [],
  "terminology_glossary": [],
  "sources": [],
  "uncertainty": [],
  "limits": {
    "covered_sections": [],
    "uncovered_sections": [],
    "reason": ""
  }
}
```

Status rules:

- `success`: every requested section and artifact is complete, all required checks passed, and no unresolved fault invalidates the requested result. Nonblocking human-review flags may remain if explicitly documented.
- `partial`: some requested text/artifact is unprocessed, unreadable, reverted with an unresolved fault, or not fully validated. `limits` names exact coverage and missing work.
- `failed`: no usable requested result could be produced. Still write valid JSON with the actual `case_id` when available, empty honest result fields, failure reason, and uncertainty; never fabricate content.

If a case contract uses strings rather than arrays/objects for a field, use its declared type and keep the information structured within that representation. Do not omit `limits` on partial results. Do not report benchmark scores, software execution, rendering, or source access that did not occur.

## 9. Exception handling

| Condition | Required handling |
|---|---|
| Source text missing or unrecoverable | `failed` if no requested result is possible; distinguish missing file from decode/OCR failure. |
| Only supplemental material missing | Continue available text; `partial` if it limits requested verification; identify the missing file and affected claims. |
| Target genre unclear | Use conservative-journal, record `genre-inferred`, and continue without blocking. |
| Overlong input | Process required sections in source order, checkpoint after each, prioritize errors over optional style, and mark uncovered sections. Never silently truncate. |
| Encoding corruption | Attempt declared UTF-8 and available extraction/render tools; preserve unresolved characters verbatim and identify spans. Do not guess scientific symbols. |
| Formula/citation-heavy text | Expand protected spans and edit only prose nodes; validate every token afterward. |
| Chinese/English/Japanese mixture | Segment by actual language and task scope; do not translate or normalize unrequested spans. |
| Supplied glossary conflict | Preserve affected forms, record exact conflict/locations, and exclude them from automatic normalization. |
| PDF multi-column or garbled extraction | Check rendered pages/OCR and reading order; record page-level gaps. Never use the filename as content. |
| Script unavailable or exits 2 | Use manual Channel A comparison and record `tool-failure` if the script was expected; continue without installing dependencies. |
| Audit exits 1 | Inspect every mismatch, revert unauthorized changes, rerun or manually verify. An explicitly case-authorized exception requires a rule ID and documented manual resolution; unresolved mismatches block `success`. Never overwrite the raw mismatch report with a pass claim. |
| Budget nearly exhausted | Stop optional improvements, finalize verified sections, preserve partial status/limits, and validate JSON before ending. |

After two failures with the same tool strategy, stop repeating it and use the manual fallback or report the blocker.

## 10. Optional deterministic audit script

`scripts/audit_preservation.py` requires only Python 3's standard library. It compares token multisets **and occurrence order** for URLs/DOIs, LaTeX/numeric/author-year citations, standard/supplementary/panel cross-references, inline/display/environment math, numbers/ranges/uncertainty/units, hedges/modality, negations, quantifiers, conditions/exceptions, and relation phrases. It reports exact character offsets for programmatic source-map generation. Only third-person/base agreement variants of the same evidential lexeme are normalized; tense, lexeme, and relation changes remain visible.

```bash
python3 /skills/weekly-skill/scripts/audit_preservation.py \
  --original /app/work/original-section.txt \
  --revised /app/work/polished-section.txt \
  --output /app/work/preservation-audit.json
```

Exit 0 means lexical and ordering checks passed, not that semantic editing is correct. Exit 1 reports mismatches for review and resolution under Step 5. Exit 2 reports I/O/decoding failure. The script is optional; the manual protocol in Step 5 is always required and is the complete fallback.

Run the synthetic regression suite before modifying the script or releasing the Skill:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 /skills/weekly-skill/scripts/test_audit_preservation.py
```

The tests contain no official case material. They cover agreement-only inflection, evidential/mode changes, volume units, supplementary and panel references, inequalities/ranges/uncertainty, math environments, author-year and LaTeX citations, conditions/exceptions, reordering, and occurrence offsets.

## 11. Output self-check and limitations

Before delivery, verify every item in `references/self-checklist.md`, especially complete section coverage, zero unauthorized numeric/citation drift, hedge and relation conservation, terminology rescan, exact change reasons, and valid partial/failed status.

Known limits:

- Automated lexical comparison cannot establish semantic equivalence, scientific validity, or correct reference-to-claim attachment; Agent readback and paraphrase checks remain necessary.
- Abbreviation expansion and terminology normalization are intentionally conservative when the source or glossary does not establish identity.
- PDF extraction, unusual LaTeX, discipline-specific notation, ambiguous source grammar, and mixed-language terminology may require human review.
- This Skill does not fabricate missing manuscript sections, perform new experiments, validate scientific truth, or generate bibliographic metadata.
- Optional style changes never take priority over complete required output and preservation checks.

## 12. Invocation example and maintenance

A complete synthetic input, invocation, polished text, and structured output is provided in `examples/minimal-example.md`. It is explicitly an example, not an official case result.

Resource version: **1.0.0**. Dependencies: no network, no third-party packages; Python 3 standard library is optional for the audit script. All paths in this document are runtime paths, not author-local dependencies. Maintenance procedure: preserve stable rule IDs, add new rules rather than silently changing existing meanings, update the example when the interface changes, test both a passing and mismatching audit input, and rerun the resource/UTF-8/no-symlink checks before release.
