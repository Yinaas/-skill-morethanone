# Minimal invocation example — synthetic, not an official case result

**Example only (示例).** The following input and output are invented solely to demonstrate the interface. They are not prepared answers, scientific evidence, benchmark output, or a claim that the Skill was run on an official case.

## 1. Illustrative input

`/input/case.json`:

```json
{
  "case_id": "EXAMPLE-ONLY-001",
  "output_contract": {
    "required_fields": [
      "case_id",
      "status",
      "polished_text",
      "edits",
      "terminology_glossary",
      "sources",
      "uncertainty",
      "limits"
    ]
  }
}
```

`/input/task.md`:

```markdown
Polish the supplied Abstract in formal journal English. Preserve meaning, hedges,
numbers, units, citations, and figure references. Return the complete polished text,
sentence-level edits, terminology, sources, and uncertainties.
```

`/input/source.md`:

```markdown
### Abstract
The results indicates that the treatment may improve recovery. Fig. 2 shows the mean recovery time (12.4 ± 1.3 days) [7].

We used scanning electron microscopy (SEM) to examine the samples. The SEM images reveals a porous structure.
```

## 2. Invocation

The evaluator installs the Skill at `/skills/weekly-skill`. The Agent performs these steps; no API key, network call, package installation, or manual preprocessing is needed:

1. Read `/skills/weekly-skill/SKILL.md`, `/input/case.json`, `/input/task.md`, and the actual `/input/source.md`.
2. Save an honest partial `/app/output/result.json` under `/app/work` staging procedures, then process sentences in document order using the controlled rules.
3. Save the complete editable text as `/app/output/polished.md` and mirror it in `result.json`.
4. Run the optional lexical audit:

```bash
python3 /skills/weekly-skill/scripts/audit_preservation.py \
  --original /input/source.md \
  --revised /app/output/polished.md \
  --output /app/work/preservation-audit.json
```

5. Complete the logical and paraphrase audits manually. The audit normalizes only agreement-only third-person/base pairs of the same evidential lexeme, such as `indicates`/`indicate`; it does not treat that GR-01 correction as a hedge-level change. If the script is unavailable or fails, compare protected tokens using the checklist rather than treating a missing script as permission to skip validation.

## 3. Illustrative `polished.md`

```markdown
### Abstract
The results indicate that the treatment may improve recovery. Fig. 2 shows the mean recovery time (12.4 ± 1.3 days) [7].

We used scanning electron microscopy (SEM) to examine the samples. The SEM images reveal a porous structure.
```

## 4. Illustrative `result.json`

```json
{
  "case_id": "EXAMPLE-ONLY-001",
  "status": "success",
  "status_reason": "All requested sentences were processed and both semantic audit channels passed.",
  "polished_text": "### Abstract\nThe results indicate that the treatment may improve recovery. Fig. 2 shows the mean recovery time (12.4 ± 1.3 days) [7].\n\nWe used scanning electron microscopy (SEM) to examine the samples. The SEM images reveal a porous structure.",
  "edits": [
    {
      "edit_id": "EDIT-001",
      "section": "Abstract",
      "sentence": 1,
      "original": "The results indicates that the treatment may improve recovery.",
      "revised": "The results indicate that the treatment may improve recovery.",
      "type": "grammar",
      "reason": "GR-01: the plural subject 'results' requires 'indicate'; the hedge 'may' and the claim are unchanged.",
      "severity": "error",
      "confidence": "high",
      "status": "applied",
      "semantic_check": "pass"
    },
    {
      "edit_id": "EDIT-002",
      "section": "Abstract",
      "sentence": 4,
      "original": "The SEM images reveals a porous structure.",
      "revised": "The SEM images reveal a porous structure.",
      "type": "grammar",
      "reason": "GR-01: the plural head noun 'images' requires 'reveal'; SEM and the observed structure are unchanged.",
      "severity": "error",
      "confidence": "high",
      "status": "applied",
      "semantic_check": "pass"
    }
  ],
  "terminology_glossary": [
    {
      "concept_id": "T001",
      "language": "en",
      "source_form": "scanning electron microscopy",
      "canonical_form": "scanning electron microscopy",
      "abbreviation": "SEM",
      "first_occurrence": "source.md#Abstract:s3",
      "count": 2,
      "locations": ["source.md#Abstract:s3", "source.md#Abstract:s4"],
      "variants": ["scanning electron microscopy", "SEM"],
      "target_language_form": "",
      "definition": "scanning electron microscopy (SEM)",
      "scope": "Abstract",
      "status": "defined-in-source",
      "rationale": "TM-03: the source explicitly defines SEM; no expansion or normalization was needed."
    }
  ],
  "sources": [
    {
      "source_id": "SRC-001",
      "type": "key-claim",
      "original": "The results indicates that the treatment may improve recovery.",
      "original_location": "source.md#Abstract:s1",
      "output_location": "polished.md#Abstract:s1",
      "action": "retained-with-grammar-correction",
      "edit_ids": ["EDIT-001"]
    },
    {
      "source_id": "SRC-002",
      "type": "key-claim",
      "original": "Fig. 2 shows the mean recovery time (12.4 ± 1.3 days) [7].",
      "original_location": "source.md#Abstract:s2",
      "output_location": "polished.md#Abstract:s2",
      "action": "retained",
      "edit_ids": []
    },
    {
      "source_id": "SRC-003",
      "type": "figure-reference",
      "original": "Fig. 2",
      "original_location": "source.md#Abstract:s2",
      "output_location": "polished.md#Abstract:s2",
      "action": "retained",
      "edit_ids": []
    },
    {
      "source_id": "SRC-004",
      "type": "number-unit",
      "original": "12.4 ± 1.3 days",
      "original_location": "source.md#Abstract:s2",
      "output_location": "polished.md#Abstract:s2",
      "action": "retained",
      "edit_ids": []
    },
    {
      "source_id": "SRC-005",
      "type": "citation",
      "original": "[7]",
      "original_location": "source.md#Abstract:s2",
      "output_location": "polished.md#Abstract:s2",
      "action": "retained",
      "edit_ids": []
    },
    {
      "source_id": "SRC-006",
      "type": "key-claim",
      "original": "The SEM images reveals a porous structure.",
      "original_location": "source.md#Abstract:s4",
      "output_location": "polished.md#Abstract:s4",
      "action": "retained-with-grammar-correction",
      "edit_ids": ["EDIT-002"]
    },
    {
      "source_id": "SRC-007",
      "type": "material",
      "original": "source.md",
      "original_location": "/input/source.md",
      "output_location": "polished.md#Abstract",
      "action": "read-and-used-as-source",
      "edit_ids": []
    }
  ],
  "uncertainty": [],
  "limits": {
    "covered_sections": ["Abstract"],
    "uncovered_sections": [],
    "reason": ""
  }
}
```

The real case may declare different or additional `output_contract` fields; those declarations take precedence. The example's success status applies only to this synthetic illustration, not to any official evaluation.
