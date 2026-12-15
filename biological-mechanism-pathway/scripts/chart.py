#!/usr/bin/env python3
"""Render deterministic, evidence-bound charts from actual CSV/TSV/XLSX rows.

Python's standard library handles CSV/TSV and SVG. XLSX is supported only when
openpyxl is installed. No statistical tests, p-values, or unofficial benchmarks
are computed. Structural/readback checks do not prove scientific appropriateness.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import textwrap
from typing import Any
import xml.etree.ElementTree as ET

from ontology import schema_validation_errors

VERSION = "3.0.0"
SVG_NS = "http://www.w3.org/2000/svg"
TEXT_SOURCE_SUFFIXES = {".txt", ".text", ".csv", ".tsv", ".tab", ".json", ".md", ".markdown"}
TABULAR_SOURCE_SUFFIXES = {".csv", ".tsv", ".tab", ".xlsx"}
PALETTE = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#F0E442", "#000000"]
MARKERS = ["circle", "square", "triangle", "diamond", "pentagon", "hexagon", "cross", "x"]
MARKER_PATHS = {
    "circle": "M 0 -6 A 6 6 0 1 1 0 6 A 6 6 0 1 1 0 -6 Z",
    "square": "M -6 -6 L 6 -6 L 6 6 L -6 6 Z",
    "triangle": "M 0 -7 L 6.5 5.5 L -6.5 5.5 Z",
    "diamond": "M 0 -7 L 7 0 L 0 7 L -7 0 Z",
    "pentagon": "M 0 -7 L 6.7 -2.2 L 4.1 5.7 L -4.1 5.7 L -6.7 -2.2 Z",
    "hexagon": "M -3.5 -6.1 L 3.5 -6.1 L 7 0 L 3.5 6.1 L -3.5 6.1 L -7 0 Z",
    "cross": "M -2 -7 L 2 -7 L 2 -2 L 7 -2 L 7 2 L 2 2 L 2 7 L -2 7 L -2 2 L -7 2 L -7 -2 L -2 -2 Z",
    "x": "M -5.7 -7 L 0 -2.5 L 5.7 -7 L 7 -5.7 L 2.5 0 L 7 5.7 L 5.7 7 L 0 2.5 L -5.7 7 L -7 5.7 L -2.5 0 L -7 -5.7 Z",
}
TOP_KEYS = {"case_id", "title", "branch", "chart", "evidence_ledger", "sources", "uncertainty", "change_records"}
CHART_KEYS = {"type", "data_file", "sheet", "x_column", "y_column", "group_column", "error_column", "error_type", "error_description", "x_units", "y_units", "x_scale", "x_order", "group_order", "missing_values", "filters", "aggregation", "significance", "encodings", "dimensions"}


class ChartError(ValueError):
    def __init__(self, check: str, message: str):
        super().__init__(message)
        self.check = check


def require(condition: bool, check: str, message: str) -> None:
    if not condition:
        raise ChartError(check, message)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def atomic_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        temporary.write_bytes(data)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def atomic_json(path: Path, value: Any) -> None:
    atomic_bytes(path, (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def fmt(value: float) -> str:
    require(math.isfinite(value), "geometry_finite", f"Nonfinite SVG coordinate: {value}")
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return "0" if text in {"-0", ""} else text


def value_text(value: Any) -> str:
    if isinstance(value, float):
        return format(value, ".12g")
    return str(value)


def local_name(column: str) -> str:
    return column


def resolve_data(input_root: Path, data_file: str) -> Path:
    require(not Path(data_file).is_absolute(), "data_file_relative", "chart.data_file must be relative to --input")
    root = input_root.expanduser().resolve()
    path = (root / data_file).resolve()
    require(path == root or root in path.parents, "data_file_relative", "chart.data_file must not escape --input")
    require(path.is_file(), "data_file_exists", f"Source data file does not exist: {path}")
    return path


def resolve_evidence_file(input_root: Path, source: dict[str, Any], evidence_key: str) -> Path:
    relative = source["locator"].get("file")
    require(isinstance(relative, str) and bool(relative.strip()), "source_file", f"Evidence {evidence_key} source locator.file must be a nonempty relative path")
    require(not Path(relative).is_absolute(), "source_file_relative", f"Evidence {evidence_key} source locator.file must be relative to --input")
    root = input_root.expanduser().resolve()
    path = (root / relative).resolve()
    require(root in path.parents, "source_file_relative", f"Evidence {evidence_key} source locator.file must not escape --input")
    require(path.is_file(), "source_file_exists", f"Evidence {evidence_key} source is not an actual regular file below --input: {path}")
    return path


def evidence_value_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return format(value, ".15g")
    return str(value).strip()


def filter_value_in_statement(statement: str, value: Any) -> bool:
    text = evidence_value_text(value)
    if text:
        if text in statement:
            return True
    elif value is None and any(token in statement.lower() for token in ("null", "none")):
        return True
    elif value is not None and any(token in statement for token in ('""', "''")):
        return True
    if not isinstance(value, str) and value is not None:
        serialized = json.dumps(value, ensure_ascii=False)
        return serialized in statement or serialized.lower() in statement.lower()
    return False


def statement_supports_filter(statement: str, item: dict[str, Any]) -> bool:
    if item["column"] not in statement:
        return False
    operator_patterns = {
        "eq": (r"(?<![A-Za-z0-9_])eq(?![A-Za-z0-9_])", r"\bequal(?:s| to)?\b", r"(?<![!<>=])=(?!=)"),
        "ne": (r"(?<![A-Za-z0-9_])ne(?![A-Za-z0-9_])", r"\bnot equal(?: to)?\b", r"!=", r"≠"),
        "in": (r"(?<!not )(?<!not_)\bin\b", r"∈"),
        "not_in": (r"\bnot_in\b", r"\bnot\s+in\b", r"∉"),
    }
    if not any(re.search(pattern, statement, re.IGNORECASE) for pattern in operator_patterns[item["op"]]):
        return False
    values = [item["value"]] if item["op"] in {"eq", "ne"} else item["values"]
    return all(filter_value_in_statement(statement, value) for value in values)


def read_source(path: Path, sheet: str | None) -> dict[str, Any]:
    suffix = path.suffix.lower()
    if suffix in {".csv", ".tsv", ".tab"}:
        require(sheet is None, "source_sheet", "sheet is only valid for XLSX input")
        delimiter = "\t" if suffix in {".tsv", ".tab"} else ","
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            records = list(csv.reader(handle, delimiter=delimiter))
        require(bool(records), "source_header", "Source data is empty and has no header")
        headers = [str(item).strip() for item in records[0]]
        require(all(headers) and len(set(headers)) == len(headers), "source_header", "CSV/TSV headers must be nonempty and unique")
        rows = []
        # Row numbers are one-based source-record numbers, including the header.
        for row_number, values in enumerate(records[1:], start=2):
            require(len(values) <= len(headers), "source_row_width", f"Source record {row_number} has more cells than the header")
            padded = list(values) + [None] * (len(headers) - len(values))
            rows.append({"row": row_number, "values": dict(zip(headers, padded)), "cells": {header: f"{column_letter(index + 1)}{row_number}" for index, header in enumerate(headers)}})
        return {"headers": headers, "rows": rows, "sheet": None, "kind": "csv" if suffix == ".csv" else "tsv"}
    require(suffix == ".xlsx", "data_file_format", f"Unsupported source format {suffix!r}; use CSV, TSV, or XLSX")
    try:
        import openpyxl  # type: ignore
    except (ImportError, OSError) as exc:
        raise ChartError("xlsx_openpyxl", f"XLSX input requires optional openpyxl; install openpyxl or use CSV/TSV. Import failed: {exc}") from exc
    try:
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        raise ChartError("xlsx_open", f"Cannot open XLSX source {path}: {type(exc).__name__}: {exc}") from exc
    try:
        worksheet = workbook[sheet] if sheet is not None else workbook.active
        require(worksheet is not None, "source_sheet", "XLSX workbook has no active worksheet")
        matrix = list(worksheet.iter_rows(values_only=True))
        require(bool(matrix), "source_header", "XLSX worksheet is empty")
        headers = [str(value).strip() if value is not None else "" for value in matrix[0]]
        require(all(headers) and len(set(headers)) == len(headers), "source_header", f"XLSX sheet {worksheet.title!r} row 1 headers must be nonempty and unique")
        rows = []
        for row_number, values in enumerate(matrix[1:], start=2):
            padded = list(values) + [None] * (len(headers) - len(values))
            rows.append({"row": row_number, "values": dict(zip(headers, padded[:len(headers)])), "cells": {header: f"{column_letter(index + 1)}{row_number}" for index, header in enumerate(headers)}})
        return {"headers": headers, "rows": rows, "sheet": worksheet.title, "kind": "xlsx"}
    except KeyError as exc:
        raise ChartError("source_sheet", f"XLSX worksheet {sheet!r} does not exist; available: {workbook.sheetnames}") from exc
    finally:
        workbook.close()


def column_letter(number: int) -> str:
    result = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        result = chr(65 + remainder) + result
    return result


def evidence_refs(value: Any, owner: str) -> list[str]:
    require(isinstance(value, list) and bool(value) and all(isinstance(item, str) and item for item in value), "evidence_refs", f"{owner}.evidence_refs must be a nonempty string array")
    require(len(set(value)) == len(value), "evidence_refs", f"{owner}.evidence_refs contains duplicates")
    return list(value)


def validate_spec(spec: Any) -> dict[str, Any]:
    require(isinstance(spec, dict), "spec_root", "Specification root must be an object")
    require(set(spec) == TOP_KEYS, "spec_root", f"Top-level keys must exactly equal {sorted(TOP_KEYS)}")
    require(isinstance(spec["case_id"], str) and bool(spec["case_id"].strip()), "case_id", "case_id must be nonempty")
    require(isinstance(spec["title"], str) and bool(spec["title"].strip()), "title", "title must be nonempty")
    require(spec["branch"] == "chart", "branch", "branch must be 'chart'")
    chart = spec["chart"]
    require(isinstance(chart, dict) and set(chart) <= CHART_KEYS, "chart_fields", "chart must be an object with supported fields only")
    required = {"type", "data_file", "x_column", "y_column", "x_units", "y_units", "missing_values", "significance", "encodings"}
    require(required <= set(chart), "chart_fields", f"Missing chart fields: {sorted(required - set(chart))}")
    require(chart["type"] in {"bar", "line", "scatter", "dose_response"}, "chart_type", "Unsupported chart type")
    for key in ("data_file", "x_column", "y_column"):
        require(isinstance(chart[key], str) and bool(chart[key]), "chart_fields", f"chart.{key} must be nonempty")
    for key in ("group_column", "error_column", "sheet"):
        require(chart.get(key) is None or isinstance(chart.get(key), str) and bool(chart.get(key)), "chart_fields", f"chart.{key} must be null or a nonempty string")
    for axis in ("x", "y"):
        units = chart[f"{axis}_units"]
        require(units is None or isinstance(units, str) and bool(units.strip()), "units", f"chart.{axis}_units must be nonempty or null")
        if units is None:
            uncertainties = spec["uncertainty"]
            require(isinstance(uncertainties, list) and any(isinstance(item, dict) and item.get("field") == f"chart.{axis}_units" and isinstance(item.get("statement"), str) and item["statement"].strip() for item in uncertainties), "units_uncertainty", f"Null {axis}_units requires explicit uncertainty for chart.{axis}_units")
    require(isinstance(spec["evidence_ledger"], list) and bool(spec["evidence_ledger"]), "evidence_ledger", "evidence_ledger must be nonempty")
    require(isinstance(spec["sources"], list) and bool(spec["sources"]), "sources", "sources must be nonempty")
    for key in ("uncertainty", "change_records"):
        require(isinstance(spec[key], list), "spec_root", f"{key} must be an array")
    require(isinstance(chart["missing_values"], list) and all(isinstance(item, str) for item in chart["missing_values"]), "missing_values", "missing_values must be a string array")
    require(isinstance(chart["significance"], list) and isinstance(chart["encodings"], list), "chart_fields", "significance and encodings must be arrays")
    if chart.get("error_column"):
        require(chart.get("error_type") in {"SD", "SEM", "CI", "other"}, "error_type", "An actual error_column requires declared error_type SD/SEM/CI/other")
        if chart.get("error_type") == "other":
            require(isinstance(chart.get("error_description"), str) and bool(chart["error_description"].strip()), "error_type", "error_type=other requires error_description")
    else:
        require(chart.get("error_type") is None, "error_type", "error_type without error_column is not permitted")
    default_scale = {"bar": "categorical", "dose_response": "log"}.get(chart["type"], "linear")
    scale = chart.get("x_scale", default_scale)
    valid_scale = scale == "categorical" if chart["type"] == "bar" else scale == "log" if chart["type"] == "dose_response" else scale in {"linear", "log"}
    require(valid_scale, "x_scale", f"x_scale {scale!r} is not supported for {chart['type']}")
    require(scale == "categorical" or chart.get("x_order") is None, "category_order", "x_order is only meaningful for categorical x; numeric line/scatter/dose order is source-derived and numeric")
    chart = dict(chart)
    chart["x_scale"] = scale
    chart.setdefault("group_column", None)
    chart.setdefault("error_column", None)
    chart.setdefault("filters", [])
    chart.setdefault("aggregation", {"method": "none", "evidence_refs": []})
    require(isinstance(chart["aggregation"], dict) and set(chart["aggregation"]) == {"method", "evidence_refs"}, "aggregation", "aggregation requires exactly method and evidence_refs")
    require(chart["aggregation"]["method"] in {"none", "sum"}, "aggregation", "Only explicit none or sum aggregation is supported")
    if chart["aggregation"]["method"] == "sum":
        evidence_refs(chart["aggregation"]["evidence_refs"], "chart.aggregation")
        require(chart["type"] == "bar" and not chart["error_column"], "aggregation", "sum aggregation is supported only for bar charts without error bars")
    expected_encodings = {("x", "x", scale), ("y", "y", "linear")}
    if chart["group_column"]:
        expected_encodings |= {("group", "fill", "categorical"), ("group", "marker", "categorical")}
    if chart["error_column"]:
        expected_encodings.add(("error", "error", "linear"))
    actual_encodings = set()
    for index, encoding in enumerate(chart["encodings"]):
        require(isinstance(encoding, dict) and set(encoding) == {"source", "channel", "scale", "evidence_refs"}, "data_encoding_declared", f"Encoding {index} must have source/channel/scale/evidence_refs")
        key = (encoding["source"], encoding["channel"], encoding["scale"])
        require(key not in actual_encodings, "data_encoding_declared", f"Duplicate encoding declaration: {key}")
        actual_encodings.add(key)
        evidence_refs(encoding["evidence_refs"], f"chart.encodings[{index}]")
    require(actual_encodings == expected_encodings, "data_encoding_declared", f"Declared encodings {sorted(actual_encodings)} must exactly match required data-bearing encodings {sorted(expected_encodings)}")
    for index, significance in enumerate(chart["significance"]):
        require(isinstance(significance, dict) and set(significance) <= {"x", "group", "x2", "group2", "label", "evidence_refs"} and {"x", "x2", "label", "evidence_refs"} <= set(significance), "significance", f"significance[{index}] requires x, x2, label, evidence_refs")
        require(isinstance(significance["label"], str) and bool(significance["label"].strip()), "significance", "Significance label must be nonempty")
        evidence_refs(significance["evidence_refs"], f"chart.significance[{index}]")
    require(isinstance(chart["filters"], list), "filters", "filters must be an array")
    for index, item in enumerate(chart["filters"]):
        require(isinstance(item, dict) and item.get("op") in {"eq", "ne", "in", "not_in"} and isinstance(item.get("column"), str), "filters", f"Invalid filter {index}")
        evidence_refs(item.get("evidence_refs"), f"chart.filters[{index}]")
        if item["op"] in {"eq", "ne"}:
            require("value" in item and "values" not in item, "filters", f"Filter {index} requires value only")
        else:
            require(isinstance(item.get("values"), list) and bool(item["values"]) and "value" not in item, "filters", f"Filter {index} requires nonempty values only")
    dimensions = chart.get("dimensions", {})
    require(isinstance(dimensions, dict) and set(dimensions) <= {"width", "height"}, "dimensions", "dimensions supports width and height only")
    for key in dimensions:
        require(isinstance(dimensions[key], (int, float)) and not isinstance(dimensions[key], bool) and math.isfinite(dimensions[key]) and dimensions[key] > 0, "dimensions", f"dimensions.{key} must be positive and finite")
    return chart


def validate_ledger(spec: dict[str, Any], chart: dict[str, Any], input_root: Path, data_path: Path, table: dict[str, Any]) -> set[str]:
    sources = {}
    for index, source in enumerate(spec["sources"]):
        require(isinstance(source, dict) and isinstance(source.get("source_id"), str) and source["source_id"] and isinstance(source.get("locator"), dict) and bool(source["locator"]), "sources", f"Invalid source {index}")
        require(source["source_id"] not in sources, "sources", f"Duplicate source_id {source['source_id']}")
        sources[source["source_id"]] = source
    ledger = {}
    evidence_paths: dict[str, Path] = {}
    verified_refs = set()
    source_hashes: dict[Path, str] = {}
    source_text: dict[Path, str] = {}
    data_evidence = set()
    required_columns = {chart["x_column"], chart["y_column"]} | ({chart["group_column"]} if chart["group_column"] else set()) | ({chart["error_column"]} if chart["error_column"] else set())
    for index, item in enumerate(spec["evidence_ledger"]):
        require(isinstance(item, dict) and set(item) == {"key", "source", "locator", "statement", "version", "sha256"}, "evidence_ledger", f"Invalid evidence ledger entry {index}")
        require(all(isinstance(item[key], str) and item[key].strip() for key in ("key", "source", "statement", "version")), "evidence_ledger", f"Evidence entry {index} has empty key/source/statement/version")
        require(isinstance(item["sha256"], str) and re.fullmatch(r"[0-9a-fA-F]{64}", item["sha256"]) is not None, "evidence_ledger", f"Evidence {item.get('key')} sha256 must be 64 hexadecimal characters")
        require(item["key"] not in ledger, "evidence_ledger", f"Duplicate evidence key {item['key']}")
        require(item["source"] in sources, "evidence_ledger", f"Evidence {item['key']} source does not resolve")
        require(isinstance(item["locator"], dict) and bool(item["locator"]), "evidence_ledger", f"Evidence {item['key']} locator must be nonempty")
        source = sources[item["source"]]
        source_path = resolve_evidence_file(input_root, source, item["key"])
        if source_path not in source_hashes:
            source_hashes[source_path] = sha256(source_path)
        require(item["sha256"].lower() == source_hashes[source_path], "source_hash", f"Evidence {item['key']} sha256 does not match actual source {source_path}")
        if source_path.suffix.lower() in TEXT_SOURCE_SUFFIXES:
            if source_path not in source_text:
                try:
                    with source_path.open("r", encoding="utf-8", newline="") as handle:
                        source_text[source_path] = handle.read()
                except UnicodeDecodeError as exc:
                    raise ChartError("source_text", f"Evidence {item['key']} text source is not valid UTF-8: {source_path}") from exc
            require(item["statement"] in source_text[source_path], "source_statement", f"Evidence {item['key']} statement must be an exact substring of UTF-8 source text {source_path}")
        ledger[item["key"]] = item
        evidence_paths[item["key"]] = source_path
        verified_refs.add(item["key"])
        if source_path == data_path:
            locator = item["locator"]
            if table["kind"] == "xlsx":
                cells = locator.get("cells")
                valid = locator.get("sheet") == table["sheet"] and isinstance(cells, dict) and required_columns <= set(cells) and all(isinstance(cells[column], str) and re.fullmatch(r"[A-Z]+[1-9][0-9]*(?::[A-Z]+[1-9][0-9]*)?", cells[column]) for column in required_columns)
            else:
                columns = locator.get("columns")
                valid = isinstance(columns, list) and required_columns <= set(columns) and set(columns) <= set(table["headers"])
            require(valid, "data_locator", f"Evidence {item['key']} must locate actual source {'sheet/cell ranges' if table['kind'] == 'xlsx' else 'headers'} for all mapped columns")
            data_evidence.add(item["key"])
    for index, encoding in enumerate(chart["encodings"]):
        refs = encoding["evidence_refs"]
        require(all(ref in ledger for ref in refs), "data_mapping_evidence", f"Encoding {index} has unresolved evidence refs: {[ref for ref in refs if ref not in ledger]}")
        require(any(ref in data_evidence for ref in refs), "data_mapping_evidence", f"Encoding {index} must reference hash-verified source-row evidence with actual headers/cells")
    significance_cache = {(str(data_path), table["sheet"]): table}
    for index, significance in enumerate(chart["significance"]):
        refs = significance["evidence_refs"]
        require(all(ref in ledger for ref in refs), "significance_evidence", f"significance[{index}] has unresolved evidence refs: {[ref for ref in refs if ref not in ledger]}")
        require(any(ref in verified_refs and significance["label"] in ledger[ref]["statement"] for ref in refs), "significance_evidence", f"significance[{index}] label must occur verbatim in at least one referenced hash-verified ledger statement")
        significance_tables = [table]
        used_tables = {(str(data_path), table["sheet"])}
        for ref in refs:
            source_path = evidence_paths[ref]
            if source_path == data_path or source_path.suffix.lower() not in TABULAR_SOURCE_SUFFIXES:
                continue
            source = sources[ledger[ref]["source"]]
            sheet = ledger[ref]["locator"].get("sheet", source["locator"].get("sheet"))
            require(sheet is None or isinstance(sheet, str) and bool(sheet), "significance_evidence", f"significance[{index}] tabular source sheet must be null or nonempty")
            key = (str(source_path), sheet)
            if key not in significance_cache:
                significance_cache[key] = read_source(source_path, sheet)
            if key not in used_tables:
                significance_tables.append(significance_cache[key])
                used_tables.add(key)
        label_tables = [candidate for candidate in significance_tables if "significance_label" in candidate["headers"]]
        missing_values = set(chart["missing_values"])
        label_in_cells = any(
            missing_kind(row["values"]["significance_label"], missing_values) is None and str(row["values"]["significance_label"]) == significance["label"]
            for candidate in label_tables
            for row in candidate["rows"]
        )
        require(not label_tables or label_in_cells, "significance_evidence", f"significance[{index}] label must match an actual nonmissing significance_label source cell")
    for index, item in enumerate(chart["filters"]):
        refs = item["evidence_refs"]
        require(all(ref in ledger for ref in refs), "filter_evidence", f"Filter {index} has unresolved evidence")
        require(any(ref in verified_refs for ref in refs), "filter_evidence", f"Filter {index} must reference at least one hash-verified actual source")
        require(any(statement_supports_filter(ledger[ref]["statement"], item) for ref in refs), "filter_evidence", f"Filter {index} evidence statement must contain its column, operator, and value(s)")
    if chart["aggregation"]["method"] == "sum":
        refs = chart["aggregation"]["evidence_refs"]
        require(all(ref in ledger for ref in refs), "aggregation_evidence", "Aggregation has unresolved evidence")
        require(any(ref in verified_refs for ref in refs), "aggregation_evidence", "Sum aggregation must reference at least one hash-verified actual source")
        require(any("sum" in ledger[ref]["statement"].lower() for ref in refs), "aggregation_evidence", "Sum aggregation evidence statement must contain 'sum' (case-insensitive)")
    return data_evidence


def missing_kind(value: Any, missing_values: set[str]) -> str | None:
    if value is None:
        return "missing"
    if isinstance(value, float) and not math.isfinite(value):
        return "nonfinite"
    text = str(value).strip()
    if text == "" or text in missing_values:
        return "missing"
    if text.lower() in {"nan", "+nan", "-nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"}:
        return "nonfinite"
    return None


def number(value: Any, missing_values: set[str], owner: str) -> tuple[str, float | None]:
    missing = missing_kind(value, missing_values)
    if missing:
        return missing, None
    if isinstance(value, bool):
        raise ChartError("numeric_value", f"{owner} boolean is not numeric data")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ChartError("numeric_value", f"{owner} is not numeric: {value!r}") from exc
    if not math.isfinite(result):
        return "nonfinite", None
    return "ok", result


def category(value: Any, missing_values: set[str], owner: str) -> tuple[str, str | None]:
    missing = missing_kind(value, missing_values)
    if missing:
        return missing, None
    if isinstance(value, bool):
        raise ChartError("category_value", f"{owner} boolean is not a supported category")
    if isinstance(value, float):
        return "ok", format(value, ".15g")
    return "ok", str(value).strip()


def filter_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return format(value, ".15g")
    return str(value).strip()


def unique_order(values: list[str], explicit: Any, owner: str) -> list[str]:
    result = list(dict.fromkeys(values))
    if explicit is None:
        return result
    require(isinstance(explicit, list), "category_order", f"{owner} must be an array")
    converted = [filter_value(item) for item in explicit]
    require(len(set(converted)) == len(converted) and set(converted) == set(result), "category_order", f"{owner} must uniquely contain exactly the used values; expected {result}, got {converted}")
    return converted


def prepare_model(spec: dict[str, Any], chart: dict[str, Any], table: dict[str, Any]) -> dict[str, Any]:
    columns = [chart["x_column"], chart["y_column"]] + ([chart["group_column"]] if chart["group_column"] else []) + ([chart["error_column"]] if chart["error_column"] else [])
    filter_columns = [item["column"] for item in chart["filters"]]
    missing_columns = [column for column in columns + filter_columns if column not in table["headers"]]
    require(not missing_columns, "source_columns", f"Source data lacks actual header(s): {missing_columns}; available: {table['headers']}")
    missing_values = set(chart["missing_values"])
    filtered, rows = [], []
    for source_row in table["rows"]:
        raw = source_row["values"]
        keep = True
        for item in chart["filters"]:
            actual = filter_value(raw[item["column"]])
            if item["op"] in {"eq", "ne"}:
                comparison = actual == filter_value(item["value"])
                keep = comparison if item["op"] == "eq" else not comparison
            else:
                comparison = actual in {filter_value(value) for value in item["values"]}
                keep = comparison if item["op"] == "in" else not comparison
            if not keep:
                break
        if keep:
            filtered.append(source_row)
        else:
            rows.append({**source_row, "filtered": True})
    counts = {column: {"missing": 0, "nonfinite": 0, "rows": []} for column in columns}
    omitted: dict[int, dict[str, Any]] = {}
    omitted_errors: dict[int, str] = {}
    included = []
    for source_row in filtered:
        row_number = source_row["row"]
        raw = source_row["values"]
        statuses: dict[str, str] = {}
        if chart["x_scale"] == "categorical":
            x_status, x = category(raw[chart["x_column"]], missing_values, f"row {row_number} {chart['x_column']}")
        else:
            x_status, x = number(raw[chart["x_column"]], missing_values, f"row {row_number} {chart['x_column']}")
        y_status, y = number(raw[chart["y_column"]], missing_values, f"row {row_number} {chart['y_column']}")
        statuses[chart["x_column"]], statuses[chart["y_column"]] = x_status, y_status
        group = "__all__"
        group_status = "ok"
        if chart["group_column"]:
            group_status, group_value = category(raw[chart["group_column"]], missing_values, f"row {row_number} {chart['group_column']}")
            statuses[chart["group_column"]] = group_status
            if group_value is not None:
                group = group_value
        reasons = []
        for column, status in statuses.items():
            if status != "ok":
                counts[column][status] += 1
                counts[column]["rows"].append(row_number)
                reasons.append(f"{column}:{status}")
        error = None
        if chart["error_column"]:
            error_status, error = number(raw[chart["error_column"]], missing_values, f"row {row_number} {chart['error_column']}")
            if error_status != "ok":
                counts[chart["error_column"]][error_status] += 1
                counts[chart["error_column"]]["rows"].append(row_number)
                omitted_errors[row_number] = error_status
            elif error < 0:
                raise ChartError("error_value", f"row {row_number} error half-width must be nonnegative")
        if reasons:
            omitted[row_number] = {"row": row_number, "reasons": reasons, "cells": source_row["cells"]}
            continue
        if chart["x_scale"] == "log":
            require(x > 0, "log_domain", f"row {row_number} x must be positive for log scale")
        included.append({"row": row_number, "x": x, "y": y, "group": group, "error": error, "cells": source_row["cells"], "raw": raw})
    require(bool(included), "no_included_rows", "No source rows remain after filters and missing/nonfinite x/y/group omission")
    x_order = unique_order([str(row["x"]) for row in included], chart.get("x_order"), "chart.x_order") if chart["x_scale"] == "categorical" else []
    groups = unique_order([row["group"] for row in included], chart.get("group_order"), "chart.group_order") if chart["group_column"] else ["__all__"]
    require(len(groups) <= len(PALETTE), "group_limit", f"At most {len(PALETTE)} discrete groups are supported so fill and redundant marker remain distinct")
    buckets: dict[tuple[Any, str], list[dict[str, Any]]] = {}
    for row in included:
        buckets.setdefault((row["x"], row["group"]), []).append(row)
    method = chart["aggregation"]["method"]
    duplicates = {key: values for key, values in buckets.items() if len(values) > 1}
    if chart["type"] == "bar" and duplicates and method == "none":
        details = [{"x": key[0], "group": key[1], "rows": [row["row"] for row in values]} for key, values in duplicates.items()]
        raise ChartError("bar_duplicates", f"Duplicate bar x/group rows require explicit supported aggregation (sum); none is declared: {details}")
    require(method == "none" or chart["type"] == "bar", "aggregation", "Aggregation is only supported for bar charts")
    marks = []
    if chart["type"] == "bar":
        ordered_x = x_order
        for x in ordered_x:
            for group in groups:
                members = buckets.get((x, group), [])
                if not members:
                    continue
                y = sum(row["y"] for row in members) if method == "sum" else members[0]["y"]
                require(math.isfinite(y), "aggregation_finite", f"Sum for x={x}, group={group} is nonfinite")
                marks.append({"row": members[0]["row"], "source_rows": [row["row"] for row in members], "x": x, "y": y, "group": group, "error": None, "members": members})
    else:
        for row in included:
            marks.append({**row, "source_rows": [row["row"]], "members": [row]})
    numeric_x_values = sorted({float(row["x"]) for row in included}) if chart["x_scale"] != "categorical" else []
    return {"included": included, "marks": marks, "omitted": omitted, "omitted_errors": omitted_errors, "missing_counts": counts, "source_rows_total": len(table["rows"]), "filtered_out_rows": len(table["rows"]) - len(filtered), "x_order": x_order, "numeric_x_values": numeric_x_values, "groups": groups, "aggregation": method}


def nice_step(span: float, target: int = 5) -> float:
    raw = span / max(1, target)
    exponent = math.floor(math.log10(raw)) if raw > 0 else 0
    fraction = raw / (10 ** exponent)
    nice = 1 if fraction <= 1 else 2 if fraction <= 2 else 2.5 if fraction <= 2.5 else 5 if fraction <= 5 else 10
    return nice * 10 ** exponent


def linear_ticks(low: float, high: float, target: int = 5) -> list[float]:
    step = nice_step(high - low, target)
    first = math.ceil(low / step - 1e-10) * step
    values = []
    current = first
    while current <= high + step * 1e-8 and len(values) < 20:
        values.append(0.0 if abs(current) < step * 1e-10 else current)
        current += step
    if len(values) < 2:
        values = [low, high]
    return values


def layout_and_scales(spec: dict[str, Any], chart: dict[str, Any], model: dict[str, Any]) -> dict[str, Any]:
    dimensions = chart.get("dimensions", {})
    width = max(720.0, float(dimensions.get("width", 1000)))
    left, legend_width, right = 90.0, 280.0, 30.0
    plot_width = width - left - legend_width - right
    title_width = max(20, int((width - left - 30) / 13))
    title_lines = textwrap.wrap(spec["title"], width=title_width, break_long_words=True, break_on_hyphens=False) or [""]
    top = 90.0 + 26.0 * (len(title_lines) - 1) + 30.0 * len(chart["significance"])
    bottom = 110.0
    x_lines: dict[str, list[str]] = {}
    if chart["x_scale"] == "categorical":
        band = plot_width / len(model["x_order"])
        wrap_width = max(8, min(20, int(band / 8)))
        for category_name in model["x_order"]:
            x_lines[category_name] = textwrap.wrap(category_name, width=wrap_width, break_long_words=True, break_on_hyphens=False)[:3] or [""]
    extra = max([16 * (len(lines) - 1) for lines in x_lines.values()] or [0])
    height = max(float(dimensions.get("height", 620)), top + 300 + bottom + extra, 480.0)
    plot_bottom = height - bottom - extra
    plot_height = plot_bottom - top
    values = [mark["y"] for mark in model["marks"]]
    for row in model["included"]:
        if row["error"] is not None:
            values.extend([row["y"] - row["error"], row["y"] + row["error"]])
    if chart["type"] == "bar":
        values.append(0.0)
    y_min, y_max = min(values), max(values)
    span = y_max - y_min
    if span == 0:
        delta = max(abs(y_min) * 0.05, 1.0)
        y_min, y_max = y_min - delta, y_max + delta
    else:
        padding = span * 0.05
        y_min = y_min if chart["type"] == "bar" and y_min == 0 else y_min - padding
        y_max = y_max if chart["type"] == "bar" and y_max == 0 else y_max + padding
    if y_min == y_max:
        y_max = y_min + 1
    x_min = x_max = None
    if chart["x_scale"] != "categorical":
        x_min, x_max = min(model["numeric_x_values"]), max(model["numeric_x_values"])
        if chart["x_scale"] == "log":
            if x_min == x_max:
                x_min, x_max = x_min / 1.2, x_max * 1.2
            else:
                padding = (math.log(x_max) - math.log(x_min)) * 0.05
                x_min, x_max = math.exp(math.log(x_min) - padding), math.exp(math.log(x_max) + padding)
        else:
            if x_min == x_max:
                delta = max(abs(x_min) * 0.05, 1.0)
                x_min, x_max = x_min - delta, x_max + delta
            else:
                padding = (x_max - x_min) * 0.05
                x_min, x_max = x_min - padding, x_max + padding
    x_ticks = linear_ticks(x_min, x_max) if chart["x_scale"] == "linear" else []
    if chart["x_scale"] == "log":
        first, last = math.floor(math.log10(x_min)), math.ceil(math.log10(x_max))
        x_ticks = [10.0 ** exponent for exponent in range(first, last + 1) if x_min <= 10.0 ** exponent <= x_max]
        if len(x_ticks) < 2:
            x_ticks = [x_min, x_max]
    if chart["x_scale"] == "categorical":
        x_ticks = model["x_order"]
    y_ticks = linear_ticks(y_min, y_max, 6)
    return {"width": width, "height": height, "left": left, "right": width - legend_width - right, "plot_width": plot_width, "top": top, "bottom": plot_bottom, "plot_height": plot_height, "legend_x": width - legend_width + 10, "legend_width": legend_width, "x_min": x_min, "x_max": x_max, "y_min": y_min, "y_max": y_max, "x_ticks": x_ticks, "y_ticks": y_ticks, "x_lines": x_lines, "title_lines": title_lines, "label_extra": extra}


def sx(value: Any, chart: dict[str, Any], model: dict[str, Any], layout: dict[str, Any], group: str | None = None, bar: bool = False) -> float:
    if chart["x_scale"] == "categorical":
        band = layout["plot_width"] / len(model["x_order"])
        index = model["x_order"].index(str(value))
        if bar:
            group_index = model["groups"].index(group or "__all__")
            return layout["left"] + index * band + (group_index + 0.5) * band / len(model["groups"])
        return layout["left"] + (index + 0.5) * band
    transform = math.log if chart["x_scale"] == "log" else lambda item: item
    return layout["left"] + (transform(float(value)) - transform(layout["x_min"])) / (transform(layout["x_max"]) - transform(layout["x_min"])) * layout["plot_width"]


def sy(value: float, layout: dict[str, Any]) -> float:
    return layout["top"] + (layout["y_max"] - value) / (layout["y_max"] - layout["y_min"]) * layout["plot_height"]


def endpoint(mark: dict[str, Any], x: Any, group: Any) -> bool:
    expected_x = str(x) if isinstance(mark["x"], str) else float(x)
    expected_group = mark["group"] if group is not None else mark["group"]
    return mark["x"] == expected_x and mark["group"] == str(expected_group)


def resolve_significance(chart: dict[str, Any], model: dict[str, Any]) -> list[dict[str, Any]]:
    resolved = []
    for index, item in enumerate(chart["significance"]):
        endpoints = []
        for suffix in ("", "2"):
            x = item["x" + suffix]
            group = item.get("group" + suffix)
            matches = []
            for mark in model["marks"]:
                try:
                    x_match = mark["x"] == (str(x) if isinstance(mark["x"], str) else float(x))
                except (TypeError, ValueError) as exc:
                    raise ChartError("significance_endpoint", f"significance[{index}] endpoint x={x!r} is invalid") from exc
                group_match = group is None or mark["group"] == filter_value(group)
                if x_match and group_match:
                    matches.append(mark)
            require(len(matches) == 1, "significance_endpoint", f"significance[{index}] endpoint {x!r}/{group!r} must identify exactly one included data mark; matched {len(matches)}. Specify group to disambiguate.")
            endpoints.append(matches[0])
        resolved.append({"index": index, "spec": item, "first": endpoints[0], "second": endpoints[1]})
    return resolved


def node(parent: ET.Element, tag: str, attributes: dict[str, Any] | None = None, text: str | None = None) -> ET.Element:
    element = ET.SubElement(parent, f"{{{SVG_NS}}}{tag}")
    for key, value in (attributes or {}).items():
        if value is not None:
            element.set(key, str(value))
    if text is not None:
        element.text = text
    return element


def text_node(parent: ET.Element, x: float, y: float, text: str, css: str = "label", anchor: str = "start", extra: dict[str, Any] | None = None) -> ET.Element:
    return node(parent, "text", {"x": fmt(x), "y": fmt(y), "class": css, "text-anchor": anchor, **(extra or {})}, text)


def add_marker(parent: ET.Element, cx: float, cy: float, group_index: int, css: str = "group-marker", size_scale: float = 1.0) -> ET.Element:
    marker = MARKERS[group_index]
    transform = f"translate({fmt(cx)} {fmt(cy)})" + (f" scale({fmt(size_scale)})" if size_scale != 1 else "")
    return node(parent, "path", {"class": css, "d": MARKER_PATHS[marker], "transform": transform, "fill": PALETTE[group_index], "stroke": "#000000", "stroke-width": "0.8", "data-marker": marker})


def render_svg(spec: dict[str, Any], chart: dict[str, Any], table: dict[str, Any], model: dict[str, Any], data_path: Path) -> tuple[bytes, dict[str, Any]]:
    layout = layout_and_scales(spec, chart, model)
    significance = resolve_significance(chart, model)
    ET.register_namespace("", SVG_NS)
    root = ET.Element(f"{{{SVG_NS}}}svg", {"width": fmt(layout["width"]), "height": fmt(layout["height"]), "viewBox": f"0 0 {fmt(layout['width'])} {fmt(layout['height'])}", "role": "img", "aria-labelledby": "chart:title chart:description", "data-case-id": spec["case_id"], "data-source-sha256": sha256(data_path), "data-chart-type": chart["type"], "data-encodings": json.dumps(chart["encodings"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))})
    metadata = node(root, "metadata", {"id": "chart:metadata"}, json.dumps(spec, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    metadata.tail = None
    text_node(root, 0, 0, "", extra={"id": "chart:description", "display": "none"})
    # Keep all visible labels in editable SVG text; no raster or outlined fonts.
    style = node(root, "style", {"id": "chart:style"}, "text{font-family:Arial,Liberation Sans,DejaVu Sans,sans-serif;fill:#000}.title{font-size:24px;font-weight:bold}.label{font-size:13px}.tick{font-size:12px}.axis-title{font-size:15px;font-weight:bold}.small{font-size:11px}.axis{stroke:#000;stroke-width:1.2}.grid{stroke:#ddd;stroke-width:.7}.error-line{stroke:#000;stroke-width:1.2}.sig-line{stroke:#000;stroke-width:1}.data-mark,.error-bar{vector-effect:non-scaling-stroke}")
    node(root, "rect", {"id": "chart:canvas-background", "x": "0", "y": "0", "width": fmt(layout["width"]), "height": fmt(layout["height"]), "fill": "#FFFFFF"})
    layers = {name: node(root, "g", {"id": f"layer:{name}"}) for name in ("axes", "data", "errors", "significance", "legend", "annotations")}
    axes = layers["axes"]
    node(axes, "rect", {"id": "chart:plot-background", "x": fmt(layout["left"]), "y": fmt(layout["top"]), "width": fmt(layout["plot_width"]), "height": fmt(layout["plot_height"]), "fill": "#FFFFFF", "stroke": "none"})
    for index, tick in enumerate(layout["y_ticks"]):
        y = sy(tick, layout)
        node(axes, "line", {"id": f"chart:y-grid:{index}", "class": "grid", "x1": fmt(layout["left"]), "x2": fmt(layout["right"]), "y1": fmt(y), "y2": fmt(y), "data-value": value_text(tick)})
        node(axes, "line", {"class": "axis", "x1": fmt(layout["left"] - 5), "x2": fmt(layout["left"]), "y1": fmt(y), "y2": fmt(y)})
        text_node(axes, layout["left"] - 9, y + 4, format(tick, ".6g"), "tick", "end", {"class": "tick y-tick", "data-value": value_text(tick)})
    node(axes, "line", {"id": "chart:x-axis", "class": "axis", "x1": fmt(layout["left"]), "x2": fmt(layout["right"]), "y1": fmt(layout["bottom"]), "y2": fmt(layout["bottom"])})
    node(axes, "line", {"id": "chart:y-axis", "class": "axis", "x1": fmt(layout["left"]), "x2": fmt(layout["left"]), "y1": fmt(layout["top"]), "y2": fmt(layout["bottom"])})
    if chart["type"] == "bar":
        baseline = sy(0, layout)
        node(axes, "line", {"id": "chart:zero-baseline", "class": "axis", "x1": fmt(layout["left"]), "x2": fmt(layout["right"]), "y1": fmt(baseline), "y2": fmt(baseline), "data-value": "0"})
    for index, tick in enumerate(layout["x_ticks"]):
        x = sx(tick, chart, model, layout)
        node(axes, "line", {"class": "axis", "x1": fmt(x), "x2": fmt(x), "y1": fmt(layout["bottom"]), "y2": fmt(layout["bottom"] + 5)})
        if chart["x_scale"] == "categorical":
            lines = layout["x_lines"][str(tick)]
            label = text_node(axes, x, layout["bottom"] + 22, "", "tick", "middle", {"class": "tick x-tick", "data-value": str(tick)})
            for line_index, line in enumerate(lines):
                node(label, "tspan", {"x": fmt(x), "dy": "0" if line_index == 0 else "16"}, line)
        else:
            text_node(axes, x, layout["bottom"] + 22, format(float(tick), ".6g"), "tick", "middle", {"class": "tick x-tick", "data-value": value_text(tick)})
    x_units = chart["x_units"] if chart["x_units"] is not None else "units unspecified (see uncertainty)"
    y_units = chart["y_units"] if chart["y_units"] is not None else "units unspecified (see uncertainty)"
    text_node(axes, (layout["left"] + layout["right"]) / 2, layout["height"] - 28, f"{chart['x_column']} ({x_units})", "axis-title", "middle", {"id": "chart:x-axis-title"})
    y_title = text_node(axes, 22, (layout["top"] + layout["bottom"]) / 2, f"{chart['y_column']} ({y_units})", "axis-title", "middle", {"id": "chart:y-axis-title", "transform": f"rotate(-90 22 {fmt((layout['top'] + layout['bottom']) / 2)})"})
    y_title.set("data-units", y_units)
    mark_geometry = {}
    for mark in model["marks"]:
        is_bar = chart["type"] == "bar"
        cx = sx(mark["x"], chart, model, layout, mark["group"], is_bar)
        cy = sy(mark["y"], layout)
        group_index = model["groups"].index(mark["group"])
        kind = "bar" if is_bar else "point"
        cell_x = json.dumps([member["cells"][chart["x_column"]] for member in mark["members"]], separators=(",", ":")) if model["aggregation"] == "sum" else mark["members"][0]["cells"][chart["x_column"]]
        cell_y = json.dumps([member["cells"][chart["y_column"]] for member in mark["members"]], separators=(",", ":")) if model["aggregation"] == "sum" else mark["members"][0]["cells"][chart["y_column"]]
        attributes = {"id": f"chart:{kind}:{mark['row']}", "class": "data-mark", "data-kind": kind, "data-row": str(mark["row"]), "data-source-rows": json.dumps(mark["source_rows"], separators=(",", ":")), "data-x": value_text(mark["x"]), "data-y": value_text(mark["y"]), "data-group": mark["group"], "data-cx": fmt(cx), "data-cy": fmt(cy), "data-fill": PALETTE[group_index], "data-marker": MARKERS[group_index], "data-cell-x": cell_x, "data-cell-y": cell_y, "data-encodings": json.dumps(chart["encodings"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))}
        if table["sheet"]:
            attributes["data-sheet"] = table["sheet"]
        group_node = node(layers["data"], "g", attributes)
        title = node(group_node, "title", text=f"row {mark['row']}; x={value_text(mark['x'])}; y={value_text(mark['y'])}; group={mark['group']}")
        title.set("class", "mark-title")
        if is_bar:
            baseline = sy(0, layout)
            band = layout["plot_width"] / len(model["x_order"])
            bar_width = 0.72 * band / len(model["groups"])
            x = cx - bar_width / 2
            y = min(cy, baseline)
            height = abs(baseline - cy)
            node(group_node, "rect", {"class": "bar-shape", "x": fmt(x), "y": fmt(y), "width": fmt(bar_width), "height": fmt(height), "fill": PALETTE[group_index], "stroke": "#000000", "stroke-width": "1", "data-value": value_text(mark["y"])})
            group_node.set("data-rect-x", fmt(x))
            group_node.set("data-rect-y", fmt(y))
            group_node.set("data-width", fmt(bar_width))
            group_node.set("data-height", fmt(height))
            group_node.set("data-baseline", fmt(baseline))
            add_marker(group_node, cx, cy, group_index, size_scale=0.65)
        else:
            add_marker(group_node, cx, cy, group_index)
        mark_geometry[mark["row"]] = {"cx": cx, "cy": cy, "mark": mark}
    if chart["type"] in {"line", "dose_response"}:
        for group_index, group_name in enumerate(model["groups"]):
            members = [row for row in model["included"] if row["group"] == group_name]
            members.sort(key=lambda row: (float(row["x"]), row["row"]))
            for segment_index, (first, second) in enumerate(zip(members, members[1:])):
                first_cx, second_cx = sx(first["x"], chart, model, layout), sx(second["x"], chart, model, layout)
                node(layers["data"], "line", {"id": f"chart:segment:{first['row']}:{second['row']}", "class": "data-segment", "data-from-row": str(first["row"]), "data-to-row": str(second["row"]), "data-group": group_name, "x1": fmt(first_cx), "y1": fmt(sy(first["y"], layout)), "x2": fmt(second_cx), "y2": fmt(sy(second["y"], layout)), "stroke": PALETTE[group_index], "stroke-width": "2", "fill": "none"})
    for row in model["included"]:
        if row["error"] is None:
            continue
        cx = sx(row["x"], chart, model, layout, row["group"], chart["type"] == "bar")
        low, high = row["y"] - row["error"], row["y"] + row["error"]
        y1, y2 = sy(high, layout), sy(low, layout)
        cap = 5.0
        error_node = node(layers["errors"], "g", {"id": f"chart:error:{row['row']}", "class": "error-bar", "data-row": str(row["row"]), "data-x": value_text(row["x"]), "data-y": value_text(row["y"]), "data-error": value_text(row["error"]), "data-error-type": chart["error_type"], "data-y-low": value_text(low), "data-y-high": value_text(high), "data-cx": fmt(cx), "data-y1": fmt(y1), "data-y2": fmt(y2), "data-cell-error": row["cells"][chart["error_column"]]})
        node(error_node, "line", {"class": "error-line error-main", "x1": fmt(cx), "x2": fmt(cx), "y1": fmt(y1), "y2": fmt(y2)})
        node(error_node, "line", {"class": "error-line error-cap-high", "x1": fmt(cx - cap), "x2": fmt(cx + cap), "y1": fmt(y1), "y2": fmt(y1)})
        node(error_node, "line", {"class": "error-line error-cap-low", "x1": fmt(cx - cap), "x2": fmt(cx + cap), "y1": fmt(y2), "y2": fmt(y2)})
    for item in significance:
        index = item["index"]
        first, second = item["first"], item["second"]
        x1 = sx(first["x"], chart, model, layout, first["group"], chart["type"] == "bar")
        x2 = sx(second["x"], chart, model, layout, second["group"], chart["type"] == "bar")
        y = layout["top"] - 20 - (len(significance) - 1 - index) * 30
        spec_item = item["spec"]
        sig_node = node(layers["significance"], "g", {"id": f"chart:significance:{index}", "class": "significance-bracket", "data-label": spec_item["label"], "data-evidence-refs": json.dumps(spec_item["evidence_refs"], separators=(",", ":")), "data-x": value_text(first["x"]), "data-x2": value_text(second["x"]), "data-group": first["group"], "data-group2": second["group"], "data-endpoint-rows": json.dumps([first["row"], second["row"]], separators=(",", ":")), "data-x1": fmt(x1), "data-x2-position": fmt(x2), "data-y": fmt(y)})
        node(sig_node, "path", {"class": "sig-line", "d": f"M {fmt(x1)} {fmt(y + 7)} L {fmt(x1)} {fmt(y)} L {fmt(x2)} {fmt(y)} L {fmt(x2)} {fmt(y + 7)}", "fill": "none"})
        text_node(sig_node, (x1 + x2) / 2, y - 4, spec_item["label"], "small significance-label", "middle")
    legend = layers["legend"]
    legend_y = layout["top"]
    text_node(legend, layout["legend_x"], legend_y, "Legend", "axis-title", extra={"id": "legend:title"})
    legend_y += 25
    used_groups = model["groups"] if chart["group_column"] else []
    for group_index, group_name in enumerate(used_groups):
        group_node = node(legend, "g", {"id": f"legend:group:{group_index}", "class": "legend-group", "data-group": group_name, "data-fill": PALETTE[group_index], "data-marker": MARKERS[group_index]})
        add_marker(group_node, layout["legend_x"] + 8, legend_y - 4, group_index, size_scale=0.75)
        lines = textwrap.wrap(group_name, width=28, break_long_words=True)[:3] or [""]
        label = text_node(group_node, layout["legend_x"] + 25, legend_y, "", "label legend-group-label")
        for line_index, line in enumerate(lines):
            node(label, "tspan", {"x": fmt(layout["legend_x"] + 25), "dy": "0" if line_index == 0 else "15"}, line)
        legend_y += max(27, 16 * len(lines) + 10)
    if model["included"] and any(row["error"] is not None for row in model["included"]):
        error_legend = node(legend, "g", {"id": "legend:error", "class": "legend-error", "data-error-type": chart["error_type"], "data-column": chart["error_column"]})
        node(error_legend, "line", {"class": "error-line", "x1": fmt(layout["legend_x"] + 3), "x2": fmt(layout["legend_x"] + 3), "y1": fmt(legend_y - 12), "y2": fmt(legend_y + 4)})
        description = chart.get("error_description") or f"{chart['error_type']} half-width"
        text_node(error_legend, layout["legend_x"] + 16, legend_y, f"Error: {description}", "small")
        legend_y += 24
    if significance:
        sig_legend = node(legend, "g", {"id": "legend:significance", "class": "legend-significance"})
        node(sig_legend, "path", {"class": "sig-line", "d": f"M {fmt(layout['legend_x'])} {fmt(legend_y)} L {fmt(layout['legend_x'])} {fmt(legend_y - 6)} L {fmt(layout['legend_x'] + 12)} {fmt(legend_y - 6)} L {fmt(layout['legend_x'] + 12)} {fmt(legend_y)}", "fill": "none"})
        text_node(sig_legend, layout["legend_x"] + 18, legend_y, "Sourced labels; no p-values computed", "small")
    annotations = layers["annotations"]
    title_node = text_node(annotations, layout["left"], 34, "", "title", extra={"id": "chart:title"})
    for line_index, line in enumerate(layout["title_lines"]):
        node(title_node, "tspan", {"x": fmt(layout["left"]), "dy": "0" if line_index == 0 else "26"}, line)
    summary_y = 57 + 26 * (len(layout["title_lines"]) - 1)
    omitted_text = f"Rows omitted for missing/nonfinite required values: {len(model['omitted'])}; error bars omitted: {len(model['omitted_errors'])}; filtered rows: {model['filtered_out_rows']}"
    text_node(annotations, layout["left"], summary_y, omitted_text, "small", extra={"id": "chart:missing-summary"})
    if chart["type"] == "dose_response":
        text_node(annotations, layout["left"], summary_y + 18, "Observed dose-response rows connected; no curve fit or statistics inferred.", "small", extra={"id": "chart:dose-note"})
    if model["aggregation"] == "sum":
        text_node(annotations, layout["left"], summary_y + 18, "Explicit sum aggregation; contributing source rows are recorded on each bar.", "small", extra={"id": "chart:aggregation-note"})
    ET.indent(root, space="  ")
    payload = ET.tostring(root, encoding="utf-8", xml_declaration=True, short_empty_elements=True) + b"\n"
    return payload, {"layout": layout, "significance_count": len(significance), "used_groups": used_groups, "palette": PALETTE[:len(model["groups"])] if chart["group_column"] else [], "markers": MARKERS[:len(model["groups"])] if chart["group_column"] else []}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render chart.svg and chart-render-record.json directly from evidence-bound source rows. Structural fidelity does not prove scientific appropriateness.")
    parser.add_argument("--spec", required=True, help="Chart specification JSON")
    parser.add_argument("--input", required=True, help="Root directory containing chart.data_file")
    parser.add_argument("--output-dir", required=True, help="Destination directory")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output = Path(args.output_dir).expanduser().resolve()
    svg_path = output / "chart.svg"
    record_path = output / "chart-render-record.json"
    spec_path = Path(args.spec).expanduser().resolve()
    record: dict[str, Any] = {"status": "failed", "generator": "chart.py", "generator_version": VERSION, "spec": str(spec_path), "input_root": str(Path(args.input).expanduser().resolve()), "svg": str(svg_path), "errors": [], "warnings": [], "limitations": ["Only supplied source rows and sourced labels are rendered; no p-values or scientific inference are computed.", "Deterministic structure and coordinate readback do not prove scientific appropriateness, source quality, or visual fidelity in every viewer.", "XLSX requires optional openpyxl and data_only cached values; formulas are not evaluated."]}
    try:
        with spec_path.open("r", encoding="utf-8") as handle:
            spec = json.load(handle)
        schema_errors = schema_validation_errors(spec, Path(__file__).resolve().parent.parent / "schema" / "chart.schema.json")
        if schema_errors:
            raise ChartError("chart_schema", "Chart Schema validation failed:\n - " + "\n - ".join(schema_errors))
        chart = validate_spec(spec)
        data_path = resolve_data(Path(args.input), chart["data_file"])
        table = read_source(data_path, chart.get("sheet"))
        model = prepare_model(spec, chart, table)
        validate_ledger(spec, chart, Path(args.input), data_path, table)
        payload, render_details = render_svg(spec, chart, table, model, data_path)
        output.mkdir(parents=True, exist_ok=True)
        atomic_bytes(svg_path, payload)
        record.update({"status": "success", "spec_sha256": sha256(spec_path), "source_data": str(data_path), "source_sha256": sha256(data_path), "source_kind": table["kind"], "sheet": table["sheet"], "source_headers": table["headers"], "svg_sha256": sha256(svg_path), "source_rows_total": model["source_rows_total"], "filtered_out_rows": model["filtered_out_rows"], "included_rows": [row["row"] for row in model["included"]], "omitted_rows": sorted(model["omitted"]), "omissions": [model["omitted"][key] for key in sorted(model["omitted"])], "omitted_error_rows": model["omitted_errors"], "missing_nonfinite_by_column": model["missing_counts"], "aggregation": model["aggregation"], "x_order": model["x_order"], "numeric_x_order": model["numeric_x_values"], "group_order": model["groups"] if chart["group_column"] else [], "render": render_details})
        atomic_json(record_path, record)
        print(f"Rendered {svg_path} and {record_path} from {len(model['included'])} included source rows")
        print("Scope: structural/source-coordinate fidelity only; scientific appropriateness is not established.")
        return 0
    except Exception as exc:
        check = exc.check if isinstance(exc, ChartError) else "render_runtime"
        record["errors"].append({"check": check, "message": f"{type(exc).__name__}: {exc}"})
        try:
            output.mkdir(parents=True, exist_ok=True)
            if svg_path.exists():
                svg_path.unlink()
            atomic_json(record_path, record)
        except Exception as secondary:
            print(f"ERROR: could not write render failure record: {secondary}", file=sys.stderr)
        print(f"ERROR [{check}]: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
