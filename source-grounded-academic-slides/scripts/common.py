#!/usr/bin/env python3
"""Shared deterministic helpers. Standard library only."""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Iterable

WORK = Path("/app/work")
OUTPUT = Path("/app/output")
INPUT = Path("/input")


def utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


def read_json(path: str | Path, default: Any = None) -> Any:
    p = Path(path)
    if not p.exists():
        return default
    with p.open("r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path: str | Path, data: Any) -> None:
    """Write stable, reviewable JSON atomically; key order is deterministic."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=p.name + ".", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
        os.replace(tmp, p)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def write_text(path: str | Path, text: str) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text.rstrip() + "\n", encoding="utf-8")


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def file_record(path: str | Path, role: str = "source") -> dict[str, Any]:
    p = Path(path).resolve()
    return {
        "path": str(p),
        "name": p.name,
        "role": role,
        "bytes": p.stat().st_size,
        "sha256": sha256_file(p),
    }


def compact(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def exact_excerpt(text: Any, limit: int = 320) -> str:
    """Return a verbatim substring after whitespace normalization, never a paraphrase."""
    value = compact(text)
    if len(value) <= limit:
        return value
    cut = value[:limit]
    boundaries = [cut.rfind(mark) for mark in ("。", ". ", "; ", "；", "! ", "? ")]
    boundary = max(boundaries)
    if boundary >= max(40, limit // 2):
        return cut[: boundary + 1].strip()
    return cut.rstrip()


def sentence_excerpt(text: Any, limit: int = 160) -> str:
    value = compact(text)
    if len(value) <= limit:
        return value
    units = re.split(r"(?<=[。！？!?])\s+|(?<=[.!?])\s+", value)
    chosen: list[str] = []
    size = 0
    for unit in units:
        if not unit:
            continue
        if chosen and size + len(unit) + 1 > limit:
            break
        if not chosen and len(unit) > limit:
            return unit[:limit].rstrip()
        chosen.append(unit)
        size += len(unit) + 1
    return " ".join(chosen).strip()


def issue(code: str, message: str, **details: Any) -> dict[str, Any]:
    item: dict[str, Any] = {"code": code, "message": message}
    if details:
        item["details"] = details
    return item


def merge_issues(*groups: Any) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for group in groups:
        if not group:
            continue
        values = group if isinstance(group, list) else [group]
        for value in values:
            if isinstance(value, str):
                value = issue("unspecified", value)
            if not isinstance(value, dict):
                continue
            key = json.dumps(value, ensure_ascii=False, sort_keys=True)
            if key not in seen:
                seen.add(key)
                result.append(value)
    return result


def deep_items(value: Any, prefix: str = "") -> Iterable[tuple[str, Any]]:
    if isinstance(value, dict):
        for key, item in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            yield path, item
            yield from deep_items(item, path)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from deep_items(item, f"{prefix}[{index}]")


def first_value(case: dict[str, Any], names: set[str]) -> Any:
    for path, value in deep_items(case):
        key = re.sub(r".*\.", "", path)
        key = re.sub(r"\[\d+\]$", "", key)
        if key.lower() in names and value not in (None, "", [], {}):
            return value
    return None


def contract_fields(contract: Any) -> list[str]:
    """Extract top-level result fields from common JSON-schema and list notations."""
    if isinstance(contract, list):
        result = []
        for item in contract:
            if isinstance(item, str):
                result.append(item)
            elif isinstance(item, dict) and isinstance(item.get("name"), str):
                result.append(item["name"])
        return list(dict.fromkeys(result))
    if not isinstance(contract, dict):
        return []
    if isinstance(contract.get("properties"), dict):
        return list(contract["properties"].keys())
    for key in ("fields", "outputs", "required_fields"):
        value = contract.get(key)
        if isinstance(value, list):
            return contract_fields(value)
        if isinstance(value, dict):
            return list(value.keys())
    ignored = {
        "$schema", "$id", "title", "description", "type", "required",
        "additionalProperties", "definitions", "$defs", "examples", "version",
    }
    return [key for key in contract if key not in ignored]


def relative_output(path: str | Path) -> str:
    p = Path(path).resolve()
    try:
        return str(p.relative_to(OUTPUT.resolve()))
    except ValueError:
        return str(p)


def stable_seed(case_id: str) -> int:
    """A fixed derived seed for any optional plotting library; no wall-clock randomness."""
    return int(hashlib.sha256(case_id.encode("utf-8")).hexdigest()[:8], 16)


def slide_count_policy(constraints: dict[str, Any], slides: list[Any]) -> dict[str, Any]:
    """Apply exact/max and backup-page semantics without conflating page classes."""
    total = len(slides)
    backup = sum(
        isinstance(slide, dict) and (
            slide.get("page_class") == "backup" or slide.get("role") == "backup"
        ) for slide in slides
    )
    core = total - backup
    included = constraints.get("backup_slides_count_toward_limit")
    # Unknown policy is conservatively counted toward the cap and must already
    # be disclosed by parse_case when backup pages are requested.
    assessed = core if included is False else total
    limit = constraints.get("slide_limit")
    exact = constraints.get("exact_slide_count")
    errors: list[dict[str, Any]] = []
    if isinstance(limit, int) and assessed > limit:
        errors.append(issue("slide_limit", "Assessed pages exceed the hard slide limit.", assessed=assessed, total=total, backup=backup, limit=limit))
    if isinstance(exact, int) and assessed != exact:
        errors.append(issue("exact_slide_count", "The case requires an exact assessed-page count.", assessed=assessed, exact=exact, total=total, backup=backup))
    expected_backup = constraints.get("backup_slide_count")
    if isinstance(expected_backup, int) and backup != expected_backup:
        errors.append(issue("backup_slide_count", "Planned backup-page count differs from the case contract.", planned=backup, required=expected_backup))
    return {
        "total_count": total, "core_count": core, "backup_count": backup,
        "assessed_count": assessed, "slide_limit": limit, "exact_slide_count": exact,
        "backup_slides_count_toward_limit": included,
        "conservative_unknown_backup_policy": included is None,
        "compliant": not errors, "errors": errors,
    }
