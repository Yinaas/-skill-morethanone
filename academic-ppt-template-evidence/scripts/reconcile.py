#!/usr/bin/env python3
"""Reconcile final claim/bullet numbers to their own quotes and figure labels to the map."""
from __future__ import annotations

import argparse
from pathlib import Path
import re

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from common import NUMBER_RE, normalize_number, numbers, read_json, sha256, write_json


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--deck", default="/app/output/deck.pptx")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output/reconciliation_report.json")
    args = ap.parse_args()
    prs = Presentation(args.deck)
    work = Path(args.work)
    paper = read_json(work / "paper.json")
    specs = read_json(work / "build_log.json")["slide_specs"]
    figure_map = read_json(work / "figure_map.json", {"figures": []})["figures"]
    figures = {f["id"]: f for f in figure_map}
    pages_report = []
    total = matched = 0
    expected_figures = actual_figures = valid_figure_refs = 0
    for idx, slide in enumerate(prs.slides):
        spec = specs[idx]
        source_pages = {a["page"] for a in spec.get("evidence", []) if a.get("page")}
        for bullet in spec.get("bullets", []):
            source_pages.update(a["page"] for a in bullet.get("evidence", []) if a.get("page"))
        page_text = "\n".join(paper["pages"][p - 1]["text"] for p in source_pages if 0 < p <= len(paper["pages"]))
        page_tokens = set(numbers(page_text))
        items = []
        if spec["page_type"] not in ("cover", "outline", "qa"):
            claim_anchors = spec.get("evidence", [])[:1]
            items.append(("title", spec["title"], spec.get("evidence", [])))
            items.append(("claim", spec["claim"], claim_anchors))
            items.extend(("bullet", b["text"], b.get("evidence", [])) for b in spec.get("bullets", []))
        checks = []
        for kind, text, anchors in items:
            anchor_tokens = set(numbers("\n".join(a.get("quote", "") for a in anchors)))
            for match in NUMBER_RE.finditer(text):
                raw = match.group(0); token = normalize_number(raw)
                ok = token in anchor_tokens
                checks.append({"item": kind, "text": text, "raw": raw, "normalized": token,
                               "matched": ok, "anchor_quotes": [a.get("quote", "") for a in anchors],
                               "source_pages": sorted({a.get("page") for a in anchors if a.get("page")}),
                               "page_level_diagnostic_match": token in page_tokens,
                               "status": "PASS" if ok else "WARN"})
                total += 1; matched += int(ok)
        expected_ids = spec.get("figure_ids", [])
        expected_figures += len(expected_ids)
        pics = sum(shape.shape_type == MSO_SHAPE_TYPE.PICTURE for shape in slide.shapes)
        actual_figures += min(pics, len(expected_ids))
        deck_text = "\n".join(shape.text for shape in slide.shapes if getattr(shape, "has_text_frame", False))
        labels = re.findall(r"(?:Figure|Fig\.?|Table)\s*[A-Za-z]?\d+(?:[.-]\d+)?", deck_text, re.I)
        label_checks = []
        for label in labels:
            # Cross-references to figures used on another slide are valid; embedding is checked separately.
            valid = any(f["label"].lower() == label.lower() for f in figure_map)
            valid_figure_refs += int(valid)
            label_checks.append({"label": label, "matched": valid})
        warnings = [c for c in checks if not c["matched"]]
        warnings.extend(c for c in label_checks if not c["matched"])
        if pics < len(expected_ids):
            warnings.append({"type": "missing figure", "expected": expected_ids, "pictures": pics})
        pages_report.append({"slide": idx + 1, "numeric_checks": checks,
                             "numeric_mismatches": len([c for c in checks if not c["matched"]]),
                             "expected_figure_ids": expected_ids, "picture_count": pics,
                             "figure_labels": label_checks, "source_pages": sorted(source_pages),
                             "status": "WARN" if warnings else "PASS"})
    numeric_rate = matched / total if total else 1.0
    label_total = sum(len(p["figure_labels"]) for p in pages_report)
    figure_rate = valid_figure_refs / label_total if label_total else 1.0
    embedding_rate = actual_figures / expected_figures if expected_figures else 1.0
    report = {"deck_sha256": sha256(args.deck), "slides": pages_report,
              "numeric_total": total, "numeric_matched": matched,
              "numeric_consistency_rate": round(numeric_rate, 6),
              "figure_reference_total": label_total, "figure_reference_valid": valid_figure_refs,
              "figure_reference_accuracy": round(figure_rate, 6),
              "expected_figures": expected_figures, "embedded_figures": actual_figures,
              "figure_embedding_rate": round(embedding_rate, 6),
              "unmatched": [{"slide": p["slide"], "items": [c for c in p["numeric_checks"] if not c["matched"]]}
                            for p in pages_report if p["numeric_mismatches"]],
              "scope": "Each title/claim/bullet is checked only against its own verbatim anchors; page-level matches are diagnostics, not acceptance. Semantic equivalence is not certified.",
              "status": "WARN" if numeric_rate < 1 or figure_rate < 1 or embedding_rate < 1 else "PASS"}
    write_json(args.output, report)
    print(f"numbers={matched}/{total} figure_refs={valid_figure_refs}/{label_total} status={report['status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
