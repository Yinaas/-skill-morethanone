#!/usr/bin/env python3
"""Deterministically render a sourced IR as layered, editable SVG."""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
from pathlib import Path
import unicodedata
import xml.etree.ElementTree as ET

from common import discover_font, load_json, save_json

NODE_W, NODE_H = 190.0, 104.0
H_GAP, V_GAP = 86.0, 64.0


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def visual_width(text: str) -> float:
    return sum(1.0 if unicodedata.east_asian_width(char) in "WF" else 0.56 for char in text)


def wrap(text: str, width: float, font_size: float, max_lines: int = 4) -> list[str]:
    text = str(text)
    if not text:
        return []
    limit = max(1.0, width / font_size)
    lines, current = [], ""
    for char in text:
        if char == "\n":
            if current:
                lines.append(current)
            current = ""
        elif visual_width(current + char) > limit:
            if char.isalnum() and current and current[-1].isalnum() and " " in current:
                head, _, token = current.rpartition(" ")
                if head and token:
                    lines.append(head)
                    current = token + char
                else:
                    lines.append(current)
                    current = char
            else:
                if current:
                    lines.append(current)
                current = char
        else:
            current += char
    if current:
        lines.append(current)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1][:-1] + "…"
    return lines


def text_svg(x: float, y: float, text: str, size: float = 14, anchor: str = "start", css: str = "label", width: float | None = None, max_lines: int = 4, extra: str = "") -> str:
    lines = wrap(text, width, size, max_lines) if width else str(text).split("\n")
    spans = []
    for index, line in enumerate(lines or [""]):
        dy = "0" if index == 0 else str(size * 1.25)
        spans.append(f'<tspan x="{x:.2f}" dy="{dy}">{esc(line)}</tspan>')
    return f'<text x="{x:.2f}" y="{y:.2f}" font-size="{size}" text-anchor="{anchor}" class="{css}" {extra}>' + "".join(spans) + "</text>"


def topological_ranks(ids: list[str], edges: list[tuple[str, str]]) -> tuple[dict[str, int], list[str]]:
    outgoing = {node: [] for node in ids}
    indegree = {node: 0 for node in ids}
    for source, target in edges:
        if source in outgoing and target in indegree and source != target:
            outgoing[source].append(target)
            indegree[target] += 1
    ready = sorted(node for node in ids if indegree[node] == 0)
    ranks = {node: 0 for node in ids}
    visited = []
    while ready:
        node = ready.pop(0)
        visited.append(node)
        for target in sorted(outgoing[node]):
            ranks[target] = max(ranks[target], ranks[node] + 1)
            indegree[target] -= 1
            if indegree[target] == 0:
                ready.append(target)
                ready.sort()
    cyclic = [node for node in ids if node not in visited]
    for node in cyclic:
        predecessors = [source for source, target in edges if target == node and source in visited]
        ranks[node] = max([ranks[source] + 1 for source in predecessors] or [0])
    return ranks, cyclic


def port_point(node: dict[str, float], port_id: str | None, entity: dict | None, outgoing: bool) -> tuple[float, float]:
    if port_id and entity:
        for port in entity.get("ports", []):
            if port["id"] == port_id:
                side = port["side"]
                return {
                    "left": (node["x"], node["y"] + node["h"] / 2),
                    "right": (node["x"] + node["w"], node["y"] + node["h"] / 2),
                    "top": (node["x"] + node["w"] / 2, node["y"]),
                    "bottom": (node["x"] + node["w"] / 2, node["y"] + node["h"]),
                }[side]
    if outgoing:
        return node["x"] + node["w"], node["y"] + node["h"] / 2
    return node["x"], node["y"] + node["h"] / 2


