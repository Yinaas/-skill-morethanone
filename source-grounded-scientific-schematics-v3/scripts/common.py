"""Shared deterministic I/O, logging, checkpoint, and provenance helpers.

Inputs: environment paths or SKILL_INPUT/SKILL_WORK/SKILL_OUTPUT overrides.
Outputs: UTF-8 JSON, run.log records, and stage checkpoints.
Dependencies: Python 3 standard library only.
Degradation: atomic writes preserve prior artifacts; checkpoints bind resumes to dependency hashes.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

SKILL_ROOT = Path(__file__).resolve().parent.parent
INPUT = Path(os.environ.get("SKILL_INPUT", "/input"))
WORK = Path(os.environ.get("SKILL_WORK", "/app/work"))
OUTPUT = Path(os.environ.get("SKILL_OUTPUT", "/app/output"))
SEED = 1729


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def ensure_dirs() -> None:
    for path in (WORK, OUTPUT, OUTPUT / "figures", OUTPUT / "evidence"):
        path.mkdir(parents=True, exist_ok=True)


def read_json(path: Path | str) -> Any:
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def atomic_write_text(path: Path | str, text: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=target.name + ".", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def write_json(path: Path | str, value: Any) -> None:
    atomic_write_text(path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def write_result(path: Path | str, value: Any) -> None:
    """Write result JSON with case_id as the first field and stable insertion order."""
    atomic_write_text(path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=False) + "\n")


def read_text(path: Path | str) -> str:
    return Path(path).read_text(encoding="utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path | str) -> str:
    return sha256_bytes(Path(path).read_bytes())


def normalize_space(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def slug(text: Any) -> str:
    value = re.sub(r"[^A-Za-z0-9]+", "_", str(text or "item")).strip("_").lower()
    return value[:60] if value else "item"


def stable_digest(value: Any, length: int = 12) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:length]


def source_id(source: dict[str, Any]) -> str:
    return "src_" + stable_digest({
        "file": source.get("file", ""),
        "page": source.get("page"),
        "locator": source.get("locator", ""),
        "quote": normalize_space(source.get("quote", "")),
    })


def element_id(case_id: str, kind: str, identifier: str) -> str:
    # Hash the unsanitized identifier to prevent suffix/category slug collisions.
    return f"{slug(case_id)}_{kind}_{slug(identifier)}_{stable_digest(str(identifier), 8)}"


class RunLogger:
    """Append-only JSONL run log; timestamps and durations are metadata."""

    def __init__(self, stage: str):
        ensure_dirs()
        self.stage = stage
        self.path = WORK / "run.log"
        self.started = time.monotonic()

    def record(self, event: str, *, command: str | None = None,
               exit_code: int = 0, decision: str | None = None,
               details: Any = None) -> None:
        record = {
            "timestamp": utc_now(),
            "stage": self.stage,
            "event": event,
            "command": command,
            "exit_code": exit_code,
            "elapsed_ms": round((time.monotonic() - self.started) * 1000, 3),
            "decision": decision,
            "details": details,
        }
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")

    def command(self, argv: list[str], *, timeout: int = 90) -> subprocess.CompletedProcess[str]:
        started = time.monotonic()
        try:
            result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
            code = result.returncode
        except (OSError, subprocess.TimeoutExpired) as exc:
            result = subprocess.CompletedProcess(argv, 127, "", str(exc))
            code = 127
        self.record(
            "command",
            command=" ".join(argv),
            exit_code=code,
            details={"stdout": result.stdout[-4000:], "stderr": result.stderr[-4000:]},
        )
        self.record("command_duration", details={"duration_ms": round((time.monotonic() - started) * 1000, 3)})
        return result


def dependency_paths(stage: str) -> list[Path]:
    work_names = {
        "1_extraction": ["materials.json", "entities.draft.json", "relations.draft.json"],
        "2_spec": ["materials.json", "env_summary.json", "entities.json", "relations.json",
                   "uncertainties.stage1.json", "figure_spec.draft.json"],
        "3_layout": ["figure_spec.json", "entities.json", "relations.json", "conflicts.json"],
        "4_render": ["figure_spec.json", "layout.json"],
        "5_export": ["figure_spec.json", "layout.json", "env_summary.json"],
        "6_verify": ["figure_spec.json", "layout.json", "mapping.json", "export_report.json", "materials.json"],
        "7_output": ["input_summary.json", "figure_spec.json", "verification.json", "export_report.json", "mapping.json",
                     "figure_manifest.md", "provenance.json", "geometry_metrics.json"],
    }
    paths = [WORK / name for name in work_names.get(stage, [])]
    if stage == "0_inputs":
        paths.extend(path for path in INPUT.rglob("*") if path.is_file())
    if stage == "1_extraction":
        paths.append(SKILL_ROOT / "references" / "relation_vocabulary.json")
    if stage == "2_spec":
        paths.extend([SKILL_ROOT / "references" / "color_legend.json",
                      SKILL_ROOT / "references" / "export_presets.json"])
    if stage == "3_layout":
        paths.extend(path for path in WORK.glob("*_chart_provenance.json"))
    if stage == "5_export":
        paths.extend(path for path in WORK.glob("*.editable.svg"))
    if stage == "6_verify":
        paths.extend(path for pattern in ("*_data.csv", "*_data_snapshot.csv") for path in WORK.glob(pattern))
        paths.extend(path for path in (OUTPUT / "figures").glob("*.editable.svg"))
    if stage == "7_output":
        paths.append(INPUT / "case.json")
        paths.extend(path for path in (OUTPUT / "figures").glob("*"))
    if stage in {"2_spec", "3_layout", "4_render"}:
        spec_path = WORK / ("figure_spec.draft.json" if stage == "2_spec" else "figure_spec.json")
        if spec_path.is_file():
            try:
                spec_data = read_json(spec_path)
                figures = spec_data.get("figures", [spec_data.get("figure")] if spec_data.get("figure") else [])
                for figure in figures:
                    if figure.get("mode") == "edit" and figure.get("base_svg"):
                        paths.append(INPUT / figure["base_svg"])
            except (ValueError, TypeError, AttributeError):
                pass
    return sorted(set(paths), key=lambda path: str(path))


def dependency_fingerprint(stage: str) -> dict[str, Any]:
    return {str(path): sha256_file(path) if path.is_file() else None for path in dependency_paths(stage)}


def checkpoint(stage: str, status: str, artifacts: Iterable[str], started: float,
               details: dict[str, Any] | None = None) -> None:
    metadata = dict(details or {})
    metadata["dependency_sha256"] = dependency_fingerprint(stage)
    write_json(WORK / f"checkpoint_{stage}.json", {
        "stage": stage,
        "status": status,
        "artifacts": sorted(str(item) for item in artifacts),
        "completed_at": utc_now(),
        "duration_ms": round((time.monotonic() - started) * 1000, 3),
        "details": metadata,
    })


def stage_succeeded(stage: str) -> bool:
    path = WORK / f"checkpoint_{stage}.json"
    return path.is_file() and read_json(path).get("status") == "success"


def resume_skip(stage: str, logger: RunLogger) -> bool:
    """Skip successful stages only in explicit resume mode within one case workdir."""
    if os.environ.get("SKILL_RESUME") == "1" and stage_succeeded(stage):
        checkpoint_data = read_json(WORK / f"checkpoint_{stage}.json")
        artifacts_exist = all(Path(item).is_file() for item in checkpoint_data.get("artifacts", []))
        unchanged = checkpoint_data.get("details", {}).get("dependency_sha256") == dependency_fingerprint(stage)
        if artifacts_exist and unchanged:
            logger.record("stage_skipped", decision="successful checkpoint, existing artifacts, and unchanged dependency hashes reused")
            return True
        logger.record("resume_rejected", decision="artifact missing or dependency hash changed; stage will rerun")
    return False


def command_string() -> str:
    return " ".join([sys.executable] + sys.argv)


def finish(stage: str, logger: RunLogger, started: float, artifacts: Iterable[str],
           details: dict[str, Any] | None = None) -> None:
    checkpoint(stage, "success", artifacts, started, details)
    logger.record("stage_success", details=details)


def case_identifier(case: dict[str, Any]) -> str:
    value = case.get("case_id", case.get("id", "case"))
    return str(value)


def relative_input_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(INPUT.resolve()).as_posix()
    except (ValueError, OSError):
        return path.name


def copy_incremental(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    shutil.copyfile(source, temporary)
    os.replace(temporary, destination)


def budget_state() -> dict[str, Any]:
    path = WORK / "budget.json"
    if path.is_file():
        return read_json(path)
    return {"model_calls": 0, "max_model_calls": 64, "started_at": utc_now(), "warnings": []}


def budget_guard(stage: str, logger: RunLogger) -> bool:
    """Return True when work must stop and finalize the best current artifacts."""
    state = budget_state()
    calls = int(state.get("model_calls", 0))
    maximum = int(state.get("max_model_calls", 64))
    if calls >= maximum - 2:
        logger.record("budget_stop", decision="reserve final calls and jump to stage7",
                      details={"stage": stage, "model_calls": calls})
        return True
    started_at = state.get("started_at_epoch", time.time())
    elapsed = time.time() - float(started_at)
    if elapsed >= 880:
        logger.record("budget_stop", decision="900 second reserve reached; jump to stage7",
                      details={"stage": stage, "elapsed_s": round(elapsed, 3)})
        return True
    return False
