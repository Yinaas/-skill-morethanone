#!/usr/bin/env python3
"""Finalize a contract-faithful result from real, hashed, reopened artifacts."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import platform
import struct
import subprocess
import sys
from typing import Any
import xml.etree.ElementTree as ET

VERSION = "3.0.0"
MANAGED = {
    "case_id", "status", "requested_status", "reasons", "sources", "uncertainty", "change_records",
    "artifacts", "checks", "versions", "export_parameters", "editable_sources", "exports", "export_files",
    "editable_source", "export_artifact", "content_map", "compliance_checks", "exceptions", "verification",
    "workorder", "request_ledger", "checkpoints", "readback", "byte_proof", "prompt_injection_note", "science_review", "workflow",
}


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    text = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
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


def media_type(path: Path) -> str:
    return {".svg": "image/svg+xml", ".png": "image/png", ".pdf": "application/pdf", ".json": "application/json"}.get(path.suffix.lower(), "application/octet-stream")


def relative_path(path: Path, output: Path) -> str:
    resolved = path.resolve()
    relative = resolved.relative_to(output.resolve()).as_posix()
    if not relative or relative.startswith("../") or relative == ".." or Path(relative).is_absolute():
        raise ValueError(f"Output artifact is outside output directory: {path}")
    return relative


def artifact(path: Path, output: Path) -> dict[str, Any]:
    return {"path": relative_path(path, output), "relative_path": relative_path(path, output), "size": path.stat().st_size, "sha256": sha256(path), "media_type": media_type(path)}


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
            seen.add(key)
            result.append(value)
    return result


def same_type(original: Any, candidate: Any) -> bool:
    if isinstance(original, bool):
        return isinstance(candidate, bool)
    if isinstance(original, (int, float)) and not isinstance(original, bool):
        return isinstance(candidate, (int, float)) and not isinstance(candidate, bool)
    return type(original) is type(candidate)


def read_change_record(value: str) -> list[Any]:
    candidate = Path(value).expanduser()
    try:
        loaded = load_json(candidate) if candidate.is_file() else json.loads(value)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"--change-record must be an existing JSON file or literal JSON: {value}: {exc}") from exc
    return loaded if isinstance(loaded, list) else [loaded]


def optional_json(path: Path | None) -> tuple[Any | None, str | None]:
    if path is None:
        return None, None
    if not path.is_file():
        return None, f"Declared evidence file does not exist: {path}"
    try:
        return load_json(path), None
    except Exception as exc:
        return None, f"Cannot read evidence file {path}: {type(exc).__name__}: {exc}"


def report_pass(report: Any, kind: str) -> bool:
    if not isinstance(report, dict):
        return False
    status = str(report.get("status", "")).lower()
    if kind == "validation":
        return status == "passed" and isinstance(report.get("errors"), list) and not report["errors"]
    if kind == "export":
        exports = report.get("exports")
        return status == "success" and isinstance(exports, list) and bool(exports) and not report.get("errors") and all(isinstance(item, dict) and item.get("status") == "success" for item in exports)
    if report.get("errors"):
        return False
    passed = status in {"pass", "passed", "success"} or report.get("passed") is True or report.get("preserved") is True or report.get("all_preserved") is True
    if kind == "byte_proof" and "unchanged_outside_spans" in report:
        passed = passed and report.get("unchanged_outside_spans") is True
    return passed


def export_state(path: Path | None, output: Path) -> tuple[str, dict[str, Any] | None, str | None, list[str]]:
    if path is None:
        return "missing", None, "No export record was supplied", []
    try:
        value = load_json(path)
        if not report_pass(value, "export"):
            return "failed", value if isinstance(value, dict) else None, "Export status, entries, or errors do not pass", []
        missing: list[str] = []
        for entry in value["exports"]:
            svg = Path(entry.get("svg", ""))
            if not svg.is_file():
                missing.append(str(svg))
            outputs = entry.get("outputs")
            if not isinstance(outputs, dict) or not outputs:
                missing.append(f"outputs for {svg}")
                continue
            for kind, record in outputs.items():
                reported = Path(record.get("path", "")) if isinstance(record, dict) else Path("")
                if not reported.is_file():
                    missing.append(str(reported))
                    continue
                if output.resolve() not in reported.resolve().parents:
                    missing.append(f"export is outside output directory: {reported}")
                expected = record.get("sha256") if isinstance(record, dict) else None
                if expected and sha256(reported) != expected:
                    missing.append(f"sha256 mismatch: {reported}")
        if missing:
            return "failed", value, "Export evidence references missing/out-of-scope/changed files: " + "; ".join(missing), missing
        return "passed", value, None, []
    except Exception as exc:
        return "failed", None, f"Cannot read/verify export record: {exc}", []


def validation_state(path: Path | None) -> tuple[str, dict[str, Any] | None, str | None]:
    if path is None:
        return "missing", None, "No validation report was supplied"
    try:
        value = load_json(path)
        if report_pass(value, "validation"):
            return "passed", value, None
        return "failed", value if isinstance(value, dict) else None, "Validation status/errors do not pass"
    except Exception as exc:
        return "failed", None, f"Cannot read validation report: {exc}"


def select_artifacts(artifacts: list[dict[str, Any]], kinds: set[str], template: Any = None) -> list[dict[str, Any]]:
    candidates = [item for item in artifacts if item.get("media_type") in kinds and not item["path"].startswith("baseline/") and Path(item["path"]).name != "source.original.svg"]
    hint = template if isinstance(template, str) else next((template.get(key) for key in ("path", "file", "filename", "format") if isinstance(template.get(key), str) and template.get(key)), None) if isinstance(template, dict) else None
    if isinstance(hint, str):
        suffix = Path(hint).suffix.lower() if Path(hint).suffix else ("." + hint.lower().lstrip(".") if hint.lower() in {"svg", "png", "pdf"} else "")
        if suffix:
            matching = [item for item in candidates if Path(item["path"]).suffix.lower() == suffix]
            if matching:
                candidates = matching
    if "image/png" in kinds and "application/pdf" in kinds and isinstance(template, str) and not Path(template).suffix:
        candidates.sort(key=lambda item: (item["media_type"] != "image/png", item["path"]))
    return candidates


def shaped_artifact(template: Any, record: dict[str, Any], previous: Any = None) -> Any:
    """Fill a path/list/dict in the original template's shape, never changing its type."""
    if isinstance(template, str):
        return record["path"]
    if isinstance(template, list):
        # Selection of multiple records is handled by shape_artifacts.
        return [record["path"]]
    if not isinstance(template, dict):
        return copy.deepcopy(template)
    if not template:
        return dict(record)
    prior = previous if isinstance(previous, dict) else {}
    result = copy.deepcopy(template)
    path_keys = {"path", "relative_path", "file", "filename", "file_path", "source", "uri"}
    for key, original in template.items():
        lower = key.lower()
        old = prior.get(key) if same_type(original, prior.get(key)) else original
        if lower in path_keys and isinstance(original, str):
            result[key] = record["path"]
        elif lower in {"sha256", "hash", "content_hash"} and isinstance(original, str):
            result[key] = record["sha256"] if lower != "content_hash" else "sha256:" + record["sha256"]
        elif lower in {"size", "size_bytes", "bytes"} and isinstance(original, (int, float)) and not isinstance(original, bool):
            result[key] = record["size"]
        elif lower in {"media_type", "mime", "mime_type"} and isinstance(original, str):
            result[key] = record["media_type"]
        elif lower == "format" and isinstance(original, str):
            result[key] = Path(record["path"]).suffix.lower().lstrip(".")
        else:
            result[key] = copy.deepcopy(old)
    if not any(key.lower() in path_keys for key in template):
        result["path"] = record["path"]
    result["sha256"] = record["sha256"]
    return result


