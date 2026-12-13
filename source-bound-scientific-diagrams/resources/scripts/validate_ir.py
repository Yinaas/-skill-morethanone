#!/usr/bin/env python3
"""Code-enforced IR, scientific-structure, six-element and SVG checks."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

from common import load_json, save_json

NS = "{http://www.w3.org/2000/svg}"


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def numeric_key(value: str) -> list[int]:
    return [int(part) for part in value.split(".")]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ir", required=True)
    parser.add_argument("--svg")
    parser.add_argument("--manifest")
    parser.add_argument("--pdf")
    parser.add_argument("--png")
    parser.add_argument("--preview")
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    checks: list[dict] = []

    def add(check_id: str, passed: bool, message: str, severity: str = "error") -> None:
        checks.append({"id": check_id, "status": "pass" if passed else severity, "message": message})

    try:
        ir = load_json(args.ir)
    except Exception as exc:
        save_json(args.report, {"status": "fail", "checks": [{"id": "ir.read", "status": "error", "message": str(exc)}]})
        print(str(exc), file=sys.stderr)
        return 2
    try:
        import jsonschema  # type: ignore
        schema = load_json(Path(__file__).resolve().parents[1] / "ir_schema.json")
        errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(ir), key=lambda error: list(error.path))
        for error in errors:
            add("ir.schema." + ".".join(map(str, error.path)), False, error.message)
        add("ir.schema", not errors, "IR conforms to ir_schema.json" if not errors else f"{len(errors)} schema error(s)")
    except ImportError:
        required = ["schema_version", "case_id", "workorder", "title", "diagram_type", "entities", "connections", "steps", "flows", "legend", "data_mappings", "canvas_constraints", "uncertainty"]
        missing = [key for key in required if key not in ir]
        add("ir.schema.required", not missing, "Required top-level fields present" if not missing else f"Missing {missing}; install no package, jsonschema unavailable")
    manifest_entries = {}
    extracted_text = {}
    if args.manifest:
        manifest = load_json(args.manifest)
        manifest_entries = {entry["file"]: entry for entry in manifest.get("materials", [])}
        for entry in manifest.get("materials", []):
            if entry.get("text_path") and Path(entry["text_path"]).is_file():
                extracted_text[entry["file"]] = norm(Path(entry["text_path"]).read_text(encoding="utf-8"))
    collections = ("entities", "connections", "steps", "flows", "legend", "data_mappings")
    all_ids = []
    ref_issues, excerpt_issues = [], []
    for collection in collections:
        for item in ir.get(collection, []):
            all_ids.append(item.get("id"))
            ref = item.get("source_ref", {})
            if not all(ref.get(key) for key in ("file", "locator", "sha256", "version", "excerpt")):
                ref_issues.append(f"{collection}:{item.get('id')} incomplete source_ref")
            elif manifest_entries:
                entry = manifest_entries.get(ref["file"])
                if not entry:
                    ref_issues.append(f"{collection}:{item.get('id')} cites unlisted {ref['file']}")
                elif entry["sha256"] != ref["sha256"]:
                    ref_issues.append(f"{collection}:{item.get('id')} hash mismatch for {ref['file']}")
                elif ref["file"] in extracted_text and norm(ref["excerpt"]) not in extracted_text[ref["file"]]:
                    excerpt_issues.append(f"{collection}:{item.get('id')}")
            for point in item.get("data", []):
                point_ref = point.get("source_ref", {})
                if not all(point_ref.get(key) for key in ("file", "locator", "sha256", "version", "excerpt")):
                    ref_issues.append(f"data point {item.get('id')}:{point.get('label')} incomplete source_ref")
    duplicates = sorted(key for key, count in Counter(all_ids).items() if count > 1)
    add("ir.unique_ids", not duplicates, "Element ids unique" if not duplicates else f"Duplicate ids: {duplicates}")
    add("sources.complete", not ref_issues, "Every element has a manifest-bound source and version" if not ref_issues else "; ".join(ref_issues[:20]))
    add("sources.excerpts", not excerpt_issues, "Text excerpts are verbatim in extracted materials" if not excerpt_issues else f"Check non-verbatim excerpts: {excerpt_issues[:20]}", "warning")
    entities = {item["id"]: item for item in ir.get("entities", [])}
    steps = {item["id"]: item for item in ir.get("steps", [])}
    flows = {item["id"]: item for item in ir.get("flows", [])}
    legend_by_style = {item["style_key"]: item for item in ir.get("legend", [])}
    valid_ids = set(entities) | set(steps)
    connection_issues = []
    for connection in ir.get("connections", []):
        if connection["from"] not in entities or connection["to"] not in entities:
            connection_issues.append(f"{connection['id']}: dangling endpoint")
        for endpoint, port_key in ((connection["from"], "from_port"), (connection["to"], "to_port")):
            port_id = connection.get(port_key)
            if endpoint in entities and port_id:
                ports = {port["id"] for port in entities[endpoint].get("ports", [])}
                if port_id not in ports:
                    connection_issues.append(f"{connection['id']}: unknown {port_key} {port_id}")
        flow_id = connection.get("flow_id")
        if flow_id:
            flow = flows.get(flow_id)
            if not flow:
                connection_issues.append(f"{connection['id']}: unknown flow {flow_id}")
            elif (flow["from"], flow["to"]) != (connection["from"], connection["to"]):
                connection_issues.append(f"{connection['id']}: direction differs from flow {flow_id}")
            elif flow["style_key"] not in legend_by_style:
                connection_issues.append(f"{connection['id']}: flow style {flow['style_key']} absent from legend")
            elif connection["direction"] == "bidirectional" and legend_by_style[flow["style_key"]]["marker"] != "double-arrow":
                connection_issues.append(f"{connection['id']}: bidirectional connection lacks a double-arrow legend")
        if not connection.get("interface"):
            connection_issues.append(f"{connection['id']}: interface unspecified; disclose uncertainty")
    add("connections.endpoints_interfaces", not connection_issues, "Connections have endpoints, valid ports and consistent direction" if not connection_issues else "; ".join(connection_issues))
    flow_issues = []
    for flow in ir.get("flows", []):
        if flow["style_key"] not in legend_by_style:
            flow_issues.append(f"{flow['id']}: style {flow['style_key']} absent from legend")
        if not any(connection.get("flow_id") == flow["id"] for connection in ir.get("connections", [])):
            flow_issues.append(f"{flow['id']}: no connection renders this declared flow")
        if ir.get("diagram_type") in {"process", "technical_route"}:
            flow_issues.append(f"{flow['id']}: step-primary renderer cannot represent entity flows; use composite/entity-primary layout")
        if flow["from"] not in valid_ids or flow["to"] not in valid_ids:
            flow_issues.append(f"{flow['id']}: invalid from/to")
        if flow.get("path"):
            unknown = [node for node in flow["path"] if node not in valid_ids]
            if unknown:
                flow_issues.append(f"{flow['id']}: unknown path nodes {unknown}")
            elif flow["path"][0] != flow["from"] or flow["path"][-1] != flow["to"]:
                flow_issues.append(f"{flow['id']}: path does not match declared endpoints")
    add("flows.paths", not flow_issues, "Flow paths are anchored and ordered" if not flow_issues else "; ".join(flow_issues))
    step_issues = []
    main_numbers = sorted((item["number"] for item in ir.get("steps", []) if item["kind"] == "main"), key=numeric_key)
    if main_numbers:
        expected = [str(index) for index in range(1, len(main_numbers) + 1)]
        if main_numbers != expected:
            step_issues.append(f"main sequence {main_numbers} != {expected}")
    for step in ir.get("steps", []):
        for dependency in step.get("depends_on", []):
            if dependency not in steps:
                step_issues.append(f"{step['id']}: unknown dependency {dependency}")
        for entity_id in step.get("entity_ids", []):
            if entity_id not in entities:
                step_issues.append(f"{step['id']}: unknown entity {entity_id}")
    audit = ir.get("source_audit", {})
    if audit.get("expected_step_numbers"):
        actual = sorted((step["number"] for step in ir.get("steps", [])), key=numeric_key)
        expected = sorted(audit["expected_step_numbers"], key=numeric_key)
        if actual != expected:
            step_issues.append(f"source step diff actual={actual}, expected={expected}")
    add("steps.continuity_coverage", not step_issues, "Step numbering, dependencies and source coverage agree" if not step_issues else "; ".join(step_issues))
    if audit.get("expected_entity_names"):
        actual_names = Counter(entity["name"] for entity in ir.get("entities", []))
        expected_names = Counter(audit["expected_entity_names"])
        missing = list((expected_names - actual_names).elements())
        extra = list((actual_names - expected_names).elements())
        add("entities.source_bidirectional_diff", not missing and not extra, "Entity names match the independent extraction checklist" if not missing and not extra else f"Missing={missing}; extra={extra}")
    svg_root = None
    if args.svg:
        try:
            svg_root = ET.parse(args.svg).getroot()
            add("svg.parse", True, "SVG is well-formed and renderable XML")
        except Exception as exc:
            add("svg.parse", False, f"SVG parse failed: {exc}")
    if svg_root is not None:
        all_elements = list(svg_root.iter())
        actual_entities = {element.attrib["data-entity-id"] for element in all_elements if "data-entity-id" in element.attrib}
        actual_steps = {element.attrib["data-step-id"] for element in all_elements if "data-step-id" in element.attrib}
        actual_connections = {element.attrib["data-connection-id"] for element in all_elements if "data-connection-id" in element.attrib}
        missing_entities, extra_entities = set(entities) - actual_entities, actual_entities - set(entities)
        missing_steps, extra_steps = set(steps) - actual_steps, actual_steps - set(steps)
        add("svg.entities_bidirectional_diff", not missing_entities and not extra_entities, "IR and SVG entities match bidirectionally" if not missing_entities and not extra_entities else f"Missing={sorted(missing_entities)}; extra={sorted(extra_entities)}")
        add("svg.steps_bidirectional_diff", not missing_steps and not extra_steps, "IR and SVG steps match bidirectionally" if not missing_steps and not extra_steps else f"Missing={sorted(missing_steps)}; extra={sorted(extra_steps)}")
        expected_connections = {item["id"] for item in ir.get("connections", [])}
        add("svg.connections_bidirectional_diff", expected_connections == actual_connections, "IR and SVG connections match bidirectionally" if expected_connections == actual_connections else f"IR={sorted(expected_connections)}; SVG={sorted(actual_connections)}")
        svg_ids = [element.attrib["id"] for element in all_elements if "id" in element.attrib]
        duplicate_svg_ids = [key for key, count in Counter(svg_ids).items() if count > 1]
        add("svg.unique_ids", not duplicate_svg_ids, "SVG element ids are unique" if not duplicate_svg_ids else f"Duplicates: {duplicate_svg_ids}")
        required_layers = {"layer-background", "layer-apparatus", "layer-connections", "layer-annotations", "layer-legend", "layer-data"}
        layers = {element.attrib.get("id") for element in all_elements if element.attrib.get("{http://www.inkscape.org/namespaces/inkscape}groupmode") == "layer"}
        add("svg.editable_layers", required_layers.issubset(layers), "Named background/apparatus/connection/annotation/legend/data layers exist" if required_layers.issubset(layers) else f"Missing layers: {sorted(required_layers - layers)}")
        text_count = sum(1 for element in all_elements if element.tag == NS + "text")
        raster_images = sum(1 for element in all_elements if element.tag == NS + "image")
        add("svg.real_text", text_count > 0 and raster_images == 0, f"SVG contains {text_count} real text elements and no raster substitute", "error" if text_count == 0 or raster_images else "warning")
        used_styles = {element.attrib["data-style-key"] for element in all_elements if "data-style-key" in element.attrib and "data-legend-id" not in element.attrib}
        legend_styles = {item["style_key"] for item in ir.get("legend", [])}
        svg_legend_styles = {element.attrib["data-style-key"] for element in all_elements if "data-legend-id" in element.attrib}
        legend_ok = used_styles == svg_legend_styles == legend_styles
        add("legend.bidirectional_consistency", legend_ok, f"Used={sorted(used_styles)}; SVG legend={sorted(svg_legend_styles)}; IR legend={sorted(legend_styles)}")
        color_issues = []
        for element in all_elements:
            style_key = element.attrib.get("data-style-key")
            if not style_key or not ("data-connection-id" in element.attrib or "data-legend-id" in element.attrib):
                continue
            expected_color = legend_by_style.get(style_key, {}).get("color", "").upper()
            strokes = [child.attrib.get("stroke", "").upper() for child in element if child.tag == NS + "path"]
            if expected_color and any(stroke != expected_color for stroke in strokes):
                color_issues.append(f"{element.attrib.get('id')}: strokes={strokes}, expected={expected_color}")
        add("legend.color_mapping", not color_issues, "Connection and legend stroke colors exactly match IR entries" if not color_issues else "; ".join(color_issues))
        svg_text = norm("".join(svg_root.itertext()))
        mapping_issues = []
        rendered_values = []
        for element in all_elements:
            for key in ("data-value", "data-value-label"):
                if key in element.attrib:
                    try:
                        rendered_values.append(float(element.attrib[key]))
                    except ValueError:
                        mapping_issues.append(f"Non-numeric {key}: {element.attrib[key]}")
        for mapping in ir.get("data_mappings", []):
            if mapping.get("display_text") and norm(mapping["display_text"]) not in svg_text:
                mapping_issues.append(f"{mapping['id']}: display text absent")
            for point in mapping.get("data", []):
                if not any(abs(float(rendered) - float(point["value"])) < 1e-12 for rendered in rendered_values):
                    mapping_issues.append(f"{mapping['id']}:{point['label']}: numeric value absent")
        for label in audit.get("expected_numeric_labels", []):
            if norm(label) not in svg_text:
                mapping_issues.append(f"expected numeric label absent: {label}")
        add("data.numeric_consistency", not mapping_issues, "Displayed values and labels match sourced IR mappings" if not mapping_issues else "; ".join(mapping_issues))
        width, height = float(svg_root.attrib.get("width", "0").replace("px", "")), float(svg_root.attrib.get("height", "0").replace("px", ""))
        overflow = []
        for element in all_elements:
            bbox = element.attrib.get("data-bbox", "")
            if re.match(r"^-?[0-9.]+,-?[0-9.]+,[0-9.]+,[0-9.]+$", bbox):
                x, y, w, h = map(float, bbox.split(","))
                if x < 0 or y < 0 or x + w > width + 0.01 or y + h > height + 0.01:
                    overflow.append(element.attrib.get("id", "unnamed"))
        layout_path = Path(args.svg).with_suffix(".layout.json")
        if layout_path.is_file():
            layout = load_json(layout_path)
            for edge in layout.get("connections", []):
                for x, y in edge.get("points", []):
                    if x < 0 or y < 0 or x > width or y > height:
                        overflow.append(edge["id"])
                        break
        add("canvas.no_overflow", not overflow, "All declared bounding boxes and routes lie inside the canvas" if not overflow else f"Overflow: {sorted(set(overflow))}")
        six = {
            "scientific_entities": bool(entities) and not (set(entities) - actual_entities),
            "spatial_relationships": bool(boxes_or_steps(ir)) and not (set(steps) - actual_steps),
            "data_encoding": bool(ir.get("data_mappings") or any(item.get("attributes") or item.get("quantity") is not None for item in ir.get("entities", []))),
            "legend_annotations": bool(ir.get("legend", [])) and legend_ok and text_count > 0,
            "editable_source": required_layers.issubset(layers) and raster_images == 0,
            "export_formats": all(Path(path).is_file() and Path(path).stat().st_size > 0 for path in (args.pdf, args.png, args.preview) if path) and all((args.pdf, args.png, args.preview)),
        }
        for name, passed in six.items():
            add(f"six_elements.{name}", bool(passed), f"Six-element checklist: {name}={'pass' if passed else 'fail'}")
    errors = [check for check in checks if check["status"] == "error"]
    warnings = [check for check in checks if check["status"] == "warning"]
    report = {"status": "fail" if errors else "pass", "case_id": ir.get("case_id"), "checks": checks, "error_count": len(errors), "warning_count": len(warnings)}
    save_json(args.report, report)
    print(json.dumps({"status": report["status"], "errors": len(errors), "warnings": len(warnings), "report": args.report}, ensure_ascii=False))
    return 1 if errors else 0


def boxes_or_steps(ir: dict) -> list:
    return ir.get("entities", []) or ir.get("steps", [])


if __name__ == "__main__":
    raise SystemExit(main())
