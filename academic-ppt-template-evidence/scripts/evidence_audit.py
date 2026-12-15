#!/usr/bin/env python3
"""Audit final PPTX objects and construct bidirectional, source-hash-bound evidence maps."""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from common import clean_text, read_json, setup_logging, sha256, skill_root, update_manifest, write_json
from figures import verify_source_crop


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", default="/app/work"); parser.add_argument("--output", default="/app/output")
    args = parser.parse_args()
    work, output = Path(args.work), Path(args.output)
    plan, paper = read_json(work / "page_plan.json"), read_json(work / "paper.json")
    build = read_json(work / "build_log.json")
    figures = {row.get("figure_id", row.get("id")): row for row in read_json(work / "figure_map.json", {"figures": []})["figures"]}
    deck = output / "deck.pptx"; prs = Presentation(str(deck)); deck_hash = sha256(deck)
    errors, warnings = [], []
    evidence = {row["evidence_id"]: dict(row) for row in plan["evidence"]}
    source_ids = {row["source_id"]: row for row in plan["sources"]}
    if source_ids.get("S001", {}).get("source_sha256") != paper["file"]["sha256"] or sha256(paper["path"]) != paper["file"]["sha256"]:
        errors.append({"code": "SOURCE_IDENTITY", "detail": "Current source file differs from the hash recorded in page_plan/paper."})
    for row in evidence.values():
        row["destination_slide_ids"], row["destination_claim_ids"] = [], []
        page = row["physical_page"]
        if not 1 <= page <= len(paper["pages"]):
            errors.append({"code": "INVALID_PAGE", "detail": row["evidence_id"]}); continue
        if clean_text(row["source_excerpt"]) not in clean_text(paper["pages"][page - 1]["text"]):
            errors.append({"code": "SOURCE_EXCERPT_MISMATCH", "detail": row["evidence_id"]})
        if row.get("printed_page") is not None and paper["pages"][page - 1].get("printed_page") not in {None, row["printed_page"]}:
            errors.append({"code": "PRINTED_PAGE_MISMATCH", "detail": row["evidence_id"]})
        if row.get("figure_id") and row["figure_id"] not in figures:
            errors.append({"code": "MISSING_FIGURE_BINDING", "detail": f"{row['evidence_id']}:{row['figure_id']}"})
        if row.get("panel_id") and row["panel_id"].lower() not in row.get("caption", "").lower():
            errors.append({"code": "AMBIGUOUS_PANEL", "detail": f"{row['evidence_id']} does not quote an exact panel-bearing caption."})
        if row.get("table_id") and not row.get("caption"):
            errors.append({"code": "MISSING_TABLE_CAPTION", "detail": row["evidence_id"]})
        if row["source_id"] not in source_ids:
            errors.append({"code": "UNKNOWN_SOURCE", "detail": row["evidence_id"]})
    slides, reverse = [], defaultdict(set)
    if len(prs.slides) != len(build.get("slide_specs", [])) or len(prs.slides) != len(plan["slides"]):
        errors.append({"code": "SLICE_COUNT", "detail": "Final deck, build log and page plan differ."})
    for index, (actual, log, spec) in enumerate(zip(prs.slides, build.get("slide_specs", []), plan["slides"]), 1):
        if log.get("spec") != spec:
            errors.append({"code": "STALE_BUILD_SPEC", "slide_id": spec["slide_id"]})
        shapes = {shape.shape_id: shape for shape in actual.shapes}
        expected_shapes = {value for key, value in log["shape_map"].items() if key not in {"bullet_paragraphs", "pictures"} and value is not None}
        for label, shape_id in log["shape_map"].items():
            if label in {"bullet_paragraphs", "pictures"} or shape_id is None: continue
            if shape_id not in shapes:
                errors.append({"code": "MISSING_SHAPE", "slide_id": spec["slide_id"], "detail": f"{label}:{shape_id}"})
        title = shapes.get(log["shape_map"]["title"])
        if title is None or title.text != log["expected"]["title"]:
            errors.append({"code": "TITLE_TEXT_MISMATCH", "slide_id": spec["slide_id"]})
        body = shapes.get(log["shape_map"].get("body"))
        actual_paragraphs = [p.text for p in body.text_frame.paragraphs if p.text] if body is not None and body.has_text_frame else []
        if actual_paragraphs != log["expected"]["body_paragraphs"]:
            errors.append({"code": "BODY_TEXT_MISMATCH", "slide_id": spec["slide_id"], "expected": log["expected"]["body_paragraphs"], "actual": actual_paragraphs})
        for label in ("caption", "footer", "slide_number"):
            shape = shapes.get(log["shape_map"].get(label))
            actual_text = shape.text if shape is not None and shape.has_text_frame else ""
            if actual_text != log["expected"].get(label, ""):
                errors.append({"code": f"{label.upper()}_TEXT_MISMATCH", "slide_id": spec["slide_id"]})
        actual_notes = actual.notes_slide.notes_text_frame.text if actual.has_notes_slide else ""
        if actual_notes != log["expected"]["notes"]:
            errors.append({"code": "NOTES_MISMATCH", "slide_id": spec["slide_id"]})
        for shape in actual.shapes:
            if getattr(shape, "has_text_frame", False) and shape.text.strip() and shape.shape_id not in expected_shapes:
                structural = shape.is_placeholder and any(word in str(shape.placeholder_format.type) for word in ("FOOTER", "DATE", "SLIDE_NUMBER", "HEADER"))
                if not structural:
                    errors.append({"code": "UNMAPPED_TEXT_OBJECT", "slide_id": spec["slide_id"], "detail": shape.name})
        refs = list(spec.get("claim_evidence_ids", []))
        for bullet in spec.get("bullets", []): refs.extend(bullet.get("evidence_ids", []))
        for ref in refs:
            if ref not in evidence:
                errors.append({"code": "UNKNOWN_DESTINATION_EVIDENCE", "slide_id": spec["slide_id"], "detail": ref}); continue
            evidence[ref]["destination_slide_ids"].append(spec["slide_id"])
            evidence[ref]["destination_claim_ids"].append(spec["claim_id"])
            item = evidence[ref]
            reverse[f"{item['source_id']}:P{item['physical_page']:03d}"].add(spec["slide_id"])
        actual_media = {}
        for shape in actual.shapes:
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                actual_media[shape.shape_id] = hashlib.sha256(shape.image.blob).hexdigest()
        expected_media = {row["shape_id"]: row["media_sha256"] for row in log.get("media", [])}
        if actual_media != expected_media:
            errors.append({"code": "MEDIA_HASH_MISMATCH", "slide_id": spec["slide_id"], "expected": expected_media, "actual": actual_media})
        for row in log.get("media", []):
            figure = figures.get(row["figure_id"])
            if not figure or figure.get("source_sha256") != source_ids["S001"]["source_sha256"]:
                errors.append({"code": "FIGURE_SOURCE_HASH", "slide_id": spec["slide_id"], "detail": row["figure_id"]})
            if not figure or not verify_source_crop(paper, figure):
                errors.append({"code": "FIGURE_CROP_REPLAY", "slide_id": spec["slide_id"], "detail": row["figure_id"]})
            if row.get("effective_dpi", 0) < 200:
                errors.append({"code": "PLACED_DPI", "slide_id": spec["slide_id"], "detail": row})
            if row.get("aspect_ratio_delta", 1) > 0.01:
                errors.append({"code": "ASPECT_RATIO", "slide_id": spec["slide_id"], "detail": row})
        slides.append({"slide_id": spec["slide_id"], "claim_id": spec["claim_id"], "evidence_ids": sorted(set(refs)), "figure_ids": spec.get("figure_ids", []), "shape_map": log["shape_map"]})
    for figure_id, figure in figures.items():
        destinations = [row["slide_id"] for row in slides if figure_id in row.get("figure_ids", [])]
        if figure.get("core_evidence") and not destinations:
            errors.append({"code": "CORE_FIGURE_UNUSED", "detail": figure_id})
    for row in evidence.values():
        row["destination_slide_ids"] = sorted(set(row["destination_slide_ids"]))
        row["destination_claim_ids"] = sorted(set(row["destination_claim_ids"]))
    plan_hash = sha256(work / "page_plan.json")
    result_map = {"case_id": plan["case_id"], "deck_sha256": deck_hash, "page_plan_sha256": plan_hash, "sources": plan["sources"], "evidence": list(evidence.values()), "slides": slides,
                  "source_to_slides": {key: sorted(values) for key, values in sorted(reverse.items())}}
    import jsonschema
    schema = read_json(skill_root() / "schemas" / "evidence_map.schema.json")
    for issue in jsonschema.Draft202012Validator(schema).iter_errors(result_map):
        errors.append({"code": "EVIDENCE_MAP_SCHEMA", "detail": f"{list(issue.path)}: {issue.message}"})
    scientific = [row for row in plan["slides"] if row["page_type"] not in {"title", "qa"} and "extraction_limit" not in row.get("narrative_roles", [])]
    covered = [row for row in scientific if row.get("claim_evidence_ids") and not any(error.get("slide_id") == row["slide_id"] for error in errors)]
    report = {"case_id": plan["case_id"], "deck_sha256": deck_hash, "page_plan_sha256": plan_hash, "mainline_sha256": sha256(work / "mainline.json"), "status": "failed" if errors else "passed_with_warnings" if warnings else "passed",
              "errors": errors, "warnings": warnings, "evidence_coverage": round(len(covered) / len(scientific), 6) if scientific else 1.0,
              "scope": "Final PPTX title/body/caption/footer/notes and media bytes are checked; page-level text match alone is never acceptance."}
    write_json(output / "evidence_map.json", result_map)
    report["evidence_map_sha256"] = sha256(output / "evidence_map.json")
    write_json(output / "evidence_audit.json", report)
    update_manifest(work / "manifest.json", "evidence", {"evidence_status": report["status"], "deck_sha256": deck_hash})
    setup_logging(work, "evidence").info("evidence %s errors=%d", report["status"], len(errors))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
