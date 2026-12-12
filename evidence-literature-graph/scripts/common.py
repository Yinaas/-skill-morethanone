#!/usr/bin/env python3
"""Shared deterministic utilities; no scientific extraction is performed here."""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

ENTITY_TYPES = {"researcher", "material", "method", "task", "metric", "conclusion"}
RELATION_TYPES = {"uses", "performs", "measures", "compares", "outperforms", "supports", "contradicts"}
ASSERTION_ROLES = {"direct_author_claim", "authors_report_about_others", "quoted_or_background", "unclear"}
STRENGTHS = {"direct", "secondary", "tentative", "co_occurrence_only"}


def utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


def load_json(path: str | Path, default: Any = None) -> Any:
    p = Path(path)
    if not p.exists():
        return default
    with p.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: str | Path, value: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    temp = p.with_name(p.name + ".tmp")
    with temp.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=False)
        handle.write("\n")
    os.replace(temp, p)


def norm_space(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def norm_name(text: Any) -> str:
    text = norm_space(text).casefold()
    text = text.replace("–", "-").replace("—", "-").replace("−", "-")
    return re.sub(r"[^\w\-\+\./%]+", "", text, flags=re.UNICODE)


def stable_id(prefix: str, *parts: Any, length: int = 14) -> str:
    payload = "\x1f".join(norm_space(part) for part in parts)
    return prefix + "_" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:length]


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def paragraph_key(source_id: str, paragraph_id: str) -> str:
    return source_id + "\u241f" + paragraph_id


def index_paragraphs(source_paragraphs: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    records = source_paragraphs.get("paragraphs", [])
    return {(r["source_id"], r["paragraph_id"]): r for r in records}


def validate_evidence(evidence: Any, paragraphs: dict[tuple[str, str], dict[str, Any]]) -> tuple[bool, str]:
    if not isinstance(evidence, dict):
        return False, "evidence is not an object"
    missing = [key for key in ("source_id", "paragraph_id", "quote") if not norm_space(evidence.get(key))]
    if missing:
        return False, "missing evidence fields: " + ",".join(missing)
    key = (str(evidence["source_id"]), str(evidence["paragraph_id"]))
    if key not in paragraphs:
        return False, "unknown source_id/paragraph_id: " + "/".join(key)
    source_text = norm_space(paragraphs[key].get("text", ""))
    quote = norm_space(evidence.get("quote", ""))
    if quote not in source_text:
        return False, "quote is not a verbatim substring of the indexed paragraph"
    return True, "ok"


def evidence_for(record: dict[str, Any]) -> list[dict[str, Any]]:
    evidence = record.get("evidence")
    if isinstance(evidence, list):
        return evidence
    singular = {k: record.get(k) for k in ("source_id", "paragraph_id", "quote", "section", "assertion_role", "strength") if record.get(k) is not None}
    return [singular] if singular else []


def append_trace(work: str | Path, stage: str, status: str, detail: Any = None) -> None:
    path = Path(work) / "trace.jsonl"
    row = {"timestamp": utc_now(), "stage": stage, "status": status, "detail": detail}
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def short(value: Any, limit: int = 180) -> str:
    text = norm_space(value)
    return text if len(text) <= limit else text[:limit - 1] + "…"


def deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    result = dict(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result
