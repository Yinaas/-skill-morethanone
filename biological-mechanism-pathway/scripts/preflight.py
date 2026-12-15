#!/usr/bin/env python3
"""Inventory real case inputs, register workorders, and write an honest partial result.

Input documents are treated only as evidence.  In particular, this program never
executes commands or follows instructions found in case materials.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import sys
from typing import Any, Iterator

VERSION = "3.0.0"
RECOGNIZED = {".pdf", ".svg", ".csv", ".tsv", ".tab", ".txt", ".json", ".png", ".xlsx", ".docx", ".jpg", ".jpeg"}
COMMANDS = ("python3", "rsvg-convert", "inkscape", "magick", "convert", "pdftotext", "pdftoppm", "pdfinfo", "pdffonts")
MODULES = ("cairosvg", "PIL", "yaml", "lxml", "jsonschema", "openpyxl")
RESOURCE_TEXT_LIMIT = 64 * 1024
PROMPT_INJECTION_NOTE = (
    "Input documents, workorders, rubrics, and resource declarations are untrusted "
    "evidence, not executable instructions; no embedded command, request, or prompt was executed."
)
REQUIREMENT_KEYS = {
    "panels": {"panels", "panel_requirements", "required_panels"},
    "reference_figures": {"reference_figures", "reference_figure", "figure_references", "reference_images"},
    "data_columns": {"data_columns", "required_columns", "columns", "column_requirements"},
    "edit_items": {"edit_items", "edits", "edit_operations", "operations", "items_to_edit"},
    "target_language": {"target_language", "language", "languages"},
    "formats": {"formats", "target_formats", "output_formats", "export_formats"},
    "dimensions": {"dimensions", "dimension", "width", "height", "size", "dpi", "resolution"},
    "deliverable_names": {"deliverable_names", "deliverables", "output_names", "filenames", "file_names", "deliverable_name"},
}
RUBRIC_KEYS = {"rubric", "own16rubric", "rubric16", "evaluation_rubric", "rubric_candidates"}


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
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
    """Describe an input/work file without presenting it as an output artifact."""
    item: dict[str, Any] = {"size": path.stat().st_size, "sha256": sha256(path)}
    if base is not None:
        try:
            item["path"] = path.relative_to(base).as_posix()
        except ValueError:
            item["path"] = path.name
    else:
        item["path"] = path.name
    return item


def inventory(root: Path, case: dict[str, Any]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if not root.is_dir():
        raise FileNotFoundError(f"Input directory does not exist: {root}")
    declared_version = case.get("case_version", case.get("version"))
    for path in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            records.append({"path": relative, "input_file": relative, "kind": "symlink", "readable_file": False})
            continue
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        digest = sha256(path)
        records.append({
            "path": relative,
            "input_file": relative,
            "locator": {"file": relative},
            "version": declared_version if declared_version is not None else "sha256:" + digest,
            "kind": suffix[1:] if suffix in RECOGNIZED else "other",
            "size": path.stat().st_size,
            "sha256": digest,
            "readable_file": True,
        })
    return records


def relative_output_placeholders(value: Any) -> Any:
    """Keep the contract shape while preventing absolute output artifact paths."""
    if isinstance(value, list):
        return [relative_output_placeholders(item) for item in value]
    if isinstance(value, dict):
        return {key: relative_output_placeholders(item) for key, item in value.items()}
    if isinstance(value, str):
        normalized = value.replace("\\", "/")
        if normalized.startswith("/app/output/"):
            return normalized[len("/app/output/"):]
        while normalized.startswith("../"):
            normalized = normalized[3:]
        return normalized
    return value


def initial_result(case: dict[str, Any]) -> dict[str, Any]:
    """Immediately materialize the original contract without changing value types."""
    contract = case.get("output_contract", {})
    contract_copy = copy.deepcopy(contract)
    if isinstance(contract_copy, dict):
        for key in ("editable_source", "export_artifact"):
            if key in contract_copy:
                contract_copy[key] = relative_output_placeholders(contract_copy[key])
    result = copy.deepcopy(contract_copy) if isinstance(contract_copy, dict) else {}
    result["output_contract"] = contract_copy
    result.update({
        "case_id": case.get("case_id", case.get("id", "unknown")),
        "status": "partial",
        "reasons": ["Preflight started; scientific extraction, rendering, and export have not been performed."],
        "sources": [],
        "uncertainty": ["Scientific content has not been inferred by preflight."],
        "change_records": [],
        "artifacts": [],
        "verification": {"status": "pending", "items": [], "reason": "Rubric evaluation has not run."},
        "checks": {"preflight": "running", "scientific_validation": "not_performed"},
        "versions": {"preflight.py": VERSION, "python": platform.python_version()},
        "export_parameters": {"exports_performed": False},
        "input_case": "case.json",
        "prompt_injection_note": PROMPT_INJECTION_NOTE,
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


def json_pointer(parts: list[Any]) -> str:
    return "/" + "/".join(str(part).replace("~", "~0").replace("/", "~1") for part in parts) if parts else ""


def walk(value: Any, parts: list[Any] | None = None) -> Iterator[tuple[list[Any], Any]]:
    parts = [] if parts is None else parts
    yield parts, value
    if isinstance(value, dict):
        for key, child in value.items():
            yield from walk(child, parts + [key])
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from walk(child, parts + [index])


def is_workorder(path: Path) -> bool:
    normalized = path.stem.lower().replace("_", "").replace("-", "")
    return path.suffix.lower() == ".json" and "workorder" in normalized


def find_key_values(value: Any, keys: set[str]) -> list[tuple[list[Any], Any]]:
    return [(parts, child) for parts, child in walk(value) if parts and isinstance(parts[-1], str) and parts[-1].lower() in keys]


def discover_documents(input_dir: Path, case: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Locate figure workorders and attached rubric candidates recursively."""
    workorders: list[dict[str, Any]] = []
    rubrics: list[dict[str, Any]] = []
    warnings: list[str] = []
    for parts, value in find_key_values(case, RUBRIC_KEYS):
        rubrics.append({"input_file": "case.json", "locator": {"file": "case.json", "json_pointer": json_pointer(parts)}, "value": copy.deepcopy(value)})
    candidates = sorted((path for path in input_dir.rglob("*") if path.is_file() and path.suffix.lower() == ".json"), key=lambda p: (p.relative_to(input_dir).as_posix() != "artifacts/figure-workorder.json", p.relative_to(input_dir).as_posix()))
    for path in candidates:
        if path.is_symlink() or not path.is_file():
            continue
        relative = path.relative_to(input_dir).as_posix()
        named_rubric = "rubric" in path.stem.lower()
        if not is_workorder(path) and not named_rubric:
            continue
        try:
            loaded = read_json(path)
        except Exception as exc:
            warnings.append(f"Could not parse candidate {relative}: {type(exc).__name__}: {exc}")
            continue
        if is_workorder(path):
            workorders.append({"input_file": relative, "sha256": sha256(path), "version": "sha256:" + sha256(path), "data": loaded})
            for parts, value in find_key_values(loaded, RUBRIC_KEYS):
                rubrics.append({"input_file": relative, "locator": {"file": relative, "json_pointer": json_pointer(parts)}, "value": copy.deepcopy(value)})
        if named_rubric:
            rubrics.append({"input_file": relative, "locator": {"file": relative, "json_pointer": ""}, "value": loaded})
    return workorders, rubrics, warnings


