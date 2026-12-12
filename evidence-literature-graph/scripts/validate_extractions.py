#!/usr/bin/env python3
"""Validate agent-authored extraction candidates against indexed original text.

Usage: python3 validate_extractions.py --work /app/work
Missing/invalid records are quarantined, never silently repaired by domain knowledge.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from common import ASSERTION_ROLES, ENTITY_TYPES, RELATION_TYPES, STRENGTHS, append_trace, evidence_for, index_paragraphs, load_json, norm_space, utc_now, validate_evidence, write_json

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:\-]{1,127}$")


def rejection(kind: str, identifier: Any, reasons: list[str]) -> dict[str, Any]:
    return {
        "kind": kind,
        "record_id": identifier,
        "reasons": reasons,
        "status": "quarantined",
        "manual_handoff": "Read the cited original paragraph, correct or remove the candidate in /app/work, then rerun validation."
    }


def clean_evidence(record: dict[str, Any], paragraphs: dict[Any, Any], default_role: str | None = None, default_strength: str | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    valid: list[dict[str, Any]] = []
    problems: list[str] = []
    for index, evidence in enumerate(evidence_for(record)):
        ok, reason = validate_evidence(evidence, paragraphs)
        if not ok:
            problems.append(f"evidence[{index}]: {reason}")
            continue
        item = dict(evidence)
        item["source_id"] = str(item["source_id"])
        item["paragraph_id"] = str(item["paragraph_id"])
        item["quote"] = norm_space(item["quote"])
        item["assertion_role"] = item.get("assertion_role") or default_role or "unclear"
        if default_strength:
            item["strength"] = item.get("strength") or default_strength
        valid.append(item)
    if not evidence_for(record):
        problems.append("no evidence supplied")
    elif not valid:
        problems.append("no valid evidence remains")
    return valid, problems


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", required=True)
    args = parser.parse_args()
    work = Path(args.work)
    source_paragraphs = load_json(work / "source-paragraphs.json", {})
    paragraphs = index_paragraphs(source_paragraphs)
    case_id = source_paragraphs.get("case_id", "UNKNOWN_CASE")
    raw_e = load_json(work / "entities.raw.json", None)
    raw_r = load_json(work / "relations.raw.json", None)
    uncertainties: list[dict[str, Any]] = []
    if raw_e is None:
        uncertainties.append(rejection("entities_file", "entities.raw.json", ["Missing extraction file; create it from actual source paragraphs."]))
    if raw_r is None:
        uncertainties.append(rejection("relations_file", "relations.raw.json", ["Missing extraction file; create it from actual source paragraphs."]))
    entity_rows = raw_e.get("entities", []) if isinstance(raw_e, dict) else []
    relation_rows = raw_r.get("relations", []) if isinstance(raw_r, dict) else []
    valid_entities: list[dict[str, Any]] = []
    entity_by_id: dict[str, dict[str, Any]] = {}
    seen_ids: set[str] = set()

    for row in entity_rows:
        eid = norm_space(row.get("entity_id")) if isinstance(row, dict) else ""
        reasons: list[str] = []
        if not isinstance(row, dict):
            uncertainties.append(rejection("entity", eid or None, ["record is not an object"]))
            continue
        if not ID_RE.match(eid):
            reasons.append("entity_id is empty, too short, duplicated by unsafe characters, or outside the portable ID syntax")
        if eid in seen_ids:
            reasons.append("duplicate entity_id")
        if row.get("type") not in ENTITY_TYPES:
            reasons.append("type outside controlled entity vocabulary")
        if not norm_space(row.get("name")):
            reasons.append("name is empty")
        role = row.get("assertion_role", "unclear")
        if role not in ASSERTION_ROLES:
            reasons.append("unknown assertion_role")
        aliases = row.get("aliases", [])
        if not isinstance(aliases, list) or any(not isinstance(alias, str) for alias in aliases):
            reasons.append("aliases must be a list of surface-form strings")
        evidence, evidence_problems = clean_evidence(row, paragraphs, role)
        surface_forms = [norm_space(row.get("name"))] + [norm_space(alias) for alias in aliases if norm_space(alias)] if isinstance(aliases, list) else [norm_space(row.get("name"))]
        surface_forms = [form for form in surface_forms if form]
        evidence_texts = [norm_space(paragraphs[(ev["source_id"], ev["paragraph_id"])]["text"]).casefold() for ev in evidence]
        if surface_forms and not any(form.casefold() in text for form in surface_forms for text in evidence_texts):
            reasons.append("neither entity name nor a declared alias appears in any cited paragraph; an invented normalized name is not allowed")
        hard_problems = [p for p in evidence_problems if p.startswith("no ")]
        reasons.extend(hard_problems)
        # Invalid members are quarantined individually; valid independent evidence may remain.
        if reasons:
            uncertainties.append(rejection("entity", eid or None, reasons + [p for p in evidence_problems if p not in hard_problems]))
            continue
        seen_ids.add(eid)
        clean = dict(row)
        clean.update({"entity_id": eid, "name": norm_space(row["name"]), "aliases": sorted(set(aliases)), "assertion_role": role, "evidence": evidence})
        if evidence_problems:
            uncertainties.append(rejection("entity_evidence_member", eid, evidence_problems))
        valid_entities.append(clean)
        entity_by_id[eid] = clean

    valid_relations: list[dict[str, Any]] = []
    relation_ids: set[str] = set()
    for row in relation_rows:
        rid = norm_space(row.get("relation_id")) if isinstance(row, dict) else ""
        if not isinstance(row, dict):
            uncertainties.append(rejection("relation", rid or None, ["record is not an object"]))
            continue
        reasons: list[str] = []
        if not ID_RE.match(rid):
            reasons.append("invalid relation_id")
        if rid in relation_ids:
            reasons.append("duplicate relation_id")
        if row.get("type") not in RELATION_TYPES:
            reasons.append("type outside controlled relation vocabulary")
        head, tail = norm_space(row.get("head")), norm_space(row.get("tail"))
        if head not in entity_by_id:
            reasons.append("head is not a validated entity_id")
        if tail not in entity_by_id:
            reasons.append("tail is not a validated entity_id")
        if head == tail and head:
            reasons.append("self-loop is not an evidence relation")
        if row.get("direction_verified") is not True:
            reasons.append("direction_verified must be true after reading the original")
        strength = row.get("evidence_strength")
        if strength not in STRENGTHS:
            reasons.append("unknown evidence_strength")
        elif strength in {"tentative", "co_occurrence_only"}:
            reasons.append("tentative or co-occurrence-only material cannot become an established edge")
        role = row.get("assertion_role", "unclear")
        if role not in ASSERTION_ROLES:
            reasons.append("unknown assertion_role")
        if strength == "direct" and role != "direct_author_claim":
            reasons.append("direct strength requires direct_author_claim attribution")
        if strength == "secondary" and role not in {"authors_report_about_others", "quoted_or_background"}:
            reasons.append("secondary strength requires explicit secondary attribution")
        evidence, evidence_problems = clean_evidence(row, paragraphs, role, strength)
        reasons.extend([p for p in evidence_problems if p.startswith("no ")])
        # A one-paragraph relation cannot synthesize two independent papers into a new claim.
        endpoint_sources = set()
        for endpoint in (head, tail):
            if endpoint in entity_by_id:
                endpoint_sources.update(e["source_id"] for e in entity_by_id[endpoint]["evidence"])
        evidence_sources = {e["source_id"] for e in evidence}
        if evidence_sources and endpoint_sources and not evidence_sources.intersection(endpoint_sources):
            reasons.append("relation evidence source is disjoint from both endpoint sources")
        if reasons:
            uncertainties.append(rejection("relation", rid or None, reasons + [p for p in evidence_problems if not p.startswith("no ")]))
            continue
        relation_ids.add(rid)
        clean = dict(row)
        clean.update({"relation_id": rid, "head": head, "tail": tail, "assertion_role": role, "conditions": row.get("conditions", []), "evidence": evidence})
        if row.get("type") == "outperforms" and not clean["conditions"]:
            uncertainties.append({"kind": "missing_conditions", "record_id": rid, "status": "open", "reasons": ["Applicable metric/conditions are not supplied; do not extrapolate the superiority claim."]})
        valid_relations.append(clean)

    status = "success" if valid_entities and valid_relations else ("partial" if valid_entities else "failed")
    payload = {"case_id": case_id, "generated_at": utc_now(), "status": status, "input_entities": len(entity_rows), "valid_entities": len(valid_entities), "input_relations": len(relation_rows), "valid_relations": len(valid_relations)}
    write_json(work / "entities.validated.json", {**payload, "entities": valid_entities})
    write_json(work / "relations.validated.json", {**payload, "relations": valid_relations})
    write_json(work / "uncertainties.json", {"case_id": case_id, "items": uncertainties})
    append_trace(work, "extract_validate", status, {k: payload[k] for k in ("input_entities", "valid_entities", "input_relations", "valid_relations")})
    print(json.dumps({"status": status, "valid_entities": len(valid_entities), "valid_relations": len(valid_relations), "quarantined": len(uncertainties)}, ensure_ascii=False))
    return 0 if valid_entities else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"validate_extractions.py failed: {exc}", file=sys.stderr)
        sys.exit(2)
