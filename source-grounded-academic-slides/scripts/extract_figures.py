#!/usr/bin/env python3
"""Materialize planned paper figures without inventing visual or numeric content.

Modes:
  original  Crop the source PDF at 200 dpi using a planned point/normalized
            bbox, or a conservative caption/image/drawing-derived region.
  redraw    Plot only literal values from a UTF-8 JSON chart specification,
            validated against paper.json table cells or JSON embedded in it.
  missing   Record an explicitly missing figure; create no image.

A redraw specification has this minimal form (cell coordinates are zero-based
and optional but recommended)::

  {"data_source": {"type": "paper_table", "table_id": "Table 1"},
   "x": [1, 2], "series": [{"name": "observed", "values": [3, 4]}],
   "x_cells": [[0, 0], [1, 0]],
   "chart": {"type": "line", "title": "", "xlabel": "", "ylabel": ""}}

For embedded JSON use ``data_source: {"type": "paper_json",
"json_pointer": "/source_data/example"}``.  Optional ``x_pointer`` and
per-series ``pointer`` values are RFC 6901 pointers relative to that node.
Without cell/pointer locators, exact scalar membership is checked and the weaker
validation is explicitly marked for review.  Unsupported or untraceable redraws
are rejected.  No placeholder, synthetic curve, or OCR-derived value is made.

Examples:
    python extract_figures.py
    python extract_figures.py --paper /app/work/paper.json --plan /app/work/plan.json
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from common import WORK, compact, issue, read_json, sha256_file, write_json, write_text

DPI = 200
NUMBER_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
CAPTION_START_RE = re.compile(r"^(?:Figure|Fig\.?|图|Table|表)\s*[A-Za-z]?\d+", re.IGNORECASE)


def normalized_id(value: Any) -> str:
    text = compact(value).lower().replace("figure", "fig")
    return re.sub(r"[^\w]+", "", text, flags=re.UNICODE).replace("_", "")


def safe_name(value: Any) -> str:
    text = compact(value).replace(".", "_")
    text = re.sub(r"[^\w-]+", "_", text, flags=re.UNICODE).strip("_")
    return text or "figure_unnamed"


def finite_box(value: Any) -> list[float] | None:
    if isinstance(value, dict):
        value = [value.get(k) for k in ("x0", "y0", "x1", "y1")]
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        result = [float(v) for v in value]
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in result) or result[2] <= result[0] or result[3] <= result[1]:
        return None
    return result


def round_box(value: list[float]) -> list[float]:
    return [round(v, 3) for v in value]


def union_box(values: list[list[float]]) -> list[float]:
    return [
        min(v[0] for v in values),
        min(v[1] for v in values),
        max(v[2] for v in values),
        max(v[3] for v in values),
    ]


def area(box: list[float]) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def horizontal_overlap(a: list[float], b: list[float]) -> float:
    width = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    return width / max(1.0, min(a[2] - a[0], b[2] - b[0]))


def vertical_overlap(a: list[float], b: list[float]) -> float:
    height = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    return height / max(1.0, min(a[3] - a[1], b[3] - b[1]))


def box_gap(a: list[float], b: list[float]) -> float:
    dx = max(a[0] - b[2], b[0] - a[2], 0.0)
    dy = max(a[1] - b[3], b[1] - a[3], 0.0)
    return math.hypot(dx, dy)


def dependencies() -> dict[str, Any]:
    return {
        "pymupdf": importlib.util.find_spec("fitz") is not None,
        "matplotlib": importlib.util.find_spec("matplotlib") is not None,
        "render_dpi": DPI,
    }


def plan_entries(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Accept common plan layouts while preserving planned order."""
    entries: list[dict[str, Any]] = []

    def add(value: Any, slide: Any = None, mapping_ref: str | None = None) -> None:
        if isinstance(value, str):
            item: dict[str, Any] = {"ref": value}
        elif isinstance(value, dict):
            item = dict(value)
        else:
            item = {"ref": str(value), "invalid_plan_entry": True}
        if mapping_ref is not None and not any(k in item for k in ("ref", "figure", "figure_id", "id")):
            item["ref"] = mapping_ref
        if slide is not None:
            item["slide"] = slide
        entries.append(item)

    def add_collection(value: Any, slide: Any = None) -> None:
        if isinstance(value, dict):
            for ref in sorted(value):
                add(value[ref], slide, str(ref))
        elif isinstance(value, list):
            for value_item in value:
                add(value_item, slide)
        elif value is not None:
            add(value, slide)

    direct = False
    for key in ("figures", "planned_figures", "figure_plan", "figure_refs"):
        if key in plan:
            add_collection(plan[key])
            direct = True
    if not direct and any(key in plan for key in ("ref", "figure", "figure_id")):
        add(plan)
        direct = True
    for slide_index, slide in enumerate(plan.get("slides", []), 1):
        if not isinstance(slide, dict):
            continue
        slide_id = slide.get("id", slide.get("slide", slide_index))
        for key in ("figures", "planned_figures", "figure_refs"):
            if key in slide:
                add_collection(slide[key], slide_id)
    return entries


