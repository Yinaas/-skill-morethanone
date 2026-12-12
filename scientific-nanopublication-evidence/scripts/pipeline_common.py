#!/usr/bin/env python3
"""Shared deterministic helpers for the Nanopublication pipeline.

This module has no network or LLM behavior. Run with --help for a summary.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

SKILL_VERSION = "nanopub-deterministic-1.0.0"
STATUS_VALUES = {"success", "partial", "cannot_determine", "refused"}
EVIDENCE_TYPES = {"direct", "indirect_inference", "figure", "table", "supplementary"}
SUFFICIENCY_VALUES = {"minimal_sufficient", "partial", "scattered"}
CONFIDENCE_VALUES = {"high", "medium", "low"}
QUALIFIER_KEYS = ("population", "condition", "dose", "time", "magnitude", "direction")
FIXED_RESULT_KEYS = {
    "case_id", "nanopublications", "run_status", "sources", "uncertainty",
    "change_records", "metrics",
}


def utc_now() -> str:
    """Return a real timestamp; timestamps are never used to derive run identity."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str | None:
    p = Path(path)
    if not p.is_file():
        return None
    h = hashlib.sha256()
    with p.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def read_json(path: str | Path) -> Any:
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: str | Path, value: Any) -> None:
    """Atomically write stable, UTF-8 JSON."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=p.name + ".", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, sort_keys=True, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, p)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    p = Path(path)
    if not p.is_file():
        return rows
    with p.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"{p}:{line_number}: expected a JSON object")
            value["_line_number"] = line_number
            rows.append(value)
    return rows


def write_jsonl(path: str | Path, rows: Iterable[dict[str, Any]]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=p.name + ".", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            for row in rows:
                clean = {k: v for k, v in row.items() if k != "_line_number"}
                handle.write(json.dumps(clean, ensure_ascii=False, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, p)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def normalize_text(value: Any) -> str:
    """NFC and whitespace normalization used identically by verify and validate."""
    if value is None:
        return ""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(value))).strip()


def normalized_semantic(value: Any) -> str:
    return normalize_text(value).casefold()


def null_or_text(value: Any) -> str | None:
    if value is None:
        return None
    text = normalize_text(value)
    return text if text else None


def file_digest_json(path: str | Path) -> tuple[Any, str]:
    raw = Path(path).read_bytes()
    return json.loads(raw.decode("utf-8-sig")), sha256_bytes(raw)


def derive_run_id(case_id: str, skill_version: str, input_hashes: dict[str, str | None]) -> str:
    canonical = json.dumps(
        {"case_id": case_id, "skill_version": skill_version, "input_sha256": input_hashes},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    return "run-" + hashlib.sha256(canonical).hexdigest()[:20]


def assertion_id(case_id: str, assertion: dict[str, Any]) -> str:
    """Hash only semantic content and case identity, never source wording or time."""
    qualifiers = assertion.get("qualifiers") or {}
    semantic = {
        "case_id": case_id,
        "subject": normalized_semantic((assertion.get("subject") or {}).get("normalized")
                                       or (assertion.get("subject") or {}).get("text")),
        "relation": normalized_semantic(assertion.get("relation")),
        "object": normalized_semantic((assertion.get("object") or {}).get("normalized")
                                      or (assertion.get("object") or {}).get("text")),
        "qualifiers": {k: normalized_semantic(qualifiers.get(k)) for k in QUALIFIER_KEYS},
        "negation": bool(assertion.get("negation", False)),
    }
    raw = json.dumps(semantic, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "a-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]


def ensure_entity(value: Any, is_object: bool = False) -> dict[str, Any]:
    if not isinstance(value, dict):
        value = {"text": "" if value is None else value}
    text = null_or_text(value.get("text")) or ""
    normalized = null_or_text(value.get("normalized")) or normalized_semantic(text)
    result: dict[str, Any] = {
        "text": text,
        "normalized": normalized,
        "entity_type": null_or_text(value.get("entity_type")),
    }
    if is_object:
        result["value"] = value.get("value") if value.get("value") is not None else None
        result["unit"] = null_or_text(value.get("unit"))
    return result


def ensure_assertion(value: Any, case_id: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("assertion must be an object")
    qualifiers_in = value.get("qualifiers") if isinstance(value.get("qualifiers"), dict) else {}
    qualifiers = {k: null_or_text(qualifiers_in.get(k)) for k in QUALIFIER_KEYS}
    linked = value.get("linked_from", [])
    if isinstance(linked, str):
        linked = [linked]
    if not isinstance(linked, list):
        linked = []
    assertion = {
        "subject": ensure_entity(value.get("subject")),
        "relation": normalized_semantic(value.get("relation")).replace(" ", "_"),
        "relation_raw": null_or_text(value.get("relation_raw"))
                        or null_or_text(value.get("relation")) or "",
        "object": ensure_entity(value.get("object"), is_object=True),
        "qualifiers": qualifiers,
        "negation": bool(value.get("negation", False)),
        "statement_text": null_or_text(value.get("statement_text")) or "",
        "linked_from": sorted({str(v) for v in linked if v}),
    }
    # A missing ID is safe; callers assign the deterministic semantic ID.
    return assertion


def empty_provenance() -> dict[str, Any]:
    return {
        "paper_title": None, "authors": None, "year": None, "journal": None,
        "doi": None, "version": None, "extracted_at": None,
        "skill_version": SKILL_VERSION, "pipeline_run_id": None,
    }


def empty_locator() -> dict[str, Any]:
    return {
        "page": None, "section": None, "paragraph_id": None, "sentence_id": None,
        "char_start": None, "char_end": None, "figure_id": None, "table_id": None,
    }


def ensure_locator(value: Any) -> dict[str, Any]:
    result = empty_locator()
    if isinstance(value, dict):
        for key in result:
            if key in value:
                result[key] = value[key]
    return result


def ensure_evidence(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        value = {"quote": "" if value is None else value}
    evidence_type = value.get("evidence_type")
    if evidence_type not in EVIDENCE_TYPES:
        evidence_type = "indirect_inference"
    sufficiency = value.get("sufficiency")
    if sufficiency not in SUFFICIENCY_VALUES:
        sufficiency = "partial"
    result = {
        "quote": "" if value.get("quote") is None else str(value.get("quote")),
        "evidence_type": evidence_type,
        "locator": ensure_locator(value.get("locator")),
        "verified": bool(value.get("verified", False)),
        "sufficiency": sufficiency,
    }
    # Verification annotations are deliberately additive and do not alter quotes.
    for key in ("verification_status", "status_reason"):
        if key in value:
            result[key] = value[key]
    return result


def make_nanopublication(assertion: dict[str, Any], case_id: str) -> dict[str, Any]:
    clean_assertion = ensure_assertion(assertion, case_id)
    return {
        "id": assertion_id(case_id, clean_assertion),
        "assertion": clean_assertion,
        "evidence": [],
        "provenance": empty_provenance(),
        "confidence": {"level": "low", "rationale": ""},
        "status": "partial",
        "status_reason": "EVIDENCE_NOT_FOUND",
    }


def contract_field_specs(contract: Any) -> dict[str, Any]:
    """Accept common dynamic contract encodings without guessing their values."""
    if isinstance(contract, dict) and "output_contract" in contract:
        contract = contract["output_contract"]
    if isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict):
            return dict(contract["properties"])
        fields = contract.get("fields")
        if isinstance(fields, list):
            specs = {}
            for field in fields:
                if isinstance(field, str):
                    specs[field] = {}
                elif isinstance(field, dict) and (field.get("name") or field.get("key") or field.get("field")):
                    name = field.get("name") or field.get("key") or field.get("field")
                    specs[str(name)] = field.get("schema", field)
            return specs
        if isinstance(fields, dict):
            return dict(fields)
        # A plain mapping is itself a field-to-schema contract, apart from wrappers.
        ignored = {"title", "description", "$schema", "type", "required", "additionalProperties"}
        return {k: v for k, v in contract.items() if k not in ignored}
    if isinstance(contract, list):
        specs: dict[str, Any] = {}
        for item in contract:
            if isinstance(item, (str, int, float)):
                specs[str(item)] = {}
            elif isinstance(item, dict) and (item.get("name") or item.get("key") or item.get("field")):
                name = item.get("name") or item.get("key") or item.get("field")
                specs[str(name)] = item.get("schema", item)
        return specs
    return {}


def placeholder_for(spec: Any) -> Any:
    if isinstance(spec, str) and spec in {"string", "object", "array", "number", "integer", "boolean", "null"}:
        spec = {"type": spec}
    if not isinstance(spec, dict):
        return None
    if "default" in spec:
        return spec["default"]
    typ = spec.get("type")
    if isinstance(typ, list):
        typ = next((t for t in typ if t != "null"), "null")
    if typ == "object" or "properties" in spec:
        properties = spec.get("properties") if isinstance(spec.get("properties"), dict) else {}
        return {key: placeholder_for(child) for key, child in properties.items()}
    if typ == "array" or "items" in spec:
        return []
    if typ == "string":
        return ""
    # Unknown numeric/boolean answers must not become plausible-looking facts.
    # null plus FIELD_MISSING is an honest placeholder even when a strict dynamic
    # contract later requires the final value to use the declared scalar type.
    if typ in ("number", "integer", "boolean"):
        return None
    return None


def extract_output_contract(case: dict[str, Any], task_text: str) -> tuple[Any, str]:
    if "output_contract" in case:
        return case["output_contract"], "case.json:output_contract"
    # Prefer JSON fenced blocks, then any balanced JSON object containing the key.
    candidates: list[str] = []
    for match in re.finditer(r"```(?:json)?\s*\n(.*?)```", task_text, re.I | re.S):
        candidates.append(match.group(1).strip())
    candidates.extend(line.strip() for line in task_text.splitlines() if "output_contract" in line)
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(value, dict) and "output_contract" in value:
            return value["output_contract"], "task.md:json"
        if isinstance(value, dict) and ("properties" in value or "fields" in value):
            return value, "task.md:json"
    # Locate a JSON object after an output_contract token, using the standard decoder.
    token = re.search(r'"?output_contract"?\s*[:=]', task_text, re.I)
    if token:
        rest = task_text[token.end():].lstrip()
        decoder = json.JSONDecoder()
        try:
            value, _ = decoder.raw_decode(rest)
            return value, "task.md:output_contract"
        except json.JSONDecodeError:
            pass
    return {}, "not_found"


def parse_pdf_path(case: dict[str, Any], explicit: str | None = None) -> str | None:
    if explicit:
        return explicit
    candidates: list[Any] = [case.get(k) for k in ("pdf", "pdf_path", "paper_pdf", "input_pdf")]
    for parent in ("inputs", "paper", "source"):
        obj = case.get(parent)
        if isinstance(obj, dict):
            candidates.extend(obj.get(k) for k in ("pdf", "pdf_path", "path"))
    def collect_paths(value: Any, depth: int = 0) -> None:
        if depth > 5:
            return
        if isinstance(value, dict):
            for key in ("pdf", "pdf_path", "path", "file", "file_path", "filename"):
                item = value.get(key)
                if isinstance(item, str) and item.strip().lower().endswith(".pdf"):
                    candidates.append(item)
            for key in ("materials", "files", "attachments", "resources", "inputs"):
                if key in value:
                    collect_paths(value[key], depth + 1)
        elif isinstance(value, list):
            for item in value:
                collect_paths(item, depth + 1)
        elif isinstance(value, str) and value.strip().lower().endswith(".pdf"):
            candidates.append(value)
    collect_paths(case)
    for value in candidates:
        if isinstance(value, str) and value.strip():
            return value
    return None


def metadata_provenance(case: dict[str, Any], extraction: dict[str, Any],
                        skill_version: str, run_id: str) -> dict[str, Any]:
    metadata = extraction.get("metadata") if isinstance(extraction.get("metadata"), dict) else {}
    paper = case.get("paper") if isinstance(case.get("paper"), dict) else {}
    authors = case.get("authors", paper.get("authors"))
    if authors is None and metadata.get("author"):
        if isinstance(metadata["author"], list):
            authors = metadata["author"]
        else:
            authors = [v.strip() for v in re.split(r";|\band\b", str(metadata["author"])) if v.strip()]
    if isinstance(authors, str):
        authors = [authors]
    if not isinstance(authors, list) or not authors:
        authors = None
    else:
        authors = [str(v) for v in authors]
    year = case.get("year", paper.get("year", metadata.get("year")))
    if isinstance(year, str) and year.isdigit():
        year = int(year)
    if not isinstance(year, int):
        year = None
    return {
        "paper_title": null_or_text(case.get("paper_title", paper.get("title", metadata.get("title")))),
        "authors": authors,
        "year": year,
        "journal": null_or_text(case.get("journal", paper.get("journal", metadata.get("journal")))),
        "doi": null_or_text(case.get("doi", paper.get("doi", metadata.get("doi")))),
        "version": null_or_text(case.get("version", paper.get("version", metadata.get("version")))), 
        "extracted_at": null_or_text(extraction.get("extracted_at")),
        "skill_version": skill_version,
        "pipeline_run_id": run_id,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=SKILL_VERSION)
    return parser


def main() -> int:
    build_parser().parse_args()
    print("Shared helpers only; use run_pipeline.sh for orchestration.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
