#!/usr/bin/env python3
"""Validate presentation plans and evidence against actual case/source files.

Covers JSON Schema (when jsonschema is available), case constraints, page/source
coverage, strict verbatim excerpts, numeric strings in pages/notes/Q&A, visual
provenance, timing and four Q&A categories. Semantic and strength alignment still
requires explicit source-page review. Python 3.9+; exits 1 on validation errors.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import unicodedata
from pathlib import Path
from typing import Any, Iterable

NUMBER = re.compile(r"(?<![A-Za-z0-9_])[-+]?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?\s*(?:%|percent)?")
GENERIC_TITLES = {"结果", "实验结果", "方法", "实验方法", "研究背景", "背景", "结论", "讨论", "results", "result", "methods", "method", "background", "discussion", "conclusion"}


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()


def norm(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value))
    text = text.replace("−", "-").replace("–", "-").replace("—", "-").replace(" ", " ")
    return re.sub(r"\s+", " ", text).strip()


def compact(value: Any) -> str:
    return re.sub(r"\s+", "", norm(value)).lower()


def scientific_text(page: dict[str, Any]) -> str:
    values = [page.get("title", ""), page.get("claim", ""), page.get("speaker_notes", "")] + page.get("bullets", []) + page.get("possible_questions", [])
    return "\n".join(str(x) for x in values)


def visible_text(page: dict[str, Any]) -> str:
    values = [page.get("title", ""), page.get("claim", "")] + page.get("bullets", [])
    values += [str(v.get("caption", "")) for v in page.get("visuals", [])]
    return "\n".join(str(x) for x in values)


def source_pages(catalog: dict[str, Any]) -> dict[str, dict[int, str]]:
    result: dict[str, dict[int, str]] = {}
    for source in catalog.get("sources", []):
        if source.get("page_json"):
            payload = read_json(Path(source["page_json"]))
            result[source["source_id"]] = {int(item["page"]): str(item.get("text", "")) for item in payload.get("pages", [])}
    return result


def walk_scalars(value: Any, prefix: str = "") -> Iterable[tuple[str, Any]]:
    if isinstance(value, dict):
        for key, child in value.items():
            name = f"{prefix}.{key}" if prefix else key
            yield name, child
            yield from walk_scalars(child, name)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from walk_scalars(child, f"{prefix}[{index}]")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--require-semantic-review", action="store_true")
    args = parser.parse_args()
    plan = read_json(args.plan)
    evidence_map = read_json(args.evidence)
    catalog = read_json(args.catalog)
    case = read_json(args.case)
    sources = source_pages(catalog)
    catalog_by_id = {item.get("source_id"): item for item in catalog.get("sources", [])}
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    def error(code: str, message: str, page_id: str | None = None) -> None:
        item = {"code": code, "message": message}
        if page_id:
            item["page_id"] = page_id
        errors.append(item)

    def warning(code: str, message: str, page_id: str | None = None) -> None:
        item = {"code": code, "message": message}
        if page_id:
            item["page_id"] = page_id
        warnings.append(item)

    # Validate the public schemas when the declared optional dependency exists.
    try:
        import jsonschema  # type: ignore
        schema_root = Path(__file__).resolve().parent.parent / "schemas"
        for name, payload in [("page_plan.schema.json", plan), ("evidence_map.schema.json", evidence_map)]:
            schema = read_json(schema_root / name)
            validator = jsonschema.Draft202012Validator(schema)
            for issue in sorted(validator.iter_errors(payload), key=lambda x: list(x.absolute_path)):
                error("schema_violation", f"{name}: {list(issue.absolute_path)}: {issue.message}")
    except ImportError:
        warning("jsonschema_unavailable", "Using required-field fallback checks; install jsonschema for complete JSON Schema validation.")
        for key in ["objective", "audience", "timing", "pages", "qa_preparation", "change_records"]:
            if key not in plan:
                error("required_plan_field", f"missing {key}")
        for key in ["sources", "pages"]:
            if key not in evidence_map:
                error("required_evidence_field", f"missing {key}")

    case_id = str(case.get("case_id", case.get("id", "UNKNOWN_CASE_ID")))
    if not (plan.get("case_id") == evidence_map.get("case_id") == catalog.get("case_id") == case_id):
        error("case_id_mismatch", "case, plan, evidence map and source catalog must have identical case_id values")
    for key, value in walk_scalars(case):
        leaf = key.rsplit(".", 1)[-1].lower()
        if leaf in {"slide_count", "total_slide_count", "total_slides", "page_count"} and isinstance(value, int) and len(plan.get("pages", [])) != value:
            error("case_slide_count_mismatch", f"{key}={value}, actual total pages={len(plan.get('pages', []))}")
        if leaf in {"core_slide_count", "main_slide_count"} and isinstance(value, int):
            actual = sum(page.get("kind") == "core" for page in plan.get("pages", []))
            if actual != value:
                error("case_core_count_mismatch", f"{key}={value}, actual core pages={actual}")
        if leaf in {"duration_minutes", "time_minutes"} and isinstance(value, (int, float)) and plan.get("timing", {}).get("duration_minutes") != value:
            error("case_duration_mismatch", f"{key}={value}, plan={plan.get('timing', {}).get('duration_minutes')}")

    for mapped_source in evidence_map.get("sources", []):
        source_id = mapped_source.get("source_id")
        actual = catalog_by_id.get(source_id)
        if not actual:
            error("unknown_source_manifest", f"evidence sources contain unknown {source_id}")
            continue
        if mapped_source.get("sha256") != actual.get("sha256"):
            error("source_hash_mismatch", f"source hash differs for {source_id}")
        if mapped_source.get("page_count") not in {None, actual.get("page_count")}:
            error("source_page_count_mismatch", f"page count differs for {source_id}")
        mapped_path = Path(str(mapped_source.get("path", "")))
        if mapped_path.is_absolute() and mapped_path.resolve() != Path(actual.get("path", "")).resolve():
            error("source_path_mismatch", f"absolute source path differs for {source_id}")
        elif not mapped_path.is_absolute() and mapped_path.name != Path(actual.get("path", "")).name:
            error("source_path_mismatch", f"relative source filename differs for {source_id}")

    plan_pages = sorted(plan.get("pages", []), key=lambda page: page.get("slide_number", 0))
    map_pages = evidence_map.get("pages", [])
    planned = {str(page.get("page_id")): page for page in plan_pages}
    mapped = {str(page.get("page_id")): page for page in map_pages}
    if len(planned) != len(plan_pages) or len(mapped) != len(map_pages):
        error("duplicate_page_id", "page_id values must be unique in plan and evidence map")
    for page_id in sorted(set(planned) - set(mapped)):
        error("missing_page_evidence", "planned page has no evidence-map entry", page_id)
    for page_id in sorted(set(mapped) - set(planned)):
        error("unplanned_evidence_page", "evidence-map page is absent from plan", page_id)
    slide_numbers = [page.get("slide_number") for page in plan_pages]
    if len(slide_numbers) != len(set(slide_numbers)) or slide_numbers != list(range(1, len(plan_pages) + 1)):
        error("invalid_slide_sequence", "slide numbers must be unique, contiguous and start at 1")
    core = [page for page in plan_pages if page.get("kind") == "core"]
    backup = [page for page in plan_pages if page.get("kind") == "backup"]
    if len(core) != plan.get("timing", {}).get("core_slide_count"):
        error("core_count_mismatch", "timing.core_slide_count differs from actual core page count")
    total_seconds = sum(int(page.get("timing_seconds", 0)) for page in core)
    duration = plan.get("timing", {}).get("duration_minutes")
    if isinstance(duration, (int, float)) and total_seconds > duration * 60:
        error("time_budget_exceeded", f"core pages require {total_seconds}s, exceeding {duration} minutes")
    if total_seconds != plan.get("timing", {}).get("total_planned_seconds"):
        error("timing_sum_mismatch", "timing.total_planned_seconds differs from core page sum")
    if any(page.get("kind") != "core" for page in plan_pages[:len(core)]) or any(page.get("kind") != "backup" for page in plan_pages[len(core):]):
        error("backup_order", "core pages must form a prefix and backup pages a contiguous suffix")

    all_evidence_ids: set[str] = set()
    evidence_by_id: dict[str, dict[str, Any]] = {}
    evidence_source_text: dict[str, str] = {}
    for page_id in sorted(set(planned) & set(mapped)):
        page = planned[page_id]
        mapped_page = mapped[page_id]
        if norm(page.get("title", "")).lower() in GENERIC_TITLES:
            error("topic_title", "title must be a conclusion sentence, not a generic topic label", page_id)
        if mapped_page.get("claim") != page.get("claim") or mapped_page.get("claim_strength") != page.get("claim_strength"):
            error("claim_map_mismatch", "claim and strength differ between plan and evidence map", page_id)
        if mapped_page.get("slide_number") != page.get("slide_number"):
            error("slide_map_mismatch", "slide number differs between plan and evidence map", page_id)
        notes = compact(page.get("speaker_notes", ""))
        if not notes:
            error("missing_notes", "speaker notes are empty", page_id)
        elif notes == compact(visible_text(page)) or notes == compact(page.get("claim", "")):
            error("duplicate_notes", "speaker notes duplicate page text instead of explaining delivery", page_id)
        entries = mapped_page.get("evidence", [])
        if not entries:
            error("empty_evidence", "every page requires at least one source locator", page_id)
            continue
        bound_texts: list[str] = []
        local_ids: list[str] = []
        for entry in entries:
            evidence_id = str(entry.get("evidence_id", ""))
            local_ids.append(evidence_id)
            if evidence_id in all_evidence_ids:
                error("duplicate_evidence_id", f"evidence_id {evidence_id} is reused", page_id)
            all_evidence_ids.add(evidence_id)
            evidence_by_id[evidence_id] = entry
            source_id = entry.get("source_id")
            locator = entry.get("locator", {})
            page_number = locator.get("page")
            if source_id not in sources:
                error("unknown_source", f"unknown or unextracted source_id {source_id}", page_id)
                continue
            if not isinstance(page_number, int) or page_number < 1 or page_number > len(sources[source_id]):
                error("page_out_of_range", f"invalid source page {page_number} for {source_id}", page_id)
                continue
            text = sources[source_id][page_number]
            evidence_source_text[evidence_id] = text
            bound_texts.append(text)
            excerpt = entry.get("source_excerpt", "")
            if not excerpt or excerpt not in text:
                error("excerpt_not_verbatim", f"{evidence_id} source_excerpt is not a strict verbatim substring of {source_id} page {page_number}", page_id)
            for kind, patterns in (("figure", ["fig", "figure", "图"]), ("table", ["table", "tab", "表"])):
                label = str(locator.get(kind, "") or "").strip()
                if label:
                    variants = {compact(label)}
                    if re.fullmatch(r"\d+[A-Za-z]?", compact(label)):
                        variants |= {compact(f"{prefix} {label}") for prefix in patterns}
                    if not any(variant in compact(text) for variant in variants):
                        error("dangling_source_label", f"{kind} {label} is not found on {source_id} page {page_number}", page_id)
            for literal in entry.get("verified_strings", []):
                if compact(literal) not in compact(text):
                    error("verified_string_missing", f"{evidence_id} literal {literal!r} not found on bound source page", page_id)
            review = entry.get("semantic_review", "pending")
            if review == "failed":
                error("semantic_review_failed", f"{evidence_id} failed semantic review", page_id)
            elif review == "pending":
                message = f"{evidence_id} semantic/strength alignment has not been explicitly reviewed"
                (error if args.require_semantic_review else warning)("semantic_review_pending", message, page_id)
        if set(page.get("evidence_ids", [])) != set(local_ids):
            error("evidence_id_link_mismatch", "page evidence_ids must exactly match evidence-map entries", page_id)
        combined = compact(" ".join(bound_texts))
        verified = [compact(literal) for entry in entries for literal in entry.get("verified_strings", [])]
        for token in NUMBER.findall(scientific_text(page) + "\n" + "\n".join(str(v.get("caption", "")) for v in page.get("visuals", []))):
            cleaned = compact(token)
            if cleaned and cleaned not in combined:
                error("numeric_string_unsupported", f"numeric string {token.strip()!r} not found on any bound source page", page_id)
        for token in NUMBER.findall(scientific_text(page)):
            cleaned = compact(token)
            if cleaned and not any(cleaned in literal for literal in verified):
                error("numeric_string_not_registered", f"numeric string {token.strip()!r} must be registered in an evidence item verified_strings", page_id)
        for visual in page.get("visuals", []):
            source_id = visual.get("source_id")
            if source_id not in sources:
                error("visual_unknown_source", f"visual {visual.get('visual_id')} uses unknown {source_id}", page_id)
                continue
            status = visual.get("status")
            if status in {"available", "low_resolution"}:
                path = Path(str(visual.get("path", "")))
                source_page = visual.get("source_page")
                if not path.is_file():
                    error("visual_file_missing", f"visual file does not exist: {path}", page_id)
                    continue
                if not isinstance(source_page, int) or source_page not in sources[source_id]:
                    error("visual_page_invalid", f"visual requires a valid source_page on {source_id}", page_id)
                actual_hash = file_sha256(path)
                if visual.get("asset_sha256") != actual_hash:
                    error("visual_hash_mismatch", f"visual asset_sha256 differs from actual file for {visual.get('visual_id')}", page_id)
                matching_asset = any(asset.get("sha256") == actual_hash and asset.get("page") == source_page for asset in catalog_by_id[source_id].get("assets", []))
                if not matching_asset and visual.get("derivation") not in {"source_page_render", "source_page_crop"}:
                    error("visual_provenance_unregistered", "image must match a catalog embedded asset or declare source_page_render/source_page_crop", page_id)
                if not any("visual" in entry.get("supports", []) and entry.get("source_id") == source_id and entry.get("locator", {}).get("page") == source_page for entry in entries):
                    error("visual_evidence_link_missing", "visual requires a same-source/page evidence item with supports including visual", page_id)

    categories = {item.get("category") for item in plan.get("qa_preparation", [])}
    for required in {"mechanism", "data", "control", "limitation"}:
        if required not in categories:
            error("missing_qa_category", f"no prepared question for category {required}")
    qa_ids: set[str] = set()
    for qa in plan.get("qa_preparation", []):
        qa_id = str(qa.get("qa_id", ""))
        if qa_id in qa_ids:
            error("duplicate_qa_id", f"duplicate qa_id {qa_id}")
        qa_ids.add(qa_id)
        main_refs = qa.get("main_page_ids", [])
        backup_refs = qa.get("backup_page_ids", [])
        if not main_refs or not backup_refs:
            error("empty_qa_page_reference", f"{qa_id} requires at least one core and one backup page")
        for ref in main_refs:
            if ref not in planned or planned[ref].get("kind") != "core":
                error("bad_qa_main_reference", f"{qa_id} references invalid core page {ref}")
        for ref in backup_refs:
            if ref not in planned or planned[ref].get("kind") != "backup":
                error("bad_qa_backup_reference", f"{qa_id} references invalid backup page {ref}")
        allowed_ids = set()
        for ref in main_refs + backup_refs:
            if ref in planned:
                allowed_ids.update(planned[ref].get("evidence_ids", []))
        unknown = set(qa.get("evidence_ids", [])) - allowed_ids
        if unknown:
            error("bad_qa_evidence_reference", f"{qa_id} evidence ids are not bound to its cited pages: {sorted(unknown)}")
        qa_source = compact(" ".join(evidence_source_text.get(item, "") for item in qa.get("evidence_ids", [])))
        for answer in qa.get("answer_points", []):
            for token in NUMBER.findall(str(answer)):
                if compact(token) not in qa_source:
                    error("qa_numeric_string_unsupported", f"{qa_id} answer number {token.strip()!r} is absent from cited evidence pages")
    if not plan.get("change_records"):
        error("no_change_records", "retain/compress/omit/move decisions must be recorded")

    report = {
        "status": "failed" if errors else "passed_with_warnings" if warnings else "passed",
        "case_id": case_id,
        "plan_sha256": file_sha256(args.plan),
        "evidence_map_sha256": file_sha256(args.evidence),
        "source_catalog_sha256": file_sha256(args.catalog),
        "case_sha256": file_sha256(args.case),
        "plan_pages": len(plan_pages),
        "mapped_pages_checked": len(set(planned) & set(mapped)),
        "evidence_entries": len(all_evidence_ids),
        "errors": errors,
        "warnings": warnings,
        "semantic_review_required": True,
        "scope": "Literal/source/structure checks do not by themselves certify scientific or visual correctness."
    }
    write_json(args.report, report)
    print(json.dumps({"status": report["status"], "errors": len(errors), "warnings": len(warnings), "report": str(args.report)}, ensure_ascii=False))
    return 1 if errors else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"evidence_lint.py: {type(exc).__name__}: {exc}", file=sys.stderr)
        try:
            argv = sys.argv[1:]
            if "--report" in argv:
                write_json(Path(argv[argv.index("--report") + 1]), {"status": "failed", "errors": [{"code": "lint_runtime_failure", "type": type(exc).__name__, "message": str(exc)}]})
        except Exception as report_exc:
            print(f"evidence_lint.py: could not persist failure report: {report_exc}", file=sys.stderr)
        sys.exit(2)