def entry_ref(entry: dict[str, Any]) -> str:
    for key in ("ref", "figure", "figure_id", "id", "name"):
        if entry.get(key) not in (None, ""):
            return compact(entry[key])
    return ""


def find_figure(paper: dict[str, Any], ref: str) -> tuple[dict[str, Any] | None, str | None]:
    figures = [item for item in paper.get("figures", []) if isinstance(item, dict)]
    target = normalized_id(ref)
    matches = [item for item in figures if normalized_id(item.get("id")) == target]
    if not matches and re.fullmatch(r"\d+", target):
        matches = [
            item for item in figures
            if re.search(r"\d+", compact(item.get("id"))) and re.search(r"\d+", compact(item.get("id"))).group(0) == target
        ]
    if len(matches) == 1:
        return matches[0], None
    if len(matches) > 1:
        return None, "ambiguous_figure_ref"
    return None, "figure_not_found"


def source_description(paper: dict[str, Any]) -> dict[str, Any]:
    source = paper.get("source", {})
    return {"pdf": source.get("path"), "sha256": source.get("sha256")}


def base_record(index: int, ref: str, mode: str, entry: dict[str, Any], figure: dict[str, Any] | None, paper: dict[str, Any]) -> dict[str, Any]:
    return {
        "index": index,
        "ref": ref,
        "figure_key": figure.get("key") if figure else None,
        "mode": mode,
        "status": "pending",
        "file": None,
        "page": figure.get("caption_page") if figure else None,
        "bbox": None,
        "caption": figure.get("caption") if figure else None,
        "source": source_description(paper),
        "slide": entry.get("slide"),
        "needs_region_review": False,
        "deck_safe": False,
        "uncertainty": [],
    }


def add_issue(record: dict[str, Any], code: str, message: str, **details: Any) -> None:
    record["uncertainty"].append(issue(code, message, **details))


def fail(record: dict[str, Any], code: str, message: str, status: str = "error", **details: Any) -> dict[str, Any]:
    record["status"] = status
    record["deck_safe"] = False
    add_issue(record, code, message, **details)
    return record


def page_number(value: Any, fallback: int | None, page_count: int) -> int | None:
    if value is None:
        return fallback
    if isinstance(value, bool):
        return None
    try:
        result = int(value)
    except (TypeError, ValueError):
        return None
    return result if 1 <= result <= page_count else None


def planned_bbox(entry: dict[str, Any], page_rect: Any, record: dict[str, Any]) -> list[float] | None:
    raw = None
    region: Any = None
    for key in ("bbox", "region", "crop_bbox", "source_bbox"):
        if entry.get(key) is not None:
            region = entry[key]
            raw = region.get("bbox") if isinstance(region, dict) and "bbox" in region else region
            break
    if raw is None:
        return None
    values = finite_box(raw)
    if values is None:
        raise ValueError("Planned bbox must contain finite x0,y0,x1,y1 with positive width and height.")
    normalized = bool(
        (region.get("normalized") if isinstance(region, dict) else False)
        or entry.get("normalized")
    )
    rect = [float(page_rect.x0), float(page_rect.y0), float(page_rect.x1), float(page_rect.y1)]
    if normalized:
        if any(v < 0.0 or v > 1.0 for v in values):
            raise ValueError("Normalized bbox coordinates must all be between 0 and 1.")
        x0, y0, x1, y1 = values
        values = [
            rect[0] + x0 * (rect[2] - rect[0]),
            rect[1] + y0 * (rect[3] - rect[1]),
            rect[0] + x1 * (rect[2] - rect[0]),
            rect[1] + y1 * (rect[3] - rect[1]),
        ]
    clipped = [
        max(rect[0], values[0]), max(rect[1], values[1]),
        min(rect[2], values[2]), min(rect[3], values[3]),
    ]
    if clipped[2] <= clipped[0] or clipped[3] <= clipped[1]:
        raise ValueError("Planned bbox does not intersect the selected PDF page.")
    if round_box(clipped) != round_box(values):
        add_issue(record, "bbox_clipped", "The planned bbox extended beyond the page and was clipped.", requested_bbox=round_box(values))
        record["needs_region_review"] = True
    return round_box(clipped)


