#!/usr/bin/env python3
"""Create bidirectional slide <-> paper/section/figure/table/data-point evidence maps."""
from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path

from common import read_json, write_json


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    args = ap.parse_args()
    work, output = Path(args.work), Path(args.output)
    specs = read_json(work / "build_log.json")["slide_specs"]
    paper = read_json(work / "paper.json")
    figures = {f["id"]: f for f in read_json(work / "figure_map.json", {"figures": []})["figures"]}
    inheritance = {p["slide"]: p for p in read_json(output / "inheritance_report.json")["proofs"]}
    def valid_anchor(item):
        from common import clean_text
        page = item.get("page")
        return bool(item.get("source") == Path(paper["path"]).name and isinstance(page, int) and
                    0 < page <= len(paper["pages"]) and item.get("quote") and
                    clean_text(item["quote"]) in clean_text(paper["pages"][page - 1]["text"]))
    slides = []
    reverse = defaultdict(list)
    covered = eligible = 0
    for spec in specs:
        anchors = []
        for item in spec.get("evidence", []):
            anchor = dict(item); anchor["scope"] = "slide claim"; anchors.append(anchor)
        bullet_rows = []
        for bullet in spec.get("bullets", []):
            bullet_rows.append({"text": bullet["text"], "anchors": bullet.get("evidence", [])})
            for anchor in bullet.get("evidence", []):
                reverse[(anchor.get("source"), anchor.get("page"))].append({"slide": spec["slide"], "kind": "bullet"})
        for anchor in anchors:
            reverse[(anchor.get("source"), anchor.get("page"))].append({"slide": spec["slide"], "kind": "claim"})
        figure_rows = []
        for fid in spec.get("figure_ids", []):
            if fid in figures:
                fig = figures[fid]
                figure_rows.append({"id": fid, "label": fig["label"], "page": fig["page"],
                                    "caption": fig["caption"], "sha256": fig["sha256"],
                                    "aspect_ratio": fig["aspect_ratio"], "status": fig["status"]})
                reverse[(Path(paper["path"]).name, fig["page"])].append(
                    {"slide": spec["slide"], "kind": fig["kind"], "label": fig["label"]})
        scientific = spec["page_type"] not in ("outline", "qa")
        eligible += int(scientific)
        claim_valid = bool(anchors) and all(valid_anchor(a) for a in anchors)
        bullets_valid = all(bool(row["anchors"]) and all(valid_anchor(a) for a in row["anchors"]) for row in bullet_rows)
        figures_valid = len(figure_rows) == len(spec.get("figure_ids", []))
        has_evidence = claim_valid and bullets_valid and figures_valid
        covered += int(scientific and has_evidence)
        proof = inheritance.get(spec["slide"], {})
        slides.append({"slide": spec["slide"], "title": spec["title"], "claim": spec["claim"],
                       "page_type": spec["page_type"], "layout": spec["layout_name"],
                       "layout_xml": proof.get("slide_layout", {}).get("xml_path"),
                       "anchors": anchors, "bullets": bullet_rows, "figures": figure_rows,
                       "notes": spec.get("notes", ""),
                       "validation": {"claim_anchors": claim_valid, "bullet_anchors": bullets_valid,
                                      "figure_anchors": figures_valid},
                       "evidence_status": "PASS" if has_evidence or not scientific else "WARN"})
    reverse_rows = []
    for (source, page), refs in sorted(reverse.items(), key=lambda item: (str(item[0][0]), item[0][1])):
        unique = [dict(row) for row in {str(sorted(r.items())): r for r in refs}.values()]
        reverse_rows.append({"source": source, "page": page, "used_by": unique})
    result = {"slides": slides, "source_to_slides": reverse_rows,
              "eligible_scientific_slides": eligible, "covered_scientific_slides": covered,
              "evidence_coverage": round(covered / eligible if eligible else 1.0, 6),
              "direction": "Each slide resolves to verbatim source anchors; each source page resolves back to slide claims, bullets and figures."}
    write_json(output / "evidence_map.json", result)
    lines = ["# Bidirectional evidence map", "", "| Slide | Page type | Source anchors | Figures/tables | Status |",
             "|---:|---|---|---|---|"]
    for row in slides:
        refs = "; ".join(f"{a.get('source')} p.{a['page']} ({a.get('section')})" for a in row["anchors"]) or "structural"
        figs = "; ".join(f["label"] for f in row["figures"]) or "—"
        lines.append(f"| {row['slide']} | {row['page_type']} | {refs} | {figs} | {row['evidence_status']} |")
    (output / "evidence_map.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"evidence_coverage={covered}/{eligible}")
    return 0 if covered == eligible else 9


if __name__ == "__main__":
    raise SystemExit(main())