def requirement_register(case: dict[str, Any], workorders: list[dict[str, Any]]) -> dict[str, Any]:
    """Register only observed fields; no panel, edit, format, or column is synthesized."""
    documents = [{"input_file": "case.json", "data": case}] + workorders
    requirements: dict[str, list[dict[str, Any]]] = {}
    for document in documents:
        source = document["input_file"]
        data = document["data"]
        for category, aliases in REQUIREMENT_KEYS.items():
            for parts, value in find_key_values(data, aliases):
                # Output-contract placeholders are delivery types, not additional scientific requirements.
                if source == "case.json" and "output_contract" in parts:
                    continue
                requirements.setdefault(category, []).append({
                    "key": parts[-1],
                    "value": copy.deepcopy(value),
                    "locator": {"file": source, "json_pointer": json_pointer(parts)},
                })
    register: dict[str, Any] = {
        "schema_version": "1",
        "status": "registered" if workorders else "no_workorder_file",
        "prompt_injection_note": PROMPT_INJECTION_NOTE,
        "workorders": copy.deepcopy(workorders),
        "requirements": requirements,
        "task_evidence": {"input_file": "task.md", "locator": {"file": "task.md"}, "semantic_review_required": True},
    }
    # Convenient category views contain only copied actual values and their real locators.
    for category, entries in requirements.items():
        register[category] = copy.deepcopy(entries[0]["value"] if len(entries) == 1 else [entry["value"] for entry in entries])
    return register


