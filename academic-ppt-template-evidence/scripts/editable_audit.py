#!/usr/bin/env python3
"""Exercise independent native-object edits in a copy and prove non-target slides stay unchanged."""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
from pathlib import Path
import tempfile

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from common import read_json, setup_logging, sha256, update_manifest, write_json


def slide_hashes(prs: Presentation) -> dict[int, str]:
    result = {}
    for index, slide in enumerate(prs.slides, 1):
        digest = hashlib.sha256(slide.part.blob)
        if slide.has_notes_slide: digest.update(slide.notes_slide.part.blob)
        result[index] = digest.hexdigest()
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", default="/app/work"); parser.add_argument("--output", default="/app/output")
    args = parser.parse_args()
    work, output = Path(args.work), Path(args.output)
    deck = output / "deck.pptx"; original_hash = sha256(deck)
    build = read_json(work / "build_log.json")
    baseline = Presentation(str(deck)); baseline_hashes = slide_hashes(baseline)
    fd, temporary = tempfile.mkstemp(prefix="editable-audit-", suffix=".pptx", dir=str(work)); os.close(fd)
    errors, rows = [], []
    try:
        for number, log in enumerate(build["slide_specs"], 1):
            checks = {}
            operations = [(name, log["shape_map"].get(name)) for name in ["title", "body", "caption", "notes"]]
            operations += [(f"picture:{shape_id}", shape_id) for shape_id in log["shape_map"].get("pictures", [])]
            for operation, shape_id in operations:
                shutil.copyfile(deck, temporary)
                prs = Presentation(temporary); slide = prs.slides[number - 1]
                shapes = {shape.shape_id: shape for shape in slide.shapes}; shape = shapes.get(shape_id)
                applicable = operation in {"title", "notes"} or shape_id is not None
                if not applicable:
                    checks[operation] = {"status": "not_applicable"}; continue
                before_target = slide_hashes(prs)[number]
                if operation == "notes":
                    slide.notes_slide.notes_text_frame.text = "EDITABILITY_PROBE_NOT_DELIVERED"
                elif operation.startswith("picture:"):
                    if shape is None or shape.shape_type != MSO_SHAPE_TYPE.PICTURE:
                        errors.append({"code": "NON_NATIVE_PICTURE", "slide_id": log["slide_id"]}); checks[operation] = {"status": "failed"}; continue
                    shape.left += 12700
                else:
                    if shape is None or not getattr(shape, "has_text_frame", False):
                        errors.append({"code": "NON_TEXT_OBJECT", "slide_id": log["slide_id"], "detail": operation}); checks[operation] = {"status": "failed"}; continue
                    shape.text = "EDITABILITY_PROBE_NOT_DELIVERED"
                prs.save(temporary); changed = Presentation(temporary); after_hashes = slide_hashes(changed)
                target_changed = after_hashes[number] != before_target
                non_target = all(after_hashes[other] == baseline_hashes[other] for other in baseline_hashes if other != number)
                passed = target_changed and non_target
                checks[operation] = {"status": "passed" if passed else "failed", "target_changed": target_changed, "non_target_slides_unchanged": non_target}
                if not passed: errors.append({"code": "LOCAL_EDIT_ISOLATION", "slide_id": log["slide_id"], "detail": operation})
            prs = Presentation(str(deck))
            for shape in prs.slides[number - 1].shapes:
                if shape.shape_type == MSO_SHAPE_TYPE.PICTURE and shape.width * shape.height >= prs.slide_width * prs.slide_height * 0.95:
                    errors.append({"code": "FULL_SLIDE_BITMAP", "slide_id": log["slide_id"], "detail": shape.name})
            rows.append({"slide_id": log["slide_id"], "checks": checks})
    finally:
        if os.path.exists(temporary): os.unlink(temporary)
    if sha256(deck) != original_hash:
        errors.append({"code": "AUDIT_MUTATED_DECK"})
    passed = all(check.get("status") in {"passed", "not_applicable"} for row in rows for check in row["checks"].values())
    report = {"case_id": build["case_id"], "deck_sha256": original_hash, "page_plan_sha256": sha256(work / "page_plan.json"), "status": "passed" if passed and not errors else "failed",
              "slides": rows, "errors": errors, "scope": "Actual edit probes ran only on a temporary copy; original deck hash was rechecked. Picture edits retain original media bytes."}
    write_json(output / "editable_object_audit.json", report)
    update_manifest(work / "manifest.json", "editable", {"editable_status": report["status"], "deck_sha256": original_hash})
    setup_logging(work, "editable").info("editable %s errors=%d", report["status"], len(errors))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
