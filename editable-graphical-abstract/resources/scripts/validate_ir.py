#!/usr/bin/env python3
"""Preflight sourced IR and validate a rendered or source-preserving edited figure."""
from __future__ import annotations

import argparse
from collections import Counter
from decimal import Decimal, InvalidOperation
import json
import math
from pathlib import Path
import re
import sys
sys.dont_write_bytecode = True
import xml.etree.ElementTree as ET

from common import COLLECTIONS, load_json, object_sha256, save_json, sha256_file, sourced_items

NS = "{http://www.w3.org/2000/svg}"
SECTION_ORDER = ("question", "methods", "results", "conclusion")


def norm(text: object) -> str:
    return re.sub(r"\s+", " ", str(text)).strip()


def numeric_key(value: str) -> list[int]:
    return [int(part) for part in value.split(".")]


def locator_region(raw: str, locator: str) -> str | None:
    """Verify the cited line/row/page when the locator uses a supported explicit form."""
    match = re.search(r"\b(line|row|page)\s+(\d+)(?:\s*[-–]\s*(\d+))?", locator, re.I)
    if not match:
        return None
    kind, first, last = match.group(1).lower(), int(match.group(2)), int(match.group(3) or match.group(2))
    if kind == "page":
        pages = re.findall(rf"\[page\s+(\d+)[^\]]*\](.*?)(?=\[page\s+\d+|\Z)", raw, re.S | re.I)
        selected = [body for number, body in pages if first <= int(number) <= last]
        return "\n".join(selected) if selected else ""
    lines = []
    for line in raw.splitlines():
        tagged = re.match(rf"\[{kind}\s+(\d+)\]", line, re.I)
        if tagged and first <= int(tagged.group(1)) <= last:
            lines.append(line)
    return "\n".join(lines) if lines else ""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ir", required=True)
    parser.add_argument("--svg")
    parser.add_argument("--manifest")
    parser.add_argument("--layout")
    parser.add_argument("--pdf")
    parser.add_argument("--png")
    parser.add_argument("--preview")
    parser.add_argument("--export-report")
    parser.add_argument("--report", required=True)
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument("--edited", action="store_true", help="Validate edited SVG structure while retaining IR as semantic baseline")
    args = parser.parse_args()
    checks: list[dict] = []

    def add(check_id: str, passed: bool, message: str, severity: str = "error", **extra) -> None:
        checks.append({"id": check_id, "status": "pass" if passed else severity, "message": message, **extra})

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
        add("ir.schema", not errors, "IR conforms to ir_schema.json" if not errors else f"{len(errors)} schema error(s)", fallback="none")
    except ImportError:
        required = ["schema_version", "case_id", "workorder", "title", "diagram_type", "sections", *COLLECTIONS, "canvas_constraints", "source_audit", "uncertainty"]
        missing = [key for key in required if key not in ir]
        basic = not missing and ir.get("schema_version") == "2.0.0" and ir.get("workorder") == "graphical_abstract" and ir.get("diagram_type") == "graphical_abstract"
        add("ir.schema.required", basic, "Dependency-free required-field and workorder check" if basic else f"Missing/invalid required fields: {missing}", fallback="jsonschema unavailable; reduced structural checks only")

    sections = ir.get("sections", [])
    section_ids = [section.get("id") for section in sections]
    sections_ok = len(sections) == 4 and Counter(section_ids) == Counter(SECTION_ORDER)
    add("sections.exact_four", sections_ok, "Exactly one question/methods/results/conclusion section" if sections_ok else f"Section ids/count invalid: {section_ids}")
    add("sections.reading_order", section_ids == list(SECTION_ORDER), "IR section order is question→methods→results→conclusion" if section_ids == list(SECTION_ORDER) else f"Expected {list(SECTION_ORDER)}, got {section_ids}")
    all_elements = [(collection, item) for collection in COLLECTIONS for item in ir.get(collection, [])]
    element_ids = [item.get("id") for _, item in all_elements]
    claim_ids = [claim.get("id") for section in sections for claim in section.get("claims", [])]
    all_ids = element_ids + claim_ids + [item.get("id") for item in ir.get("uncertainty", [])]
    duplicates = sorted(key for key, count in Counter(all_ids).items() if count > 1)
    add("ir.unique_ids", not duplicates, "Element, claim and uncertainty ids are globally unique" if not duplicates else f"Duplicate ids: {duplicates}")
    assignments = [element_id for section in sections for element_id in section.get("element_ids", [])]
    required_assignments = set(element_ids) - {item["id"] for item in ir.get("legend", [])}
    unknown_assignments = sorted(set(assignments) - set(element_ids))
    duplicate_assignments = sorted(key for key, count in Counter(assignments).items() if count > 1)
    unassigned = sorted(required_assignments - set(assignments))
    assignment_ok = not unknown_assignments and not duplicate_assignments and not unassigned
    add("sections.element_references", assignment_ok, "Every renderable element is assigned exactly once and every reference exists" if assignment_ok else f"Unknown={unknown_assignments}; duplicate={duplicate_assignments}; unassigned={unassigned}")

    manifest_entries: dict[str, dict] = {}
    extracted_raw: dict[str, str] = {}
    if args.manifest:
        try:
            manifest = load_json(args.manifest)
            manifest_entries = {entry["file"]: entry for entry in manifest.get("materials", [])}
            for entry in manifest.get("materials", []):
                if entry.get("text_path") and Path(entry["text_path"]).is_file():
                    extracted_raw[entry["file"]] = Path(entry["text_path"]).read_text(encoding="utf-8")
        except Exception as exc:
            add("sources.manifest_read", False, str(exc))
    ref_issues: list[str] = []
    excerpt_issues: list[str] = []
    locator_issues: list[str] = []
    version_issues: list[str] = []

    def check_ref(ref: object, owner: str) -> None:
        if not isinstance(ref, dict) or not all(isinstance(ref.get(key), str) and ref.get(key) for key in ("file", "locator", "sha256", "version", "excerpt")):
            ref_issues.append(f"{owner}: incomplete source_ref")
            return
        entry = manifest_entries.get(ref["file"])
        if args.manifest and not entry:
            ref_issues.append(f"{owner}: unlisted file {ref['file']}")
            return
        if entry:
            if entry.get("sha256") != ref["sha256"]:
                ref_issues.append(f"{owner}: source sha256 mismatch")
            if entry.get("version") != ref["version"]:
                version_issues.append(f"{owner}: expected version {entry.get('version')!r}, got {ref['version']!r}")
            raw = extracted_raw.get(ref["file"])
            if raw is None:
                excerpt_issues.append(f"{owner}: no extracted text available to verify excerpt")
            else:
                if norm(ref["excerpt"]) not in norm(raw):
                    excerpt_issues.append(f"{owner}: excerpt is not verbatim in extracted source")
                region = locator_region(raw, ref["locator"])
                if region is not None and norm(ref["excerpt"]) not in norm(region):
                    locator_issues.append(f"{owner}: excerpt absent from cited locator {ref['locator']!r}")

    for element_type, element_id, item in sourced_items(ir):
        if element_type != "uncertainty":
            check_ref(item.get("source_ref"), f"{element_type}:{element_id}")
        for index, ref in enumerate(item.get("source_refs", [])):
            check_ref(ref, f"{element_type}:{element_id}:source_refs[{index}]")
    add("sources.complete_hashes", not ref_issues, "Every element, claim and data point has a complete manifest-bound source hash" if not ref_issues else "; ".join(ref_issues[:30]))
    add("sources.versions", not version_issues, "Every source version exactly matches the input manifest" if not version_issues else "; ".join(version_issues[:30]))
    add("sources.excerpts", not excerpt_issues, "Every source excerpt was verified against extracted material" if not excerpt_issues else "; ".join(excerpt_issues[:30]))
    add("sources.locators", not locator_issues, "Excerpts occur in their cited line/row/page locators" if not locator_issues else "; ".join(locator_issues[:30]))
    if args.manifest:
        add("sources.manifest_present", bool(manifest_entries), f"Validated against {len(manifest_entries)} manifest material(s)" if manifest_entries else "Manifest has no readable entries")

    source_hashes = sorted({item.get("source_ref", {}).get("sha256") for _, _, item in sourced_items(ir) if item.get("source_ref", {}).get("sha256")})
    if ir.get("source_version") and len(source_hashes) == 1:
        add("ir.source_version", ir["source_version"] == f"sha256:{source_hashes[0]}", "IR source_version matches the material hash" if ir["source_version"] == f"sha256:{source_hashes[0]}" else "IR source_version does not match material SHA-256")

    entities = {item["id"]: item for item in ir.get("entities", [])}
    steps = {item["id"]: item for item in ir.get("steps", [])}
    flows = {item["id"]: item for item in ir.get("flows", [])}
    legend_by_style = {item["style_key"]: item for item in ir.get("legend", [])}
    add("legend.unique_styles", len(legend_by_style) == len(ir.get("legend", [])), "Legend style keys are unique")
    connection_issues: list[str] = []
    for connection in ir.get("connections", []):
        if connection["from"] not in entities or connection["to"] not in entities:
            connection_issues.append(f"{connection['id']}: dangling endpoint")
        for endpoint, port_key in ((connection["from"], "from_port"), (connection["to"], "to_port")):
            port_id = connection.get(port_key)
            if endpoint in entities and port_id:
                if port_id not in {port["id"] for port in entities[endpoint].get("ports", [])}:
                    connection_issues.append(f"{connection['id']}: unknown {port_key} {port_id}")
        flow_id = connection.get("flow_id")
        if flow_id:
            flow = flows.get(flow_id)
            if not flow:
                connection_issues.append(f"{connection['id']}: unknown flow {flow_id}")
            else:
                if (flow["from"], flow["to"]) != (connection["from"], connection["to"]):
                    connection_issues.append(f"{connection['id']}: direction differs from flow {flow_id}")
                if flow["style_key"] not in legend_by_style:
                    connection_issues.append(f"{connection['id']}: flow style absent from legend")
        else:
            connection_issues.append(f"{connection['id']}: flow_id is required for an explicit legend-backed relationship style")
        if not connection.get("interface"):
            connection_issues.append(f"{connection['id']}: interface unspecified")
    add("connections.endpoints_interfaces", not connection_issues, "Connections have valid endpoints, ports, flows and interfaces" if not connection_issues else "; ".join(connection_issues))
    flow_issues: list[str] = []
    for flow in ir.get("flows", []):
        if flow["style_key"] not in legend_by_style:
            flow_issues.append(f"{flow['id']}: style absent from legend")
        if not any(connection.get("flow_id") == flow["id"] for connection in ir.get("connections", [])):
            flow_issues.append(f"{flow['id']}: no connection renders this flow")
        if flow["from"] not in entities | steps or flow["to"] not in entities | steps:
            flow_issues.append(f"{flow['id']}: invalid from/to")
        if flow.get("path"):
            if any(node not in entities | steps for node in flow["path"]):
                flow_issues.append(f"{flow['id']}: unknown path node")
            elif flow["path"][0] != flow["from"] or flow["path"][-1] != flow["to"]:
                flow_issues.append(f"{flow['id']}: path endpoints disagree")
    add("flows.paths", not flow_issues, "Flow paths, styles and connections agree" if not flow_issues else "; ".join(flow_issues))
    step_issues: list[str] = []
    main_numbers = sorted((item["number"] for item in ir.get("steps", []) if item["kind"] == "main"), key=numeric_key)
    if main_numbers and main_numbers != [str(index) for index in range(1, len(main_numbers) + 1)]:
        step_issues.append(f"main sequence is not continuous: {main_numbers}")
    for step in ir.get("steps", []):
        step_issues.extend(f"{step['id']}: unknown dependency {dep}" for dep in step.get("depends_on", []) if dep not in steps)
        step_issues.extend(f"{step['id']}: unknown entity {entity_id}" for entity_id in step.get("entity_ids", []) if entity_id not in entities)
    add("steps.references", not step_issues, "Step numbering, dependencies and entity references are valid" if not step_issues else "; ".join(step_issues))
    mapping_issues: list[str] = []
    for mapping in ir.get("data_mappings", []):
        target = mapping.get("target_id")
        if target is not None and target not in entities | steps:
            mapping_issues.append(f"{mapping['id']}: unknown target_id {target}")
        labels = [point.get("label") for point in mapping.get("data", [])]
        if len(labels) != len(set(labels)):
            mapping_issues.append(f"{mapping['id']}: data point labels must be unique for independent source mapping")
        if mapping["kind"] in {"bar_chart", "line_chart"} and not mapping.get("data"):
            mapping_issues.append(f"{mapping['id']}: chart has no data points")
    add("data.mapping_references", not mapping_issues, "Data targets and point source ids are valid" if not mapping_issues else "; ".join(mapping_issues))

    audit = ir.get("source_audit", {})
    audit_issues: list[str] = []
    if Counter(audit.get("expected_entity_names", [])) != Counter(entity["name"] for entity in entities.values()):
        audit_issues.append("expected_entity_names differ from entities")
    if sorted(audit.get("expected_step_numbers", []), key=numeric_key) != sorted((step["number"] for step in steps.values()), key=numeric_key):
        audit_issues.append("expected_step_numbers differ from steps")
    expected_numbers = sorted(str(value) for value in audit.get("expected_numeric_labels", []))
    actual_numbers = sorted([str(item["value"]) for item in ir.get("data_mappings", []) if item.get("value") is not None] + [str(point["value"]) for item in ir.get("data_mappings", []) for point in item.get("data", [])])
    if Counter(expected_numbers) != Counter(actual_numbers):
        audit_issues.append(f"expected_numeric_labels differ: expected={expected_numbers}, actual={actual_numbers}")
    add("source_audit.consistency", not audit_issues, "Independent source audit lists agree with IR" if not audit_issues else "; ".join(audit_issues))

    if args.svg and not args.preflight:
        try:
            svg_root = ET.parse(args.svg).getroot()
            all_svg = list(svg_root.iter())
            add("svg.parse", True, "SVG is well-formed XML")
        except Exception as exc:
            svg_root, all_svg = None, []
            add("svg.parse", False, f"SVG parse failed: {exc}")
        if svg_root is not None:
            actual_entities = {element.attrib["data-entity-id"] for element in all_svg if "data-entity-id" in element.attrib}
            actual_steps = {element.attrib["data-step-id"] for element in all_svg if "data-step-id" in element.attrib}
            actual_flows = {element.attrib["data-flow-id"] for element in all_svg if "data-flow-id" in element.attrib}
            actual_connections = {element.attrib["data-connection-id"] for element in all_svg if "data-connection-id" in element.attrib}
            actual_mappings = {element.attrib["data-mapping-id"] for element in all_svg if element.attrib.get("id", "").startswith(("node-", "chart-")) and "data-mapping-id" in element.attrib}
            actual_claims = {element.attrib["data-claim-id"] for element in all_svg if "data-claim-id" in element.attrib}
            actual_sections = [element.attrib["data-section-id"] for element in all_svg if element.attrib.get("id", "").startswith("panel-")]
            comparisons = {
                "entities": (set(entities), actual_entities), "steps": (set(steps), actual_steps), "flows": (set(flows), actual_flows),
                "connections": (set(item["id"] for item in ir.get("connections", [])), actual_connections),
                "mappings": (set(item["id"] for item in ir.get("data_mappings", [])), actual_mappings),
                "claims": (set(claim_ids), actual_claims),
            }
            for name, (expected, actual) in comparisons.items():
                if name == "mappings" and args.edited:
                    # A removed node may be intentional; all remaining mappings are still source-mapped below.
                    add(f"svg.{name}_edited_subset", actual <= expected, f"Edited mapping ids remain a subset of IR: {sorted(actual)}")
                else:
                    add(f"svg.{name}_bidirectional_diff", expected == actual, f"IR and SVG {name} match" if expected == actual else f"Missing={sorted(expected - actual)}; extra={sorted(actual - expected)}")
            add("svg.sections_order", actual_sections == list(SECTION_ORDER), f"SVG reading order is {actual_sections}")
            svg_ids = [element.attrib["id"] for element in all_svg if "id" in element.attrib]
            duplicate_svg_ids = sorted(key for key, count in Counter(svg_ids).items() if count > 1)
            add("svg.unique_ids", not duplicate_svg_ids, "SVG ids are unique" if not duplicate_svg_ids else f"Duplicates: {duplicate_svg_ids}")
            required_layers = {"layer-background", "layer-panels", "layer-apparatus", "layer-connections", "layer-annotations", "layer-legend", "layer-data"}
            layers = {element.attrib.get("id") for element in all_svg if element.attrib.get("{http://www.inkscape.org/namespaces/inkscape}groupmode") == "layer"}
            add("svg.editable_layers", required_layers.issubset(layers), "All semantic Inkscape layers exist" if required_layers.issubset(layers) else f"Missing={sorted(required_layers - layers)}")
            texts = [element for element in all_svg if element.tag == NS + "text"]
            images = [element for element in all_svg if element.tag == NS + "image"]
            add("svg.real_text", bool(texts) and not images, f"{len(texts)} real text elements; {len(images)} raster images")
            bad_tspans = [element.attrib.get("id") for element in texts if not list(element) or any(child.tag != NS + "tspan" for child in element)]
            add("svg.real_tspans", not bad_tspans, "Every text element contains real tspan children" if not bad_tspans else f"Text without tspans: {bad_tspans}")
            missing_text_metadata = [element.attrib.get("id") for element in texts if "data-text" not in element.attrib]
            add("svg.text_source_strings", not missing_text_metadata, "Every text element retains its full data-text string" if not missing_text_metadata else f"Missing data-text: {missing_text_metadata}")
            parent_map = {child: parent for parent in all_svg for child in parent}
            text_fit_issues = []
            for element in texts:
                parent = parent_map.get(element)
                bbox = parent.attrib.get("data-bbox", "") if parent is not None else ""
                if re.fullmatch(r"-?[0-9.]+,-?[0-9.]+,[0-9.]+,[0-9.]+", bbox):
                    try:
                        size = float(element.attrib.get("font-size", "12"))
                        needed = len(list(element)) * size * 1.25 + 8
                        if needed > float(bbox.split(",")[3]) + 0.01:
                            text_fit_issues.append(element.attrib.get("id"))
                    except ValueError:
                        text_fit_issues.append(element.attrib.get("id"))
            add("svg.text_within_cards", not text_fit_issues, "Wrapped tspans fit their declared claim/node/chart cards" if not text_fit_issues else f"Text exceeds card: {text_fit_issues}")
            font_sizes = []
            for element in all_svg:
                if "font-size" in element.attrib:
                    try:
                        font_sizes.append(float(element.attrib["font-size"]))
                    except ValueError:
                        add("svg.font_size_numeric", False, f"Invalid font-size on {element.attrib.get('id')}")
            min_size = min(font_sizes or [0])
            add("svg.minimum_font", bool(font_sizes) and min_size >= 10, f"Minimum explicit SVG font size={min_size:g}; required >=10")
            text_by_id = {element.attrib.get("id"): norm(element.attrib.get("data-text", "")) for element in texts}
            if not args.edited:
                absent_text = []
                for section in sections:
                    for claim in section.get("claims", []):
                        if text_by_id.get(f"claim-text-{claim['id']}") != norm(claim["text"]):
                            absent_text.append(claim["id"])
                add("svg.claim_text_complete", not absent_text, "Every claim is present verbatim via data-text/tspans" if not absent_text else f"Missing/changed claims: {absent_text}")
                ir_hash_ok = svg_root.attrib.get("data-ir-sha256") == object_sha256(ir)
                add("svg.ir_hash", ir_hash_ok, "SVG embeds canonical IR hash")
            else:
                add("svg.edited_mode", True, "Edited figure accepted as an intentional structural subset; source IR hash retained for audit")

            used_styles = {element.attrib["data-style-key"] for element in all_svg if "data-style-key" in element.attrib and "data-legend-id" not in element.attrib}
            legend_styles = {item["style_key"] for item in ir.get("legend", [])}
            svg_legend_styles = {element.attrib["data-style-key"] for element in all_svg if "data-legend-id" in element.attrib}
            add("legend.bidirectional_consistency", used_styles <= svg_legend_styles == legend_styles, f"Used={sorted(used_styles)}; SVG legend={sorted(svg_legend_styles)}; IR={sorted(legend_styles)}")
            color_issues = []
            for element in all_svg:
                style_key = element.attrib.get("data-style-key")
                if style_key and ("data-connection-id" in element.attrib or "data-legend-id" in element.attrib):
                    expected = legend_by_style.get(style_key, {}).get("color", "").upper()
                    strokes = [child.attrib.get("stroke", "").upper() for child in element if child.tag == NS + "path"]
                    if any(stroke != expected for stroke in strokes):
                        color_issues.append(element.attrib.get("id"))
            add("legend.color_mapping", not color_issues, "Connection/legend colors exactly match IR" if not color_issues else f"Color mismatch: {color_issues}")
            marker_issues = []
            for element in all_svg:
                style_key = element.attrib.get("data-style-key")
                if style_key and ("data-connection-id" in element.attrib or "data-legend-id" in element.attrib):
                    expected_marker = legend_by_style.get(style_key, {}).get("marker", "")
                    actual_marker = element.attrib.get("data-marker", "")
                    paths = [child for child in element if child.tag == NS + "path"]
                    expected_url = f"url(#bar-{style_key})" if expected_marker == "bar" else f"url(#arrow-{style_key})" if expected_marker in {"arrow", "double-arrow"} else ""
                    if actual_marker != expected_marker or any(path.attrib.get("marker-end", "") != expected_url for path in paths):
                        marker_issues.append(element.attrib.get("id"))
            add("legend.marker_mapping", not marker_issues, "Activation arrows, inhibition bars and other line ends match IR and legend" if not marker_issues else f"Marker mismatch: {marker_issues}")

            # Values are scoped by mapping and point index; equal numbers elsewhere never satisfy a missing point.
            point_issues: list[str] = []
            for mapping in ir.get("data_mappings", []):
                if mapping["kind"] in {"bar_chart", "line_chart"}:
                    for index, point in enumerate(mapping.get("data", [])):
                        key = f"{mapping['id']}-p{index + 1}"
                        matches = [element for element in all_svg if element.attrib.get("data-point-key") == key and element.attrib.get("data-mapping-id") == mapping["id"]]
                        if len(matches) != 1:
                            if not args.edited:
                                point_issues.append(f"{key}: expected one scoped point, got {len(matches)}")
                            continue
                        try:
                            actual = Decimal(matches[0].attrib["data-value"])
                            expected = Decimal(str(point["value"]))
                            if actual != expected or matches[0].attrib.get("data-point-label") != point["label"]:
                                point_issues.append(f"{key}: value/label mismatch")
                        except (InvalidOperation, KeyError):
                            point_issues.append(f"{key}: invalid numeric attribute")
                    chart_title = text_by_id.get(f"chart-title-{mapping['id']}", "")
                    if chart_title and mapping.get("unit") and f"({mapping['unit']})" not in chart_title:
                        point_issues.append(f"{mapping['id']}: unit absent from chart title")
                elif not args.edited and text_by_id.get(f"element-text-{mapping['id']}") is None and text_by_id.get(f"mapping-text-{mapping['id']}") is None:
                    point_issues.append(f"{mapping['id']}: annotation text missing")
            add("data.numeric_consistency_scoped", not point_issues, "Every value, label and unit matches its own data mapping" if not point_issues else "; ".join(point_issues))

            width, height = float(svg_root.attrib.get("width", "0").replace("px", "")), float(svg_root.attrib.get("height", "0").replace("px", ""))
            fixed = not args.edited and width == float(ir["canvas_constraints"]["width"]) and height == float(ir["canvas_constraints"]["height"])
            add("canvas.fixed_page", fixed or args.edited, f"SVG canvas={width:g}x{height:g}; fixed IR canvas={ir['canvas_constraints']['width']}x{ir['canvas_constraints']['height']}")
            overflow = []
            for element in all_svg:
                bbox = element.attrib.get("data-bbox", "")
                if re.fullmatch(r"-?[0-9.]+,-?[0-9.]+,[0-9.]+,[0-9.]+", bbox):
                    x, y, w, h = map(float, bbox.split(","))
                    if x < 0 or y < 0 or x + w > width + 0.01 or y + h > height + 0.01:
                        overflow.append(element.attrib.get("id", "unnamed"))
            layout_path = Path(args.layout) if args.layout else Path(args.svg).parent / "layout_plan.json"
            if layout_path.is_file():
                layout = load_json(layout_path)
                for edge in layout.get("connections", []):
                    if any(x < 0 or y < 0 or x > width or y > height for x, y in edge.get("points", [])):
                        overflow.append(edge["id"])
            add("canvas.no_overflow", not overflow, "Declared bounds and routes are within the fixed canvas" if not overflow else f"Overflow: {sorted(set(overflow))}")

    if not args.preflight:
        export_paths = [args.pdf, args.png, args.preview]
        add("exports.required_paths", all(path and Path(path).is_file() and Path(path).stat().st_size > 0 for path in export_paths), "PDF, 300-dpi PNG and PDF-readback preview are present and nonempty")
        if args.export_report:
            try:
                export = load_json(args.export_report)
                add("exports.report_pass", export.get("status") == "pass", f"Export report status={export.get('status')}")
                if args.svg and export.get("source_sha256") != sha256_file(args.svg):
                    add("exports.current_svg", False, "Export was not made from the current SVG")
            except Exception as exc:
                add("exports.report_read", False, str(exc))
    blocking = [item for item in ir.get("uncertainty", []) if item.get("blocks_export")]
    add("uncertainty.nonblocking", not blocking, "No blocking IR uncertainty" if not blocking else f"Blocking uncertainty: {[item['id'] for item in blocking]}")
    errors = [check for check in checks if check["status"] == "error"]
    warnings = [check for check in checks if check["status"] == "warning"]
    report = {"status": "fail" if errors else "pass", "mode": "preflight" if args.preflight else "edited" if args.edited else "full", "case_id": ir.get("case_id"), "ir_sha256": object_sha256(ir), "checks": checks, "error_count": len(errors), "warning_count": len(warnings)}
    save_json(args.report, report)
    print(json.dumps({"status": report["status"], "errors": len(errors), "warnings": len(warnings), "report": args.report}, ensure_ascii=False))
    return 1 if errors else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:
        report_path = sys.argv[sys.argv.index("--report") + 1] if "--report" in sys.argv else None
        if report_path:
            save_json(report_path, {"status": "fail", "mode": "internal-error", "checks": [{"id": "validator.internal_error", "status": "error", "message": str(exc)}], "error_count": 1, "warning_count": 0})
        print(f"Validator internal error: {exc}", file=sys.stderr)
        raise SystemExit(2)
