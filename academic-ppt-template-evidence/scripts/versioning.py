#!/usr/bin/env python3
"""Create, list, diff, verify and safely restore complete immutable run snapshots."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil

from common import UTC, file_record, read_json, sha256, write_json


def snapshot_dir(root: Path, version_id: str) -> Path:
    if not version_id or version_id.startswith(".") or "/" in version_id or "\\" in version_id:
        raise ValueError("Invalid snapshot ID")
    path = (root / version_id).resolve()
    if path.parent != root.resolve(): raise ValueError("Snapshot escapes version root")
    return path


def collect(root: Path, prefix: str, exclude: Path | None = None) -> list[tuple[Path, str]]:
    rows = []
    if not root.exists(): return rows
    for path in sorted(root.rglob("*")):
        if path.is_symlink(): raise RuntimeError(f"Symlink not allowed in snapshot: {path}")
        if not path.is_file(): continue
        if exclude and path.is_relative_to(exclude): continue
        rows.append((path, f"{prefix}/{path.relative_to(root)}"))
    return rows


def load_record(root: Path, version_id: str) -> dict:
    return read_json(snapshot_dir(root, version_id) / "snapshot.json")


def verify_record(root: Path, version_id: str) -> dict:
    directory = snapshot_dir(root, version_id); record = load_record(root, version_id)
    errors = []
    expected = {row["path"]: row for row in record["files"]}
    actual = {str(path.relative_to(directory / "payload")): path for path in (directory / "payload").rglob("*") if path.is_file()}
    if set(expected) != set(actual): errors.append({"code": "FILE_SET", "missing": sorted(set(expected) - set(actual)), "extra": sorted(set(actual) - set(expected))})
    for logical, path in actual.items():
        if logical in expected and sha256(path) != expected[logical]["sha256"]: errors.append({"code": "HASH", "path": logical})
    return {"version_id": version_id, "status": "passed" if not errors else "failed", "errors": errors, "files": len(actual)}


def create(args) -> dict:
    args.input, args.work, args.output = args.input.resolve(), args.work.resolve(), args.output.resolve()
    root = args.versions.resolve(); root.mkdir(parents=True, exist_ok=True)
    parent_record = load_record(root, args.parent) if args.parent else None
    provisional = UTC().replace(":", "").replace("+00:00", "Z")
    version_id = provisional + "-" + hashlib.sha256(str(args.work).encode()).hexdigest()[:8]
    directory = snapshot_dir(root, version_id)
    if directory.exists(): raise FileExistsError(directory)
    payload = directory / "payload"; payload.mkdir(parents=True)
    sources = collect(args.input, "input", root) + collect(args.work, "work", root) + collect(args.output, "output", root)
    records = []
    for path, logical in sources:
        target = payload / logical; target.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(path, target)
        records.append(file_record(target, payload))
    record = {"schema_version": "1.0", "version_id": version_id, "created_at": UTC(), "label": args.label,
              "parent": args.parent, "parent_snapshot_sha256": sha256(snapshot_dir(root, args.parent) / "snapshot.json") if parent_record else None,
              "case_id": read_json(args.work / "manifest.json", {}).get("constraints", {}).get("case_id"),
              "parameters": {"input": str(args.input), "work": str(args.work), "output": str(args.output)},
              "input_hashes": read_json(args.work / "manifest.json", {}).get("input_hashes", {}), "files": records}
    write_json(directory / "snapshot.json", record)
    verification = verify_record(root, version_id)
    if verification["status"] != "passed": raise RuntimeError(verification)
    for path in sorted(payload.rglob("*"), key=lambda item: len(item.parts), reverse=True):
        path.chmod(0o444 if path.is_file() else 0o555)
    payload.chmod(0o555); (directory / "snapshot.json").chmod(0o444); directory.chmod(0o555)
    return record


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--versions", type=Path, required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    create_parser = sub.add_parser("create")
    create_parser.add_argument("--input", type=Path, required=True); create_parser.add_argument("--work", type=Path, required=True); create_parser.add_argument("--output", type=Path, required=True)
    create_parser.add_argument("--parent"); create_parser.add_argument("--label", default="checkpoint")
    sub.add_parser("list")
    verify_parser = sub.add_parser("verify"); verify_parser.add_argument("--snapshot", required=True)
    restore_parser = sub.add_parser("restore"); restore_parser.add_argument("--snapshot", required=True); restore_parser.add_argument("--target", type=Path, required=True)
    diff_parser = sub.add_parser("diff"); diff_parser.add_argument("--a", required=True); diff_parser.add_argument("--b", required=True)
    args = parser.parse_args()
    if args.command == "create":
        record = create(args); print(json.dumps({"version_id": record["version_id"], "files": len(record["files"])})); return 0
    if args.command == "list":
        rows = []
        if args.versions.exists():
            for directory in sorted(args.versions.iterdir()):
                if (directory / "snapshot.json").is_file():
                    record = read_json(directory / "snapshot.json"); rows.append({key: record.get(key) for key in ["version_id", "created_at", "label", "parent", "case_id"]})
        print(json.dumps({"versions": rows}, ensure_ascii=False, indent=2)); return 0
    if args.command == "verify":
        report = verify_record(args.versions, args.snapshot); print(json.dumps(report, ensure_ascii=False, indent=2)); return 0 if report["status"] == "passed" else 1
    if args.command == "diff":
        first, second = load_record(args.versions, args.a), load_record(args.versions, args.b)
        left = {row["path"]: row["sha256"] for row in first["files"]}; right = {row["path"]: row["sha256"] for row in second["files"]}
        report = {"a": args.a, "b": args.b, "added": sorted(set(right) - set(left)), "removed": sorted(set(left) - set(right)),
                  "changed": sorted(path for path in set(left) & set(right) if left[path] != right[path]), "unchanged": sorted(path for path in set(left) & set(right) if left[path] == right[path])}
        print(json.dumps(report, ensure_ascii=False, indent=2)); return 0
    if args.command == "restore":
        verification = verify_record(args.versions, args.snapshot)
        if verification["status"] != "passed": print(json.dumps(verification)); return 1
        target = args.target.resolve()
        if target.exists() and any(target.iterdir()): raise FileExistsError("Restore target must be empty; in-place overwrite is not supported.")
        target.mkdir(parents=True, exist_ok=True)
        payload = snapshot_dir(args.versions, args.snapshot) / "payload"
        for path in payload.rglob("*"):
            relative = path.relative_to(payload); destination = target / relative
            if path.is_dir(): destination.mkdir(parents=True, exist_ok=True)
            else: destination.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(path, destination)
        errors = []
        for row in load_record(args.versions, args.snapshot)["files"]:
            if sha256(target / row["path"]) != row["sha256"]: errors.append(row["path"])
        print(json.dumps({"version_id": args.snapshot, "target": str(target), "status": "passed" if not errors else "failed", "errors": errors}, indent=2))
        return 0 if not errors else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