def shape_artifacts(template: Any, records: list[dict[str, Any]], previous: Any = None) -> Any:
    if isinstance(template, str):
        return records[0]["path"] if records else ""
    if isinstance(template, dict):
        return shaped_artifact(template, records[0], previous) if records else empty_artifact_template(template)
    if isinstance(template, list):
        if not records:
            return []
        if template and all(isinstance(item, dict) for item in template):
            prior = previous if isinstance(previous, list) else []
            return [shaped_artifact(template[min(index, len(template) - 1)], record, prior[min(index, len(prior) - 1)] if prior else None) for index, record in enumerate(records)]
        return [record["path"] for record in records]
    return copy.deepcopy(previous if same_type(template, previous) else template)


def flatten_checks(checks: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"check": key, "observed": copy.deepcopy(value)} for key, value in sorted(checks.items())]


def basic_file_check(path: Path) -> dict[str, Any]:
    """Reopen and perform basic format parsing; this is not a visual/scientific review."""
    try:
        data = path.read_bytes()
        suffix = path.suffix.lower()
        if suffix == ".svg":
            root = ET.fromstring(data)
            if root.tag.rsplit("}", 1)[-1] != "svg":
                raise ValueError("XML root is not svg")
            detail = {"signature": "XML", "root": "svg"}
        elif suffix == ".png":
            if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) < 33 or data[12:16] != b"IHDR" or b"IEND" not in data[-32:]:
                raise ValueError("PNG signature/IHDR/IEND check failed")
            width, height = struct.unpack(">II", data[16:24])
            if width < 1 or height < 1:
                raise ValueError("PNG has nonpositive dimensions")
            detail = {"signature": "PNG", "width_px": width, "height_px": height}
        elif suffix == ".pdf":
            if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-2048:]:
                raise ValueError("PDF header/EOF check failed")
            detail = {"signature": data[:8].decode("latin-1", "replace"), "eof": True}
        elif suffix == ".json":
            value = json.loads(data.decode("utf-8"))
            detail = {"signature": "JSON", "root_type": type(value).__name__}
        else:
            detail = {"signature": "unclassified", "size": len(data)}
        return {"status": "passed", "detail": detail}
    except Exception as exc:
        return {"status": "failed", "detail": f"{type(exc).__name__}: {exc}"}


