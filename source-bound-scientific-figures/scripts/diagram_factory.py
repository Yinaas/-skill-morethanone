#!/usr/bin/env python3
"""Build a source-bound editable SVG for biological schematics/mechanisms.

The LLM supplies only a diagram_spec.json grounded in actual input evidence. Every
node and edge must carry source file plus page/region/element evidence. No scientific
entity or relation is inferred by this deterministic renderer.
"""
from __future__ import annotations

import argparse
import html
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple
from xml.sax.saxutils import escape

from common import SCHEMA_VERSION, atomic_write_json, load_json, source_key
from style import resolve_fonts


def attrs(values: Dict[str, Any]) -> str:
    return " ".join(f'{key}="{escape(str(value), {chr(34): "&quot;"})}"' for key, value in values.items())


def text_element(node: Dict[str, Any]) -> str:
    lines = node.get("label_lines", str(node.get("label", "")).split("\n"))
    size = float(node.get("font_size", 14))
    x, y = float(node["x"]), float(node["y"])
    tspans = []
    for index, line in enumerate(lines):
        dy = 0 if index == 0 else size * 1.2
        tspans.append(f'<tspan x="{x}" dy="{dy}">{escape(str(line))}</tspan>')
    start_y = y - (len(lines) - 1) * size * 0.6 + size * 0.35
    return f'<text id="{escape(node["id"])}:label" x="{x}" y="{start_y}" text-anchor="middle" font-size="{size}" fill="{node.get("text_color", "#111111")}">' + "".join(tspans) + "</text>"


def node_shape(node: Dict[str, Any]) -> str:
    x, y = float(node["x"]), float(node["y"])
    width, height = float(node.get("width", 120)), float(node.get("height", 50))
    common = {"fill": node.get("fill", "#E8F1F8"), "stroke": node.get("stroke", "#24557A"),
              "stroke-width": node.get("stroke_width", 1.5)}
    shape = node.get("shape", "round_rect")
    if shape == "ellipse":
        return f'<ellipse {attrs({"cx": x, "cy": y, "rx": width / 2, "ry": height / 2, **common})}/>'
    if shape == "diamond":
        points = f"{x},{y-height/2} {x+width/2},{y} {x},{y+height/2} {x-width/2},{y}"
        return f'<polygon {attrs({"points": points, **common})}/>'
    radius = min(width, height) * 0.12 if shape == "round_rect" else 0
    return f'<rect {attrs({"x": x-width/2, "y": y-height/2, "width": width, "height": height, "rx": radius, **common})}/>'


def boundary(node: Dict[str, Any], toward: Tuple[float, float]) -> Tuple[float, float]:
    x, y = float(node["x"]), float(node["y"])
    dx, dy = toward[0] - x, toward[1] - y
    if dx == 0 and dy == 0:
        return x, y
    width, height = float(node.get("width", 120)), float(node.get("height", 50))
    sx = (width / 2) / abs(dx) if dx else float("inf")
    sy = (height / 2) / abs(dy) if dy else float("inf")
    scale = min(sx, sy)
    return x + dx * scale, y + dy * scale


