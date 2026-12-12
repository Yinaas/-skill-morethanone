# Output self-checklist

Version 1.0.0. Chinese: 输出前自查清单. Run this checklist before the final save and again after any incremental improvement. An unresolved failed preservation check blocks `status=success` for the affected scope. A mismatch may be resolved only by reverting the change, or by documenting an explicitly case-authorized exception with its rule ID and manual semantic review.

## 1. Contract and coverage

- [ ] `case_id` exactly matches the input case.
- [ ] Every field and field type in the case `output_contract` is present; the mandatory base fields are also present.
- [ ] `polished_text` is the complete editable text for every requested section, not advice, a summary, or only a diff.
- [ ] Original heading hierarchy, Markdown/LaTeX markup, paragraph order, list count, and requested file structure are retained.
- [ ] Every requested paragraph was processed in source order; unchanged sentences were retained without fabricated edit records.
- [ ] Required bilingual text, glossary, change list, source map, and other case-specific artifacts are present.
- [ ] `status` is honest: `success`, `partial`, or `failed`; `status_reason` and `limits` identify any missing coverage.

## 2. Scientific and semantic preservation

- [ ] Every numeric value, sign, decimal precision, range, inequality, uncertainty, unit, exponent, and percentage is unchanged.
- [ ] Every citation number/key, reference order, figure/table/equation/section target, label, and file path is unchanged unless the task explicitly requests formatting work.
- [ ] Mathematical expressions, chemical formulae, gene/protein names, symbols, and abbreviation-definition content have not been silently rewritten.
- [ ] Each edited sentence retains its agent, action, object, polarity, negation scope, condition, exception, population, time frame, and comparison set.
- [ ] Hedge/evidential strength is conserved; no `may/suggest/indicate` was added, removed, strengthened, or weakened without explicit SP-02 authorization.
- [ ] Causal, contributory, associational, comparative, and observational relations remain in their original category and direction.
- [ ] Quantifiers and frequencies (`all/some/most`, `always/rarely`, `at least/about`) are unchanged.
- [ ] No material-external fact, baseline, reference, DOI, experimental result, or bibliographic field was added.
- [ ] Every key claim passed the paraphrase/back-translation audit; failures were reverted and unresolved faults were recorded.

## 3. Language and terminology quality

- [ ] Every applied language change cites a controlled rule and satisfies its guard.
- [ ] The edit is minimal: no optional synonym substitution or whole-paragraph rewrite is hiding a local error.
- [ ] Grammar corrections address the actual agreement, complement, modifier, article, number, tense, or punctuation fault.
- [ ] The selected style profile fits the requested genre; person, tense, and voice were not globally normalized.
- [ ] Terminology was rescanned across all requested sections; remaining variants and protected occurrences are explained.
- [ ] Each abbreviation is defined only from supplied/source wording, has a consistent first occurrence in the correct scope, and has no unresolved collision.
- [ ] Chinese–English or other bilingual terms share concept IDs; no one-to-many mapping was silently resolved.
- [ ] `significant`, causal language, comparisons, and promotional/priority claims were checked for substantive meaning before any style edit.

## 4. Change records and evidence

- [ ] Every actual modification has one stable edit ID, section, sentence, original, revised, controlled type, reason with rule ID, severity, and confidence.
- [ ] Multi-part sentence records identify all changed spans; unchanged text is not misreported as edited.
- [ ] Every `needs-review` edit appears in `uncertainty` with location and required human decision.
- [ ] Reverted changes are either omitted from applied edits or marked `status=reverted` with original equal to revised; they are never counted as improvements.
- [ ] `sources` maps each retained number/unit, citation, figure/table/equation pointer, and key claim to its actual input location and output location.
- [ ] Source locations refer to files actually read. PDF page numbers and extraction problems are reported honestly.
- [ ] No source entry was inferred from a filename, domain label, or the illustrative example.

## 5. Runtime and failure handling

- [ ] An honest partial `result.json` was saved before detailed editing and updated after each completed section.
- [ ] Processing order, rule priority, IDs, and glossary ordering are deterministic; repeated runs need no randomness.
- [ ] Long-input coverage is explicit; any unprocessed section appears in `limits` and produces `partial` rather than silent omission.
- [ ] Missing text, missing supplemental material, unreadable content, conflicting glossaries, encoding problems, and tool failures are distinguished in `uncertainty`/`status_reason`.
- [ ] If the audit script failed, the manual protected-token comparison was completed or the limitation was recorded.
- [ ] The final JSON parses as UTF-8, the polished artifact opens as editable text, and any requested Office/slide/diagram deliverable has its required PDF/PNG preview.

## Final acceptance rule

If any protected token or semantic relation differs without explicit case authorization, revert the affected edit. If coverage or evidence remains incomplete, deliver the verified portion with `partial` and precise limits. Never convert uncertainty into a confident claim merely to make the result look complete.
