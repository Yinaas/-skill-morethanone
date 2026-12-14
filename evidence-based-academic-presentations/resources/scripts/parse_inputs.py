#!/usr/bin/env python3
"""Probe the actual runtime, enumerate real inputs, and write input_manifest.json.

Only Python 3.9+ standard library is required. Optional libraries and executables
are reported as detected, never assumed. File content is not inferred from names.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Iterable


def digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def walk_values(value: Any, prefix: str = "") -> Iterable[tuple[str, Any]]:
    if isinstance(value, dict):
        for key, child in value.items():
            name = f"{prefix}.{key}" if prefix else key
            yield name, child
            yield from walk_values(child, name)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from walk_values(child, f"{prefix}[{index}]")


def resolve_reference(raw: str, roots: list[Path]) -> str | None:
    candidate = Path(raw)
    choices = [candidate] if candidate.is_absolute() else [root / candidate for root in roots]
    for choice in choices:
        if choice.is_file():
            return str(choice.resolve())
    return None


def tool_probe() -> dict[str, Any]:
    executables = ["python3", "pdftotext", "pdfinfo", "pdftoppm", "pdfimages", "soffice", "libreoffice", "fc-list", "fc-match", "chromium", "google-chrome"]
    modules = ["pptx", "fitz", "PIL", "yaml", "jsonschema"]
    return {
        "executables": {name: shutil.which(name) for name in executables},
        "python_modules": {name: importlib.util.find_spec(name) is not None for name in modules},
        "python_version": sys.version.split()[0]
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, default=Path("/input/case.json"))
    parser.add_argument("--task", type=Path, default=Path("/input/task.md"))
    parser.add_argument("--input-root", type=Path, default=Path("/input"))
    parser.add_argument("--resources", type=Path, default=None)
    parser.add_argument("--work", type=Path, default=Path("/app/work"))
    parser.add_argument("--output", type=Path, default=Path("/app/output"))
    args = parser.parse_args()

    case = read_json(args.case)
    if not isinstance(case, dict):
        raise ValueError("case.json must contain an object")
    task_text = args.task.read_text(encoding="utf-8") if args.task.is_file() else ""
    args.work.mkdir(parents=True, exist_ok=True)
    args.output.mkdir(parents=True, exist_ok=True)

    resource_candidates = [args.resources] if args.resources else []
    resource_candidates += [
        args.input_root / "environment/resources.yaml",
        Path("/app/environment/resources.yaml"),
        Path("environment/resources.yaml"),
        Path("/input/resources.yaml")
    ]
    resource_path = next((p for p in resource_candidates if p and p.is_file()), None)
    resource_text = resource_path.read_text(encoding="utf-8") if resource_path else None

    roots = [args.input_root, Path("/app"), Path.cwd()]
    template_refs: list[dict[str, str]] = []
    deck_refs: list[dict[str, str]] = []
    source_refs: list[str] = []
    constraints: dict[str, Any] = {}
    for key, value in walk_values(case):
        lowered = key.lower()
        if isinstance(value, str) and any(token in lowered for token in ["template", "master", "layout_file"]):
            resolved = resolve_reference(value, roots)
            if resolved:
                template_refs.append({"case_field": key, "path": resolved})
        if isinstance(value, str) and any(token in lowered for token in ["start_deck", "starting_deck", "source_deck", "initial_deck"]):
            resolved = resolve_reference(value, roots)
            if resolved:
                deck_refs.append({"case_field": key, "path": resolved})
        if isinstance(value, list) and any(token in lowered for token in ["source_files", "material_files", "materials", "papers", "pdf_files"]):
            for raw in value:
                if isinstance(raw, str):
                    resolved = resolve_reference(raw, roots)
                    if resolved:
                        source_refs.append(resolved)
                elif isinstance(raw, dict):
                    for path_key in ["path", "file", "file_path"]:
                        if isinstance(raw.get(path_key), str):
                            resolved = resolve_reference(raw[path_key], roots)
                            if resolved:
                                source_refs.append(resolved)
        if any(token in lowered for token in ["audience", "duration", "minutes", "slide_count", "page_count", "time_limit"]):
            if not isinstance(value, (dict, list)):
                constraints[key] = value

    excluded = {args.case.resolve(), args.task.resolve()}
    if resource_path:
        excluded.add(resource_path.resolve())
    files = []
    for path in sorted(args.input_root.rglob("*")):
        if not path.is_file() or path.is_symlink() or path.resolve() in excluded:
            continue
        resolved = str(path.resolve())
        role = "source_material" if not source_refs or resolved in source_refs else "unreferenced_input"
        if any(item["path"] == resolved for item in template_refs) or path.suffix.lower() == ".potx":
            role = "template"
        if any(item["path"] == resolved for item in deck_refs):
            role = "starting_deck"
        files.append({
            "path": resolved,
            "relative_path": str(path.relative_to(args.input_root)),
            "suffix": path.suffix.lower(),
            "size_bytes": path.stat().st_size,
            "sha256": digest(path),
            "role": role
        })

    known_paths = {item["path"] for item in files}
    for resolved in sorted(set(source_refs) - known_paths):
        path = Path(resolved)
        try:
            relative_path = str(path.relative_to(args.input_root))
        except ValueError:
            relative_path = None
        files.append({"path": resolved, "relative_path": relative_path, "suffix": path.suffix.lower(), "size_bytes": path.stat().st_size, "sha256": digest(path), "role": "source_material"})

    contract = case.get("output_contract")
    if isinstance(contract, dict) and isinstance(contract.get("properties"), dict):
        contract_fields = list(contract["properties"])
    elif isinstance(contract, dict) and isinstance(contract.get("fields"), dict):
        contract_fields = list(contract["fields"])
    elif isinstance(contract, dict) and isinstance(contract.get("fields"), list):
        contract_fields = [x if isinstance(x, str) else x.get("name") for x in contract["fields"] if isinstance(x, (str, dict))]
    elif isinstance(contract, list):
        contract_fields = [x if isinstance(x, str) else x.get("name") for x in contract if isinstance(x, (str, dict))]
    elif isinstance(contract, dict):
        contract_fields = [k for k in contract if k not in {"description", "title", "type", "required"}]
    else:
        contract_fields = []

    manifest = {
        "schema_version": "1.0",
        "case_id": str(case.get("case_id", case.get("id", "UNKNOWN_CASE_ID"))),
        "case_path": str(args.case.resolve()),
        "task_path": str(args.task.resolve()) if args.task.is_file() else None,
        "task_read_status": "read" if args.task.is_file() else "missing",
        "task_character_count": len(task_text),
        "output_contract_fields": contract_fields,
        "explicit_constraints": constraints,
        "template_references": template_refs,
        "starting_deck_references": deck_refs,
        "resources_yaml": {
            "path": str(resource_path.resolve()) if resource_path else None,
            "status": "read" if resource_path else "not_found",
            "sha256": digest(resource_path) if resource_path else None,
            "line_count": len(resource_text.splitlines()) if resource_text is not None else 0
        },
        "tools": tool_probe(),
        "files": files,
        "warnings": ([] if resource_path else [{"kind": "runtime_failure", "description": "environment/resources.yaml was not found at probed paths; tool selection is based on actual executable/module probes only."}])
    }
    destination = args.work / "input_manifest.json"
    destination.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"manifest": str(destination), "file_count": len(files), "templates": len(template_refs), "starting_decks": len(deck_refs), "resources_yaml": manifest["resources_yaml"]["status"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"parse_inputs.py: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(2)
