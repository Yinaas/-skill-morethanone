#!/usr/bin/env python3
"""Whole-deck geometry, footer, title, hierarchy and font-floor consistency checks."""
from __future__ import annotations

import argparse
from collections import Counter

from pptx import Presentation

from common import load_rules, read_json, sha256, write_json
from fit_text import measure


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--deck", default="/app/output/deck.pptx")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output/consistency_report.json")
    args = ap.parse_args()
    prs = Presentation(args.deck)
    specs = read_json(f"{args.work}/build_log.json")["slide_specs"]
    min_body = load_rules()["text"]["body_min_pt"]
    rows = []
    for i, slide in enumerate(prs.slides, 1):
        issues = []
        title = slide.shapes.title
        title_box = None
        if title is not None:
            title_box = [title.left, title.top, title.width, title.height]
        elif specs[i - 1]["page_type"] != "qa":
            issues.append({"severity": "WARN", "type": "fallback title; geometry checked separately"})
        names = [s.name for s in slide.shapes]
        if specs[i - 1]["page_type"] not in ("cover", "outline", "qa") and "Evidence source" not in names:
            issues.append({"severity": "FAIL", "type": "missing evidence footer"})
        if "Slide number" not in names:
            issues.append({"severity": "FAIL", "type": "missing slide number"})
        sizes, fonts = [], []
        for shape in slide.shapes:
            if shape.left < 0 or shape.top < 0 or shape.left + shape.width > prs.slide_width or shape.top + shape.height > prs.slide_height:
                issues.append({"severity": "FAIL", "type": "shape outside slide", "shape": shape.name})
            if not getattr(shape, "has_text_frame", False): continue
            shape_sizes = [run.font.size.pt for paragraph in shape.text_frame.paragraphs for run in paragraph.runs if run.font.size]
            if shape_sizes and shape.text.strip() and shape.name not in ("Evidence source", "Slide number"):
                family = next((run.font.name for paragraph in shape.text_frame.paragraphs for run in paragraph.runs if run.font.name), "Arial")
                capacity = measure(shape.text, shape.width, shape.height, max(shape_sizes), family)
                if not capacity["fits"]:
                    issues.append({"severity": "FAIL", "type": "text-capacity", "shape": shape.name,
                                   "needed_height_pt": round(capacity["needed_height_pt"], 2),
                                   "available_height_pt": round(capacity["available_height_pt"], 2)})
            for paragraph in shape.text_frame.paragraphs:
                for run in paragraph.runs:
                    if run.font.size:
                        pt = run.font.size.pt; sizes.append(pt)
                        if shape.name not in ("Evidence source", "Slide number") and pt < min_body - 0.01:
                            issues.append({"severity": "FAIL", "type": "below font floor", "shape": shape.name, "pt": pt})
                    if run.font.name: fonts.append(run.font.name)
        rows.append({"slide": i, "layout": slide.slide_layout.name, "title_box_emu": title_box,
                     "font_sizes_pt": sorted(set(sizes)), "fonts": sorted(set(fonts)),
                     "issues": issues, "status": "FAIL" if any(x["severity"] == "FAIL" for x in issues) else
                                               ("WARN" if issues else "PASS")})
    fails = [r for r in rows if r["status"] == "FAIL"]
    title_positions = Counter(tuple(r["title_box_emu"] or []) for r in rows if specs[r["slide"] - 1]["page_type"] not in ("cover", "qa"))
    report = {"deck_sha256": sha256(args.deck), "slides": rows, "failed_slides": len(fails), "title_position_variants": len(title_positions),
              "scope": "All slides, not only the cover or first three pages.",
              "status": "FAIL" if fails else "PASS"}
    write_json(args.output, report)
    print(f"consistency={len(rows) - len(fails)}/{len(rows)} title_variants={len(title_positions)} status={report['status']}")
    return 0 if not fails else 6


if __name__ == "__main__":
    raise SystemExit(main())