def side_gap(candidate: list[float], caption: list[float]) -> tuple[str, float] | None:
    if candidate[3] <= caption[1] + 4:
        return "above", max(0.0, caption[1] - candidate[3])
    if candidate[1] >= caption[3] - 4:
        return "below", max(0.0, candidate[1] - caption[3])
    return None


def visual_cluster(candidates: list[dict[str, Any]], caption: list[float], page_area: float) -> dict[str, Any] | None:
    usable = []
    for candidate in candidates:
        box = candidate["bbox"]
        relation = side_gap(box, caption)
        if relation and relation[1] <= 0.45 * math.sqrt(page_area):
            usable.append({**candidate, "side": relation[0], "gap": relation[1]})
    if not usable:
        return None
    nearest = min(usable, key=lambda item: (item["gap"], item["id"]))
    opposite = [item for item in usable if item["side"] != nearest["side"] and abs(item["gap"] - nearest["gap"]) <= 24]
    if opposite:
        return {"ambiguous": True}
    same_side = [item for item in usable if item["side"] == nearest["side"]]
    selected = [nearest]
    current_box = nearest["bbox"]
    changed = True
    while changed:
        changed = False
        for item in same_side:
            if item in selected:
                continue
            if box_gap(current_box, item["bbox"]) <= 42 and (
                horizontal_overlap(current_box, item["bbox"]) >= 0.05
                or vertical_overlap(current_box, item["bbox"]) >= 0.10
            ):
                selected.append(item)
                current_box = union_box([v["bbox"] for v in selected])
                changed = True
    return {
        "ambiguous": False,
        "bbox": current_box,
        "side": nearest["side"],
        "gap": nearest["gap"],
        "items": sorted(selected, key=lambda item: item["id"]),
    }


def auto_region(paper: dict[str, Any], figure: dict[str, Any], record: dict[str, Any]) -> tuple[int | None, list[float] | None, dict[str, Any]]:
    """Derive a crop only from observed nearby visual blocks; never guess a region."""
    page_num = figure.get("caption_page")
    caption_box = finite_box(figure.get("caption_bbox"))
    page = next((p for p in paper.get("pages", []) if p.get("page") == page_num), None)
    if not page or not caption_box:
        return page_num, None, {"reason": "caption geometry is unavailable"}
    width, height = page.get("width"), page.get("height")
    if not isinstance(width, (int, float)) or not isinstance(height, (int, float)) or width <= 0 or height <= 0:
        return page_num, None, {"reason": "page geometry is unavailable"}
    page_area = float(width) * float(height)
    allowed_images = set(figure.get("evidence", {}).get("image_block_ids", []))
    allowed_drawings = set(figure.get("evidence", {}).get("drawing_block_ids", []))
    images = []
    drawings = []
    for block in page.get("blocks", []):
        box = finite_box(block.get("bbox"))
        if block.get("type") == "image" and box and (not allowed_images or block.get("id") in allowed_images):
            images.append({"id": block.get("id"), "bbox": box})
    for drawing in page.get("drawings", []):
        box = finite_box(drawing.get("bbox"))
        if not box or (allowed_drawings and drawing.get("id") not in allowed_drawings):
            continue
        if area(box) > 0.80 * page_area or box[2] - box[0] < 1 or box[3] - box[1] < 1:
            continue
        drawings.append({"id": drawing.get("id"), "bbox": box})

    image_cluster = visual_cluster(images, caption_box, page_area)
    drawing_cluster = visual_cluster(drawings, caption_box, page_area)
    if (image_cluster and image_cluster.get("ambiguous")) or (drawing_cluster and drawing_cluster.get("ambiguous")):
        return page_num, None, {"reason": "similarly close visual evidence exists on both sides of the caption"}
    choices = [c for c in (image_cluster, drawing_cluster) if c]
    if not choices:
        return page_num, None, {"reason": "no spatially compatible image or drawing cluster was found"}
    if image_cluster and drawing_cluster:
        chosen = image_cluster if image_cluster["gap"] <= drawing_cluster["gap"] + 12 else drawing_cluster
    else:
        chosen = choices[0]
    kind = "bitmap_image" if chosen is image_cluster else "vector_drawing"
    region = chosen["bbox"]
    evidence_ids = [item["id"] for item in chosen["items"]]

    # Vector graphics often have separate text labels; include only text whose
    # center lies within the observed drawing region, never surrounding prose.
    if kind == "vector_drawing":
        expanded = [region[0] - 4, region[1] - 4, region[2] + 4, region[3] + 4]
        for block in page.get("blocks", []):
            if block.get("type") != "text" or CAPTION_START_RE.match(compact(block.get("text"))):
                continue
            text_box = finite_box(block.get("bbox"))
            if not text_box or text_box == caption_box:
                continue
            cx, cy = (text_box[0] + text_box[2]) / 2, (text_box[1] + text_box[3]) / 2
            if expanded[0] <= cx <= expanded[2] and expanded[1] <= cy <= expanded[3]:
                region = union_box([region, text_box])
                evidence_ids.append(block.get("id"))
    region = [region[0] - 2, region[1] - 2, region[2] + 2, region[3] + 2]
    region = [
        max(0.0, region[0]), max(0.0, region[1]),
        min(float(width), region[2]), min(float(height), region[3]),
    ]
    if area(region) > 0.85 * page_area or region[2] - region[0] < 12 or region[3] - region[1] < 12:
        return page_num, None, {"reason": "candidate region is implausibly large or small"}
    confidence = "high" if kind == "bitmap_image" and len(chosen["items"]) == 1 and chosen["gap"] <= 72 else "medium"
    details = {
        "confidence": confidence,
        "region_origin": f"auto_{kind}",
        "evidence_ids": sorted(set(v for v in evidence_ids if v)),
        "caption_relation": chosen["side"],
        "gap_points": round(chosen["gap"], 3),
    }
    return int(page_num), round_box(region), details


