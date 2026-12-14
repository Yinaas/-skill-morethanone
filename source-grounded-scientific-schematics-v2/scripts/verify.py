"""Run mechanical checks and at most three deterministic repair/render rounds.

Inputs: extraction, figure_spec, layout, SVG, mapping and export_report.
Outputs: verification_report.json and structured issues with pass/fail.
Dependencies: stdlib checks plus stage6 data-redraw verification; zero model calls.
Degradation: unrepairable tool failures stop immediately; residual issues yield partial at finalize.
"""
from __future__ import annotations

import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from common import (OUTPUT, SKILL_ROOT, WORK, RunLogger, finish, normalize_space,
                    read_json, slug, write_json)
import stage6_verify

GLYPH = {"activation": "arrow", "upstream": "arrow", "sequence": "arrow",
         "phosphorylation": "arrow", "inhibition": "tee", "binding": None}


def issue(code: str, detail: str, repairable: bool = False, figure_id: str | None = None) -> dict:
    return {"code": code, "detail": detail, "severity": "high", "repairable": repairable, "figure_id": figure_id}


def font_sizes(svg: str, root: ET.Element, layout: dict) -> list[float]:
    values = []
    for match in re.finditer(r"(?:font-size\s*:|\bfont\s*:)\s*([0-9.]+)\s*(px|pt|mm)?", svg):
        value, unit = float(match.group(1)), match.group(2) or "px"
        if unit == "pt" or (unit == "px" and root.attrib.get("width", "").endswith("pt")):
            points = value
        elif unit == "mm":
            points = value * 72 / 25.4
        else:
            points = value * layout["width_mm"] / layout["width"] * 72 / 25.4
        values.append(points)
    return values


def distance_to_center(point: list[float], node: dict) -> float:
    return abs(point[0] - node["x"] - node["width"] / 2) + abs(point[1] - node["y"] - node["height"] / 2)


def mechanical_checks() -> list[dict]:
    spec = read_json(WORK / "figure_spec.json")
    layouts = {item["id"]: item for item in read_json(WORK / "layout.json")["figures"]}
    route = read_json(WORK / "route.json")["route"]
    extraction = read_json(WORK / "extraction.json")
    records = extraction.get("records", [])
    expected_entities = {record["id"]: normalize_space(record["name"]) for record in records if record.get("type") == "entity"}
    mappings = {item["element_id"]: item for item in read_json(WORK / "mapping.json")["mappings"]}
    issues = []
    for figure in spec["figures"]:
        layout = layouts[figure["id"]]
        path = OUTPUT / "figures" / f"{slug(spec['case_id'])}_{slug(figure['id'])}.editable.svg"
        if not path.is_file():
            issues.append(issue("missing_svg", str(path), True, figure["id"]))
            continue
        svg = path.read_text(encoding="utf-8")
        root = ET.fromstring(svg)
        texts = [normalize_space("".join(node.itertext())) for node in root.iter() if node.tag.endswith("}text")]
        joined = "\n".join(texts).casefold()
        compact_joined = re.sub(r"\s+", "", joined)
        if route == "A":
            for identifier, name in expected_entities.items():
                if re.sub(r"\s+", "", name.casefold()) not in compact_joined:
                    issues.append(issue("entity_not_rendered", f"{identifier}: {name}", True, figure["id"]))
            expected_compact = {re.sub(r"\s+", "", name.casefold()) for name in expected_entities.values()}
            for element in root.iter():
                if "entity" not in element.attrib.get("class", "").split():
                    continue
                identifier = element.attrib.get("id")
                mapping = mappings.get(identifier)
                if not mapping or mapping.get("figure_id") != figure["id"]:
                    issues.append(issue("rendered_entity_without_mapping", identifier or "missing ID", True, figure["id"]))
                actual_name = re.sub(r"\s+", "", "".join(element.itertext()).casefold())
                if actual_name not in expected_compact:
                    issues.append(issue("rendered_entity_not_in_extraction", f"{identifier}: {actual_name}", True, figure["id"]))
        for edge in layout.get("edges", []):
            elements = [element for element in root.iter() if element.attrib.get("data-relation-id") == edge["relation_id"]]
            if not elements:
                issues.append(issue("relation_not_rendered", edge["relation_id"], True, figure["id"]))
                continue
            element = elements[0]
            marker = element.attrib.get("marker-end", "")
            expected = GLYPH.get(edge["type"])
            if expected == "arrow" and not marker.endswith("#arrow)"):
                issues.append(issue("glyph_polarity", f"{edge['relation_id']} requires arrow, got {marker or 'none'}", True, figure["id"]))
            if expected == "tee" and not marker.endswith("#tee)"):
                issues.append(issue("glyph_polarity", f"{edge['relation_id']} requires T/tee, got {marker or 'none'}", True, figure["id"]))
            if edge["type"] == "binding" and marker:
                issues.append(issue("glyph_polarity", f"{edge['relation_id']} binding must have no marker", True, figure["id"]))
            nodes = {node["entity_id"]: node for node in layout["nodes"]}
            if edge["source"] in nodes and edge["target"] in nodes and len(edge["points"]) >= 2:
                forward = distance_to_center(edge["points"][0], nodes[edge["source"]]) + distance_to_center(edge["points"][-1], nodes[edge["target"]])
                reverse = distance_to_center(edge["points"][0], nodes[edge["target"]]) + distance_to_center(edge["points"][-1], nodes[edge["source"]])
                if forward > reverse:
                    issues.append(issue("reversed_relation_direction", edge["relation_id"], True, figure["id"]))
        if route == "C":
            for edit in layout.get("edits", []):
                target = next((element for element in root.iter() if element.attrib.get("id") == edit["target_id"]), None)
                if target is None:
                    issues.append(issue("edit_target_missing", edit["target_id"], False, figure["id"]))
                    continue
                if edit.get("edit_kind") == "relation":
                    expected_marker = "none" if edit["new_type"] == "binding" else "tee" if edit["new_type"] == "inhibition" else "arrow"
                    actual_marker = target.attrib.get("marker-end", "none").rsplit("#", 1)[-1].rstrip(")")
                    if target.attrib.get("data-relation-type") != edit["new_type"] or actual_marker != expected_marker:
                        issues.append(issue("edited_relation_glyph", edit["target_id"], True, figure["id"]))
                elif edit.get("edit_kind") == "style":
                    for prop, value in edit["style"].items():
                        if target.attrib.get(prop) != str(value) and f"{prop}:{value}" not in target.attrib.get("style", ""):
                            issues.append(issue("edited_style_mismatch", f"{edit['target_id']}:{prop}", True, figure["id"]))
                elif normalize_space("".join(target.itertext())) != normalize_space(edit["text"]):
                    issues.append(issue("edited_text_mismatch", edit["target_id"], True, figure["id"]))
        sizes = font_sizes(svg, root, layout)
        if sizes and min(sizes) + 0.05 < spec["min_font_pt"]:
            issues.append(issue("font_below_minimum", f"minimum={min(sizes):.3f}pt", True, figure["id"]))
        if layout.get("overlap_detected"):
            issues.append(issue("element_overlap", str(layout["overlap_detected"]), True, figure["id"]))
        if layout.get("overflow_detected"):
            issues.append(issue("canvas_overflow", str(layout["overflow_detected"]), True, figure["id"]))
        if figure.get("kind") == "chart":
            expected_legend = [item["label"] for item in figure["chart"]["legend"]]
            observed_legend = [item["label"] for item in layout["legend"]]
            if expected_legend != observed_legend:
                issues.append(issue("legend_not_spec_derived", "legend differs from figure_spec categories", True, figure["id"]))
    for identifier, mapping in mappings.items():
        if not normalize_space(mapping.get("source", {}).get("quote")):
            issues.append(issue("empty_source_quote", identifier))
    export = read_json(WORK / "export_report.json")
    if not export["pass"]:
        for report in export["exports"]:
            if not report["pass"]:
                repairable = any(word in " ".join(report["issues"]) for word in ("overlap", "overflow", "line width"))
                issues.append(issue("export_noncompliant", f"{report['figure']} {report['format']}: {report['issues']}", repairable, report["figure"]))
    contract = read_json(WORK / "input_summary.json").get("output_contract", {})
    result = read_json(OUTPUT / "result.json")
    if list(result)[:1] != ["case_id"] or any(field not in result for field in contract):
        issues.append(issue("result_contract_mismatch", "case_id must be first and every output_contract field must be present"))
    return issues


