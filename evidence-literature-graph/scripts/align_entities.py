#!/usr/bin/env python3
"""Deterministic, conservative entity alignment with stable IDs and audit records.

Usage: python3 align_entities.py --work /app/work [--previous-graph /input/previous-graph.json]
Cross-source aliases are candidates until alignment.input.json records a reviewed merge.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path
from typing import Any

from common import append_trace, load_json, norm_name, norm_space, stable_id, utc_now, write_json

BASES = {"explicit_full_name_abbreviation", "explicit_alias_in_text", "exact_typed_name_same_scope", "reviewed_cross_source_alias", "same_name_different_scope", "homonym_or_distinct_instance", "insufficient_evidence"}


class UnionFind:
    def __init__(self, values: list[str]):
        self.parent = {v: v for v in values}

    def find(self, value: str) -> str:
        while self.parent[value] != value:
            self.parent[value] = self.parent[self.parent[value]]
            value = self.parent[value]
        return value

    def union(self, a: str, b: str) -> None:
        aa, bb = self.find(a), self.find(b)
        if aa == bb:
            return
        if aa < bb:
            aa, bb = bb, aa
        self.parent[bb] = aa


def sources(entity: dict[str, Any]) -> set[str]:
    return {e["source_id"] for e in entity.get("evidence", [])}


def names(entity: dict[str, Any]) -> set[str]:
    return {norm_name(entity["name"])} | {norm_name(v) for v in entity.get("aliases", []) if norm_name(v)}


def anchor(entity: dict[str, Any]) -> str:
    src = sorted(sources(entity))[0]
    return stable_id("n", src, entity["type"], norm_name(entity["name"]), norm_space(entity.get("identity_scope", "")))


def pair_reason(a: dict[str, Any], b: dict[str, Any]) -> str | None:
    if a["type"] != b["type"] or not names(a).intersection(names(b)):
        return None
    sa, sb = sources(a), sources(b)
    same_scope = norm_space(a.get("identity_scope")) and norm_space(a.get("identity_scope")) == norm_space(b.get("identity_scope"))
    if len(sa) == 1 and sa == sb and same_scope:
        return "exact_typed_name_same_scope"
    return "cross_source_or_scope_candidate"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", required=True)
    parser.add_argument("--previous-graph")
    args = parser.parse_args()
    work = Path(args.work)
    payload = load_json(work / "entities.validated.json", {})
    entities = payload.get("entities", [])
    by_id = {e["entity_id"]: e for e in entities}
    ids = sorted(by_id)
    uf = UnionFind(ids)
    decisions: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    candidate_pairs: dict[tuple[str, str], dict[str, Any]] = {}
    for i, a_id in enumerate(ids):
        for b_id in ids[i + 1:]:
            reason = pair_reason(by_id[a_id], by_id[b_id])
            if not reason:
                continue
            pair = tuple(sorted((a_id, b_id)))
            candidate_pairs[pair] = {"entity_ids": list(pair), "candidate_basis": reason, "evidence": [by_id[x]["evidence"][0] for x in pair]}
            if reason == "exact_typed_name_same_scope":
                uf.union(a_id, b_id)
                decisions.append({"entity_ids": list(pair), "decision": "merge", "basis": reason, "justification": "Same type and normalized name within one source and an explicitly identical non-empty identity scope.", "automatic": True, "evidence": candidate_pairs[pair]["evidence"]})

    supplied = load_json(work / "alignment.input.json", {"decisions": []})
    for index, decision in enumerate(supplied.get("decisions", [])):
        members = sorted(set(norm_space(v) for v in decision.get("entity_ids", []) if norm_space(v)))
        record = dict(decision)
        record["entity_ids"] = members
        verdict = decision.get("decision")
        basis = decision.get("basis")
        rationale = norm_space(decision.get("justification"))
        problems = []
        if len(members) < 2 or any(v not in by_id for v in members):
            problems.append("decision must name at least two validated entity IDs")
        if verdict not in {"merge", "keep_separate", "undetermined"}:
            problems.append("invalid alignment decision")
        if basis not in BASES:
            problems.append("invalid or missing alignment basis")
        if len(rationale) < 8:
            problems.append("an evidence-based justification is required")
        if members and len({by_id[v]["type"] for v in members if v in by_id}) > 1:
            problems.append("different entity types cannot be merged")
        record["evidence"] = [ev for v in members if v in by_id for ev in by_id[v]["evidence"]]
        if problems:
            record.update({"decision": "undetermined", "validation_problems": problems})
            conflicts.append(record)
            continue
        record["automatic"] = False
        decisions.append(record)
        if verdict == "merge":
            for member in members[1:]:
                uf.union(members[0], member)
        else:
            conflicts.append(record)

    decided_pairs = {tuple(sorted(pair)) for d in decisions for pair in combinations(d["entity_ids"], 2)}
    for pair, candidate in candidate_pairs.items():
        if pair not in decided_pairs:
            pending = {**candidate, "decision": "undetermined", "basis": "insufficient_evidence", "justification": "A name/alias match alone cannot establish cross-paper identity or identical study scope."}
            decisions.append(pending)
            conflicts.append(pending)

    groups: dict[str, list[str]] = defaultdict(list)
    for eid in ids:
        groups[uf.find(eid)].append(eid)
    previous = load_json(args.previous_graph, {}) if args.previous_graph else load_json(work / "previous-graph.json", {})
    previous_ids: dict[str, str] = {}
    for node in previous.get("nodes", []) if isinstance(previous, dict) else []:
        for member in node.get("member_entity_ids", []):
            previous_ids[member] = node["node_id"]

    aligned: list[dict[str, Any]] = []
    id_map: dict[str, str] = {}
    for members in sorted((sorted(v) for v in groups.values()), key=lambda v: v[0]):
        old_ids = sorted({previous_ids[v] for v in members if v in previous_ids})
        node_id = old_ids[0] if old_ids else min(anchor(by_id[v]) for v in members)
        if len(old_ids) > 1:
            conflicts.append({"kind": "previous_id_conflict", "entity_ids": members, "decision": "manual_review_required", "previous_node_ids": old_ids, "justification": "Multiple previous nodes were merged; the lexicographically first ID is retained and all predecessors must be reviewed."})
        records = [by_id[v] for v in members]
        entity_type = records[0]["type"]
        canonical = records[0]["name"]
        evidence = [ev for rec in records for ev in rec["evidence"]]
        aliases = sorted({rec["name"] for rec in records} | {a for rec in records for a in rec.get("aliases", [])} - {canonical})
        node = {
            "node_id": node_id,
            "type": entity_type,
            "name": canonical,
            "aliases": aliases,
            "identity_scope": sorted({norm_space(r.get("identity_scope")) for r in records if norm_space(r.get("identity_scope"))}),
            "source_ids": sorted({ev["source_id"] for ev in evidence}),
            "member_entity_ids": members,
            "assertion_roles": sorted({r.get("assertion_role", "unclear") for r in records}),
            "attributes": [dict(r.get("attributes", {}), member_entity_id=r["entity_id"]) for r in records if r.get("attributes")],
            "certainty": sorted({norm_space(r.get("certainty", "stated")) for r in records}),
            "evidence": evidence
        }
        aligned.append(node)
        for member in members:
            id_map[member] = node_id

    write_json(work / "entities.aligned.json", {"case_id": payload.get("case_id"), "generated_at": utc_now(), "nodes": aligned})
    write_json(work / "entity-id-map.json", id_map)
    write_json(work / "alignment.decisions.json", {"case_id": payload.get("case_id"), "decisions": decisions})
    write_json(work / "alignment.pending.json", {"candidate_pairs": list(candidate_pairs.values())})
    write_json(work / "alignment.conflicts.json", {"case_id": payload.get("case_id"), "conflicts": conflicts})
    append_trace(work, "align", "success", {"input_entities": len(entities), "aligned_nodes": len(aligned), "decisions": len(decisions), "conflicts": len(conflicts)})
    print(json.dumps({"status": "success", "input_entities": len(entities), "aligned_nodes": len(aligned), "candidate_pairs": len(candidate_pairs), "conflicts": len(conflicts)}, ensure_ascii=False))
    return 0 if aligned else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"align_entities.py failed: {exc}", file=sys.stderr)
        sys.exit(2)
