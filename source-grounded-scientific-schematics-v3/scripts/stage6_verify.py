"""Stage 6: verify mappings/legends and demonstrate data-driven redraw.

Inputs: SVG, mapping, layout, spec, chart snapshots, export report, source manifest.
Outputs: verification.json, redraw_selfcheck.json, change_log.md.
Dependencies: stdlib; stage3/4 functions are reused for a real in-memory re-render.
Degradation: mapping, legend or redraw mismatches become structured issues; original CSV is never mutated.
"""
from __future__ import annotations

import copy
import csv
import io
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from common import (OUTPUT, WORK, RunLogger, atomic_write_text, command_string, finish,
                    read_json, sha256_file, slug, write_json)
from stage3_layout import chart_layout
from stage4_render import render_layout

from common import resume_skip

STAGE = "6_verify"


def svg_ids(path: Path) -> tuple[set[str], set[str], list[str]]:
    root = ET.parse(path).getroot()
    identifiers, sourced, duplicates = set(), set(), []
    for element in root.iter():
        identifier = element.attrib.get("id")
        if identifier:
            if identifier in identifiers:
                duplicates.append(identifier)
            identifiers.add(identifier)
            if element.attrib.get("data-source"):
                sourced.add(identifier)
    return identifiers, sourced, sorted(duplicates)


def mark_geometry(layout: dict[str, Any]) -> dict[str, Any]:
    fields = ("x", "y", "width", "height", "cx", "cy", "r", "points", "value")
    return {mark["id"]: {key: mark[key] for key in fields if key in mark}
            for mark in layout.get("marks", [])}


def redraw_chart(spec: dict[str, Any], figure: dict[str, Any], original_layout: dict[str, Any],
                 logger: RunLogger) -> dict[str, Any]:
    chart = figure["chart"]
    snapshot = WORK / chart["snapshot"]
    with snapshot.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
        headers = list(rows[0])
    original = rows[0][chart["y"]]
    try:
        changed = float(original) + max(1.0, abs(float(original)) * 0.01)
    except ValueError:
        return {"applicable": False, "pass": False, "reason": "non-numeric y value"}
    redraw_dir = WORK / "redraw"
    redraw_dir.mkdir(parents=True, exist_ok=True)
    rows[0][chart["y"]] = f"{changed:.12g}"
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=headers, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    mutated_snapshot = redraw_dir / chart["snapshot"]
    atomic_write_text(mutated_snapshot, buffer.getvalue())
    # Reload the mutated snapshot; in-memory chart rows are not reused as drawing input.
    with mutated_snapshot.open("r", encoding="utf-8", newline="") as handle:
        reloaded = list(csv.DictReader(handle))
    provenance = read_json(WORK / f"{slug(figure['id'])}_chart_provenance.json")["cells"]
    for snapshot_row, row in enumerate(reloaded, 2):
        row["_source_row"] = next(item["source_row"] for item in provenance
                                  if item.get("snapshot_row") == snapshot_row)
    mutated = copy.deepcopy(figure)
    mutated["chart"]["rows"] = reloaded
    mutated["chart"]["snapshot"] = str(mutated_snapshot.relative_to(WORK))
    mutated_layout = chart_layout(mutated, spec)
    mutated_spec = copy.deepcopy(spec)
    mutated_spec["figures"] = [mutated]
    xml, _ = render_layout(mutated_spec, mutated_layout)
    mutated_svg = redraw_dir / f"{slug(spec['case_id'])}_{slug(figure['id'])}.editable.svg"
    atomic_write_text(mutated_svg, xml)
    original_svg = OUTPUT / "figures" / f"{slug(spec['case_id'])}_{slug(figure['id'])}.editable.svg"
    changed_svg = original_svg.read_bytes() != mutated_svg.read_bytes()
    before_geometry, after_geometry = mark_geometry(original_layout), mark_geometry(mutated_layout)
    changed_marks = sorted(identifier for identifier in before_geometry.keys() & after_geometry.keys()
                           if before_geometry[identifier] != after_geometry[identifier])
    changed_geometry = bool(changed_marks) and before_geometry.keys() == after_geometry.keys()
    legend_same = mutated_layout["categories"] == chart["categories"] and len(mutated_layout["legend"]) == len(chart["legend"])
    result = {"applicable": True, "pass": changed_geometry and legend_same,
              "figure": figure["id"], "column": chart["y"], "original_value": original,
              "synthetic_test_value": f"{changed:.12g}", "svg_changed": changed_svg,
              "changed_mark_ids": changed_marks, "geometry_changed": changed_geometry,
              "reloaded_from_mutated_snapshot": True,
              "legend_categories_before": chart["categories"], "legend_categories_after": mutated_layout["categories"],
              "legend_unchanged": legend_same, "test_svg": str(mutated_svg),
              "test_snapshot": str(mutated_snapshot),
              "note": "Synthetic mutation is a self-check only and never replaces the source-bound figure."}
    logger.record("redraw_selfcheck", decision="mutated snapshot reloaded and geometry re-rendered without model call", details=result)
    return result


