#!/usr/bin/env python3
"""Finalize an honest result while preserving every original output_contract field."""
from __future__ import annotations

import argparse
from pathlib import Path

from common import flatten_sources, initialize_contract_result, load_json, merge_missing, output_contract_fields, save_json, sha256_file


def finalize(case_path: Path, outdir: Path, ir_path: Path | None = None, validation_path: Path | None = None, export_path: Path | None = None, values_path: Path | None = None, change_paths: list[Path] | None = None) -> dict:
    case = load_json(case_path)
    result_path = outdir / "result.json"
    existing = load_json(result_path) if result_path.exists() else {}
    defaults = initialize_contract_result(case)
    result = merge_missing(existing, defaults)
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
    svg = outdir / "diagram.svg"
    candidates = {"editable_svg": svg, "pdf": outdir / "diagram.pdf", "png_300dpi": outdir / "diagram.png", "pdf_readback_preview": outdir / "preview.png", "ir": ir_path, "validation_report": validation_path, "export_report": export_path}
    result["primary_results"] = {name: str(path) for name, path in candidates.items() if path and path.exists()}
    result["sources"] = flatten_sources(ir) if ir else result.get("sources", [])
    uncertainty = list(ir.get("uncertainty", [])) if ir else list(result.get("uncertainty", []))
    if not ir:
        uncertainty.append({"id": "runtime-no-ir", "kind": "missing_material", "message": "No validated sourced IR was available; figure relations were not inferred", "source_refs": [], "blocks_export": True})
    if validation and validation.get("status") != "pass":
        uncertainty.append({"id": "runtime-validation", "kind": "other", "message": f"Validation status={validation.get('status', 'missing')}; see validation report", "source_refs": [], "blocks_export": True})
    if export and export.get("status") != "pass":
        uncertainty.append({"id": "runtime-export", "kind": "other", "message": f"Export status={export.get('status', 'missing')}; inspect export_checks for the failed backend or font check", "source_refs": [], "blocks_export": True})
    result["uncertainty"] = uncertainty
    records = list(result.get("change_records", []))
    for path in change_paths or []:
        if path.exists():
            change = load_json(path)
            records.extend(change if isinstance(change, list) else [change])
    if not records:
        records.append({"change_id": "generated-from-ir", "action": "Deterministic rendering from sourced IR; no manual confirmation claimed", "source": str(ir_path) if ir_path else None})
    result["change_records"] = records
    result["validation"] = validation
    result["export_checks"] = export
    manifest = {}
    for name, path in candidates.items():
        if path and path.exists() and path.is_file():
            manifest[name] = {"path": str(path), "bytes": path.stat().st_size, "sha256": sha256_file(path)}
    result["reproducibility_manifest"] = manifest
    result["contract_check"] = {"original_fields": contract_fields, "all_original_fields_present": all(field in result for field in contract_fields)}
    result["last_completed_stage"] = "finalized"
    blocking = [item for item in uncertainty if item.get("blocks_export")]
    if svg.exists() and validation.get("status") == "pass" and export.get("status") == "pass" and not blocking and result["contract_check"]["all_original_fields_present"]:
        result["status"] = "success"
        result["reason"] = "Sourced editable figure, exports, readback preview and coded checks completed"
    elif svg.exists() or ir:
        result["status"] = "partial"
        result["reason"] = "Editable or structured work exists, but validation, export, or blocking uncertainty remains; inspect uncertainty and reports"
    else:
        result["status"] = "failed"
        result["reason"] = "No sourced IR or editable figure was produced; no scientific content was substituted"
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
