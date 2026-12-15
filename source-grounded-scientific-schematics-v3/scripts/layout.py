"""Route A to Graphviz dot; routes B/C and failures use deterministic fallback layout.

Inputs: figure_spec.json, route.json, env_summary.json, verified semantic records.
Outputs: layout.json; Graphviz DOT/plain evidence for route A when available.
Dependencies: optional dot; stdlib Sugiyama-lite fallback, no LLM coordinates.
Degradation: any dot execution/parse error is logged before fallback; no silent success claim.
"""
from __future__ import annotations

import shlex
import time
from collections import defaultdict
from pathlib import Path

from common import (SKILL_ROOT, WORK, RunLogger, element_id, finish, read_json, slug, write_json)
from stage3_layout import (boxes_outside, display_width, label_box, labels_overlap,
                           noncontainer_overlap, text_lines)
import layout_fallback


def quote(value: str) -> str:
    return '"' + value.replace('"', '\\"') + '"'


def graphviz_layout(spec: dict, entities: dict, relations: dict, dot: str, logger: RunLogger) -> dict:
    figure = spec["figures"][0]
    selected = {key: entities[key] for key in figure["entity_ids"]}
    edges = [relations[key] for key in figure["relation_ids"]]
    contains = [edge for edge in edges if edge["type"] == "contains"]
    children = defaultdict(list)
    for edge in contains:
        children[edge["source"]].append(edge["target"])
    containers = set(children)
    drawable_nodes = sorted(key for key in selected if key not in containers)
    dot_names = {key: f"n{index}" for index, key in enumerate(drawable_nodes)}
    lines = ["digraph G {", 'graph [rankdir=LR, nodesep="0.35", ranksep="0.8", splines=ortho, pad="0.25"];',
             'node [shape=box, style="rounded,filled", fillcolor="#F4F7F9", color="#4A5560", fontname="DejaVu Sans"];',
             'edge [color="#4A5560", penwidth=1.2];']
    emitted = set()
    def cluster(parent: str) -> None:
        lines.append(f"subgraph cluster_{slug(parent)} {{")
        lines.append(f"label={quote(selected[parent]['label'])};")
        for child in sorted(children[parent]):
            if child in children:
                cluster(child)
            elif child in dot_names:
                lines.append(f"{dot_names[child]} [label={quote(selected[child]['label'])}];")
                emitted.add(child)
        lines.append("}")
    for parent in sorted(containers):
        if not any(parent in values for values in children.values()):
            cluster(parent)
    for key in drawable_nodes:
        if key not in emitted:
            lines.append(f"{dot_names[key]} [label={quote(selected[key]['label'])}];")
    parallel_groups = defaultdict(list)
    for edge in edges:
        if edge["type"] == "parallel":
            parallel_groups[edge["source"]].append(edge["target"])
    for source, targets in sorted(parallel_groups.items()):
        members = [source] + targets
        if all(item in dot_names for item in members):
            lines.append("{rank=same; " + "; ".join(dot_names[item] for item in members) + ";}")
    for edge in sorted(edges, key=lambda item: item["id"]):
        if edge["type"] in {"contains", "parallel"}:
            continue
        if edge["source"] not in dot_names or edge["target"] not in dot_names:
            continue
        attributes = []
        if edge["type"] in {"binding", "correlation"}:
            attributes.append("dir=none")
        if edge["type"] in {"transport", "dependence"}:
            attributes.append('style="dashed"')
        elif edge["type"] == "correlation":
            attributes.append('style="dotted"')
        if edge.get("display_label"):
            attributes.append("label=" + quote(edge["display_label"]))
        lines.append(f"{dot_names[edge['source']]} -> {dot_names[edge['target']]}" +
                     (" [" + ", ".join(attributes) + "]" if attributes else "") + ";")
    lines.append("}")
    dot_path = WORK / "layout.dot"
    dot_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    result = logger.command([dot, "-Tplain", str(dot_path)], timeout=90)
    if result.returncode != 0:
        raise RuntimeError("dot failed: " + result.stderr[-1000:])
    (WORK / "layout.plain.txt").write_text(result.stdout, encoding="utf-8", newline="\n")
    graph_width = graph_height = 0.0
    raw_nodes = {}
    raw_edges = {}
    for line in result.stdout.splitlines():
        fields = shlex.split(line)
        if not fields:
            continue
        if fields[0] == "graph":
            graph_width, graph_height = float(fields[2]), float(fields[3])
        elif fields[0] == "node":
            raw_nodes[fields[1]] = {"cx": float(fields[2]), "cy": float(fields[3]),
                                    "width": float(fields[4]), "height": float(fields[5])}
        elif fields[0] == "edge":
            count = int(fields[3])
            raw_edges[(fields[1], fields[2])] = [(float(fields[4 + 2 * index]), float(fields[5 + 2 * index]))
                                                for index in range(count)]
    if not raw_nodes or graph_width <= 0 or graph_height <= 0:
        raise ValueError("dot plain output has no usable graph geometry")
    canvas_width = spec["width_mm"] * 6.0
    canvas_height = spec["height_mm"] * 6.0
    margin_x, margin_bottom = 54.0, 54.0
    title_space = 65 if figure.get("title") else 28
    available_width = canvas_width - 2 * margin_x
    available_height = canvas_height - title_space - margin_bottom
    scale = min(available_width / (graph_width * 90.0), available_height / (graph_height * 90.0))
    scale *= max(0.82, 1.0 - 0.05 * int(spec.get("layout_attempt", 0)))
    offset_x = margin_x + (available_width - graph_width * 90 * scale) / 2
    offset_y = title_space + (available_height - graph_height * 90 * scale) / 2
    def point(x: float, y: float) -> list[float]:
        return [round(offset_x + x * 90 * scale, 3), round(offset_y + (graph_height - y) * 90 * scale, 3)]
    nodes = {}
    for entity, dot_name in dot_names.items():
        if dot_name not in raw_nodes:
            continue
        raw = raw_nodes[dot_name]
        center = point(raw["cx"], raw["cy"])
        width, height = raw["width"] * 90 * scale, raw["height"] * 90 * scale
        label = selected[entity]["label"]
        lines_wrapped = text_lines(label, max(6, int((width - 12) / 8.5)))
        nodes[entity] = {"id": element_id(spec["case_id"], "entity", entity), "entity_id": entity,
                         "label": label, "lines": lines_wrapped, "kind": selected[entity]["kind"],
                         "x": round(center[0] - width / 2, 3), "y": round(center[1] - height / 2, 3),
                         "width": round(width, 3), "height": round(height, 3),
                         "source": selected[entity]["source"], "confidence": selected[entity].get("confidence", 0)}
    descendants_cache = {}
    def descendants(parent):
        if parent not in descendants_cache:
            descendants_cache[parent] = set(children[parent])
            for child in children[parent]:
                descendants_cache[parent].update(descendants(child))
        return descendants_cache[parent]
    for parent in sorted(containers, key=lambda item: len(descendants(item)), reverse=True):
        boxes = [nodes[item] for item in descendants(parent) if item in nodes]
        if boxes:
            x, y = min(box["x"] for box in boxes) - 20, min(box["y"] for box in boxes) - 38
            nodes[parent] = {"id": element_id(spec["case_id"], "entity", parent), "entity_id": parent,
                             "label": selected[parent]["label"], "lines": [], "kind": "container",
                             "x": x, "y": y,
                             "width": max(box["x"] + box["width"] for box in boxes) - x + 20,
                             "height": max(box["y"] + box["height"] for box in boxes) - y + 20,
                             "source": selected[parent]["source"], "confidence": selected[parent].get("confidence", 0)}
    layout_edges = []
    by_names = {(dot_names[edge["source"]], dot_names[edge["target"]]): edge for edge in edges
                if edge["source"] in dot_names and edge["target"] in dot_names}
    for names, points in sorted(raw_edges.items()):
        relation = by_names.get(names)
        if not relation:
            continue
        layout_edges.append({"id": element_id(spec["case_id"], "relation", relation["id"]),
                             "relation_id": relation["id"], "type": relation["type"],
                             "source": relation["source"], "target": relation["target"],
                             "points": [point(x, y) for x, y in points], "alternative": False,
                             "source_evidence": relation["evidence"], "confidence": relation.get("confidence", 0)})
    labels = []
    if figure.get("title"):
        labels.append({"id": element_id(spec["case_id"], "label", figure["id"] + "_title"),
                       "text": figure["title"]["text"], "x": canvas_width / 2, "y": 30,
                       "anchor": "middle", "role": "title", "source": figure["title"]["source"]})
    for index, annotation in enumerate(figure.get("annotations", [])):
        labels.append({"id": element_id(spec["case_id"], "label", f"panel_{index}"), "text": annotation["text"],
                       "x": 20 + index * 30, "y": 26, "anchor": "start", "role": "panel", "source": annotation["source"]})
    for edge in layout_edges:
        relation = relations[edge["relation_id"]]
        if relation.get("display_label"):
            middle = edge["points"][len(edge["points"]) // 2]
            labels.append({"id": element_id(spec["case_id"], "label", relation["id"]), "text": relation["display_label"],
                           "x": middle[0] + 4, "y": middle[1] - 5, "anchor": "start", "role": "edge",
                           "source": relation["evidence"]})
    contains_layout = [{"id": element_id(spec["case_id"], "relation", edge["id"]), "relation_id": edge["id"],
                        "source": edge["source"], "target": edge["target"], "source_evidence": edge["evidence"],
                        "confidence": edge.get("confidence", 0)} for edge in contains]
    overflow = boxes_outside(list(nodes.values()) + [label_box(label) for label in labels], canvas_width, canvas_height)
    return {"id": figure["id"], "kind": figure["kind"], "mode": "generate", "engine": "graphviz-dot",
            "width": canvas_width, "height": canvas_height, "width_mm": spec["width_mm"], "height_mm": spec["height_mm"],
            "nodes": sorted(nodes.values(), key=lambda item: item["id"]), "edges": layout_edges,
            "contains": contains_layout, "labels": labels, "legend": [], "marks": [], "axis_shapes": [],
            "issues": [], "overlap_detected": noncontainer_overlap(list(nodes.values())) or labels_overlap(labels, []),
            "overflow_detected": overflow}


def main() -> int:
    started = time.monotonic()
    logger = RunLogger("layout")
    route = read_json(WORK / "route.json")["route"]
    env = read_json(WORK / "env_summary.json")
    spec = read_json(WORK / "figure_spec.json")
    if route == "A" and env.get("tools", {}).get("dot"):
        try:
            entities = {item["id"]: item for item in read_json(WORK / "entities.json")["entities"] if item["verified"]}
            relations = {item["id"]: item for item in read_json(WORK / "relations.json")["relations"] if item["verified"]}
            layout = graphviz_layout(spec, entities, relations, env["tools"]["dot"], logger)
            write_json(WORK / "layout.json", {"case_id": spec["case_id"], "figures": [layout]})
            finish("3_layout", logger, started, [WORK / "layout.json"], {"engine": "graphviz-dot"})
            return 0
        except Exception as exc:
            logger.record("graphviz_fallback", exit_code=1, decision="use pure-Python Sugiyama-lite",
                          details=f"{type(exc).__name__}: {exc}")
    layout_fallback.main()
    finish("layout", logger, started, [WORK / "layout.json"], {"engine": "python-fallback", "route": route})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
