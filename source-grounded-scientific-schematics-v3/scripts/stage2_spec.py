"""Stage 2: normalize FigureSpec and bind chart columns to visual channels.

Inputs: figure_spec.draft.json, verified entities/relations, materials, env summary.
Outputs: figure_spec.json, chart CSV snapshots, chart_provenance.json, font fallback records.
Dependencies: stdlib; openpyxl only for XLSX chart input.
Degradation: unavailable fonts and legend conflicts are recorded; invalid bindings stop compilation.
"""
from __future__ import annotations

import csv
import io
import json
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from common import (INPUT, SKILL_ROOT, WORK, RunLogger, atomic_write_text, command_string,
                    finish, normalize_space, read_json, relative_input_path, sha256_file, slug, source_id,
                    stable_digest, write_json)
from stage1_validate import source_index, verify_source

from common import resume_skip

STAGE = "2_spec"
KINDS = {"mechanism", "flow", "structure", "chart"}
CHART_TYPES = {"bar", "line", "scatter"}


def sourced_text(value: Any, index: dict[str, Any], element: str,
                 uncertainties: list[dict[str, Any]]) -> dict[str, Any] | None:
    if value in (None, ""):
        return None
    if isinstance(value, str):
        raise ValueError(f"{element} must be an object with text and source, not a bare string")
    text = normalize_space(value.get("text"))
    source = dict(value.get("source", {}))
    verified, reason = verify_source(source, index)
    if text and verified and text.casefold() not in normalize_space(source.get("quote")).casefold():
        verified = False
        reason = "display/edit text is absent from the cited quote"
    source["id"] = source_id(source)
    if not text or not verified:
        uncertainties.append({"element": element, "reason": reason if text else "empty sourced text", "severity": "high"})
        return None
    return {"text": text, "source": source, "verified": True}


def resolve_data_file(name: str) -> Path:
    path = Path(name)
    if not path.is_absolute():
        path = INPUT / path
    resolved = path.resolve()
    try:
        resolved.relative_to(INPUT.resolve())
    except ValueError as exc:
        raise ValueError("chart data_file must be an original file under /input") from exc
    if not resolved.is_file():
        raise FileNotFoundError(resolved)
    return resolved


def read_table(path: Path, sheet_name: str | None = None) -> tuple[list[str], list[dict[str, str]], list[dict[str, Any]]]:
    suffix = path.suffix.lower()
    if suffix in {".csv", ".tsv"}:
        delimiter = "\t" if suffix == ".tsv" else ","
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, delimiter=delimiter)
            headers = list(reader.fieldnames or [])
            if not headers or any(not header for header in headers) or len(set(headers)) != len(headers):
                raise ValueError("chart table requires nonempty, unique column headers")
            rows = [{**{key: (value or "") for key, value in row.items()}, "_source_row": row_number}
                    for row_number, row in enumerate(reader, 2)]
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            raw_rows = list(csv.reader(handle, delimiter=delimiter))
        cells = []
        for row_index, row in enumerate(raw_rows, 1):
            for column_index, value in enumerate(row, 1):
                number = column_index
                label = ""
                while number:
                    number, remainder = divmod(number - 1, 26)
                    label = chr(65 + remainder) + label
                cells.append({"locator": f"{label}{row_index}", "quote": value})
        return headers, rows, cells
    if suffix == ".xlsx":
        from openpyxl import load_workbook
        workbook = load_workbook(str(path), read_only=True, data_only=True)
        sheet = workbook[sheet_name] if sheet_name else workbook.worksheets[0]
        values = list(sheet.iter_rows(values_only=True))
        headers = [str(value) if value is not None else "" for value in values[0]]
        if not headers or any(not header for header in headers) or len(set(headers)) != len(headers):
            raise ValueError("chart table requires nonempty, unique column headers")
        rows = [{**{headers[index]: "" if value is None else str(value)
                    for index, value in enumerate(row)}, "_source_row": row_number}
                for row_number, row in enumerate(values[1:], 2)]
        cells = [{"locator": f"{sheet.title}!{cell.coordinate}", "quote": str(cell.value)}
                 for row in sheet.iter_rows() for cell in row if cell.value is not None]
        workbook.close()
        return headers, rows, cells
    raise ValueError("chart data_file must be CSV, TSV, or XLSX")


