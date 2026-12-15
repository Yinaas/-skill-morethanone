#!/usr/bin/env python3
"""Validate an Agent's per-page visual observations and bind them to current artifact hashes."""
from __future__ import annotations

import argparse
from pathlib import Path

from common import UTC, read_json, setup_logging, sha256, update_manifest, write_json

CHECKS = ["text_legible", "no_overflow_or_clipping", "figure_content_matches", "caption_matches", "template_style_preserved", "research_logic_visible"]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--review", required=True, help="Agent-authored per-page observations after opening every PNG")
    parser.add_argument("--work", default="/app/work"); parser.add_argument("--output", default="/app/output")
    args = parser.parse_args()
    work, output = Path(args.work), Path(args.output); review = read_json(args.review)
    render = read_json(output / "render_report.json"); plan = read_json(work / "page_plan.json")
    errors = []; current_deck = sha256(output / "deck.pptx"); current_pdf = sha256(output / "rendered.pdf")
    if render.get("deck_sha256") != current_deck or render.get("pdf", {}).get("sha256") != current_pdf:
        errors.append("Render report is stale for current deck/PDF.")
    rows = review.get("slides", [])
    if len(rows) != len(plan["slides"]): errors.append("Visual review must contain every slide exactly once.")
    by_id = {row.get("slide_id"): row for row in rows}
    if len(by_id) != len(rows): errors.append("Duplicate slide_id in visual review.")
    validated = []
    for index, slide in enumerate(plan["slides"], 1):
        row = by_id.get(slide["slide_id"])
        if not row:
            errors.append(f"Missing visual review: {slide['slide_id']}"); continue
        preview = output / "previews" / f"page-{index:02d}.png"
        if not preview.is_file() or row.get("preview_sha256") != sha256(preview):
            errors.append(f"Preview hash mismatch: {slide['slide_id']}")
        for check in CHECKS:
            if row.get(check) is not True: errors.append(f"{slide['slide_id']}: {check} is not confirmed")
        observation = row.get("observation", "").strip()
        if len(observation) < 12 or observation.lower() in {"looks good", "pass", "no issues"}:
            errors.append(f"{slide['slide_id']}: observation must describe visible evidence, not a status declaration")
        issues = row.get("issues", [])
        if any(issue.get("severity") in {"fail", "error"} for issue in issues): errors.append(f"{slide['slide_id']}: unresolved visual failure")
        validated.append({**row, "preview": f"previews/page-{index:02d}.png", "preview_sha256": sha256(preview) if preview.is_file() else None})
    report = {"case_id": plan["case_id"], "status": "failed" if errors else "passed_with_warnings" if any(row.get("issues") for row in validated) else "passed",
              "reviewed_by": "Agent using image inspection", "reviewed_at": UTC(), "deck_sha256": current_deck, "pdf_sha256": current_pdf,
              "slides": validated, "errors": errors, "required_checks": CHECKS,
              "scope": "Every current rendered PNG must be opened and semantically inspected. Hash binding invalidates review after any deck/PDF/PNG change."}
    write_json(output / "visual_review.json", report)
    update_manifest(work / "manifest.json", "visual", {"visual_status": report["status"], "deck_sha256": current_deck})
    setup_logging(work, "visual").info("visual %s pages=%d errors=%d", report["status"], len(validated), len(errors))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
