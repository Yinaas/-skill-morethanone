"""Assemble the evidence package and finalize the exact output contract.

Inputs: final spec, mapping, extraction, export and verification reports, run.log.
Outputs: figure_manifest.md, copied evidence files, result.json and final_gate.json.
Dependencies: deterministic stage7 finalizer; no model calls.
Degradation: failed checks become limits; SVG/previews remain available before JSON completion.
"""
from __future__ import annotations

import importlib.metadata
import time

from common import (OUTPUT, SKILL_ROOT, WORK, RunLogger, atomic_write_text, copy_incremental,
                    finish, read_json, sha256_file, utc_now, write_json)
import stage7_finalize


def manifest_text(spec: dict, mapping: dict, verification: dict) -> str:
    route = read_json(WORK / "route.json")
    lines = ["# Figure manifest", "", f"Case `{spec['case_id']}` used route {route['route']}: {route['reason']}.", ""]
    for figure in spec["figures"]:
        title = (figure.get("title") or {}).get("text", figure["id"])
        entries = [item for item in mapping["mappings"] if item["figure_id"] == figure["id"]]
        sources = sorted({item["source"]["file"] for item in entries if item["source"].get("file")})
        locator = sorted({str(item["source"].get("cell") or item["source"].get("page") or "source quote") for item in entries})
        lines.extend([f"## {figure['id']}", "",
                      f"Figure `{title}` contains {len(entries)} source-mapped elements. It was generated from {', '.join(sources) if sources else 'the declared source edits'}; locators include {', '.join(locator[:24])}. "
                      f"The route used {layout_engine(spec)}. All labels, glyphs, legend entries and geometry were derived from `figure_spec.json`; no model-supplied coordinates were used.", ""])
        if spec.get("uncertainties"):
            lines.extend(["Unresolved or uncertain source interpretations:", ""])
            lines.extend(f"- {item}" for item in spec["uncertainties"])
            lines.append("")
    lines.extend([f"Mechanical verification: {'PASS' if verification['pass'] else 'FAIL'}; {len(verification['attempts'])} round(s); zero model calls.", "",
                  "Manual confirmation is required for unresolved quotes, inferred semantic corrections, and any partial export.", ""])
    return "\n".join(lines)


def layout_engine(spec: dict) -> str:
    layout = read_json(WORK / "layout.json")
    return ", ".join(sorted({item.get("engine", "deterministic layout") for item in layout["figures"]}))


def build_provenance(spec: dict, mapping: dict, verification: dict) -> dict:
    materials = read_json(WORK / "materials.json")
    packages = {}
    for name in ("matplotlib", "Pillow", "pypdf", "openpyxl", "CairoSVG"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    scripts = {path.name: sha256_file(path) for path in sorted((SKILL_ROOT / "scripts").glob("*.py"))}
    work_evidence = {}
    for name in ("figure_spec.json", "extraction.json", "mapping.json", "export_report.json",
                 "verification_report.json", "geometry_metrics.json", "env_summary.json"):
        path = WORK / name
        if path.is_file():
            work_evidence[name] = {"sha256": sha256_file(path), "bytes": path.stat().st_size}
    figures = []
    for path in sorted((OUTPUT / "figures").glob("*")):
        if path.is_file():
            figures.append({"path": path.relative_to(OUTPUT).as_posix(), "sha256": sha256_file(path), "bytes": path.stat().st_size})
    return {"schema_version": "provenance/1.0", "case_id": spec["case_id"],
            "skill_version": spec.get("metadata", {}).get("skill_version", "unknown"),
            "generated_at": utc_now(), "input_files": materials["files"],
            "scripts": scripts, "dependencies": packages,
            "environment": read_json(WORK / "env_summary.json"), "intermediate_and_checks": work_evidence,
            "figure_artifacts": figures, "export_parameters": {key: spec.get(key) for key in
                    ("preset", "width_mm", "height_mm", "dpi", "export_formats", "color_space", "font_requested", "font_family")},
            "content_classes": {"direct_or_summarized": [item["element_id"] for item in mapping["mappings"]],
                                "layout_adjustments": spec.get("repair_history", []),
                                "unresolved": read_json(WORK / "uncertainties.json")},
            "verification_pass": verification["pass"]}


def main() -> int:
    started = time.monotonic()
    logger = RunLogger("finalize")
    if not (WORK / "figure_spec.json").is_file() or not (WORK / "mapping.json").is_file() or not (WORK / "verification_report.json").is_file():
        logger.record("finalize_after_early_failure", decision="invoke tolerant stage7 without fabricating missing reports")
        return stage7_finalize.main()
    spec = read_json(WORK / "figure_spec.json")
    mapping = read_json(WORK / "mapping.json")
    verification = read_json(WORK / "verification_report.json")
    atomic_write_text(WORK / "figure_manifest.md", manifest_text(spec, mapping, verification))
    write_json(WORK / "provenance.json", build_provenance(spec, mapping, verification))
    redraw = read_json(WORK / "verification.json")
    redraw.setdefault("issues", [])
    known = {(item.get("code"), str(item)) for item in redraw["issues"]}
    for item in verification["issues"]:
        key = (item.get("code"), str(item))
        if key not in known:
            redraw["issues"].append(item)
    redraw["pass"] = not redraw["issues"]
    write_json(WORK / "verification.json", redraw)
    result = stage7_finalize.main()
    finish("finalize", logger, started, [OUTPUT / "result.json"], {"exit": result})
    return result


if __name__ == "__main__":
    raise SystemExit(main())
