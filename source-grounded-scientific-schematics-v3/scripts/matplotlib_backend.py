"""Real Matplotlib PDF/PNG fallback renderer driven only by layout.json.

Inputs: layout and figure spec supplied by export.py/stage5_export.py.
Outputs: vector PDF or true raster PNG at requested dimensions.
Dependencies: Matplotlib; no SVG parser, network, or LLM.
Degradation: caller tries CairoSVG/rsvg/Inkscape first and records this backend by name.
"""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from common import INPUT


def render_existing_svg(layout: dict, spec: dict, target: Path, fmt: str,
                        width_px: int, height_px: int, dpi: int) -> None:
    """Limited source-preserving backend for untransformed SVG primitives and true text."""
    from matplotlib import pyplot as plt
    import matplotlib
    matplotlib.rcParams["pdf.fonttype"] = 42
    root = ET.parse(INPUT / layout["base_svg"]).getroot()
    edits = {item["target_id"]: item["text"] for item in layout.get("edits", []) if item.get("edit_kind", "text") == "text"}
    style_edits = {item["target_id"]: item["style"] for item in layout.get("edits", []) if item.get("edit_kind") == "style"}
    relation_edits = {item["target_id"]: item["new_type"] for item in layout.get("edits", []) if item.get("edit_kind") == "relation"}
    size = (width_px / dpi, height_px / dpi) if fmt == "png" else (layout["width_mm"] / 25.4, layout["height_mm"] / 25.4)
    fig = plt.figure(figsize=size)
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, layout["width"]); ax.set_ylim(layout["height"], 0); ax.axis("off")
    scale_pt = layout["width_mm"] / layout["width"] * 72.0 / 25.4
    for element in root.iter():
        transform = element.attrib.get("transform", "")
        if transform and not (element.tag.endswith("}text") and transform.startswith("rotate(")):
            raise ValueError("Matplotlib edit fallback cannot verify general SVG transforms")
        style = dict(item.split(":", 1) for item in element.attrib.get("style", "").split(";") if ":" in item)
        def attr(name, default=None):
            if name in style_edits.get(element.attrib.get("id"), {}):
                return str(style_edits[element.attrib["id"]][name])
            return element.attrib.get(name, style.get(name, default))
        if element.tag.endswith("}rect"):
            ax.add_patch(plt.Rectangle((float(attr("x", 0)), float(attr("y", 0))), float(attr("width", 0)), float(attr("height", 0)),
                                       facecolor=attr("fill", "none"), edgecolor=attr("stroke", "none"),
                                       linewidth=float(attr("stroke-width", 0.75)) * scale_pt))
        elif element.tag.endswith("}circle"):
            ax.add_patch(plt.Circle((float(attr("cx", 0)), float(attr("cy", 0))), float(attr("r", 0)),
                                    facecolor=attr("fill", "none"), edgecolor=attr("stroke", "none"), linewidth=float(attr("stroke-width", 0.75)) * scale_pt))
        elif element.tag.endswith("}line"):
            ax.plot([float(attr("x1", 0)), float(attr("x2", 0))], [float(attr("y1", 0)), float(attr("y2", 0))],
                    color=attr("stroke", "#4A5560"), linewidth=float(attr("stroke-width", 0.75)) * scale_pt)
        elif element.tag.endswith("}path") and not element.attrib.get("marker-start"):
            tokens = attr("d", "").replace(",", " ").split()
            if tokens and all(token in {"M", "L"} or re.fullmatch(r"[-+0-9.eE]+", token) for token in tokens):
                points, index = [], 0
                while index < len(tokens):
                    if tokens[index] in {"M", "L"}:
                        index += 1
                    points.append((float(tokens[index]), float(tokens[index + 1]))); index += 2
                ax.plot([p[0] for p in points], [p[1] for p in points], color=attr("stroke", "#4A5560"),
                        linewidth=float(attr("stroke-width", 0.75)) * scale_pt, linestyle="--" if attr("stroke-dasharray") else "-")
                relation_type = relation_edits.get(element.attrib.get("id"), attr("data-relation-type"))
                if relation_type in {"activation", "upstream", "sequence", "inhibition"} and len(points) >= 2:
                    dx, dy = points[-1][0] - points[-2][0], points[-1][1] - points[-2][1]
                    length = max(1e-6, math.hypot(dx, dy)); ux, uy = dx / length, dy / length
                    px, py = -uy * 5, ux * 5; tip = points[-1]
                    if relation_type == "inhibition":
                        ax.plot([tip[0] - px, tip[0] + px], [tip[1] - py, tip[1] + py], color=attr("stroke", "#4A5560"), linewidth=0.9)
                    else:
                        base = (tip[0] - ux * 10, tip[1] - uy * 10)
                        ax.fill([tip[0], base[0] + px, base[0] - px], [tip[1], base[1] + py, base[1] - py], color=attr("stroke", "#4A5560"))
        elif element.tag.endswith("}text"):
            text = edits.get(element.attrib.get("id"), "".join(element.itertext()))
            if not text.strip():
                continue
            angle = 0
            match = re.match(r"rotate\(([-+0-9.]+)", transform)
            if match:
                angle = -float(match.group(1))
            size_text = attr("font-size", "14").replace("px", "").replace("pt", "")
            ax.text(float(attr("x", 0)), float(attr("y", 0)), text, rotation=angle,
                    ha={"middle": "center", "end": "right"}.get(attr("text-anchor"), "left"),
                    va="baseline", color=attr("fill", "#1A1A1A"), fontsize=float(size_text) * scale_pt,
                    family=spec["font_family"])
    fig.savefig(target, format=fmt, dpi=dpi, facecolor="white")
    plt.close(fig)


