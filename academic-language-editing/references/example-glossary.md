# Illustrative glossary: electrochemical materials

Version 1.0.0. **Example only; not an official case resource and not authoritative domain guidance.** This file demonstrates the reusable format in `glossary-template.md`. A case-specific glossary or the actual manuscript's definitions override every illustrative preference below.

| concept_id | language | canonical_form | abbreviation | variants | target_language_form | scope | status | rationale |
|---|---|---|---|---|---|---|---|---|
| M001 | en | electrochemical impedance spectroscopy | EIS | electrochemical impedance spectroscopy; EIS | 电化学阻抗谱 | document | supplied | Illustrates full-form/abbreviation pairing. |
| M002 | en | scanning electron microscopy | SEM | scanning electron microscopy; SEM | 扫描电子显微镜 | document | supplied | Technique name; do not infer the technique from an abbreviation alone. |
| M003 | en | X-ray diffraction | XRD | X-ray diffraction; XRD | X射线衍射 | document | supplied | Preserves canonical case and hyphenation. |
| M004 | en | solid-state electrolyte |  | solid-state electrolyte; solid state electrolyte | 固态电解质 | document | supplied | Illustrates a hyphenation variant only when the same concept is explicit. |
| M005 | en | capacity retention |  | capacity retention | 容量保持率 | document | supplied | Do not merge with `capacity` or `coulombic efficiency`; these are different concepts. |

## Illustrative conflict record

```json
{
  "concept_id": "M006",
  "language": "en",
  "source_form": "SSE",
  "canonical_form": "",
  "abbreviation": "SSE",
  "first_occurrence": "example-only#Methods:s1",
  "count": 2,
  "locations": ["example-only#Methods:s1", "example-only#Results:s2"],
  "variants": ["solid-state electrolyte", "sulfide solid electrolyte"],
  "target_language_form": "",
  "definition": "conflicting example definitions",
  "scope": "document",
  "status": "conflict",
  "rationale": "TM-07: one abbreviation maps to two full forms; no automatic edit is permitted."
}
```

This conflict record is synthetic and exists only to show failure handling. It must not be copied into an actual case result unless the same conflict is actually observed.
