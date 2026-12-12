#!/usr/bin/env python3
"""Execute auditable graph queries; empty graph results never assert literature absence.

Usage: python3 query_graph.py --work /app/work [--requests /app/work/queries.request.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, deque
from pathlib import Path
from typing import Any

from common import append_trace, load_json, norm_name, stable_id, utc_now, write_json

TEMPLATES = {"entity_lookup", "neighborhood", "relation_filter", "evidence_lookup", "shortest_path", "pair_relation"}


def resolve_node(name_or_id: str, nodes: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str | None]:
    exact = [n for n in nodes if n["node_id"] == name_or_id]
    if exact:
        return exact, None
    needle = norm_name(name_or_id)
    if not needle:
        return [], "empty entity identifier"
    matches = [n for n in nodes if needle in {norm_name(n["name"])} | {norm_name(v) for v in n.get("aliases", [])}]
    return matches, None if matches else "no exact entity or alias match"


def subgraph(graph: dict[str, Any], node_ids: set[str], edges: list[dict[str, Any]]) -> dict[str, Any]:
    # Typing is intentionally simple; all returned edges and nodes retain complete evidence.
    connected = set(node_ids)
    for edge in edges:
        connected.update((edge["head"], edge["tail"]))
    return {
        "nodes": [n for n in graph["nodes"] if n["node_id"] in connected],
        "edges": edges,
        "evidence": [{"owner_kind": "edge", "owner_id": e["edge_id"], **ev} for e in edges for ev in e["evidence"]] + [{"owner_kind": "node", "owner_id": n["node_id"], **ev} for n in graph["nodes"] if n["node_id"] in connected for ev in n["evidence"]]
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", required=True)
    parser.add_argument("--requests")
    args = parser.parse_args()
    work = Path(args.work)
    graph = load_json(work / "graph.json", {})
    nodes, edges = graph.get("nodes", []), graph.get("edges", [])
    request_path = Path(args.requests) if args.requests else work / "queries.request.json"
    requests = load_json(request_path, {}).get("queries", []) if request_path.exists() else []
    by_id = {n["node_id"]: n for n in nodes}
    degree = Counter(v for e in edges for v in (e["head"], e["tail"]))
    if not requests and nodes:
        seed = sorted(nodes, key=lambda n: (-degree[n["node_id"]], n["node_id"]))[0]
        types = Counter(e["type"] for e in edges)
        requests = [
            {"query_id": "q1_entity_lookup", "template": "entity_lookup", "parameters": {"q": seed["name"]}},
            {"query_id": "q2_neighborhood", "template": "neighborhood", "parameters": {"entity_id": seed["node_id"], "direction": "both"}},
            {"query_id": "q3_relation_filter", "template": "relation_filter", "parameters": {"type": types.most_common(1)[0][0] if types else "supports"}}
        ]
    if not any(q.get("template") == "pair_relation" for q in requests) and len(nodes) >= 2:
        pairs = sorted(((a, b) for i, a in enumerate(nodes) for b in nodes[i + 1:]), key=lambda pair: (pair[0]["node_id"], pair[1]["node_id"]))
        chosen = next(((a, b) for a, b in pairs if not any(e["head"] == a["node_id"] and e["tail"] == b["node_id"] or e["head"] == b["node_id"] and e["tail"] == a["node_id"] for e in edges)), None)
        if chosen:
            requests.append({"query_id": "q_unknown_pair", "template": "pair_relation", "parameters": {"head": chosen[0]["node_id"], "tail": chosen[1]["node_id"], "type": "outperforms"}})

    results: list[dict[str, Any]] = []
    subgraph_dir = work / "query-subgraphs"
    for index, request in enumerate(requests, 1):
        template = request.get("template")
        params = request.get("parameters", {})
        qid = request.get("query_id") or stable_id("q", index, template, json.dumps(params, sort_keys=True))
        status, explanation = "answered", "Query executed against graph.json."
        matched_nodes: set[str] = set()
        matched_edges: list[dict[str, Any]] = []
        answer: Any = None
        if template not in TEMPLATES:
            status, explanation = "invalid", "Unknown query template; no query was inferred or substituted."
        elif template == "entity_lookup":
            matches, error = resolve_node(str(params.get("q", "")), nodes)
            if error:
                status, explanation = "empty", error + "; this does not prove absence from the full papers."
            elif len(matches) > 1:
                status, explanation = "ambiguous", "Multiple scoped entities match; select a node_id rather than merging by name."
            matched_nodes = {n["node_id"] for n in matches}
            answer = [{"node_id": n["node_id"], "name": n["name"], "type": n["type"], "source_ids": n["source_ids"], "aliases": n["aliases"]} for n in matches]
        elif template in {"neighborhood", "pair_relation", "shortest_path"} and template != "relation_filter":
            if template == "neighborhood":
                matches, error = resolve_node(str(params.get("entity_id") or params.get("q", "")), nodes)
                if len(matches) != 1:
                    status, explanation = ("ambiguous" if len(matches) > 1 else "empty"), (error or "Ambiguous entity; use node_id.")
                else:
                    nid = matches[0]["node_id"]
                    direction = params.get("direction", "both")
                    rtype = params.get("type")
                    matched_edges = [e for e in edges if (not rtype or e["type"] == rtype) and ((direction in {"out", "both"} and e["head"] == nid) or (direction in {"in", "both"} and e["tail"] == nid))]
                    matched_nodes = {nid}
                    answer = [{"edge_id": e["edge_id"], "type": e["type"], "head": e["head"], "tail": e["tail"]} for e in matched_edges]
                    if not matched_edges and status == "answered":
                        status = "empty"
            elif template == "pair_relation":
                head, tail, rtype = params.get("head"), params.get("tail"), params.get("type")
                matched_edges = [e for e in edges if e["head"] == head and e["tail"] == tail and (not rtype or e["type"] == rtype)]
                matched_nodes = {v for v in (head, tail) if v in by_id}
                answer = matched_edges
                if not matched_edges:
                    status, explanation = "undetermined", "No asserted edge of this directed type exists in the validated graph; this is not evidence that the papers deny the relation."
            else:
                start, goal = params.get("start"), params.get("goal")
                if start not in by_id or goal not in by_id:
                    status, explanation = "invalid", "Both start and goal must be valid node IDs."
                else:
                    adjacency: dict[str, list[tuple[str, dict[str, Any]]]] = {nid: [] for nid in by_id}
                    for edge in edges:
                        adjacency[edge["head"]].append((edge["tail"], edge))
                        if params.get("directed") is not True:
                            adjacency[edge["tail"]].append((edge["head"], edge))
                    queue = deque([start])
                    parent: dict[str, tuple[str, dict[str, Any]] | None] = {start: None}
                    while queue and goal not in parent:
                        current = queue.popleft()
                        for nxt, edge in adjacency[current]:
                            if nxt not in parent:
                                parent[nxt] = (current, edge)
                                queue.append(nxt)
                    if goal not in parent:
                        status, explanation = "undetermined", "No graph path was found; no literature-level relation is inferred."
                    else:
                        cursor = goal
                        matched_nodes = {start, goal}
                        while parent[cursor] is not None:
                            prev, edge = parent[cursor]
                            matched_edges.append(edge)
                            matched_nodes.add(prev)
                            cursor = prev
                        matched_edges.reverse()
                        answer = {"path_node_ids": sorted(matched_nodes), "path_edge_ids": [e["edge_id"] for e in matched_edges]}
        elif template == "relation_filter":
            rtype, source = params.get("type"), params.get("source_id")
            matched_edges = [e for e in edges if (not rtype or e["type"] == rtype) and (not source or source in e["source_ids"])]
            answer = [{"edge_id": e["edge_id"], "type": e["type"], "head": e["head"], "tail": e["tail"], "conditions": e["conditions"]} for e in matched_edges]
            if not matched_edges:
                status, explanation = "undetermined", "No matching validated edge was found; this is not proof of absence in either paper."
        elif template == "evidence_lookup":
            owner = params.get("edge_id") or params.get("node_id")
            edge_match = [e for e in edges if e["edge_id"] == owner]
            node_match = [n for n in nodes if n["node_id"] == owner]
            matched_edges = edge_match
            matched_nodes = {n["node_id"] for n in node_match}
            answer = {"edge_evidence": [ev for e in edge_match for ev in e["evidence"]], "node_evidence": [ev for n in node_match for ev in n["evidence"]]}
            if not edge_match and not node_match:
                status, explanation = "empty", "No graph object has this ID."
        sg = subgraph(graph, matched_nodes, matched_edges)
        result = {
            "query_id": qid,
            "template": template,
            "parameters": params,
            "executed_at": utc_now(),
            "execution_engine": "query_graph.py deterministic in-memory traversal",
            "status": status,
            "explanation": explanation,
            "answer": answer,
            "matched_node_count": len(sg["nodes"]),
            "matched_edge_count": len(sg["edges"]),
            "subgraph_path": "query-subgraphs/" + qid + ".json",
            "supporting_evidence": sg["evidence"]
        }
        write_json(subgraph_dir / (qid + ".json"), {"query_id": qid, "status": status, "explanation": explanation, **sg})
        results.append(result)
    output = {"schema_version": "evidence-literature-graph/query-results-1.0", "case_id": graph.get("case_id"), "query_count": len(results), "queries": results, "interpretation": "Empty or undetermined graph answers are scoped to validated material and never prove literature-level absence."}
    write_json(work / "query-results.json", output)
    append_trace(work, "query", "success" if len(results) >= 3 else "partial", {"query_count": len(results), "statuses": dict(Counter(r["status"] for r in results))})
    print(json.dumps({"status": "success" if len(results) >= 3 else "partial", "query_count": len(results), "statuses": dict(Counter(r["status"] for r in results))}, ensure_ascii=False))
    return 0 if len(results) >= 3 else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"query_graph.py failed: {exc}", file=sys.stderr)
        sys.exit(2)
