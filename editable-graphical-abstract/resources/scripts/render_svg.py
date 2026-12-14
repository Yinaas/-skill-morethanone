#!/usr/bin/env python3
"""Render schema 2.0 IR as a fixed, deterministic four-panel editable SVG."""
from __future__ import annotations

import argparse
from decimal import Decimal
import html
import json
import math
from pathlib import Path
import sys
sys.dont_write_bytecode = True
import unicodedata
import xml.etree.ElementTree as ET

from common import COLLECTIONS, atomic_write_text, discover_font, load_json, object_sha256, save_json

SECTION_ORDER = ("question", "methods", "results", "conclusion")
PANEL_COLORS = {"question": "#EAF2F8", "methods": "#EAF4EA", "results": "#FFF4DC", "conclusion": "#F2ECF8"}
MIN_FONT_SIZE = 10.0


class LayoutError(ValueError):
    pass


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def visual_width(text: str) -> float:
    return sum(1.0 if unicodedata.east_asian_width(char) in "WF" else 0.56 for char in text)


def wrap(text: str, width: float, font_size: float) -> list[str]:
    """Wrap without truncation; a fixed-canvas overflow is reported, never hidden."""
    if not str(text):
        return []
    limit = max(1.0, width / font_size)
    lines: list[str] = []
    for paragraph in str(text).split("\n"):
        current = ""
        for char in paragraph:
            if current and visual_width(current + char) > limit:
                if char.isalnum() and current[-1].isalnum() and " " in current:
                    head, _, token = current.rpartition(" ")
                    if head and token:
                        lines.append(head)
                        current = token + char
                        continue
                lines.append(current)
                current = char
            else:
                current += char
        lines.append(current)
    return lines


def fmt(value: float) -> str:
    if not math.isfinite(value):
        raise LayoutError("Non-finite SVG coordinate")
    return f"{value:.2f}"


def text_svg(x: float, y: float, text: str, size: float, width: float, *, anchor: str = "start", css: str = "label", element_id: str | None = None, extra: str = "") -> tuple[str, int]:
    if size < MIN_FONT_SIZE:
        raise LayoutError(f"Font size {size} is below minimum {MIN_FONT_SIZE}")
    lines = wrap(text, width, size) or [""]
    spans = []
    for index, line in enumerate(lines):
        spans.append(f'<tspan x="{fmt(x)}" dy="{fmt(0 if index == 0 else size * 1.25)}">{esc(line)}</tspan>')
    id_attr = f' id="{esc(element_id)}"' if element_id else ""
    return f'<text{id_attr} x="{fmt(x)}" y="{fmt(y)}" font-size="{fmt(size)}" text-anchor="{anchor}" class="{css}" data-text="{esc(text)}" {extra}>' + "".join(spans) + "</text>", len(lines)


def text_height(text: str, width: float, size: float) -> float:
    return max(1, len(wrap(text, width, size))) * size * 1.25


def number_text(value: object) -> str:
    return format(Decimal(str(value)).normalize(), "f")


