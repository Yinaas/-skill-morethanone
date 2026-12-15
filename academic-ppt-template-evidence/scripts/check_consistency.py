#!/usr/bin/env python3
"""Check final-slide geometry, template hierarchy, font floors and conservative text capacity."""
from __future__ import annotations

import argparse
from collections import Counter

from pptx import Presentation

from common import load_rules, read_json, sha256, write_json
from fit_text import measure


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--deck", default="/app/output/deck.pptx"); parser.add_argument("--work", default="/app/work")
    parser.add_argument("--output", default="/app/output/consistency_report.json")
    args = parser.parse_args()
    prs = Presentation(args.deck); specs = read_json(f"{args.work}/build_log.json")["slide_specs"]
    rules = load_rules()["text"]; rows = []
    for index, (slide, log) in enumerate(zip(prs.slides, specs), 1):
        spec = log["spec"]; issues = []
        title_box = [slide.shapes.title.left, slide.shapes.title.top, slide.shapes.title.width, slide.shapes.title.height] if slide.shapes.title else None
        names = [shape.name for shape in slide.shapes]
        if spec["page_type"] not in {"title", "qa"} and "Evidence source" not in names:
            issues.append({"severity": "FAIL", "type": "missing evidence footer"})
        if "Slide number" not in names and not any(shape.is_placeholder and "SLIDE_NUMBER" in str(shape.placeholder_format.type) for shape in slide.placeholders):
            issues.append({"severity": "FAIL", "type": "missing slide number"})
        sizes, fonts = [], []
        for shape in slide.shapes:
            if shape.left < 0 or shape.top < 0 or shape.left + shape.width > prs.slide_width or shape.top + shape.height > prs.slide_height:
                issues.append({"severity": "FAIL", "type": "shape outside slide", "shape": shape.name})
            if not getattr(shape, "has_text_frame", False): continue
            direct_sizes = [run.font.size.pt for paragraph in shape.text_frame.paragraphs for run in paragraph.runs if run.font.size]
            direct_fonts = [run.font.name for paragraph in shape.text_frame.paragraphs for run in paragraph.runs if run.font.name]
            sizes.extend(direct_sizes); fonts.extend(direct_fonts)
            if shape.text.strip() and shape.name not in {"Evidence source", "Slide number"}:
                default = rules["default_title_pt"] if shape.shape_id == log["shape_map"]["title"] else rules["default_body_pt"]
                effective = max(direct_sizes) if direct_sizes else default
                capacity = measure(shape.text, shape.width, shape.height, effective, direct_fonts[0] if direct_fonts else "template-inherited", rules["line_spacing"], rules["box_padding_in"])
                if not capacity["fits"]:
                    issues.append({"severity": "FAIL", "type": "text-capacity", "shape": shape.name,
                                   "needed_height_pt": round(capacity["needed_height_pt"], 2), "available_height_pt": round(capacity["available_height_pt"], 2)})
            if shape.name not in {"Evidence source", "Slide number", "Figure caption"}:
                floor = rules["title_min_pt"] if shape.shape_id == log["shape_map"]["title"] else rules["body_min_pt"]
                for size in direct_sizes:
                    if size < floor - 0.01: issues.append({"severity": "FAIL", "type": "below font floor", "shape": shape.name, "pt": size})
        rows.append({"slide": index, "slide_id": log["slide_id"], "layout": slide.slide_layout.name, "title_box_emu": title_box,
                     "font_sizes_pt": sorted(set(sizes)), "fonts": sorted(set(fonts)), "issues": issues,
                     "status": "FAIL" if any(issue["severity"] == "FAIL" for issue in issues) else "PASS"})
    fails = [row for row in rows if row["status"] == "FAIL"]
    title_positions = Counter(tuple(row["title_box_emu"] or []) for row in rows if specs[row["slide"] - 1]["spec"]["page_type"] not in {"title", "qa"})
    report = {"deck_sha256": sha256(args.deck), "slides": rows, "failed_slides": len(fails), "title_position_variants": len(title_positions),
              "scope": "All slides; inherited sizes use conservative default estimates and are additionally subject to rendered visual review.", "status": "FAIL" if fails else "PASS"}
    write_json(args.output, report)
    print(f"consistency={len(rows) - len(fails)}/{len(rows)} title_variants={len(title_positions)} status={report['status']}")
    return 0 if not fails else 6


if __name__ == "__main__":
    raise SystemExit(main())
