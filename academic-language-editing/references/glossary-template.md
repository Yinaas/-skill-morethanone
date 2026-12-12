# Reusable terminology glossary specification

Version 1.0.0. Chinese: 术语表格式规范. Use one record per concept–language pair. A supplied case glossary takes precedence over inferred entries. Do not merge near-synonyms without explicit evidence.

## Required fields

| Field | Meaning | Rule |
|---|---|---|
| `concept_id` | Stable concept identifier | Use `T001`, `T002`, ... in first-occurrence order; bilingual equivalents share an ID. |
| `language` | Language code | Use `en`, `zh`, `ja`, or another declared code. |
| `source_form` | Form observed in the input | Copy exactly; do not normalize before recording. |
| `canonical_form` | Approved output form | Use supplied canonical form; otherwise first explicitly defined form. |
| `abbreviation` | Approved abbreviation or empty string | Never expand from domain knowledge alone. |
| `first_occurrence` | First input location | Give file/section/sentence or page where available. |
| `count` | Number of occurrences in the requested scope | Count deterministically after protected regions are identified. |
| `locations` | All relevant locations | Stable ordered list; abbreviate only if the output contract imposes a size limit, and report that limit. |
| `variants` | Observed variants | Record case, hyphenation, full form, and translation variants separately. |
| `status` | Confidence/governance state | `supplied`, `defined-in-source`, `inferred-typographical`, `conflict`, or `needs-review`. |
| `rationale` | Basis for canonicalization | Cite the supplied glossary entry, source definition, or TM rule. |

Optional fields: `target_language_form`, `definition`, `scope`, `notes`, `source_location`, `approved_symbol`.

## JSON template

```json
{
  "concept_id": "T001",
  "language": "en",
  "source_form": "example full term",
  "canonical_form": "example full term",
  "abbreviation": "EFT",
  "first_occurrence": "source.md#Abstract:s1",
  "count": 2,
  "locations": ["source.md#Abstract:s1", "source.md#Methods:s4"],
  "variants": ["example full term", "EFT"],
  "target_language_form": "示例术语",
  "definition": "example full term (EFT)",
  "scope": "abstract-and-main-text",
  "status": "defined-in-source",
  "rationale": "TM-03: the source explicitly defines EFT at Abstract sentence 1."
}
```

`EFT` and the wording above are format placeholders, not recommended scientific terminology.

## Compact Markdown exchange format

For reuse outside JSON, use this column order:

```text
concept_id | language | canonical_form | abbreviation | variants | target_language_form | scope | status | rationale
```

Keep locations and counts in the runtime `result.json` even when using the compact format in an editable glossary artifact.

## Construction procedure

1. Load all supplied glossaries before scanning. Assign their concept IDs first and preserve their canonical forms.
2. Scan the requested sections in document order. Extract repeated technical noun phrases, explicit `full form (ABBR)` or `ABBR (full form)` definitions, symbols, and bilingual paired terms.
3. Exclude reference-list titles, direct quotations, reviewer comments, mathematical notation, chemical formulae, gene/protein names, and protected proper names from automatic normalization.
4. Merge entries only when a supplied glossary, explicit source definition, or evident typographical variation establishes identity.
5. Record every conflict. Do not choose a winner based on frequency when forms may denote different concepts.
6. After editing, rescan the full requested scope and update counts, variants, first occurrence, and unresolved conflicts.

## Conflict rules

- **Two canonical forms for one concept:** Retain source wording at affected locations; `status=conflict`; add `terminology-conflict` to uncertainty.
- **One abbreviation for multiple concepts:** Do not expand or normalize automatically; apply TM-07.
- **One concept with multiple abbreviations:** Use the supplied abbreviation if unique; otherwise retain and flag.
- **Bilingual one-to-many mapping:** Do not invent a translation. Record each target candidate and request human selection in uncertainty.
- **Case style conflicts with supplied glossary:** Supplied scientific term wins; formatting disagreement is reported rather than silently resolved.

## Post-edit consistency report

For each entry report:

```text
concept_id | canonical_form | remaining_variants | first_abbreviation_form | unresolved_conflict | action
```

`remaining_variants=none` is allowed only after a deterministic rescan finds none in editable prose. Protected quotations and reference titles should be listed separately as protected occurrences, not counted as failures.
