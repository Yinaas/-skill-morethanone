#!/usr/bin/env python3
"""Write an honest result.json preserving every original output_contract field."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

from common import SCHEMA_VERSION, atomic_write_json, load_json, sha256_file


def declared_fields(contract: Any) -> List[str]:
    if isinstance(contract, list):
        fields = []
        for item in contract:
            if isinstance(item, str):
                fields.append(item)
            elif isinstance(item, dict) and item.get("name"):
                fields.append(str(item["name"]))
        return list(dict.fromkeys(fields))
    if not isinstance(contract, dict):
        return []
    if isinstance(contract.get("fields"), list):
        return declared_fields(contract["fields"])
    if isinstance(contract.get("properties"), dict):
        return list(contract["properties"].keys())
    metadata = {"description", "version", "title", "required", "type", "$schema"}
    return [key for key in contract if key not in metadata]


def artifact_record(path: Path) -> Dict[str, Any]:
    return {"path": path.name, "bytes": path.stat().st_size, "sha256": sha256_file(path)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--data", default="/app/work/data.json")
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--basename", default="figure")
    parser.add_argument("--status", choices=["auto", "ok", "partial", "failed"], default="auto")
    parser.add_argument("--reason", default="")
    parser.add_argument("--contract-values", help="Optional JSON object containing truthful case-specific output_contract field values")
    args = parser.parse_args()
    case = load_json(args.case) if Path(args.case).exists() else {}
    data = load_json(args.data) if Path(args.data).exists() else {}
    output, work = Path(args.output), Path(args.work)
    output.mkdir(parents=True, exist_ok=True)
    for name in ("validation_report.json", "export_report.json"):
        source = work / name
        if source.exists():
            shutil.copy2(source, output / name)
    validation = load_json(output / "validation_report.json") if (output / "validation_report.json").exists() else None
    export = load_json(output / "export_report.json") if (output / "export_report.json").exists() else None
    changes = load_json(output / "change_records.json") if (output / "change_records.json").exists() else []
    spec = load_json(output / "figure_spec.json") if (output / "figure_spec.json").exists() else {}
    contract = case.get("output_contract", data.get("output_contract", {}))
    fields = declared_fields(contract)
    svg, pdf, png = (output / f"{args.basename}.{extension}" for extension in ("svg", "pdf", "png"))
    editable = [artifact_record(path) for path in (svg, output / "figure_spec.json", output / "diagram_spec.json", output / "edit_operations.json") if path.exists()]
    previews = [artifact_record(path) for path in (pdf, png) if path.exists()]
    all_artifacts = [artifact_record(path) for path in sorted(output.iterdir()) if path.is_file() and path.name != "result.json"]
    limitations = list(data.get("uncertainty", []))
    reasons: List[str] = []
    if not svg.exists():
        reasons.append("editable SVG has not been produced")
    if not pdf.exists() or not png.exists():
        reasons.append("one or both real PDF/PNG previews are missing")
    if validation is None:
        reasons.append("six-checkpoint validation has not completed")
    elif validation.get("status") != "pass":
        reasons.append("one or more validation checkpoints failed")
    if export is None:
        reasons.append("export audit has not completed")
    elif export.get("status") != "ok":
        reasons.append("export audit failed")
    if args.reason:
        reasons.append(args.reason)
    status = "ok" if not reasons else ("failed" if not svg.exists() and not previews else "partial")
    if args.status == "failed":
        status = "failed"
    elif args.status == "partial" and status == "ok":
        status = "partial"
    elif args.status == "ok" and reasons:
        status = "partial"
        reasons.append("requested ok was downgraded because delivery checks are incomplete")
    result: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION, "case_id": case.get("case_id", case.get("id", data.get("case_id"))),
        "status": status, "status_reason": "; ".join(reasons) if reasons else "All automated delivery and validation checks passed",
        "main_result": {"editable_svg": svg.name if svg.exists() else None, "pdf_preview": pdf.name if pdf.exists() else None,
                        "png_preview": png.name if png.exists() else None,
                        "caption": spec.get("figure", {}).get("caption")},
        "sources": data.get("source_files", []), "uncertainty": list(dict.fromkeys(limitations + reasons)),
        "change_records": changes, "editable_sources": editable, "exports": previews,
        "previews": previews, "artifacts": all_artifacts,
        "source_mapping": artifact_record(output / "mapping.json") if (output / "mapping.json").exists() else None,
        "validation": validation, "export_check": export,
        "limitations": limitations, "output_contract": contract,
    }
    contract_values = load_json(args.contract_values) if args.contract_values else {}
    if not isinstance(contract_values, dict):
        raise ValueError("--contract-values must contain a JSON object")
    aliases = {
        "figure": result["main_result"], "main_figure": result["main_result"], "result": result["main_result"],
        "svg": svg.name if svg.exists() else None, "figure_svg": svg.name if svg.exists() else None,
        "pdf": pdf.name if pdf.exists() else None, "figure_pdf": pdf.name if pdf.exists() else None,
        "png": png.name if png.exists() else None, "figure_png": png.name if png.exists() else None,
        "editable_source": editable, "editable_file": editable, "source_files": editable,
        "mapping": result["source_mapping"], "data_mapping": result["source_mapping"],
        "validation_report": validation, "export_report": export, "changes": changes,
        "caption": result["main_result"]["caption"], "source": result["sources"],
    }
    for field in fields:
        if field in contract_values:
            result[field] = contract_values[field]
            continue
        if field in result:
            continue
        if field in aliases:
            result[field] = aliases[field]
        else:
            result[field] = None
            message = f"Output-contract field {field!r} has no automatically inferable payload; retained as null pending case-specific completion"
            result["uncertainty"].append(message)
            result["limitations"].append(message)
            if status == "ok":
                status = "partial"
                reasons.append(message)
    for field in fields:
        if result.get(field) is None:
            message = f"Declared output-contract field {field!r} is null; the case-specific payload is incomplete"
            result["uncertainty"].append(message)
            result["limitations"].append(message)
            if status == "ok":
                status = "partial"
            reasons.append(message)
    result["status"] = status
    result["status_reason"] = "; ".join(dict.fromkeys(reasons)) if reasons else "All automated delivery and validation checks passed"
    result["uncertainty"] = list(dict.fromkeys(result["uncertainty"]))
    if result["case_id"] is None:
        result["status"] = "failed"
        result["uncertainty"].append("case_id is absent from case.json")
    atomic_write_json(output / "result.json", result)
    print(json.dumps({"result": str(output / "result.json"), "status": result["status"],
                      "contract_fields": fields, "reason": result["status_reason"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
