"""Stage 7: assemble honest partial/complete output and merge the original contract.

Inputs: all available work artifacts and /input/case.json; missing stages are tolerated.
Outputs: result.json, figures/data snapshots, evidence files, final_gate.json, run.log.
Dependencies: Python standard library and final_gate.run_gate.
Degradation: tolerates missing stages, preserves available binaries and emits failed/partial limits before gate completion.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from common import (INPUT, OUTPUT, WORK, RunLogger, case_identifier, checkpoint, command_string,
                    copy_incremental, ensure_dirs, read_json, slug, utc_now, write_json, write_result)
from final_gate import run_gate

from common import resume_skip

STAGE = "7_output"


def artifact(path: Path, kind: str, fmt: str) -> dict[str, str]:
    return {"path": path.relative_to(OUTPUT).as_posix(), "type": kind, "format": fmt}


def contract_default(name: str, declaration: Any, paths: dict[str, str]) -> Any:
    lowered = name.casefold()
    if "case" in lowered and "id" in lowered:
        return paths["case_id"]
    if "editable" in lowered or ("svg" in lowered and "sources" not in lowered):
        if lowered.endswith("s") or "files" in lowered:
            return paths.get("svgs", [])
        return paths.get("svg")
    if "preview" in lowered or "png" in lowered:
        if lowered.endswith("s") or "files" in lowered:
            return paths.get("pngs", [])
        return paths.get("png")
    if lowered in {"exports", "export_files"}:
        return paths.get("exports", [])
    if lowered.endswith("pdfs") or "pdf_files" in lowered:
        return paths.get("pdfs", [])
    if lowered.endswith("pdf") or "pdf_path" in lowered:
        return paths.get("pdf")
    if "provenance" in lowered:
        return "evidence/provenance.json"
    if "figure_spec" in lowered or lowered in {"ir", "intermediate_representation"}:
        return "evidence/figure_spec.json"
    if "extraction" in lowered:
        return "evidence/extraction.json"
    if "run_log" in lowered:
        return "evidence/run.log"
    if "change_log" in lowered:
        return "evidence/change_log.md"
    if "figure_manifest" in lowered:
        return "evidence/figure_manifest.md"
    if "geometry" in lowered:
        return "evidence/geometry_metrics.json"
    if "tiff" in lowered:
        return paths.get("tiffs", []) if lowered.endswith("s") else paths.get("tiff")
    if "eps" in lowered:
        return paths.get("epss", []) if lowered.endswith("s") else paths.get("eps")
    if "snapshot" in lowered:
        return paths.get("data_snapshots", []) if lowered.endswith("s") else paths.get("data_snapshot")
    if "verification" in lowered:
        return "evidence/verification_report.json"
    if "mapping" in lowered:
        return "evidence/mapping.json"
    if "export" in lowered and "report" in lowered:
        return "evidence/export_report.json"
    if isinstance(declaration, dict):
        if "default" in declaration:
            return declaration["default"]
        if "value" in declaration:
            return declaration["value"]
        return None
    if isinstance(declaration, str) and declaration.casefold() in {"string", "str", "path", "array", "list", "object", "dict", "boolean", "bool", "number", "integer"}:
        return None
    if isinstance(declaration, (str, int, float, bool)) or declaration is None:
        return declaration
    return None


def merge_contract(contract: Any, result: dict[str, Any], paths: dict[str, str]) -> dict[str, Any]:
    merged = dict(result)
    declarations = contract if isinstance(contract, dict) else {
        str(item.get("name")): item for item in contract if isinstance(item, dict) and item.get("name")
    } if isinstance(contract, list) else {}
    if isinstance(contract, list):
        declarations.update({str(item): None for item in contract if not isinstance(item, dict)})
    for name, declaration in declarations.items():
        if name not in merged:
            merged[name] = contract_default(name, declaration, paths)
    return merged


def main() -> int:
    ensure_dirs()
    started = time.monotonic()
    logger = RunLogger(STAGE)
    if resume_skip(STAGE, logger):
        return 0
    logger.record("stage_start", command=command_string())
    case_path = INPUT / "case.json"
    case = read_json(case_path) if case_path.is_file() else {"case_id": "unknown_case", "output_contract": {}}
    case_id = case_identifier(case)
    artifacts = []
    svg_paths = sorted((OUTPUT / "figures").glob("*.editable.svg"))
    for path in svg_paths:
        artifacts.append(artifact(path, "editable_source", "svg"))
    for extension, kind, fmt in (("pdf", "export", "pdf"), ("png", "preview", "png"),
                                 ("tiff", "export", "tiff"), ("eps", "export", "eps")):
        for path in sorted((OUTPUT / "figures").glob(f"*.{extension}")):
            artifacts.append(artifact(path, kind, fmt))
    # Evidence is copied independently of final JSON validity.
    evidence_names = ["mapping.json", "export_report.json", "change_log.md", "entities.json",
                      "relations.json", "verification.json", "verification_report.json", "geometry_metrics.json",
                      "redraw_selfcheck.json", "figure_spec.json", "provenance.json", "figure_manifest.md",
                      "extraction.json", "input_summary.json", "run.log"]
    for name in evidence_names:
        source = WORK / name
        if source.is_file():
            destination = OUTPUT / "evidence" / name
            copy_incremental(source, destination)
            artifacts.append(artifact(destination, "evidence", destination.suffix.lstrip(".")))
    spec_path = WORK / "figure_spec.json"
    if spec_path.is_file():
        spec = read_json(spec_path)
        for figure in spec["figures"]:
            if figure["kind"] == "chart" and figure["mode"] != "edit":
                snapshot = WORK / figure["chart"]["snapshot"]
                if snapshot.is_file():
                    destination = OUTPUT / "figures" / snapshot.name
                    copy_incremental(snapshot, destination)
                    artifacts.append(artifact(destination, "evidence", "csv"))
                provenance = WORK / f"{slug(figure['id'])}_chart_provenance.json"
                if provenance.is_file():
                    destination = OUTPUT / "evidence" / f"{slug(case_id)}_{slug(figure['id'])}_chart_provenance.json"
                    copy_incremental(provenance, destination)
                    artifacts.append(artifact(destination, "evidence", "json"))
    mapping_path = OUTPUT / "evidence" / "mapping.json"
    mappings = read_json(mapping_path).get("mappings", []) if mapping_path.is_file() else []
    sources = [{"element_id": item["element_id"], "source": item["source"]} for item in mappings]
    uncertainties_path = WORK / "uncertainties.json"
    uncertainties = read_json(uncertainties_path) if uncertainties_path.is_file() else []
    verification_path = WORK / "verification.json"
    verification = read_json(verification_path) if verification_path.is_file() else {}
    export_path = OUTPUT / "evidence" / "export_report.json"
    export = read_json(export_path) if export_path.is_file() else {"pass": False, "exports": []}
    limits = []
    if not svg_paths:
        limits.append("No editable SVG was produced; run stages 1-4 after resolving the reported input or extraction failure.")
    if not export.get("pass"):
        limits.append("One or more exports did not pass the compliance gate; inspect evidence/export_report.json for renderer, font, DPI, or geometry issues.")
    for item in uncertainties:
        if item.get("severity") == "high":
            limits.append(f"{item['element']}: {item['reason']}; provide a verifiable source or resolve the conflict, then rerun stages 1-7.")
    for item in verification.get("issues", []):
        limits.append(f"Mechanical verification issue: {item}; rerun layout/render/verify after resolving the listed cause.")
    for figure_id, issues in verification.get("layout_issues", {}).items():
        for issue in issues:
            limits.append(f"{figure_id}: {issue}; revise FigureSpec/layout constraints and rerun stages 3-7.")
    core_checks = {"export_pass": bool(export.get("pass")),
                   "mechanical_pass": not bool(verification.get("issues")),
                   "legend_consistent": bool(verification.get("legend_consistent", False)),
                   "redraw_pass": bool(verification.get("redraw_pass", False)),
                   "traceability_complete": bool(verification.get("traceability_complete", False))}
    status = "failed" if not svg_paths else ("success" if all(core_checks.values()) and not limits else "partial")
    paths = {"case_id": case_id,
             "svg": svg_paths[0].relative_to(OUTPUT).as_posix() if svg_paths else None,
             "svgs": [path.relative_to(OUTPUT).as_posix() for path in svg_paths],
             "pdf": next((item["path"] for item in artifacts if item["format"] == "pdf"), None),
             "pdfs": [item["path"] for item in artifacts if item["format"] == "pdf"],
             "png": next((item["path"] for item in artifacts if item["format"] == "png"), None),
             "pngs": [item["path"] for item in artifacts if item["format"] == "png"],
             "exports": [item["path"] for item in artifacts if item["type"] in {"export", "preview"}]}
    paths.update({
        "tiff": next((item["path"] for item in artifacts if item["format"] == "tiff"), None),
        "tiffs": [item["path"] for item in artifacts if item["format"] == "tiff"],
        "eps": next((item["path"] for item in artifacts if item["format"] == "eps"), None),
        "epss": [item["path"] for item in artifacts if item["format"] == "eps"],
        "data_snapshot": next((item["path"] for item in artifacts if item["format"] == "csv"), None),
        "data_snapshots": [item["path"] for item in artifacts if item["format"] == "csv"]})
    result = {"case_id": case_id, "status": status, "artifacts": artifacts, "sources": sources,
              "uncertainties": uncertainties, "limits": sorted(set(limits)), "checks": core_checks,
              "notes": "Generated from actual runtime materials by deterministic layout/render/export scripts. Scientific source quotes and unresolved limitations are retained."}
    result = merge_contract(case.get("output_contract", {}), result, paths)
    write_result(OUTPUT / "result.json", result)
    gate = run_gate()
    result["checks"].update(gate["checks"])
    if not gate["pass"]:
        result["status"] = "failed" if not svg_paths else "partial"
        for issue in gate["issues"]:
            if issue not in result["limits"]:
                result["limits"].append(issue)
    write_result(OUTPUT / "result.json", result)
    write_json(OUTPUT / "evidence" / "final_gate.json", gate)
    checkpoint(STAGE, "success", [OUTPUT / "result.json"], started,
               {"status": result["status"], "gate_pass": gate["pass"], "artifacts": len(artifacts)})
    logger.record("stage_success", details={"status": result["status"], "gate_pass": gate["pass"]})
    copy_incremental(WORK / "run.log", OUTPUT / "evidence" / "run.log")
    return 0 if result["status"] == "success" else 2


if __name__ == "__main__":
    raise SystemExit(main())
