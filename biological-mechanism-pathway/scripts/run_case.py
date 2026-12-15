#!/usr/bin/env python3
"""Deterministic two-stage orchestration for mechanism, chart, and edit cases.

The agent remains responsible for scientific extraction and rubric review.  This
script resolves only explicit evidence references, runs real tools, and always
attempts honest finalization.  It makes no model requests.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any, Iterable
import xml.etree.ElementTree as ET
from workflow import Workflow
from render import panel_plan, slug

VERSION = "3.0.0"
ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
STYLE = ROOT / "config" / "style.json"


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def atomic_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        with temporary.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def atomic_json(path: Path, value: Any) -> None:
    atomic_bytes(path, (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def copy_preserving_bytes(source: Path, destination: Path) -> None:
    data = source.read_bytes()
    atomic_bytes(destination, data)
    if destination.read_bytes() != data:
        raise IOError(f"Byte-preserving copy failed: {destination}")


def request_ledger(work: Path) -> dict[str, Any]:
    path = work / "request-ledger.json"
    existing: dict[str, Any] = {}
    if path.is_file():
        try:
            loaded = load_json(path)
            if isinstance(loaded, dict):
                existing = loaded
        except Exception:
            existing = {"ledger_read_error": "Previous request-ledger.json was unreadable; prior agent entries could not be recovered."}
    script = existing.get("script") if isinstance(existing.get("script"), dict) else {}
    script = {**script, "model_requests": 0, "orchestrator_version": VERSION}
    existing["schema_version"] = existing.get("schema_version", "1")
    existing["script"] = script
    existing["agent"] = existing.get("agent", []) if isinstance(existing.get("agent", []), list) else []
    existing["note"] = "Scripts make no model calls. Agent entries are supplied by the runtime/agent and are empty when unavailable."
    atomic_json(path, existing)
    return existing


class Checkpoints:
    def __init__(self, work: Path) -> None:
        self.path = work / "checkpoints.json"
        self.entries: list[dict[str, Any]] = []
        if self.path.is_file():
            try:
                loaded = load_json(self.path)
                entries = loaded.get("checkpoints") if isinstance(loaded, dict) else loaded
                if isinstance(entries, list):
                    self.entries = entries
            except Exception:
                self.entries = []

    def add(self, name: str, status: str, returncode: int | None, detail: Any = None, command: list[str] | None = None, stdout: str = "", stderr: str = "", fingerprint: str | None = None, outputs: list[str] | None = None, output_hashes: dict[str, str] | None = None) -> None:
        # Replace a prior same-named checkpoint so retries do not masquerade as independent passes.
        self.entries = [entry for entry in self.entries if entry.get("name") != name]
        self.entries.append({
            "name": name, "status": status, "returncode": returncode, "detail": detail,
            "command": command, "stdout": stdout[-4000:], "stderr": stderr[-4000:],
            "fingerprint": fingerprint, "outputs": outputs or [], "output_hashes": output_hashes or {},
        })
        self.save()

    def save(self) -> None:
        atomic_json(self.path, {"schema_version": "1", "generator_version": VERSION, "checkpoints": self.entries})

    def get(self, name: str) -> dict[str, Any] | None:
        return next((entry for entry in self.entries if entry.get("name") == name), None)


def command_fingerprint(arguments: list[str], inputs: list[Path]) -> str:
    payload = {"arguments": arguments, "inputs": {str(path): sha256(path) for path in inputs}}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def run_tool(checkpoints: Checkpoints, name: str, arguments: list[str], work: Path, *, resume: bool = False, inputs: list[Path] | None = None, outputs: list[Path] | None = None) -> int:
    """Run without shell; resume only on exact command/input/output hash matches."""
    inputs = inputs or []
    outputs = outputs or []
    fingerprint = command_fingerprint(arguments, inputs)
    previous = checkpoints.get(name)
    if resume and previous and previous.get("status") == "passed" and previous.get("fingerprint") == fingerprint:
        recorded = [Path(value) for value in previous.get("outputs", [])]
        expected = outputs or recorded
        current_hashes = {str(path): sha256(path) for path in expected if path.is_file()}
        if expected and recorded == outputs and current_hashes == previous.get("output_hashes") and len(current_hashes) == len(expected):
            checkpoints.add(name, "passed", None, {"resumed": True, "input_output_hashes_verified": True}, command=arguments, fingerprint=fingerprint, outputs=[str(path) for path in outputs], output_hashes=current_hashes)
            print(f"Resumed {name}: command, input and output presence/hash preconditions matched")
            return 0
    recorded_code: int | None
    try:
        completed = subprocess.run(arguments, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=600, check=False)
        code = recorded_code = completed.returncode
        stdout, stderr = completed.stdout, completed.stderr
        detail = None
    except subprocess.TimeoutExpired as exc:
        code, recorded_code = 124, None
        stdout = exc.stdout if isinstance(exc.stdout, str) else ""
        stderr = (exc.stderr if isinstance(exc.stderr, str) else "") + f"\nTimed out after {exc.timeout} seconds"
        detail = "Timed out; no actual process return code is available (orchestrator control code 124)."
    except OSError as exc:
        code, recorded_code, stdout, stderr = 127, None, "", f"{type(exc).__name__}: {exc}"
        detail = "Process launch failed; no actual process return code is available (orchestrator control code 127)."
    checkpoints.add(name, "passed" if code == 0 else "failed", recorded_code, detail=detail, command=arguments, stdout=stdout, stderr=stderr, fingerprint=fingerprint, outputs=[str(path) for path in outputs], output_hashes={str(path): sha256(path) for path in outputs if path.is_file()})
    if stdout:
        sys.stdout.write(stdout)
    if stderr:
        sys.stderr.write(stderr)
    return code


def prepare(input_dir: Path, work: Path, output: Path) -> int:
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    checkpoints = Checkpoints(work)
    code = run_tool(checkpoints, "preflight", [sys.executable, str(SCRIPTS / "preflight.py"), "--input", str(input_dir), "--work", str(work), "--output", str(output)], work)
    request_ledger(work)
    return code


def dict_entries(value: Any) -> Iterable[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from dict_entries(child)
    elif isinstance(value, list):
        for child in value:
            yield from dict_entries(child)


def evidence_ledger(work: Path) -> tuple[Any, Path | None]:
    for name in ("extracted-evidence.json", "evidence-ledger.json", "evidence.json"):
        path = work / name
        if path.is_file():
            return load_json(path), path
    return {}, None


def ledger_indexes(ledger: Any) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    evidence: dict[str, dict[str, Any]] = {}
    sources: dict[str, dict[str, Any]] = {}
    for item in dict_entries(ledger):
        for key in ("evidence_key", "evidence_id", "key", "id"):
            value = item.get(key)
            if isinstance(value, str) and value and (value not in evidence or item.get("quote") or item.get("source_ref")):
                evidence[value] = item
        source_id = item.get("source_id", item.get("id") if "quote" in item and "locator" in item else None)
        if isinstance(source_id, str) and source_id:
            sources.setdefault(source_id, item)
        nested = item.get("source")
        if isinstance(nested, dict):
            nested_id = nested.get("source_id", nested.get("id"))
            if isinstance(nested_id, str):
                sources[nested_id] = nested
    return evidence, sources


def as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def ref_keys(item: dict[str, Any]) -> list[Any]:
    refs: list[Any] = []
    for key in ("source_ref", "evidence_ref", "evidence_refs", "evidence_key", "evidence_keys", "source_key", "source_keys"):
        refs.extend(as_list(item.get(key)))
    return refs


def resolve_ref(ref: Any, evidence: dict[str, dict[str, Any]], sources: dict[str, dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any] | None, str | None]:
    evidence_key = None
    if isinstance(ref, str):
        evidence_key = ref
        if ref in evidence:
            entry = evidence[ref]
        elif ref in sources:
            return copy.deepcopy(sources[ref]), sources[ref], ref
        else:
            raise ValueError(f"Unresolved evidence/source reference: {ref}")
    elif isinstance(ref, dict):
        for key in ("evidence_key", "evidence_id", "key"):
            if isinstance(ref.get(key), str):
                evidence_key = ref[key]
                if evidence_key not in evidence:
                    raise ValueError(f"Unresolved evidence ledger key: {evidence_key}")
                entry = evidence[evidence_key]
                break
        else:
            if "source_ref" in ref:
                resolved, source, _ = resolve_ref(ref["source_ref"], evidence, sources)
                return resolved, source, evidence_key
            entry = ref
    else:
        raise ValueError(f"Evidence reference must be a key or object, got {type(ref).__name__}")
    nested_refs = as_list(entry.get("source_ref"))
    if nested_refs and all(isinstance(value, dict) for value in nested_refs):
        # A ledger entry with multiple references is handled by the caller one at a time.
        resolved = copy.deepcopy(nested_refs[0])
    else:
        source_value = entry.get("source")
        source_id = entry.get("source_id") or (source_value if isinstance(source_value, str) else None)
        source = sources.get(source_id) if isinstance(source_id, str) else None
        if source is None and isinstance(source_value, dict):
            source = source_value
        resolved = {
            "source_id": source_id or (source or {}).get("source_id") or (source or {}).get("id"),
            "locator": copy.deepcopy(entry.get("locator", (source or {}).get("locator"))),
            "quote": entry.get("quote", entry.get("statement", (source or {}).get("quote"))),
        }
        if isinstance(entry.get("sha256"), str):
            resolved["evidence_declared_sha256"] = entry["sha256"]
    source_id = resolved.get("source_id")
    source = sources.get(source_id) if isinstance(source_id, str) else None
    if source is None and isinstance(entry.get("source"), dict):
        source = entry["source"]
    return resolved, source, evidence_key


def source_file(ref: dict[str, Any], source: dict[str, Any] | None) -> str | None:
    for container in (ref, source or {}):
        for key in ("input_file", "file", "relative_path"):
            if isinstance(container.get(key), str):
                return container[key]
        locator = container.get("locator")
        if isinstance(locator, dict):
            for key in ("file", "input_file", "relative_path", "path"):
                if isinstance(locator.get(key), str):
                    return locator[key]
        if isinstance(container.get("path"), str) and "quote" in container:
            return container["path"]
    return None


def verify_source(ref: dict[str, Any], source: dict[str, Any] | None, manifest_files: dict[str, dict[str, Any]], input_dir: Path) -> dict[str, Any]:
    if not isinstance(ref.get("source_id"), str) or not ref["source_id"]:
        raise ValueError("Resolved source_ref requires source_id")
    if not isinstance(ref.get("locator"), dict) or not ref["locator"]:
        raise ValueError(f"Source {ref['source_id']} requires a nonempty object locator")
    if not isinstance(ref.get("quote"), str) or not ref["quote"].strip():
        raise ValueError(f"Source {ref['source_id']} requires a verbatim quote")
    relative = source_file(ref, source)
    record = manifest_files.get(ref["source_id"])
    if record is None and relative:
        normalized = relative.replace("\\", "/")
        if Path(normalized).is_absolute():
            try:
                normalized = Path(normalized).resolve().relative_to(input_dir.resolve()).as_posix()
            except ValueError:
                pass
        if normalized.startswith("/input/"):
            normalized = normalized[len("/input/"):]
        record = manifest_files.get(normalized) or manifest_files.get("input:" + normalized)
        relative = normalized
    if record is None:
        raise ValueError(f"Ledger source {ref['source_id']} cannot be matched to the input manifest")
    expected = record.get("sha256")
    declared = next((value for value in (
        (source or {}).get("sha256"), (source or {}).get("content_hash"),
        ref.get("sha256"), ref.get("content_hash"), ref.get("evidence_declared_sha256"),
    ) if isinstance(value, str) and value), None)
    if isinstance(declared, str) and declared.startswith("sha256:"):
        declared = declared[len("sha256:"):]
    if declared is not None and declared != expected:
        raise ValueError(f"Ledger source {ref['source_id']} sha256 does not match input manifest")
    actual_path = input_dir / record["path"]
    if not actual_path.is_file() or sha256(actual_path) != expected:
        raise ValueError(f"Input bytes for ledger source {ref['source_id']} do not match input manifest")
    quote_verified: bool | None = None
    if actual_path.suffix.lower() in {".txt", ".md", ".json", ".csv", ".tsv", ".svg"}:
        try:
            source_text = actual_path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(f"Text source {ref['source_id']} is not valid UTF-8") from exc
        if ref["quote"] not in source_text:
            raise ValueError(f"Verbatim quote for ledger source {ref['source_id']} was not found in {record['path']}")
        locator = ref["locator"]
        selected = locator.get("lines", locator.get("line"))
        if selected is not None:
            lines = source_text.splitlines(keepends=True)
            numbers = selected if isinstance(selected, list) else [selected]
            if not all(isinstance(number, int) and 1 <= number <= len(lines) for number in numbers) or ref["quote"] not in "".join(lines[number - 1] for number in numbers if isinstance(number, int) and 1 <= number <= len(lines)):
                raise ValueError(f"Quote for {ref['source_id']} is absent from its declared line locator")
        if isinstance(locator.get("json_pointer"), str):
            current: Any = json.loads(source_text)
            pointer = locator["json_pointer"]
            if pointer:
                for part in pointer.lstrip("/").split("/"):
                    part = part.replace("~1", "/").replace("~0", "~")
                    current = current[int(part)] if isinstance(current, list) else current[part]
            rendered = current if isinstance(current, str) else json.dumps(current, ensure_ascii=False)
            if ref["quote"] not in rendered:
                raise ValueError(f"Quote for {ref['source_id']} is absent from its declared JSON pointer")
        quote_verified = True
    result = copy.deepcopy(source or {})
    result.update({"source_id": ref["source_id"], "locator": copy.deepcopy(ref["locator"]), "quote": ref["quote"], "input_file": record["path"], "sha256": expected, "version": (source or {}).get("version", record.get("version", "sha256:" + expected))})
    result["hash_verified_against"] = "input-manifest.json"
    result["quote_verification"] = {"status": "passed" if quote_verified else "not_machine_checked_for_binary_source", "method": "exact UTF-8 substring" if quote_verified else "agent must verify the cited PDF/image region and locator"}
    return result


def resolve_mechanism(spec: dict[str, Any], ledger: Any, manifest: dict[str, Any], input_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    resolved = copy.deepcopy(spec)
    evidence, ledger_sources = ledger_indexes(ledger)
    manifest_files: dict[str, dict[str, Any]] = {}
    for record in manifest.get("files", []):
        if isinstance(record, dict) and record.get("readable_file"):
            manifest_files[record["path"]] = record
            manifest_files["input:" + record["path"]] = record
    original_sources = spec.get("sources", [])
    for source in original_sources if isinstance(original_sources, list) else []:
        if isinstance(source, dict):
            sid = source.get("source_id", source.get("id"))
            if isinstance(sid, str):
                ledger_sources.setdefault(sid, source)
    resolved_sources: dict[str, dict[str, Any]] = {}
    content_items: list[dict[str, Any]] = []
    collections = (("entities", "entity"), ("edges", "edge"), ("data_mappings", "data_mapping"), ("compartments", "compartment"), ("constraints", "constraint"), ("panels", "panel"), ("uncertainty", "uncertainty"), ("change_records", "change_record"), ("operations", "edit_operation"))
    for collection, kind in collections:
        entries = resolved.get(collection, [])
        if not isinstance(entries, list):
            continue
        for index, item in enumerate(entries):
            if not isinstance(item, dict):
                continue
            element_id = str(item.get("id", f"{kind}:{index}"))
            new_refs: list[dict[str, Any]] = []
            keys: list[str] = []
            locators: list[Any] = []
            raw_refs = ref_keys(item)
            for raw in raw_refs:
                # Expand a ledger entry containing an explicit list of source_ref objects.
                if isinstance(raw, str) and raw in evidence and isinstance(evidence[raw].get("source_ref"), list):
                    expanded = evidence[raw]["source_ref"]
                else:
                    expanded = [raw]
                for part in expanded:
                    ref, source, evidence_key = resolve_ref(part, evidence, ledger_sources)
                    verified = verify_source(ref, source, manifest_files, input_dir)
                    clean_ref = {"source_id": ref["source_id"], "locator": copy.deepcopy(ref["locator"]), "quote": ref["quote"]}
                    new_refs.append(clean_ref)
                    resolved_sources[ref["source_id"]] = verified
                    keys.append(evidence_key or ref["source_id"])
                    locators.append(copy.deepcopy(ref["locator"]))
            if raw_refs:
                # Renderer/validator accept one object or a list. Existing cardinality is retained where possible.
                original_ref = item.get("source_ref")
                item["source_ref"] = new_refs[0] if len(new_refs) == 1 and not isinstance(original_ref, list) else new_refs
            content_items.append({"element_id": element_id, "kind": kind, "evidence_keys": list(dict.fromkeys(keys)), "source_locators": locators})
    # Preserve valid sources not directly referenced (for compartments/constraints) and verify their hashes too.
    for sid, source in ledger_sources.items():
        if sid in resolved_sources:
            continue
        if isinstance(source, dict) and source.get("quote") and source.get("locator"):
            ref = {"source_id": sid, "locator": source["locator"], "quote": source["quote"]}
            resolved_sources[sid] = verify_source(ref, source, manifest_files, input_dir)
    resolved["sources"] = list(resolved_sources.values())
    content = {"schema_version": "1", "items": content_items, "elements": {item["element_id"]: {"kind": item["kind"], "evidence_keys": item["evidence_keys"], "source_locators": item["source_locators"]} for item in content_items}}
    return resolved, content


def generic_content_map(spec: dict[str, Any], ledger: Any, manifest: dict[str, Any], input_dir: Path) -> dict[str, Any]:
    """Map explicitly identified chart elements without inventing scientific links."""
    evidence, sources = ledger_indexes(ledger)
    manifest_files: dict[str, dict[str, Any]] = {}
    for record in manifest.get("files", []):
        if isinstance(record, dict) and record.get("readable_file"):
            manifest_files[record["path"]] = record
            manifest_files["input:" + record["path"]] = record
    items: list[dict[str, Any]] = []
    for element in dict_entries(spec):
        element_id = element.get("id", element.get("element_id"))
        refs = ref_keys(element)
        if not isinstance(element_id, (str, int)) or not refs:
            continue
        keys: list[str] = []
        locators: list[Any] = []
        for raw in refs:
            ref, source, evidence_key = resolve_ref(raw, evidence, sources)
            verify_source(ref, source, manifest_files, input_dir)
            keys.append(evidence_key or ref["source_id"])
            locators.append(copy.deepcopy(ref["locator"]))
        items.append({"element_id": str(element_id), "kind": "chart_element", "evidence_keys": list(dict.fromkeys(keys)), "source_locators": locators})
    return {"schema_version": "1", "items": items, "elements": {item["element_id"]: {"kind": item["kind"], "evidence_keys": item["evidence_keys"], "source_locators": item["source_locators"]} for item in items}}


def chart_content_map_from_svg(spec: dict[str, Any], svg_path: Path, ledger: Any, manifest: dict[str, Any], input_dir: Path) -> dict[str, Any]:
    """Map emitted chart element IDs to their actual source rows/cells and ledger keys."""
    evidence, sources = ledger_indexes(ledger)
    manifest_files: dict[str, dict[str, Any]] = {}
    for record in manifest.get("files", []):
        if isinstance(record, dict) and record.get("readable_file"):
            manifest_files[record["path"]] = record
            manifest_files["input:" + record["path"]] = record
    chart = spec.get("chart") if isinstance(spec.get("chart"), dict) else spec
    encodings = chart.get("encodings", []) if isinstance(chart, dict) else []
    root = ET.parse(svg_path).getroot()
    items: list[dict[str, Any]] = []
    for node in root.iter():
        element_id = node.attrib.get("id")
        if not element_id:
            continue
        classes = set(node.attrib.get("class", "").split())
        refs: list[Any] = []
        for attribute in ("data-encodings", "data-evidence-refs"):
            raw = node.attrib.get(attribute)
            if raw:
                decoded = json.loads(raw)
                if attribute == "data-encodings":
                    for encoding in decoded:
                        refs.extend(as_list(encoding.get("evidence_refs")))
                else:
                    refs.extend(as_list(decoded))
        if "error-bar" in classes or element_id == "legend:error":
            refs.extend(ref for encoding in encodings if isinstance(encoding, dict) and encoding.get("channel") == "error" for ref in as_list(encoding.get("evidence_refs")))
        if element_id in {"chart:x-axis", "chart:x-axis-title"}:
            refs.extend(ref for encoding in encodings if isinstance(encoding, dict) and encoding.get("channel") == "x" for ref in as_list(encoding.get("evidence_refs")))
        if element_id in {"chart:y-axis", "chart:y-axis-title"}:
            refs.extend(ref for encoding in encodings if isinstance(encoding, dict) and encoding.get("channel") == "y" for ref in as_list(encoding.get("evidence_refs")))
        if element_id.startswith("legend:group:"):
            refs.extend(ref for encoding in encodings if isinstance(encoding, dict) and encoding.get("channel") in {"fill", "marker"} for ref in as_list(encoding.get("evidence_refs")))
        if not refs:
            continue
        unique_refs: list[Any] = []
        seen_refs: set[str] = set()
        for ref in refs:
            fingerprint = json.dumps(ref, ensure_ascii=False, sort_keys=True)
            if fingerprint not in seen_refs:
                seen_refs.add(fingerprint)
                unique_refs.append(ref)
        keys: list[str] = []
        locators: list[Any] = []
        for raw in unique_refs:
            ref, source, evidence_key = resolve_ref(raw, evidence, sources)
            verify_source(ref, source, manifest_files, input_dir)
            locator = copy.deepcopy(ref["locator"])
            row = node.attrib.get("data-row")
            contributing_rows = json.loads(node.attrib.get("data-source-rows", "[]"))
            if row is not None and isinstance(locator, dict):
                locator["source_row"] = int(row)
                if contributing_rows:
                    locator["source_rows"] = contributing_rows
                for name, key in (("x", "data-cell-x"), ("y", "data-cell-y"), ("error", "data-cell-error")):
                    if node.attrib.get(key):
                        raw_cell = node.attrib[key]
                        try:
                            decoded_cell = json.loads(raw_cell)
                        except json.JSONDecodeError:
                            decoded_cell = raw_cell
                        locator[f"{name}_cells" if isinstance(decoded_cell, list) else f"{name}_cell"] = decoded_cell
            keys.append(evidence_key or ref["source_id"])
            locators.append(locator)
        items.append({
            "element_id": element_id,
            "kind": node.attrib.get("class", element_id.split(":", 1)[0]),
            "evidence_keys": list(dict.fromkeys(keys)),
            "source_locators": locators,
            "source_rows": json.loads(node.attrib["data-source-rows"]) if node.attrib.get("data-source-rows") else ([int(node.attrib["data-row"])] if node.attrib.get("data-row") else []),
        })
    return {
        "schema_version": "1",
        "items": items,
        "elements": {item["element_id"]: {"kind": item["kind"], "evidence_keys": item["evidence_keys"], "source_locators": item["source_locators"], "source_rows": item["source_rows"]} for item in items},
        "svg_sha256": sha256(svg_path),
        "note": "Mappings were read back from emitted SVG element IDs and explicit evidence references; none were inferred.",
    }


def detect_mode(spec: dict[str, Any], source_svg: str | None, operations: str | None) -> str:
    if source_svg or operations:
        if not source_svg or not operations:
            raise ValueError("Edit mode requires both --source-svg and --operations")
        return "edit"
    declared = spec.get("mode", spec.get("type", spec.get("kind")))
    if isinstance(declared, str) and declared.lower() in {"chart", "edit", "mechanism"}:
        return declared.lower()
    if "entities" in spec or "edges" in spec or "compartments" in spec:
        return "mechanism"
    if any(key in spec for key in ("chart", "chart_type", "series", "marks", "encodings", "axes")):
        return "chart"
    return "mechanism"


def chart_input(spec: dict[str, Any], input_dir: Path) -> Path:
    chart = spec.get("chart") if isinstance(spec.get("chart"), dict) else spec
    value = chart.get("data_file", chart.get("input", chart.get("input_file")))
    if isinstance(value, dict):
        value = value.get("path", value.get("file"))
    if not isinstance(value, str) or not value:
        raise ValueError("chart.data_file must name a source file relative to --input")
    candidate = Path(value).expanduser()
    if candidate.is_absolute():
        raise ValueError("chart.data_file must be relative to --input")
    resolved = (input_dir / candidate).resolve()
    if input_dir.resolve() not in resolved.parents or not resolved.is_file():
        raise FileNotFoundError(f"Chart input does not exist inside --input: {candidate}")
    return input_dir


def existing_readback(work: Path, output: Path) -> Path | None:
    for candidate in (work / "readback.json", output / "readback.json", work / "readback" / "readback.json"):
        if candidate.is_file():
            return candidate
    return None


def reset_previous_outputs(output: Path, work: Path) -> None:
    manifest_path = output / "run-artifacts.json"
    if manifest_path.is_file():
        try:
            record = load_json(manifest_path)
            for value in record.get("files", []):
                candidate = (output / value).resolve()
                if output.resolve() not in candidate.parents and candidate != output.resolve():
                    raise ValueError(f"Unsafe stale artifact path: {value}")
                if candidate.is_file() and not candidate.is_symlink():
                    candidate.unlink()
        finally:
            manifest_path.unlink(missing_ok=True)
    for name in ("diagram.spec.json", "result.json", "content_map.json", "validation.json", "verification.json", "export-record.json", "science-validation.json"):
        (output / name).unlink(missing_ok=True)
    for path in (work / "mechanism.resolved.json", work / "mechanism.json", work / "edit-operations.resolved.json", work / "workflow-state.json"):
        path.unlink(missing_ok=True)
    for directory in (output / "rendered", output / "previews", output / "baseline"):
        resolved = directory.resolve()
        if output.resolve() in resolved.parents and resolved.is_dir() and not resolved.is_symlink():
            shutil.rmtree(resolved)


def execute(args: argparse.Namespace) -> int:
    input_dir = Path(args.input).expanduser().resolve()
    work = Path(args.work).expanduser().resolve()
    output = Path(args.output).expanduser().resolve()
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    if not args.resume:
        reset_previous_outputs(output, work)
    # Re-inventory on every execution so changed input bytes cannot be accepted
    # against a stale manifest from an earlier run in the same work directory.
    preflight_code = prepare(input_dir, work, output)
    if preflight_code != 0:
        print(f"ERROR: preflight failed with return code {preflight_code}; downstream stages were not executed", file=sys.stderr)
        return 1
    request_ledger(work)
    workflow = Workflow(work)
    if workflow.data.get("state") == "initialized":
        workflow.transition("input_parsed", "Preflight completed and current input manifest was reopened", [work / "input-manifest.json"])
    checkpoints = Checkpoints(work)
    # A new execution must not inherit a prior run's transient workflow failure;
    # named tool checkpoints are individually replaced by their fresh outcomes.
    checkpoints.entries = [entry for entry in checkpoints.entries if entry.get("name") not in {"workflow", "finalize"}]
    checkpoints.save()
    resolved_ir_path: Path | None = None
    verification_path = output / "verification.json"
    validation_path = output / "validation.json"
    export_record_path = output / "export-record.json"
    science_validation_path = output / "science-validation.json"
    workflow_error: str | None = None
    mode = "mechanism"
    spec_path = Path(args.spec).expanduser().resolve()
    try:
        spec_bytes = spec_path.read_bytes()
        spec = json.loads(spec_bytes.decode("utf-8"))
        if not isinstance(spec, dict):
            raise ValueError("--spec must contain a JSON object")
        actual_case = load_json(input_dir / "case.json")
        actual_case_id = actual_case.get("case_id", actual_case.get("id")) if isinstance(actual_case, dict) else None
        if actual_case_id is not None and spec.get("case_id") != actual_case_id:
            raise ValueError(f"Spec case_id {spec.get('case_id')!r} does not match case.json case_id {actual_case_id!r}")
        # Preserve both the caller's original file and a byte-identical output copy.
        copy_preserving_bytes(spec_path, output / "diagram.spec.json")
        checkpoints.add("spec_preserved", "passed", 0, {"sha256": hashlib.sha256(spec_bytes).hexdigest(), "output": "diagram.spec.json"})
        workflow.complete_stage("spec_generated", "Original spec was parsed, case ID checked, and preserved byte-for-byte", [spec_path, input_dir / "case.json"], [output / "diagram.spec.json"])
        manifest = load_json(work / "input-manifest.json")
        ledger, ledger_path = evidence_ledger(work)
        if not ledger and isinstance(spec.get("evidence_ledger"), (list, dict)):
            # Self-contained synthetic/spec inputs may carry their ledger directly;
            # external work ledgers remain authoritative when present.
            ledger = {"evidence_ledger": copy.deepcopy(spec["evidence_ledger"]), "sources": copy.deepcopy(spec.get("sources", []))}
        mode = detect_mode(spec, args.source_svg, args.operations)
        if mode in {"mechanism", "edit"}:
            resolved, content_map = resolve_mechanism(spec, ledger, manifest, input_dir)
            resolved_ir_path = work / "mechanism.resolved.json"
            atomic_json(resolved_ir_path, resolved)
            atomic_json(work / "mechanism.json", resolved)
            atomic_json(output / "content_map.json", content_map)
            checkpoints.add("evidence_resolution", "passed", 0, {"ledger": ledger_path.name if ledger_path else None, "elements": len(content_map["items"]), "sources": len(resolved["sources"])})
        else:
            content_map = generic_content_map(spec, ledger, manifest, input_dir)
            content_map["note"] = "Only explicit chart element evidence references were resolved; none were inferred."
            atomic_json(output / "content_map.json", content_map)
            checkpoints.add("evidence_resolution", "passed", 0, {"ledger": ledger_path.name if ledger_path else None, "mode": "chart"})

        workflow.complete_stage("evidence_extracted", "Explicit evidence references were resolved against current input hashes", [spec_path, work / "input-manifest.json"], [output / "content_map.json"])
        rendered = output / "rendered"
        if mode == "mechanism":
            planned_panels = panel_plan(resolved, int(load_json(STYLE).get("canvas", {}).get("max_entities_per_panel", 12)))
            planned_names = ["mechanism.svg"] if len(planned_panels) == 1 else [f"panel-{index:03d}-{slug(panel['id'])}.svg" for index, panel in enumerate(planned_panels, 1)]
            render_outputs = [rendered / "render-record.json"] + [rendered / name for name in planned_names]
            code = run_tool(checkpoints, "render", [sys.executable, str(SCRIPTS / "render.py"), "--ir", str(resolved_ir_path), "--style", str(STYLE), "--input", str(input_dir), "--output", str(rendered)], work, resume=args.resume, inputs=[resolved_ir_path, STYLE], outputs=render_outputs)
        elif mode == "edit":
            source_svg = Path(args.source_svg).expanduser().resolve()
            if input_dir not in source_svg.parents or not source_svg.is_file():
                raise ValueError("Edit source SVG must be a real file below the current input directory")
            relative_svg = source_svg.relative_to(input_dir).as_posix()
            manifest_entry = next((item for item in manifest.get("files", []) if item.get("path") == relative_svg), None)
            if not manifest_entry or sha256(source_svg) != manifest_entry.get("sha256"):
                raise ValueError("Edit source SVG hash is absent from or differs from the current input manifest")
            operations_path = Path(args.operations).expanduser().resolve()
            loaded_operations = load_json(operations_path)
            operation_list = loaded_operations.get("operations") if isinstance(loaded_operations, dict) else loaded_operations
            resolved_operations, edit_content = resolve_mechanism({"operations": operation_list}, ledger, manifest, input_dir)
            operations_path = work / "edit-operations.resolved.json"
            atomic_json(operations_path, {"operations": resolved_operations["operations"]})
            for item in edit_content["items"]:
                content_map["items"].append(item)
            atomic_json(output / "content_map.json", content_map)
            code = run_tool(checkpoints, "edit", [sys.executable, str(SCRIPTS / "edit_svg.py"), "apply", "--source", str(source_svg), "--operations", str(operations_path), "--style", str(STYLE), "--output", str(rendered)], work, resume=args.resume, inputs=[source_svg, operations_path, STYLE], outputs=[rendered / "mechanism.svg", rendered / "edit-map.json", rendered / "byte-preservation.json", rendered / "source.original.svg", rendered / "change-records.json"])
        else:
            data_input = chart_input(spec, input_dir)
            code = run_tool(checkpoints, "chart", [sys.executable, str(SCRIPTS / "chart.py"), "--spec", str(spec_path), "--input", str(data_input), "--output-dir", str(rendered)], work, resume=args.resume, inputs=[spec_path, chart_input(spec, input_dir) / spec["chart"]["data_file"]], outputs=[rendered / "chart.svg", rendered / "chart-render-record.json"])
            chart_svg = rendered / "chart.svg"
            if chart_svg.is_file():
                content_map = chart_content_map_from_svg(spec, chart_svg, ledger, manifest, input_dir)
                atomic_json(output / "content_map.json", content_map)
                checkpoints.add("chart_content_map", "passed", 0, {"elements": len(content_map["items"]), "svg_sha256": sha256(chart_svg)})

        if code != 0:
            raise RuntimeError(f"{mode} rendering/editing failed with orchestrator code {code}")
        svg_files = sorted(path for path in rendered.glob("*.svg") if path.is_file() and path.name != "source.original.svg")
        if not svg_files:
            raise RuntimeError("Renderer/editor/chart produced no exportable SVG")
        workflow.complete_stage("rendered", "Actual SVG files were reopened by path inventory", [spec_path], svg_files)
        export_outputs = [export_record_path] + [output / f"{path.stem}.{suffix}" for path in svg_files for suffix in ("png", "pdf")] + [output / "previews" / f"{path.stem}.pdf-preview.png" for path in svg_files]
        export_code = run_tool(checkpoints, "export", [sys.executable, str(SCRIPTS / "export.py"), "--svg", *[str(path) for path in svg_files], "--output", str(output), "--dpi", "300"], work, resume=args.resume, inputs=svg_files, outputs=export_outputs)
        if export_code == 0:
            workflow.complete_stage("exported", "Current SVGs exported and exporter verification passed", svg_files, export_outputs)
        if mode == "edit":
            baseline = rendered / "source.original.svg"
            if baseline.is_file():
                baseline_outputs = [output / "baseline" / name for name in ("export-record.json", "source.original.png", "source.original.pdf", "previews/source.original.pdf-preview.png")]
                run_tool(checkpoints, "baseline_export", [sys.executable, str(SCRIPTS / "export.py"), "--svg", str(baseline), "--output", str(output / "baseline"), "--dpi", "300"], work, resume=args.resume, inputs=[baseline], outputs=baseline_outputs)
            else:
                checkpoints.add("baseline_export", "failed", None, "source.original.svg was not produced")

        if mode == "chart":
            validation_command = [sys.executable, str(SCRIPTS / "validate_chart.py"), "--spec", str(spec_path), "--input", str(chart_input(spec, input_dir)), "--svg", str(rendered / "chart.svg"), "--export-record", str(export_record_path), "--output", str(validation_path)]
        elif mode == "edit":
            validation_command = [sys.executable, str(SCRIPTS / "validate.py"), "--ir", str(resolved_ir_path), "--style", str(STYLE), "--mode", "edit", "--edit-map", str(rendered / "edit-map.json"), "--svg", str(svg_files[0]), "--export-record", str(export_record_path), "--output", str(validation_path)]
        else:
            validation_command = [sys.executable, str(SCRIPTS / "validate.py"), "--ir", str(resolved_ir_path), "--style", str(STYLE), "--input", str(input_dir), "--svg", str(rendered), "--export-record", str(export_record_path), "--output", str(validation_path)]
        source_inputs = [input_dir / record["path"] for record in manifest.get("files", []) if isinstance(record, dict) and record.get("readable_file")]
        validation_inputs = [resolved_ir_path or spec_path, STYLE, export_record_path] + svg_files + source_inputs
        if mode == "edit":
            validation_inputs += [rendered / "edit-map.json", rendered / "source.original.svg", rendered / "byte-preservation.json", Path(args.operations).expanduser().resolve()]
        validation_code = run_tool(checkpoints, "validation", validation_command, work, resume=args.resume, inputs=validation_inputs, outputs=[validation_path])
        if mode == "mechanism":
            legend_report = output / "legend-validation.json"
            legend_code = run_tool(checkpoints, "legend_validation", [sys.executable, str(SCRIPTS / "validate_legend.py"), "--ir", str(resolved_ir_path), "--style", str(STYLE), "--svg", *[str(path) for path in svg_files], "--output", str(legend_report)], work, resume=args.resume, inputs=validation_inputs, outputs=[legend_report])
            validation_code = validation_code or legend_code
        if validation_code == 0:
            workflow.complete_stage("validated", "Independent structural/source read-back passed", validation_inputs, [validation_path])

        if args.science_review:
            science_command = [sys.executable, str(SCRIPTS / "science_review.py"), "--review", str(Path(args.science_review).expanduser().resolve()), "--spec", str(spec_path), "--manifest", str(work / "input-manifest.json"), "--output", str(science_validation_path)]
            if mode == "edit":
                science_command += ["--operations", str(Path(args.operations).expanduser().resolve())]
            science_inputs = [Path(args.science_review).expanduser().resolve(), spec_path, work / "input-manifest.json"]
            if mode == "edit":
                science_inputs.append(Path(args.operations).expanduser().resolve())
            science_code = run_tool(checkpoints, "science_review", science_command, work, resume=args.resume, inputs=science_inputs, outputs=[science_validation_path])
            if science_code == 0:
                workflow.complete_stage("semantic_reviewed", "Independent reviewer artifact is complete, current-hash-bound, and internally consistent", science_inputs, [science_validation_path])
        else:
            atomic_json(science_validation_path, {"status": "pending", "validator_version": VERSION, "errors": [{"check": "science_review.required", "message": "No independent source-based science review was supplied; success is not permitted."}], "scope": "Scientific review is an Agent responsibility and cannot be inferred from structural validation."})
            checkpoints.add("science_review", "pending", None, "Awaiting independent source-based review")

        rubric_command = [sys.executable, str(SCRIPTS / "rubric.py"), "--case", str(input_dir / "case.json"), "--workorder", str(work / "workorder-register.json"), "--validation", str(validation_path), "--export-record", str(export_record_path), "--output", str(verification_path)]
        readback = existing_readback(work, output)
        if readback is None and validation_path.is_file():
            # validate.py and validate_chart.py reopen the emitted SVG and are the
            # actual structural/coordinate read-back reports for their branches.
            readback = validation_path
        byte_proof = rendered / "byte-preservation.json"
        if readback:
            rubric_command += ["--readback", str(readback)]
        if byte_proof.is_file():
            rubric_command += ["--byte-proof", str(byte_proof)]
        if args.rubric_review:
            rubric_command += ["--review", str(Path(args.rubric_review).expanduser().resolve())]
        rubric_inputs = [input_dir / "case.json", work / "workorder-register.json", validation_path, export_record_path]
        rubric_inputs += [path for path in (readback, byte_proof, work / "rubric.json") if path and path.is_file()]
        if args.rubric_review:
            rubric_inputs.append(Path(args.rubric_review).expanduser().resolve())
        run_tool(checkpoints, "rubric", rubric_command, work, resume=False, inputs=rubric_inputs + source_inputs, outputs=[verification_path])
    except Exception as exc:
        workflow_error = f"{type(exc).__name__}: {exc}"
        checkpoints.add("workflow", "failed", None, workflow_error)
        workflow.transition("failed", workflow_error)
        print(f"ERROR: execute stage failed; finalizing available artifacts: {workflow_error}", file=sys.stderr)

    finalize_command = [sys.executable, str(SCRIPTS / "finalize.py"), "--case", str(input_dir / "case.json"), "--output", str(output), "--validation", str(validation_path), "--export-record", str(export_record_path), "--verification", str(verification_path), "--workorder", str(work / "workorder-register.json"), "--request-ledger", str(work / "request-ledger.json"), "--checkpoints", str(work / "checkpoints.json"), "--content-map", str(output / "content_map.json"), "--science-validation", str(science_validation_path), "--workflow-state", str(work / "workflow-state.json"), "--status", args.status]
    if mode == "chart" and spec_path.is_file():
        finalize_command += ["--ir", str(spec_path)]
    elif resolved_ir_path and resolved_ir_path.is_file():
        finalize_command += ["--ir", str(resolved_ir_path)]
    readback = existing_readback(work, output)
    if readback is None and validation_path.is_file():
        readback = validation_path
    if readback:
        finalize_command += ["--readback", str(readback)]
    byte_proof = output / "rendered" / "byte-preservation.json"
    if byte_proof.is_file():
        finalize_command += ["--byte-proof", str(byte_proof)]
    if (output / "rendered" / "change-records.json").is_file():
        finalize_command += ["--change-record", str(output / "rendered" / "change-records.json")]
    for reason in args.reason:
        finalize_command += ["--reason", reason]
    if workflow_error:
        finalize_command += ["--reason", "Execution exception: " + workflow_error]
    # Record the genuine pre-invocation state; this file is updated with the actual code below.
    checkpoints.add("finalize", "running", None, "Finalization invoked; see updated checkpoints.json for actual return code")
    finalize_code = run_tool(checkpoints, "finalize", finalize_command, work)
    result_status = "failed"
    try:
        result = load_json(output / "result.json")
        result_status = result.get("status", "failed") if isinstance(result, dict) else "failed"
    except Exception:
        pass
    successful = finalize_code == 0 and workflow_error is None and args.status == "success" and result_status == "success"
    workflow.transition("completed" if result_status == "success" else "failed" if result_status == "failed" else "partial", f"Final result status: {result_status}")
    files = sorted(path.relative_to(output).as_posix() for path in output.rglob("*") if path.is_file() and not path.is_symlink() and path.name != "run-artifacts.json")
    atomic_json(output / "run-artifacts.json", {"schema_version": "1", "files": files, "result_status": result_status})
    print(f"Execution complete: requested={args.status}; actual={result_status}; finalize_returncode={finalize_code}")
    return 0 if successful else 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Prepare inputs or execute deterministic mechanism/chart/edit orchestration. Scripts issue zero model requests.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    prepare_parser = subparsers.add_parser("prepare")
    prepare_parser.add_argument("--input", default="/input")
    prepare_parser.add_argument("--work", default="/app/work")
    prepare_parser.add_argument("--output", default="/app/output")
    execute_parser = subparsers.add_parser("execute")
    execute_parser.add_argument("--input", default="/input")
    execute_parser.add_argument("--work", default="/app/work")
    execute_parser.add_argument("--output", default="/app/output")
    execute_parser.add_argument("--spec", required=True)
    execute_parser.add_argument("--source-svg")
    execute_parser.add_argument("--operations")
    execute_parser.add_argument("--rubric-review")
    execute_parser.add_argument("--science-review", help="Independent source-based review JSON; required for requested success")
    execute_parser.add_argument("--resume", action="store_true", help="Reuse only stages whose command, input hashes, and output hashes all match")
    execute_parser.add_argument("--status", choices=("success", "partial", "failed"), default="success")
    execute_parser.add_argument("--reason", action="append", default=[])
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.command == "prepare":
        return prepare(Path(args.input).expanduser().resolve(), Path(args.work).expanduser().resolve(), Path(args.output).expanduser().resolve())
    return execute(args)


if __name__ == "__main__":
    raise SystemExit(main())
