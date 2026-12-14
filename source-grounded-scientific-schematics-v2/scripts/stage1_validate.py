"""Stage 1: validate source-grounded entity/relation drafts.

Inputs: work/materials.json, entities.draft.json, relations.draft.json, vocabulary.
Outputs: entities.json, relations.json, uncertainties.json, conflicts.json.
Dependencies: Python standard library; drafts are authored by the Agent, not this script.
Degradation: unverified/contradictory records enter uncertainties and are excluded from factual rendering.
"""
from __future__ import annotations

import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from common import (SKILL_ROOT, WORK, RunLogger, command_string, finish,
                    normalize_space, read_json, source_id, stable_digest, write_json)

from common import resume_skip

STAGE = "1_extraction"


def source_index(materials: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["file"]: item for item in materials.get("files", [])}


def verify_source(source: dict[str, Any], index: dict[str, dict[str, Any]]) -> tuple[bool, str]:
    filename = str(source.get("file", ""))
    if filename not in index:
        return False, "source file absent from extracted materials"
    record = index[filename]
    quote = normalize_space(source.get("quote", ""))
    if not quote:
        return False, "empty source quote"
    page = source.get("page", 1)
    try:
        page = int(page)
    except (TypeError, ValueError):
        return False, "source page is not an integer"
    source["page"] = page
    locator = str(source.get("locator", ""))
    if locator:
        for cell in record.get("cells", []):
            if cell.get("locator") == locator and quote == normalize_space(cell.get("quote")):
                return True, "table cell exact match"
        if record.get("cells"):
            return False, "table locator/value mismatch"
    for item in record.get("pages", []):
        if int(item.get("page", 1)) == page and quote.casefold() in normalize_space(item.get("text", "")).casefold():
            return True, "normalized exact quote match"
    return False, "quote not found on cited page"


def normalize_draft(raw: Any, key: str) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict) and isinstance(raw.get(key), list):
        return raw[key]
    raise ValueError(f"draft must be a list or an object containing {key}")


def canonical_type(value: str, vocabulary: dict[str, Any]) -> str | None:
    lowered = value.strip().lower()
    if lowered in vocabulary["relations"]:
        return lowered
    for name, rule in vocabulary["relations"].items():
        if lowered in rule.get("synonyms", []):
            return name
    return None


def has_cycle(nodes: set[str], edges: list[dict[str, Any]]) -> bool:
    adjacency: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        adjacency[edge["source"]].append(edge["target"])
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> bool:
        if node in visiting:
            return True
        if node in visited:
            return False
        visiting.add(node)
        for target in sorted(adjacency.get(node, [])):
            if visit(target):
                return True
        visiting.remove(node)
        visited.add(node)
        return False

    return any(visit(node) for node in sorted(nodes))


