#!/usr/bin/env python3
"""Finalize result.json from real artifacts/checks while preserving the input contract."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import platform
import sys
from typing import Any

VERSION = "1.0.0"


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    text = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    # Validate serialization before replacing an existing result.
    json.loads(text)
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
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


def artifact(path: Path, output: Path | None = None) -> dict[str, Any]:
    record = {"path": str(path), "size": path.stat().st_size, "sha256": sha256(path), "media_type": media_type(path)}
    if output is not None:
        try:
            record["relative_path"] = path.relative_to(output).as_posix()
        except ValueError:
            pass
    return record


def media_type(path: Path) -> str:
    return {".svg": "image/svg+xml", ".png": "image/png", ".pdf": "application/pdf", ".json": "application/json"}.get(path.suffix.lower(), "application/octet-stream")


def existing_result(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        value = load_json(path)
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def unique_values(values: list[Any]) -> list[Any]:
    result: list[Any] = []
    seen: set[str] = set()
    for value in values:
        key = json.dumps(value, ensure_ascii=False, sort_keys=True)
        if key not in seen:
            result.append(value)
            seen.add(key)
    return result


def read_change_record(value: str) -> list[Any]:
    candidate = Path(value).expanduser()
    try:
        if candidate.is_file():
            loaded = load_json(candidate)
        else:
            loaded = json.loads(value)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"--change-record must be an existing JSON file or literal JSON: {value}: {exc}") from exc
    if isinstance(loaded, list):
        return loaded
    return [loaded]


def validation_state(path: Path | None) -> tuple[str, dict[str, Any] | None, str | None]:
    if path is None:
        return "missing", None, "No validation report was supplied"
    try:
        value = load_json(path)
        if not isinstance(value, dict):
            return "failed", None, "Validation report root is not an object"
        errors = value.get("errors")
        passed = value.get("status") == "passed" and isinstance(errors, list) and not errors
        return "passed" if passed else "failed", value, None if passed else "Validation status/errors do not pass"
    except Exception as exc:
        return "failed", None, f"Cannot read validation report: {exc}"


def export_state(path: Path | None) -> tuple[str, dict[str, Any] | None, str | None]:
    if path is None:
        return "missing", None, "No export record was supplied"
    try:
        value = load_json(path)
        if not isinstance(value, dict):
            return "failed", None, "Export record root is not an object"
        exports = value.get("exports")
        passed = value.get("status") == "success" and isinstance(exports, list) and bool(exports) and not value.get("errors")
        if passed:
            for entry in exports:
                if not isinstance(entry, dict) or entry.get("status") != "success":
                    passed = False
                    break
        return "passed" if passed else "failed", value, None if passed else "Export record is incomplete or failed"
    except Exception as exc:
        return "failed", None, f"Cannot read export record: {exc}"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Atomically update result.json from real files and reports, retaining every original output_contract field. Success is downgraded when validation/export checks are missing or failed.")
    parser.add_argument("--case", default="/input/case.json", help="Original case JSON (default: /input/case.json)")
    parser.add_argument("--output", default="/app/output", help="Output directory and location of result.json (default: /app/output)")
    parser.add_argument("--ir", help="Optional mechanism IR JSON; its sources and change records are incorporated")
    parser.add_argument("--validation", help="Optional validation.json; required for requested success")
    parser.add_argument("--export-record", help="Optional export-record.json; required for requested success")
    parser.add_argument("--status", required=True, choices=("success", "partial", "failed"), help="Requested final state; failed/missing checks prevent success")
    parser.add_argument("--reason", action="append", default=[], help="Human-readable status reason; repeatable")
    parser.add_argument("--uncertainty", action="append", default=[], help="Unresolved uncertainty/limitation; repeatable")
    parser.add_argument("--change-record", action="append", default=[], help="JSON file or literal JSON object/list describing a change; repeatable")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    case_path = Path(args.case).expanduser().resolve()
    output = Path(args.output).expanduser().resolve()
    result_path = output / "result.json"
    try:
        case = load_json(case_path)
        if not isinstance(case, dict):
            raise ValueError("case.json must contain an object")
        output.mkdir(parents=True, exist_ok=True)
        previous = existing_result(result_path)
        contract = case.get("output_contract", {})
        contract_copy = copy.deepcopy(contract)
        if isinstance(contract_copy, dict):
            result = copy.deepcopy(contract_copy)
        else:
            result = {}
        result["output_contract"] = contract_copy
        # Preserve prior runtime-only information unless fresh evidence replaces it.
        for key in ("sources", "uncertainty", "change_records", "reasons"):
            if key in previous and key not in result:
                result[key] = copy.deepcopy(previous[key])
        ir_path = Path(args.ir).expanduser().resolve() if args.ir else None
        ir = load_json(ir_path) if ir_path else None
        if ir is not None and not isinstance(ir, dict):
            raise ValueError("Mechanism IR must be an object")
        validation_path = Path(args.validation).expanduser().resolve() if args.validation else None
        export_path = Path(args.export_record).expanduser().resolve() if args.export_record else None
        vstate, validation, vreason = validation_state(validation_path)
        estate, export_record, ereason = export_state(export_path)
        requested_status = args.status
        reasons = list(args.reason)
        if requested_status != "success" and isinstance(previous.get("reasons"), list) and not reasons:
            reasons.extend(previous["reasons"])
        if requested_status == "success":
            if vstate != "passed":
                reasons.append(f"Requested success downgraded to partial: {vreason}")
            if estate != "passed":
                reasons.append(f"Requested success downgraded to partial: {ereason}")
        status = requested_status
        if requested_status == "success" and (vstate != "passed" or estate != "passed"):
            status = "partial"
        if requested_status == "failed" and not reasons:
            reasons.append("Finalization records a failed workflow state supplied by the caller.")
        if status == "partial" and not reasons:
            reasons.append("Workflow remains partial; see checks and uncertainty.")
        uncertainties = []
        if isinstance(result.get("uncertainty"), list):
            uncertainties.extend(result["uncertainty"])
        if isinstance(previous.get("uncertainty"), list):
            uncertainties.extend(previous["uncertainty"])
        uncertainties.extend(args.uncertainty)
        if isinstance(ir, dict) and isinstance(ir.get("uncertainty"), list):
            uncertainties.extend(ir["uncertainty"])
        if status != "success":
            uncertainties.append("Not all requested results and verification checks were successfully completed.")
        changes = []
        if isinstance(result.get("change_records"), list):
            changes.extend(result["change_records"])
        if isinstance(previous.get("change_records"), list):
            changes.extend(previous["change_records"])
        if isinstance(ir, dict) and isinstance(ir.get("change_records"), list):
            changes.extend(ir["change_records"])
        for value in args.change_record:
            changes.extend(read_change_record(value))
        sources = []
        if isinstance(result.get("sources"), list):
            sources.extend(result["sources"])
        if isinstance(previous.get("sources"), list):
            sources.extend(previous["sources"])
        if isinstance(ir, dict) and isinstance(ir.get("sources"), list):
            sources.extend(ir["sources"])
        artifacts: list[dict[str, Any]] = []
        for path in sorted(output.rglob("*"), key=lambda p: p.relative_to(output).as_posix()):
            if path == result_path or path.is_symlink() or not path.is_file():
                continue
            artifacts.append(artifact(path, output))
        external_paths = [path for path in (ir_path, validation_path, export_path) if path is not None and path.is_file()]
        for path in external_paths:
            if output not in path.parents:
                artifacts.append(artifact(path))
        checks: dict[str, Any] = {
            "validation": vstate,
            "export": estate,
            "result_json": "passed",
            "scientific_correctness": "not_established_by_structural_validation",
        }
        if validation is not None:
            checks["validation_summary"] = validation.get("summary")
            checks["validation_errors"] = validation.get("errors", [])
        if export_record is not None:
            checks["export_errors"] = export_record.get("errors", [])
        versions = {"finalize.py": VERSION, "python": platform.python_version()}
        if isinstance(ir, dict):
            versions["mechanism_ir"] = "sha256:" + sha256(ir_path) if ir_path else "unavailable"
        if export_record is not None:
            versions["export.py"] = export_record.get("generator_version", "unknown")
            versions["export_tool"] = export_record.get("tool")
        export_parameters: dict[str, Any]
        if export_record is None:
            export_parameters = {"exports_performed": False, "reason": ereason}
        else:
            export_parameters = {"exports_performed": estate == "passed", "dpi": export_record.get("dpi"), "tool": export_record.get("tool"), "record": str(export_path), "record_sha256": sha256(export_path) if export_path and export_path.is_file() else None}
        result.update({
            "case_id": case.get("case_id", case.get("id", "unknown")),
            "status": status,
            "requested_status": requested_status,
            "reasons": unique_values(reasons),
            "sources": unique_values(sources),
            "uncertainty": unique_values(uncertainties),
            "change_records": unique_values(changes),
            "artifacts": artifacts,
            "checks": checks,
            "versions": versions,
            "export_parameters": export_parameters,
            "editable_sources": [item for item in artifacts if item["media_type"] == "image/svg+xml"],
            "exports": [item for item in artifacts if item["media_type"] in {"image/png", "application/pdf"}],
        })
        # If the original contract uses these common fields, fill them only with existing, hashed artifacts.
        if "editable_source" in result:
            result["editable_source"] = result["editable_sources"]
        if "export_files" in result:
            result["export_files"] = result["exports"]
        atomic_json(result_path, result)
        # Read-back validates the exact bytes replaced into result.json.
        verified = load_json(result_path)
        if verified.get("case_id") != result["case_id"] or verified.get("status") != status:
            raise ValueError("result.json read-back mismatch")
        print(f"Finalized {result_path} with status={status}; artifacts={len(artifacts)}")
        return 0
    except Exception as exc:
        print(f"ERROR: finalization failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