def bind_chart(figure: dict[str, Any], materials: dict[str, Any], logger: RunLogger) -> tuple[dict[str, Any], list[str]]:
    chart = dict(figure.get("chart", {}))
    chart_type = str(chart.get("type", "bar"))
    if chart_type not in CHART_TYPES:
        raise ValueError(f"unsupported chart type: {chart_type}")
    chart["type"] = chart_type
    data_path = resolve_data_file(str(chart.get("data_file", "")))
    headers, rows, cells = read_table(data_path, chart.get("sheet"))
    for channel in ("x", "y"):
        if chart.get(channel) not in headers:
            raise ValueError(f"chart {channel} column is absent from data table")
    series = chart.get("series")
    if series and series not in headers:
        raise ValueError("chart series column is absent from data table")
    filters = chart.get("filters", {})
    for column, accepted in sorted(filters.items()):
        if column not in headers:
            raise ValueError(f"filter column absent: {column}")
        allowed = {str(item) for item in (accepted if isinstance(accepted, list) else [accepted])}
        rows = [row for row in rows if row[column] in allowed]
    if not rows:
        raise ValueError("chart filters removed every data row")
    selected = [chart["x"], chart["y"]] + ([series] if series else [])
    for channel in ("category", "label"):
        if chart.get(channel):
            if chart[channel] not in headers:
                raise ValueError(f"chart {channel} column absent")
            selected.append(chart[channel])
    selected = list(dict.fromkeys(selected))
    snapshot_headers = headers
    snapshot_name = f"{slug(materials['case_id'])}_{slug(figure['id'])}_data_snapshot.csv"
    snapshot_path = WORK / snapshot_name
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=snapshot_headers, lineterminator="\n")
    writer.writeheader()
    writer.writerows([{key: row.get(key, "") for key in snapshot_headers} for row in rows])
    atomic_write_text(snapshot_path, buffer.getvalue())
    relative = relative_input_path(data_path)
    source_record = next(item for item in materials["files"] if item["file"] == relative)
    provenance = []
    for row_index, row in enumerate(rows, 2):
        for column in selected:
            column_index = headers.index(column) + 1
            original_row = int(row["_source_row"])
            number = column_index
            column_label = ""
            while number:
                number, remainder = divmod(number - 1, 26)
                column_label = chr(65 + remainder) + column_label
            expected_locator = f"{column_label}{original_row}"
            cell = next((item for item in cells if item["locator"].split("!")[-1] == expected_locator
                         and item["quote"] == row[column]), None)
            if cell is None:
                raise ValueError(f"cannot trace chart value {column}={row[column]}")
            source = {"file": relative, "page": 1, "locator": cell["locator"], "quote": cell["quote"]}
            source["id"] = source_id(source)
            provenance.append({"row_key": f"row_{stable_digest(row)}", "source_row": original_row,
                               "snapshot_row": row_index, "column": column, "value": row[column], "source": source, "verified": True})
    chart["snapshot"] = snapshot_name
    chart["rows"] = rows
    chart["columns"] = headers
    category_column = series or chart.get("category") or chart["x"]
    categories = sorted({str(row[category_column]) for row in rows})
    palette = read_json(SKILL_ROOT / "references" / "color_legend.json")
    chart["category_column"] = category_column
    chart["categories"] = categories
    existing_legend = chart.get("legend")
    if existing_legend:
        existing_labels = sorted(str(item.get("label", "")) if isinstance(item, dict) else str(item)
                                 for item in existing_legend)
        if existing_labels != sorted(categories):
            chart["legend_conflict"] = {"existing_labels": existing_labels, "data_categories": categories,
                                        "resolution": "data table regenerated the legend"}
            write_json(WORK / f"{slug(figure['id'])}_legend_conflict.json", chart["legend_conflict"])
            logger.record("legend_conflict", decision="discard inconsistent hand-entered legend; regenerate from data",
                          details=chart["legend_conflict"])
    chart["color_map"] = {category: palette["colors"][index % len(palette["colors"])]
                          for index, category in enumerate(categories)}
    chart["legend"] = [{"id": f"legend_{slug(category)}", "label": category,
                        "color": chart["color_map"][category],
                        "source": next(item["source"] for item in provenance
                                       if item["column"] == category_column and item["value"] == category)}
                       for category in categories]
    if len(categories) > len(palette["colors"]):
        logger.record("palette_overflow", decision="stop chart and request a faceted or grouped FigureSpec",
                      details={"categories": len(categories)})
        raise ValueError("more than eight categories: split/facet the chart rather than reusing indistinguishable colors")
    figure["chart"] = chart
    write_json(WORK / f"{slug(figure['id'])}_chart_provenance.json", {"case_id": materials["case_id"],
               "figure_id": figure["id"], "snapshot": snapshot_name, "cells": provenance})
    logger.record("chart_bound", decision="data table drives categories and legend",
                  details={"figure": figure["id"], "rows": len(rows), "categories": categories,
                           "channels": {"x": chart["x"], "y": chart["y"], "series": series}})
    return figure, provenance


