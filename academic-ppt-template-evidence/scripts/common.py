#!/usr/bin/env python3
"""Shared, deterministic helpers. No paper-specific content is stored here."""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Any, Iterable

UTC = lambda: dt.datetime.now(dt.timezone.utc).isoformat()
NUMBER_RE = re.compile(r"(?<![\w.])[-+−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:\s*[eE][-+]?\d+)?\s*(?:%|ppm|ms|s|x|×|k|M|B)?(?![A-Za-z])(?!\.?\d)")


def skill_root() -> Path:
    return Path(__file__).resolve().parents[1]


def load_rules() -> dict[str, Any]:
    return read_json(skill_root() / "rules" / "defaults.json")


def read_json(path: str | Path, default: Any = None) -> Any:
    p = Path(path)
    if not p.exists():
        return default
    with p.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def atomic_text(path: str | Path, text: str) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=p.name + ".", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp, p)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)


def write_json(path: str | Path, data: Any) -> None:
    atomic_text(path, json.dumps(data, ensure_ascii=False, indent=2, sort_keys=False) + "\n")


def sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def file_record(path: str | Path, base: str | Path | None = None) -> dict[str, Any]:
    p = Path(path).resolve()
    name = str(p.relative_to(Path(base).resolve())) if base and p.is_relative_to(Path(base).resolve()) else str(p)
    return {"path": name, "sha256": sha256(p), "bytes": p.stat().st_size}


def setup_logging(work: str | Path, name: str) -> logging.Logger:
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    fmt = logging.Formatter("%(asctime)sZ %(levelname)s " + name + " %(message)s", "%Y-%m-%dT%H:%M:%S")
    for handler in (logging.FileHandler(work / "run.log", encoding="utf-8"), logging.StreamHandler(sys.stdout)):
        handler.setFormatter(fmt)
        logger.addHandler(handler)
    return logger