def render_png(pdf_document: Any, page_num: int, crop: list[float] | None, path: Path) -> None:
    import fitz  # type: ignore

    page = pdf_document[page_num - 1]
    clip = fitz.Rect(crop) if crop is not None else None
    pixmap = page.get_pixmap(matrix=fitz.Matrix(DPI / 72.0, DPI / 72.0), clip=clip, alpha=False, annots=True)
    if hasattr(pixmap, "set_dpi"):
        pixmap.set_dpi(DPI, DPI)
    path.parent.mkdir(parents=True, exist_ok=True)
    pixmap.save(str(path))


def process_original(
    entry: dict[str, Any], figure: dict[str, Any], paper: dict[str, Any], record: dict[str, Any],
    pdf_document: Any, output_base: Path,
) -> dict[str, Any]:
    if pdf_document is None:
        return fail(record, "pymupdf_unavailable", "Original figure rendering requires PyMuPDF (fitz).", status="unresolved")
    page_num = page_number(
        entry.get("page", entry.get("source_page")), figure.get("caption_page"), len(pdf_document)
    )
    if page_num is None:
        return fail(record, "page_unavailable", "No valid 1-based source page was planned or parsed.", status="unresolved")
    page = pdf_document[page_num - 1]
    crop = planned_bbox(entry, page.rect, record)
    origin = "planned_normalized" if (
        entry.get("normalized") or any(isinstance(entry.get(k), dict) and entry[k].get("normalized") for k in ("bbox", "region", "crop_bbox", "source_bbox"))
    ) else "planned_pdf_points"
    confidence = "planned"
    if crop is None:
        page_num, crop, details = auto_region(paper, figure, record)
        if page_num is None:
            return fail(record, "auto_page_unavailable", "Automatic geometry has no caption page.", status="unresolved")
        page = pdf_document[page_num - 1]
        origin = details.get("region_origin", "auto_unresolved")
        confidence = details.get("confidence", "none")
        record["source"]["auto_geometry"] = details
    record["page"] = page_num
    record["source"]["region_origin"] = origin
    record["source"]["confidence"] = confidence
    if crop is None:
        review_path = output_base.parent / f"{output_base.stem}_review_page_{page_num}.png"
        try:
            render_png(pdf_document, page_num, None, review_path)
        except Exception as exc:
            return fail(record, "review_render_failed", f"No reliable crop and full-page review rendering failed: {type(exc).__name__}: {exc}", status="unresolved")
        record["file"] = str(review_path.resolve())
        record["review_image"] = str(review_path.resolve())
        record["review_only"] = True
        record["bbox"] = None
        add_issue(record, "region_unresolved", "No reliable figure region was found; the file is a full-page review image and must not be used as a deck figure.")
        record["status"] = "unresolved"
        return record

    record["bbox"] = crop
    output_path = output_base.with_suffix(".png")
    try:
        render_png(pdf_document, page_num, crop, output_path)
    except Exception as exc:
        return fail(record, "crop_render_failed", f"PDF crop rendering failed: {type(exc).__name__}: {exc}", status="unresolved")
    record["file"] = str(output_path.resolve())
    record["status"] = "extracted"
    if origin.startswith("auto"):
        record["needs_region_review"] = True
        record["deck_safe"] = False
        add_issue(record, "automatic_region", "Crop geometry was inferred only from parsed caption/image/drawing blocks and requires visual region review.", confidence=confidence)
    else:
        record["deck_safe"] = not record["needs_region_review"]
    return record


