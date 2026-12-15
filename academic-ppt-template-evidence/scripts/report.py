#!/usr/bin/env python3
"""Aggregate current plan/deck/render/version evidence into a fail-closed final result."""
from __future__ import annotations

import argparse
import platform
import shutil
import sys
from pathlib import Path

import pptx
import jsonschema

from common import file_record, public_result, read_json, setup_logging, sha256, skill_root, update_manifest, write_json

REPORTS = {"narrative": "narrative_audit.json", "evidence": "evidence_audit.json", "numeric": "numeric_audit.json",
           "timing": "slide_time_budget.json", "editable": "editable_object_audit.json", "inheritance": "inheritance_report.json",
           "consistency": "consistency_report.json", "render": "render_report.json", "visual": "visual_review.json"}
PASSING = {"passed", "passed_with_warnings", "PASS"}


def schema_errors(name: str, value) -> list[str]:
    schema = read_json(skill_root() / "schemas" / f"{name}.schema.json")
    return [f"{name} schema: {list(issue.path)}: {issue.message}" for issue in jsonschema.Draft202012Validator(schema).iter_errors(value)]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", default="/app/work"); parser.add_argument("--output", default="/app/output")
    args = parser.parse_args()
    work, output = Path(args.work), Path(args.output); logger = setup_logging(work, "report")
    manifest, plan, mainline = read_json(work / "manifest.json"), read_json(work / "page_plan.json"), read_json(work / "mainline.json")
    build = read_json(work / "build_log.json")
    for name in ["mainline.json", "page_plan.json"]: shutil.copyfile(work / name, output / name)
    reports = {name: read_json(output / filename, {}) for name, filename in REPORTS.items()}
    deck = output / "deck.pptx"; deck_hash = sha256(deck) if deck.is_file() else None
    plan_hash, mainline_hash = sha256(work / "page_plan.json"), sha256(work / "mainline.json")
    errors = []
    errors += schema_errors("mainline", mainline) + schema_errors("page_plan", plan) + schema_errors("manifest", manifest)
    for name, report in reports.items():
        state = report.get("status", "missing")
        if state not in PASSING or (name in {"render", "visual"} and state not in {"PASS", "passed"}): errors.append(f"{name} gate is {state}")
        if name not in {"narrative", "timing"} and report.get("deck_sha256") != deck_hash: errors.append(f"{name} report is stale for current deck")
    for name in ["narrative", "timing", "evidence", "numeric", "editable"]:
        if reports[name].get("page_plan_sha256") != plan_hash: errors.append(f"{name} report is stale for current page_plan")
    for name in ["narrative", "evidence"]:
        if reports[name].get("mainline_sha256") != mainline_hash: errors.append(f"{name} report is stale for current mainline")
    if build.get("deck_sha256") != deck_hash or build.get("page_plan_sha256") != plan_hash or build.get("mainline_sha256") != mainline_hash:
        errors.append("Build log is stale for current deck/page_plan/mainline")
    if build.get("status") not in {"success", "success_with_warnings"}: errors.append("Build did not pass")
    if [row.get("spec") for row in build.get("slide_specs", [])] != plan.get("slides", []): errors.append("Build slide specs differ from current page plan")
    for relative in ["deck.pptx", "rendered.pdf", "evidence_map.json", "template_report.json"]:
        if not (output / relative).is_file(): errors.append(f"Missing required artifact: {relative}")
    evidence_map = read_json(output / "evidence_map.json", {})
    if evidence_map.get("deck_sha256") != deck_hash or evidence_map.get("page_plan_sha256") != plan_hash: errors.append("Evidence map is stale")
    if reports["evidence"].get("evidence_map_sha256") != (sha256(output / "evidence_map.json") if (output / "evidence_map.json").is_file() else None):
        errors.append("Evidence map bytes differ from the independent evidence audit")
    errors += schema_errors("evidence_map", evidence_map)
    previews = sorted((output / "previews").glob("page-*.png"))
    render_previews = reports["render"].get("previews", [])
    visual_by_id = {row.get("slide_id"): row for row in reports["visual"].get("slides", [])}
    if len(previews) != len(plan.get("slides", [])) or not previews: errors.append("Preview count does not equal page-plan slide count")
    for index, preview in enumerate(previews):
        digest = sha256(preview)
        if index >= len(render_previews) or render_previews[index].get("sha256") != digest: errors.append(f"Preview differs from render report: {preview.name}")
        slide_id = plan["slides"][index]["slide_id"] if index < len(plan["slides"]) else None
        if visual_by_id.get(slide_id, {}).get("preview_sha256") != digest: errors.append(f"Preview differs from visual review: {preview.name}")
    if reports["visual"].get("pdf_sha256") != (sha256(output / "rendered.pdf") if (output / "rendered.pdf").is_file() else None): errors.append("Visual review is stale for current PDF")

    metrics = {"slide_count": len(plan["slides"]), "evidence_coverage": reports["evidence"].get("evidence_coverage", 0),
               "numeric_consistency_rate": reports["numeric"].get("numeric_consistency_rate", 0), "numeric_checks": reports["numeric"].get("numeric_total", 0),
               "numeric_mismatches": reports["numeric"].get("numeric_total", 0) - reports["numeric"].get("numeric_matched", 0),
               "inheritance_coverage": reports["inheritance"].get("inheritance_coverage", 0), "render_pass_rate": reports["render"].get("render_pass_rate", 0),
               "speaker_allocated_seconds": reports["timing"].get("allocated_seconds", 0), "speaker_estimated_seconds": reports["timing"].get("estimated_seconds", 0),
               "qa_topic_count": len(reports["timing"].get("qa_topics_covered", [])), "change_record_count": len(manifest.get("change_records", []))}
    contract = manifest.get("case", {}).get("output_contract", {})
    status = "success" if not errors else "partial" if deck.is_file() else "failed"
    uncertainty = list(dict.fromkeys(plan.get("uncertainty", []) + mainline.get("uncertainty", [])))
    for name, report in reports.items():
        uncertainty += [f"{name}: {issue}" for issue in report.get("errors", []) + report.get("warnings", [])]
    uncertainty += [f"build: {change}" for change in build.get("change_records", []) if change.get("severity") == "WARN"]
    uncertainty += [f"font substitution: {font}" for font in reports["render"].get("fonts", {}).get("fallbacks", [])]
    uncertainty += errors
    result = dict(contract) if isinstance(contract, dict) else {}
    result.update(public_result(output, manifest["constraints"]["case_id"], status))
    result.update({"sources": manifest.get("sources", []), "uncertainty": uncertainty, "change_records": manifest.get("change_records", []),
                   "output_contract": contract, "metrics": metrics, "constraints": manifest["constraints"],
                   "validation": {name: report.get("status", "missing") for name, report in reports.items()},
                   "test_scope": {"current_case": "executed", "organizer_fixed_cases": "not_run", "baseline_agent_comparison": "not_run"},
                   "runtime": {"python": sys.version.split()[0], "python-pptx": pptx.__version__, "platform": platform.platform(), "renderer": reports["render"].get("renderer", {})},
                   "reproduction": {"manifest": "manifest.json", "artifact_hashes": "artifact_hashes.json",
                                    "command": "python scripts/run_pipeline.py --input /input --work /app/work --output /app/output --visual-review /app/work/visual_input.json"},
                   "page_cards": "page_cards.json"})
    common_fields = {"deck": "deck.pptx", "pptx": "deck.pptx", "presentation": "deck.pptx", "pdf": "rendered.pdf", "evidence_map": "evidence_map.json",
                     "render_report": "render_report.json", "previews": "previews/", "report": "REPORT.md", "metrics": metrics}
    if isinstance(contract, dict):
        for key, value in common_fields.items():
            if key in contract: result[key] = value
    result_errors = schema_errors("result", result)
    if result_errors:
        errors += result_errors; result["uncertainty"] += result_errors
        result["status"] = "partial" if deck.is_file() else "failed"
    update_manifest(work / "manifest.json", "deliver", {"deliver_status": result["status"], "errors": errors})
    manifest = read_json(work / "manifest.json")
    final_manifest_errors = schema_errors("manifest", manifest)
    if final_manifest_errors:
        result["status"] = "partial" if deck.is_file() else "failed"; result["uncertainty"] += final_manifest_errors
        update_manifest(work / "manifest.json", "deliver", {"deliver_status": result["status"], "errors": errors + final_manifest_errors})
        manifest = read_json(work / "manifest.json")
    shutil.copyfile(work / "manifest.json", output / "manifest.json")
    lines = ["# Academic presentation delivery report", "", f"Case: `{result['case_id']}`", "", f"Status: **{result['status']}**", "",
             "## Gates", "", "| Gate | Status |", "|---|---|"] + [f"| {name} | {report.get('status', 'missing')} |" for name, report in reports.items()]
    lines += ["", "## Page cards", "", "| Slide | Type | Claim | Evidence | Time |", "|---|---|---|---|---:|"]
    for slide in plan["slides"]:
        refs = ", ".join(slide.get("claim_evidence_ids", [])) or "structural"; claim = slide.get("claim", "").replace("|", "\\|")
        lines.append(f"| {slide['slide_id']} | {slide['page_type']} | {claim} | {refs} | {slide['time_seconds']} s |")
    lines += ["", "## Uncertainty", ""] + [f"- {item}" for item in result["uncertainty"]]
    lines += ["", "## Scope", "", "Numeric consistency requires final-object lexical and semantic checks. Visual review applies only to the hash-bound LibreOffice PDF/PNG rendering. Microsoft PowerPoint compatibility was not tested.", ""]
    (output / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    write_json(output / "page_cards.json", {"pages": [{"slide_id": slide["slide_id"], "claim": slide["claim"], "evidence_ids": slide["claim_evidence_ids"]} for slide in plan["slides"]]})
    changelog = ["# Run changelog", ""] + [f"- `{row['stage']}` {row['finished_at']}: {row['status']}; {row.get('failure_reason') or 'no stage failure'}" for row in manifest.get("stages", [])]
    (output / "CHANGELOG.md").write_text("\n".join(changelog) + "\n", encoding="utf-8")
    write_json(output / "result.json", result)
    artifacts = [file_record(path, output) for path in sorted(output.rglob("*")) if path.is_file() and path.name != "artifact_hashes.json" and "versions" not in path.parts]
    write_json(output / "artifact_hashes.json", {"algorithm": "sha256", "files": artifacts})
    logger.info("delivered status=%s errors=%d", result["status"], len(errors) + len(final_manifest_errors))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
