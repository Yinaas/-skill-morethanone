#!/usr/bin/env python3
"""Create or atomically update result.json while preserving output_contract fields.

Python 3.9+ standard library only. Run once immediately after parsing inputs, then
again after each pipeline stage. No scientific values are inferred by this script.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def merge(target: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            merge(target[key], value)
        else:
            target[key] = copy.deepcopy(value)
    return target


def schema_value(spec: Any) -> Any:
    if isinstance(spec, list):
        return []
    if not isinstance(spec, dict):
        return None
    # Contract defaults/const are metadata, not observations from this run.
    # Leave values empty until the pipeline supplies actual results.
    if "const" in spec:
        return None
    if "properties" in spec or spec.get("type") == "object":
        return {name: schema_value(child) for name, child in spec.get("properties", {}).items()}
    if spec.get("type") == "array":
        return []
    # Null is an explicit missing value, not a fabricated scientific result.
    return None


def contract_values(contract: Any) -> dict[str, Any]:
    if contract is None:
        return {}
    if isinstance(contract, list):
        values: dict[str, Any] = {}
        for item in contract:
            if isinstance(item, str):
                values[item] = None
            elif isinstance(item, dict) and isinstance(item.get("name"), str):
                values[item["name"]] = schema_value(item)
        return values
    if not isinstance(contract, dict):
        return {}
    if isinstance(contract.get("properties"), dict):
        return {name: schema_value(spec) for name, spec in contract["properties"].items()}
    if "fields" in contract:
        return contract_values(contract["fields"])
    metadata = {"$schema", "$id", "title", "description", "type", "required", "additionalProperties"}
    return {name: schema_value(spec) for name, spec in contract.items() if name not in metadata}


def file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()


def append_recursive(target: dict[str, Any], additions: dict[str, Any]) -> None:
    for key, value in additions.items():
        if isinstance(value, list):
            target.setdefault(key, [])
            if not isinstance(target[key], list):
                raise ValueError(f"Cannot append list to non-array field {key}")
            target[key].extend(copy.deepcopy(value))
        elif isinstance(value, dict) and isinstance(target.get(key), dict):
            append_recursive(target[key], value)
        else:
            target[key] = copy.deepcopy(value)


def base_result(case: dict[str, Any], case_path: Path) -> dict[str, Any]:
    case_id = case.get("case_id", case.get("id"))
    if case_id is None or str(case_id).strip() == "":
        case_id = "UNKNOWN_CASE_ID"
    result = contract_values(case.get("output_contract"))
    result.update({
        "case_id": str(case_id),
        "case_sha256": file_sha256(case_path),
        "status": "partial",
        "status_reason": "Pipeline initialized; scientific and rendering work is not complete.",
        "sources": [],
        "uncertainty": [],
        "change_records": [],
        "self_check": {},
        "capability_evidence": {
            "baseline_failures_addressed": [],
            "repeatable_resources": [],
            "observed_this_run": []
        },
        "export_chain": {},
        "revision": 0
    })
    if case_id == "UNKNOWN_CASE_ID":
        result["uncertainty"].append({
            "kind": "cannot_determine",
            "description": "Neither case_id nor id was present in case.json.",
            "affected_pages": [],
            "mitigation": "Preserve the explicit unknown marker; do not infer an identifier from a filename."
        })
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--status", choices=["partial", "success", "failed"])
    parser.add_argument("--reason", default=None)
    parser.add_argument("--patch", type=Path, help="JSON object deeply merged; arrays replace existing arrays.")
    parser.add_argument("--append", type=Path, help="JSON object whose array values are appended recursively; other values merge.")
    parser.add_argument("--enforce-success", action="store_true", help="Refuse success unless contract values, sources, self-check, evidence lint, rendering and visual review are complete.")
    args = parser.parse_args()

    case = read_json(args.case)
    if not isinstance(case, dict):
        raise ValueError("case.json must contain an object")
    current_case_id = str(case.get("case_id", case.get("id", "UNKNOWN_CASE_ID")))
    current_case_hash = file_sha256(args.case)
    if args.output.exists():
        result = read_json(args.output)
        if not isinstance(result, dict):
            raise ValueError("Existing result output must contain an object")
        if str(result.get("case_id")) != current_case_id:
            raise ValueError("Refusing to reuse a result.json belonging to a different case_id; use a fresh output directory.")
        if result.get("case_sha256") not in {None, current_case_hash}:
            raise ValueError("case.json changed since this result was initialized; use a fresh output directory to prevent stale evidence.")
        # Re-materialize newly discovered contract fields without overwriting work.
        for key, value in contract_values(case.get("output_contract")).items():
            result.setdefault(key, value)
    else:
        result = base_result(case, args.case)
    if args.patch:
        patch = read_json(args.patch)
        if not isinstance(patch, dict):
            raise ValueError("--patch must contain a JSON object")
        merge(result, patch)
    if args.append:
        additions = read_json(args.append)
        if not isinstance(additions, dict):
            raise ValueError("--append must contain a JSON object")
        append_recursive(result, additions)
    # Identity is immutable and cannot be changed by a patch or append payload.
    result["case_id"] = current_case_id
    result["case_sha256"] = current_case_hash
    if args.status == "success" and args.enforce_success:
        missing = [key for key in contract_values(case.get("output_contract")) if result.get(key) is None or result.get(key) == ""]
        if missing:
            raise ValueError(f"Cannot mark success with unfilled output_contract fields: {missing}")
        if not result.get("sources"):
            raise ValueError("Cannot mark success without real sources.")
        if result.get("self_check", {}).get("overall") != "pass":
            raise ValueError("Cannot mark success without self_check.overall='pass'.")
        chain = result.get("export_chain", {})
        if chain.get("evidence_lint_status") not in {"passed", "passed_with_warnings"}:
            raise ValueError("Cannot mark success without a nonfailed evidence lint report.")
        if chain.get("render_status") != "passed" or chain.get("visual_review_complete") is not True:
            raise ValueError("Cannot mark success without render_status='passed' and complete visual review.")
    if args.status:
        result["status"] = args.status
    if args.reason is not None:
        result["status_reason"] = args.reason
    result["revision"] = int(result.get("revision", 0)) + 1
    atomic_json(args.output, result)
    print(json.dumps({"output": str(args.output), "revision": result["revision"], "status": result["status"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"result_emit.py: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(2)
