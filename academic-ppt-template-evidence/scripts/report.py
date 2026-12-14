#!/usr/bin/env python3
"""S5: compile page cards, source/version hashes, honest limitations and result.json."""
from __future__ import annotations

import argparse
from pathlib import Path
import platform
import shutil
import sys

import pptx

from common import file_record, read_json, setup_logging, sha256, update_manifest, write_json


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    args = ap.parse_args()
    work, output = Path(args.work), Path(args.output)
    logger = setup_logging(work, "S5-report")
    manifest = read_json(work / "manifest.json")
    build = read_json(work / "build_log.json")
    evidence = read_json(output / "evidence_map.json")
    inheritance = read_json(output / "inheritance_report.json")
    reconciliation = read_json(output / "reconciliation_report.json")
    consistency = read_json(output / "consistency_report.json")
    render = read_json(output / "render_report.json")
    figures = read_json(work / "figure_map.json", {"figures": []})["figures"]
    if (work / "run.log").exists(): shutil.copyfile(work / "run.log", output / "run.log")
    uncertainty = list(manifest.get("uncertainty", []))
    for row in reconciliation["unmatched"]:
        for item in row["items"]:
            uncertainty.append(f"Slide {row['slide']}: numeric token {item['raw']} not found on mapped source page(s) {item['source_pages']}; marked WARN, not rewritten.")
    if reconciliation["figure_reference_accuracy"] < 1:
        uncertainty.append("One or more figure/table references do not resolve 1:1 to the figure map; see reconciliation_report.json.")
    if reconciliation["figure_embedding_rate"] < 1:
        uncertainty.append("One or more requested figures/tables has no corresponding embedded picture; see reconciliation_report.json.")
    if evidence["evidence_coverage"] < 1:
        for slide in evidence["slides"]:
            if slide["evidence_status"] != "PASS":
                uncertainty.append(f"Slide {slide['slide']}: evidence validation failed: {slide['validation']}.")
    for change in build.get("change_records", []):
        if change.get("severity") == "WARN":
            uncertainty.append(f"{change.get('target')}: {change.get('action')} — {change.get('reason')}.")
    for fig in figures:
        for warning in fig.get("warnings", []): uncertainty.append(f"{fig['label']}: {warning}.")
    for font in render["fonts"]["fallbacks"]:
        uncertainty.append(f"Font {font['requested']} unavailable or unmatched in export; fallback={font['fallback']}; verify metrics on target viewer.")
    for page in render["pages"]:
        if page["status"] == "FAIL": uncertainty.append(f"Rendered page {page['page']} has unresolved FAIL checks.")
        elif page["status"] == "WARN": uncertainty.append(f"Rendered page {page['page']} has residual WARN checks: {page['issues']}.")
    changes = build.get("change_records", []) + render.get("repair_records", [])
    deck_hash = sha256(output / "deck.pptx")
    hash_mismatch = any(report.get("deck_sha256") != deck_hash for report in (inheritance, reconciliation, consistency, render))
    if hash_mismatch: uncertainty.append("Verification reports do not all match the delivered deck hash; status is partial.")
    failed = (inheritance["status"] == "FAIL" or consistency["status"] == "FAIL" or render["status"] == "FAIL" or
              evidence["evidence_coverage"] < 1 or hash_mismatch)
    status = "partial" if failed else "complete"
    metrics = {
        "inheritance_coverage": inheritance["inheritance_coverage"],
        "evidence_coverage": evidence["evidence_coverage"],
        "numeric_consistency_rate": reconciliation["numeric_consistency_rate"],
        "figure_number_consistency_rate": reconciliation["figure_reference_accuracy"],
        "figure_embedding_rate": reconciliation["figure_embedding_rate"],
        "overflow_repairs": build["overflow_repairs"],
        "render_pass_rate": render["render_pass_rate"],
        "render_iterations": len(render["iterations"]),
        "scripted_step_ratio": 1.0,
        "slide_count": len(build["slide_specs"]),
        "numeric_checks": reconciliation["numeric_total"],
        "numeric_mismatches": reconciliation["numeric_total"] - reconciliation["numeric_matched"],
        "change_record_count": len(changes)
    }
    contract = manifest.get("case", {}).get("output_contract", {})
    result = dict(contract) if isinstance(contract, dict) else {}
    result.update({"case_id": manifest["constraints"]["case_id"], "status": status,
                   "quality_status": "FAIL" if failed else ("WARN" if uncertainty else "PASS"),
                   "artifacts": {"pptx": "deck.pptx", "pdf": "deck.pdf", "previews": "previews/",
                                 "evidence_map": "evidence_map.json", "evidence_map_text": "evidence_map.md",
                                 "report": "REPORT.md", "render_report": "render_report.json",
                                 "inheritance_report": "inheritance_report.json",
                                 "reconciliation_report": "reconciliation_report.json",
                                 "consistency_report": "consistency_report.json", "run_log": "run.log"},
                   "sources": manifest.get("sources", []), "uncertainty": uncertainty,
                   "change_records": changes, "metrics": metrics,
                   "constraints": manifest["constraints"],
                   "runtime": {"python": sys.version.split()[0], "python-pptx": pptx.__version__,
                               "platform": platform.platform()},
                   "fonts": render["fonts"],
                   "reproduction": {"manifest": "manifest.json", "artifact_hashes": "artifact_hashes.json",
                                    "command": "python scripts/run_pipeline.py --input /input --work /app/work --output /app/output"}})
    if isinstance(contract, dict):
        common_fields = {"deck": "deck.pptx", "pptx": "deck.pptx", "presentation": "deck.pptx",
                         "pdf": "deck.pdf", "evidence_map": "evidence_map.json",
                         "render_report": "render_report.json", "previews": "previews/",
                         "report": "REPORT.md", "metrics": metrics}
        for key, value in common_fields.items():
            if key in contract: result[key] = value
    elif contract:
        result["output_contract"] = contract
    # Page cards use current post-repair reports; FIXED is reserved for a logged repair with no remaining FAIL.
    render_by_page = {p["page"]: p for p in render["pages"]}
    consistency_by_page = {p["slide"]: p for p in consistency["slides"]}
    recon_by_page = {p["slide"]: p for p in reconciliation["slides"]}
    repaired_pages = {int(r["target"].split()[1].split(":")[0]) for r in render.get("repair_records", [])
                      if r.get("target", "").startswith("slide ") and r["target"].split()[1].split(":")[0].isdigit()}
    cards = []
    lines = ["# Academic presentation verification report", "",
             f"Case: `{result['case_id']}`  ", f"Status: **{status} / {result['quality_status']}**  ",
             f"Slides: {metrics['slide_count']}  ", f"Audience: {manifest['constraints']['audience']}  ",
             "", "## Metric card", "",
             f"- Inheritance coverage: {metrics['inheritance_coverage']:.1%}",
             f"- Evidence coverage: {metrics['evidence_coverage']:.1%}",
             f"- Numeric consistency: {metrics['numeric_consistency_rate']:.1%} ({reconciliation['numeric_matched']}/{reconciliation['numeric_total']})",
             f"- Figure-number consistency: {metrics['figure_number_consistency_rate']:.1%}",
             f"- Overflow repairs: {metrics['overflow_repairs']}",
             f"- Render pass rate: {metrics['render_pass_rate']:.1%}; iterations: {metrics['render_iterations']}",
             "", "## Page cards", ""]
    for spec in build["slide_specs"]:
        number = spec["slide"]
        current_fail = (render_by_page.get(number, {}).get("status") == "FAIL" or
                        consistency_by_page.get(number, {}).get("status") == "FAIL" or
                        inheritance["proofs"][number - 1]["status"] == "FAIL")
        current_warn = (render_by_page.get(number, {}).get("status") == "WARN" or
                        recon_by_page.get(number, {}).get("status") == "WARN" or
                        evidence["slides"][number - 1]["evidence_status"] == "WARN")
        page_status = "FAIL" if current_fail else "FIXED" if number in repaired_pages else "WARN" if current_warn else "PASS"
        ev = evidence["slides"][number - 1]
        anchors = "; ".join(f"{a.get('source')} p.{a['page']} / {a.get('section')}" for a in ev["anchors"]) or "structural slide"
        cards.append({"slide": number, "layout": spec["layout_name"], "claim": spec["claim"],
                      "evidence_anchors": ev["anchors"], "status": page_status})
        lines += [f"### {number:02d} · {spec['title']} · {page_status}", "",
                  f"- Layout: `{spec['layout_name']}` (`{spec.get('layout_part')}`)",
                  f"- Claim: {spec['claim']}",
                  f"- Evidence: {anchors}",
                  f"- Figures: {', '.join(f['label'] for f in ev['figures']) or '—'}",
                  f"- Preview: `previews/page-{number:02d}.png`; speaker time: {spec.get('time_seconds')} s", ""]
    lines += ["## Uncertainty and limitations", ""]
    lines += [f"- {item}" for item in uncertainty] or ["- No unresolved WARN/FAIL item was detected by the implemented checks."]
    lines += ["", "## Verification boundary", "",
              "Numeric reconciliation compares normalized tokens; figure extraction uses caption geometry and a legibility proxy. These checks do not replace scientific peer review or visual semantic validation.", ""]
    (output / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    write_json(output / "page_cards.json", {"pages": cards})
    result["page_cards"] = "page_cards.json"
    # Manifest is copied for independent replay; artifact hashes exclude result.json to avoid self-reference.
    write_json(output / "manifest.json", manifest)
    artifacts = []
    for path in sorted(output.rglob("*")):
        if path.is_file() and path.name not in ("result.json", "artifact_hashes.json"):
            artifacts.append(file_record(path, output))
    write_json(output / "artifact_hashes.json", {"algorithm": "sha256", "files": artifacts})
    write_json(output / "result.json", result)
    update_manifest(work / "manifest.json", "deliver", {"result": str(output / "result.json"), "status": status})
    logger.info("delivered status=%s metrics=%s", status, metrics)
    return 0 if not failed else 10


if __name__ == "__main__":
    raise SystemExit(main())
