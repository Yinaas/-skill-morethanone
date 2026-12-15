#!/usr/bin/env python3
"""Validate research-type coverage, claim strength, evidence linkage and slide transitions."""
from __future__ import annotations

import argparse
from pathlib import Path

from common import clean_text, load_rules, read_json, setup_logging, sha256, skill_root, update_manifest, write_json


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--output", default="/app/output")
    args = parser.parse_args()
    work, output = Path(args.work), Path(args.output); output.mkdir(parents=True, exist_ok=True)
    mainline, plan = read_json(work / "mainline.json"), read_json(work / "page_plan.json")
    import jsonschema
    errors, warnings = [], []
    for name, value in [("mainline", mainline), ("page_plan", plan)]:
        schema = read_json(skill_root() / "schemas" / f"{name}.schema.json")
        for item in jsonschema.Draft202012Validator(schema).iter_errors(value):
            errors.append({"code": "SCHEMA", "detail": f"{name} {list(item.path)}: {item.message}"})
    evidence_ids = {item["evidence_id"] for item in plan.get("evidence", [])}
    slides = plan.get("slides", [])
    slide_by_id = {item["slide_id"]: item for item in slides}
    if plan.get("slide_count") != len(slides):
        errors.append({"code": "SLIDE_COUNT", "detail": "slide_count differs from actual slides"})
    for field, assertion in mainline.items():
        if not isinstance(assertion, dict) or "status" not in assertion:
            continue
        if assertion["status"] in {"reported", "inferred"} and not assertion.get("value"):
            errors.append({"code": "EMPTY_MAINLINE_VALUE", "detail": field})
        for ref in assertion.get("evidence_refs", []):
            if ref not in evidence_ids:
                errors.append({"code": "UNKNOWN_MAINLINE_EVIDENCE", "detail": f"{field}:{ref}"})
        if assertion["status"] == "unsupported" and assertion.get("value"):
            errors.append({"code": "UNSUPPORTED_VALUE", "detail": field})
    core_refs = set(mainline["main_results"].get("evidence_refs", []))
    limitation_refs = set(mainline["limitations"].get("evidence_refs", []))
    used_result_refs, used_limitation_refs = set(), set()
    claims = {}
    for index, slide in enumerate(slides):
        sid = slide["slide_id"]
        if slide["page_type"] not in {"title", "qa"} and not slide.get("claim_evidence_ids") and "extraction_limit" not in slide.get("narrative_roles", []):
            errors.append({"code": "UNSOURCED_CLAIM", "slide_id": sid})
        for ref in slide.get("claim_evidence_ids", []):
            if ref not in evidence_ids:
                errors.append({"code": "UNKNOWN_CLAIM_EVIDENCE", "slide_id": sid, "detail": ref})
        if slide["page_type"] in {"main_results", "secondary_results", "subgroup_analysis", "sensitivity_analysis"}:
            used_result_refs.update(slide.get("claim_evidence_ids", []))
        if slide["page_type"] == "limitations" or "limitations" in slide.get("narrative_roles", []):
            used_limitation_refs.update(slide.get("claim_evidence_ids", []))
        if len(slide.get("bullets", [])) > (2 if slide.get("figure_ids") else load_rules()["text"]["max_bullets"]):
            errors.append({"code": "DENSITY", "slide_id": sid, "detail": "Reduce text when a large figure is present; reorganize instead of shrinking indefinitely."})
        normalized = clean_text(slide.get("claim", "")).casefold()
        if normalized and slide.get("claim_strength") != "structural":
            if normalized in claims:
                errors.append({"code": "DUPLICATE_CLAIM", "slide_id": sid, "detail": f"Duplicates {claims[normalized]}"})
            claims[normalized] = sid
        transition = slide.get("transition_check", {})
        if transition.get("status") != "logical":
            errors.append({"code": "TRANSITION_UNRESOLVED", "slide_id": sid, "detail": transition.get("relation", "")})
        if index > 0 and transition.get("from_slide_id") != slides[index - 1]["slide_id"]:
            errors.append({"code": "TRANSITION_LINK", "slide_id": sid})
        if transition.get("from_slide_id") and transition.get("from_slide_id") not in slide_by_id:
            errors.append({"code": "TRANSITION_TARGET", "slide_id": sid})
        if clean_text(slide.get("title", "")).casefold() in {"results", "study design", "statistical analysis", "方法", "结果"}:
            warnings.append({"code": "TOPIC_ONLY_TITLE", "slide_id": sid, "detail": "Use an evidence-supported takeaway title."})
        if mainline["paper_type"] in {"cohort_study", "case_control_study", "cross_sectional_study", "bioinformatics_study"}:
            if slide.get("claim_strength") == "demonstrated" or any(word in slide.get("claim", "").lower() for word in ["causes", "proves", "leads to"]):
                errors.append({"code": "CAUSAL_OVERCLAIM", "slide_id": sid})
    missing_results = core_refs - used_result_refs
    missing_limits = limitation_refs - used_limitation_refs
    if missing_results:
        errors.append({"code": "KEY_RESULT_OMITTED", "detail": sorted(missing_results), "note": "Includes key negative/null results selected in mainline."})
    if missing_limits:
        errors.append({"code": "LIMITATION_OMITTED", "detail": sorted(missing_limits)})
    registry = read_json(skill_root() / "rules" / "research_types.json")
    focus = set(registry["universal_focus"])
    if mainline["paper_type"] in registry["types"]:
        focus.update(registry["types"][mainline["paper_type"]]["required_focus"])
    roles = {role for slide in slides for role in slide.get("narrative_roles", [])}
    for required in sorted(focus):
        if required not in roles:
            warnings.append({"code": "RESEARCH_TYPE_FOCUS", "detail": f"{required} is not explicit; combine only if source-supported and record the rationale."})
    if mainline.get("paper_type_status") != "reported":
        warnings.append({"code": "PAPER_TYPE_INFERRED", "detail": mainline.get("paper_type")})
    status = "failed" if errors else "passed_with_warnings" if warnings else "passed"
    report = {"case_id": plan.get("case_id"), "page_plan_sha256": sha256(work / "page_plan.json"), "mainline_sha256": sha256(work / "mainline.json"), "status": status, "errors": errors, "warnings": warnings,
              "slide_transition_check": [{"slide_id": s["slide_id"], **s["transition_check"]} for s in slides],
              "key_result_coverage": {"required": sorted(core_refs), "used": sorted(used_result_refs)},
              "limitation_coverage": {"required": sorted(limitation_refs), "used": sorted(used_limitation_refs)}}
    write_json(output / "narrative_audit.json", report)
    update_manifest(work / "manifest.json", "narrative", {"narrative_status": status})
    setup_logging(work, "narrative").info("narrative %s errors=%d warnings=%d", status, len(errors), len(warnings))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
