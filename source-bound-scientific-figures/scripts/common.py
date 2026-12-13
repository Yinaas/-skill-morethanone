#!/usr/bin/env python3
"""Shared deterministic I/O and source-reference helpers."""
from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterable, List

SCHEMA_VERSION = "1.0.0"


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_json(path: str | Path) -> Any:
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def atomic_write_json(path: str | Path, value: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=target.name + ".", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
        os.replace(temporary, target)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def write_text_atomic(path: str | Path, text: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=target.name + ".", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(temporary, target)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def finite_number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def dataset_by_id(data: Dict[str, Any], dataset_id: str) -> Dict[str, Any]:
    for dataset in data.get("datasets", []):
        if dataset.get("id") == dataset_id:
            return dataset
    raise KeyError(f"Unknown dataset_id: {dataset_id}")


def row_by_number(dataset: Dict[str, Any], row_number: int) -> Dict[str, Any]:
    for row in dataset.get("rows", []):
        if int(row.get("__row__", -1)) == int(row_number):
            return row
    raise KeyError(
        f"Row {row_number} is absent from {dataset.get('id')} "
        f"({dataset.get('source', {}).get('path')}, table {dataset.get('table')})"
    )


def source_for_cell(data: Dict[str, Any], dataset_id: str, column: str, row: int) -> Dict[str, Any]:
    dataset = dataset_by_id(data, dataset_id)
    source = dict(dataset.get("source", {}))
    source.update({"dataset_id": dataset_id, "table": dataset.get("table"), "column": column, "row": int(row)})
    return source


def cell_value(data: Dict[str, Any], dataset_id: str, column: str, row: int) -> Any:
    dataset = dataset_by_id(data, dataset_id)
    if column not in dataset.get("columns", []):
        raise KeyError(f"Column {column!r} is absent from dataset {dataset_id}")
    record = row_by_number(dataset, row)
    if column not in record:
        raise KeyError(f"Cell {dataset_id}!{column}@{row} is missing")
    return record[column]


def source_key(source: Dict[str, Any]) -> str:
    fields = [
        source.get("path", ""), source.get("table", ""), source.get("row", ""),
        source.get("column", ""), source.get("page", ""), source.get("region", ""),
        source.get("element_id", ""),
    ]
    return "::".join(str(item) for item in fields)


def relative_path(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path.resolve())


def unique_strings(items: Iterable[Any]) -> List[str]:
    result: List[str] = []
    seen = set()
    for item in items:
        text = str(item)
        if text not in seen:
            seen.add(text)
            result.append(text)
    return result