def validate_spec(spec: Dict[str, Any]) -> None:
    if not spec.get("nodes"):
        raise ValueError("diagram_spec requires at least one node")
    ids = [node["id"] for node in spec["nodes"]]
    if len(ids) != len(set(ids)):
        raise ValueError("Node ids must be unique")
    for node in spec["nodes"]:
        if not node.get("label") or not node.get("source", {}).get("path"):
            raise ValueError(f"Node {node.get('id')} requires label and source.path")
    for edge in spec.get("edges", []):
        if edge["from"] not in ids or edge["to"] not in ids:
            raise ValueError(f"Edge {edge.get('id')} references an unknown endpoint")
        if not edge.get("source", {}).get("path"):
            raise ValueError(f"Edge {edge.get('id')} requires source.path")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", required=True)
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--basename", default="figure")
    args = parser.parse_args()
    spec = load_json(args.spec)
    validate_spec(spec)
    output, work = Path(args.output), Path(args.work)
    output.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    canvas = spec.get("canvas", {})
    width, height = float(canvas.get("width", 900)), float(canvas.get("height", 600))
    background = canvas.get("background", "white")
    font_text = "\n".join([str(node.get("label", "")) for node in spec["nodes"]] + [str(edge.get("label", "")) for edge in spec.get("edges", [])])
    font_report = resolve_fonts(canvas.get("language", "auto"), font_text)
    font_family = ", ".join(font_report["families"] + ["sans-serif"])
    nodes = {node["id"]: node for node in spec["nodes"]}
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
           f'<title>{escape(str(canvas.get("title", "Source-bound scientific diagram")))}</title>',
           '<defs><marker id="arrow" markerWidth="10" markerHeight="10" refX="8" refY="3" orient="auto" markerUnits="strokeWidth"><path d="M0,0 L0,6 L9,3 z" fill="context-stroke"/></marker></defs>',
           f'<rect id="background" x="0" y="0" width="{width}" height="{height}" fill="{background}"/>',
           f'<g id="diagram" font-family="{escape(font_family)}">']
    mapping: Dict[str, Any] = {"schema_version": SCHEMA_VERSION, "kind": "source_bound_diagram", "case_id": spec.get("case_id"),
                               "elements": [], "by_element": {}, "by_source": {}, "font": font_report,
                               "export": {"svg_text": "live", "canvas": [width, height]}}
    state: Dict[str, Any] = {"nodes": [], "edges": [], "layout_warnings": []}
    boxes = []
    for node in spec["nodes"]:
        svg.append(f'<g id="{escape(node["id"])}" data-source-path="{escape(str(node["source"]["path"]))}">')
        svg.append(node_shape(node))
        svg.append(text_element(node))
        svg.append("</g>")
        source = dict(node["source"])
        element = {"element_id": node["id"], "role": "scientific_entity", "label": node["label"], "sources": [source]}
        mapping["elements"].append(element)
        mapping["by_element"][node["id"]] = {"mapping_index": len(mapping["elements"]) - 1}
        mapping["by_source"].setdefault(source_key(source), []).append(node["id"])
        box = [float(node["x"]) - float(node.get("width", 120))/2, float(node["y"]) - float(node.get("height", 50))/2,
               float(node["x"]) + float(node.get("width", 120))/2, float(node["y"]) + float(node.get("height", 50))/2]
        boxes.append((node["id"], box))
        state["nodes"].append({"id": node["id"], "label": node["label"], "bbox": box})
        if box[0] < 0 or box[1] < 0 or box[2] > width or box[3] > height:
            state["layout_warnings"].append({"type": "node_outside_canvas", "id": node["id"]})
    for index, (first_id, first) in enumerate(boxes):
        for second_id, second in boxes[index + 1:]:
            area = max(0, min(first[2], second[2]) - max(first[0], second[0])) * max(0, min(first[3], second[3]) - max(first[1], second[1]))
            if area > 0:
                state["layout_warnings"].append({"type": "node_overlap", "first": first_id, "second": second_id, "area": area})
    for edge_index, edge in enumerate(spec.get("edges", [])):
        edge_id = str(edge.get("id", f"edge_{edge_index + 1}"))
        source_node, target_node = nodes[edge["from"]], nodes[edge["to"]]
        start = boundary(source_node, (float(target_node["x"]), float(target_node["y"])))
        end = boundary(target_node, (float(source_node["x"]), float(source_node["y"])))
        kind = edge.get("kind", "arrow")
        color = edge.get("color", "#333333")
        marker = ' marker-end="url(#arrow)"' if kind in {"arrow", "activation"} else ""
        svg.append(f'<g id="{escape(edge_id)}" data-source-path="{escape(str(edge["source"]["path"]))}">')
        svg.append(f'<line x1="{start[0]}" y1="{start[1]}" x2="{end[0]}" y2="{end[1]}" stroke="{color}" stroke-width="{edge.get("stroke_width", 1.8)}" fill="none"{marker}/>')
        if kind == "inhibition":
            dx, dy = end[0] - start[0], end[1] - start[1]
            length = math.hypot(dx, dy) or 1
            px, py = -dy / length * 7, dx / length * 7
            svg.append(f'<line x1="{end[0]-px}" y1="{end[1]-py}" x2="{end[0]+px}" y2="{end[1]+py}" stroke="{color}" stroke-width="{edge.get("stroke_width", 1.8)}"/>')
        if edge.get("label"):
            x, y = (start[0] + end[0])/2, (start[1] + end[1])/2 - 6
            svg.append(f'<text id="{escape(edge_id)}:label" x="{x}" y="{y}" text-anchor="middle" font-size="{edge.get("font_size", 12)}" fill="{color}">{escape(str(edge["label"]))}</text>')
        svg.append("</g>")
        source = dict(edge["source"])
        mapping["elements"].append({"element_id": edge_id, "role": "relationship", "relationship": kind,
                                    "from": edge["from"], "to": edge["to"], "label": edge.get("label"), "sources": [source]})
        mapping["by_element"][edge_id] = {"mapping_index": len(mapping["elements"]) - 1}
        mapping["by_source"].setdefault(source_key(source), []).append(edge_id)
        state["edges"].append({"id": edge_id, "from": edge["from"], "to": edge["to"], "kind": kind, "start": start, "end": end})
    svg.extend(["</g>", "</svg>"])
    base = args.basename
    (output / f"{base}.svg").write_text("\n".join(svg) + "\n", encoding="utf-8")
    atomic_write_json(output / "diagram_spec.json", spec)
    atomic_write_json(output / "mapping.json", mapping)
    atomic_write_json(output / "render_state.json", state)
    atomic_write_json(work / "mapping.json", mapping)
    atomic_write_json(work / "render_state.json", state)
    print(json.dumps({"svg": str(output / f"{base}.svg"), "nodes": len(nodes), "edges": len(spec.get("edges", [])),
                      "layout_warnings": len(state["layout_warnings"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
