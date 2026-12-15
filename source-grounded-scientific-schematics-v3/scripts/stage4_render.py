"""Stage 4: render layered, source-annotated, editable SVG and mapping.

Inputs: figure_spec.json and layout.json.
Outputs: <case>_<figure>.editable.svg, mapping.json; immediate output/figures copies.
Dependencies: Python standard library XML emitter; no raster image is used as source.
Degradation: invalid edit targets fail before replacement; generated SVG is copied before export begins.
"""
from __future__ import annotations

import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from common import (OUTPUT, WORK, RunLogger, atomic_write_text, command_string, copy_incremental,
                    element_id, finish, normalize_space, read_json, slug, write_json)

from common import resume_skip

STAGE = "4_render"
SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)


def tag(name: str) -> str:
    return f"{{{SVG_NS}}}{name}"


def add(parent: ET.Element, name: str, **attributes: Any) -> ET.Element:
    clean = {key.rstrip("_").replace("__", ":").replace("_", "-"): str(value)
             for key, value in attributes.items() if value is not None}
    return ET.SubElement(parent, tag(name), clean)


def source_attributes(source: dict[str, Any]) -> dict[str, Any]:
    return {"data-source": source.get("id", "src_unspecified"),
            "data-source-file": source.get("file", ""), "data-source-page": source.get("page", 1)}


def text_element(parent: ET.Element, identifier: str, text: str, x: float, y: float,
                 source: dict[str, Any], *, anchor: str = "middle", role: str = "label",
                 rotate: int | None = None, lines: list[str] | None = None) -> ET.Element:
    transform = f"rotate({rotate} {x} {y})" if rotate is not None else None
    node = add(parent, "text", id=identifier, x=round(x, 3), y=round(y, 3),
               text_anchor=anchor, class_=f"text {role}", transform=transform, **source_attributes(source))
    if lines and len(lines) > 1:
        offset = -(len(lines) - 1) * 0.6
        for index, line in enumerate(lines):
            span = add(node, "tspan", x=round(x, 3), dy=f"{offset}em" if index == 0 else "1.2em")
            span.text = line
    else:
        node.text = text
    return node


def defs_for(root: ET.Element, spec: dict[str, Any], layout: dict[str, Any]) -> None:
    defs = add(root, "defs", id=f"{slug(spec['case_id'])}_defs")
    colors = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#F0E442", "#000000"]
    variables = [f"--font-family:'{spec['font_family']}',sans-serif", "--text:#1A1A1A",
                 "--line:#4A5560", "--entity-fill:#F4F7F9", "--container-fill:#EAF1F5"]
    variables.extend(f"--category-{index}:{color}" for index, color in enumerate(colors))
    font_px = max(15.0, spec["min_font_pt"] * 6.0 * 25.4 / 72.0)
    rules = [f".text{{font-family:'{spec['font_family']}',sans-serif;fill:#1A1A1A;font-size:{font_px:.3f}px}}",
             f".title{{font-size:{font_px * 1.5:.3f}px;font-weight:600}}", f".panel{{font-size:{font_px * 1.4:.3f}px;font-weight:700}}",
             ".entity-shape{fill:#F4F7F9;stroke:#4A5560;stroke-width:1.2}",
             ".container-shape{fill:#EAF1F5;stroke:#4A5560;stroke-width:1.2;fill-opacity:.55}",
             ".edge{fill:none;stroke:#4A5560;stroke-width:1.4;stroke-linejoin:round}",
             ".edge.transport,.edge.dependence{stroke-dasharray:7 5}", ".edge.correlation{stroke-dasharray:2 4}",
             ".axis{stroke:#4A5560;stroke-width:1.2}", ".grid{stroke:#D9E0E5;stroke-width:1.2}"]
    rules.extend(f".category-{index}{{fill:{color};stroke:{color}}}"
                 for index, color in enumerate(colors))
    style = add(defs, "style", type="text/css")
    style.text = ":root{" + ";".join(variables) + "}" + "".join(rules)
    arrow = add(defs, "marker", id="arrow", viewBox="0 0 10 10", refX=9, refY=5,
                markerWidth=9, markerHeight=9, orient="auto-start-reverse", markerUnits="userSpaceOnUse")
    add(arrow, "path", d="M 0 0 L 10 5 L 0 10 z", fill="#4A5560")
    tee = add(defs, "marker", id="tee", viewBox="-12 -12 12 24", refX=0, refY=0,
              markerWidth=14, markerHeight=20, orient="auto", markerUnits="userSpaceOnUse")
    add(tee, "path", d="M 0 -9 L 0 9", fill="none", stroke="#4A5560", stroke_width=2)


