#!/usr/bin/env python3
"""Assemble an honest result.json with every output_contract field and case_id."""
from __future__ import annotations

import argparse
import json
import common
import shutil
import sys
from pathlib import Path
from typing import Any

from common import (
    OUTPUT, WORK, contract_fields, file_record, issue, merge_issues, read_json,
    relative_output, sha256_file, utc_now, write_json,
)


def copy_report(value: str | None, name: str, uncertainties: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not value:
        return None
    source = Path(value).resolve()
    if not source.is_file():
        return None
    destination = OUTPUT / name
    if source != destination:
        shutil.copyfile(source, destination)
    return file_record(destination, "review_report")


def collect_uncertainty(*documents: Any) -> list[dict[str, Any]]:
    groups = []
    for document in documents:
        if not isinstance(document, dict):
            continue
        groups.append(document.get("uncertainty") or document.get("uncertainties"))
        if document.get("status") in {"error", "failed", "catastrophic", "invalid"}:
            groups.append(document.get("errors") or document.get("validation_errors"))
        if isinstance(document.get("summary"), dict) and document["summary"].get("unmatched", 0):
            groups.append(document.get("uncertainty"))
    return merge_issues(*groups)


def known_field(name: str, context: dict[str, Any]) -> Any:
    lower = name.lower()
    exact = {
        "case_id": context["case_id"], "status": context["status"],
        "sources": context["sources"], "uncertainty": context["uncertainty"],
        "uncertainties": context["uncertainty"], "artifacts": context["artifacts"],
        "outputs": context["artifacts"], "change_records": context["change_records"],
        "changes": context["change_records"], "main_result": "deck.pptx",
        "deck": "deck.pptx", "presentation": "deck.pptx", "pptx": "deck.pptx",
        "editable_presentation": "deck.pptx", "pdf": "deck.pdf",
        "plan": "plan.json", "page_plan": "plan.json", "evidence_map": "evidence_map.json",
        "audit": "audit_report.json", "audit_report": "audit_report.json",
        "render": "render_report.json", "render_report": "render_report.json",
        "layout_report": "layout_report.json", "visual_review": "visual_review.json", "semantic_review": "semantic_review.json",
        "self_check": context.get("self_check_metrics"), "self_check_metrics": context.get("self_check_metrics"), "version": context.get("final_version"),
        "final_version": context.get("final_version"), "version_manifest": "version_manifest.json",
        "slide_count": context.get("slide_count"), "page_count": context.get("slide_count"),
        "backup_slide_count": context.get("backup_slide_count"), "language": context.get("constraints", {}).get("language"),
        "audience": context.get("constraints", {}).get("audience"), "duration_minutes": context.get("constraints", {}).get("duration_minutes"),
        "changelog": "CHANGELOG.md", "page_diff": "page_diff.json",
        "previews": context["previews"], "pages": context["previews"],
        "run_log": "run_log.txt" if context.get("run_log") else None,
    }
    if name in exact:
        return exact[name]
    if lower in exact:
        return exact[lower]
    if "uncertain" in lower or "limitation" in lower:
        return context["uncertainty"]
    if "source" in lower or "provenance" in lower:
        return context["sources"]
    if "change" in lower or "revision" in lower:
        return context["change_records"]
    if "version" in lower:
        return context.get("final_version")
    if "semantic" in lower:
        return "semantic_review.json"
    if "self_check" in lower or "metrics" in lower:
        return context.get("self_check_metrics")
    if "evidence" in lower or "traceab" in lower:
        return "evidence_map.json"
    if "audit" in lower or "number" in lower:
        return "audit_report.json"
    if "render" in lower or "export" in lower:
        return "render_report.json"
    if "preview" in lower or "png" in lower:
        return context["previews"]
    if "ppt" in lower or "slide" in lower or "deck" in lower:
        return "deck.pptx"
    return None


def ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def self_check_metrics(plan: dict, audit: dict, layout: dict, render: dict, visual: dict, semantic: dict, expected: set[int]) -> dict[str, Any]:
    """Measured run metrics only; these are not organizer scores or comparisons."""
    slides = plan.get("slides", []) if isinstance(plan, dict) else []
    evidence_ok = 0
    for slide in slides:
        bullets = slide.get("bullets", [])
        if slide.get("evidence") and all(isinstance(b, dict) and b.get("evidence") for b in bullets):
            evidence_ok += 1
    numeric = audit.get("summary", {})
    notes = sum(bool(item.get("notes")) for item in layout.get("xml_slides", []))
    return {
        "scope": "current-run artifacts only; not an organizer score or baseline comparison",
        "slide_count_compliant": bool(layout.get("slide_count_policy", {}).get("compliant")) and not any(e.get("code") == "slide_count_mismatch" for e in layout.get("errors", [])),
        "page_evidence_coverage": ratio(evidence_ok, len(slides)),
        "numeric_evidence_anchor_coverage": ratio(numeric.get("matched", 0), numeric.get("numeric_occurrences", 0)),
        "speaker_notes_coverage": ratio(notes, len(layout.get("xml_slides", []))),
        "export_page_count_match": render.get("pdf_page_count") == layout.get("slide_count") and render.get("png_count") == layout.get("slide_count"),
        "template_integrity_status": layout.get("template_integrity", {}).get("status"),
        "inheritance_chain_coverage": ratio(sum(item.get("status") == "passed" for item in layout.get("inheritance_chains", [])), len(layout.get("inheritance_chains", []))),
        "semantic_review_coverage": ratio(len(set(semantic.get("reviewed_pages", [])) & expected), len(expected)),
        "visual_review_coverage": ratio(len(set(visual.get("reviewed_pages", [])) & expected), len(expected)),
    }


def main() -> int:
    global OUTPUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-spec", default=str(WORK / "task_spec.json"))
    parser.add_argument("--work", default=str(WORK))
    parser.add_argument("--output", default=str(OUTPUT))
    parser.add_argument("--out", default=str(OUTPUT / "result.json"))
    args = parser.parse_args()
    OUTPUT = Path(args.output).resolve()
    common.OUTPUT = OUTPUT
    OUTPUT.mkdir(parents=True, exist_ok=True)
    work = Path(args.work).resolve()
    task = read_json(args.task_spec, {})
    plan = read_json(work / "plan.json", {})
    build = read_json(work / "build_report.json", {})
    audit = read_json(OUTPUT / "audit_report.json", {})
    layout = read_json(work / "layout_report.json", {})
    render = read_json(work / "render_report.json", {})
    figures = read_json(work / "figure_report.json", {})
    visual = read_json(work / "visual_review.json", {})
    semantic = read_json(work / "semantic_review.json", {})
    versions = read_json(OUTPUT / "version_manifest.json", {})
    case = task.get("case", {}) if isinstance(task, dict) else {}
    case_id = str(task.get("case_id") or case.get("case_id") or "unknown-case")

    preliminary_uncertainty = collect_uncertainty(task, plan, build, audit, layout, render, figures, visual, semantic)
    for source, name in (
        (work / "plan.json", "plan.json"), (work / "build_report.json", "build_report.json"),
        (work / "layout_report.json", "layout_report.json"), (work / "render_report.json", "render_report.json"),
        (work / "figure_report.json", "figure_report.json"), (work / "paper.json", "paper_index.json"),
        (work / "visual_review.json", "visual_review.json"), (work / "semantic_review.json", "semantic_review.json"),
        (work / "run.log", "run_log.txt"),
    ):
        copy_report(str(source), name, preliminary_uncertainty)

    deck = OUTPUT / "deck.pptx"
    pdf = OUTPUT / "deck.pdf"
    artifacts = []
    for path in sorted(OUTPUT.rglob("*")):
        if path.is_file() and path.name not in {"result.json", "hash_manifest.json"}:
            record = file_record(path, "runtime_artifact")
            record["relative_output"] = relative_output(path)
            artifacts.append(record)
    previews = [item["relative_output"] for item in artifacts if item["relative_output"].startswith("pages/") and item["relative_output"].endswith(".png")]
    blocking = []
    if not deck.is_file():
        blocking.append(issue("deck_missing", "No editable PPTX was delivered."))
    if not pdf.is_file():
        blocking.append(issue("pdf_missing", "No real rendered PDF was delivered."))
    if not previews:
        blocking.append(issue("png_missing", "No per-page PNG previews were delivered."))
    for name, document in (("plan", plan), ("audit", audit), ("layout", layout), ("render", render)):
        if not document:
            blocking.append(issue("report_missing", f"Required {name} report is missing."))
    if plan.get("validation_errors"):
        blocking.extend(plan["validation_errors"])
    if audit.get("status") != "passed":
        blocking.append(issue("audit_not_passed", "Numeric/source audit has not passed."))
    if layout.get("errors"):
        blocking.extend(layout["errors"])
    if render.get("status") != "ok":
        blocking.append(issue("render_not_successful", "Real PDF/PNG export did not complete successfully."))
    if any(item.get("status") in {"missing", "unresolved", "error"} for item in figures.get("figures", [])):
        blocking.append(issue("figures_unresolved", "One or more planned figures are missing or unresolved."))
    reviewed_pages = set(visual.get("reviewed_pages", [])) if isinstance(visual, dict) else set()
    expected_pages = set(range(1, int(layout.get("slide_count") or build.get("slide_count") or 0) + 1))
    if visual.get("status") != "passed" or reviewed_pages != expected_pages:
        blocking.append(issue("visual_review_incomplete", "Every rendered PNG must be inspected and recorded in visual_review.json; unavailable inspection must remain partial.", reviewed=sorted(reviewed_pages), expected=sorted(expected_pages)))
    deck_hash = sha256_file(deck) if deck.is_file() else None
    render_hash = sha256_file(work / "render_report.json") if (work / "render_report.json").is_file() else None
    if visual and (visual.get("deck_sha256") != deck_hash or visual.get("render_report_sha256") != render_hash):
        blocking.append(issue("visual_review_stale", "Visual review must be bound to the current deck and render report hashes."))
    visual_records = {item.get("page"): item for item in visual.get("pages", []) if isinstance(item, dict)} if isinstance(visual, dict) else {}
    for page in sorted(expected_pages):
        png = OUTPUT / "pages" / f"page-{page:03d}.png"
        observed_hash = visual_records.get(page, {}).get("png_sha256")
        if not png.is_file() or not observed_hash or observed_hash != sha256_file(png):
            blocking.append(issue("visual_png_hash_mismatch", "A reviewed PNG hash is missing or stale.", page=page))
    semantic_pages = set(semantic.get("reviewed_pages", [])) if isinstance(semantic, dict) else set()
    evidence_hash = sha256_file(OUTPUT / "evidence_map.json") if (OUTPUT / "evidence_map.json").is_file() else None
    if semantic.get("status") != "passed" or semantic_pages != expected_pages:
        blocking.append(issue("semantic_review_incomplete", "Every page requires source-page, claim-type, meaning, caption and label review; unavailable review remains partial.", reviewed=sorted(semantic_pages), expected=sorted(expected_pages)))
    if semantic and semantic.get("evidence_map_sha256") != evidence_hash:
        blocking.append(issue("semantic_review_stale", "Semantic review must be bound to the current evidence_map.json hash."))
    semantic_records = {item.get("page"): item for item in semantic.get("pages", []) if isinstance(item, dict)} if isinstance(semantic, dict) else {}
    for page in sorted(expected_pages):
        record = semantic_records.get(page, {})
        if not record.get("source_page_checked") or not record.get("claim_type_checked") or record.get("caption_labels_checked") not in {True, "not_applicable"} or record.get("decision") != "passed":
            blocking.append(issue("semantic_page_check_incomplete", "Page-level semantic review lacks source, claim-type, caption/label, or decision evidence.", page=page))
    accepted_fonts = set(visual.get("accepted_font_fallbacks", [])) if isinstance(visual, dict) else set()
    unaccepted_font_fallbacks = [
        item for item in render.get("fonts", {}).get("declarations", [])
        if item.get("fallback") is True and item.get("resolved") not in accepted_fonts and item.get("requested") not in accepted_fonts
    ]
    if unaccepted_font_fallbacks:
        blocking.append(issue("font_fallback", "Fontconfig reports an unaccepted requested-font fallback; confirm glyph/layout fidelity in visual_review.json or disclose it.", fonts=[{"requested": item.get("requested"), "resolved": item.get("resolved"), "matched": item.get("matched")} for item in unaccepted_font_fallbacks]))
    if not versions.get("final_version"):
        blocking.append(issue("final_version_missing", "No snapshot has been explicitly marked as the delivered version."))
    metrics = self_check_metrics(plan, audit, layout, render, visual, semantic, expected_pages)
    status = "failed" if not deck.is_file() else ("partial" if blocking or preliminary_uncertainty else "success")
    uncertainty = merge_issues(preliminary_uncertainty, blocking)
    sources = list(task.get("sources", [])) if isinstance(task, dict) else []
    if isinstance(plan.get("paper"), dict):
        sources.append(plan["paper"])
    unique_sources = []
    seen = set()
    for source in sources:
        key = (source.get("path"), source.get("sha256")) if isinstance(source, dict) else (str(source), None)
        if key not in seen:
            seen.add(key)
            unique_sources.append(source)
    change_records = list(build.get("changes", [])) if isinstance(build, dict) else []
    if versions:
        change_records.append({"final_version": versions.get("final_version"), "manifest": versions.get("manifest"), "rollback": versions.get("rollback")})
    context = {
        "case_id": case_id, "status": status, "sources": unique_sources,
        "slide_count": layout.get("slide_count", build.get("slide_count")),
        "backup_slide_count": layout.get("slide_count_policy", {}).get("backup_count"),
        "constraints": task.get("constraints", {}),
        "uncertainty": uncertainty, "artifacts": artifacts, "previews": previews,
        "change_records": change_records, "final_version": versions.get("final_version"),
        "self_check_metrics": metrics,
        "run_log": (OUTPUT / "run_log.txt").exists(),
    }
    result = {
        "case_id": case_id, "status": status, "main_result": "deck.pptx",
        "artifacts": artifacts, "sources": unique_sources, "uncertainty": uncertainty,
        "change_records": change_records, "final_version": versions.get("final_version"),
        "self_check_metrics": metrics,
        "validation": {
            "audit_status": audit.get("status"), "layout_status": layout.get("status"),
            "render_status": render.get("status"), "slide_count": layout.get("slide_count", build.get("slide_count")),
            "visual_review_status": visual.get("status"),
            "semantic_review_status": semantic.get("status"),
            "visual_review": "required in addition to automated checks; inspect every pages/page-*.png",
        },
        "runtime_observations": {"environment_probe": task.get("environment"), "renderer": render.get("tools"), "pdf_parser": read_json(work / "paper.json", {}).get("extraction")},
        "generated_at": utc_now(),
    }
    contract = case.get("output_contract", task.get("output_contract", {}))
    fields = contract_fields(contract)
    unmapped = []
    for field in fields:
        value = known_field(field, context)
        if value is None and field not in result:
            unmapped.append(field)
        result[field] = value
    result["case_id"] = case_id
    if unmapped:
        result["status"] = "partial" if result["status"] != "failed" else "failed"
        result["uncertainty"] = merge_issues(result["uncertainty"], [issue("contract_field_unmapped", "No honest value could be inferred for this output_contract field; it is present with null.", field=field) for field in unmapped])
    result["output_contract_fields"] = fields
    result["output_contract_unmapped_fields"] = unmapped
    write_json(OUTPUT / "hash_manifest.json", {"case_id": case_id, "artifacts": artifacts})
    write_json(args.out, result)
    print(json.dumps({"status": result["status"], "case_id": case_id, "contract_fields": len(fields), "unmapped_contract_fields": unmapped, "uncertainty_count": len(result["uncertainty"]), "out": str(Path(args.out).resolve())}, ensure_ascii=False))
    return 0 if result["status"] == "success" else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"make_result.py: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(2)