def change_log(spec: dict[str, Any], materials: dict[str, Any], redraws: list[dict[str, Any]]) -> str:
    lines = ["# Change and provenance log", "",
             "This file records runtime provenance. It is not a prepared case answer.", "",
             "## Source versions", "",
             "| File | SHA-256 | Extracted pages | Extracted cells | Issues |", "|---|---|---:|---:|---|"]
    for item in materials["files"]:
        lines.append(f"| {item['file']} | `{item['sha256']}` | {len(item['pages'])} | {len(item['cells'])} | {'; '.join(item['issues']) or 'none'} |")
    lines.extend(["", "## Data mapping", ""])
    charts = [item for item in spec["figures"] if item["kind"] == "chart" and item["mode"] != "edit"]
    if charts:
        for figure in charts:
            chart = figure["chart"]
            lines.append(f"- `{figure['id']}`: `{chart['snapshot']}`; x=`{chart['x']}`, y=`{chart['y']}`, series/category=`{chart['category_column']}`.")
            lines.append(f"- Legend order and colors are generated from observed categories: {', '.join(chart['categories'])}.")
            if chart.get("legend_conflict"):
                lines.append(f"- Legend conflict resolved from data: supplied={chart['legend_conflict']['existing_labels']}; generated={chart['legend_conflict']['data_categories']}.")
    else:
        lines.append("- No chart figure requested; no statistical transformation was performed.")
    lines.extend(["", "## Modifications and decisions", "",
                  f"- Export preset: `{spec['preset']}`; requested font: `{spec['font_requested']}`; used font: `{spec['font_family']}`.",
                  "- Layout, rendering, exports, and checks were executed by deterministic scripts without model calls.",
                  "- Relation glyphs follow `references/relation_vocabulary.json`; contains is nested and inhibition uses a T bar."])
    for figure in spec["figures"]:
        for edit in figure.get("edits", []):
            kind = edit.get("edit_kind", "text")
            if kind == "text":
                lines.append(f"- Edit `{edit['target_id']}` text: `{edit.get('old_text', '')}` → `{edit['text']}`; source `{edit['source'].get('quote', '')}`.")
            elif kind == "style":
                lines.append(f"- Edit `{edit['target_id']}` style only: `{edit['style']}`; IDs and coordinates retained; source `{edit['source'].get('quote', '')}`.")
            elif kind == "relation":
                lines.append(f"- Edit `{edit['target_id']}` relation: `{edit.get('old_type', '')}` → `{edit['new_type']}`; geometry retained; source `{edit['source'].get('quote', '')}`.")
    conflicts_path = WORK / "conflicts.json"
    conflicts = read_json(conflicts_path) if conflicts_path.is_file() else []
    for conflict in conflicts:
        lines.append(f"- Conflict: `{', '.join(conflict['relation_ids'])}`; {conflict['resolution']}.")
    for redraw in redraws:
        if redraw.get("applicable"):
            lines.append(f"- Redraw self-check only: `{redraw['figure']}` {redraw['column']} changed from `{redraw['original_value']}` to synthetic `{redraw['synthetic_test_value']}`; formal output was not modified.")
    lines.extend(["", "## Human confirmation points", "",
                  "- Confirm that the selected evidence supports the intended interpretation, especially low-confidence or conflicting relations.",
                  "- Confirm journal-specific dimensions, font policy, color mode, and any required panel lettering before submission.",
                  "- Review layout issues and uncertainties; automatic geometric checks do not replace scientific judgement.", ""])
    return "\n".join(lines)


