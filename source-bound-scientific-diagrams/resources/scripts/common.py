#!/usr/bin/env python3
"""Shared, dependency-light helpers. No scientific content is inferred here."""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Any

SKILL_ROOT = Path(__file__).resolve().parents[2]


def load_json(path: str | Path) -> Any:
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def atomic_write_text(path: str | Path, text: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def save_json(path: str | Path, value: Any) -> None:
    atomic_write_text(path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def find_tool(*names: str) -> str | None:
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


def run_command(command: list[str], timeout: int = 120) -> dict[str, Any]:
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
        return {
            "command": command,
            "returncode": completed.returncode,
            "stdout": completed.stdout[-12000:],
            "stderr": completed.stderr[-12000:],
        }
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"command": command, "returncode": None, "stdout": "", "stderr": str(exc)}


def discover_font(requested: str = "") -> dict[str, Any]:
    """Return a discovered family; absence is explicit and never treated as success."""
    fc_match = find_tool("fc-match")
    fc_list = find_tool("fc-list")
    candidates = [requested] if requested else []
    candidates += ["Noto Sans CJK SC", "Source Han Sans SC", "WenQuanYi Zen Hei", "DejaVu Sans"]
    selected = ""
    match_output = ""
    if fc_match:
        for candidate in candidates:
            result = run_command([fc_match, "-f", "%{family}\n", candidate])
            family = result["stdout"].strip().split(",")[0]
            if result["returncode"] == 0 and family:
                selected, match_output = family, result["stdout"].strip()
                break
    zh_families: list[str] = []
    if fc_list:
        result = run_command([fc_list, ":lang=zh", "family"])
        if result["returncode"] == 0:
            zh_families = sorted({line.strip() for line in result["stdout"].splitlines() if line.strip()})
    if not selected:
        selected = zh_families[0].split(",")[0] if zh_families else "sans-serif"
    cjk_evidence = bool(zh_families) or any(token in match_output.lower() for token in ("cjk", "han", "wenquanyi"))
    return {
        "requested": requested or None,
        "family": selected,
        "font_discovery_tool": bool(fc_match or fc_list),
        "cjk_font_evidence": cjk_evidence,
        "available_zh_families": zh_families[:30],
        "status": "pass" if cjk_evidence else "warning",
        "message": "CJK-capable font discovered" if cjk_evidence else "No CJK-capable font was proven; inspect preview for missing glyphs",
    }


def flatten_sources(ir: dict[str, Any]) -> list[dict[str, Any]]:
    sources: list[dict[str, Any]] = []
    collections = ("entities", "connections", "steps", "flows", "legend", "data_mappings")
    for collection in collections:
        for item in ir.get(collection, []):
            ref = item.get("source_ref")
            if ref:
                sources.append({"element_type": collection, "element_id": item.get("id"), **copy.deepcopy(ref)})
            for point in item.get("data", []):
                if point.get("source_ref"):
                    sources.append({"element_type": "data_points", "element_id": f"{item.get('id')}:{point.get('label')}", **copy.deepcopy(point["source_ref"])})
    return sources


def output_contract_fields(contract: Any) -> list[str]:
    """Extract declared field names without discarding the original contract."""
    if isinstance(contract, list):
        return [str(item) for item in contract]
    if not isinstance(contract, dict):
        return []
    if isinstance(contract.get("fields"), dict):
        return list(contract["fields"])
    if isinstance(contract.get("fields"), list):
        names = []
        for item in contract["fields"]:
            if isinstance(item, str):
                names.append(item)
            elif isinstance(item, dict) and isinstance(item.get("name"), str):
                names.append(item["name"])
        return names
    if isinstance(contract.get("properties"), dict):
        return list(contract["properties"])
    metadata = {"description", "title", "type", "required", "$schema", "additionalProperties"}
    return [key for key in contract if key not in metadata]


def empty_contract_value(spec: Any) -> Any:
    if isinstance(spec, dict):
        if "default" in spec:
            return copy.deepcopy(spec["default"])
        value_type = spec.get("type")
        if value_type == "array":
            return []
        if value_type == "object":
            return {}
        if value_type == "boolean":
            return False
        if value_type == "number":
            return None
    return ""


def initialize_contract_result(case: dict[str, Any]) -> dict[str, Any]:
    contract = copy.deepcopy(case.get("output_contract", {}))
    result: dict[str, Any] = {
        "case_id": str(case.get("case_id", case.get("id", "unknown"))),
        "status": "failed",
        "reason": "Pipeline initialized; no completed result yet",
        "output_contract": contract,
        "primary_results": {},
        "sources": [],
        "uncertainty": [],
        "change_records": [],
        "export_checks": {},
    }
    fields = output_contract_fields(contract)
    specs = contract.get("fields", contract.get("properties", contract)) if isinstance(contract, dict) else {}
    for field in fields:
        if field not in result:
            result[field] = empty_contract_value(specs.get(field) if isinstance(specs, dict) else None)
    return result


def merge_missing(target: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    for key, value in defaults.items():
        if key not in target:
            target[key] = copy.deepcopy(value)
        elif isinstance(target[key], dict) and isinstance(value, dict):
            merge_missing(target[key], value)
    return target
