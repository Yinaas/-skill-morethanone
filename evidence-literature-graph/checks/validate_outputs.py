#!/usr/bin/env python3
"""Independent deterministic output audit.

Usage: python3 checks/validate_outputs.py --input /input --output /app/output
Exit 0 = structural/evidence audit passed; exit 1 = one or more required checks failed.
"""
from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from common import index_paragraphs, load_json, validate_evidence, write_json  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    output = Path(args.output)
    case = load_json(Path(args.input) / "case.json", {})
    graph = load_json(output / "graph.json", {})
    result = load_json(output / "result.json", {})
    queries = load_json(output / "query-results.json", {}).get("queries", [])
    source_paragraphs = load_json(output / "source-paragraphs.json", {})
    paragraphs = index_paragraphs(source_paragraphs)
    checks: list[dict[str, object]] = []

    def check(name: str, passed: bool, detail: str) -> None:
        checks.append({"check": name, "passed": bool(passed), "detail": detail})

    case_id = case.get("case_id") or case.get("id")
    check("case_id", bool(case_id) and graph.get("case_id") == case_id and result.get("case_id") == case_id, "case.json, graph.json and result.json must share the actual case_id")
    contract = case.get("output_contract", {})
    if isinstance(contract, dict) and isinstance(contract.get("properties"), dict):
        fields = list(contract["properties"])
    elif isinstance(contract, dict) and isinstance(contract.get("fields"), list):
        fields = contract["fields"]
    elif isinstance(contract, dict):
        fields = [k for k in contract if k not in {"description", "required", "type", "$schema"}]
    elif isinstance(contract, list):
        fields = contract
    else:
        fields = []
    missing = [k for k in fields if k not in result]
    null_fields = [k for k in fields if result.get(k) is None]
    check("output_contract_fields", not missing, f"missing={missing}")
    check("output_contract_values", not null_fields, f"unresolved null fields={null_fields}")
    nodes, edges = graph.get("nodes", []), graph.get("edges", [])
    node_ids = [n.get("node_id") for n in nodes]
    check("node_id_unique", len(node_ids) == len(set(node_ids)) and all(node_ids), f"nodes={len(nodes)}")
    dangling = [e.get("edge_id") for e in edges if e.get("head") not in node_ids or e.get("tail") not in node_ids]
    check("edge_endpoints", not dangling, f"dangling={dangling}")
    invalid_evidence = []
    for kind, rows, id_key in (("node", nodes, "node_id"), ("edge", edges, "edge_id")):
        for row in rows:
            if not row.get("evidence"):
                invalid_evidence.append(f"{kind}:{row.get(id_key)}:missing")
            for evidence in row.get("evidence", []):
                ok, reason = validate_evidence(evidence, paragraphs)
                if not ok:
                    invalid_evidence.append(f"{kind}:{row.get(id_key)}:{reason}")
    check("all_node_edge_evidence_verbatim", not invalid_evidence, f"invalid={invalid_evidence[:12]}")
    check("query_count", len(queries) >= 3, f"executed={len(queries)}")
    absent_undetermined = [q["query_id"] for q in queries if q.get("matched_edge_count") == 0 and q.get("status") == "answered" and q.get("template") == "pair_relation"]
    check("empty_is_not_false", not absent_undetermined, f"incorrect_empty_assertions={absent_undetermined}")
    try:
        root = ET.parse(output / "graph.graphml").getroot()
        ns = {"g": "http://graphml.graphdrawing.org/xmlns"}
        graphml_nodes = root.findall(".//g:node", ns)
        graphml_edges = root.findall(".//g:edge", ns)
        check("graphml_parse", len(graphml_nodes) == len(nodes) and len(graphml_edges) == len(edges), f"graphml nodes={len(graphml_nodes)}, edges={len(graphml_edges)}")
    except (OSError, ET.ParseError) as exc:
        check("graphml_parse", False, str(exc))
    try:
        signature = (output / "graph-preview.png").read_bytes()[:8]
        check("png_preview", signature == b"\x89PNG\r\n\x1a\n", "PNG signature and actual file presence checked")
    except OSError as exc:
        check("png_preview", False, str(exc))
    check("report_sections", all((output / "report.md").exists() and section in (output / "report.md").read_text(encoding="utf-8") for section in ("## Overview", "## Entity table", "## Relation table", "## Merge and conflict records", "## Executed query results", "## Evidence index", "## Unreported, uncertain and quarantined items")), "Required report sections checked")
    passed = all(item["passed"] for item in checks)
    audit = {"schema_version": "evidence-literature-graph/output-audit-1.0", "case_id": graph.get("case_id"), "passed": passed, "checks": checks, "scope": "Structural, serialization, query and verbatim-evidence audit; does not prove exhaustive semantic extraction."}
    write_json(output / "output-validation.json", audit)
    print(json.dumps({"passed": passed, "failed_checks": [c["check"] for c in checks if not c["passed"]], "audit": str(output / "output-validation.json")}, ensure_ascii=False))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
