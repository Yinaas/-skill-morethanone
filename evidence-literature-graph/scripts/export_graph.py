#!/usr/bin/env python3
"""Export JSON, GraphML, query subgraphs, Markdown evidence report and PNG preview.

Usage: python3 export_graph.py --work /app/work --output /app/output
PNG generation uses Matplotlib with a deterministic clustered, layered layout.
"""
from __future__ import annotations

import argparse
import html
import json
import math
import shutil
import sys
import textwrap
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from typing import Any

from common import append_trace, load_json, norm_space, sha256_file, utc_now, write_json

COLORS = {"researcher": "#8E6CBE", "material": "#2E9D78", "method": "#3478B9", "task": "#D18B27", "metric": "#C65D7B", "conclusion": "#63717D"}


def cell(value: Any, limit: int = 220) -> str:
    text = norm_space(value).replace("|", "\\|")
    return text if len(text) <= limit else text[:limit - 1] + "…"


def evidence_label(evidence: list[dict[str, Any]]) -> str:
    return "; ".join(f"{e['source_id']}:{e['paragraph_id']}" for e in evidence)


def json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def export_graphml(graph: dict[str, Any], path: Path) -> None:
    ns = "http://graphml.graphdrawing.org/xmlns"
    ET.register_namespace("", ns)
    root = ET.Element(f"{{{ns}}}graphml")
    attrs = [("n_name", "node", "name"), ("n_type", "node", "type"), ("n_aliases", "node", "aliases"), ("n_sources", "node", "source_ids"), ("n_scope", "node", "identity_scope"), ("n_evidence", "node", "evidence"), ("e_type", "edge", "type"), ("e_sources", "edge", "source_ids"), ("e_conditions", "edge", "conditions"), ("e_strength", "edge", "evidence_strength"), ("e_evidence", "edge", "evidence")]
    for kid, domain, attr in attrs:
        ET.SubElement(root, f"{{{ns}}}key", {"id": kid, "for": domain, "attr.name": attr, "attr.type": "string"})
    holder = ET.SubElement(root, f"{{{ns}}}graph", {"id": graph.get("case_id", "case"), "edgedefault": "directed"})
    for node in graph["nodes"]:
        element = ET.SubElement(holder, f"{{{ns}}}node", {"id": node["node_id"]})
        for kid, _, attr in attrs[:6]:
            value = node.get(attr, "")
            data = ET.SubElement(element, f"{{{ns}}}data", {"key": kid})
            data.text = value if isinstance(value, str) else json_text(value)
    for edge in graph["edges"]:
        element = ET.SubElement(holder, f"{{{ns}}}edge", {"id": edge["edge_id"], "source": edge["head"], "target": edge["tail"]})
        for kid, _, attr in attrs[6:]:
            value = edge.get(attr, "")
            data = ET.SubElement(element, f"{{{ns}}}data", {"key": kid})
            data.text = value if isinstance(value, str) else json_text(value)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def node_render_label(node: dict[str, Any]) -> str:
    """Show scoped observations without changing the verbatim entity name."""
    label = node["name"]
    attributes = node.get("attributes", [])
    if not attributes:
        return label
    values = attributes[0]
    if node["type"] == "metric":
        observation = " ".join(norm_space(values.get(k)) for k in ("value", "unit") if norm_space(values.get(k)))
        subject = norm_space(values.get("subject"))
        condition = norm_space(values.get("condition"))
        if observation:
            label += "\n" + observation
        if subject or condition:
            label += "\n" + " | ".join(v for v in (subject, condition) if v)
    elif node["type"] == "material" and norm_space(values.get("sample")):
        label += "\nsample " + norm_space(values["sample"])
    return label


