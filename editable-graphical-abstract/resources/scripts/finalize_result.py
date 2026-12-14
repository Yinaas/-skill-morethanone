#!/usr/bin/env python3
"""Finalize the full figure.* contract without discarding original result fields."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
sys.dont_write_bytecode = True

from common import canonical_json, flatten_sources, initialize_contract_result, load_json, merge_missing, output_contract_fields, save_json, sha256_file

REQUIRED_OUTPUTS = ("figure.svg", "figure.pdf", "figure.png", "preview.png", "inputs_manifest.json", "layout_plan.json", "sources.json", "export_report.json", "changelog.json", "validation.json", "figure.ir.json", "result.json")


def finalize(case_path: Path, outdir: Path, ir_path: Path | None = None, validation_path: Path | None = None, export_path: Path | None = None, values_path: Path | None = None, change_paths: list[Path] | None = None, edited_svg: Path | None = None) -> dict:
    case = load_json(case_path)
    result_path = outdir / "result.json"
    existing = load_json(result_path) if result_path.exists() else {}
    result = merge_missing(existing, initialize_contract_result(case))
    result["case_id"] = str(case.get("case_id", case.get("id", result.get("case_id", "unknown"))))
    result["output_contract"] = case.get("output_contract", {})
    contract_fields = output_contract_fields(case.get("output_contract", {}))
    specs = case.get("output_contract", {})
    if isinstance(specs, dict):
        specs = specs.get("fields", specs.get("properties", specs))
    for field in contract_fields:
        if field not in result:
            result[field] = ""
    if values_path:
        values = load_json(values_path)
        if not isinstance(values, dict):
            raise ValueError("contract-values must be a JSON object")
        unknown = sorted(set(values) - set(contract_fields))
        if unknown:
            raise ValueError(f"Values contain fields absent from original output_contract: {unknown}")
        result.update(values)
    ir = load_json(ir_path) if ir_path and ir_path.exists() else None
    validation = load_json(validation_path) if validation_path and validation_path.exists() else {}
    export = load_json(export_path) if export_path and export_path.exists() else {}
    svg = edited_svg if edited_svg and edited_svg.exists() else outdir / "figure.svg"
    candidates = {
        "editable_svg": svg, "original_svg": outdir / "figure.svg", "pdf": outdir / "figure.pdf",
        "png_300dpi": outdir / "figure.png", "pdf_readback_preview": outdir / "preview.png",
        "ir": ir_path, "inputs_manifest": outdir / "inputs_manifest.json", "layout_plan": outdir / "layout_plan.json",
        "element_sources": outdir / "sources.json", "changelog": outdir / "changelog.json",
        "validation_report": validation_path, "export_report": export_path,
    }
    result["primary_results"] = {name: str(path) for name, path in candidates.items() if path and path.exists()}
    result["primary_artifact"] = str(outdir / "figure.pdf") if (outdir / "figure.pdf").exists() else str(svg) if svg.exists() else None
    result["sources"] = flatten_sources(ir) if ir else result.get("sources", [])
    if ir:
        source_path = outdir / "sources.json"
        if not source_path.exists():
            save_json(source_path, {"schema_version": "2.0.0", "case_id": result["case_id"], "status": "unverified", "sources": result["sources"]})
    uncertainty = list(ir.get("uncertainty", [])) if ir else list(result.get("uncertainty", []))
    if not ir:
        uncertainty.append({"id": "runtime-no-ir", "kind": "missing_material", "message": "No validated sourced IR was available; no scientific content was substituted", "source_refs": [], "blocks_export": True})
    if validation.get("status") != "pass":
        uncertainty.append({"id": "runtime-validation", "kind": "other", "message": f"Validation status={validation.get('status', 'missing')}; see validation report", "source_refs": [], "blocks_export": True})
    if export.get("status") != "pass":
        uncertainty.append({"id": "runtime-export", "kind": "other", "message": f"Export status={export.get('status', 'missing')}; inspect export_report for backend or freshness checks", "source_refs": [], "blocks_export": True})
    unique_uncertainty = {}
    for item in uncertainty:
        key = (item.get("id"), item.get("kind"), item.get("message"))
        unique_uncertainty[key] = item
    result["uncertainty"] = list(unique_uncertainty.values())
    uncertainty = result["uncertainty"]
    records = list(result.get("change_records", []))
    for path in change_paths or []:
        if path.exists():
            change = load_json(path)
            records.extend(change if isinstance(change, list) else [change])
    if not records:
        records.append({"change_id": "generated-from-ir", "action": "Deterministic rendering from sourced IR; no visual inspection claimed", "source": str(ir_path) if ir_path else None})
    unique_records = {}
    for record in records:
        unique_records[canonical_json(record)] = record
    records = list(unique_records.values())
    result["change_records"] = records
    for change in records:
        for operation in change.get("operations_applied", []) if isinstance(change, dict) else []:
            ref = operation.get("source_ref")
            if ref and operation.get("target_id"):
                entry = {"element_type": "edit_operation", "element_id": operation["target_id"], **ref}
                if entry not in result["sources"]:
                    result["sources"].append(entry)
    save_json(outdir / "changelog.json", {"schema_version": "2.0.0", "case_id": result["case_id"], "records": records})
    sources_path = outdir / "sources.json"
    if sources_path.exists():
        source_document = load_json(sources_path)
        source_document["sources"] = result["sources"]
        save_json(sources_path, source_document)
    result["validation"] = validation
    result["export_checks"] = export
    manifest = {}
    for name, path in candidates.items():
        if path and path.exists() and path.is_file():
            manifest[name] = {"path": str(path), "bytes": path.stat().st_size, "sha256": sha256_file(path)}
    result["reproducibility_manifest"] = manifest
    result["contract_check"] = {"original_fields": contract_fields, "all_original_fields_present": all(field in result for field in contract_fields)}
    missing_outputs = [name for name in REQUIRED_OUTPUTS if name != "result.json" and not (outdir / name).is_file()]
    result["required_output_check"] = {"required": list(REQUIRED_OUTPUTS), "missing_before_result_write": missing_outputs, "complete": not missing_outputs}
    result["last_completed_stage"] = "finalized"
    blocking = [item for item in uncertainty if item.get("blocks_export")]
    if svg.exists() and validation.get("status") == "pass" and validation.get("mode") in {"full", "edited"} and export.get("status") == "pass" and not blocking and result["contract_check"]["all_original_fields_present"] and not missing_outputs:
        result["status"] = "success"
        result["reason"] = "Source-preflighted fixed four-panel figure, fresh exports, real PDF readback and coded checks completed"
    elif svg.exists():
        result["status"] = "partial"
        result["reason"] = "Editable SVG is retained, but validation, export, required outputs, or blocking uncertainty remains"
    else:
        result["status"] = "failed"
        result["reason"] = "No editable figure was produced; inspect source preflight/render validation and uncertainty"
    save_json(result_path, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--outdir", default="/app/output")
    parser.add_argument("--ir")
    parser.add_argument("--validation")
    parser.add_argument("--export-report")
    parser.add_argument("--contract-values")
    parser.add_argument("--change", action="append", default=[])
    args = parser.parse_args()
    result = finalize(Path(args.case), Path(args.outdir), Path(args.ir) if args.ir else None, Path(args.validation) if args.validation else None, Path(args.export_report) if args.export_report else None, Path(args.contract_values) if args.contract_values else None, [Path(path) for path in args.change])
    print(f"{result['status']}: {args.outdir}/result.json")
    return 0 if result["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