def edge_path(connection: dict, boxes: dict[str, dict[str, float]], entities: dict[str, dict], back_edge: bool) -> tuple[str, float, float, list[list[float]]]:
    source, target = connection["from"], connection["to"]
    a, b = boxes[source], boxes[target]
    sx, sy = port_point(a, connection.get("from_port"), entities.get(source), True)
    tx, ty = port_point(b, connection.get("to_port"), entities.get(target), False)
    if connection.get("route"):
        points = [[sx, sy]] + [[float(p["x"]), float(p["y"])] for p in connection["route"]] + [[tx, ty]]
    elif back_edge:
        y = max(a["y"] + a["h"], b["y"] + b["h"]) + 32
        points = [[sx, sy], [sx, y], [tx, y], [tx, ty]]
    elif abs(sy - ty) < 2 and tx >= sx:
        points = [[sx, sy], [tx, ty]]
    else:
        middle = (sx + tx) / 2
        points = [[sx, sy], [middle, sy], [middle, ty], [tx, ty]]
    data = "M " + " L ".join(f"{x:.2f} {y:.2f}" for x, y in points)
    lx = sum(point[0] for point in points) / len(points)
    ly = sum(point[1] for point in points) / len(points) - 8
    return data, lx, ly, points


def render(ir: dict) -> tuple[str, dict]:
    canvas = dict(ir["canvas_constraints"])
    font_report = discover_font(canvas.get("font_family", ""))
    canvas["font_family"] = font_report["family"]
    margin = float(canvas.get("margin", 30))
    entities = {item["id"]: item for item in ir.get("entities", [])}
    steps = {item["id"]: item for item in ir.get("steps", [])}
    flows = {item["id"]: item for item in ir.get("flows", [])}
    legends = {item["style_key"]: item for item in ir.get("legend", [])}
    primary_kind = "steps" if ir["diagram_type"] in {"process", "technical_route"} and steps else "entities"
    primary = list(steps.values()) if primary_kind == "steps" else list(entities.values())
    if not primary:
        primary = list(steps.values()) if steps else list(entities.values())
        primary_kind = "steps" if steps else "entities"
    ids = [item["id"] for item in primary]
    edge_pairs = []
    for connection in ir.get("connections", []):
        if primary_kind == "entities" and connection["from"] in ids and connection["to"] in ids:
            edge_pairs.append((connection["from"], connection["to"]))
    if primary_kind == "steps":
        for step in primary:
            for dependency in step.get("depends_on", []):
                if dependency in steps:
                    edge_pairs.append((dependency, step["id"]))
        if not edge_pairs:
            edge_pairs = [(step["id"], step["id"]) for step in []]  # no invented dependencies
    ranks, cyclic = topological_ranks(ids, edge_pairs)
    rank_groups: dict[int, list[str]] = {}
    for node_id in ids:
        rank_groups.setdefault(ranks[node_id], []).append(node_id)
    max_in_rank = max([len(group) for group in rank_groups.values()] + [1])
    rank_count = max([len(rank_groups), 1])
    required_width = 2 * margin + rank_count * NODE_W + max(0, rank_count - 1) * H_GAP
    required_height = 110 + 2 * margin + max_in_rank * NODE_H + max(0, max_in_rank - 1) * V_GAP
    width = max(float(canvas["width"]), required_width) if canvas.get("auto_resize", True) else float(canvas["width"])
    boxes: dict[str, dict[str, float]] = {}
    manual = bool(primary) and all(item.get("position") for item in primary)
    if manual:
        for item in primary:
            pos = item["position"]
            boxes[item["id"]] = {"x": float(pos["x"]), "y": float(pos["y"]), "w": float(pos.get("w", NODE_W)), "h": float(pos.get("h", NODE_H))}
    else:
        for rank, group in sorted(rank_groups.items()):
            for row, node_id in enumerate(sorted(group)):
                boxes[node_id] = {"x": margin + rank * (NODE_W + H_GAP), "y": 92 + margin + row * (NODE_H + V_GAP), "w": NODE_W, "h": NODE_H}
    if primary_kind == "steps" and not manual:
        for box in boxes.values():
            box["h"] = 128.0
    content_bottom = max([box["y"] + box["h"] for box in boxes.values()] + [120])
    entity_strip = primary_kind == "steps" and bool(entities)
    strip_bottom = 0.0
    if entity_strip:
        strip_bottom = content_bottom + 36
        content_bottom = strip_bottom + 74
    step_panel = primary_kind == "entities" and bool(steps)
    if step_panel:
        content_bottom += 36 + len(steps) * 58 + 20
    chart_mappings = [item for item in ir.get("data_mappings", []) if item["kind"] in {"bar_chart", "line_chart"} and item.get("data")]
    if chart_mappings:
        content_bottom += 250 * len(chart_mappings) + 30
    legend_height = 52 + 30 * len(ir.get("legend", []))
    content_bottom += legend_height
    if ir.get("uncertainty"):
        content_bottom += 34 + 32 * len(ir["uncertainty"])
    height = max(float(canvas["height"]), content_bottom + margin) if canvas.get("auto_resize", True) else float(canvas["height"])
    ir_hash = hashlib.sha256(json.dumps(ir, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" width="{width:.0f}" height="{height:.0f}" viewBox="0 0 {width:.2f} {height:.2f}" data-case-id="{esc(ir["case_id"])}" data-ir-sha256="{ir_hash}" data-font-family="{esc(canvas["font_family"])}">',
        '<title>' + esc(ir["title"]) + '</title>',
        f'<metadata>IR-SHA256:{ir_hash};schema:{esc(ir["schema_version"])};workorder:{esc(ir["workorder"])}</metadata>',
        '<defs>',
    ]
    marker_styles = dict(legends)
    if not marker_styles:
        marker_styles["default"] = {"style_key": "default", "color": "#35618F", "marker": "arrow"}
    for key, style in sorted(marker_styles.items()):
        out.append(f'<marker id="arrow-{esc(key)}" markerWidth="10" markerHeight="8" refX="9" refY="4" orient="auto-start-reverse" markerUnits="strokeWidth"><path d="M 0 0 L 10 4 L 0 8 z" fill="{style["color"]}"/></marker>')
    out += ['</defs>', f'<g id="layer-background" inkscape:groupmode="layer" inkscape:label="Background"><rect id="canvas-background" x="0" y="0" width="{width:.2f}" height="{height:.2f}" fill="{canvas["background"]}"/></g>']
    out.append(f'<g id="layer-annotations" inkscape:groupmode="layer" inkscape:label="Annotations" font-family="{esc(canvas["font_family"])}" fill="#17242F">')
    out.append(text_svg(margin, 44, ir["title"], 24, css="title", width=width - 2 * margin, max_lines=2, extra='id="figure-title" data-bbox="title"'))
    out.append('</g>')
    out.append('<g id="layer-connections" inkscape:groupmode="layer" inkscape:label="Connections" fill="none">')
    connection_layout = []
    for connection in ir.get("connections", []):
        if primary_kind != "entities" or connection["from"] not in boxes or connection["to"] not in boxes:
            continue
        style_key = "default"
        if connection.get("flow_id") and connection["flow_id"] in flows:
            style_key = flows[connection["flow_id"]]["style_key"]
        style = legends.get(style_key, marker_styles.get(style_key, {"color": "#35618F", "line_style": "solid", "marker": "arrow"}))
        back = ranks.get(connection["from"], 0) >= ranks.get(connection["to"], 0)
        path_data, lx, ly, points = edge_path(connection, boxes, entities, back)
        dash = {"solid": "", "dashed": ' stroke-dasharray="9 6"', "dotted": ' stroke-dasharray="2 5"'}[style.get("line_style", "solid")]
        marker = style.get("marker", "arrow")
        end = f' marker-end="url(#arrow-{esc(style_key)})"' if marker in {"arrow", "double-arrow"} else ""
        start = f' marker-start="url(#arrow-{esc(style_key)})"' if marker == "double-arrow" or connection["direction"] == "bidirectional" else ""
        out.append(f'<g id="connection-{connection["id"]}" data-connection-id="{connection["id"]}" data-from="{connection["from"]}" data-to="{connection["to"]}" data-style-key="{esc(style_key)}"><path d="{path_data}" stroke="{style["color"]}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"{dash}{start}{end}/></g>')
        connection_layout.append({"id": connection["id"], "points": points, "back_edge": back})
        if connection.get("label"):
            out.append(text_svg(lx, ly, connection["label"], 12, "middle", "connection-label", 170, 2, f'data-connection-label="{connection["id"]}"'))
    if primary_kind == "steps":
        for source, target in edge_pairs:
            if source not in boxes or target not in boxes:
                continue
            synthetic = {"from": source, "to": target, "from_port": None, "to_port": None, "route": []}
            path_data, _, _, points = edge_path(synthetic, boxes, {}, ranks[source] >= ranks[target])
            out.append(f'<g id="dependency-{esc(source)}-{esc(target)}" data-dependency-from="{esc(source)}" data-dependency-to="{esc(target)}" data-style-key="dependency"><path d="{path_data}" stroke="#536878" stroke-width="2" marker-end="url(#arrow-{esc("dependency" if "dependency" in marker_styles else next(iter(marker_styles)))})"/></g>')
            connection_layout.append({"id": f"{source}->{target}", "points": points, "back_edge": ranks[source] >= ranks[target]})
    out.append('</g>')
    out.append(f'<g id="layer-apparatus" inkscape:groupmode="layer" inkscape:label="Apparatus and steps" font-family="{esc(canvas["font_family"])}">')
    for item in primary:
        box = boxes[item["id"]]
        is_step = primary_kind == "steps"
        semantic = "data-step-id" if is_step else "data-entity-id"
        fill = "#EAF2F8" if not is_step else {"main": "#EAF4EA", "parallel": "#FFF4DC", "loop": "#F2ECF8", "terminate": "#F9E8E6"}[item["kind"]]
        out.append(f'<g id="node-{item["id"]}" {semantic}="{item["id"]}" data-node-kind="{primary_kind}" data-bbox="{box["x"]:.2f},{box["y"]:.2f},{box["w"]:.2f},{box["h"]:.2f}">')
        out.append(f'<rect x="{box["x"]:.2f}" y="{box["y"]:.2f}" width="{box["w"]:.2f}" height="{box["h"]:.2f}" rx="10" fill="{fill}" stroke="#34495E" stroke-width="1.6"/>')
        if is_step:
            out.append(text_svg(box["x"] + 12, box["y"] + 24, f'{item["number"]} · {item["name"]}', 15, css="node-title", width=box["w"] - 24, max_lines=3, extra=f'id="step-name-{item["id"]}"'))
            detail = item.get("milestone") or " / ".join(item.get("outputs", [])) or item["kind"]
            out.append(text_svg(box["x"] + 12, box["y"] + 92, detail, 11, css="node-detail", width=box["w"] - 24, max_lines=1))
            if item.get("termination_condition"):
                out.append(text_svg(box["x"] + 12, box["y"] + 116, "终止：" + item["termination_condition"], 10, css="termination", width=box["w"] - 24, max_lines=1))
        else:
            out.append(text_svg(box["x"] + 12, box["y"] + 24, item["name"], 16, css="node-title", width=box["w"] - 24, max_lines=2, extra=f'id="entity-name-{item["id"]}"'))
            quantity = "" if item.get("quantity") in (None, "") else f' × {item["quantity"]}'
            out.append(text_svg(box["x"] + 12, box["y"] + 62, f'{item["type"]}{quantity}', 12, css="node-detail", width=box["w"] - 24, max_lines=2))
            attrs = "; ".join(f"{key}={value}" for key, value in sorted(item.get("attributes", {}).items()))
            if attrs:
                out.append(text_svg(box["x"] + 12, box["y"] + 91, attrs, 10, css="node-attributes", width=box["w"] - 24, max_lines=1))
        out.append('</g>')
    if entity_strip:
        out.append(text_svg(margin, strip_bottom, "科学实体 / primary biological sources", 14, css="section-title"))
        x = margin
        y = strip_bottom + 14
        for entity in sorted(entities.values(), key=lambda value: value["id"]):
            chip_w = min(250, max(120, 22 + visual_width(entity["name"]) * 13))
            if x + chip_w > width - margin:
                x = margin
                y += 58
            out.append(f'<g id="entity-chip-{entity["id"]}" data-entity-id="{entity["id"]}" data-bbox="{x:.2f},{y:.2f},{chip_w:.2f},42"><rect x="{x:.2f}" y="{y:.2f}" width="{chip_w:.2f}" height="42" rx="6" fill="#EAF2F8" stroke="#536878"/>')
            out.append(text_svg(x + 9, y + 26, entity["name"], 12, width=chip_w - 18, max_lines=1))
            out.append('</g>')
            x += chip_w + 14
        content_bottom = max(content_bottom, y + 42)
    if step_panel:
        y = max(box["y"] + box["h"] for box in boxes.values()) + 42
        out.append(text_svg(margin, y, "步骤顺序 / source-numbered sequence", 15, css="section-title"))
        for step in sorted(steps.values(), key=lambda value: [int(part) for part in value["number"].split(".")]):
            y += 34
            out.append(f'<g id="step-row-{step["id"]}" data-step-id="{step["id"]}" data-step-number="{step["number"]}" data-step-kind="{step["kind"]}"><circle cx="{margin + 12:.2f}" cy="{y - 5:.2f}" r="12" fill="#DCE8DC"/>')
            out.append(text_svg(margin + 12, y, step["number"], 10, "middle"))
            out.append(text_svg(margin + 36, y, f'{step["name"]} [{step["kind"]}]', 13, width=width - 2 * margin - 36, max_lines=1))
            out.append('</g>')
            y += 24
    out.append('</g>')
    out.append(f'<g id="layer-data" inkscape:groupmode="layer" inkscape:label="Data mappings" font-family="{esc(canvas["font_family"])}">')
    annotations = [item for item in ir.get("data_mappings", []) if item["kind"] == "annotation" and item.get("display_text")]
    for index, mapping in enumerate(annotations):
        target = mapping.get("target_id")
        if target in boxes:
            box = boxes[target]
            x, y = box["x"], box["y"] + box["h"] + 18 + index * 18
        else:
            x, y = margin, 72 + index * 20
        out.append(text_svg(x, y, mapping["display_text"], 12, css="data-annotation", width=240, max_lines=2, extra=f'id="mapping-{mapping["id"]}" data-mapping-id="{mapping["id"]}"'))
    chart_layout = []
    chart_y = content_bottom - legend_height - (250 * len(chart_mappings) + 30 if chart_mappings else 0) - (34 + 32 * len(ir.get("uncertainty", [])) if ir.get("uncertainty") else 0) + 20
    for mapping in chart_mappings:
        x0, y0, cw, ch = margin + 48, chart_y + 30, max(300, width - 2 * margin - 90), 160
        values = [float(point["value"]) for point in mapping["data"]]
        vmax = max(values + [0.0])
        vmin = min(values + [0.0])
        span = vmax - vmin or 1.0
        out.append(f'<g id="chart-{mapping["id"]}" data-mapping-id="{mapping["id"]}" data-chart-kind="{mapping["kind"]}" data-bbox="{margin:.2f},{chart_y:.2f},{width - 2 * margin:.2f},230">')
        out.append(text_svg(margin, chart_y, mapping["label"] + (" (" + mapping["unit"] + ")" if mapping.get("unit") else ""), 15, css="chart-title"))
        out.append(f'<path d="M {x0:.2f} {y0:.2f} V {y0 + ch:.2f} H {x0 + cw:.2f}" stroke="#536878" stroke-width="1.2" fill="none"/>')
        points = []
        for index, point in enumerate(mapping["data"]):
            px = x0 + (index + 0.5) * cw / max(1, len(values))
            py = y0 + ch - (float(point["value"]) - vmin) / span * (ch - 20)
            points.append((px, py))
            if mapping["kind"] == "bar_chart":
                bar_w = max(10, cw / len(values) * 0.55)
                out.append(f'<rect x="{px - bar_w / 2:.2f}" y="{py:.2f}" width="{bar_w:.2f}" height="{y0 + ch - py:.2f}" fill="#6C9BC5" data-data-point="{esc(point["label"])}" data-value="{point["value"]}"/>')
            out.append(text_svg(px, y0 + ch + 20, point["label"], 11, "middle", width=cw / len(values), max_lines=1))
            out.append(text_svg(px, py - 8, str(point["value"]), 11, "middle", css="data-value", extra=f'data-value-label="{point["value"]}"'))
        if mapping["kind"] == "line_chart" and points:
            out.append(f'<path d="M ' + ' L '.join(f'{x:.2f} {y:.2f}' for x, y in points) + '" fill="none" stroke="#35618F" stroke-width="2.2"/>')
            for px, py in points:
                out.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="4" fill="#35618F"/>')
        out.append('</g>')
        chart_layout.append({"id": mapping["id"], "x": margin, "y": chart_y, "w": width - 2 * margin, "h": 230})
        chart_y += 250
    out.append('</g>')
    legend_y = height - margin - legend_height + 24
    out.append(f'<g id="layer-legend" inkscape:groupmode="layer" inkscape:label="Legend" font-family="{esc(canvas["font_family"])}">')
    out.append(f'<g id="legend" data-bbox="{margin:.2f},{legend_y - 24:.2f},{width - 2 * margin:.2f},{legend_height:.2f}">')
    out.append(text_svg(margin, legend_y, "图例 / Legend", 14, css="legend-title"))
    for index, entry in enumerate(ir.get("legend", [])):
        y = legend_y + 28 + index * 28
        dash = {"solid": "", "dashed": ' stroke-dasharray="8 5"', "dotted": ' stroke-dasharray="2 5"'}[entry["line_style"]]
        marker = f' marker-end="url(#arrow-{esc(entry["style_key"])})"' if entry["marker"] in {"arrow", "double-arrow"} else ""
        out.append(f'<g id="legend-{entry["id"]}" data-legend-id="{entry["id"]}" data-style-key="{esc(entry["style_key"])}"><path d="M {margin:.2f} {y:.2f} H {margin + 52:.2f}" stroke="{entry["color"]}" stroke-width="2.5" fill="none"{dash}{marker}/></g>')
        out.append(text_svg(margin + 66, y + 4, entry["label"], 12, css="legend-label", width=width - margin - 66, max_lines=1, extra=f'id="legend-label-{entry["id"]}"'))
    out.append('</g></g>')
    if ir.get("uncertainty"):
        out.append(f'<g id="layer-uncertainty" inkscape:groupmode="layer" inkscape:label="Uncertainty" font-family="{esc(canvas["font_family"])}">')
        uy = legend_y - 34 * len(ir["uncertainty"]) - 20
        for item in ir["uncertainty"]:
            out.append(text_svg(margin, uy, "未确定：" + item["message"], 11, css="uncertainty", width=width - 2 * margin, max_lines=1, extra=f'data-uncertainty-id="{esc(item["id"])}"'))
            uy += 30
        out.append('</g>')
    out.append('</svg>')
    svg = "\n".join(out) + "\n"
    ET.fromstring(svg)
    layout = {"canvas": canvas, "width": width, "height": height, "nodes": boxes, "connections": connection_layout, "charts": chart_layout, "cyclic_nodes": cyclic, "font": font_report, "ir_sha256": ir_hash, "auto_resized": width > float(ir["canvas_constraints"]["width"]) or height > float(ir["canvas_constraints"]["height"])}
    return svg, layout


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ir", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--layout")
    args = parser.parse_args()
    ir = load_json(args.ir)
    svg, layout = render(ir)
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(svg, encoding="utf-8", newline="\n")
    save_json(args.layout or str(target.with_suffix(".layout.json")), layout)
    print(json.dumps({"svg": str(target), "width": layout["width"], "height": layout["height"], "font": layout["font"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
