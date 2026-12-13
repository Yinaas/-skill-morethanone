#!/usr/bin/env python3
"""Validate six scientific-figure checkpoints using actual renderer readback.

The numeric checks compare source cells with rendered bar heights, point offsets,
error-bar segments, heatmap arrays, and boxplot medians. They do not merely compare
the specification with itself. Exit status is 1 when any checkpoint fails.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List
from xml.etree import ElementTree as ET

import numpy as np
from common import SCHEMA_VERSION, atomic_write_json, cell_value, load_json

TOLERANCE = 1e-8


def checkpoint() -> Dict[str, Any]:
    return {"status": "pass", "errors": [], "warnings": [], "details": {}}


def close(actual: float, expected: float) -> bool:
    return math.isclose(float(actual), float(expected), rel_tol=TOLERANCE, abs_tol=TOLERANCE)


def fail(check: Dict[str, Any], message: str) -> None:
    check["errors"].append(message)


def warn(check: Dict[str, Any], message: str) -> None:
    check["warnings"].append(message)


def registered_paths(data: Dict[str, Any]) -> set:
    return {source.get("path") for source in data.get("source_files", [])}


def validate_sources(mapping: Dict[str, Any], data: Dict[str, Any], scientific: Dict[str, Any], encoding: Dict[str, Any]) -> None:
    paths = registered_paths(data)
    for element in mapping.get("elements", []):
        sources = element.get("sources", [])
        if element.get("role") not in {"annotation", "edited_element"} and not sources:
            fail(scientific, f"{element.get('element_id')}: no source reference")
        for source in sources:
            if not source.get("path"):
                fail(scientific, f"{element.get('element_id')}: source path is empty")
            elif paths and source["path"] not in paths:
                fail(scientific, f"{element.get('element_id')}: source path {source['path']} is not in the ingest registry")
            if element.get("role") in {"y_value", "x_value", "error_magnitude", "heatmap_cell"}:
                if source.get("row") is None or not source.get("column"):
                    fail(encoding, f"{element.get('element_id')}: source must identify row and column")
                try:
                    cell_value(data, source.get("dataset_id"), source["column"], int(source["row"]))
                except Exception as exc:
                    fail(encoding, f"{element.get('element_id')}: cannot resolve source cell: {exc}")
        if element.get("role") == "annotation" and element.get("annotation_type") in {"significance", "sample_size", "error_definition"} and not sources:
            fail(scientific, f"{element.get('element_id')}: {element.get('annotation_type')} annotation lacks evidence")
    scientific["details"]["mapped_elements"] = len(mapping.get("elements", []))


def series_state(state: Dict[str, Any], series_id: str) -> Dict[str, Any]:
    matches = [item for item in state.get("elements", []) if item.get("series_id") == series_id]
    if len(matches) != 1:
        raise KeyError(f"Rendered series {series_id!r} not found exactly once")
    return matches[0]


def validate_encoding(mapping: Dict[str, Any], state: Dict[str, Any], data: Dict[str, Any], spec: Dict[str, Any], check: Dict[str, Any]) -> None:
    compared = 0
    for element in mapping.get("elements", []):
        role = element.get("role")
        if role not in {"y_value", "x_value", "error_magnitude", "heatmap_cell", "boxplot"}:
            continue
        panel_id = element.get("panel")
        panel_state = state.get("panels", {}).get(panel_id, {})
        try:
            if role == "y_value":
                source = element["sources"][0]
                raw = float(cell_value(data, source["dataset_id"], source["column"], int(source["row"])))
                transform = element.get("transform", {})
                expected = raw * float(transform.get("scale", 1.0)) + float(transform.get("offset", 0.0))
                rendered = series_state(panel_state, element["series_id"])
                actual = rendered["observed_values"][element["observed_index"]]
                if not close(actual, expected):
                    fail(check, f"{element['element_id']}: rendered {actual} != source-derived {expected}")
                if abs(expected) >= 1e6 or (expected and abs(expected) < 1e-6):
                    warn(check, f"{element['element_id']}: extreme magnitude {expected:g}; confirm axis scaling and unit prefix")
                compared += 1
            elif role == "x_value":
                source = element["sources"][0]
                raw = cell_value(data, source["dataset_id"], source["column"], int(source["row"]))
                rendered = series_state(panel_state, element["series_id"])
                actual = rendered["observed_x"][element["observed_index"]]
                if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                    if not close(actual, float(raw)):
                        fail(check, f"{element['element_id']}: rendered x {actual} != source {raw}")
                elif not close(actual, float(element["display_position"])):
                    fail(check, f"{element['element_id']}: category position changed from declared source order")
                compared += 1
            elif role == "error_magnitude":
                source = element["sources"][0]
                error = float(cell_value(data, source["dataset_id"], source["column"], int(source["row"])))
                rendered = series_state(panel_state, element["series_id"])
                index = element["observed_index"]
                low = rendered["observed_error"]["low"][index]
                high = rendered["observed_error"]["high"][index]
                center = rendered["observed_values"][index]
                if not close(high - low, 2 * error) or not close((high + low) / 2, center):
                    fail(check, f"{element['element_id']}: rendered error interval [{low}, {high}] inconsistent with source magnitude {error} around {center}")
                if not element.get("definition"):
                    warn(check, f"{element['element_id']}: error-bar definition (SD/SEM/CI/etc.) is not stated")
                compared += 1
            elif role == "heatmap_cell":
                source = element["sources"][0]
                expected = float(cell_value(data, source["dataset_id"], source["column"], int(source["row"])))
                i, j = element["matrix_index"]
                heatmaps = [item for item in panel_state.get("elements", []) if item.get("kind") == "heatmap"]
                actual = heatmaps[0]["observed_values"][i][j]
                if not close(actual, expected):
                    fail(check, f"{element['element_id']}: rendered {actual} != source {expected}")
                compared += 1
            elif role == "boxplot":
                values = [float(cell_value(data, ref["dataset_id"], ref["column"], int(ref["row"]))) for ref in element["sources"]]
                rendered = series_state(panel_state, str(element["series_id"]))
                medians = rendered.get("observed_box", {}).get("median", [])
                if not medians or not all(close(value, float(np.median(values))) for value in medians):
                    fail(check, f"{element['element_id']}: boxplot median does not match source rows")
                compared += 1
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            fail(check, f"{element.get('element_id')}: readback validation failed: {exc}")
    for panel in spec.get("panels", []):
        panel_state = state.get("panels", {}).get(panel["id"], {})
        if panel.get("yscale") == "log":
            for series in panel_state.get("elements", []):
                if any(value <= 0 for value in series.get("observed_values", [])):
                    fail(check, f"Panel {panel['id']}: non-positive values on logarithmic y scale")
    check["details"]["numeric_comparisons"] = compared
    if mapping.get("kind") == "source_bound_chart" and compared == 0:
        fail(check, "No numeric artist-to-source comparisons were possible")


def validate_legend(state: Dict[str, Any], spec: Dict[str, Any], check: Dict[str, Any]) -> None:
    for panel in spec.get("panels", []):
        panel_state = state.get("panels", {}).get(panel["id"], {})
        actual = panel_state.get("legend", [])
        expected = panel_state.get("legend_expected", [])
        if [entry.get("text") for entry in actual] != [entry.get("label") for entry in expected]:
            fail(check, f"Panel {panel['id']}: actual legend labels/order differ from their series: {actual} vs {expected}")
        expected_gids = [f"legend:{panel['id']}:{entry.get('series_id')}" for entry in expected]
        if actual and [entry.get("gid") for entry in actual] != expected_gids:
            fail(check, f"Panel {panel['id']}: legend artist gids are not aligned with series ids")
        for unit_key, label_key in (("x_unit", "xlabel"), ("y_unit", "ylabel")):
            unit = panel_state.get(unit_key)
            if unit and unit not in panel_state.get(label_key, ""):
                fail(check, f"Panel {panel['id']}: declared {unit_key} {unit!r} is absent from {label_key}")
        raw_ticks = panel_state.get("raw_tick_values")
        actual_x = panel_state.get("actual_x_tick_texts")
        if raw_ticks is not None and actual_x is not None and panel.get("type") in {"bar", "line"}:
            normalized = ["".join(str(value).split()) for value in raw_ticks]
            observed = ["".join(str(value).split()) for value in actual_x]
            if normalized != observed:
                fail(check, f"Panel {panel['id']}: rendered category ticks differ from source categories: {observed} vs {normalized}")
        for series in panel.get("series", []):
            source = series.get("label_source")
            if source:
                value = cell_value(spec["source_data"], source["dataset_id"], source["column"], int(source["row"]))
                if str(value) != str(series.get("label", "")):
                    fail(check, f"Panel {panel['id']}: legend label {series.get('label')!r} differs from label_source {value!r}")
    check["details"]["legend_panels_checked"] = len(spec.get("panels", []))


def validate_spatial(mapping: Dict[str, Any], state: Dict[str, Any], check: Dict[str, Any]) -> None:
    warnings = state.get("layout_warnings", [])
    for warning in warnings:
        if warning.get("type") in {"node_outside_canvas", "node_overlap", "text_outside_figure", "text_overlap"}:
            fail(check, f"Layout: {warning}")
        else:
            warn(check, f"Layout: {warning}")
    check["details"]["layout_warning_count"] = len(warnings)
    if mapping.get("kind") == "source_preserving_edit" and state.get("removed_ids"):
        fail(check, f"Source-preserving edit removed original ids: {state['removed_ids']}")


def validate_editable(svg: Path, mapping: Dict[str, Any], check: Dict[str, Any]) -> None:
    if not svg.exists():
        fail(check, f"Editable SVG missing: {svg}")
        return
    root = ET.parse(svg).getroot()
    ids = {element.attrib.get("id") for element in root.iter() if element.attrib.get("id")}
    texts = [element for element in root.iter() if element.tag.rsplit("}", 1)[-1] == "text"]
    if not texts:
        fail(check, "SVG has no live text; converted-to-path text is not editable")
    if not mapping.get("by_element") or not mapping.get("by_source"):
        fail(check, "Bidirectional element/source mapping is missing or empty")
    for element in mapping.get("elements", []):
        gid = element.get("svg_gid")
        if gid and gid not in ids:
            fail(check, f"Mapped SVG gid {gid} is absent")
    check["details"].update({"live_text_elements": len(texts), "svg_ids": len(ids),
                             "element_index": len(mapping.get("by_element", {})), "source_index": len(mapping.get("by_source", {}))})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True, help="ingest data.json or output source_data.json")
    parser.add_argument("--spec", help="chart_spec/figure_spec.json for charts")
    parser.add_argument("--mapping", default="/app/output/mapping.json")
    parser.add_argument("--render-state", default="/app/output/render_state.json")
    parser.add_argument("--export-report", default="/app/work/export_report.json")
    parser.add_argument("--svg", default="/app/output/figure.svg")
    parser.add_argument("--report", default="/app/work/validation_report.json")
    args = parser.parse_args()
    data, mapping, state = load_json(args.data), load_json(args.mapping), load_json(args.render_state)
    spec = load_json(args.spec) if args.spec else {"panels": []}
    if args.spec:
        spec = dict(spec)
        spec["source_data"] = data
    checks = {name: checkpoint() for name in ("scientific_entities", "spatial_relationships", "data_encoding",
                                               "legend_annotation", "editable_source", "export_format")}
    validate_sources(mapping, data, checks["scientific_entities"], checks["data_encoding"])
    if mapping.get("kind") == "source_bound_chart":
        validate_encoding(mapping, state, data, spec, checks["data_encoding"])
        validate_legend(state, spec, checks["legend_annotation"])
    elif mapping.get("kind") == "source_bound_diagram":
        relationships = [element for element in mapping.get("elements", []) if element.get("role") == "relationship"]
        checks["data_encoding"]["details"]["note"] = "No numerical data encoding; source-grounded nodes/relations validated instead"
        checks["legend_annotation"]["details"]["relationship_labels_checked"] = len(relationships)
    else:
        checks["data_encoding"]["details"]["note"] = "Source-preserving SVG edit; original numeric geometry retained except declared operations"
        for change in mapping.get("elements", []):
            if change.get("role") == "edited_element" and not change.get("sources"):
                warn(checks["legend_annotation"], f"Edited element {change.get('element_id')} has no new evidence source")
    validate_spatial(mapping, state, checks["spatial_relationships"])
    validate_editable(Path(args.svg), mapping, checks["editable_source"])
    export_path = Path(args.export_report)
    if not export_path.exists():
        fail(checks["export_format"], f"Export report missing: {export_path}")
    else:
        export = load_json(export_path)
        checks["export_format"]["details"] = export.get("checks", {})
        if export.get("status") != "ok":
            fail(checks["export_format"], f"Export checks failed: {export.get('errors', [])}")
        png = export.get("checks", {}).get("png", {})
        if min(png.get("dpi", [0, 0])) < 299:
            fail(checks["export_format"], "PNG preview is below 300 dpi")
    font_report = mapping.get("font")
    if font_report and font_report.get("uncovered_characters"):
        fail(checks["legend_annotation"], f"Selected font chain lacks glyphs: {font_report['uncovered_characters']}")
    for check in checks.values():
        if check["errors"]:
            check["status"] = "fail"
        elif check["warnings"]:
            check["status"] = "warning"
    overall = "fail" if any(check["errors"] for check in checks.values()) else "pass"
    report = {"schema_version": SCHEMA_VERSION, "status": overall, "checkpoints": checks,
              "summary": {"passed": sum(check["status"] == "pass" for check in checks.values()),
                          "warnings": sum(len(check["warnings"]) for check in checks.values()),
                          "errors": sum(len(check["errors"]) for check in checks.values())}}
    atomic_write_json(args.report, report)
    print(json.dumps({"status": overall, "summary": report["summary"], "report": str(args.report)}, ensure_ascii=False))
    return 0 if overall == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
