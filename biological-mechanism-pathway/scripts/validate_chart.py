#!/usr/bin/env python3
"""Independently reread chart spec/source/SVG and validate numeric readback.

The expected rows, domains, coordinates, errors, groups, and annotations are
recomputed here rather than read from chart-render-record.json. Optional exports
are checked through the existing validate.py validate_exports when available.
These checks establish structural/source-coordinate consistency only, never
scientific appropriateness.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import struct
import sys
import textwrap
from typing import Any
import xml.etree.ElementTree as ET

from ontology import schema_validation_errors

VERSION = "3.0.0"
TEXT_SOURCE_SUFFIXES = {".txt", ".text", ".csv", ".tsv", ".tab", ".json", ".md", ".markdown"}
TABULAR_SOURCE_SUFFIXES = {".csv", ".tsv", ".tab", ".xlsx"}
PALETTE = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#F0E442", "#000000"]
MARKERS = ["circle", "square", "triangle", "diamond", "pentagon", "hexagon", "cross", "x"]
LAYERS = {f"layer:{name}" for name in ("axes", "data", "errors", "significance", "legend", "annotations")}
TOP = {"case_id", "title", "branch", "chart", "evidence_ledger", "sources", "uncertainty", "change_records"}
COORD_TOLERANCE = 0.00002
VALUE_TOLERANCE = 0.00000001


class Failure(ValueError):
    def __init__(self, check: str, message: str):
        super().__init__(message)
        self.check = check


def ensure(condition: bool, check: str, message: str) -> None:
    if not condition:
        raise Failure(check, message)


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


class Report:
    def __init__(self) -> None:
        self.checks: list[dict[str, Any]] = []
        self.errors: list[dict[str, Any]] = []
        self.warnings: list[str] = []

    def check(self, name: str, condition: bool, detail: str, *, error: bool = True) -> bool:
        self.checks.append({"name": name, "status": "passed" if condition else ("failed" if error else "warning"), "detail": detail})
        if not condition:
            if error:
                self.errors.append({"check": name, "message": detail})
            else:
                self.warnings.append(f"{name}: {detail}")
        return condition

    def failure(self, name: str, detail: str) -> None:
        self.check(name, False, detail)


def numeric(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def close(actual: Any, expected: float, tolerance: float = COORD_TOLERANCE) -> bool:
    observed = numeric(actual)
    return observed is not None and abs(observed - expected) <= tolerance * max(1.0, abs(expected))


def refs(value: Any) -> list[str]:
    ensure(isinstance(value, list) and bool(value) and len(set(value)) == len(value) and all(isinstance(item, str) and item for item in value), "evidence_refs", "evidence_refs must be a nonempty unique string array")
    return value


def checked_spec(spec: Any) -> dict[str, Any]:
    ensure(isinstance(spec, dict) and set(spec) == TOP, "spec_root", f"Specification must be an object with exactly {sorted(TOP)}")
    ensure(spec.get("branch") == "chart", "branch", "branch must be chart")
    ensure(isinstance(spec.get("case_id"), str) and spec["case_id"].strip() and isinstance(spec.get("title"), str) and spec["title"].strip(), "identity", "case_id and title must be nonempty")
    chart = spec.get("chart")
    ensure(isinstance(chart, dict), "chart_fields", "chart must be an object")
    required = {"type", "data_file", "x_column", "y_column", "x_units", "y_units", "missing_values", "significance", "encodings"}
    ensure(required <= set(chart), "chart_fields", f"Missing chart fields: {sorted(required - set(chart))}")
    ensure(chart["type"] in {"bar", "line", "scatter", "dose_response"}, "chart_type", "Unsupported chart type")
    ensure(isinstance(chart["data_file"], str) and chart["data_file"] and isinstance(chart["x_column"], str) and chart["x_column"] and isinstance(chart["y_column"], str) and chart["y_column"], "chart_fields", "data_file/x_column/y_column must be nonempty strings")
    ensure(isinstance(spec["sources"], list) and spec["sources"] and isinstance(spec["evidence_ledger"], list) and spec["evidence_ledger"], "evidence_ledger", "sources and evidence_ledger must be nonempty arrays")
    ensure(isinstance(spec["uncertainty"], list) and isinstance(spec["change_records"], list), "spec_root", "uncertainty and change_records must be arrays")
    ensure(isinstance(chart["missing_values"], list) and all(isinstance(item, str) for item in chart["missing_values"]), "missing_values", "missing_values must be a string array")
    ensure(isinstance(chart["encodings"], list) and isinstance(chart["significance"], list), "chart_fields", "encodings and significance must be arrays")
    for key in ("group_column", "error_column", "sheet"):
        ensure(chart.get(key) is None or isinstance(chart.get(key), str) and bool(chart.get(key)), "chart_fields", f"{key} must be null or nonempty")
    for axis in ("x", "y"):
        units = chart[f"{axis}_units"]
        ensure(units is None or isinstance(units, str) and bool(units.strip()), "units", f"{axis}_units must be nonempty or null")
        ensure(units is not None or any(isinstance(item, dict) and item.get("field") == f"chart.{axis}_units" and isinstance(item.get("statement"), str) and item["statement"].strip() for item in spec["uncertainty"]), "units_uncertainty", f"Null {axis}_units lacks explicit uncertainty")
    scale = chart.get("x_scale", "categorical" if chart["type"] == "bar" else "log" if chart["type"] == "dose_response" else "linear")
    ensure(scale == ("categorical" if chart["type"] == "bar" else "log" if chart["type"] == "dose_response" else scale) and (chart["type"] in {"bar", "dose_response"} or scale in {"linear", "log"}), "x_scale", f"Unsupported {scale} scale for {chart['type']}")
    ensure(scale == "categorical" or chart.get("x_order") is None, "category_order", "x_order is not supported for numeric x")
    chart = dict(chart)
    chart["x_scale"] = scale
    chart.setdefault("group_column", None)
    chart.setdefault("error_column", None)
    chart.setdefault("filters", [])
    chart.setdefault("aggregation", {"method": "none", "evidence_refs": []})
    ensure(isinstance(chart["aggregation"], dict) and chart["aggregation"].get("method") in {"none", "sum"}, "aggregation", "Only explicit none/sum aggregation is supported")
    ensure(chart["aggregation"]["method"] != "sum" or chart["type"] == "bar" and not chart["error_column"], "aggregation", "sum requires bar and no error column")
    if chart["aggregation"]["method"] == "sum":
        refs(chart["aggregation"].get("evidence_refs"))
    ensure(not chart["error_column"] or chart.get("error_type") in {"SD", "SEM", "CI", "other"}, "error_type", "error_column requires declared error_type")
    ensure(chart["error_column"] or chart.get("error_type") is None, "error_type", "error_type requires an actual error_column")
    ensure(chart.get("error_type") != "other" or isinstance(chart.get("error_description"), str) and chart["error_description"].strip(), "error_type", "error_type other requires description")
    expected = {("x", "x", scale), ("y", "y", "linear")}
    if chart["group_column"]:
        expected.update({("group", "fill", "categorical"), ("group", "marker", "categorical")})
    if chart["error_column"]:
        expected.add(("error", "error", "linear"))
    actual = set()
    for index, encoding in enumerate(chart["encodings"]):
        ensure(isinstance(encoding, dict) and set(encoding) == {"source", "channel", "scale", "evidence_refs"}, "data_encoding_declared", f"Malformed encoding {index}")
        key = (encoding["source"], encoding["channel"], encoding["scale"])
        ensure(key not in actual, "data_encoding_declared", f"Duplicate encoding {key}")
        actual.add(key)
        refs(encoding["evidence_refs"])
    ensure(actual == expected, "data_encoding_declared", f"Declared {sorted(actual)} != required {sorted(expected)}")
    for index, item in enumerate(chart["significance"]):
        ensure(isinstance(item, dict) and {"x", "x2", "label", "evidence_refs"} <= set(item) and isinstance(item["label"], str) and item["label"].strip(), "significance", f"Malformed significance {index}")
        refs(item["evidence_refs"])
    ensure(isinstance(chart["filters"], list), "filters", "filters must be an array")
    for item in chart["filters"]:
        ensure(isinstance(item, dict) and isinstance(item.get("column"), str) and item.get("op") in {"eq", "ne", "in", "not_in"}, "filters", "Malformed filter")
        refs(item.get("evidence_refs"))
        ensure(("value" in item) == (item["op"] in {"eq", "ne"}), "filters", "eq/ne require value; in/not_in require values")
        ensure(item["op"] in {"eq", "ne"} or isinstance(item.get("values"), list) and bool(item["values"]), "filters", "in/not_in require nonempty values")
    return chart


def source_path(root: Path, relative: str) -> Path:
    ensure(not Path(relative).is_absolute(), "data_file_relative", "data_file must be relative")
    root = root.resolve()
    path = (root / relative).resolve()
    ensure(root in path.parents and path.is_file(), "data_file_exists", f"Actual source data not found below input root: {path}")
    return path


def resolve_evidence_file(input_root: Path, source: dict[str, Any], evidence_key: str) -> Path:
    relative = source["locator"].get("file")
    ensure(isinstance(relative, str) and bool(relative.strip()), "source_file", f"Evidence {evidence_key} source locator.file must be a nonempty relative path")
    ensure(not Path(relative).is_absolute(), "source_file_relative", f"Evidence {evidence_key} source locator.file must be relative to --input")
    root = input_root.expanduser().resolve()
    path = (root / relative).resolve()
    ensure(root in path.parents, "source_file_relative", f"Evidence {evidence_key} source locator.file must not escape --input")
    ensure(path.is_file(), "source_file_exists", f"Evidence {evidence_key} source is not an actual regular file below --input: {path}")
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


def letters(number: int) -> str:
    result = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        result = chr(65 + remainder) + result
    return result


def reread_rows(path: Path, sheet: str | None) -> dict[str, Any]:
    suffix = path.suffix.lower()
    if suffix in {".csv", ".tsv", ".tab"}:
        ensure(sheet is None, "source_sheet", "CSV/TSV cannot declare sheet")
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            records = list(csv.reader(handle, delimiter="," if suffix == ".csv" else "\t"))
        ensure(bool(records), "source_header", "No source header")
        headers = [item.strip() for item in records[0]]
        ensure(all(headers) and len(headers) == len(set(headers)), "source_header", "Headers must be unique and nonempty")
        rows = []
        for row_number, record in enumerate(records[1:], 2):
            ensure(len(record) <= len(headers), "source_row_width", f"Record {row_number} is wider than header")
            record += [None] * (len(headers) - len(record))
            rows.append({"row": row_number, "raw": dict(zip(headers, record)), "cells": {name: f"{letters(index + 1)}{row_number}" for index, name in enumerate(headers)}})
        return {"headers": headers, "rows": rows, "kind": "csv" if suffix == ".csv" else "tsv", "sheet": None}
    ensure(suffix == ".xlsx", "data_file_format", "Only actual CSV/TSV/XLSX sources are accepted")
    try:
        import openpyxl  # type: ignore
    except (ImportError, OSError) as exc:
        raise Failure("xlsx_openpyxl", f"Cannot independently read XLSX: optional openpyxl is unavailable ({exc}). Install it or use CSV/TSV.") from exc
    try:
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        raise Failure("xlsx_open", f"Cannot open XLSX: {type(exc).__name__}: {exc}") from exc
    try:
        worksheet = workbook[sheet] if sheet else workbook.active
        matrix = list(worksheet.iter_rows(values_only=True))
        ensure(bool(matrix), "source_header", "Worksheet is empty")
        headers = [str(value).strip() if value is not None else "" for value in matrix[0]]
        ensure(all(headers) and len(headers) == len(set(headers)), "source_header", "Worksheet row 1 headers must be unique/nonempty")
        rows = []
        for row_number, record in enumerate(matrix[1:], 2):
            record = list(record) + [None] * max(0, len(headers) - len(record))
            rows.append({"row": row_number, "raw": dict(zip(headers, record[:len(headers)])), "cells": {name: f"{letters(index + 1)}{row_number}" for index, name in enumerate(headers)}})
        return {"headers": headers, "rows": rows, "kind": "xlsx", "sheet": worksheet.title}
    except KeyError as exc:
        raise Failure("source_sheet", f"Worksheet {sheet!r} absent; available {workbook.sheetnames}") from exc
    finally:
        workbook.close()


def check_evidence(spec: dict[str, Any], chart: dict[str, Any], input_root: Path, path: Path, table: dict[str, Any]) -> None:
    sources = {}
    for source in spec["sources"]:
        ensure(isinstance(source, dict) and isinstance(source.get("source_id"), str) and source["source_id"] and isinstance(source.get("locator"), dict) and source["locator"], "sources", "Malformed source")
        ensure(source["source_id"] not in sources, "sources", "Duplicate source_id")
        sources[source["source_id"]] = source
    ledger = {}
    evidence_paths: dict[str, Path] = {}
    verified_refs = set()
    source_hashes: dict[Path, str] = {}
    source_text: dict[Path, str] = {}
    verified_data_refs = set()
    required = {chart["x_column"], chart["y_column"]}
    if chart["group_column"]:
        required.add(chart["group_column"])
    if chart["error_column"]:
        required.add(chart["error_column"])
    for item in spec["evidence_ledger"]:
        ensure(isinstance(item, dict) and set(item) == {"key", "source", "locator", "statement", "version", "sha256"}, "evidence_ledger", "Malformed ledger entry")
        ensure(all(isinstance(item[key], str) and item[key].strip() for key in ("key", "source", "statement", "version")), "evidence_ledger", "Evidence key/source/statement/version must be nonempty strings")
        ensure(isinstance(item["key"], str) and item["key"] and item["key"] not in ledger, "evidence_ledger", "Missing/duplicate evidence key")
        ensure(item["source"] in sources and isinstance(item["locator"], dict) and item["locator"], "evidence_ledger", f"Unresolved source/locator for {item['key']}")
        ensure(isinstance(item["sha256"], str) and re.fullmatch(r"[0-9a-fA-F]{64}", item["sha256"]), "evidence_ledger", f"Bad hash for {item['key']}")
        source = sources[item["source"]]
        actual_path = resolve_evidence_file(input_root, source, item["key"])
        if actual_path not in source_hashes:
            source_hashes[actual_path] = digest(actual_path)
        ensure(item["sha256"].lower() == source_hashes[actual_path], "source_hash", f"Evidence {item['key']} hash differs from actual source {actual_path}")
        if actual_path.suffix.lower() in TEXT_SOURCE_SUFFIXES:
            if actual_path not in source_text:
                try:
                    with actual_path.open("r", encoding="utf-8", newline="") as handle:
                        source_text[actual_path] = handle.read()
                except UnicodeDecodeError as exc:
                    raise Failure("source_text", f"Evidence {item['key']} text source is not valid UTF-8: {actual_path}") from exc
            ensure(item["statement"] in source_text[actual_path], "source_statement", f"Evidence {item['key']} statement must be an exact substring of UTF-8 source text {actual_path}")
        ledger[item["key"]] = item
        evidence_paths[item["key"]] = actual_path
        verified_refs.add(item["key"])
        if actual_path == path:
            if table["kind"] == "xlsx":
                cells = item["locator"].get("cells")
                valid = item["locator"].get("sheet") == table["sheet"] and isinstance(cells, dict) and required <= set(cells) and all(isinstance(cells.get(column), str) and re.fullmatch(r"[A-Z]+[1-9][0-9]*(?::[A-Z]+[1-9][0-9]*)?", cells[column]) for column in required)
            else:
                columns = item["locator"].get("columns")
                valid = isinstance(columns, list) and required <= set(columns) and set(columns) <= set(table["headers"])
            ensure(valid, "data_locator", f"Evidence {item['key']} lacks actual mapped headers/cell coordinates")
            verified_data_refs.add(item["key"])
    for index, encoding in enumerate(chart["encodings"]):
        ensure(all(ref in ledger for ref in encoding["evidence_refs"]), "data_mapping_evidence", f"Unresolved mapping evidence at encoding {index}")
        ensure(any(ref in verified_data_refs for ref in encoding["evidence_refs"]), "data_mapping_evidence", f"Encoding {index} lacks hash-verified source-row evidence")
    significance_cache = {(str(path), table["sheet"]): table}
    for index, item in enumerate(chart["significance"]):
        ensure(all(ref in ledger for ref in item["evidence_refs"]), "significance_evidence", f"significance[{index}] unresolved evidence refs {[ref for ref in item['evidence_refs'] if ref not in ledger]}")
        ensure(any(ref in verified_refs and item["label"] in ledger[ref]["statement"] for ref in item["evidence_refs"]), "significance_evidence", f"significance[{index}] label must occur verbatim in at least one referenced hash-verified ledger statement")
        significance_tables = [table]
        used_tables = {(str(path), table["sheet"])}
        for ref in item["evidence_refs"]:
            actual_path = evidence_paths[ref]
            if actual_path == path or actual_path.suffix.lower() not in TABULAR_SOURCE_SUFFIXES:
                continue
            source = sources[ledger[ref]["source"]]
            sheet = ledger[ref]["locator"].get("sheet", source["locator"].get("sheet"))
            ensure(sheet is None or isinstance(sheet, str) and bool(sheet), "significance_evidence", f"significance[{index}] tabular source sheet must be null or nonempty")
            key = (str(actual_path), sheet)
            if key not in significance_cache:
                significance_cache[key] = reread_rows(actual_path, sheet)
            if key not in used_tables:
                significance_tables.append(significance_cache[key])
                used_tables.add(key)
        label_tables = [candidate for candidate in significance_tables if "significance_label" in candidate["headers"]]
        tokens = set(chart["missing_values"])
        label_in_cells = any(
            missing(row["raw"]["significance_label"], tokens) is None and str(row["raw"]["significance_label"]) == item["label"]
            for candidate in label_tables
            for row in candidate["rows"]
        )
        ensure(not label_tables or label_in_cells, "significance_evidence", f"significance[{index}] label must match an actual nonmissing significance_label source cell")
    for index, item in enumerate(chart["filters"]):
        ensure(all(ref in ledger for ref in item["evidence_refs"]), "filter_evidence", "Unresolved filter evidence")
        ensure(any(ref in verified_refs for ref in item["evidence_refs"]), "filter_evidence", f"Filter {index} must reference at least one hash-verified actual source")
        ensure(any(statement_supports_filter(ledger[ref]["statement"], item) for ref in item["evidence_refs"]), "filter_evidence", f"Filter {index} evidence statement must contain its column, operator, and value(s)")
    if chart["aggregation"]["method"] == "sum":
        refs = chart["aggregation"]["evidence_refs"]
        ensure(all(ref in ledger for ref in refs), "aggregation_evidence", "Unresolved aggregation evidence")
        ensure(any(ref in verified_refs for ref in refs), "aggregation_evidence", "Sum aggregation must reference at least one hash-verified actual source")
        ensure(any("sum" in ledger[ref]["statement"].lower() for ref in refs), "aggregation_evidence", "Sum aggregation evidence statement must contain 'sum' (case-insensitive)")


def missing(value: Any, tokens: set[str]) -> str | None:
    if value is None:
        return "missing"
    if isinstance(value, float) and not math.isfinite(value):
        return "nonfinite"
    text = str(value).strip()
    if not text or text in tokens:
        return "missing"
    if text.lower() in {"nan", "+nan", "-nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"}:
        return "nonfinite"
    return None


def as_number(value: Any, tokens: set[str], owner: str) -> tuple[str, float | None]:
    status = missing(value, tokens)
    if status:
        return status, None
    ensure(not isinstance(value, bool), "numeric_value", f"{owner}: boolean is not numeric")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise Failure("numeric_value", f"{owner}: nonnumeric {value!r}") from exc
    return ("ok", result) if math.isfinite(result) else ("nonfinite", None)


def as_category(value: Any, tokens: set[str]) -> tuple[str, str | None]:
    status = missing(value, tokens)
    if status:
        return status, None
    ensure(not isinstance(value, bool), "category_value", "Boolean categories are unsupported")
    return "ok", format(value, ".15g") if isinstance(value, float) else str(value).strip()


def canonical(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return format(value, ".15g")
    return str(value).strip()


def order(used: list[str], declared: Any, name: str) -> list[str]:
    source_order = list(dict.fromkeys(used))
    if declared is None:
        return source_order
    ensure(isinstance(declared, list), "category_order", f"{name} must be an array")
    result = [canonical(item) for item in declared]
    ensure(len(result) == len(set(result)) and set(result) == set(source_order), "category_order", f"{name} must exactly cover used values in requested order")
    return result


def recompute_model(chart: dict[str, Any], table: dict[str, Any]) -> dict[str, Any]:
    mapped = [chart["x_column"], chart["y_column"]] + ([chart["group_column"]] if chart["group_column"] else []) + ([chart["error_column"]] if chart["error_column"] else [])
    absent = [name for name in mapped + [item["column"] for item in chart["filters"]] if name not in table["headers"]]
    ensure(not absent, "source_columns", f"Actual source lacks column(s) {absent}; headers {table['headers']}")
    tokens = set(chart["missing_values"])
    selected = []
    filtered_count = 0
    for source in table["rows"]:
        keep = True
        for item in chart["filters"]:
            value = canonical(source["raw"][item["column"]])
            if item["op"] in {"eq", "ne"}:
                equal = value == canonical(item["value"])
                keep = equal if item["op"] == "eq" else not equal
            else:
                contained = value in {canonical(entry) for entry in item["values"]}
                keep = contained if item["op"] == "in" else not contained
            if not keep:
                break
        if keep:
            selected.append(source)
        else:
            filtered_count += 1
    counts = {name: {"missing": 0, "nonfinite": 0, "rows": []} for name in mapped}
    included, omitted, omitted_errors = [], {}, {}
    for source in selected:
        row = source["row"]
        if chart["x_scale"] == "categorical":
            x_status, x = as_category(source["raw"][chart["x_column"]], tokens)
        else:
            x_status, x = as_number(source["raw"][chart["x_column"]], tokens, f"row {row} x")
        y_status, y = as_number(source["raw"][chart["y_column"]], tokens, f"row {row} y")
        group_status, group = as_category(source["raw"][chart["group_column"]], tokens) if chart["group_column"] else ("ok", "__all__")
        reasons = []
        for column, status in ((chart["x_column"], x_status), (chart["y_column"], y_status), (chart["group_column"], group_status)):
            if column and status != "ok":
                counts[column][status] += 1
                counts[column]["rows"].append(row)
                reasons.append(f"{column}:{status}")
        error = None
        if chart["error_column"]:
            error_status, error = as_number(source["raw"][chart["error_column"]], tokens, f"row {row} error")
            if error_status != "ok":
                counts[chart["error_column"]][error_status] += 1
                counts[chart["error_column"]]["rows"].append(row)
                omitted_errors[row] = error_status
            else:
                ensure(error >= 0, "error_value", f"row {row}: negative error half-width")
        if reasons:
            omitted[row] = reasons
            continue
        ensure(chart["x_scale"] != "log" or x > 0, "log_domain", f"row {row}: nonpositive log x")
        included.append({"row": row, "x": x, "y": y, "group": group, "error": error, "cells": source["cells"]})
    ensure(bool(included), "no_included_rows", "No included source rows")
    x_order = order([str(row["x"]) for row in included], chart.get("x_order"), "x_order") if chart["x_scale"] == "categorical" else []
    groups = order([row["group"] for row in included], chart.get("group_order"), "group_order") if chart["group_column"] else ["__all__"]
    ensure(len(groups) <= 8, "group_limit", "More than eight groups cannot use the redundant discrete encoding")
    buckets: dict[tuple[Any, str], list[dict[str, Any]]] = {}
    for row in included:
        buckets.setdefault((row["x"], row["group"]), []).append(row)
    duplicates = {key: members for key, members in buckets.items() if len(members) > 1}
    method = chart["aggregation"]["method"]
    ensure(chart["type"] != "bar" or not duplicates or method == "sum", "bar_duplicates", f"Unaggregated duplicate bar buckets: {[(key, [row['row'] for row in members]) for key, members in duplicates.items()]}")
    ensure(method == "none" or chart["type"] == "bar", "aggregation", "Aggregation only applies to bar")
    marks = []
    if chart["type"] == "bar":
        for x in x_order:
            for group in groups:
                members = buckets.get((x, group), [])
                if members:
                    y = sum(row["y"] for row in members) if method == "sum" else members[0]["y"]
                    ensure(math.isfinite(y), "aggregation_finite", "Nonfinite sum")
                    marks.append({"row": members[0]["row"], "source_rows": [row["row"] for row in members], "x": x, "y": y, "group": group, "members": members})
    else:
        marks = [{**row, "source_rows": [row["row"]], "members": [row]} for row in included]
    return {"included": included, "marks": marks, "omitted": omitted, "omitted_errors": omitted_errors, "counts": counts, "filtered": filtered_count, "x_order": x_order, "groups": groups, "numeric_x": sorted({float(row["x"]) for row in included}) if chart["x_scale"] != "categorical" else [], "aggregation": method}


def step(span: float, target: int) -> float:
    raw = span / target
    exponent = math.floor(math.log10(raw)) if raw > 0 else 0
    fraction = raw / 10 ** exponent
    return (1 if fraction <= 1 else 2 if fraction <= 2 else 2.5 if fraction <= 2.5 else 5 if fraction <= 5 else 10) * 10 ** exponent


def ticks(low: float, high: float, target: int = 5) -> list[float]:
    increment = step(high - low, target)
    current = math.ceil(low / increment - 1e-10) * increment
    result = []
    while current <= high + increment * 1e-8 and len(result) < 20:
        result.append(0.0 if abs(current) < increment * 1e-10 else current)
        current += increment
    return result if len(result) >= 2 else [low, high]


def recompute_layout(spec: dict[str, Any], chart: dict[str, Any], model: dict[str, Any]) -> dict[str, Any]:
    dimensions = chart.get("dimensions", {})
    ensure(isinstance(dimensions, dict) and set(dimensions) <= {"width", "height"}, "dimensions", "Unsupported dimensions")
    for value in dimensions.values():
        ensure(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0, "dimensions", "Dimensions must be finite/positive")
    width = max(720.0, float(dimensions.get("width", 1000)))
    left, plot_width = 90.0, width - 90.0 - 280.0 - 30.0
    title_width = max(20, int((width - left - 30) / 13))
    title_lines = textwrap.wrap(spec["title"], width=title_width, break_long_words=True, break_on_hyphens=False) or [""]
    top = 90.0 + 26.0 * (len(title_lines) - 1) + 30.0 * len(chart["significance"])
    labels = {}
    if chart["x_scale"] == "categorical":
        band = plot_width / len(model["x_order"])
        wrap = max(8, min(20, int(band / 8)))
        for name in model["x_order"]:
            labels[name] = textwrap.wrap(name, width=wrap, break_long_words=True, break_on_hyphens=False)[:3] or [""]
    extra = max([16 * (len(lines) - 1) for lines in labels.values()] or [0])
    height = max(float(dimensions.get("height", 620)), top + 300 + 110 + extra, 480.0)
    bottom = height - 110 - extra
    y_values = [mark["y"] for mark in model["marks"]] + [value for row in model["included"] if row["error"] is not None for value in (row["y"] - row["error"], row["y"] + row["error"])]
    if chart["type"] == "bar":
        y_values.append(0.0)
    y_min, y_max = min(y_values), max(y_values)
    if y_min == y_max:
        delta = max(abs(y_min) * 0.05, 1.0)
        y_min, y_max = y_min - delta, y_max + delta
    else:
        padding = (y_max - y_min) * 0.05
        y_min = y_min if chart["type"] == "bar" and y_min == 0 else y_min - padding
        y_max = y_max if chart["type"] == "bar" and y_max == 0 else y_max + padding
    if y_min == y_max:
        y_max = y_min + 1
    x_min = x_max = None
    if chart["x_scale"] != "categorical":
        x_min, x_max = min(model["numeric_x"]), max(model["numeric_x"])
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
    x_ticks = ticks(x_min, x_max) if chart["x_scale"] == "linear" else []
    if chart["x_scale"] == "log":
        x_ticks = [10.0 ** exponent for exponent in range(math.floor(math.log10(x_min)), math.ceil(math.log10(x_max)) + 1) if x_min <= 10.0 ** exponent <= x_max]
        if len(x_ticks) < 2:
            x_ticks = [x_min, x_max]
    if chart["x_scale"] == "categorical":
        x_ticks = model["x_order"]
    return {"width": width, "height": height, "left": left, "right": left + plot_width, "plot_width": plot_width, "top": top, "bottom": bottom, "plot_height": bottom - top, "y_min": y_min, "y_max": y_max, "x_min": x_min, "x_max": x_max, "x_ticks": x_ticks, "y_ticks": ticks(y_min, y_max, 6), "labels": labels, "title_lines": title_lines}


def expected_x(value: Any, chart: dict[str, Any], model: dict[str, Any], layout: dict[str, Any], group: str = "__all__", bar: bool = False) -> float:
    if chart["x_scale"] == "categorical":
        band = layout["plot_width"] / len(model["x_order"])
        index = model["x_order"].index(str(value))
        if bar:
            return layout["left"] + index * band + (model["groups"].index(group) + 0.5) * band / len(model["groups"])
        return layout["left"] + (index + 0.5) * band
    transform = math.log if chart["x_scale"] == "log" else lambda item: item
    return layout["left"] + (transform(float(value)) - transform(layout["x_min"])) / (transform(layout["x_max"]) - transform(layout["x_min"])) * layout["plot_width"]


def expected_y(value: float, layout: dict[str, Any]) -> float:
    return layout["top"] + (layout["y_max"] - value) / (layout["y_max"] - layout["y_min"]) * layout["plot_height"]


def text_content(element: ET.Element) -> str:
    return "".join(element.itertext())


def cell_reference_match(raw: str | None, expected: list[str]) -> bool:
    # V1/V2 single-cell strings remain valid for one-row marks. Multi-row sums
    # must provide an ordered JSON array covering every contributing member.
    if len(expected) == 1 and raw == expected[0]:
        return True
    try:
        decoded = json.loads(raw or "")
    except json.JSONDecodeError:
        return False
    return isinstance(decoded, list) and decoded == expected


def validate_svg(path: Path, spec: dict[str, Any], chart: dict[str, Any], data_path: Path, model: dict[str, Any], report: Report) -> None:
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        report.failure("svg_parse", f"Cannot parse actual SVG: {exc}")
        return
    report.check("svg_root", local(root.tag) == "svg", "SVG root must be svg")
    ids: dict[str, list[ET.Element]] = {}
    for element in root.iter():
        if element.get("id"):
            ids.setdefault(element.get("id"), []).append(element)
    duplicates = sorted(key for key, values in ids.items() if len(values) != 1)
    report.check("xml_unique_ids", not duplicates, f"Duplicate XML IDs: {duplicates}" if duplicates else "All XML IDs are unique")
    report.check("svg_layers", LAYERS <= set(ids), f"Required layers missing: {sorted(LAYERS - set(ids))}")
    report.check("svg_live_text", any(local(element.tag) == "text" and text_content(element).strip() for element in root.iter()), "Editable live SVG text is required")
    report.check("svg_no_raster", not any(local(element.tag) == "image" for element in root.iter()), "Raster image elements are not permitted")
    layout = recompute_layout(spec, chart, model)
    report.check("svg_dimensions", close(root.get("width"), layout["width"]) and close(root.get("height"), layout["height"]), f"Canvas must match expanded deterministic dimensions {layout['width']}x{layout['height']}")
    background = ids.get("chart:canvas-background", [])
    report.check("svg_opaque_canvas", len(background) == 1 and background[0].get("fill", "").upper() == "#FFFFFF" and close(background[0].get("width"), layout["width"]) and close(background[0].get("height"), layout["height"]), "A full-canvas opaque white background is required")
    metadata = ids.get("chart:metadata", [])
    embedded = None
    if len(metadata) == 1 and local(metadata[0].tag) == "metadata":
        try:
            embedded = json.loads(metadata[0].text or "")
        except json.JSONDecodeError:
            embedded = None
    report.check("svg_full_spec_metadata", embedded == spec, "chart:metadata must embed the complete specification as JSON")
    report.check("svg_source_hash", root.get("data-source-sha256") == digest(data_path), "SVG source hash must match independently read actual data")
    expected_encoding_json = json.dumps(chart["encodings"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    report.check("data_encoding_declared", root.get("data-encodings") == expected_encoding_json, "Root encoding declarations must match the independently checked spec")
    title_nodes = ids.get("chart:title", [])
    observed_title_lines = [child.text or "" for child in list(title_nodes[0]) if local(child.tag) == "tspan"] if len(title_nodes) == 1 else []
    title_text = text_content(title_nodes[0]) if len(title_nodes) == 1 else ""
    report.check("svg_title", observed_title_lines == layout["title_lines"] or title_text == spec["title"], "Title must remain live, lossless, and match the deterministic wrapping")
    x_title = text_content(ids["chart:x-axis-title"][0]) if len(ids.get("chart:x-axis-title", [])) == 1 else ""
    y_title = text_content(ids["chart:y-axis-title"][0]) if len(ids.get("chart:y-axis-title", [])) == 1 else ""
    expected_x_units = chart["x_units"] if chart["x_units"] is not None else "units unspecified (see uncertainty)"
    expected_y_units = chart["y_units"] if chart["y_units"] is not None else "units unspecified (see uncertainty)"
    report.check("axes_units", chart["x_column"] in x_title and expected_x_units in x_title and chart["y_column"] in y_title and expected_y_units in y_title, "Both axes must show source columns and units/explicit uncertainty")
    x_tick_nodes = [element for element in root.iter() if "x-tick" in (element.get("class") or "").split()]
    observed_x_ticks = [element.get("data-value") for element in x_tick_nodes]
    expected_x_ticks = [str(value) if isinstance(value, str) else format(value, ".12g") for value in layout["x_ticks"]]
    numeric_tick_match = len(observed_x_ticks) == len(layout["x_ticks"]) and all(close(actual, float(expected), VALUE_TOLERANCE) for actual, expected in zip(observed_x_ticks, expected_x_ticks)) if chart["x_scale"] != "categorical" else observed_x_ticks == model["x_order"]
    report.check("axes_ticks_order", numeric_tick_match, f"X ticks/order must match source-derived scale; observed {observed_x_ticks}, expected {expected_x_ticks}")
    y_tick_nodes = [element for element in root.iter() if "y-tick" in (element.get("class") or "").split()]
    report.check("axes_y_ticks", len(y_tick_nodes) == len(layout["y_ticks"]) and all(close(node.get("data-value"), expected, VALUE_TOLERANCE) for node, expected in zip(y_tick_nodes, layout["y_ticks"])), "Y ticks must match independently computed readable scale")
    data_nodes = [element for element in root.iter() if "data-mark" in (element.get("class") or "").split()]
    by_id = {element.get("id"): element for element in data_nodes}
    expected_kind = "bar" if chart["type"] == "bar" else "point"
    expected_ids = {f"chart:{expected_kind}:{mark['row']}" for mark in model["marks"]}
    report.check("coverage_mark_ids", set(by_id) == expected_ids and len(data_nodes) == len(expected_ids), f"Data marks must exactly equal expected source marks; extra {sorted(set(by_id) - expected_ids)}, missing {sorted(expected_ids - set(by_id))}")
    accounted = []
    for mark in model["marks"]:
        mark_id = f"chart:{expected_kind}:{mark['row']}"
        candidates = ids.get(mark_id, [])
        if not report.check(f"coverage_once.{mark_id}", len(candidates) == 1 and candidates[0] in data_nodes, f"{mark_id} must occur exactly once as a data mark"):
            continue
        element = candidates[0]
        group_index = model["groups"].index(mark["group"])
        cx = expected_x(mark["x"], chart, model, layout, mark["group"], chart["type"] == "bar")
        cy = expected_y(mark["y"], layout)
        expected_x_value = str(mark["x"]) if isinstance(mark["x"], str) else float(mark["x"])
        actual_x_value = element.get("data-x") if isinstance(expected_x_value, str) else numeric(element.get("data-x"))
        x_value_ok = actual_x_value == expected_x_value if isinstance(expected_x_value, str) else close(actual_x_value, expected_x_value, VALUE_TOLERANCE)
        report.check(f"mark_values.{mark_id}", x_value_ok and close(element.get("data-y"), mark["y"], VALUE_TOLERANCE) and element.get("data-row") == str(mark["row"]) and element.get("data-group") == mark["group"], f"{mark_id} data-row/data-x/data-y/group must match actual source/aggregation")
        try:
            source_rows = json.loads(element.get("data-source-rows", ""))
        except json.JSONDecodeError:
            source_rows = None
        report.check(f"mark_source_rows.{mark_id}", source_rows == mark["source_rows"], f"{mark_id} contributing source rows must be exact")
        expected_x_cells = [member["cells"][chart["x_column"]] for member in mark["members"]]
        expected_y_cells = [member["cells"][chart["y_column"]] for member in mark["members"]]
        cells_ok = cell_reference_match(element.get("data-cell-x"), expected_x_cells) and cell_reference_match(element.get("data-cell-y"), expected_y_cells)
        report.check(f"mark_cells.{mark_id}", cells_ok, f"{mark_id} x/y cell references must cover every contributing source row in order")
        if isinstance(source_rows, list):
            accounted.extend(source_rows)
        report.check(f"mark_encoding.{mark_id}", element.get("data-encodings") == expected_encoding_json and element.get("data-fill") == PALETTE[group_index] and element.get("data-marker") == MARKERS[group_index], f"{mark_id} must use declared discrete Okabe-Ito fill and redundant marker")
        report.check(f"mark_coordinates.{mark_id}", close(element.get("data-cx"), cx) and close(element.get("data-cy"), cy), f"{mark_id} expected center ({cx},{cy})")
        markers = [child for child in element.iter() if "group-marker" in (child.get("class") or "").split()]
        marker_ok = len(markers) == 1 and markers[0].get("data-marker") == MARKERS[group_index] and markers[0].get("fill") == PALETTE[group_index]
        if len(markers) == 1:
            match = re.fullmatch(r"translate\((-?[0-9.]+) (-?[0-9.]+)\)(?: scale\(([0-9.]+)\))?", markers[0].get("transform", ""))
            marker_ok = marker_ok and bool(match) and close(match.group(1), cx) and close(match.group(2), cy)
        report.check(f"marker_geometry.{mark_id}", marker_ok, f"{mark_id} marker shape/position must match group encoding and expected geometry")
        if chart["type"] == "bar":
            baseline = expected_y(0, layout)
            band = layout["plot_width"] / len(model["x_order"])
            bar_width = 0.72 * band / len(model["groups"])
            rect_x, rect_y, rect_height = cx - bar_width / 2, min(cy, baseline), abs(baseline - cy)
            rectangles = [child for child in element.iter() if "bar-shape" in (child.get("class") or "").split()]
            geometry_ok = len(rectangles) == 1
            if len(rectangles) == 1:
                rect = rectangles[0]
                geometry_ok = all((close(rect.get("x"), rect_x), close(rect.get("y"), rect_y), close(rect.get("width"), bar_width), close(rect.get("height"), rect_height), close(rect.get("data-value"), mark["y"], VALUE_TOLERANCE)))
            report.check(f"bar_geometry.{mark_id}", geometry_ok and close(element.get("data-baseline"), baseline), f"{mark_id} rectangle must recompute from value/zero baseline, not just metadata")
    report.check("coverage_source_rows_exactly_once", sorted(accounted) == sorted(row["row"] for row in model["included"]) and len(accounted) == len(set(accounted)), "Every included source row must be accounted for by exactly one data mark")
    all_mark_rows = {int(element.get("data-row")) for element in data_nodes if (element.get("data-row") or "").isdigit()}
    all_contributing_rows = set(accounted)
    report.check("omitted_missing_rows_exact", not (set(model["omitted"]) & (all_mark_rows | all_contributing_rows)), f"Missing/nonfinite required rows must be absent exactly: {sorted(model['omitted'])}")
    error_nodes = [element for element in root.iter() if "error-bar" in (element.get("class") or "").split()]
    expected_errors = {row["row"]: row for row in model["included"] if row["error"] is not None}
    observed_error_ids = {element.get("id") for element in error_nodes}
    report.check("error_coverage", observed_error_ids == {f"chart:error:{row}" for row in expected_errors} and len(error_nodes) == len(expected_errors), f"Error bars must come exactly from included rows with actual finite error cells; omitted error rows {sorted(model['omitted_errors'])}")
    for row_number, row in expected_errors.items():
        candidates = ids.get(f"chart:error:{row_number}", [])
        if not candidates:
            continue
        element = candidates[0]
        cx = expected_x(row["x"], chart, model, layout, row["group"], chart["type"] == "bar")
        low, high = row["y"] - row["error"], row["y"] + row["error"]
        y1, y2 = expected_y(high, layout), expected_y(low, layout)
        metadata_ok = close(element.get("data-y-low"), low, VALUE_TOLERANCE) and close(element.get("data-y-high"), high, VALUE_TOLERANCE) and close(element.get("data-error"), row["error"], VALUE_TOLERANCE) and element.get("data-error-type") == chart["error_type"]
        main = [child for child in element.iter() if "error-main" in (child.get("class") or "").split()]
        caps_high = [child for child in element.iter() if "error-cap-high" in (child.get("class") or "").split()]
        caps_low = [child for child in element.iter() if "error-cap-low" in (child.get("class") or "").split()]
        geometry_ok = len(main) == len(caps_high) == len(caps_low) == 1
        if geometry_ok:
            geometry_ok = close(main[0].get("x1"), cx) and close(main[0].get("x2"), cx) and close(main[0].get("y1"), y1) and close(main[0].get("y2"), y2) and close(caps_high[0].get("y1"), y1) and close(caps_high[0].get("y2"), y1) and close(caps_low[0].get("y1"), y2) and close(caps_low[0].get("y2"), y2)
        report.check(f"error_endpoints.{row_number}", metadata_ok and geometry_ok, f"Error row {row_number} endpoints must independently equal y±{chart['error_type']} half-width")
    segment_nodes = [element for element in root.iter() if "data-segment" in (element.get("class") or "").split()]
    expected_segments = {}
    if chart["type"] in {"line", "dose_response"}:
        for group in model["groups"]:
            members = sorted((row for row in model["included"] if row["group"] == group), key=lambda row: (float(row["x"]), row["row"]))
            for first, second in zip(members, members[1:]):
                expected_segments[f"chart:segment:{first['row']}:{second['row']}"] = (first, second)
    report.check("line_segments_coverage", {element.get("id") for element in segment_nodes} == set(expected_segments) and len(segment_nodes) == len(expected_segments), "Line/dose segments must connect source rows in stable numeric x order, with source-row tie breaking")
    for segment_id, (first, second) in expected_segments.items():
        candidates = ids.get(segment_id, [])
        if not candidates:
            continue
        element = candidates[0]
        expected = (expected_x(first["x"], chart, model, layout), expected_y(first["y"], layout), expected_x(second["x"], chart, model, layout), expected_y(second["y"], layout))
        actual = (element.get("x1"), element.get("y1"), element.get("x2"), element.get("y2"))
        report.check(f"segment_geometry.{segment_id}", all(close(a, e) for a, e in zip(actual, expected)) and element.get("data-from-row") == str(first["row"]) and element.get("data-to-row") == str(second["row"]), f"Segment {segment_id} geometry/order mismatch")
    expected_significance = {}
    for index, item in enumerate(chart["significance"]):
        endpoints = []
        for suffix in ("", "2"):
            matches = []
            for mark in model["marks"]:
                try:
                    x_match = mark["x"] == (str(item["x" + suffix]) if isinstance(mark["x"], str) else float(item["x" + suffix]))
                except (TypeError, ValueError) as exc:
                    raise Failure("significance_endpoint", f"significance[{index}] has invalid x") from exc
                group = item.get("group" + suffix)
                if x_match and (group is None or mark["group"] == canonical(group)):
                    matches.append(mark)
            ensure(len(matches) == 1, "significance_endpoint", f"significance[{index}] endpoint must match one included mark, got {len(matches)}")
            endpoints.append(matches[0])
        expected_significance[f"chart:significance:{index}"] = (item, endpoints[0], endpoints[1], index)
    significance_nodes = [element for element in root.iter() if "significance-bracket" in (element.get("class") or "").split()]
    report.check("significance_coverage", {element.get("id") for element in significance_nodes} == set(expected_significance) and len(significance_nodes) == len(expected_significance), "Every and only sourced significance annotation must occur once")
    for significance_id, (item, first, second, index) in expected_significance.items():
        candidates = ids.get(significance_id, [])
        if not candidates:
            continue
        element = candidates[0]
        x1 = expected_x(first["x"], chart, model, layout, first["group"], chart["type"] == "bar")
        x2 = expected_x(second["x"], chart, model, layout, second["group"], chart["type"] == "bar")
        y = layout["top"] - 20 - (len(expected_significance) - 1 - index) * 30
        labels = [text_content(child) for child in element.iter() if local(child.tag) == "text"]
        try:
            evidence = json.loads(element.get("data-evidence-refs", ""))
            endpoint_rows = json.loads(element.get("data-endpoint-rows", ""))
        except json.JSONDecodeError:
            evidence = endpoint_rows = None
        report.check(f"significance_label.{index}", element.get("data-label") == item["label"] and item["label"] in labels and evidence == item["evidence_refs"] and endpoint_rows == [first["row"], second["row"]], f"Sourced significance {index} label/evidence/endpoints must remain live and exact; no p-value is inferred")
        report.check(f"significance_geometry.{index}", close(element.get("data-x1"), x1) and close(element.get("data-x2-position"), x2) and close(element.get("data-y"), y), f"Significance {index} bracket must align to actual data marks")
    expected_legends = {f"legend:group:{index}" for index in range(len(model["groups"]))} if chart["group_column"] else set()
    if expected_errors:
        expected_legends.add("legend:error")
    if expected_significance:
        expected_legends.add("legend:significance")
    observed_legends = {key for key in ids if key.startswith("legend:group:") or key in {"legend:error", "legend:significance"}}
    report.check("legend_used_only", observed_legends == expected_legends, f"Legend must derive only from used groups/error/significance; observed {sorted(observed_legends)}, expected {sorted(expected_legends)}")
    if chart["group_column"]:
        for index, group in enumerate(model["groups"]):
            legend = ids.get(f"legend:group:{index}", [])
            valid = len(legend) == 1 and legend[0].get("data-group") == group and legend[0].get("data-fill") == PALETTE[index] and legend[0].get("data-marker") == MARKERS[index]
            if len(legend) == 1:
                valid = valid and any(text_content(child).strip() == group for child in legend[0].iter() if local(child.tag) == "text")
            report.check(f"legend_group.{index}", valid, f"Legend group {group} must have discrete palette, redundant marker, and visible group text")
    summary = text_content(ids["chart:missing-summary"][0]) if len(ids.get("chart:missing-summary", [])) == 1 else ""
    report.check("missing_summary", f"Rows omitted for missing/nonfinite required values: {len(model['omitted'])}" in summary and f"error bars omitted: {len(model['omitted_errors'])}" in summary and f"filtered rows: {model['filtered']}" in summary, "Visible omission summary must match independently counted source rows")


def fallback_exports(record_path: Path, report: Report) -> None:
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except Exception as exc:
        report.failure("export.record.parse", str(exc))
        return
    report.check("export.record.status", isinstance(record, dict) and record.get("status") == "success", "Export record status must be success")
    for index, item in enumerate(record.get("exports", []) if isinstance(record, dict) else []):
        if not isinstance(item, dict):
            report.failure(f"export.entry.{index}", "Export entry must be object")
            continue
        report.check(f"export.status.{index}", item.get("status") == "success", "Export entry must be successful")
        outputs = item.get("outputs", {})
        for kind in ("png", "pdf"):
            details = outputs.get(kind, {}) if isinstance(outputs, dict) else {}
            path = Path(details.get("path", ""))
            report.check(f"export.{kind}.exists.{index}", path.is_file(), f"Missing {kind}: {path}")
            if path.is_file():
                data = path.read_bytes()
                valid = data.startswith(b"\x89PNG\r\n\x1a\n") if kind == "png" else data.startswith(b"%PDF-") and b"%%EOF" in data[-2048:]
                report.check(f"export.{kind}.openable.{index}", valid, f"{kind} basic openability failed")
                report.check(f"export.{kind}.hash.{index}", not details.get("sha256") or digest(path) == details["sha256"], f"{kind} hash mismatch")


def check_exports(record_path: Path, svg_path: Path, report: Report) -> None:
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
        entries = record.get("exports", []) if isinstance(record, dict) else []
        matching = [item for item in entries if isinstance(item, dict) and Path(item.get("svg", "")).resolve() == svg_path.resolve()]
        report.check("export.chart_link", len(matching) == 1 and matching[0].get("svg_sha256") == digest(svg_path), "Export record must contain exactly one entry for this chart.svg and its current hash")
    except Exception as exc:
        report.failure("export.record.parse", f"Cannot independently link export record: {exc}")
        return
    validator_path = Path(__file__).resolve().with_name("validate.py")
    if validator_path.is_file():
        try:
            module_spec = importlib.util.spec_from_file_location("existing_skill_validate", validator_path)
            ensure(module_spec is not None and module_spec.loader is not None, "export.integration", "Cannot create existing validator import spec")
            module = importlib.util.module_from_spec(module_spec)
            module_spec.loader.exec_module(module)
            function = getattr(module, "validate_exports")
            function(record_path, report)
            report.check("export.integration", True, "Used existing validate.py validate_exports")
            return
        except Exception as exc:
            report.failure("export.integration", f"Existing validate_exports failed unexpectedly: {type(exc).__name__}: {exc}")
            return
    fallback_exports(record_path, report)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Independently validate source-data chart SVG readback and optional exports. Structural checks do not prove scientific appropriateness.")
    parser.add_argument("--spec", required=True)
    parser.add_argument("--input", required=True)
    parser.add_argument("--svg", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--export-record")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output = Path(args.output).expanduser().resolve()
    svg_path = Path(args.svg).expanduser().resolve()
    spec_path = Path(args.spec).expanduser().resolve()
    report = Report()
    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        schema_errors = schema_validation_errors(spec, Path(__file__).resolve().parent.parent / "schema" / "chart.schema.json")
        for error in schema_errors:
            report.failure("chart_schema", error)
        if schema_errors:
            raise Failure("chart_schema", f"Chart Schema validation failed with {len(schema_errors)} error(s)")
        chart = checked_spec(spec)
        data_path = source_path(Path(args.input), chart["data_file"])
        table = reread_rows(data_path, chart.get("sheet"))
        model = recompute_model(chart, table)
        check_evidence(spec, chart, Path(args.input), data_path, table)
        report.check("spec_source_recompute", True, f"Independently reread {len(table['rows'])} source rows; {len(model['included'])} included, {len(model['omitted'])} omitted for required missing/nonfinite values")
        report.check("svg_exists", svg_path.is_file(), f"Actual SVG does not exist: {svg_path}")
        if svg_path.is_file():
            validate_svg(svg_path, spec, chart, data_path, model, report)
        if args.export_record:
            check_exports(Path(args.export_record).expanduser().resolve(), svg_path, report)
    except Exception as exc:
        report.failure(exc.check if isinstance(exc, Failure) else "validation_runtime", f"{type(exc).__name__}: {exc}")
    status = "failed" if report.errors else "passed"
    result = {"status": status, "validator": "validate_chart.py", "validator_version": VERSION, "spec": str(spec_path), "input_root": str(Path(args.input).expanduser().resolve()), "svg": str(svg_path), "export_record": str(Path(args.export_record).expanduser().resolve()) if args.export_record else None, "tolerances": {"coordinate_absolute_or_scaled": COORD_TOLERANCE, "source_value_absolute_or_scaled": VALUE_TOLERANCE}, "summary": {"checks": len(report.checks), "errors": len(report.errors), "warnings": len(report.warnings)}, "checks": report.checks, "errors": report.errors, "warnings": report.warnings, "scope": "Independent structural, provenance-resolution, XML/live-text, source-row coverage, numeric geometry/value readback, and optional export file checks only. These checks do not prove scientific appropriateness, statistical validity, source quality, or visual fidelity."}
    try:
        atomic_json(output, result)
    except Exception as exc:
        print(f"ERROR: cannot write validation report {output}: {exc}", file=sys.stderr)
        return 1
    if report.errors:
        print(f"ERROR: chart validation failed with {len(report.errors)} error(s); see {output}", file=sys.stderr)
        return 1
    print(f"Chart readback passed {len(report.checks)} checks; report: {output}")
    print("Scope: structural/source-coordinate checks do not prove scientific appropriateness.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