def render_preview(graph: dict[str, Any], path: Path) -> tuple[str, str | None]:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.lines import Line2D
        from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Patch, Rectangle
    except ImportError as exc:
        return "unavailable", f"Matplotlib is unavailable: {exc}. JSON and GraphML remain usable; install the documented dependency and rerun export."

    nodes, edges = graph["nodes"], graph["edges"]
    if not nodes:
        fig, ax = plt.subplots(figsize=(10, 4))
        ax.text(0.5, 0.5, "No validated graph nodes\nSee uncertainties.json", ha="center", va="center", fontsize=15)
        ax.axis("off")
        fig.savefig(path, dpi=160, bbox_inches="tight")
        plt.close(fig)
        return "partial", "The preview records an empty graph; no scientific layout is claimed."

    clusters: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for node in nodes:
        source_label = " / ".join(node.get("source_ids", [])) or "UNKNOWN SOURCE"
        clusters[source_label].append(node)
    cluster_order = sorted(clusters, key=lambda key: (len(key.split(" / ")) > 1, key))
    positions: dict[str, tuple[float, float, float, float, int]] = {}
    cluster_info: list[tuple[str, float, float, float]] = []
    max_height = 0.0
    for ci, source_label in enumerate(cluster_order):
        ordered = sorted(clusters[source_label], key=lambda n: (list(COLORS).index(n["type"]), n["name"].casefold(), n["node_id"]))
        x = ci * 4.6
        y = 0.0
        previous_type = None
        for node in ordered:
            if previous_type is not None and node["type"] != previous_type:
                y -= 0.8
            previous_type = node["type"]
            lines = textwrap.wrap(node_render_label(node), width=23, break_long_words=False, break_on_hyphens=False) or [node_render_label(node)]
            height = max(1.05, 0.38 * len(lines) + 0.65)
            y -= height / 2
            positions[node["node_id"]] = (x, y, 3.35, height, len(lines))
            y -= height / 2 + 0.55
        height_total = -y
        max_height = max(max_height, height_total)
        cluster_info.append((source_label, x, 1.0, height_total + 1.0))
    node_map = {n["node_id"]: n for n in nodes}
    fig_width = max(11.0, 4.9 * len(cluster_order) + 2.0)
    fig_height = min(55.0, max(8.0, max_height * 0.75 + 3.5))
    fig, ax = plt.subplots(figsize=(fig_width, fig_height))
    for label, x, top, height in cluster_info:
        ax.add_patch(Rectangle((x - 2.05, top - height), 4.1, height, facecolor="#F4F6F8", edgecolor="#C9D1D8", linewidth=0.8, zorder=0))
        ax.text(x, top - 0.2, textwrap.fill(label, 30), ha="center", va="top", fontsize=10, weight="bold", color="#26333D")

    def overlaps(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
        ax_, ay_, aw, ah = a
        bx, by, bw, bh = b
        return abs(ax_ - bx) < (aw + bw) / 2 and abs(ay_ - by) < (ah + bh) / 2

    pair_counts: dict[tuple[str, str], int] = defaultdict(int)
    # Greedy deterministic placement avoids both node boxes and other relation labels.
    label_boxes = [(x, y, w + 0.22, h + 0.18) for x, y, w, h, _ in positions.values()]
    for edge in sorted(edges, key=lambda item: item["edge_id"]):
        if edge["head"] not in positions or edge["tail"] not in positions:
            continue
        pair = tuple(sorted((edge["head"], edge["tail"])))
        offset_index = pair_counts[pair]
        pair_counts[pair] += 1
        x1, y1, w1, h1, _ = positions[edge["head"]]
        x2, y2, w2, h2, _ = positions[edge["tail"]]
        start = (x1 + (w1 / 2 if x2 >= x1 else -w1 / 2), y1)
        end = (x2 - (w2 / 2 if x2 >= x1 else -w2 / 2), y2)
        rad = (0.08 + 0.055 * (offset_index % 5)) * (-1 if offset_index % 2 else 1)
        patch = FancyArrowPatch(start, end, arrowstyle="-|>", mutation_scale=10, linewidth=0.8, color="#596873", alpha=0.73, connectionstyle=f"arc3,rad={rad}", shrinkA=2, shrinkB=2, zorder=1)
        ax.add_patch(patch)
        label_w, label_h = 0.65 + 0.095 * len(edge["type"]), 0.34
        choices = []
        for t in (0.5, 0.3, 0.7, 0.17, 0.83):
            for dx in (0.0, 0.5, -0.5, 0.9, -0.9):
                for dy in (0.24, -0.24, 0.52, -0.52, 0.82, -0.82):
                    lx = x1 + (x2 - x1) * t + dx
                    ly = y1 + (y2 - y1) * t + dy
                    candidate = (lx, ly, label_w, label_h)
                    if not any(overlaps(candidate, other) for other in label_boxes):
                        score = abs(t - 0.5) + 0.12 * abs(dx) + 0.08 * abs(dy)
                        choices.append((score, lx, ly))
        if choices:
            _, label_x, label_y = min(choices)
        else:
            # Still retain the complete label if an extremely dense graph has no free preferred slot.
            label_x, label_y = (x1 + x2) / 2, (y1 + y2) / 2 + 1.2 + 0.34 * offset_index
        label_boxes.append((label_x, label_y, label_w, label_h))
        ax.text(label_x, label_y, edge["type"], fontsize=7.0, color="#31434F", ha="center", va="center", bbox={"boxstyle": "round,pad=0.12", "facecolor": "white", "edgecolor": "#D6DDE2", "linewidth": 0.35, "alpha": 0.96}, zorder=5)

    for node in nodes:
        x, y, width, height, _ = positions[node["node_id"]]
        color = COLORS[node["type"]]
        box = FancyBboxPatch((x - width / 2, y - height / 2), width, height, boxstyle="round,pad=0.08,rounding_size=0.11", facecolor=color, edgecolor="#FFFFFF", linewidth=1.0, zorder=3)
        ax.add_patch(box)
        label = textwrap.fill(node_render_label(node), width=23, break_long_words=False, break_on_hyphens=False)
        ax.text(x, y + 0.09, label, ha="center", va="center", color="white", fontsize=7.6, wrap=True, zorder=4)
        ax.text(x, y - height / 2 + 0.12, node["type"], ha="center", va="bottom", color="white", fontsize=5.8, alpha=0.95, zorder=4)
    ax.set_xlim(-2.35, (len(cluster_order) - 1) * 4.6 + 2.35)
    ax.set_ylim(-max_height - 1.0, 1.9)
    ax.set_aspect("equal", adjustable="box")
    ax.axis("off")
    handles = [Patch(facecolor=COLORS[k], edgecolor="none", label=k) for k in COLORS]
    handles.append(Line2D([0], [0], color="#596873", marker=">", label="directed relation; label = type"))
    ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, 1.045), ncol=4, frameon=False, fontsize=8)
    ax.set_title(f"Evidence-bound literature graph | {graph.get('case_id', 'UNKNOWN_CASE')}\nClusters = source scope; node positions are deterministic; paragraph evidence is in graph.json", fontsize=11, pad=42)
    fig.savefig(path, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return "success", None


def make_report(graph: dict[str, Any], queries: dict[str, Any], validation: dict[str, Any], preview_status: str) -> str:
    nodes, edges = graph["nodes"], graph["edges"]
    names = {n["node_id"]: n["name"] for n in nodes}
    rows = [
        "# Evidence-bound literature knowledge graph",
        "",
        "## Overview",
        "",
        f"- Case ID: `{cell(graph.get('case_id'))}`",
        f"- Sources: **{len(graph.get('sources', []))}**; aligned nodes: **{len(nodes)}**; validated edges: **{len(edges)}**.",
        f"- Extraction validation: **{cell(validation.get('status', 'unknown'))}**; preview export: **{preview_status}**.",
        "- All paragraph locations are organizer JATS paragraph IDs. No PDF page location is asserted.",
        "- Edges preserve attribution, direction, conditions and scoped evidence. A graph absence is not literature-level proof of absence.",
        "",
        "## Source index",
        "",
        "| source_id | DOI | title | body files |",
        "|---|---|---|---|"
    ]
    for source in graph.get("sources", []):
        rows.append(f"| `{cell(source.get('source_id'))}` | {cell(source.get('doi') or 'not reported in input metadata')} | {cell(source.get('title') or 'not reported in input metadata')} | {cell(', '.join(source.get('body_files', [])))} |")
    rows += ["", "## Entity table", "", "| node_id | type | name | aliases | reported attributes | source scope | evidence (JATS) |", "|---|---|---|---|---|---|---|"]
    for node in nodes:
        rows.append(f"| `{node['node_id']}` | {node['type']} | {cell(node['name'])} | {cell('; '.join(node.get('aliases', [])))} | {cell(json_text(node.get('attributes', [])))} | {cell('; '.join(node.get('identity_scope', [])) or 'scope not separately specified')} | {cell(evidence_label(node['evidence']))} |")
    rows += ["", "## Relation table", "", "| edge_id | type and direction | conditions | attribution / strength | evidence (JATS) |", "|---|---|---|---|---|"]
    for edge in edges:
        relation = f"{cell(names.get(edge['head'], edge['head']))} —**{edge['type']}**→ {cell(names.get(edge['tail'], edge['tail']))}"
        rows.append(f"| `{edge['edge_id']}` | {relation} | {cell(json_text(edge.get('conditions', [])))} | {edge['assertion_role']} / {edge['evidence_strength']} | {cell(evidence_label(edge['evidence']))} |")
    rows += ["", "## Merge and conflict records", ""]
    if not graph.get("alignment_decisions") and not graph.get("conflicts"):
        rows.append("No alias candidate or alignment decision was recorded; this is not proof that no aliases exist.")
    for record in graph.get("alignment_decisions", []):
        rows.append(f"- `{cell(record.get('entity_ids'))}`: **{cell(record.get('decision'))}**, basis `{cell(record.get('basis'))}`. {cell(record.get('justification'))}")
    for record in graph.get("conflicts", []):
        rows.append(f"- Conflict/do-not-merge: `{cell(record.get('entity_ids', record.get('kind')))}`; {cell(record.get('justification', record.get('validation_problems', record.get('reason'))))}")
    rows += ["", "## Executed query results", ""]
    for query in queries.get("queries", []):
        rows += [f"### {query['query_id']} · {query['template']}", "", f"- Status: **{query['status']}**; nodes: {query['matched_node_count']}; edges: {query['matched_edge_count']}.", f"- Parameters: `{cell(json_text(query['parameters']), 700)}`", f"- Interpretation: {cell(query['explanation'], 600)}", f"- Result subgraph: `{query['subgraph_path']}`", f"- Supporting evidence records: {len(query['supporting_evidence'])}.", ""]
    rows += ["## Evidence index", "", "| owner | source_id | JATS paragraph_id | verbatim short quote |", "|---|---|---|---|"]
    for kind, items, id_key in (("node", nodes, "node_id"), ("edge", edges, "edge_id")):
        for item in items:
            for evidence in item["evidence"]:
                rows.append(f"| {kind} `{item[id_key]}` | `{cell(evidence['source_id'])}` | `{cell(evidence['paragraph_id'])}` | {cell(evidence['quote'], 500)} |")
    rows += ["", "## Unreported, uncertain and quarantined items", ""]
    if not graph.get("uncertainties"):
        rows.append("No validator-generated uncertainty items. This absence is limited to the implemented checks and is not a proof of complete scientific coverage.")
    for item in graph.get("uncertainties", []):
        rows.append(f"- **{cell(item.get('kind'))}** `{cell(item.get('record_id'))}` — {cell(item.get('reasons', item.get('justification', item)), 700)}")
    rows += ["", "## Change records", ""]
    for change in graph.get("changes", []):
        rows.append(f"- `{cell(change.get('operation'))}`: `{cell(change.get('node_id', change.get('edge_id', 'baseline')))}`; {cell(change.get('reason', ''))}")
    rows.append("")
    return "\n".join(rows)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    work, output = Path(args.work), Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    graph = load_json(work / "graph.json", {})
    queries = load_json(work / "query-results.json", {})
    validation = load_json(work / "relations.validated.json", {})
    write_json(output / "graph.json", graph)
    export_graphml(graph, output / "graph.graphml")
    for name in ("query-results.json", "uncertainties.json", "changes.json", "alignment.decisions.json", "alignment.conflicts.json", "conflicts.json", "source-paragraphs.json"):
        if (work / name).exists():
            shutil.copy2(work / name, output / name)
    if (work / "query-subgraphs").exists():
        if (output / "query-subgraphs").exists():
            shutil.rmtree(output / "query-subgraphs")
        shutil.copytree(work / "query-subgraphs", output / "query-subgraphs")
    preview_status, preview_warning = render_preview(graph, output / "graph-preview.png")
    report = make_report(graph, queries, validation, preview_status)
    (output / "report.md").write_text(report, encoding="utf-8")
    if preview_warning:
        uncertainty_file = work / "uncertainties.json"
        payload = load_json(uncertainty_file, {"items": []})
        payload.setdefault("items", []).append({"kind": "preview_export", "record_id": "graph-preview.png", "status": preview_status, "reasons": [preview_warning], "manual_handoff": "Install Matplotlib or inspect graph.graphml in Cytoscape."})
        write_json(uncertainty_file, payload)
        shutil.copy2(uncertainty_file, output / "uncertainties.json")
    files = []
    for path in sorted(p for p in output.rglob("*") if p.is_file()):
        files.append({"path": str(path.relative_to(output)), "bytes": path.stat().st_size, "sha256": sha256_file(path)})
    write_json(output / "artifact-manifest.json", {"case_id": graph.get("case_id"), "generated_at": utc_now(), "preview_status": preview_status, "files": files})
    append_trace(work, "export", "success" if preview_status == "success" else "partial", {"preview": preview_status, "artifact_count": len(files)})
    print(json.dumps({"status": "success" if preview_status == "success" else "partial", "preview": preview_status, "output": str(output)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"export_graph.py failed: {exc}", file=sys.stderr)
        sys.exit(2)