def run(script: str, logger: RunLogger) -> int:
    result = logger.command([sys.executable, str(SKILL_ROOT / "scripts" / script)], timeout=240)
    return result.returncode


def main() -> int:
    started = time.monotonic()
    logger = RunLogger("verify")
    attempts = []
    final_issues = []
    for attempt in range(1, 4):
        stage6_verify.main()
        final_issues = mechanical_checks()
        redraw = read_json(WORK / "verification.json")
        for field in ("traceability_complete", "legend_consistent", "redraw_pass"):
            if redraw.get(field) is False:
                final_issues.append(issue("traceability_redraw", field, True))
        for figure_id, layout_issues in redraw.get("layout_issues", {}).items():
            for detail in layout_issues:
                final_issues.append(issue("layout_geometry", str(detail), True, figure_id))
        for item in redraw.get("issues", []):
            final_issues.append(issue("traceability_redraw", str(item), True, item.get("figure_id")))
        attempts.append({"attempt": attempt, "issues": final_issues})
        write_json(WORK / "verification_issues.json", {"attempt": attempt, "issues": final_issues})
        if not final_issues:
            break
        if attempt == 3 or not any(item["repairable"] for item in final_issues):
            break
        spec = read_json(WORK / "figure_spec.json")
        spec["layout_attempt"] = attempt
        spec.setdefault("repair_history", []).append({"attempt": attempt, "issues": [item["code"] for item in final_issues]})
        write_json(WORK / "figure_spec.json", spec)
        logger.record("automatic_repair", decision="recompute layout, rerender and re-export", details=spec["repair_history"][-1])
        for script in ("layout.py", "render.py", "export.py"):
            if run(script, logger) not in (0, 2):
                final_issues.append(issue("repair_command_failed", script))
                break
    report = {"pass": not final_issues, "attempts": attempts, "issues": final_issues,
              "max_attempts": 3, "model_calls": 0}
    write_json(WORK / "verification_report.json", report)
    finish("6_verify", logger, started, [WORK / "verification_report.json"],
           {"pass": report["pass"], "rounds": len(attempts), "issues": len(final_issues)})
    logger.record("verification_complete", exit_code=0 if report["pass"] else 2, details=final_issues)
    return 0 if report["pass"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
