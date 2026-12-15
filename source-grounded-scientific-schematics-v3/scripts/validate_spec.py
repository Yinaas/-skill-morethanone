"""Validate extraction semantics and evidence before compiling FigureSpec.

Inputs: work/extraction.json, materials.json, route.json, assets/glyph_map.json.
Outputs: spec_validation.json with machine-readable pass/issues; exit 2 on failure.
Dependencies: stdlib and source verification from stage1_validate.py.
Degradation: return one repairable issue list; no automatic scientific invention.
"""
from __future__ import annotations

import time
from collections import Counter
from pathlib import Path

from common import (SKILL_ROOT, WORK, RunLogger, finish, normalize_space, read_json, write_json)
from stage1_validate import source_index, verify_source

POLARITY_WORDS = {
    "activates": ["activat", "stimulat", "upregulat"],
    "promotes": ["promot", "enhanc"],
    "inhibits": ["inhibit", "suppress", "block", "downregulat"],
    "binds": ["bind", "associat", "complex"],
    "phosphorylates": ["phosphorylat"],
    "degrades": ["degrad", "cleav", "ubiquitin"],
    "contains": ["contain", "include", "has part", "component"],
    "parallel": ["parallel", "alongside", "independent"],
    "upstream_of": ["upstream"],
    "causes": ["cause", "leads to", "results in", "drives"],
    "transports": ["transport", "translocat", "moves to"],
    "regulates": ["regulat", "control"],
    "precedes": ["preced", "before", "followed by", "then"],
    "correlates": ["correlat", "association", "associated"],
    "associates_with": ["associat", "linked"],
    "transforms_to": ["transform", "convert", "becomes"],
    "depends_on": ["depend", "require"],
}


def main() -> int:
    started = time.monotonic()
    logger = RunLogger("validate_spec")
    extraction = read_json(WORK / "extraction.json")
    records = extraction if isinstance(extraction, list) else extraction.get("records", [])
    route = read_json(WORK / "route.json")["route"]
    materials = read_json(WORK / "materials.json")
    index = source_index(materials)
    glyph = read_json(SKILL_ROOT / "assets" / "glyph_map.json")
    issues = []
    ids = Counter(str(record.get("id", "")) for record in records)
    entities = {str(record.get("id")) for record in records if record.get("type") == "entity"}
    related = set()
    for position, record in enumerate(records):
        identifier = str(record.get("id", f"record_{position}"))
        name = normalize_space(record.get("name"))
        evidence = dict(record.get("evidence", {}))
        if not identifier or not name:
            issues.append({"code": "missing_id_or_name", "record": identifier, "severity": "high"})
        if ids[identifier] > 1:
            issues.append({"code": "duplicate_id", "record": identifier, "severity": "high"})
        verified, reason = verify_source(evidence, index)
        if not verified:
            issues.append({"code": "evidence_not_found", "record": identifier, "severity": "high", "detail": reason})
        elif record.get("type") in {"entity", "data_series"} and name.casefold() not in normalize_space(evidence.get("quote")).casefold():
            issues.append({"code": "name_quote_mismatch", "record": identifier, "severity": "high"})
        confidence = record.get("confidence")
        if not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
            issues.append({"code": "invalid_confidence", "record": identifier, "severity": "high"})
        attributes = record.get("attributes", {})
        evidence_kind = record.get("evidence_kind", "direct")
        if evidence_kind not in {"direct", "summarized", "inferred"}:
            issues.append({"code": "invalid_evidence_kind", "record": identifier, "severity": "high"})
        if evidence_kind == "inferred" and not record.get("human_confirmed"):
            issues.append({"code": "unconfirmed_inference", "record": identifier, "severity": "high"})
        if record.get("uncertainty_status", "resolved") not in {"resolved", "uncertain", "conflicted"}:
            issues.append({"code": "invalid_uncertainty_status", "record": identifier, "severity": "high"})
        normalized_name = normalize_space(attributes.get("normalized_name"))
        if normalized_name and normalized_name.casefold() not in normalize_space(evidence.get("quote")).casefold() and not record.get("human_confirmed"):
            issues.append({"code": "unsupported_normalized_name", "record": identifier, "severity": "high"})
        for key in ("value", "concentration", "time"):
            value = attributes.get(key)
            if isinstance(value, (int, float)) and not normalize_space(attributes.get("unit")):
                issues.append({"code": "numeric_value_without_unit", "record": identifier, "severity": "high"})
        if record.get("type") == "relation":
            relation = record.get("relation", {})
            source, target = str(relation.get("source", "")), str(relation.get("target", ""))
            polarity = str(relation.get("polarity", ""))
            if source not in entities or target not in entities:
                issues.append({"code": "missing_relation_endpoint", "record": identifier, "severity": "high"})
            if polarity not in glyph["polarities"]:
                issues.append({"code": "invalid_polarity", "record": identifier, "severity": "high"})
            else:
                expected_direction = glyph["polarities"][polarity]["direction"]
                declared_direction = relation.get("direction")
                if declared_direction and declared_direction != expected_direction:
                    issues.append({"code": "direction_semantics_mismatch", "record": identifier, "severity": "high",
                                   "detail": f"declared {declared_direction}; {polarity} requires {expected_direction}"})
                quote = normalize_space(evidence.get("quote")).casefold()
                if not any(word in quote for word in POLARITY_WORDS[polarity]):
                    issues.append({"code": "polarity_quote_mismatch", "record": identifier, "severity": "high"})
            related.update({source, target})
        if record.get("type") == "data_series" and route == "B":
            for field in ("data_file", "x", "y"):
                if not attributes.get(field):
                    issues.append({"code": "missing_visual_channel", "record": identifier, "severity": "high", "field": field})
            if not normalize_space(attributes.get("unit")):
                issues.append({"code": "missing_data_unit", "record": identifier, "severity": "high"})
    if route == "A":
        for entity in sorted(entities - related):
            record = next(item for item in records if item.get("id") == entity)
            if not record.get("attributes", {}).get("isolated_allowed"):
                issues.append({"code": "unexplained_isolated_entity", "record": entity, "severity": "high"})
    result = {"pass": not issues, "route": route, "issues": issues,
              "repair_instruction": "Correct only the listed extraction records and evidence; one model repair call is permitted." if issues else None}
    write_json(WORK / "spec_validation.json", result)
    finish("validate_spec", logger, started, [WORK / "spec_validation.json"],
           {"records": len(records), "issues": len(issues)})
    logger.record("validation_complete", exit_code=2 if issues else 0, details=result)
    return 2 if issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