def main() -> int:
    started = time.monotonic()
    logger = RunLogger(STAGE)
    if resume_skip(STAGE, logger):
        return 0
    logger.record("stage_start", command=command_string())
    materials = read_json(WORK / "materials.json")
    index = source_index(materials)
    entities = {item["id"]: item for item in read_json(WORK / "entities.json")["entities"] if item["verified"]}
    relations = {item["id"]: item for item in read_json(WORK / "relations.json")["relations"] if item["verified"]}
    draft = read_json(WORK / "figure_spec.draft.json")
    raw_figures = draft.get("figures", [draft.get("figure")] if draft.get("figure") else [])
    if not raw_figures:
        raise ValueError("FigureSpec requires at least one figure")
    presets = read_json(SKILL_ROOT / "references" / "export_presets.json")
    env = read_json(WORK / "env_summary.json")
    uncertainty_path = WORK / "uncertainties.stage1.json"
    uncertainties = read_json(uncertainty_path if uncertainty_path.is_file() else WORK / "uncertainties.json")
    preset_name = str(draft.get("preset", presets["defaults"]["preset"]))
    if preset_name not in presets["presets"]:
        raise ValueError(f"unknown export preset {preset_name}")
    preset = presets["presets"][preset_name]
    requested_font = str(draft.get("font_family", presets["defaults"]["font_family"]))
    available_fonts = env.get("fonts", [])
    font_found = any(requested_font.casefold() in font.casefold() for font in available_fonts)
    font = requested_font
    if not font_found:
        font = next((candidate for candidate in presets["font_fallbacks"]
                     if any(candidate.casefold() in item.casefold() for item in available_fonts)), "sans-serif")
        fallback = {"requested": requested_font, "selected": font, "reason": "requested font not found by fc-list"}
        write_json(WORK / "font_fallback.json", fallback)
        uncertainties.append({"element": "font", "reason": f"{requested_font} unavailable; used {font}", "severity": "medium"})
        logger.record("font_fallback", decision="use preinstalled fallback font", details=fallback)
    figures = []
    all_provenance = []
    for index_figure, raw in enumerate(raw_figures, 1):
        figure = dict(raw)
        figure["id"] = slug(figure.get("id", f"figure{index_figure:02d}"))
        kind = str(figure.get("kind", "mechanism"))
        if kind not in KINDS:
            raise ValueError(f"unsupported figure kind {kind}")
        figure["kind"] = kind
        figure["mode"] = str(figure.get("mode", "generate"))
        if figure["mode"] not in {"generate", "edit"}:
            raise ValueError("figure mode must be generate or edit")
        figure["title"] = sourced_text(figure.get("title"), index, figure["id"] + "_title", uncertainties)
        figure["annotations"] = [item for item in (sourced_text(value, index, figure["id"] + "_annotation", uncertainties)
                                                   for value in figure.get("annotations", [])) if item]
        if figure["mode"] == "edit":
            base_svg = Path(str(figure.get("base_svg", "")))
            if not base_svg.is_absolute():
                base_svg = INPUT / base_svg
            base_svg = base_svg.resolve()
            try:
                base_svg.relative_to(INPUT.resolve())
            except ValueError as exc:
                raise ValueError("base_svg must resolve inside /input") from exc
            if not base_svg.is_file() or base_svg.suffix.lower() != ".svg":
                raise ValueError("edit mode requires an existing base_svg under /input")
            figure["base_svg"] = relative_input_path(base_svg)
            base_root = ET.parse(base_svg).getroot()
            base_elements = {element.attrib["id"]: element for element in base_root.iter() if "id" in element.attrib}
            edits = []
            for edit_index, edit in enumerate(figure.get("edits", []), 1):
                if not edit.get("target_id"):
                    raise ValueError("each edit requires target_id")
                kind_of_edit = edit.get("edit_kind", "text")
                if kind_of_edit != "text":
                    source = dict(edit.get("source", {}))
                    verified, reason = verify_source(source, index)
                    if not verified or edit["target_id"] not in base_elements:
                        uncertainties.append({"element": edit["target_id"], "reason": reason if not verified else "edit target absent", "severity": "high"})
                        continue
                    source["id"] = source_id(source)
                    if kind_of_edit == "style":
                        forbidden = {"x", "y", "x1", "x2", "y1", "y2", "width", "height", "d", "points", "cx", "cy", "r"}
                        if not isinstance(edit.get("style"), dict) or forbidden.intersection(edit["style"]):
                            raise ValueError("style edits must be a nonempty non-geometric property mapping")
                    elif kind_of_edit == "relation":
                        if edit.get("new_type") not in {"activation", "inhibition", "binding", "upstream"}:
                            raise ValueError("relation edit supports activation/inhibition/binding/upstream without rebuilding labels or clusters")
                    else:
                        raise ValueError(f"unsupported edit_kind {kind_of_edit}")
                    edits.append({**edit, "source": source, "verified": True})
                    continue
                sourced = sourced_text(edit, index, f"{figure['id']}_edit_{edit_index}", uncertainties)
                if sourced:
                    edits.append({"target_id": edit["target_id"], "edit_kind": "text", "old_text": edit.get("old_text"), **sourced})
            if not edits:
                raise ValueError("edit mode requires at least one source-grounded text edit")
            figure["edits"] = edits
            base_mapping = []
            for item in figure.get("base_mapping", []):
                mapped = dict(item)
                source = dict(mapped.get("source", {}))
                verified, reason = verify_source(source, index)
                base_element = base_elements.get(str(mapped.get("element_id", "")))
                if base_element is None:
                    verified, reason = False, "base_mapping element_id absent from base SVG"
                elif verified:
                    actual_text = normalize_space("".join(base_element.itertext()))
                    if actual_text and actual_text.casefold() not in normalize_space(source.get("quote")).casefold():
                        verified, reason = False, "existing SVG text is absent from its cited quote"
                source["id"] = source_id(source)
                mapped.update({"source": source, "verified": verified,
                               "confidence": float(mapped.get("confidence", 1.0))})
                if not verified:
                    uncertainties.append({"element": str(mapped.get("element_id", "base_element")),
                                          "reason": reason, "severity": "high"})
                base_mapping.append(mapped)
            figure["base_mapping"] = sorted(base_mapping, key=lambda row: row.get("element_id", ""))
        elif kind == "chart":
            figure["x_label"] = sourced_text(figure.get("x_label"), index, figure["id"] + "_x_label", uncertainties)
            figure["y_label"] = sourced_text(figure.get("y_label"), index, figure["id"] + "_y_label", uncertainties)
            if not figure["x_label"] or not figure["y_label"]:
                raise ValueError("chart requires source-grounded x_label and y_label")
            figure, provenance = bind_chart(figure, materials, logger)
            if figure["chart"].get("legend_conflict"):
                uncertainties.append({"element": figure["id"] + "_legend",
                                      "reason": "input legend disagreed with data categories; regenerated from data",
                                      "severity": "medium"})
            all_provenance.extend(provenance)
        else:
            requested_entities = list(figure.get("entity_ids", sorted(entities)))
            requested_relations = list(figure.get("relation_ids", sorted(relations)))
            figure["entity_ids"] = sorted(set(requested_entities) & set(entities))
            figure["relation_ids"] = sorted(set(requested_relations) & set(relations))
            for missing in sorted(set(requested_entities) - set(entities)):
                uncertainties.append({"element": missing, "reason": "requested entity was not verified; omitted", "severity": "high"})
            for missing in sorted(set(requested_relations) - set(relations)):
                uncertainties.append({"element": missing, "reason": "requested relation was not verified; omitted", "severity": "high"})
            if not figure["entity_ids"]:
                raise ValueError(f"{figure['id']} has no verified entities")
        figures.append(figure)
    figure_ids = [figure["id"] for figure in figures]
    if len(set(figure_ids)) != len(figure_ids):
        raise ValueError("duplicate or slug-colliding figure IDs would overwrite outputs")
    contract = read_json(WORK / "input_summary.json").get("output_contract", {})
    requested_formats = draft.get("formats") or []
    if isinstance(requested_formats, str):
        requested_formats = [requested_formats]
    contract_keys = {str(key).casefold() for key in contract} if isinstance(contract, dict) else set()
    export_formats = ["pdf", "png"]
    for optional in ("tiff", "eps"):
        if optional in {str(item).casefold() for item in requested_formats} or any(optional in key for key in contract_keys):
            export_formats.append(optional)
    color_space = str(draft.get("color_space", "RGB")).upper()
    if color_space not in {"RGB", "GRAYSCALE", "CMYK"}:
        raise ValueError("color_space must be RGB, GRAYSCALE, or CMYK")
    spec = {"case_id": materials["case_id"], "preset": preset_name,
            "width_mm": float(draft.get("width_mm", preset["width_mm"])),
            "height_mm": float(draft.get("height_mm", min(preset["max_height_mm"], preset["width_mm"] * 0.65))),
            "dpi": int(draft.get("dpi", preset["dpi"])),
            "min_line_width_pt": float(preset["min_line_width_pt"]),
            "min_font_pt": float(preset["min_font_pt"]),
            "font_family": font, "font_requested": requested_font,
            "export_formats": export_formats, "color_space": color_space,
            "metadata": {"schema_version": "figure-spec/3.0", "skill_version": "3.0.0",
                         "source_manifest_sha256": sha256_file(WORK / "materials.json"),
                         "extraction_sha256": sha256_file(WORK / "extraction.json"),
                         "validation": {"spec_validation_pass": read_json(WORK / "spec_validation.json")["pass"]}},
            "seed": 1729, "figures": sorted(figures, key=lambda row: row["id"])}
    write_json(WORK / "figure_spec.json", spec)
    write_json(WORK / "uncertainties.json", sorted(uncertainties, key=lambda row: (row["element"], row["reason"])))
    finish(STAGE, logger, started, [WORK / "figure_spec.json"], {"figures": len(figures),
           "chart_cells_traced": len(all_provenance), "font": font})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