def main() -> int:
    started = time.monotonic()
    logger = RunLogger(STAGE)
    if resume_skip(STAGE, logger):
        return 0
    logger.record("stage_start", command=command_string())
    spec = read_json(WORK / "figure_spec.json")
    layouts = read_json(WORK / "layout.json")["figures"]
    mapping = read_json(WORK / "mapping.json")
    mapping_ids = {item["element_id"] for item in mapping["mappings"]}
    missing, unsourced, duplicate_ids = [], [], []
    for layout in layouts:
        filename = f"{slug(spec['case_id'])}_{slug(layout['id'])}.editable.svg"
        identifiers, sourced, within_duplicates = svg_ids(OUTPUT / "figures" / filename)
        duplicate_ids.extend(within_duplicates)
        figure_mappings = [item for item in mapping["mappings"] if item.get("figure_id") == layout["id"]]
        figure_mapping_ids = {item["element_id"] for item in figure_mappings}
        missing.extend(sorted(figure_mapping_ids - identifiers))
        unsourced.extend(sorted(sourced - figure_mapping_ids))
    traceability = not missing and not unsourced and not duplicate_ids and all(item["verified"] for item in mapping["mappings"])
    legend_checks = []
    for layout in layouts:
        if layout["kind"] == "chart" and layout["mode"] != "edit":
            legend_checks.append({"figure": layout["id"], "legend_items": len(layout["legend"]),
                                  "data_categories": len(layout["categories"]),
                                  "labels_match": sorted(item["label"] for item in layout["legend"]) == sorted(layout["categories"]),
                                  "pass": len(layout["legend"]) == len(layout["categories"]) and
                                  sorted(item["label"] for item in layout["legend"]) == sorted(layout["categories"])})
    layout_by_id = {layout["id"]: layout for layout in layouts}
    redraws = [redraw_chart(spec, figure, layout_by_id[figure["id"]], logger) for figure in spec["figures"]
               if figure["kind"] == "chart" and figure["mode"] != "edit"]
    export_report = read_json(WORK / "export_report.json")
    verification = {"traceability_complete": traceability, "missing_mapping_ids": missing,
                    "sourced_elements_without_mapping": unsourced, "duplicate_svg_ids": duplicate_ids,
                    "legend_checks": legend_checks,
                    "legend_consistent": all(item["pass"] for item in legend_checks),
                    "legend_applicable": bool(legend_checks),
                    "redraw_pass": all(item["pass"] for item in redraws),
                    "redraw_applicable": bool(redraws),
                    "export_pass": export_report["pass"],
                    "layout_issues": {item["id"]: item["issues"] for item in layouts}}
    write_json(WORK / "verification.json", verification)
    write_json(WORK / "redraw_selfcheck.json", {"checks": redraws, "pass": all(item["pass"] for item in redraws)})
    materials = read_json(WORK / "materials.json")
    atomic_write_text(WORK / "change_log.md", change_log(spec, materials, redraws))
    finish(STAGE, logger, started, [WORK / "verification.json", WORK / "redraw_selfcheck.json", WORK / "change_log.md"],
           {"traceability": traceability, "legend": verification["legend_consistent"],
            "redraw": verification["redraw_pass"], "export": export_report["pass"]})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
