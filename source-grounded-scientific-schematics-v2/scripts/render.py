"""Render route A/C with layered SVG; render route B using Matplotlib true text.

Inputs: final figure_spec.json, layout.json, route.json, chart cell provenance.
Outputs: editable SVG and mapping.json, copied incrementally to output/figures.
Dependencies: stdlib SVG renderer for A/C; Matplotlib with svg.fonttype=none for B.
Degradation: route B fails honestly if Matplotlib is unavailable; no bitmap substitution.
"""
from __future__ import annotations

import copy
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from common import (OUTPUT, WORK, RunLogger, atomic_write_text, copy_incremental,
                    finish, read_json, slug, write_json)
import stage4_render


def _is_number(value: str) -> bool:
    try:
        float(value)
        return True
    except ValueError:
        return False


def matplotlib_chart(spec: dict, figure: dict, layout: dict, logger: RunLogger) -> tuple[str, list[dict]]:
    import matplotlib
    matplotlib.rcParams.update({"svg.fonttype": "none", "pdf.fonttype": 42,
                                "ps.fonttype": 42, "font.family": spec["font_family"],
                                "font.size": max(6, spec["min_font_pt"])})
    from matplotlib import pyplot as plt
    from matplotlib.patches import Patch
    chart = figure["chart"]
    rows = sorted(chart["rows"], key=lambda item: (str(item[chart["x"]]), str(item[chart["category_column"]]), item["_source_row"]))
    categories = chart["categories"]
    x_values = sorted({str(row[chart["x"]]) for row in rows},
                      key=lambda value: (float(value), value) if all(_is_number(str(row[chart["x"]])) for row in rows) else (0, value))
    x_index = {value: index for index, value in enumerate(x_values)}
    fig, ax = plt.subplots(figsize=(spec["width_mm"] / 25.4, spec["height_mm"] / 25.4))
    mappings = []
    artist_sources = {}
    def register(artist, identifier, source, kind="entity", derivation=None):
        artist.set_gid(identifier)
        artist_sources[identifier] = source
        item = {"element_id": identifier, "element_type": kind, "figure_id": figure["id"],
                "source": source, "confidence": 1.0, "verified": True}
        if derivation:
            item["derivation"] = derivation
        mappings.append(item)
    bar_marks = [item for item in layout["marks"] if item["type"] == "rect"]
    point_marks = [item for item in layout["marks"] if item["type"] == "circle"]
    line_marks = [item for item in layout["marks"] if item["type"] == "polyline"]
    data_labels = [item for item in layout["labels"] if item["role"] == "data"]
    if chart["type"] == "bar":
        width = 0.72 / len(categories)
        for index, row in enumerate(rows):
            category = str(row[chart["category_column"]])
            x = x_index[str(row[chart["x"]])] - 0.36 + categories.index(category) * width + width / 2
            value = float(row[chart["y"]])
            bars = ax.bar(x, value, width=width, color=chart["color_map"][category], linewidth=0.6)
            register(bars.patches[0], bar_marks[index]["id"], bar_marks[index]["source"], derivation="direct table value")
            text = ax.text(x, value, str(row[chart["y"]]), ha="center", va="bottom" if value >= 0 else "top")
            register(text, data_labels[index]["id"], data_labels[index]["source"], "label")
    else:
        for category in categories:
            subset = [row for row in rows if str(row[chart["category_column"]]) == category]
            xs = [x_index[str(row[chart["x"]])] for row in subset]
            ys = [float(row[chart["y"]]) for row in subset]
            if chart["type"] == "line":
                artists = ax.plot(xs, ys, marker="o", color=chart["color_map"][category], linewidth=1.0)
                line_mark = next(item for item in line_marks if item["category"] == category)
                register(artists[0], line_mark["id"], line_mark["source"], derivation="bound line series")
            else:
                for row in subset:
                    mark_index = rows.index(row)
                    point = ax.scatter([x_index[str(row[chart["x"]])]], [float(row[chart["y"]])],
                                       color=chart["color_map"][category])
                    register(point, point_marks[mark_index]["id"], point_marks[mark_index]["source"],
                             derivation="direct table value")
    ax.set_xticks(range(len(x_values)), x_values)
    y_tick_labels = [label for label in layout["labels"] if "y_tick" in label["id"]]
    y_ticks = sorted(float(label["text"]) for label in y_tick_labels)
    if y_ticks:
        ax.set_ylim(min(y_ticks), max(y_ticks))
        ax.set_yticks(y_ticks)
        from matplotlib import ticker
        ax.yaxis.set_major_formatter(ticker.FixedFormatter([label["text"] for label in sorted(y_tick_labels, key=lambda item: float(item["text"]))]))
    ax.set_xlabel(figure["x_label"]["text"])
    ax.set_ylabel(figure["y_label"]["text"])
    if figure.get("title"):
        ax.set_title(figure["title"]["text"])
    ax.grid(axis="y", color="#D9E0E5", linewidth=0.5)
    ax.set_axisbelow(True)
    # Register visible labels using the source-bound layout labels.
    label_by_text = {}
    for label in layout["labels"]:
        label_by_text.setdefault(str(label["text"]), []).append(label)
    def register_text(text, role=None):
        value = text.get_text().replace("−", "-")
        candidates = label_by_text.get(value, [])
        if role:
            candidates = [item for item in candidates if item["role"] == role]
        if candidates:
            label = candidates[0]
            label_by_text[value].remove(label)
            register(text, label["id"], label["source"],
                     "axis" if label["role"] in {"axis", "x_label", "y_label"} else "label",
                     label.get("derivation"))
    for text in ax.texts:
        register_text(text, "data")
    for text in list(ax.get_xticklabels()) + list(ax.get_yticklabels()):
        register_text(text, "axis")
    register_text(ax.xaxis.label, "x_label")
    register_text(ax.yaxis.label, "y_label")
    register_text(ax.title, "title")
    handles = [Patch(facecolor=chart["color_map"][category], edgecolor=chart["color_map"][category], label=category)
               for category in categories]
    legend = ax.legend(handles=handles, labels=categories, loc="upper left", frameon=False)
    legend.set_gid(layout["legend"][0]["id"] + "_matplotlib" if layout["legend"] else "legend")
    for index, text in enumerate(legend.get_texts()):
        item = layout["legend"][index]
        register(text, item["id"] + "_text", item["source"], "legend_item")
    fig.tight_layout()
    svg_path = WORK / f"{slug(spec['case_id'])}_{slug(figure['id'])}.editable.svg"
    fig.savefig(svg_path, format="svg")
    plt.close(fig)
    xml = postprocess_matplotlib_svg(svg_path, artist_sources, spec)
    return xml, mappings