def collect_contract_paths(value: Any, output: Path, bare_strings: bool = True) -> list[str]:
    """Recursively collect explicit output paths, not formats, hashes, or labels."""
    found: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            lower = key.lower()
            if lower in {"path", "relative_path", "file_path", "output_path"} and isinstance(child, str) and child:
                found.append(child)
            elif isinstance(child, (dict, list)):
                found.extend(collect_contract_paths(child, output, lower in {"files", "artifacts", "outputs", "editable_source", "export_artifact"}))
    elif isinstance(value, list):
        for child in value:
            found.extend(collect_contract_paths(child, output, bare_strings))
    elif isinstance(value, str) and value and bare_strings:
        # Top-level contract strings and lists of paths are output references.
        found.append(value)
    return found


def verify_reference(raw: str, output: Path) -> dict[str, Any]:
    normalized = raw.replace("\\", "/")
    candidate = Path(normalized)
    if candidate.is_absolute():
        try:
            normalized = candidate.resolve().relative_to(output.resolve()).as_posix()
        except ValueError:
            return {"path": raw, "status": "failed", "detail": "Absolute path is outside output directory"}
    if normalized.startswith("/") or normalized == ".." or normalized.startswith("../") or "/../" in normalized:
        return {"path": raw, "status": "failed", "detail": "Output path must be relative and may not contain .."}
    path = output / normalized
    if path.is_symlink() or not path.is_file():
        return {"path": normalized, "status": "failed", "detail": "Referenced output file does not exist as a regular file"}
    return {"path": normalized, "sha256": sha256(path), **basic_file_check(path)}


def uncertainty_blocking(item: Any) -> bool:
    if isinstance(item, dict):
        if item.get("blocking") is True or str(item.get("severity", "")).lower() in {"blocking", "critical", "fatal"}:
            return True
        if str(item.get("status", "")).lower() in {"blocking", "blocked"}:
            return True
    if isinstance(item, str):
        return item.strip().lower().startswith(("blocking:", "blocked:", "fatal:"))
    return False


def has_actual_rubric(case: dict[str, Any]) -> bool:
    def search(value: Any) -> bool:
        if isinstance(value, dict):
            for key, child in value.items():
                if key.lower() in {"own16rubric", "rubric16", "rubric", "evaluation_rubric"} and child:
                    return True
                if search(child):
                    return True
        elif isinstance(value, list):
            return any(search(child) for child in value)
        return False
    return search(case)