def render_layout(layout: dict, spec: dict, target: Path, fmt: str,
                  width_px: int, height_px: int, dpi: int) -> None:
    if layout.get("mode") == "edit":
        return render_existing_svg(layout, spec, target, fmt, width_px, height_px, dpi)
    from matplotlib import pyplot as plt
    import matplotlib
    matplotlib.rcParams["pdf.fonttype"] = 42
    matplotlib.rcParams["ps.fonttype"] = 42
    from matplotlib.patches import FancyBboxPatch, Rectangle, Circle
    from matplotlib.lines import Line2D
    matplotlib_size = (width_px / dpi, height_px / dpi) if fmt == "png" else (
        layout["width_mm"] / 25.4, layout["height_mm"] / 25.4)
    fig = plt.figure(figsize=matplotlib_size)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, layout["width"])
    ax.set_ylim(layout["height"], 0)
    ax.axis("off")
    font_size = max(6, spec["min_font_pt"])
    for shape in layout.get("axis_shapes", []):
        ax.add_line(Line2D([shape["x1"], shape["x2"]], [shape["y1"], shape["y2"]],
                           color="#D9E0E5" if shape["role"] == "grid" else "#4A5560", linewidth=0.6))
    for mark in layout.get("marks", []):
        color = mark.get("fill", mark.get("stroke", "#0072B2"))
        if mark["type"] == "rect":
            ax.add_patch(Rectangle((mark["x"], mark["y"]), mark["width"], mark["height"], facecolor=color, linewidth=0.6))
        elif mark["type"] == "circle":
            ax.add_patch(Circle((mark["cx"], mark["cy"]), mark["r"], facecolor=color, linewidth=0.6))
        elif mark["type"] == "polyline":
            ax.add_line(Line2D([point[0] for point in mark["points"]], [point[1] for point in mark["points"]],
                               color=mark.get("stroke", "#0072B2"), linewidth=1.0))
    for node in layout.get("nodes", []):
        ax.add_patch(FancyBboxPatch((node["x"], node["y"]), node["width"], node["height"],
                                    boxstyle="round,pad=0.02,rounding_size=6",
                                    facecolor="#EAF1F5" if node["kind"] == "container" else "#F4F7F9",
                                    edgecolor="#4A5560", linewidth=0.6))
        if node["kind"] == "container":
            ax.text(node["x"] + 12, node["y"] + 22, node["label"], fontsize=font_size,
                    ha="left", va="center", family=spec["font_family"])
        else:
            ax.text(node["x"] + node["width"] / 2, node["y"] + node["height"] / 2,
                    "\n".join(node["lines"]), fontsize=font_size, ha="center", va="center",
                    family=spec["font_family"])
    for edge in layout.get("edges", []):
        points = edge["points"]
        if not points:
            continue
        xs, ys = [point[0] for point in points], [point[1] for point in points]
        ax.add_line(Line2D(xs, ys, color="#4A5560", linewidth=0.7,
                           linestyle=":" if edge["type"] == "correlation" else "--" if edge.get("alternative") or edge["type"] in {"localization", "transport", "dependence"} else "-"))
        if edge["type"] in {"activation", "promotion", "phosphorylation", "degradation", "transport", "regulation",
                            "upstream", "causation", "sequence", "transformation", "dependence"}:
            dx, dy = points[-1][0] - points[-2][0], points[-1][1] - points[-2][1]
            length = max(1e-6, math.hypot(dx, dy))
            ux, uy = dx / length, dy / length
            px, py = -uy * 4, ux * 4
            tip = points[-1]
            base = (tip[0] - ux * 10, tip[1] - uy * 10)
            ax.fill([tip[0], base[0] + px, base[0] - px], [tip[1], base[1] + py, base[1] - py], color="#4A5560")
        elif edge["type"] == "inhibition":
            dx, dy = points[-1][0] - points[-2][0], points[-1][1] - points[-2][1]
            length = max(1e-6, math.hypot(dx, dy))
            px, py = -dy / length * 8, dx / length * 8
            tip = points[-1]
            ax.add_line(Line2D([tip[0] - px, tip[0] + px], [tip[1] - py, tip[1] + py], color="#4A5560", linewidth=0.9))
    for label in layout.get("labels", []):
        ax.text(label["x"], label["y"], label["text"], fontsize=font_size * (1.4 if label["role"] == "title" else 1),
                ha={"middle": "center", "end": "right"}.get(label.get("anchor"), "left"), va="baseline",
                rotation=label.get("rotate") or 0, family=spec["font_family"], color="#1A1A1A")
    for item in layout.get("legend", []):
        ax.add_patch(Rectangle((item["x"], item["y"] - 13), 18, 12, facecolor=item["color"], linewidth=0))
        ax.text(item["x"] + 25, item["y"] - 2, item["label"], fontsize=font_size, family=spec["font_family"])
    fig.savefig(target, format=fmt, dpi=dpi, facecolor="white")
    plt.close(fig)