def run_cmd(args: list[str], logger: logging.Logger | None = None, timeout: int = 180,
            cwd: str | Path | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    if logger:
        logger.info("exec %s", " ".join(args))
    try:
        proc = subprocess.run(args, cwd=cwd, text=True, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        if check:
            raise RuntimeError(f"command unavailable or timed out: {args[0]}: {exc}") from exc
        return subprocess.CompletedProcess(args, 127, "", str(exc))
    if logger and proc.stdout.strip():
        logger.info("command output: %s", proc.stdout.strip()[-6000:])
    if check and proc.returncode:
        raise RuntimeError(f"command failed ({proc.returncode}): {' '.join(args)}\n{proc.stdout[-4000:]}")
    return proc


def update_manifest(path: str | Path, stage: str, patch: dict[str, Any],
                    records: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Append an auditable stage record; no caller can directly set final success."""
    manifest = read_json(path, {})
    now = UTC()
    manifest.setdefault("schema_version", "2.0")
    manifest.setdefault("created_at", now)
    manifest.setdefault("stages", [])
    manifest.setdefault("change_records", [])
    manifest.setdefault("current", {})
    manifest.update(patch)
    if manifest.get("constraints", {}).get("case_id"):
        manifest["case_id"] = manifest["constraints"]["case_id"]
    values = [str(value).lower() for value in patch.values() if isinstance(value, str)]
    errors = patch.get("errors") or patch.get("figure_errors") or []
    stage_status = "failed" if errors or any(value in {"failed", "fail"} for value in values) else "partial" if any(value in {"partial", "warn", "warning", "passed_with_warnings", "success_with_warnings"} for value in values) else "success"
    outputs = []
    for value in patch.values():
        if isinstance(value, str) and Path(value).is_file():
            outputs.append(file_record(value))
    manifest["stages"].append({"stage": stage, "script_version": "2.0.0", "parameters": {}, "inputs": [],
                               "outputs": outputs, "started_at": now, "finished_at": now, "status": stage_status,
                               "failure_reason": "; ".join(map(str, errors)) if errors else None})
    manifest["current"].update(patch)
    manifest["current"].update({"stage": stage, "status": stage_status, "updated_at": now})
    if records:
        manifest["change_records"].extend(records)
    write_json(path, manifest)
    return manifest


def record(stage: str, action: str, reason: str, target: str,
           before: Any = None, after: Any = None, severity: str = "INFO") -> dict[str, Any]:
    return {"at": UTC(), "stage": stage, "action": action, "reason": reason,
            "target": target, "before": before, "after": after, "severity": severity}


def find_inputs(input_dir: str | Path, suffixes: Iterable[str]) -> list[Path]:
    root = Path(input_dir)
    allowed = {s.lower() for s in suffixes}
    return sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in allowed)


def normalize_number(token: str) -> str:
    value = token.strip().replace("−", "-").replace(",", "").replace(" ", "")
    value = value.replace("×", "x")
    match = re.match(r"^([-+]?(?:\d+(?:\.\d+)?)(?:[eE][-+]?\d+)?)(.*)$", value)
    if not match:
        return value
    number, unit = match.groups()
    try:
        number = format(float(number), ".10g")
    except ValueError:
        pass
    return number + unit


def numbers(text: str) -> list[str]:
    return [normalize_number(m.group(0)) for m in NUMBER_RE.finditer(text or "")]


def clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def sentence_clip(text: str, max_chars: int) -> str:
    """Clip at a clause/sentence boundary; never alter numeric tokens."""
    text = clean_text(text)
    if len(text) <= max_chars:
        return text
    prefix = text[:max_chars + 1]
    boundaries = [prefix.rfind(mark) for mark in (". ", "; ", "；", "。", ", ", "，", " ")]
    cut = max(boundaries)
    if cut < max(20, max_chars // 2):
        cut = max_chars
    if cut < len(text) and re.match(r"\d", text[cut]) and re.search(r"(?:\d|[.,])$", prefix[:cut]):
        word_start = prefix.rfind(" ", 0, cut)
        if word_start >= 20:
            cut = word_start
    # A trailing decimal/thousands separator is a mid-token clip even when the next character is a digit.
    if re.search(r"\d[.,]$", prefix[:cut]):
        word_start = prefix.rfind(" ", 0, cut)
        if word_start >= 20:
            cut = word_start
    return prefix[:cut].rstrip(" ,;，；.") + " …"


def deep_get(mapping: Any, names: Iterable[str], default: Any = None) -> Any:
    wanted = {n.lower() for n in names}
    queue = [mapping]
    while queue:
        item = queue.pop(0)
        if isinstance(item, dict):
            for key, value in item.items():
                if str(key).lower() in wanted and not isinstance(value, (dict, list)):
                    return value
            queue.extend(item.values())
        elif isinstance(item, list):
            queue.extend(item)
    return default


def case_constraints(case: dict[str, Any], task_text: str) -> dict[str, Any]:
    count = deep_get(case, ("slide_count", "slides", "num_slides", "page_count", "max_slides"))
    if count is None:
        match = re.search(r"(?:slide(?: count|s)?|页数|共)\D{0,12}(\d{1,2})(?:\s*(?:slides?|页))", task_text, re.I)
        count = int(match.group(1)) if match else 10
    try:
        count = int(count)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid requested slide count: {count!r}") from exc
    if count < 1:
        raise ValueError(f"requested slide count must be positive, got {count}")
    minutes = deep_get(case, ("duration_minutes", "minutes", "time_minutes", "presentation_minutes"), 10)
    try:
        minutes = float(minutes)
    except (TypeError, ValueError):
        minutes = 10.0
    if minutes <= 0:
        raise ValueError(f"presentation duration must be positive, got {minutes}")
    audience = deep_get(case, ("audience", "target_audience"), "research audience")
    case_id = deep_get(case, ("case_id", "id"), "unknown-case")
    return {"case_id": str(case_id), "slide_count": count, "duration_minutes": minutes,
            "audience": str(audience)}


def public_result(output: str | Path, case_id: str, status: str, reason: str = "") -> dict[str, Any]:
    if status not in {"success", "partial", "failed"}:
        raise ValueError(f"Invalid public status: {status}")
    return {
        "case_id": case_id, "status": status,
        "artifacts": {"pptx": "deck.pptx", "pdf": "rendered.pdf", "previews": "previews/",
                      "mainline": "mainline.json", "page_plan": "page_plan.json",
                      "evidence_map": "evidence_map.json", "evidence_audit": "evidence_audit.json",
                      "numeric_audit": "numeric_audit.json", "narrative_audit": "narrative_audit.json",
                      "speaker_notes": "deck.pptx#notes", "slide_time_budget": "slide_time_budget.json",
                      "editable_object_audit": "editable_object_audit.json", "template_report": "template_report.json",
                      "render_report": "render_report.json", "visual_review": "visual_review.json",
                      "manifest": "manifest.json", "changelog": "CHANGELOG.md", "report": "REPORT.md"},
        "sources": [], "uncertainty": ([reason] if reason else []),
        "change_records": [], "metrics": {}, "validation": {}, "output_contract": {},
    }


def copy_streams(src: Path, dst: Path) -> None:
    """Binary copy for runtime artifacts only, never for Skill resources."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    with src.open("rb") as rf, dst.open("wb") as wf:
        for block in iter(lambda: rf.read(1024 * 1024), b""):
            wf.write(block)
