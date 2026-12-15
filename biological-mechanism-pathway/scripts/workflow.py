#!/usr/bin/env python3
"""Durable, hash-aware workflow state; state is evidence of executed stages only."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

VERSION = "3.0.0"
STATES = ("initialized", "input_parsed", "evidence_extracted", "semantic_reviewed", "spec_generated", "rendered", "validated", "exported", "completed", "partial", "failed")
ORDER = {name: index for index, name in enumerate(("initialized", "input_parsed", "spec_generated", "evidence_extracted", "rendered", "exported", "validated", "semantic_reviewed"))}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Workflow:
    def __init__(self, work: Path) -> None:
        self.path = work / "workflow-state.json"
        self.data: dict[str, Any] = {"schema_version": "1", "generator_version": VERSION, "state": "initialized", "history": [], "artifacts": {}}
        if self.path.is_file():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and loaded.get("state") in STATES and isinstance(loaded.get("history"), list):
                    self.data = loaded
            except (OSError, json.JSONDecodeError):
                self.data["recovery_warning"] = "Previous workflow state was unreadable; stages must rerun."

    def save(self) -> None:
        temporary = self.path.with_name(f".{self.path.name}.tmp-{os.getpid()}")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(self.data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, self.path)

    def transition(self, state: str, detail: str, artifacts: list[Path] | None = None) -> None:
        if state not in STATES:
            raise ValueError(f"Unknown workflow state {state}")
        current = self.data.get("state", "initialized")
        if state in ORDER and current in ORDER and ORDER[state] < ORDER[current]:
            raise ValueError(f"Illegal backward transition {current} -> {state}; use explicit recovery")
        self.data["state"] = state
        self.data["history"].append({"from": current, "to": state, "detail": detail})
        for path in artifacts or []:
            if path.is_file():
                self.data["artifacts"][str(path)] = {"sha256": digest(path), "size": path.stat().st_size}
        self.save()

    def recoverable(self, state: str, inputs: list[Path], artifacts: list[Path]) -> bool:
        """A completed stage is reusable only if all current inputs and outputs hash-match."""
        if self.data.get("state") not in STATES:
            return False
        record = next((item for item in reversed(self.data["history"]) if item.get("to") == state), None)
        if not isinstance(record, dict):
            return False
        expected = record.get("input_hashes", {})
        current = {str(path): digest(path) for path in inputs if path.is_file()}
        if set(current) != set(expected) or current != expected:
            return False
        return all(path.is_file() and self.data.get("artifacts", {}).get(str(path), {}).get("sha256") == digest(path) for path in artifacts)

    def complete_stage(self, state: str, detail: str, inputs: list[Path], artifacts: list[Path]) -> None:
        missing_inputs = [str(path) for path in inputs if not path.is_file()]
        missing_artifacts = [str(path) for path in artifacts if not path.is_file()]
        if missing_inputs or missing_artifacts:
            raise FileNotFoundError(f"Cannot complete {state}: missing inputs={missing_inputs}, artifacts={missing_artifacts}")
        self.transition(state, detail, artifacts)
        self.data["history"][-1]["input_hashes"] = {str(path): digest(path) for path in inputs}
        self.data["history"][-1]["artifact_hashes"] = {str(path): digest(path) for path in artifacts}
        self.save()