def render(ir: dict) -> tuple[str, dict]:
    canvas = dict(ir["canvas_constraints"])
    if canvas.get("auto_resize") is not False:
        raise LayoutError("graphical_abstract requires canvas_constraints.auto_resize=false")
    width, height, margin = float(canvas["width"]), float(canvas["height"]), float(canvas["margin"])
    gap = 24.0
    font_report = discover_font(canvas.get("font_family", ""))
    canvas["font_family"] = font_report["family"]
    sections = {section["id"]: section for section in ir["sections"]}
    if set(sections) != set(SECTION_ORDER) or len(ir["sections"]) != 4:
        raise LayoutError("Exactly question/methods/results/conclusion sections are required")
    item_by_id = {item["id"]: item for collection in COLLECTIONS for item in ir.get(collection, [])}
    claims = [claim for section in ir["sections"] for claim in section["claims"]]
    all_item_ids = [item["id"] for collection in COLLECTIONS for item in ir.get(collection, [])]
    if len(set(all_item_ids)) != len(all_item_ids):
        raise LayoutError("Duplicate element ids")
    legend_height = max(82.0, 46.0 + 28.0 * len(ir.get("legend", [])))
    uncertainty_height = 30.0 * len(ir.get("uncertainty", []))
    footer_height = legend_height + uncertainty_height
    header_height = 76.0
    panel_w = (width - 2 * margin - gap) / 2
    panel_h = (height - header_height - footer_height - 2 * margin - gap) / 2
    if panel_w < 250 or panel_h < 180:
        raise LayoutError(f"Fixed canvas leaves unusable panels ({panel_w:.1f} x {panel_h:.1f})")
    origins = {
        "question": (margin, header_height + margin),
        "methods": (margin + panel_w + gap, header_height + margin),
        "results": (margin, header_height + margin + panel_h + gap),
        "conclusion": (margin + panel_w + gap, header_height + margin + panel_h + gap),
    }
    panels: dict[str, dict] = {}
    for section_id in SECTION_ORDER:
        x, y = origins[section_id]
        panels[section_id] = {"id": section_id, "x": x, "y": y, "w": panel_w, "h": panel_h}

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" width="{fmt(width)}" height="{fmt(height)}" viewBox="0 0 {fmt(width)} {fmt(height)}" data-case-id="{esc(ir["case_id"])}" data-ir-sha256="{object_sha256(ir)}" data-font-family="{esc(canvas["font_family"])}">',
        f'<title>{esc(ir["title"])}</title>',
        f'<metadata>IR-SHA256:{object_sha256(ir)};schema:{esc(ir["schema_version"])};workorder:{esc(ir["workorder"])};reading-order:question,methods,results,conclusion</metadata>',
        '<defs>',
    ]
    for entry in sorted(ir.get("legend", []), key=lambda item: item["style_key"]):
        out.append(f'<marker id="arrow-{esc(entry["style_key"])}" markerWidth="10" markerHeight="8" refX="9" refY="4" orient="auto-start-reverse" markerUnits="strokeWidth"><path d="M 0 0 L 10 4 L 0 8 z" fill="{entry["color"]}"/></marker>')
        if entry["marker"] == "bar":
            out.append(f'<marker id="bar-{esc(entry["style_key"])}" markerWidth="4" markerHeight="12" refX="2" refY="6" orient="auto" markerUnits="strokeWidth"><path d="M 2 0 V 12" fill="none" stroke="{entry["color"]}" stroke-width="2.5"/></marker>')
    out += [
        '</defs>',
        f'<g id="layer-background" inkscape:groupmode="layer" inkscape:label="Background"><rect id="canvas-background" x="0" y="0" width="{fmt(width)}" height="{fmt(height)}" fill="{canvas["background"]}"/></g>',
        f'<g id="layer-panels" inkscape:groupmode="layer" inkscape:label="Four fixed panels" font-family="{esc(canvas["font_family"])}">',
    ]
    layout: dict = {
        "schema_version": "2.0.0", "workorder": "graphical_abstract", "diagram_type": "graphical_abstract",
        "width": width, "height": height, "canvas": canvas, "fixed_canvas": True, "auto_resized": False,
        "reading_order": list(SECTION_ORDER), "panels": panels, "nodes": {}, "connections": [], "charts": [],
        "claims": [], "text_boxes": [], "minimum_font_size": MIN_FONT_SIZE, "font": font_report,
        "ir_sha256": object_sha256(ir),
    }
    for index, section_id in enumerate(SECTION_ORDER, 1):
        panel = panels[section_id]
        out.append(f'<g id="panel-{section_id}" data-section-id="{section_id}" data-reading-order="{index}" data-bbox="{fmt(panel["x"])},{fmt(panel["y"])},{fmt(panel["w"])},{fmt(panel["h"])}"><rect x="{fmt(panel["x"])}" y="{fmt(panel["y"])}" width="{fmt(panel["w"])}" height="{fmt(panel["h"])}" rx="12" fill="{PANEL_COLORS[section_id]}" stroke="#536878" stroke-width="1.5"/></g>')
    out.append('</g>')
    out.append(f'<g id="layer-annotations" inkscape:groupmode="layer" inkscape:label="Titles and claims" font-family="{esc(canvas["font_family"])}" fill="#17242F">')
    title_svg, title_lines = text_svg(margin, 42, ir["title"], 24, width - 2 * margin, css="title", element_id="figure-title")
    if title_lines * 30 > header_height - 20:
        raise LayoutError("Figure title exceeds fixed header")
    out.append(title_svg)
    layout["text_boxes"].append({"id": "figure-title", "x": margin, "y": 12, "w": width - 2 * margin, "h": title_lines * 30})

    # First compute every text box and fail before writing if the fixed panel cannot hold it.
    cursors: dict[str, float] = {}
    for section_id in SECTION_ORDER:
        section = sections[section_id]
        panel = panels[section_id]
        inner_x, inner_w = panel["x"] + 18, panel["w"] - 36
        title = f'{list(SECTION_ORDER).index(section_id) + 1}. {section["title"]}'
        block, lines = text_svg(inner_x, panel["y"] + 32, title, 20, inner_w, css="section-title", element_id=f'section-title-{section_id}', extra=f'data-section-title="{section_id}"')
        out.append(block)
        layout["text_boxes"].append({"id": f'section-title-{section_id}', "x": inner_x, "y": panel["y"] + 10, "w": inner_w, "h": lines * 25})
        cursor = panel["y"] + 48 + lines * 25
        for claim in sorted(section["claims"], key=lambda item: item["id"]):
            claim_text = claim["text"]
            h = text_height(claim_text, inner_w - 20, 12) + 16
            if cursor + h > panel["y"] + panel["h"] - 12:
                raise LayoutError(f"Section {section_id} overflows at claim {claim['id']}; shorten source-faithful text or use a larger fixed canvas")
            out.append(f'<g id="claim-{claim["id"]}" data-claim-id="{claim["id"]}" data-section-id="{section_id}" data-bbox="{fmt(inner_x)},{fmt(cursor)},{fmt(inner_w)},{fmt(h)}"><rect x="{fmt(inner_x)}" y="{fmt(cursor)}" width="{fmt(inner_w)}" height="{fmt(h)}" rx="6" fill="#FFFFFF" stroke="#A7B6C2"/>')
            block, _ = text_svg(inner_x + 10, cursor + 20, claim_text, 12, inner_w - 20, css="claim", element_id=f'claim-text-{claim["id"]}')
            out.extend([block, '</g>'])
            layout["claims"].append({"id": claim["id"], "section_id": section_id, "x": inner_x, "y": cursor, "w": inner_w, "h": h})
            layout["text_boxes"].append({"id": f'claim-text-{claim["id"]}', "x": inner_x + 10, "y": cursor + 8, "w": inner_w - 20, "h": h - 12})
            cursor += h + 8
        cursors[section_id] = cursor
    out.append('</g>')

    # Full-width item frames are reserved now; connection paths are routed after entity boxes exist.
    out.append(f'<g id="layer-apparatus" inkscape:groupmode="layer" inkscape:label="Entities steps flows and relationships" font-family="{esc(canvas["font_family"])}">')
    entity_boxes: dict[str, dict[str, float]] = {}
    deferred: list[tuple[str, str, dict, float, float, float]] = []
    for section_id in SECTION_ORDER:
        section, panel = sections[section_id], panels[section_id]
        inner_x, inner_w = panel["x"] + 18, panel["w"] - 36
        cursor = cursors[section_id]
        for element_id in section["element_ids"]:
            if element_id not in item_by_id:
                raise LayoutError(f"Section {section_id} references missing element {element_id}")
            item = item_by_id[element_id]
            if item in ir.get("data_mappings", []) and item["kind"] in {"bar_chart", "line_chart"}:
                deferred.append((section_id, element_id, item, inner_x, cursor, inner_w))
                cursor += 240
                continue
            if element_id in {entry["id"] for entry in ir.get("legend", [])}:
                continue
            if element_id in {entry["id"] for entry in ir.get("connections", [])}:
                label = f'{item["from"]} → {item["to"]}: {item.get("label") or item["interface"]}'
                size, fill, semantic = 12, "#FFFFFF", "data-connection-text-id"
            elif element_id in {entry["id"] for entry in ir.get("entities", [])}:
                attrs = "; ".join(f"{key}={value}" for key, value in sorted(item.get("attributes", {}).items()))
                quantity = "" if item.get("quantity") in (None, "") else f' × {item["quantity"]}'
                label = f'{item["name"]}\n{item["type"]}{quantity}' + (f'\n{attrs}' if attrs else "")
                size, fill, semantic = 12, "#EAF2F8", "data-entity-id"
            elif element_id in {entry["id"] for entry in ir.get("steps", [])}:
                detail = item.get("milestone") or " / ".join(item.get("outputs", []))
                termination = f'\nTermination: {item["termination_condition"]}' if item.get("termination_condition") else ""
                label = f'{item["number"]}. {item["name"]} [{item["kind"]}]' + (f'\n{detail}' if detail else "") + termination
                size, fill, semantic = 12, "#EAF4EA", "data-step-id"
            elif element_id in {entry["id"] for entry in ir.get("flows", [])}:
                label = f'{item["name"]} [{item["kind"]}]: ' + " → ".join(item.get("path", []))
                size, fill, semantic = 11, "#FFFFFF", "data-flow-id"
            else:
                label = item.get("display_text") or item.get("label") or ""
                if item.get("unit") and item.get("value") is not None and item["unit"] not in label:
                    label += f' {item["unit"]}'
                size, fill, semantic = 12, "#FFFFFF", "data-mapping-id"
            h = text_height(label, inner_w - 22, size) + 20
            if cursor + h > panel["y"] + panel["h"] - 12:
                raise LayoutError(f"Section {section_id} overflows at {element_id}; no text was omitted")
            node_id = f'node-{element_id}'
            out.append(f'<g id="{node_id}" {semantic}="{element_id}" data-section-id="{section_id}" data-bbox="{fmt(inner_x)},{fmt(cursor)},{fmt(inner_w)},{fmt(h)}"><rect x="{fmt(inner_x)}" y="{fmt(cursor)}" width="{fmt(inner_w)}" height="{fmt(h)}" rx="8" fill="{fill}" stroke="#536878"/>')
            block, _ = text_svg(inner_x + 11, cursor + 20, label, size, inner_w - 22, css="node-label", element_id=f'{semantic[5:-3] if semantic.endswith("-id") else "element"}-text-{element_id}')
            out.extend([block, '</g>'])
            box = {"x": inner_x, "y": cursor, "w": inner_w, "h": h}
            layout["nodes"][element_id] = box
            if semantic == "data-entity-id":
                entity_boxes[element_id] = box
            cursor += h + 8
        cursors[section_id] = cursor
    out.append('</g>')

    out.append(f'<g id="layer-connections" inkscape:groupmode="layer" inkscape:label="Directed scientific relationships" font-family="{esc(canvas["font_family"])}">')
    flows = {item["id"]: item for item in ir.get("flows", [])}
    legends = {item["style_key"]: item for item in ir.get("legend", [])}
    for connection in ir.get("connections", []):
        if connection["from"] not in entity_boxes or connection["to"] not in entity_boxes:
            raise LayoutError(f"Connection {connection['id']} endpoints must be assigned to sections and rendered")
        a, b = entity_boxes[connection["from"]], entity_boxes[connection["to"]]
        same_row = abs((a["y"] + a["h"] / 2) - (b["y"] + b["h"] / 2)) < 2
        if same_row and b["x"] >= a["x"]:
            sx, sy, tx, ty = a["x"] + a["w"], a["y"] + a["h"] / 2, b["x"], b["y"] + b["h"] / 2
        elif b["y"] >= a["y"] + a["h"]:
            sx, sy, tx, ty = a["x"] + a["w"] / 2, a["y"] + a["h"], b["x"] + b["w"] / 2, b["y"]
        else:
            sx, sy, tx, ty = a["x"], a["y"] + a["h"] / 2, b["x"] + b["w"], b["y"] + b["h"] / 2
        middle = (sx + tx) / 2
        points = [[sx, sy], [middle, sy], [middle, ty], [tx, ty]] if abs(sx - tx) > 2 else [[sx, sy], [tx, ty]]
        path = "M " + " L ".join(f"{fmt(x)} {fmt(y)}" for x, y in points)
        flow = flows.get(connection.get("flow_id"), {})
        style = legends.get(flow.get("style_key"), {"style_key": "default", "color": "#536878", "line_style": "solid", "marker": "arrow"})
        dash = {"solid": "", "dashed": ' stroke-dasharray="8 5"', "dotted": ' stroke-dasharray="2 5"'}[style.get("line_style", "solid")]
        marker = style.get("marker", "arrow")
        if marker == "bar":
            end = f' marker-end="url(#bar-{esc(style["style_key"])})"'
        else:
            end = f' marker-end="url(#arrow-{esc(style["style_key"])})"' if marker in {"arrow", "double-arrow"} else ""
        start = f' marker-start="url(#arrow-{esc(style["style_key"])})"' if marker == "double-arrow" or connection["direction"] == "bidirectional" else ""
        out.append(f'<g id="connection-{connection["id"]}" data-connection-id="{connection["id"]}" data-from="{connection["from"]}" data-to="{connection["to"]}" data-style-key="{esc(style["style_key"])}" data-marker="{esc(marker)}"><path d="{path}" stroke="{style["color"]}" stroke-width="2.2" fill="none"{dash}{start}{end}/></g>')
        layout["connections"].append({"id": connection["id"], "points": points})
    out.append('</g>')

    out.append(f'<g id="layer-data" inkscape:groupmode="layer" inkscape:label="Source-mapped quantitative data" font-family="{esc(canvas["font_family"])}">')
    for section_id, element_id, mapping, x, y, w in deferred:
        panel = panels[section_id]
        if y + 230 > panel["y"] + panel["h"] - 12:
            raise LayoutError(f"Section {section_id} chart {element_id} exceeds fixed panel")
        values = [float(point["value"]) for point in mapping["data"]]
        if not values:
            raise LayoutError(f"Chart {element_id} has no data")
        chart_x, chart_y, chart_w, chart_h = x + 54, y + 42, w - 76, 130
        vmin, vmax = min(values + [0.0]), max(values + [0.0])
        span = vmax - vmin or 1.0
        out.append(f'<g id="chart-{element_id}" data-mapping-id="{element_id}" data-chart-kind="{mapping["kind"]}" data-section-id="{section_id}" data-bbox="{fmt(x)},{fmt(y)},{fmt(w)},230"><rect x="{fmt(x)}" y="{fmt(y)}" width="{fmt(w)}" height="230" rx="8" fill="#FFFFFF" stroke="#536878"/>')
        title = mapping["label"] + (f' ({mapping["unit"]})' if mapping.get("unit") else "")
        block, _ = text_svg(x + 10, y + 24, title, 13, w - 20, css="chart-title", element_id=f'chart-title-{element_id}')
        out.append(block)
        out.append(f'<path d="M {fmt(chart_x)} {fmt(chart_y)} V {fmt(chart_y + chart_h)} H {fmt(chart_x + chart_w)}" stroke="#536878" stroke-width="1.2" fill="none"/>')
        points = []
        for index, point in enumerate(mapping["data"]):
            px = chart_x + (index + 0.5) * chart_w / len(values)
            py = chart_y + chart_h - (float(point["value"]) - vmin) / span * (chart_h - 20)
            points.append((px, py))
            point_key = f'{element_id}-p{index + 1}'
            if mapping["kind"] == "bar_chart":
                bar_w = max(8, chart_w / len(values) * 0.52)
                out.append(f'<rect id="bar-{point_key}" x="{fmt(px - bar_w / 2)}" y="{fmt(py)}" width="{fmt(bar_w)}" height="{fmt(chart_y + chart_h - py)}" fill="#6C9BC5"/>')
            out.append(f'<g id="data-point-{point_key}" data-point-key="{point_key}" data-mapping-id="{element_id}" data-point-index="{index}" data-point-label="{esc(point["label"])}" data-value="{esc(number_text(point["value"]))}">')
            block, _ = text_svg(px, chart_y + chart_h + 20, point["label"], 11, chart_w / len(values), anchor="middle", css="data-label", element_id=f'data-label-{point_key}')
            out.append(block)
            block, _ = text_svg(px, py - 8, number_text(point["value"]), 11, chart_w / len(values), anchor="middle", css="data-value", element_id=f'data-value-{point_key}')
            out.extend([block, '</g>'])
        if mapping["kind"] == "line_chart":
            out.append(f'<path d="M ' + ' L '.join(f'{fmt(px)} {fmt(py)}' for px, py in points) + '" fill="none" stroke="#35618F" stroke-width="2.2"/>')
            for index, (px, py) in enumerate(points, 1):
                out.append(f'<circle id="marker-{element_id}-p{index}" cx="{fmt(px)}" cy="{fmt(py)}" r="4" fill="#35618F"/>')
        out.append('</g>')
        layout["charts"].append({"id": element_id, "section_id": section_id, "x": x, "y": y, "w": w, "h": 230, "unit": mapping.get("unit", ""), "values": [point["value"] for point in mapping["data"]]})
    out.append('</g>')

    footer_y = height - margin - footer_height
    out.append(f'<g id="layer-legend" inkscape:groupmode="layer" inkscape:label="Legend" font-family="{esc(canvas["font_family"])}">')
    out.append(f'<g id="legend" data-bbox="{fmt(margin)},{fmt(footer_y)},{fmt(width - 2 * margin)},{fmt(legend_height)}">')
    block, _ = text_svg(margin, footer_y + 24, "Legend / 图例", 14, width - 2 * margin, css="legend-title", element_id="legend-title")
    out.append(block)
    for index, entry in enumerate(ir.get("legend", [])):
        y = footer_y + 50 + index * 28
        dash = {"solid": "", "dashed": ' stroke-dasharray="8 5"', "dotted": ' stroke-dasharray="2 5"'}[entry["line_style"]]
        if entry["marker"] == "bar":
            marker = f' marker-end="url(#bar-{esc(entry["style_key"])})"'
        else:
            marker = f' marker-end="url(#arrow-{esc(entry["style_key"])})"' if entry["marker"] in {"arrow", "double-arrow"} else ""
        out.append(f'<g id="legend-{entry["id"]}" data-legend-id="{entry["id"]}" data-style-key="{esc(entry["style_key"])}" data-marker="{esc(entry["marker"])}"><path d="M {fmt(margin)} {fmt(y)} H {fmt(margin + 52)}" stroke="{entry["color"]}" stroke-width="2.5" fill="none"{dash}{marker}/></g>')
        block, _ = text_svg(margin + 66, y + 4, entry["label"], 12, width - 2 * margin - 66, css="legend-label", element_id=f'legend-label-{entry["id"]}')
        out.append(block)
    out.append('</g></g>')
    if ir.get("uncertainty"):
        out.append(f'<g id="layer-uncertainty" inkscape:groupmode="layer" inkscape:label="Uncertainty" font-family="{esc(canvas["font_family"])}">')
        for index, item in enumerate(ir["uncertainty"]):
            y = footer_y + legend_height + 18 + index * 30
            block, _ = text_svg(margin, y, "Uncertainty: " + item["message"], 11, width - 2 * margin, css="uncertainty", element_id=f'uncertainty-{item["id"]}', extra=f'data-uncertainty-id="{esc(item["id"])}"')
            out.append(block)
        out.append('</g>')
    out.append('</svg>')
    svg = "\n".join(out) + "\n"
    ET.fromstring(svg)
    # Routes and all declared text boxes must remain inside the one fixed page.
    for box in layout["text_boxes"] + list(layout["nodes"].values()) + layout["charts"]:
        if box["x"] < 0 or box["y"] < 0 or box["x"] + box["w"] > width + 0.01 or box["y"] + box["h"] > height + 0.01:
            raise LayoutError(f"Canvas overflow: {box.get('id', 'node')}")
    return svg, layout


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ir", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--layout")
    args = parser.parse_args()
    try:
        ir = load_json(args.ir)
        svg, layout = render(ir)
        target = Path(args.output)
        target.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(target, svg)
        save_json(args.layout or str(target.parent / "layout_plan.json"), layout)
        print(json.dumps({"svg": str(target), "width": layout["width"], "height": layout["height"], "font": layout["font"]}, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(f"Rendering refused: {exc}", file=__import__("sys").stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