def decimal_value(value: Any) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    text = compact(value)
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?", text):
        text = text.replace(",", "")
    if not NUMBER_RE.fullmatch(text):
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def scalar_equal(literal: Any, observed: Any) -> bool:
    left, right = decimal_value(literal), decimal_value(observed)
    if left is not None or right is not None:
        return left is not None and right is not None and left == right
    return isinstance(literal, str) and isinstance(observed, str) and compact(literal) == compact(observed)


def flatten_values(value: Any) -> list[Any]:
    if isinstance(value, dict):
        result = []
        for key in sorted(value):
            result.extend(flatten_values(value[key]))
        return result
    if isinstance(value, list):
        result = []
        for item in value:
            result.extend(flatten_values(item))
        return result
    return [value]


def json_pointer(document: Any, pointer: str) -> Any:
    if pointer == "":
        return document
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        raise ValueError("JSON pointer must be empty or start with '/'.")
    current = document
    for raw_part in pointer[1:].split("/"):
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and re.fullmatch(r"\d+", part) and int(part) < len(current):
            current = current[int(part)]
        else:
            raise ValueError(f"JSON pointer does not resolve: {pointer}")
    return current


def validate_literal_arrays(spec: dict[str, Any]) -> tuple[list[Any], list[dict[str, Any]], dict[str, Any]]:
    x = spec.get("x")
    series = spec.get("series")
    if not isinstance(x, list) or not x:
        raise ValueError("Chart spec requires a non-empty literal x array.")
    if any(isinstance(v, (dict, list, bool)) or v is None or not isinstance(v, (int, float, str)) for v in x):
        raise ValueError("Every x value must be a literal finite number or non-empty string.")
    if any(isinstance(v, float) and not math.isfinite(v) for v in x) or any(isinstance(v, str) and not compact(v) for v in x):
        raise ValueError("x contains a non-finite number or empty string.")
    if not isinstance(series, list) or not series:
        raise ValueError("Chart spec requires at least one literal series.")
    cleaned = []
    for index, item in enumerate(series, 1):
        if not isinstance(item, dict) or not isinstance(item.get("values"), list):
            raise ValueError(f"Series {index} requires a literal values array.")
        values = item["values"]
        if len(values) != len(x) or not values:
            raise ValueError(f"Series {index} length must equal the x length and be nonzero.")
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) for v in values):
            raise ValueError(f"Series {index} values must all be finite numeric literals.")
        cleaned.append({
            "name": compact(item.get("name") or f"Series {index}"),
            "values": values,
            "cells": item.get("cells", item.get("source_cells")),
            "pointer": item.get("pointer", item.get("values_pointer")),
        })
    chart = dict(spec.get("chart", {})) if isinstance(spec.get("chart", {}), dict) else {}
    chart_type = compact(spec.get("type") or chart.get("type") or "line").lower()
    if chart_type not in {"line", "bar", "scatter"}:
        raise ValueError(f"Unsupported chart type: {chart_type}; only line, bar, and scatter are supported.")
    chart["type"] = chart_type
    return x, cleaned, chart


def table_cells(table: dict[str, Any], coordinates: Any, expected_length: int, label: str) -> list[Any]:
    data = table.get("data")
    if not isinstance(coordinates, list) or len(coordinates) != expected_length:
        raise ValueError(f"{label} cell locator must contain exactly {expected_length} [row,column] pairs.")
    result = []
    for coordinate in coordinates:
        if not isinstance(coordinate, list) or len(coordinate) != 2 or any(isinstance(v, bool) or not isinstance(v, int) for v in coordinate):
            raise ValueError(f"{label} contains an invalid zero-based cell coordinate: {coordinate}")
        row, column = coordinate
        if row < 0 or column < 0 or row >= len(data) or not isinstance(data[row], list) or column >= len(data[row]):
            raise ValueError(f"{label} cell coordinate is outside the extracted table: {coordinate}")
        result.append(data[row][column])
    return result


def exact_array(literal: list[Any], observed: Any, label: str) -> None:
    if not isinstance(observed, list) or len(observed) != len(literal):
        raise ValueError(f"{label} locator does not resolve to an array of the required length.")
    for position, (expected, actual) in enumerate(zip(literal, observed)):
        if not scalar_equal(expected, actual):
            raise ValueError(f"{label} literal at index {position} does not exactly match its source value: {expected!r} versus {actual!r}.")


