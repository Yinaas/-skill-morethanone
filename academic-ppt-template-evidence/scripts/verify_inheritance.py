#!/usr/bin/env python3
"""Independently prove slide -> layout -> master -> theme for every deck page."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

from pptx import Presentation
from pptx.opc.constants import RELATIONSHIP_TYPE as RT

from common import read_json, sha256, write_json


def part(part):
    return {"xml_path": str(part.partname), "sha256": hashlib.sha256(part.blob).hexdigest()}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--deck", default="/app/output/deck.pptx")
    ap.add_argument("--template-json", default="/app/work/template.json")
    ap.add_argument("--output", default="/app/output/inheritance_report.json")
    args = ap.parse_args()
    prs = Presentation(args.deck)
    template = read_json(args.template_json)
    original_layouts = {row["layout"]["sha256"]: row for row in template["inheritance"]}
    proofs = []
    for number, slide in enumerate(prs.slides, 1):
        layout = slide.slide_layout
        master = layout.slide_master
        theme = None
        for rel in master.part.rels.values():
            if rel.reltype == RT.THEME:
                theme = rel.target_part; break
        layout_proof = part(layout.part); master_proof = part(master.part)
        theme_proof = part(theme) if theme is not None else {"xml_path": None, "sha256": None}
        placeholders = [{"idx": shape.placeholder_format.idx, "type": str(shape.placeholder_format.type),
                         "name": shape.name} for shape in slide.placeholders]
        layout_idx = sorted(p.placeholder_format.idx for p in layout.placeholders)
        slide_idx = sorted(p["idx"] for p in placeholders)
        inherited = original_layouts.get(layout_proof["sha256"])
        chain_ok = bool(theme is not None and inherited and
                        inherited["master"]["sha256"] == master_proof["sha256"] and
                        inherited["theme"]["sha256"] == theme_proof["sha256"] and
                        set(slide_idx).issubset(set(layout_idx)))
        xml = slide.part.blob.decode("utf-8", errors="replace")
        explicit_theme_refs = xml.count("schemeClr") + xml.count("+mj-") + xml.count("+mn-")
        proofs.append({"slide": number, "slide_part": part(slide.part),
                       "slide_layout": {"name": layout.name, **layout_proof},
                       "slide_master": {"name": master.name, **master_proof},
                       "theme": {"name": inherited.get("theme_name") if inherited else None, **theme_proof},
                       "placeholders": placeholders, "layout_placeholder_idx": layout_idx,
                       "template_layout_match": bool(inherited), "explicit_theme_reference_count": explicit_theme_refs,
                       "status": "PASS" if chain_ok else "FAIL"})
    passed = sum(p["status"] == "PASS" for p in proofs)
    coverage = passed / len(proofs) if proofs else 0.0
    report = {"deck_sha256": sha256(args.deck), "total_slides": len(proofs), "passed": passed,
              "inheritance_coverage": round(coverage, 6), "proofs": proofs,
              "status": "PASS" if proofs and passed == len(proofs) else "FAIL",
              "verification": "Resolved OOXML relationships and compared layout/master/theme SHA-256 to the actual input template."}
    write_json(args.output, report)
    print(f"inheritance={passed}/{len(proofs)} status={report['status']}")
    return 0 if report["status"] == "PASS" else 5


if __name__ == "__main__":
    raise SystemExit(main())