def postprocess_matplotlib_svg(path: Path, sources: dict, spec: dict) -> str:
    """Reorganize real Matplotlib vector nodes without rasterization or path text."""
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    root = ET.parse(path).getroot()
    output = ET.Element(root.tag, dict(root.attrib))
    for child in root:
        if child.tag.endswith("}defs"):
            output.append(copy.deepcopy(child))
    layers = {}
    for name in ("nodes", "edges", "labels", "legend", "annotations", "data"):
        layers[name] = ET.SubElement(output, "{http://www.w3.org/2000/svg}g",
                                     {"id": "layer:" + name, "data-layer": name})
    figure_group = next((child for child in root if child.attrib.get("id") == "figure_1"), None)
    children = list(figure_group) if figure_group is not None else list(root)
    for child in children:
        identifier = child.attrib.get("id", "")
        if identifier.startswith("legend"):
            target = layers["legend"]
        elif identifier.startswith(("xaxis", "yaxis")) or any(node.tag.endswith("}text") for node in child):
            target = layers["labels"]
        elif identifier.startswith("axes"):
            # Keep axes children editable while separating tick labels and data marks.
            for node in list(child):
                node_id = node.attrib.get("id", "")
                if node_id.startswith(("xaxis", "yaxis")) or any(sub.tag.endswith("}text") for sub in node):
                    layers["labels"].append(node)
                else:
                    layers["data"].append(node)
            continue
        elif identifier.startswith("figure"):
            target = layers["annotations"]
        else:
            target = layers["data"]
        target.append(child)
    for element in output.iter():
        identifier = element.attrib.get("id")
        if identifier in sources:
            source = sources[identifier]
            element.attrib.update({"data-source": source.get("id", ""), "data-source-file": source.get("file", ""),
                                   "data-source-page": str(source.get("page", 1))})
    defs = next((child for child in output if child.tag.endswith("}defs")), None)
    if defs is None:
        defs = ET.Element("{http://www.w3.org/2000/svg}defs")
        output.insert(0, defs)
    style = ET.SubElement(defs, "{http://www.w3.org/2000/svg}style", {"type": "text/css"})
    style.text = ":root{--font-family:'" + spec["font_family"] + "';--text:#1A1A1A;--category-0:#0072B2;--category-1:#D55E00}"
    ET.indent(output, space="  ")
    return "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n" + ET.tostring(output, encoding="unicode") + "\n"


def main() -> int:
    started = time.monotonic()
    logger = RunLogger("render")
    spec = read_json(WORK / "figure_spec.json")
    route = read_json(WORK / "route.json")["route"]
    if route == "B":
        if not read_json(WORK / "env_summary.json")["modules"].get("matplotlib"):
            logger.record("render_failed", exit_code=2, details="Matplotlib unavailable; retain extraction and spec")
            return 2
        layouts = read_json(WORK / "layout.json")["figures"]
        all_mappings = []
        for figure in spec["figures"]:
            layout = next(item for item in layouts if item["id"] == figure["id"])
            xml, mappings = matplotlib_chart(spec, figure, layout, logger)
            filename = f"{slug(spec['case_id'])}_{slug(figure['id'])}.editable.svg"
            atomic_write_text(WORK / filename, xml)
            copy_incremental(WORK / filename, OUTPUT / "figures" / filename)
            all_mappings.extend(mappings)
        write_json(WORK / "mapping.json", {"case_id": spec["case_id"], "mappings": all_mappings})
        finish("4_render", logger, started, [WORK / "mapping.json"], {"engine": "matplotlib", "figures": len(spec["figures"])})
        return 0
    stage4_render.main()
    finish("render", logger, started, [WORK / "mapping.json"], {"engine": "layered-svg", "route": route})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