def evidence_descriptor(path: Path | None, output: Path) -> dict[str, Any] | None:
    if path is None or not path.is_file():
        return None
    try:
        name = relative_path(path, output)
    except ValueError:
        name = path.name
    return {"path": name, "sha256": sha256(path)}


def sanitize_output_paths(value: Any, output: Path) -> Any:
    """Normalize output artifact strings embedded in reports; input/source paths remain evidence."""
    if isinstance(value, list):
        return [sanitize_output_paths(item, output) for item in value]
    if isinstance(value, dict):
        return {key: sanitize_output_paths(item, output) for key, item in value.items()}
    if isinstance(value, str):
        candidate = Path(value)
        if candidate.is_absolute():
            try:
                return candidate.resolve().relative_to(output.resolve()).as_posix()
            except (ValueError, OSError):
                pass
        prefix = output.resolve().as_posix().rstrip("/") + "/"
        return value.replace(prefix, "")
    return value


def empty_artifact_template(template: Any) -> Any:
    """Keep a missing known artifact honestly empty without changing its contract type."""
    if isinstance(template, list):
        return []
    if isinstance(template, dict):
        result = copy.deepcopy(template)
        for key, value in template.items():
            lower = key.lower()
            if isinstance(value, str) and lower in {"path", "relative_path", "file", "filename", "file_path", "source", "uri", "sha256", "hash", "content_hash"}:
                result[key] = ""
            elif isinstance(value, (int, float)) and not isinstance(value, bool) and lower in {"size", "size_bytes", "bytes"}:
                result[key] = 0
        return result
    return "" if isinstance(template, str) else copy.deepcopy(template)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Preserve every output_contract key/type, verify real output files/reports, and atomically write/read back result.json.")
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--ir", help="Optional resolved mechanism IR JSON")
    parser.add_argument("--validation")
    parser.add_argument("--export-record")
    parser.add_argument("--verification")
    parser.add_argument("--readback")
    parser.add_argument("--byte-proof")
    parser.add_argument("--workorder")
    parser.add_argument("--request-ledger")
    parser.add_argument("--checkpoints")
    parser.add_argument("--content-map")
    parser.add_argument("--science-validation")
    parser.add_argument("--workflow-state")
    parser.add_argument("--status", required=True, choices=("success", "partial", "failed"))
    parser.add_argument("--reason", action="append", default=[])
    parser.add_argument("--uncertainty", action="append", default=[])
    parser.add_argument("--change-record", action="append", default=[])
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
            for key in ("editable_source", "export_artifact", "export_files"):
                if key in contract_copy:
                    contract_copy[key] = sanitize_output_paths(contract_copy[key], output)
        result = copy.deepcopy(contract) if isinstance(contract, dict) else {}
        # Unknown/custom fields retain a prior same-typed real value or the original placeholder.
        if isinstance(contract, dict):
            for key, original in contract.items():
                if key not in MANAGED and key in previous and same_type(original, previous[key]):
                    result[key] = copy.deepcopy(previous[key])
        result["output_contract"] = contract_copy

        def path_arg(name: str) -> Path | None:
            value = getattr(args, name)
            return Path(value).expanduser().resolve() if value else None

        ir_path = path_arg("ir")
        validation_path = path_arg("validation")
        export_path = path_arg("export_record")
        verification_path = path_arg("verification")
        readback_path = path_arg("readback")
        byte_path = path_arg("byte_proof")
        workorder_path = path_arg("workorder")
        ledger_path = path_arg("request_ledger")
        checkpoints_path = path_arg("checkpoints")
        content_map_path = path_arg("content_map") or (output / "content_map.json" if (output / "content_map.json").is_file() else None)
        science_path = path_arg("science_validation")
        workflow_path = path_arg("workflow_state")
        ir = load_json(ir_path) if ir_path and ir_path.is_file() else None
        if ir is not None and not isinstance(ir, dict):
            raise ValueError("Mechanism IR must be an object")
        validation, verification_error = (None, None)
        vstate, validation, vreason = validation_state(validation_path)
        estate, export_record, ereason, export_reference_errors = export_state(export_path, output)
        verification, verification_error = optional_json(verification_path)
        if verification is not None:
            verification = sanitize_output_paths(verification, output)
        readback, readback_error = optional_json(readback_path)
        byte_proof, byte_error = optional_json(byte_path)
        workorder, workorder_error = optional_json(workorder_path)
        ledger, ledger_error = optional_json(ledger_path)
        checkpoints, checkpoints_error = optional_json(checkpoints_path)
        content_map, content_error = optional_json(content_map_path)
        science_validation, science_error = optional_json(science_path)
        workflow_state, workflow_error = optional_json(workflow_path)
        actual_rubric_present = has_actual_rubric(case) or (isinstance(workorder, dict) and has_actual_rubric(workorder))

        artifacts: list[dict[str, Any]] = []
        file_checks: dict[str, Any] = {}
        for path in sorted(output.rglob("*"), key=lambda p: p.relative_to(output).as_posix()):
            if path == result_path or path.is_symlink() or not path.is_file():
                continue
            record = artifact(path, output)
            artifacts.append(record)
            file_checks[record["path"]] = basic_file_check(path)
        editable = select_artifacts(artifacts, {"image/svg+xml"}, contract.get("editable_source") if isinstance(contract, dict) else None)
        exports = select_artifacts(artifacts, {"image/png", "application/pdf"}, contract.get("export_artifact") if isinstance(contract, dict) else None)

        checks: dict[str, Any] = {
            "validation": vstate,
            "export": estate,
            "result_json": "pending",
            "result_readback": "pending",
            "scientific_correctness": "passed" if isinstance(science_validation, dict) and science_validation.get("status") == "passed" else "failed" if isinstance(science_validation, dict) and science_validation.get("status") == "failed" else "pending",
            "output_file_reopen": "passed" if all(item["status"] == "passed" for item in file_checks.values()) else "failed",
            "output_file_details": file_checks,
            "export_references": "failed" if export_reference_errors else estate,
        }
        if validation is not None:
            checks["validation_summary"] = validation.get("summary")
            checks["validation_errors"] = validation.get("errors", [])
        if export_record is not None:
            checks["export_errors"] = export_record.get("errors", [])
        for name, value, error in (("verification", verification, verification_error), ("readback", readback, readback_error), ("byte_proof", byte_proof, byte_error), ("workorder", workorder, workorder_error), ("request_ledger", ledger, ledger_error), ("checkpoints", checkpoints, checkpoints_error), ("content_map", content_map, content_error), ("science_validation", science_validation, science_error), ("workflow_state", workflow_state, workflow_error)):
            if error:
                checks[name] = "failed"
                checks[name + "_error"] = error
            elif value is not None:
                checks[name] = "incorporated"
        checkpoint_entries = checkpoints.get("checkpoints", checkpoints) if isinstance(checkpoints, dict) else checkpoints
        checkpoint_failures = []
        if isinstance(checkpoint_entries, list):
            checkpoint_failures = [
                {"name": item.get("name"), "status": item.get("status"), "returncode": item.get("returncode")}
                for item in checkpoint_entries if isinstance(item, dict)
                and (item.get("status") in {"failed", "pending"} or (item.get("status") == "running" and item.get("name") != "finalize") or (item.get("returncode") is not None and item.get("returncode") != 0))
            ]
        checks["checkpoint_failures"] = checkpoint_failures
        if readback_path is not None:
            checks["readback"] = "passed" if report_pass(readback, "readback") else "failed"
        if byte_path is not None:
            checks["byte_proof"] = "passed" if report_pass(byte_proof, "byte_proof") else "failed"

        rubric_items = verification.get("items") if isinstance(verification, dict) and isinstance(verification.get("items"), list) else []
        rubric_all_pass = bool(rubric_items) and all(isinstance(item, dict) and item.get("verdict") == "pass" for item in rubric_items)
        if rubric_items:
            checks["rubric"] = {
                "status": "passed" if rubric_all_pass and verification.get("status") == "passed" else "failed" if any(item.get("verdict") == "fail" for item in rubric_items) else "pending",
                "total": len(rubric_items),
                "passed": sum(item.get("verdict") == "pass" for item in rubric_items),
                "failed": sum(item.get("verdict") == "fail" for item in rubric_items),
                "pending": sum(item.get("verdict") == "pending" for item in rubric_items),
                "actual_case_rubric": verification.get("actual_case_rubric"),
            }
        elif actual_rubric_present:
            checks["rubric"] = "missing"
        else:
            checks["rubric"] = "not_attached" if verification is None else "no_items"

        baseline_record_path = output / "baseline" / "export-record.json"
        edit_map_path = output / "rendered" / "edit-map.json"
        if edit_map_path.is_file():
            if baseline_record_path.is_file():
                baseline_state, _, baseline_reason, _ = export_state(baseline_record_path, output)
                checks["baseline_export"] = baseline_state
                if baseline_reason:
                    checks["baseline_export_reason"] = baseline_reason
            else:
                checks["baseline_export"] = "missing"
            if byte_path is None:
                checks["byte_proof"] = "missing"

        reasons = list(args.reason)
        if args.status != "success" and isinstance(previous.get("reasons"), list) and not reasons:
            reasons.extend(previous["reasons"])
        requested_status = args.status
        downgrade_reasons: list[str] = []
        if requested_status == "success":
            if vstate != "passed":
                downgrade_reasons.append(vreason or "Validation did not pass")
            if estate != "passed":
                downgrade_reasons.append(ereason or "Export did not pass")
            if checks["scientific_correctness"] != "passed":
                downgrade_reasons.append("Independent source-based scientific review is missing, pending, inconsistent, or failed")
            if workflow_error or (workflow_path is not None and (not isinstance(workflow_state, dict) or workflow_state.get("state") in {"failed", "partial"})):
                downgrade_reasons.append("Durable workflow state is missing, unreadable, partial, or failed")
            if rubric_items and not (rubric_all_pass and verification.get("status") == "passed"):
                downgrade_reasons.append("Not every rubric item passed, or rubric review coverage is invalid/pending")
            if not rubric_items and actual_rubric_present:
                downgrade_reasons.append("The case has an actual rubric but no passing item-level verification was supplied")
            if isinstance(verification, dict) and not rubric_items and verification.get("status") in {"failed", "pending"}:
                downgrade_reasons.append("Supplied verification is failed or pending")
            if checkpoint_failures:
                downgrade_reasons.append("One or more orchestration checkpoints failed or did not complete")
            if verification_error:
                downgrade_reasons.append(verification_error)
            if readback_path is not None and checks.get("readback") != "passed":
                downgrade_reasons.append("Supplied readback did not pass")
            if byte_path is not None and checks.get("byte_proof") != "passed":
                downgrade_reasons.append("Supplied byte-preservation proof did not pass")
            if edit_map_path.is_file() and (checks.get("baseline_export") != "passed" or checks.get("byte_proof") != "passed"):
                downgrade_reasons.append("Source-preserving edit requires passing baseline export and byte-preservation evidence")
            if checks["output_file_reopen"] != "passed":
                downgrade_reasons.append("One or more actual output files failed signature/parse/open checks")
            if isinstance(contract, dict) and "editable_source" in contract and not editable:
                downgrade_reasons.append("Required editable_source has no existing SVG artifact")
            if isinstance(contract, dict) and "export_artifact" in contract and not exports:
                downgrade_reasons.append("Required export_artifact has no existing PNG/PDF artifact")
        for reason in downgrade_reasons:
            reasons.append(f"Requested success downgraded to partial: {reason}")

        uncertainties: list[Any] = []
        for container in (result, previous, ir if isinstance(ir, dict) else {}):
            value = container.get("uncertainty")
            if isinstance(value, list):
                uncertainties.extend(value)
        uncertainties.extend(args.uncertainty)
        if requested_status != "success" or downgrade_reasons:
            uncertainties.append("Not all requested results and verification checks were successfully completed.")
        blocking = [item for item in uncertainties if uncertainty_blocking(item)]
        if requested_status == "success" and blocking:
            downgrade_reasons.append("Blocking uncertainty remains unresolved")
            reasons.append("Requested success downgraded to partial: blocking uncertainty remains unresolved")
        status = "partial" if requested_status == "success" and downgrade_reasons else requested_status
        if requested_status == "failed" and not reasons:
            reasons.append("Finalization records a failed workflow state supplied by the caller.")
        if status == "partial" and not reasons:
            reasons.append("Workflow remains partial; see checks and uncertainty.")

        changes: list[Any] = []
        for container in (result, previous, ir if isinstance(ir, dict) else {}):
            value = container.get("change_records")
            if isinstance(value, list):
                changes.extend(value)
        for value in args.change_record:
            changes.extend(read_change_record(value))
        sources: list[Any] = []
        for container in (result, previous, ir if isinstance(ir, dict) else {}):
            value = container.get("sources")
            if isinstance(value, list):
                sources.extend(value)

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
            "verification": copy.deepcopy(verification) if verification is not None else {"status": "pending" if actual_rubric_present else "not_attached", "items": []},
            "science_review": copy.deepcopy(science_validation) if science_validation is not None else {"status": "pending", "reason": "No independent scientific review validation was supplied"},
            "workflow": {"report": evidence_descriptor(workflow_path, output), "state": workflow_state.get("state") if isinstance(workflow_state, dict) else "unknown"},
            "editable_sources": editable,
            "exports": exports,
            "versions": {"finalize.py": VERSION, "python": platform.python_version()},
            "export_parameters": {
                "exports_performed": estate == "passed", "dpi": export_record.get("dpi") if export_record else None,
                "tool": export_record.get("tool") if export_record else None,
                "record": evidence_descriptor(export_path, output), "record_sha256": sha256(export_path) if export_path and export_path.is_file() else None,
                "reason": ereason,
            },
        })
        if ir_path and ir_path.is_file():
            result["versions"]["mechanism_ir"] = "sha256:" + sha256(ir_path)
        if export_record:
            result["versions"]["export.py"] = export_record.get("generator_version", "unknown")
            result["versions"]["export_tool"] = export_record.get("tool")

        if isinstance(contract, dict):
            if "editable_source" in contract:
                result["editable_source"] = shape_artifacts(contract["editable_source"], editable, previous.get("editable_source"))
            if "export_artifact" in contract:
                result["export_artifact"] = shape_artifacts(contract["export_artifact"], exports, previous.get("export_artifact"))
            if "export_files" in contract:
                result["export_files"] = shape_artifacts(contract["export_files"], exports, previous.get("export_files"))
            if "content_map" in contract:
                if isinstance(contract["content_map"], dict):
                    result["content_map"] = copy.deepcopy(content_map) if isinstance(content_map, dict) else {}
                elif isinstance(contract["content_map"], list):
                    if isinstance(content_map, list):
                        result["content_map"] = copy.deepcopy(content_map)
                    elif isinstance(content_map, dict) and isinstance(content_map.get("items"), list):
                        result["content_map"] = copy.deepcopy(content_map["items"])
                    else:
                        result["content_map"] = []
            if "compliance_checks" in contract:
                result["compliance_checks"] = copy.deepcopy(checks) if isinstance(contract["compliance_checks"], dict) else flatten_checks(checks) if isinstance(contract["compliance_checks"], list) else copy.deepcopy(contract["compliance_checks"])
            if "exceptions" in contract:
                exception_values = unique_values(downgrade_reasons + ([reason for reason in reasons] if status == "failed" else []))
                result["exceptions"] = exception_values if isinstance(contract["exceptions"], list) else {"items": exception_values, "blocking": copy.deepcopy(blocking)} if isinstance(contract["exceptions"], dict) else copy.deepcopy(contract["exceptions"])

        if workorder is not None:
            result["workorder"] = {
                **(evidence_descriptor(workorder_path, output) or {}),
                "status": workorder.get("status") if isinstance(workorder, dict) else None,
                "requirement_categories": sorted(workorder.get("requirements", {}).keys()) if isinstance(workorder, dict) and isinstance(workorder.get("requirements"), dict) else [],
            }
        if ledger is not None:
            script = ledger.get("script", {}) if isinstance(ledger, dict) else {}
            agent_entries = ledger.get("agent", []) if isinstance(ledger, dict) else []
            result["request_ledger"] = {
                **(evidence_descriptor(ledger_path, output) or {}), "script_model_requests": script.get("model_requests") if isinstance(script, dict) else None,
                "agent_entries": len(agent_entries) if isinstance(agent_entries, list) else None,
            }
        if checkpoints is not None:
            entries = checkpoints.get("checkpoints", checkpoints) if isinstance(checkpoints, dict) else checkpoints
            if isinstance(entries, list):
                result["checkpoints"] = [{key: copy.deepcopy(item.get(key)) for key in ("name", "status", "returncode", "detail")} for item in entries if isinstance(item, dict)]
        if readback is not None:
            result["readback"] = {"report": evidence_descriptor(readback_path, output), "status": checks.get("readback"), "observed": readback.get("status") if isinstance(readback, dict) else None}
        if byte_proof is not None:
            result["byte_proof"] = {"report": evidence_descriptor(byte_path, output), "status": checks.get("byte_proof"), "observed": byte_proof.get("status") if isinstance(byte_proof, dict) else None}

        # Normalize every embedded output artifact reference, including report diagnostics.
        result = sanitize_output_paths(result, output)
        # Recursively verify all contract artifact references after shaping.
        references: list[str] = []
        if isinstance(contract, dict):
            for key in ("editable_source", "export_artifact", "export_files"):
                if key in result:
                    references.extend(collect_contract_paths(result[key], output))
        reference_results = [verify_reference(raw, output) for raw in unique_values(references)]
        result["checks"]["referenced_output_files"] = reference_results
        if any(item["status"] != "passed" for item in reference_results):
            result["checks"]["referenced_output_files_status"] = "failed"
            if status == "success":
                result["status"] = "partial"
                result["reasons"].append("Requested success downgraded to partial: a contract-referenced output file is missing or invalid")
                result["uncertainty"].append("Not all contract-referenced output files could be reopened.")
                if isinstance(contract, dict) and "exceptions" in contract:
                    message = "A contract-referenced output file is missing or invalid"
                    if isinstance(result["exceptions"], list):
                        result["exceptions"].append(message)
                    elif isinstance(result["exceptions"], dict):
                        result["exceptions"].setdefault("items", []).append(message)
        else:
            result["checks"]["referenced_output_files_status"] = "passed"

        def json_tool() -> tuple[int | None, str]:
            try:
                completed = subprocess.run(["python3", "-m", "json.tool", str(result_path)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=30, check=False)
                return completed.returncode, completed.stderr[-1000:]
            except OSError as exc:
                return None, str(exc)

        def refresh_contract_checks() -> None:
            if isinstance(contract, dict) and "compliance_checks" in contract:
                result["compliance_checks"] = copy.deepcopy(result["checks"]) if isinstance(contract["compliance_checks"], dict) else flatten_checks(result["checks"]) if isinstance(contract["compliance_checks"], list) else copy.deepcopy(contract["compliance_checks"])

        # First atomic write and real json.tool/read-back checks.
        atomic_json(result_path, result)
        tool_code, tool_error = json_tool()
        result["checks"]["result_json"] = "passed" if tool_code == 0 else "failed"
        result["checks"]["json_tool_returncode"] = tool_code
        if tool_error:
            result["checks"]["json_tool_error"] = tool_error
        if tool_code != 0 and result["status"] == "success":
            result["status"] = "partial"
            result["reasons"].append("Requested success downgraded to partial: python3 -m json.tool failed")
        atomic_json(result_path, result)
        verified = load_json(result_path)
        if verified != result:
            raise ValueError("result.json read-back mismatch")
        result["checks"]["result_readback"] = "passed"
        refresh_contract_checks()
        # Final atomic bytes are themselves checked by json.tool and exact read-back.
        atomic_json(result_path, result)
        final_tool_code, final_tool_error = json_tool()
        if final_tool_code != tool_code or final_tool_error != tool_error:
            result["checks"]["result_json"] = "passed" if final_tool_code == 0 else "failed"
            result["checks"]["json_tool_returncode"] = final_tool_code
            result["checks"]["json_tool_error"] = final_tool_error
            if final_tool_code != 0:
                result["status"] = "partial"
                result["reasons"].append("python3 -m json.tool failed on final result bytes")
            refresh_contract_checks()
            atomic_json(result_path, result)
        if final_tool_code != 0:
            raise ValueError("json.tool failed; final status was kept partial")
        if load_json(result_path) != result:
            raise ValueError("final result.json read-back mismatch")
        print(f"Finalized {result_path} with status={result['status']}; artifacts={len(artifacts)}; rubric={result['checks'].get('rubric')}")
        return 0
    except Exception as exc:
        print(f"ERROR: finalization failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