def main() -> int:
    started = time.monotonic()
    logger = RunLogger(STAGE)
    if resume_skip(STAGE, logger):
        return 0
    logger.record("stage_start", command=command_string())
    materials = read_json(WORK / "materials.json")
    index = source_index(materials)
    vocabulary = read_json(SKILL_ROOT / "references" / "relation_vocabulary.json")
    raw_entities = normalize_draft(read_json(WORK / "entities.draft.json"), "entities")
    raw_relations = normalize_draft(read_json(WORK / "relations.draft.json"), "relations")
    uncertainties = []
    entities = []
    for position, item in enumerate(sorted(raw_entities, key=lambda row: str(row.get("id", row.get("label", "")))), 1):
        entity = dict(item)
        identifier = str(entity.get("id", f"entity_{position}"))
        entity["id"] = identifier
        entity["label"] = normalize_space(entity.get("label"))
        entity["kind"] = str(entity.get("kind", "entity"))
        source = dict(entity.get("source", {}))
        verified, reason = verify_source(source, index)
        source["id"] = source_id(source)
        entity["source"] = source
        entity["confidence"] = max(0.0, min(1.0, float(entity.get("confidence", 0.0))))
        entity["verified"] = verified
        label = normalize_space(entity["label"]).casefold()
        if verified and label and label not in normalize_space(source.get("quote")).casefold():
            verified = False
            entity["verified"] = False
            reason = "display label is absent from the cited quote; cite a quote containing the exact label"
        if not entity["label"]:
            entity["verified"] = False
            reason = "empty entity label"
        if not entity["verified"]:
            uncertainties.append({"element": identifier, "reason": reason, "severity": "high"})
            logger.record("source_rejected", decision="exclude ungrounded entity from rendering",
                          details={"entity": identifier, "reason": reason})
        else:
            logger.record("source_verified", details={"entity": identifier, "source_id": source["id"]})
        entities.append(entity)
    raw_counts = Counter(item["id"] for item in entities)
    for entity in entities:
        if raw_counts[entity["id"]] > 1:
            entity["verified"] = False
            reason = "duplicate entity id; all duplicate records excluded"
            uncertainties.append({"element": entity["id"], "reason": reason, "severity": "high"})
            logger.record("source_rejected", decision="exclude duplicate entity IDs", details={"entity": entity["id"]})
    valid_entities = {item["id"] for item in entities if item["verified"]}
    relations = []
    for position, item in enumerate(sorted(raw_relations, key=lambda row: str(row.get("id", ""))), 1):
        relation = dict(item)
        identifier = str(relation.get("id", f"relation_{position}"))
        relation["id"] = identifier
        relation["source"] = str(relation.get("source_entity", relation.get("from", relation.get("source", ""))))
        relation["target"] = str(relation.get("target_entity", relation.get("to", relation.get("target", ""))))
        # Evidence is kept separate from source/target endpoint fields.
        relation["evidence"] = dict(item.get("evidence", item.get("source_evidence", {})))
        relation_type = canonical_type(str(relation.get("type", "")), vocabulary)
        relation["type"] = relation_type or str(relation.get("type", ""))
        verified, reason = verify_source(relation["evidence"], index)
        relation["evidence"]["id"] = source_id(relation["evidence"])
        relation["confidence"] = max(0.0, min(1.0, float(relation.get("confidence", 0.0))))
        relation["verified"] = verified
        if not relation_type:
            relation["verified"] = False
            reason = "relation type absent from controlled vocabulary"
        elif relation["source"] not in valid_entities or relation["target"] not in valid_entities:
            relation["verified"] = False
            reason = "one or both endpoints are absent or unverified"
        elif relation["source"] == relation["target"] and relation_type != "contains":
            relation["verified"] = False
            reason = "self-loop is not supported for this relation"
        if not relation["verified"]:
            uncertainties.append({"element": identifier, "reason": reason, "severity": "high"})
            logger.record("relation_rejected", decision="exclude invalid relation", details={"relation": identifier, "reason": reason})
        else:
            logger.record("relation_verified", decision=vocabulary["relations"][relation_type]["glyph"],
                          details={"relation": identifier, "type": relation_type,
                                   "from": relation["source"], "to": relation["target"]})
        relations.append(relation)
    relation_counts = Counter(item["id"] for item in relations)
    for relation in relations:
        if relation_counts[relation["id"]] > 1:
            relation["verified"] = False
            reason = "duplicate relation id; all duplicate records excluded"
            uncertainties.append({"element": relation["id"], "reason": reason, "severity": "high"})
            logger.record("relation_rejected", decision="exclude duplicate relation IDs", details={"relation": relation["id"]})
    contains = [item for item in relations if item["verified"] and item["type"] == "contains"]
    if has_cycle(valid_entities, contains):
        for relation in contains:
            relation["verified"] = False
        uncertainties.append({"element": "contains_hierarchy", "reason": "contains relations form a cycle; nested rendering suppressed", "severity": "high"})
    conflicts = []
    pair_groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for relation in relations:
        if relation["verified"] and relation["type"] in {"activation", "inhibition"}:
            pair_groups[(relation["source"], relation["target"])].append(relation)
    for pair, group in sorted(pair_groups.items()):
        types = {item["type"] for item in group}
        if len(types) > 1:
            conflict = {"pair": list(pair), "relation_ids": sorted(item["id"] for item in group),
                        "resolution": "higher confidence wins; equal-confidence alternatives retained"}
            conflicts.append(conflict)
            uncertainties.append({"element": "_".join(pair), "reason": "contradictory activation/inhibition descriptions", "severity": "high"})
            logger.record("relation_conflict", decision=conflict["resolution"], details=conflict)
    write_json(WORK / "entities.json", {"entities": sorted(entities, key=lambda row: row["id"])})
    write_json(WORK / "relations.json", {"relations": sorted(relations, key=lambda row: row["id"])})
    write_json(WORK / "uncertainties.json", uncertainties)
    write_json(WORK / "uncertainties.stage1.json", uncertainties)
    write_json(WORK / "conflicts.json", conflicts)
    artifacts = [WORK / name for name in ("entities.json", "relations.json", "uncertainties.json", "uncertainties.stage1.json", "conflicts.json")]
    finish(STAGE, logger, started, artifacts, {"entities_verified": len(valid_entities),
           "relations_verified": sum(bool(item["verified"]) for item in relations),
           "uncertainties": len(uncertainties), "conflicts": len(conflicts)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
