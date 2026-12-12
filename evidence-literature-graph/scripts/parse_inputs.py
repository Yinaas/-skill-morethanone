#!/usr/bin/env python3
"""Parse organizer JSON/JATS material into an auditable paragraph index.

Usage: python3 parse_inputs.py --input /input --work /app/work
Only local input is used. The case root DOI/title/authors are restricted to primary.
"""
from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Iterator

from common import append_trace, load_json, norm_space, sha256_file, stable_id, utc_now, write_json

TEXT_KEYS = ("text", "paragraph_text", "content", "body", "value")
PARA_KEYS = ("paragraph_id", "paragraphId", "para_id", "jats_id", "jats_paragraph_id")
SOURCE_KEYS = ("source_id", "sourceId", "paper_id", "article_id", "document_id")
TITLE_KEYS = ("title", "article_title", "article-title")
DOI_KEYS = ("doi", "DOI")


def first(mapping: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        value = mapping.get(key)
        if value not in (None, "", [], {}):
            return value
    return None


def source_hint(path: Path) -> str:
    name = path.name.casefold()
    if "primary-material" in name:
        return "primary"
    if "secondary-material" in name or "secondary-publisher" in name:
        return "secondary"
    return ""


def walk_dicts(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk_dicts(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk_dicts(child)


def json_paragraphs(value: Any, filename: str, hint: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []

    def visit(item: Any, inherited_source: str, inherited_section: str | None) -> None:
        if isinstance(item, list):
            for child in item:
                visit(child, inherited_source, inherited_section)
            return
        if not isinstance(item, dict):
            return
        source = norm_space(first(item, SOURCE_KEYS)) or inherited_source or hint or stable_id("source", filename, length=10)
        section = norm_space(first(item, ("section", "section_title", "heading", "sec_title"))) or inherited_section
        text = first(item, TEXT_KEYS)
        para = first(item, PARA_KEYS)
        if para is None and isinstance(text, str) and item.get("id") is not None:
            para = item.get("id")
        if para is not None and isinstance(text, str) and norm_space(text):
            # Avoid treating document metadata or task text as a body paragraph.
            if len(norm_space(text)) >= 12 or any(k in item for k in PARA_KEYS):
                found.append({
                    "source_id": source,
                    "paragraph_id": norm_space(para),
                    "text": norm_space(text),
                    "section": section,
                    "origin_file": filename,
                    "id_origin": "organizer_or_publisher"
                })
        for child in item.values():
            visit(child, source, section)

    visit(value, "", None)
    return found


def xml_paragraphs(path: Path, hint: str) -> list[dict[str, Any]]:
    root = ET.parse(path).getroot()
    records: list[dict[str, Any]] = []
    for index, element in enumerate(root.iter(), 1):
        if element.tag.rsplit("}", 1)[-1] != "p":
            continue
        text = norm_space("".join(element.itertext()))
        if not text:
            continue
        para = element.attrib.get("id")
        id_origin = "organizer_or_publisher"
        if not para:
            para = f"xml-p-{len(records) + 1:04d}"
            id_origin = "script_derived_not_jats_id"
        records.append({
            "source_id": hint or stable_id("source", path.name, length=10),
            "paragraph_id": para,
            "text": text,
            "section": None,
            "origin_file": path.name,
            "id_origin": id_origin
        })
    return records


def metadata_candidates(value: Any, fallback_source: str, filename: str) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for item in walk_dicts(value):
        title = first(item, TITLE_KEYS)
        doi = first(item, DOI_KEYS)
        authors = first(item, ("authors", "author", "creator"))
        source = norm_space(first(item, SOURCE_KEYS))
        if not source:
            source = fallback_source
        if title or doi or (authors and source):
            candidates.append({
                "source_id": source,
                "title": norm_space(title) or None,
                "doi": norm_space(doi) or None,
                "authors": authors if authors is not None else None,
                "license": first(item, ("license", "licence", "license_url")),
                "source_hash": first(item, ("source_hash", "sha256", "hash")),
                "metadata_file": filename
            })
    return candidates


def merge_source_metadata(sources: dict[str, dict[str, Any]], candidate: dict[str, Any]) -> None:
    sid = candidate.get("source_id") or "primary"
    target = sources.setdefault(sid, {"source_id": sid, "title": None, "doi": None, "authors": None})
    for key in ("title", "doi", "authors", "license", "source_hash", "metadata_file"):
        value = candidate.get(key)
        if value not in (None, "", [], {}) and target.get(key) in (None, "", [], {}):
            target[key] = value


def null_contract(value: Any) -> Any:
    if isinstance(value, dict):
        if "fields" in value and isinstance(value["fields"], list):
            return {str(k): None for k in value["fields"]}
        return {str(k): null_contract(v) for k, v in value.items() if k not in {"description", "required", "type"}}
    if isinstance(value, list):
        if all(isinstance(v, str) for v in value):
            return {v: None for v in value}
        return None
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--work", required=True)
    args = parser.parse_args()
    input_dir, work = Path(args.input), Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    warnings: list[str] = []
    case_path = input_dir / "case.json"
    case = load_json(case_path, {})
    if not case_path.exists():
        errors.append("Missing /input/case.json; case_id and output_contract cannot be verified.")
        case = {}
    if not isinstance(case, dict):
        errors.append("case.json root is not an object.")
        case = {}
    case_id = norm_space(case.get("case_id") or case.get("id")) or "UNKNOWN_CASE"

    paths = sorted(p for p in input_dir.rglob("*") if p.is_file())
    inventory_files = []
    for path in paths:
        try:
            inventory_files.append({"path": str(path.relative_to(input_dir)), "bytes": path.stat().st_size, "sha256": sha256_file(path)})
        except OSError as exc:
            warnings.append(f"Cannot inventory {path.name}: {exc}")

    candidates: list[tuple[int, dict[str, Any]]] = []
    sources: dict[str, dict[str, Any]] = {}
    document_cache: dict[str, Any] = {}
    json_paths = [p for p in paths if p.suffix.casefold() == ".json" and p.name != "case.json"]
    # Primary and secondary are authoritative over the aggregate material index.
    for path in json_paths:
        try:
            data = load_json(path)
            document_cache[path.name] = data
            hint = source_hint(path)
            priority = 0 if hint else (2 if path.name == "material.json" else 3)
            for para in json_paragraphs(data, path.name, hint):
                candidates.append((priority, para))
            if path.name == "corpus-manifest.json":
                for meta in metadata_candidates(data, "", path.name):
                    if meta["source_id"]:
                        merge_source_metadata(sources, meta)
        except (json.JSONDecodeError, OSError) as exc:
            errors.append(f"Cannot parse {path.name}: {exc}")

    # Read per-document metadata independently. The case root is never used here.
    for filename, fallback in (("primary-material.json", "primary"), ("secondary-material.json", "secondary")):
        if filename in document_cache:
            for meta in metadata_candidates(document_cache[filename], fallback, filename):
                merge_source_metadata(sources, meta)

    xml_paths = [p for p in paths if p.suffix.casefold() in {".xml", ".nxml"}]
    for path in xml_paths:
        try:
            hint = source_hint(path)
            for para in xml_paragraphs(path, hint):
                candidates.append((1, para))
        except (ET.ParseError, OSError) as exc:
            errors.append(f"Cannot parse XML {path.name}: {exc}")

    deduplicated: dict[tuple[str, str], tuple[int, dict[str, Any]]] = {}
    collisions: list[dict[str, Any]] = []
    for priority, para in candidates:
        key = (para["source_id"], para["paragraph_id"])
        if key not in deduplicated:
            deduplicated[key] = (priority, para)
        else:
            old_priority, old = deduplicated[key]
            if norm_space(old["text"]) != norm_space(para["text"]):
                collisions.append({"source_id": key[0], "paragraph_id": key[1], "files": sorted({old["origin_file"], para["origin_file"]})})
            if priority < old_priority:
                deduplicated[key] = (priority, para)
    paragraphs = [pair[1] for _, pair in sorted(deduplicated.items(), key=lambda kv: (kv[0][0], kv[0][1]))]
    for record in paragraphs:
        if record["source_id"] not in sources:
            sources[record["source_id"]] = {"source_id": record["source_id"], "title": None, "doi": None, "authors": None}
        sources[record["source_id"]].setdefault("body_files", [])
        if record["origin_file"] not in sources[record["source_id"]]["body_files"]:
            sources[record["source_id"]]["body_files"].append(record["origin_file"])

    primary_ids = sorted({p["source_id"] for p in paragraphs if p["origin_file"] == "primary-material.json"})
    if len(primary_ids) == 1:
        primary = sources[primary_ids[0]]
        # Root metadata belongs only to the first paper.
        for case_key, source_key in (("doi", "doi"), ("title", "title"), ("authors", "authors")):
            if primary.get(source_key) in (None, "", [], {}) and case.get(case_key) not in (None, "", [], {}):
                primary[source_key] = case[case_key]
                primary[source_key + "_from_case_root"] = True

    if any(p.suffix.casefold() == ".pdf" for p in paths):
        warnings.append("PDF input is present; this JATS parser has not performed PDF/OCR extraction. Use configured tools and verify actual locations before scientific extraction.")
    if len({p["source_id"] for p in paragraphs}) < 2:
        warnings.append("Fewer than two independent source_ids were recovered; do not treat file formats as separate papers.")
    if any(p["id_origin"] != "organizer_or_publisher" for p in paragraphs):
        warnings.append("Some XML paragraphs lacked IDs and received explicitly marked script-derived IDs; verify them before citation.")
    if collisions:
        warnings.append("Duplicate source_id/paragraph_id keys with differing text were found; inspect paragraph-collisions.json.")

    inventory = {
        "schema_version": "evidence-literature-graph/input-inventory-1.0",
        "case_id": case_id,
        "generated_at": utc_now(),
        "input_dir": str(input_dir),
        "files": inventory_files,
        "task_md_present": (input_dir / "task.md").exists(),
        "output_contract": case.get("output_contract"),
        "source_count": len({p["source_id"] for p in paragraphs}),
        "paragraph_count": len(paragraphs),
        "status": "failed" if errors and not paragraphs else ("partial" if errors or warnings else "success"),
        "errors": errors,
        "warnings": warnings
    }
    write_json(work / "input-inventory.json", inventory)
    write_json(work / "sources.json", {"case_id": case_id, "sources": sorted(sources.values(), key=lambda x: x["source_id"])})
    write_json(work / "source-paragraphs.json", {"case_id": case_id, "paragraphs": paragraphs})
    # Small per-source reading batches avoid truncating a two-paper corpus in one model response.
    by_source: dict[str, list[dict[str, Any]]] = {}
    for paragraph in paragraphs:
        by_source.setdefault(paragraph["source_id"], []).append(paragraph)
    batch_rows: list[dict[str, Any]] = []
    for sid, rows in sorted(by_source.items()):
        batches: list[list[dict[str, Any]]] = []
        current: list[dict[str, Any]] = []
        current_chars = 0
        for row in rows:
            if current and current_chars + len(row["text"]) > 16000:
                batches.append(current)
                current, current_chars = [], 0
            current.append(row)
            current_chars += len(row["text"])
        if current:
            batches.append(current)
        for number, batch in enumerate(batches, 1):
            relative = f"paragraph-batches/{stable_id('source', sid, length=8)}-{number:02d}.json"
            write_json(work / relative, {"case_id": case_id, "source_id": sid, "source_metadata": sources.get(sid), "batch": number, "batch_count": len(batches), "paragraphs": batch, "instruction": "Extract only explicit facts; bind every candidate to a contiguous verbatim quote from one of these paragraphs."})
            batch_rows.append({"source_id": sid, "path": relative, "paragraph_ids": [p["paragraph_id"] for p in batch], "characters": sum(len(p["text"]) for p in batch)})
    write_json(work / "reading-batches.json", {"case_id": case_id, "batches": batch_rows})
    write_json(work / "paragraph-collisions.json", {"collisions": collisions})
    write_json(work / "contract-values.template.json", null_contract(case.get("output_contract", {})))
    write_json(work / "extraction-template.entities.json", {"case_id": case_id, "entities": [{"entity_id": "REPLACE_stable_local_id", "type": "method", "name": "REPLACE exact surface form", "aliases": [], "identity_scope": "REPLACE study/sample/model scope", "assertion_role": "direct_author_claim", "certainty": "stated", "evidence": [{"source_id": "REPLACE", "paragraph_id": "REPLACE JATS ID", "quote": "REPLACE verbatim contiguous short quote"}]}]})
    write_json(work / "extraction-template.relations.json", {"case_id": case_id, "relations": [{"relation_id": "REPLACE_stable_local_id", "type": "uses", "head": "REPLACE entity_id", "tail": "REPLACE entity_id", "conditions": [], "assertion_role": "direct_author_claim", "evidence_strength": "direct", "direction_verified": False, "evidence": [{"source_id": "REPLACE", "paragraph_id": "REPLACE JATS ID", "quote": "REPLACE verbatim quote supporting direction"}]}]})
    write_json(work / "alignment-candidates.template.json", {"decisions": [{"entity_ids": ["id_1", "id_2"], "decision": "keep_separate", "basis": "insufficient_evidence", "justification": "REQUIRED evidence-based rationale"}]})
    append_trace(work, "parse", inventory["status"], {"paragraphs": len(paragraphs), "sources": inventory["source_count"], "errors": errors})
    print(json.dumps({"status": inventory["status"], "case_id": case_id, "sources": inventory["source_count"], "paragraphs": len(paragraphs), "work": str(work)}, ensure_ascii=False))
    return 1 if not paragraphs else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"parse_inputs.py failed: {exc}", file=sys.stderr)
        sys.exit(2)
