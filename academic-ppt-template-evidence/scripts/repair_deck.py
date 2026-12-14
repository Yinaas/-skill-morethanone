#!/usr/bin/env python3
"""Conservative render repair: only move edge-touching slide shapes inward."""
from __future__ import annotations

import argparse
from pathlib import Path

from pptx import Presentation
from pptx.util import Inches

from common import read_json, record, write_json


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--deck", required=True)
    ap.add_argument("--render-report", required=True)
    ap.add_argument("--log", required=True)
    args = ap.parse_args()
    report = read_json(args.render_report)
    flagged = {p["page"] for p in report.get("pages", []) if any(i["type"] == "edge-ink" for i in p.get("issues", []))}
    prs = Presentation(args.deck)
    records = []
    margin = Inches(0.04)
    for page in sorted(flagged):
        slide = prs.slides[page - 1]
        for shape in slide.shapes:
            before = [shape.left, shape.top, shape.width, shape.height]
            changed = False
            if shape.left < margin:
                shape.left = margin; changed = True
            if shape.top < margin:
                shape.top = margin; changed = True
            if shape.left + shape.width > prs.slide_width - margin or shape.top + shape.height > prs.slide_height - margin:
                available_w = max(Inches(0.1), prs.slide_width - margin - shape.left)
                available_h = max(Inches(0.1), prs.slide_height - margin - shape.top)
                scale = min(available_w / shape.width, available_h / shape.height, 1.0)
                shape.width = int(shape.width * scale)
                shape.height = int(shape.height * scale)
                changed = True
            if changed and shape.width > margin and shape.height > margin:
                records.append(record("S4", "render-edge-repair", "non-background ink touched export edge",
                                      f"slide {page}:{shape.name}", before=before,
                                      after=[shape.left, shape.top, shape.width, shape.height], severity="FIXED"))
    if records:
        prs.save(args.deck)
    write_json(args.log, {"repairs": records, "repairable": bool(records)})
    print(f"render_repairs={len(records)}")
    return 0 if records else 7


if __name__ == "__main__":
    raise SystemExit(main())
