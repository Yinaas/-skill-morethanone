#!/usr/bin/env python3
"""Create result.json while preserving every organizer output_contract field.

Usage: python3 finalize_result.py --input /input --work /app/work --output /app/output [--early]
Agent-supplied work/contract-values.json overrides semantic defaults for exact case fields.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from common import append_trace, deep_merge, load_json, norm_space, utc_now, write_json


def contract_keys(contract: Any) -> list[str]:
    if isinstance(contract, dict):
        if isinstance(contract.get("fields"), list):
            return [str(v) for v in contract["fields"]]
        excluded = {"description", "required", "type", "properties", "$schema"}
        if isinstance(contract.get("properties"), dict):
            return list(contract["properties"])
        return [str(k) for k in contract if k not in excluded]
    if isinstance(contract, list):
        return [str(v) for v in contract]
    return []


def semantic_value(key: str, context: dict[str, Any]) -> Any:
    normalized = key.casefold().replace("-", "_")
    graph, queries = context["graph"], context["queries"]
    if normalized == "case_id":
        return context["case_id"]
    if normalized in {"status", "run_status"}:
        return context["run_status"]
    if normalized in {"status_reason", "reason", "run_status_reason"}:
        return context["status_reason"]
    if normalized in {"entities", "entity_table", "nodes", "graph_nodes"}:
        return graph.get("nodes", [])
    if normalized in {"relations", "relation_table", "edges", "graph_edges"}:
        return graph.get("edges", [])
    if normalized in {"sources", "source_index", "provenance", "papers"}:
        return graph.get("sources", [])
    if normalized in {"queries", "query_results"}:
        return queries.get("queries", [])
    if normalized in {"uncertainty", "uncertainties", "uncertain_items", "unreported"}:
        return graph.get("uncertainties", [])
    if normalized in {"changes", "change_records"}:
        return graph.get("changes", [])
    if normalized in {"alignment", "alignment_decisions", "merge_records"}:
        return graph.get("alignment_decisions", [])
    if normalized in {"conflicts", "conflict_records", "do_not_merge"}:
        return graph.get("conflicts", [])
    if normalized in {"graph", "knowledge_graph"}:
        return graph
    if normalized in {"graph_json", "graph_path"}:
        return "graph.json"
    if normalized in {"graphml", "graphml_path"}:
        return "graph.graphml"
    if normalized in {"preview", "preview_path", "graph_preview"}:
        return "graph-preview.png"
    if normalized in {"report", "markdown_report", "report_path"}:
        return "report.md"
    if normalized in {"answer", "reading_result", "knowledge_structure", "result"}:
        return context["reading_result"]
    if normalized in {"evidence", "evidence_index", "sources_and_evidence"}:
        return context["evidence_index"]
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--work", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--early", action="store_true")
    args = parser.parse_args()
    input_dir, work, output = Path(args.input), Path(args.work), Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    case = load_json(input_dir / "case.json", {})
    inventory = load_json(work / "input-inventory.json", {})
    graph = load_json(work / "graph.json", {"nodes": [], "edges": [], "sources": [], "uncertainties": [], "changes": [], "alignment_decisions": [], "conflicts": []})
    queries = load_json(work / "query-results.json", {"queries": []})
    case_id = norm_space(inventory.get("case_id") or case.get("case_id") or case.get("id")) or "UNKNOWN_CASE"
    manifest = load_json(output / "artifact-manifest.json", {})
    preview_status = manifest.get("preview_status", "not_started")
    completed_queries = len(queries.get("queries", []))
    covered_sources = {ev["source_id"] for node in graph.get("nodes", []) for ev in node.get("evidence", [])}
    unresolved_relation_conflicts = any(item.get("decision") == "retain_both_manual_review" for item in graph.get("conflicts", []))
    incomplete = bool(inventory.get("errors")) or unresolved_relation_conflicts or any(item.get("status") == "quarantined" for item in graph.get("uncertainties", []))
    if args.early:
        run_status, status_reason = "partial", "Early recovery file: parsing or semantic extraction has not completed."
    elif not graph.get("nodes"):
        run_status, status_reason = "undetermined", "No evidence-valid entity remained; inspect input-inventory.json and uncertainties.json."
    elif len(covered_sources) < 2 or not graph.get("edges") or completed_queries < 3 or preview_status != "success" or incomplete:
        reasons = []
        if len(covered_sources) < 2:
            reasons.append("fewer than two independent sources")
        if not graph.get("edges"):
            reasons.append("no validated relation")
        if completed_queries < 3:
            reasons.append("fewer than three executed queries")
        if preview_status != "success":
            reasons.append("PNG preview not successfully generated")
        if incomplete:
            reasons.append("input errors, unresolved relation conflicts, or quarantined extraction candidates remain")
        run_status, status_reason = "partial", "; ".join(reasons)
    else:
        run_status, status_reason = "success", "All implemented integrity checks passed; scientific coverage remains bounded by the supplied paragraphs and extraction review."

    evidence_index = [{"owner_kind": kind, "owner_id": item[id_key], **ev} for kind, items, id_key in (("node", graph.get("nodes", []), "node_id"), ("edge", graph.get("edges", []), "edge_id")) for item in items for ev in item.get("evidence", [])]
    reading_result = {
        "node_count": len(graph.get("nodes", [])),
        "edge_count": len(graph.get("edges", [])),
        "source_count": len(covered_sources),
        "manifest_source_count": len(graph.get("sources", [])),
        "executed_query_count": completed_queries,
        "graph": "graph.json",
        "editable_graph": "graph.graphml",
        "preview": "graph-preview.png" if preview_status in {"success", "partial"} else None,
        "report": "report.md",
        "query_results": "query-results.json",
        "position_semantics": "organizer JATS paragraph_id; no PDF page asserted"
    }
    context = {"case_id": case_id, "graph": graph, "queries": queries, "run_status": run_status, "status_reason": status_reason, "reading_result": reading_result, "evidence_index": evidence_index}
    result: dict[str, Any] = {
        "schema_version": "evidence-literature-graph/result-1.0",
        "case_id": case_id,
        "status": run_status,
        "status_reason": status_reason,
        "generated_at": utc_now(),
        "reading_result": reading_result,
        "sources": graph.get("sources", []),
        "entities": graph.get("nodes", []),
        "relations": graph.get("edges", []),
        "alignment_decisions": graph.get("alignment_decisions", []),
        "conflicts": graph.get("conflicts", []),
        "queries": queries.get("queries", []),
        "evidence_index": evidence_index,
        "uncertainties": graph.get("uncertainties", []),
        "change_records": graph.get("changes", []),
        "limitations": ["Only supplied original text is evidence; external knowledge is not used to complete missing facts.", "Empty or undetermined query results do not establish literature-level absence."]
    }
    contract = case.get("output_contract", {})
    for key in contract_keys(contract):
        result[key] = semantic_value(key, context)
    supplied = load_json(work / "contract-values.json", {})
    if supplied:
        # Only contract fields are accepted from this adapter; built-in integrity fields cannot be inflated.
        adapter = {k: v for k, v in supplied.items() if k in contract_keys(contract)}
        result = deep_merge(result, adapter)
    missing_contract = [key for key in contract_keys(contract) if result.get(key) is None]
    if missing_contract:
        result["status"] = "partial"
        result["status_reason"] += "; unresolved output_contract fields: " + ", ".join(missing_contract)
        result["uncertainties"].append({"kind": "output_contract", "status": "open", "fields": missing_contract, "manual_handoff": "Create or correct /app/work/contract-values.json from the actual case results, not from invented content."})
    write_json(output / "result.json", result)
    # Preserve a recovery copy with the trace, without treating it as a second official result.
    write_json(work / "result.recovery.json", result)
    append_trace(work, "finalize", result["status"], {"contract_fields": len(contract_keys(contract)), "missing_contract": missing_contract, "early": args.early})
    print(json.dumps({"status": result["status"], "case_id": case_id, "contract_fields": len(contract_keys(contract)), "missing_contract": missing_contract}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"finalize_result.py failed: {exc}", file=sys.stderr)
        sys.exit(2)
