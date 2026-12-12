#!/usr/bin/env python3
"""Build a directed multigraph and record additions, removals and changed claims.

Usage: python3 build_graph.py --work /app/work [--previous-graph /input/previous-graph.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from common import append_trace, load_json, stable_id, utc_now, write_json

ROOT = Path(__file__).resolve().parent.parent


def previous_edges(previous: dict[str, Any]) -> dict[str, str]:
    result = {}
    for edge in previous.get("edges", []):
        for rid in edge.get("source_relation_ids", []):
            result[rid] = edge["edge_id"]
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", required=True)
    parser.add_argument("--previous-graph")
    args = parser.parse_args()
    work = Path(args.work)
    case_id = load_json(work / "input-inventory.json", {}).get("case_id", "UNKNOWN_CASE")
    nodes = load_json(work / "entities.aligned.json", {}).get("nodes", [])
    id_map = load_json(work / "entity-id-map.json", {})
    relations = load_json(work / "relations.validated.json", {}).get("relations", [])
    sources = load_json(work / "sources.json", {}).get("sources", [])
    decisions = load_json(work / "alignment.decisions.json", {}).get("decisions", [])
    conflicts = load_json(work / "alignment.conflicts.json", {}).get("conflicts", [])
    uncertainties = load_json(work / "uncertainties.json", {}).get("items", [])
    ontology = load_json(ROOT / "schema" / "ontology.json", {})
    node_types = {n["node_id"]: n["type"] for n in nodes}
    previous = load_json(args.previous_graph, {}) if args.previous_graph else load_json(work / "previous-graph.json", {})
    old_edges = previous_edges(previous) if isinstance(previous, dict) else {}
    edges: list[dict[str, Any]] = []

    for relation in relations:
        head, tail = id_map.get(relation["head"]), id_map.get(relation["tail"])
        reasons = []
        if not head or not tail:
            reasons.append("aligned endpoint missing")
        elif head == tail:
            reasons.append("alignment produced a self-loop; relation quarantined for review")
        rtype = relation["type"]
        rule = ontology.get("relation_types", {}).get(rtype, {})
        if head in node_types and node_types[head] not in rule.get("head", []):
            reasons.append("head type violates relation domain")
        if tail in node_types and node_types[tail] not in rule.get("tail", []):
            reasons.append("tail type violates relation range")
        if reasons:
            uncertainties.append({"kind": "relation_schema_violation", "record_id": relation["relation_id"], "status": "quarantined", "reasons": reasons, "manual_handoff": "Inspect the original and alignment decisions; do not reverse an edge merely to satisfy the schema."})
            continue
        rid = relation["relation_id"]
        evidence = relation["evidence"]
        edge = {
            "edge_id": old_edges.get(rid, stable_id("e", rid)),
            "type": rtype,
            "head": head,
            "tail": tail,
            "source_ids": sorted({e["source_id"] for e in evidence}),
            "source_relation_ids": [rid],
            "conditions": relation.get("conditions", []),
            "evidence_strength": relation["evidence_strength"],
            "assertion_role": relation["assertion_role"],
            "direction_verified": True,
            "uncertainty": relation.get("uncertainty"),
            "evidence": evidence
        }
        edges.append(edge)

    # Opposite directed claims are both retained and surfaced; neither is averaged or deleted.
    for edge in list(edges):
        reverse = [other for other in edges if other["head"] == edge["tail"] and other["tail"] == edge["head"] and other["type"] == edge["type"]]
        for other in reverse:
            pair = tuple(sorted((edge["edge_id"], other["edge_id"])))
            if edge["type"] == "outperforms" and not any(tuple(sorted((c.get("edge_ids", ["", ""])))) == pair for c in conflicts):
                conflicts.append({
                    "kind": "relation_direction_conflict",
                    "edge_ids": list(pair),
                    "node_ids": [edge["head"], edge["tail"]],
                    "relation_type": edge["type"],
                    "decision": "retain_both_manual_review",
                    "justification": "Opposite directed claims have separate evidence. Conditions and sources must be compared; neither is automatically retracted.",
                    "evidence": edge["evidence"] + other["evidence"]
                })
    support_pairs: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for edge in edges:
        if edge["type"] in {"supports", "contradicts"}:
            support_pairs.setdefault((edge["head"], edge["tail"]), []).append(edge)
    for (head, tail), items in support_pairs.items():
        if len({item["type"] for item in items}) > 1:
            conflicts.append({"kind": "relation_type_conflict", "node_ids": [head, tail], "edge_ids": [e["edge_id"] for e in items], "decision": "retain_both_manual_review", "justification": "Support and contradiction claims for the same ordered pair require source/condition review.", "evidence": [ev for item in items for ev in item["evidence"]]})

    changes: list[dict[str, Any]] = []
    if previous:
        old_nodes = {n["node_id"]: n for n in previous.get("nodes", [])}
        new_nodes = {n["node_id"]: n for n in nodes}
        for nid in sorted(new_nodes.keys() - old_nodes.keys()):
            changes.append({"operation": "add_node", "node_id": nid, "reason": "No previous node with this stable identity."})
        for nid in sorted(old_nodes.keys() - new_nodes.keys()):
            changes.append({"operation": "remove_node", "node_id": nid, "reason": "No longer supported in the new validated input; removal requires reviewer acknowledgement."})
        for nid in sorted(new_nodes.keys() & old_nodes.keys()):
            fields = [k for k in ("name", "aliases", "source_ids", "member_entity_ids", "evidence") if new_nodes[nid].get(k) != old_nodes[nid].get(k)]
            changes.append({"operation": "update_node" if fields else "retain_node", "node_id": nid, "changed_fields": fields})
        old_edge_map = {e["edge_id"]: e for e in previous.get("edges", [])}
        new_edge_map = {e["edge_id"]: e for e in edges}
        for eid in sorted(new_edge_map.keys() - old_edge_map.keys()):
            changes.append({"operation": "add_edge", "edge_id": eid, "reason": "New validated relation."})
        for eid in sorted(old_edge_map.keys() - new_edge_map.keys()):
            changes.append({"operation": "remove_edge", "edge_id": eid, "reason": "Previous relation is not present in the new validated input; inspect rather than infer retraction."})
        for eid in sorted(new_edge_map.keys() & old_edge_map.keys()):
            fields = [k for k in ("head", "tail", "type", "conditions", "evidence") if new_edge_map[eid].get(k) != old_edge_map[eid].get(k)]
            changes.append({"operation": "update_edge" if fields else "retain_edge", "edge_id": eid, "changed_fields": fields})
    else:
        changes.append({"operation": "baseline_created", "reason": "No previous graph was supplied; no incremental preservation claim is made."})

    graph = {
        "schema_version": "evidence-literature-graph/graph-1.0",
        "case_id": case_id,
        "generated_at": utc_now(),
        "directed": True,
        "multigraph": True,
        "position_semantics": "paragraph_id refers to organizer JATS paragraphs, never PDF pages",
        "sources": sources,
        "nodes": sorted(nodes, key=lambda n: n["node_id"]),
        "edges": sorted(edges, key=lambda e: e["edge_id"]),
        "alignment_decisions": decisions,
        "conflicts": conflicts,
        "uncertainties": uncertainties,
        "changes": changes
    }
    write_json(work / "graph.json", graph)
    write_json(work / "uncertainties.json", {"case_id": case_id, "items": uncertainties})
    write_json(work / "changes.json", {"case_id": case_id, "changes": changes})
    write_json(work / "conflicts.json", {"case_id": case_id, "conflicts": conflicts})
    append_trace(work, "build_graph", "success" if edges else "partial", {"nodes": len(nodes), "edges": len(edges), "uncertainties": len(uncertainties), "incremental": bool(previous)})
    print(json.dumps({"status": "success" if edges else "partial", "nodes": len(nodes), "edges": len(edges), "uncertainties": len(uncertainties)}, ensure_ascii=False))
    return 0 if nodes else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"build_graph.py failed: {exc}", file=sys.stderr)
        sys.exit(2)