def render_layout(spec: dict[str, Any], layout: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    case_id = spec["case_id"]
    root = ET.Element(tag("svg"), {"id": element_id(case_id, "figure", layout["id"]),
        "width": f"{layout['width_mm']}mm", "height": f"{layout['height_mm']}mm",
        "viewBox": f"0 0 {layout['width']} {layout['height']}", "version": "1.1",
        "role": "img", "aria-label": f"Source-grounded {layout['kind']} {layout['id']}"})
    defs_for(root, spec, layout)
    add(root, "rect", id=element_id(case_id, "annotation", layout["id"] + "_background"),
        x=0, y=0, width=layout["width"], height=layout["height"], fill="#FFFFFF")
    layers = {}
    for name in ("nodes", "edges", "labels", "legend", "annotations", "axes", "data"):
        layers[name] = add(root, "g", id=f"layer:{name}", **{"data-layer": name})
    mappings: list[dict[str, Any]] = []

    def mapping(identifier: str, kind: str, source: dict[str, Any], confidence: float = 1.0,
                derivation: str | None = None) -> None:
        item = {"element_id": identifier, "element_type": kind, "figure_id": layout["id"], "source": source,
                "confidence": confidence, "verified": bool(source.get("id"))}
        if derivation:
            item["derivation"] = derivation
        mappings.append(item)

    for node in layout["nodes"]:
        group = add(layers["nodes"], "g", id=node["id"], class_=f"entity {node['kind']}",
                    data_entity_id=node["entity_id"], **source_attributes(node["source"]))
        shape_class = "container-shape" if node["kind"] == "container" else "entity-shape"
        shape_id = node["id"] + "_shape"
        add(group, "rect", id=shape_id, x=node["x"], y=node["y"], width=node["width"], height=node["height"],
            rx=8 if node["kind"] != "container" else 4, class_=shape_class, **source_attributes(node["source"]))
        label_id = node["id"] + "_text"
        if node["kind"] == "container":
            text_element(group, label_id, node["label"], node["x"] + 12, node["y"] + 22,
                         node["source"], anchor="start", role="label")
        else:
            text_element(group, label_id, node["label"], node["x"] + node["width"] / 2,
                         node["y"] + node["height"] / 2 + 5, node["source"], lines=node["lines"])
        for identifier in (node["id"], shape_id, label_id):
            mapping(identifier, "entity", node["source"], confidence=node.get("confidence", 0.0))
    for edge in layout["edges"]:
        if edge["type"] == "parallel":
            continue
        source = edge["source_evidence"]
        points = " ".join(("M" if index == 0 else "L") + f" {point[0]} {point[1]}"
                          for index, point in enumerate(edge["points"]))
        marker = "url(#tee)" if edge["type"] == "inhibition" else (
            "url(#arrow)" if edge["type"] in {"activation", "promotion", "phosphorylation", "degradation", "transport",
                                                   "regulation", "localization", "upstream", "causation", "sequence",
                                                   "transformation", "dependence"} else None)
        add(layers["edges"], "path", id=edge["id"], d=points, class_=f"edge {edge['type']}",
            marker_end=marker, stroke_dasharray=("7 5" if edge["type"] in {"localization", "transport", "dependence"} else "2 4" if edge["type"] == "correlation" else "7 5" if edge.get("alternative") else None),
            data_relation_id=edge["relation_id"], data_relation_type=edge["type"], data_conflict_alternative=str(edge.get("alternative", False)).lower(),
            data_source_entity=edge["source"], data_target_entity=edge["target"],
            **source_attributes(source))
        mapping(edge["id"], "relation", source, confidence=edge.get("confidence", 0.0))
    for relation in layout.get("contains", []):
        source = relation["source_evidence"]
        add(layers["edges"], "g", id=relation["id"], data_relation_id=relation["relation_id"], data_relation_type="contains",
            data_source_entity=relation["source"], data_target_entity=relation["target"],
            data_representation="nested-container", **source_attributes(source))
        mapping(relation["id"], "relation", source, confidence=relation.get("confidence", 0.0))
    for index, shape in enumerate(layout.get("axis_shapes", [])):
        axis_source = next((label["source"] for label in layout["labels"] if label["role"] == "axis"),
                           {"id": "src_axis", "file": layout.get("snapshot", ""), "page": 1,
                            "locator": "derived:axis", "quote": "axis geometry from bound data"})
        identifier = element_id(case_id, "axis", f"{layout['id']}_line_{index}")
        add(layers["axes"], "line", id=identifier, x1=shape["x1"], y1=shape["y1"], x2=shape["x2"], y2=shape["y2"],
            class_=shape["role"], **source_attributes(axis_source))
        mapping(identifier, "axis", axis_source, derivation="axis geometry")
    for mark in layout.get("marks", []):
        attributes = {key: value for key, value in mark.items()
                      if key in {"x", "y", "width", "height", "cx", "cy", "r"}}
        if mark["type"] == "polyline":
            attributes["points"] = " ".join(f"{point[0]},{point[1]}" for point in mark["points"])
            attributes.update({"fill": "none", "stroke_width": 1.8})
        else:
            attributes["stroke_width"] = 1.2
        category_index = layout.get("categories", []).index(mark.get("category")) if mark.get("category") in layout.get("categories", []) else 0
        attributes.update({"class_": f"data-mark category-{category_index}",
                           "fill": mark.get("fill", "none"), "stroke": mark.get("stroke", mark.get("fill"))})
        add(layers["data"], mark["type"], id=mark["id"], data_category=mark.get("category"),
            data_value=mark.get("value"), **attributes, **source_attributes(mark["source"]))
        mapping(mark["id"], "entity", mark["source"], derivation="direct table value")
    for label in layout["labels"]:
        target_layer = "annotations" if label["role"] == "panel" else "labels"
        text_element(layers[target_layer], label["id"], label["text"], label["x"], label["y"],
                     label["source"], anchor=label.get("anchor", "middle"), role=label["role"],
                     rotate=label.get("rotate"))
        mapping(label["id"], "axis" if label["role"] in {"axis", "x_label", "y_label"} else "label",
                label["source"], derivation=label.get("derivation"))
    for item in layout["legend"]:
        group = add(layers["legend"], "g", id=item["id"], **source_attributes(item["source"]))
        swatch_id, text_id = item["id"] + "_swatch", item["id"] + "_text"
        category_index = layout.get("categories", []).index(item["label"])
        add(group, "rect", id=swatch_id, x=item["x"], y=item["y"] - 13, width=18, height=12,
            class_=f"category-{category_index}", fill=item["color"], **source_attributes(item["source"]))
        text_element(group, text_id, item["label"], item["x"] + 25, item["y"] - 2,
                     item["source"], anchor="start", role="legend")
        for identifier in (item["id"], swatch_id, text_id):
            mapping(identifier, "legend_item", item["source"])
    ET.indent(root, space="  ")
    xml = ET.tostring(root, encoding="unicode", xml_declaration=False)
    return "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n" + xml + "\n", mappings


def render_existing_svg(spec: dict[str, Any], layout: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """Apply sourced text edits in place, retaining IDs, coordinates, and existing groups."""
    from common import INPUT
    tree = ET.parse(INPUT / layout["base_svg"])
    root = tree.getroot()
    elements = {element.attrib["id"]: element for element in root.iter() if "id" in element.attrib}
    existing_layer_ids = {element.attrib.get("id") for element in root}
    for name in ("nodes", "edges", "labels", "legend", "annotations"):
        identifier = f"layer:{name}"
        if identifier not in existing_layer_ids:
            add(root, "g", id=identifier, **{"data-layer": name})
    mappings = [{**item, "figure_id": layout["id"]} for item in layout["base_mapping"]
                if item.get("element_id") not in {edit["target_id"] for edit in layout["edits"]}]
    for edit in layout["edits"]:
        target = elements.get(edit["target_id"])
        if target is None:
            raise ValueError(f"edit target_id absent from base SVG: {edit['target_id']}")
        kind_of_edit = edit.get("edit_kind", "text")
        if kind_of_edit == "style":
            inline = dict(item.split(":", 1) for item in target.attrib.get("style", "").split(";") if ":" in item)
            for prop, old_value in edit.get("old_style", {}).items():
                current = inline.get(prop, target.attrib.get(prop))
                if current != str(old_value):
                    raise ValueError(f"style old value mismatch for {edit['target_id']}:{prop}: {current!r}")
            for prop, value in edit["style"].items():
                inline[prop] = str(value)
                target.attrib[prop] = str(value)
            if inline:
                target.attrib["style"] = ";".join(f"{prop}:{value}" for prop, value in sorted(inline.items()))
            target.attrib.update({key: str(value) for key, value in source_attributes(edit["source"]).items()})
            mappings.append({"element_id": edit["target_id"], "element_type": "style", "figure_id": layout["id"],
                             "source": edit["source"], "confidence": 1.0, "verified": True})
            continue
        if kind_of_edit == "relation":
            current_type = target.attrib.get("data-relation-type")
            if not current_type or not (target.tag.endswith("}path") or target.tag.endswith("}g")):
                raise ValueError("relation edit target must be an SVG path/group with data-relation-type")
            if edit.get("old_type") and current_type != edit["old_type"]:
                raise ValueError(f"relation old_type mismatch: {current_type!r}")
            new_type = edit["new_type"]
            target.attrib["data-relation-type"] = new_type
            classes = [item for item in target.attrib.get("class", "").split() if item != current_type]
            target.attrib["class"] = " ".join(classes + [new_type])
            if new_type == "binding":
                target.attrib.pop("marker-end", None)
            else:
                target.attrib["marker-end"] = "url(#tee)" if new_type == "inhibition" else "url(#arrow)"
            target.attrib.update({key: str(value) for key, value in source_attributes(edit["source"]).items()})
            mappings.append({"element_id": edit["target_id"], "element_type": "relation", "figure_id": layout["id"],
                             "source": edit["source"], "confidence": 1.0, "verified": True})
            continue
        if not target.tag.endswith("}text"):
            raise ValueError(f"edit target must be a true SVG <text> element: {edit['target_id']}")
        current_text = normalize_space("".join(target.itertext()))
        if edit.get("old_text") is not None and current_text != normalize_space(edit["old_text"]):
            raise ValueError(f"edit old_text mismatch for {edit['target_id']}: {current_text!r}")
        for child in list(target):
            target.remove(child)
        target.text = edit["text"]
        target.attrib.update({key: str(value) for key, value in source_attributes(edit["source"]).items()})
        mappings.append({"element_id": edit["target_id"], "element_type": "label", "figure_id": layout["id"],
                         "source": edit["source"], "confidence": 1.0, "verified": True})
    ET.indent(root, space="  ")
    return "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n" + ET.tostring(root, encoding="unicode") + "\n", mappings


def main() -> int:
    started = time.monotonic()
    logger = RunLogger(STAGE)
    if resume_skip(STAGE, logger):
        return 0
    logger.record("stage_start", command=command_string())
    spec = read_json(WORK / "figure_spec.json")
    layouts = read_json(WORK / "layout.json")["figures"]
    all_mappings = []
    artifacts = []
    for layout in layouts:
        if layout["mode"] == "edit":
            xml, mappings = render_existing_svg(spec, layout)
        else:
            xml, mappings = render_layout(spec, layout)
        filename = f"{slug(spec['case_id'])}_{slug(layout['id'])}.editable.svg"
        work_path = WORK / filename
        atomic_write_text(work_path, xml)
        output_path = OUTPUT / "figures" / filename
        copy_incremental(work_path, output_path)
        all_mappings.extend(mappings)
        artifacts.extend([work_path, output_path])
        logger.record("svg_rendered", decision="incremental editable deliverable saved",
                      details={"figure": layout["id"], "path": str(output_path), "elements": len(mappings)})
    write_json(WORK / "mapping.json", {"case_id": spec["case_id"], "mappings": all_mappings})
    finish(STAGE, logger, started, artifacts + [WORK / "mapping.json"],
           {"figures": len(layouts), "mapping_entries": len(all_mappings)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
