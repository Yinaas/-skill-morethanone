#!/usr/bin/env python3
"""Create or resume an atomic, honest run scaffold using only the stdlib."""

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import sys

VERSION = "1.0.0"
ARTIFACT_TEMPLATES = [
    ("factsheet.md", "factsheet.md"),
    ("manuscript.md", "manuscript.md"),
    ("alignment_table.md", "contribution_alignment.md"),
    ("grouping_rationale.md", "grouping_rationale.md"),
    ("gap_chains.md", "gap_chains.md"),
    ("evidence_cards.md", "evidence_cards.md"),
]


def load_json(path):
    try:
        with path.open("r", encoding="utf-8") as handle:
            value = json.load(handle)
    except FileNotFoundError:
        raise ValueError(f"missing file: {path}")
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in {path}: {exc}")
    if not isinstance(value, dict):
        raise ValueError(f"JSON root must be an object: {path}")
    return value


def atomic_write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def write_json(path, value):
    atomic_write_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def copy_if_missing(source, target):
    if target.exists():
        return False
    atomic_write_text(target, source.read_text(encoding="utf-8"))
    return True


def make_state(case_id, status, now):
    return {
        "schema_version": VERSION,
        "case_id": case_id,
        "started_at_utc": now.isoformat(),
        "deadline_at_utc": (now + dt.timedelta(seconds=900)).isoformat(),
        "last_updated_at_utc": now.isoformat(),
        "elapsed_seconds": 0,
        "status": status,
        "current_stage": "parse" if status != "failed" else "initialization",
        "completed_stages": [],
        "budget": {
            "seconds": 900,
            "model_requests": 64,
            "stage_request_ceilings": {
                "parse": 8,
                "evidence": 10,
                "write": 20,
                "verify": 12,
                "revise": 8,
                "buffer": 6,
            },
        },
        "model_requests_used": 0,
        "degradation": "none",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True, type=Path)
    parser.add_argument("--app-root", type=Path, default=Path("/app"))
    args = parser.parse_args()

    app_root = args.app_root.resolve()
    work = app_root / "work"
    output = app_root / "output"
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    skill_root = Path(__file__).resolve().parents[1]
    templates = skill_root / "templates"
    result_path = output / "result.json"
    state_path = work / "run_state.json"
    now = dt.datetime.now(dt.timezone.utc)

    try:
        case = load_json(args.case)
        case_id = case.get("case_id", case.get("id"))
        if not isinstance(case_id, str) or not case_id.strip():
            raise ValueError("case.json must contain a non-empty string case_id (or id)")
        startup_error = None
    except (ValueError, OSError) as exc:
        case_id = None
        startup_error = str(exc)

    try:
        created = []
        updated = []
        backups = []
        for template_name, output_name in ARTIFACT_TEMPLATES:
            for root in (work, output):
                target = root / output_name
                if copy_if_missing(templates / template_name, target):
                    created.append(str(target))
        if copy_if_missing(templates / "review_report.md", output / "review_report.md"):
            created.append(str(output / "review_report.md"))

        if result_path.exists():
            existing = load_json(result_path)
            if startup_error:
                backup = work / f"result.before-initialization-failure.{now.strftime('%Y%m%dT%H%M%S%fZ')}.json"
                atomic_write_text(backup, result_path.read_text(encoding="utf-8"))
                backups.append(str(backup))
                existing["case_id"] = None
                existing["status"] = "failed"
                errors = existing.get("errors") if isinstance(existing.get("errors"), list) else []
                message = f"initialization: {startup_error}"
                if message not in errors:
                    errors.append(message)
                existing["errors"] = errors
                write_json(result_path, existing)
                updated.append(str(result_path))
            elif existing.get("case_id") != case_id:
                if existing.get("case_id") is None and existing.get("status") == "failed":
                    existing["case_id"] = case_id
                    existing["status"] = "partial"
                    write_json(result_path, existing)
                    updated.append(str(result_path))
                else:
                    raise ValueError("existing result.json belongs to a different case_id")
        else:
            result = load_json(templates / "result.json")
            result["case_id"] = case_id
            result["status"] = "failed" if startup_error else "partial"
            result["sources"] = []
            result["change_records"] = []
            result["errors"] = [f"initialization: {startup_error}"] if startup_error else []
            write_json(result_path, result)
            created.append(str(result_path))

        if state_path.exists():
            existing_state = load_json(state_path)
            if startup_error:
                backup = work / f"run_state.before-initialization-failure.{now.strftime('%Y%m%dT%H%M%S%fZ')}.json"
                atomic_write_text(backup, state_path.read_text(encoding="utf-8"))
                backups.append(str(backup))
                existing_state["case_id"] = None
                existing_state["status"] = "failed"
                existing_state["current_stage"] = "initialization"
                existing_state["last_updated_at_utc"] = now.isoformat()
                write_json(state_path, existing_state)
                updated.append(str(state_path))
            elif existing_state.get("case_id") != case_id:
                if existing_state.get("case_id") is None and existing_state.get("status") == "failed":
                    existing_state["case_id"] = case_id
                    existing_state["status"] = "partial"
                    existing_state["current_stage"] = "parse"
                    existing_state["last_updated_at_utc"] = now.isoformat()
                    write_json(state_path, existing_state)
                    updated.append(str(state_path))
                else:
                    raise ValueError("existing run_state.json belongs to a different case_id")
        else:
            state = make_state(case_id, "failed" if startup_error else "partial", now)
            write_json(state_path, state)
            created.append(str(state_path))

        if startup_error:
            print(f"scaffold error: {startup_error}", file=sys.stderr)
            print(json.dumps({
                "status": "failed",
                "case_id": None,
                "result": str(result_path),
                "created": created,
                "updated": updated,
                "backups": backups,
            }, ensure_ascii=False, indent=2))
            return 2

        print(json.dumps({
            "status": "ok",
            "case_id": case_id,
            "app_root": str(app_root),
            "created": created,
            "updated": updated,
            "resumed": not created,
        }, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, UnicodeError) as exc:
        print(f"scaffold error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