def validate_values_against_source(
    paper: dict[str, Any], spec: dict[str, Any], x: list[Any], series: list[dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    source = spec.get("data_source")
    if not isinstance(source, dict):
        raise ValueError("Chart spec requires a data_source locator object.")
    kind = compact(source.get("type") or source.get("kind")).lower()
    if not kind:
        kind = "paper_table" if source.get("table_id") or source.get("table_key") else "paper_json"
    uncertainties: list[dict[str, Any]] = []
    source_geometry: dict[str, Any] = {"page": None, "bbox": None}

    if kind == "paper_table":
        target = source.get("table_id") or source.get("table_key") or source.get("id")
        if not target:
            raise ValueError("paper_table data_source requires table_id or table_key.")
        matches = [
            table for table in paper.get("tables", [])
            if normalized_id(table.get("id")) == normalized_id(target) or table.get("key") == target
        ]
        if len(matches) != 1:
            raise ValueError(f"Table locator matched {len(matches)} tables; exactly one is required.")
        table = matches[0]
        data = table.get("data")
        if not isinstance(data, list) or not data or not all(isinstance(row, list) for row in data):
            raise ValueError("The located paper table has no extracted cell data; redraw is refused.")
        source_geometry = {"page": table.get("page", table.get("caption_page")), "bbox": table.get("bbox")}
        flattened = [cell for row in data for cell in row]
        x_cells = spec.get("x_cells", source.get("x_cells"))
        if x_cells is not None:
            exact_array(x, table_cells(table, x_cells, len(x), "x"), "x")
        else:
            for value in x:
                if not any(scalar_equal(value, cell) for cell in flattened):
                    raise ValueError(f"x literal {value!r} was not found as an exact scalar in the located table.")
        for index, item in enumerate(series, 1):
            if item.get("cells") is not None:
                observed = table_cells(table, item["cells"], len(item["values"]), f"series {index}")
                exact_array(item["values"], observed, f"series {index}")
            else:
                for value in item["values"]:
                    if not any(scalar_equal(value, cell) for cell in flattened):
                        raise ValueError(f"Series {index} literal {value!r} was not found as an exact scalar in the located table.")
        if x_cells is None or any(item.get("cells") is None for item in series):
            uncertainties.append(issue(
                "redraw_cell_mapping_review",
                "All literals matched exact table scalars, but at least one array lacks explicit cell coordinates; row/column mapping requires review.",
            ))
        validation = {"kind": "paper_table", "table_id": table.get("id"), "table_key": table.get("key"), "method": "cell_locator_and_exact_scalar_membership"}
        return validation, source_geometry, uncertainties

    if kind in {"paper_json", "source_json"}:
        pointer = source.get("json_pointer", source.get("pointer"))
        if not isinstance(pointer, str):
            raise ValueError("paper_json data_source requires a json_pointer within paper.json.")
        node = json_pointer(paper, pointer)
        flattened = flatten_values(node)
        x_pointer = spec.get("x_pointer", source.get("x_pointer"))
        if x_pointer is not None:
            exact_array(x, json_pointer(node, x_pointer), "x")
        else:
            for value in x:
                if not any(scalar_equal(value, observed) for observed in flattened):
                    raise ValueError(f"x literal {value!r} was not found at the located paper JSON node.")
        for index, item in enumerate(series, 1):
            if item.get("pointer") is not None:
                exact_array(item["values"], json_pointer(node, item["pointer"]), f"series {index}")
            else:
                for value in item["values"]:
                    if not any(scalar_equal(value, observed) for observed in flattened):
                        raise ValueError(f"Series {index} literal {value!r} was not found at the located paper JSON node.")
        if x_pointer is None or any(item.get("pointer") is None for item in series):
            uncertainties.append(issue(
                "redraw_json_mapping_review",
                "All literals matched exact values under the paper JSON locator, but at least one array lacks an explicit pointer; mapping requires review.",
            ))
        validation = {"kind": "paper_json", "json_pointer": pointer, "method": "json_pointer_and_exact_scalar_membership"}
        return validation, source_geometry, uncertainties
    raise ValueError(f"Unsupported data_source type: {kind}; only paper_table and paper_json are traceable here.")


REDRAW_SCRIPT = '''#!/usr/bin/env python3
"""Deterministic redraw generated by extract_figures.py; data are in data.json."""
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.environ.setdefault("MPLCONFIGDIR", str(HERE / ".matplotlib"))
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

with (HERE / "data.json").open("r", encoding="utf-8") as handle:
    data = json.load(handle)
chart = data["chart"]
kind = chart["type"]
x, series = data["x"], data["series"]
fig, ax = plt.subplots(figsize=(8.0, 4.5), dpi=200)
if kind == "bar":
    width = 0.8 / len(series)
    positions = list(range(len(x)))
    for index, item in enumerate(series):
        offsets = [p - 0.4 + width * (index + 0.5) for p in positions]
        ax.bar(offsets, item["values"], width=width, label=item["name"])
    ax.set_xticks(positions)
    ax.set_xticklabels([str(value) for value in x])
else:
    for item in series:
        if kind == "line":
            ax.plot(x, item["values"], marker="o", linewidth=1.5, label=item["name"])
        else:
            ax.scatter(x, item["values"], s=30, label=item["name"])
if chart.get("title"):
    ax.set_title(chart["title"])
if chart.get("xlabel"):
    ax.set_xlabel(chart["xlabel"])
if chart.get("ylabel"):
    ax.set_ylabel(chart["ylabel"])
ax.legend()
ax.grid(bool(chart.get("grid", True)), alpha=0.25)
fig.tight_layout()
fig.savefig(HERE / OUTPUT_NAME, dpi=200, metadata={"Software": "extract_figures.py deterministic redraw"})
plt.close(fig)
'''


def chart_spec_from_entry(entry: dict[str, Any], plan_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    value = entry.get("chart_spec", entry.get("chart_spec_path", entry.get("spec_path")))
    if isinstance(value, dict):
        return value, {"path": str(plan_path.resolve()), "embedded_in": plan_path.name}
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Redraw mode requires chart_spec as a UTF-8 JSON path or an object embedded in the UTF-8 plan.")
    path = Path(value).expanduser()
    candidates = [path] if path.is_absolute() else [plan_path.parent / path, WORK / path]
    resolved = next((candidate.resolve() for candidate in candidates if candidate.is_file()), None)
    if resolved is None:
        raise FileNotFoundError(f"Chart spec JSON was not found: {value}")
    spec = read_json(resolved)
    if not isinstance(spec, dict):
        raise ValueError("Chart spec JSON must contain an object.")
    return spec, {"path": str(resolved)}


def process_redraw(
    entry: dict[str, Any], figure: dict[str, Any] | None, paper: dict[str, Any], plan_path: Path,
    record: dict[str, Any], output_base: Path, matplotlib_available: bool,
) -> dict[str, Any]:
    spec, spec_origin = chart_spec_from_entry(entry, plan_path)
    x, series, chart = validate_literal_arrays(spec)
    validation, geometry, source_uncertainty = validate_values_against_source(paper, spec, x, series)
    for item in source_uncertainty:
        record["uncertainty"].append(item)
    if geometry.get("page") is not None:
        record["page"] = geometry["page"]
    record["bbox"] = geometry.get("bbox")
    record["source"] = {
        **source_description(paper),
        "data_source": spec["data_source"],
        "chart_spec": spec_origin,
        "validation": validation,
    }
    directory = output_base.parent / output_base.stem
    png_path = directory / f"{output_base.stem}.png"
    data = {
        "figure_id": figure.get("id") if figure else record["ref"],
        "caption": record["caption"],
        "x": x,
        "series": [{"name": item["name"], "values": item["values"]} for item in series],
        "chart": chart,
        "data_source": spec["data_source"],
        "validation": validation,
    }
    write_json(directory / "chart_spec.json", spec)
    write_json(directory / "data.json", data)
    script = REDRAW_SCRIPT.replace("OUTPUT_NAME", json.dumps(png_path.name, ensure_ascii=False))
    write_text(directory / "redraw.py", script)
    record["artifacts"] = {
        "chart_spec": str((directory / "chart_spec.json").resolve()),
        "data": str((directory / "data.json").resolve()),
        "script": str((directory / "redraw.py").resolve()),
    }
    if not matplotlib_available:
        return fail(record, "matplotlib_unavailable", "Traceable spec/data/script were saved, but PNG redraw requires matplotlib.")
    environment = dict(os.environ)
    environment["PYTHONHASHSEED"] = "0"
    environment["MPLCONFIGDIR"] = str(directory / ".matplotlib")
    completed = subprocess.run(
        [sys.executable, str(directory / "redraw.py")],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=environment, check=False, timeout=120,
    )
    if completed.returncode != 0 or not png_path.is_file():
        detail = completed.stderr.decode("utf-8", errors="replace").strip()
        return fail(record, "redraw_failed", f"Deterministic matplotlib script failed (exit {completed.returncode}): {detail}")
    record["file"] = str(png_path.resolve())
    record["status"] = "redrawn"
    record["deck_safe"] = not source_uncertainty
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--paper", default=str(WORK / "paper.json"), help="paper.json produced by parse_pdf.py.")
    parser.add_argument("--plan", default=str(WORK / "plan.json"), help="UTF-8 JSON figure plan.")
    parser.add_argument("--out-dir", default=str(WORK / "figures"), help="Directory for crops, redraws, and review images.")
    parser.add_argument("--report", default=str(WORK / "figure_report.json"), help="Per-figure extraction report.")
    args = parser.parse_args()
    paper_path, plan_path = Path(args.paper).resolve(), Path(args.plan).resolve()
    paper, plan = read_json(paper_path), read_json(plan_path)
    if not isinstance(paper, dict) or not isinstance(paper.get("source"), dict):
        raise ValueError(f"Invalid paper JSON or missing source record: {paper_path}")
    if not isinstance(plan, dict):
        raise ValueError(f"Invalid plan JSON; expected an object: {plan_path}")
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    entries = plan_entries(plan)
    capabilities = dependencies()
    global_uncertainty: list[dict[str, Any]] = []
    if not capabilities["pymupdf"]:
        global_uncertainty.append(issue("pymupdf_unavailable", "Original PDF rendering is unavailable; affected figures will be reported unresolved."))
    if not capabilities["matplotlib"]:
        global_uncertainty.append(issue("matplotlib_unavailable", "Redraw PNG generation is unavailable; affected figures will be reported as errors."))

    needs_pdf = any(compact(entry.get("mode") or "original").lower() == "original" for entry in entries)
    pdf_document = None
    pdf_document_error: Exception | None = None
    if needs_pdf:
        source = paper["source"]
        pdf_path = Path(source.get("path", "")).expanduser().resolve()
        if not pdf_path.is_file():
            raise FileNotFoundError(f"Source PDF recorded in paper.json is unavailable: {pdf_path}")
        observed_hash = sha256_file(pdf_path)
        if source.get("sha256") and observed_hash != source["sha256"]:
            raise RuntimeError("Source PDF SHA-256 differs from paper.json; extraction stopped to prevent a wrong-source figure.")
        if capabilities["pymupdf"]:
            try:
                import fitz  # type: ignore
                pdf_document = fitz.open(str(pdf_path))
            except Exception as exc:
                pdf_document_error = exc
                global_uncertainty.append(issue("pdf_open_failed", f"PyMuPDF could not open the source PDF: {type(exc).__name__}: {exc}"))

    records: list[dict[str, Any]] = []
    name_counts: dict[str, int] = {}
    try:
        for index, entry in enumerate(entries, 1):
            ref = entry_ref(entry)
            mode = compact(entry.get("mode") or "original").lower()
            figure, match_error = find_figure(paper, ref) if ref else (None, "figure_ref_missing")
            record = base_record(index, ref, mode, entry, figure, paper)
            stem = safe_name(ref or (figure.get("id") if figure else f"figure_{index}"))
            name_counts[stem] = name_counts.get(stem, 0) + 1
            if name_counts[stem] > 1:
                stem = f"{stem}_{name_counts[stem]:02d}"
            output_base = out_dir / stem
            try:
                if match_error:
                    status = "missing" if mode == "missing" or match_error == "figure_not_found" else "error"
                    fail(record, match_error, "The planned reference did not resolve to exactly one parsed paper figure.", status=status)
                elif mode == "missing":
                    record["status"] = "missing"
                    add_issue(record, "planned_missing", "The plan explicitly marks this source figure as missing; no placeholder was created.")
                elif mode == "original":
                    if pdf_document_error is not None:
                        fail(record, "pdf_open_failed", f"Source PDF could not be opened: {pdf_document_error}", status="unresolved")
                    else:
                        process_original(entry, figure, paper, record, pdf_document, output_base)
                elif mode == "redraw":
                    process_redraw(entry, figure, paper, plan_path, record, output_base, capabilities["matplotlib"])
                else:
                    fail(record, "unsupported_mode", f"Unsupported figure mode: {mode}; use original, redraw, or missing.")
            except Exception as exc:
                fail(record, "figure_processing_failed", f"{type(exc).__name__}: {exc}")
            records.append(record)
    finally:
        if pdf_document is not None:
            pdf_document.close()

    summary: dict[str, int] = {}
    for record in records:
        summary[record["status"]] = summary.get(record["status"], 0) + 1
    report = {
        "schema_version": "1.0",
        "paper": str(paper_path),
        "plan": str(plan_path),
        "out_dir": str(out_dir),
        "dependencies": capabilities,
        "figures": records,
        "summary": summary,
        "uncertainty": global_uncertainty,
        "policy": {
            "placeholder_created": False,
            "full_page_review_images_deck_safe": False,
            "redraw_requires_traceable_literals": True,
            "deterministic": True,
        },
    }
    write_json(args.report, report)
    print(json.dumps({
        "status": "ok", "report": str(Path(args.report).resolve()),
        "planned": len(records), "summary": summary,
    }, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"extract_figures.py: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(2)
