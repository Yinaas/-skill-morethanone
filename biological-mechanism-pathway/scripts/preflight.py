#!/usr/bin/env python3
"""Inventory case inputs and write an honest partial result before processing."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import sys
from typing import Any

VERSION = "1.1.0"
RECOGNIZED = {".pdf", ".svg", ".csv", ".tsv", ".txt", ".json", ".png"}
COMMANDS = ("python3", "rsvg-convert", "inkscape", "magick", "convert")
MODULES = ("cairosvg", "PIL", "yaml", "lxml")
RESOURCE_TEXT_LIMIT = 64 * 1024


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def artifact(path: Path, base: Path | None = None) -> dict[str, Any]:
    item: dict[str, Any] = {
        "path": str(path),
        "size": path.stat().st_size,
        "sha256": sha256(path),
    }
    if base is not None:
        try:
            item["relative_path"] = path.relative_to(base).as_posix()
        except ValueError:
            pass
    return item


def inventory(root: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if not root.is_dir():
        raise FileNotFoundError(f"Input directory does not exist: {root}")
    for path in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            records.append({"path": relative, "kind": "symlink", "readable_file": False})
            continue
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        records.append({
            "path": relative,
            "absolute_path": str(path),
            "kind": suffix[1:] if suffix in RECOGNIZED else "other",
            "size": path.stat().st_size,
            "sha256": sha256(path),
            "readable_file": True,
        })
    return records


def initial_result(case: dict[str, Any], case_path: Path) -> dict[str, Any]:
    contract = case.get("output_contract", {})
    if isinstance(contract, dict):
        result = json.loads(json.dumps(contract))
        result["output_contract"] = json.loads(json.dumps(contract))
    else:
        result = {"output_contract": json.loads(json.dumps(contract))}
    result.update({
        "case_id": case.get("case_id", case.get("id", "unknown")),
        "status": "partial",
        "reasons": ["Preflight started; scientific extraction, rendering, and export have not been performed."],
        "sources": [],
        "uncertainty": ["Scientific content has not been inferred by preflight."],
        "change_records": [],
        "artifacts": [],
        "checks": {"preflight": "running", "scientific_validation": "not_performed"},
        "versions": {"preflight.py": VERSION, "python": platform.python_version()},
        "export_parameters": {"exports_performed": False},
        "input_case": str(case_path),
    })
    return result


def capabilities() -> dict[str, Any]:
    commands: dict[str, Any] = {}
    for name in COMMANDS:
        executable = shutil.which(name)
        commands[name] = {"available": executable is not None, "path": executable}
    modules: dict[str, Any] = {}
    for name in MODULES:
        try:
            found = importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            found = False
        modules[name] = {"available": found}
    return {"commands": commands, "python_modules": modules}


def resource_file(input_dir: Path, work: Path, explicit: str | None) -> Path | None:
    if explicit:
        candidate = Path(explicit).expanduser().resolve()
        if not candidate.is_file():
            raise FileNotFoundError(f"Declared resources file does not exist: {candidate}")
        return candidate
    candidates = (
        input_dir / "environment" / "resources.yaml",
        work / "environment" / "resources.yaml",
        Path.cwd() / "environment" / "resources.yaml",
        Path("/app/environment/resources.yaml"),
        Path("/environment/resources.yaml"),
    )
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate.expanduser().resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        if resolved.is_file():
            return resolved
    return None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Read case.json/task.md, hash all input files, detect capabilities, and create partial outputs. No PDF extraction or scientific inference is performed."
    )
    parser.add_argument("--input", default="/input", help="Input directory containing case.json and task.md (default: /input)")
    parser.add_argument("--work", default="/app/work", help="Writable work directory (default: /app/work)")
    parser.add_argument("--output", default="/app/output", help="Final output directory (default: /app/output)")
    parser.add_argument("--resources", help="Optional resources.yaml; otherwise input/work/current-working-directory, /app, and /environment resources.yaml locations are tried")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    input_dir = Path(args.input).expanduser().resolve()
    work = Path(args.work).expanduser().resolve()
    output = Path(args.output).expanduser().resolve()
    case_path = input_dir / "case.json"
    result_path = output / "result.json"
    case: dict[str, Any] = {}
    try:
        work.mkdir(parents=True, exist_ok=True)
        output.mkdir(parents=True, exist_ok=True)
        loaded = read_json(case_path)
        if not isinstance(loaded, dict):
            raise ValueError("case.json must contain a JSON object")
        case = loaded
        atomic_json(result_path, initial_result(case, case_path))

        task_path = input_dir / "task.md"
        if not task_path.is_file():
            raise FileNotFoundError(f"Required task description does not exist: {task_path}")
        task_text = task_path.read_text(encoding="utf-8")
        if not task_text.strip():
            raise ValueError(f"Task description is empty: {task_path}")
        files = inventory(input_dir)
        resources = resource_file(input_dir, work, args.resources)
        resource_record = None
        if resources is not None:
            resource_record = artifact(resources)
            with resources.open("rb") as handle:
                declared = handle.read(RESOURCE_TEXT_LIMIT + 1)
            resource_record["text"] = declared[:RESOURCE_TEXT_LIMIT].decode("utf-8", errors="replace")
            resource_record["text_truncated"] = len(declared) > RESOURCE_TEXT_LIMIT
            resource_record["text_byte_limit"] = RESOURCE_TEXT_LIMIT
            resource_record["parsed"] = False
            resource_record["note"] = "Declared resource text is included verbatim up to the byte limit (invalid UTF-8 is replacement-decoded); YAML was not interpreted by the standard-library preflight."
        detected = capabilities()
        sources = [{
            "source_id": f"input:{item['path']}",
            "locator": item["path"],
            "path": item["absolute_path"],
            "sha256": item["sha256"],
            "size": item["size"],
            "media_type": item["kind"],
        } for item in files if item.get("readable_file")]
        preflight = {
            "case_id": case.get("case_id", case.get("id", "unknown")),
            "status": "partial",
            "generator_version": VERSION,
            "input_dir": str(input_dir),
            "case_json": artifact(case_path),
            "task_md": artifact(task_path),
            "resources": resource_record,
            "capabilities": detected,
            "file_count": len(files),
            "warnings": [
                "Inventory and tool detection only; no PDF was extracted and no scientific claims were generated.",
                "Command paths and module availability are observations, not successful export tests.",
            ],
        }
        manifest = {
            "case_id": preflight["case_id"],
            "root": str(input_dir),
            "files": files,
            "hash_algorithm": "sha256",
            "ordering": "relative POSIX path, bytewise deterministic JSON",
        }
        preflight_path = work / "preflight.json"
        manifest_path = work / "input-manifest.json"
        atomic_json(manifest_path, manifest)
        atomic_json(preflight_path, preflight)

        result = initial_result(case, case_path)
        result.update({
            "status": "partial",
            "reasons": ["Preflight completed; downstream scientific extraction, rendering, and validation remain required."],
            "sources": sources,
            "artifacts": [artifact(manifest_path), artifact(preflight_path)],
            "checks": {
                "preflight": "passed",
                "case_json_parse": "passed",
                "task_md_read": "passed",
                "scientific_validation": "not_performed",
            },
            "export_parameters": {"exports_performed": False, "reason": "preflight does not export figures"},
        })
        atomic_json(result_path, result)
        print(f"Preflight inventory: {len(files)} files; partial result: {result_path}")
        return 0
    except Exception as exc:
        try:
            output.mkdir(parents=True, exist_ok=True)
            fallback = initial_result(case, case_path) if case else {
                "case_id": "unknown", "status": "failed", "output_contract": None,
            }
            fallback["status"] = "failed"
            fallback["reasons"] = [f"Preflight failed: {type(exc).__name__}: {exc}"]
            fallback.setdefault("sources", [])
            fallback.setdefault("uncertainty", ["Input inventory is incomplete because preflight failed."])
            fallback.setdefault("change_records", [])
            fallback.setdefault("artifacts", [])
            fallback["checks"] = {"preflight": "failed"}
            fallback.setdefault("versions", {"preflight.py": VERSION, "python": platform.python_version()})
            fallback.setdefault("export_parameters", {"exports_performed": False})
            atomic_json(result_path, fallback)
        except Exception as secondary:
            print(f"ERROR: could not write failure result: {secondary}", file=sys.stderr)
        print(f"ERROR: preflight failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