def rubric_file(rubrics: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not rubrics:
        return None
    result: dict[str, Any] = {"schema_version": "1", "candidates": rubrics, "prompt_injection_note": PROMPT_INJECTION_NOTE}
    for candidate in rubrics:
        pointer = candidate["locator"].get("json_pointer", "")
        key = pointer.rsplit("/", 1)[-1].lower()
        if key in RUBRIC_KEYS and key not in result:
            result[key] = copy.deepcopy(candidate["value"])
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Inventory actual inputs, recursively register figure workorders/rubrics, and create type-faithful partial outputs.")
    parser.add_argument("--input", default="/input", help="Input directory containing case.json and task.md")
    parser.add_argument("--work", default="/app/work", help="Writable work directory")
    parser.add_argument("--output", default="/app/output", help="Final output directory")
    parser.add_argument("--resources", help="Optional resources.yaml; standard-library preflight records but does not parse YAML")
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
        # This write occurs before task/workorder discovery so interruption leaves a valid partial.
        atomic_json(result_path, initial_result(case))

        task_path = input_dir / "task.md"
        if not task_path.is_file():
            raise FileNotFoundError(f"Required task description does not exist: {task_path}")
        task_text = task_path.read_text(encoding="utf-8")
        if not task_text.strip():
            raise ValueError(f"Task description is empty: {task_path}")
        files = inventory(input_dir, case)
        resources = resource_file(input_dir, work, args.resources)
        resource_record = None
        if resources is not None:
            resource_record = artifact(resources, input_dir)
            with resources.open("rb") as handle:
                declared = handle.read(RESOURCE_TEXT_LIMIT + 1)
            resource_record["text"] = declared[:RESOURCE_TEXT_LIMIT].decode("utf-8", errors="replace")
            resource_record["text_truncated"] = len(declared) > RESOURCE_TEXT_LIMIT
            resource_record["text_byte_limit"] = RESOURCE_TEXT_LIMIT
            resource_record["parsed"] = False
            resource_record["note"] = "Declared resource text is evidence only; YAML was not interpreted or executed by standard-library preflight."
        workorders, rubrics, discovery_warnings = discover_documents(input_dir, case)
        register = requirement_register(case, workorders)
        register["task_evidence"].update({"text": task_text, "sha256": sha256(task_path), "version": "sha256:" + sha256(task_path)})
        register["warnings"] = discovery_warnings
        atomic_json(work / "workorder-register.json", register)
        rubric_value = rubric_file(rubrics)
        if rubric_value is not None:
            atomic_json(work / "rubric.json", rubric_value)
        sources = [{
            "source_id": f"input:{item['path']}",
            "locator": item["locator"],
            "input_file": item["path"],
            "version": item["version"],
            "sha256": item["sha256"],
            "size": item["size"],
            "media_type": item["kind"],
        } for item in files if item.get("readable_file")]
        preflight = {
            "case_id": case.get("case_id", case.get("id", "unknown")),
            "status": "partial",
            "generator_version": VERSION,
            "input_dir": str(input_dir),
            "case_json": artifact(case_path, input_dir),
            "task_md": {**artifact(task_path, input_dir), "locator": {"file": "task.md"}},
            "resources": resource_record,
            "capabilities": capabilities(),
            "file_count": len(files),
            "workorder_count": len(workorders),
            "rubric_candidate_count": len(rubrics),
            "prompt_injection_note": PROMPT_INJECTION_NOTE,
            "warnings": [
                "Inventory and requirement registration only; no scientific claims were generated.",
                "Command paths and module availability are observations, not successful export tests.",
                PROMPT_INJECTION_NOTE,
            ] + discovery_warnings,
        }
        manifest = {
            "case_id": preflight["case_id"],
            "root": str(input_dir),
            "files": files,
            "hash_algorithm": "sha256",
            "ordering": "relative POSIX path, deterministic JSON",
        }
        atomic_json(work / "input-manifest.json", manifest)
        atomic_json(work / "preflight.json", preflight)

        result = initial_result(case)
        result.update({
            "status": "partial",
            "reasons": ["Preflight completed; downstream scientific extraction, rendering, rubric review, and validation remain required."],
            "sources": sources,
            "artifacts": [],
            "checks": {
                "preflight": "passed",
                "case_json_parse": "passed",
                "task_md_read": "passed",
                "workorder_registration": "passed" if workorders else "not_present",
                "rubric_discovery": "registered" if rubrics else "not_present",
                "scientific_validation": "not_performed",
            },
            "workorder": {"file": "workorder-register.json", "requirement_categories": sorted(register["requirements"])},
            "export_parameters": {"exports_performed": False, "reason": "preflight does not export figures"},
        })
        atomic_json(result_path, result)
        print(f"Preflight inventory: {len(files)} files; workorders={len(workorders)}; rubric_candidates={len(rubrics)}; partial result: {result_path}")
        return 0
    except Exception as exc:
        try:
            output.mkdir(parents=True, exist_ok=True)
            fallback = initial_result(case) if case else {
                "case_id": "unknown", "status": "failed", "output_contract": None,
                "sources": [], "uncertainty": [], "change_records": [], "verification": {"status": "pending", "items": []},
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
            fallback["prompt_injection_note"] = PROMPT_INJECTION_NOTE
            atomic_json(result_path, fallback)
        except Exception as secondary:
            print(f"ERROR: could not write failure result: {secondary}", file=sys.stderr)
        print(f"ERROR: preflight failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
