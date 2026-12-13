#!/usr/bin/env python3
"""Incremental pipeline: real extraction -> sourced IR -> SVG -> exports -> checks."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys

from common import initialize_contract_result, load_json, run_command, save_json
from finalize_result import finalize

HERE = Path(__file__).resolve().parent


def execute(arguments: list[str]) -> dict:
    return run_command([sys.executable, *arguments], timeout=300)


def record(outdir: Path, status: str, reason: str, stage: str, execution: dict | None = None) -> None:
    path = outdir / "result.json"
    result = load_json(path)
    result.update(status=status, reason=reason, last_completed_stage=stage)
    change = {"change_id": f"stage-{stage}", "action": reason}
    if execution is not None:
        change["process_returncode"] = execution["returncode"]
        if execution["returncode"] != 0:
            change["stderr"] = execution["stderr"]
    result.setdefault("change_records", []).append(change)
    save_json(path, result)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default="/input")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--ir", help="Model-authored, source-bound IR; omit with --extract-only")
    parser.add_argument("--extract-only", action="store_true")
    parser.add_argument("--contract-values")
    parser.add_argument("--change", action="append", default=[])
    args = parser.parse_args()
    input_dir, work, outdir = Path(args.input).resolve(), Path(args.work).resolve(), Path(args.output).resolve()
    work.mkdir(parents=True, exist_ok=True)
    outdir.mkdir(parents=True, exist_ok=True)
    case_path = Path(args.case)
    if not case_path.exists():
        save_json(outdir / "result.json", {"case_id": "unknown", "status": "failed", "reason": f"Missing case file: {case_path}", "sources": [], "uncertainty": [{"id": "missing-case", "kind": "missing_material", "message": str(case_path), "blocks_export": True}], "change_records": []})
        return 2
    case = load_json(case_path)
    save_json(outdir / "result.json", initialize_contract_result(case))
    record(outdir, "failed", "Pipeline initialized; extraction has not completed", "initialized")
    extraction = execute([str(HERE / "extract_materials.py"), "--input", str(input_dir), "--work", str(work)])
    manifest_path = work / "material_manifest.json"
    if manifest_path.exists():
        shutil.copyfile(manifest_path, outdir / "material_manifest.json")
    if extraction["returncode"] != 0:
        record(outdir, "failed", "Material extraction failed; no relations were inferred from filenames", "extraction", extraction)
        result = load_json(outdir / "result.json")
        result["uncertainty"].append({"id": "material-extraction", "kind": "missing_material", "message": extraction["stderr"] or "No readable input materials", "source_refs": [], "blocks_export": True})
        save_json(outdir / "result.json", result)
        return 1
    record(outdir, "partial", "Actual materials inventoried and read; awaiting sourced IR", "extraction", extraction)
    if args.extract_only:
        return 0
    ir_argument = args.ir or str(work / "ir.json")
    if not Path(ir_argument).exists():
        record(outdir, "partial", "Extraction complete; no IR supplied, so no unsupported figure was generated", "awaiting-ir")
        return 1
    ir_path = outdir / "diagram.ir.json"
    shutil.copyfile(ir_argument, ir_path)
    try:
        ir = load_json(ir_path)
        expected_case = str(case.get("case_id", case.get("id", "unknown")))
        if ir.get("case_id") != expected_case:
            raise ValueError(f"IR case_id {ir.get('case_id')!r} does not match input case {expected_case!r}")
        record(outdir, "partial", "Sourced IR saved; rendering has not completed", "ir")
        svg = outdir / "diagram.svg"
        rendering = execute([str(HERE / "render_svg.py"), "--ir", str(ir_path), "--output", str(svg)])
        if rendering["returncode"] != 0:
            record(outdir, "partial", "IR saved but SVG rendering failed", "rendering", rendering)
            finalize(case_path, outdir, ir_path)
            return 1
        record(outdir, "partial", "Layered editable SVG saved; export and final checks pending", "rendering", rendering)
        export_path = outdir / "export_checks.json"
        exporting = execute([str(HERE / "export_diagram.py"), "--svg", str(svg), "--outdir", str(outdir), "--report", str(export_path), "--dpi", "300"])
        record(outdir, "partial", "Export attempt completed; final validation pending", "export", exporting)
        validation_path = outdir / "validation.json"
        validation = execute([str(HERE / "validate_ir.py"), "--ir", str(ir_path), "--svg", str(svg), "--manifest", str(manifest_path), "--pdf", str(outdir / "diagram.pdf"), "--png", str(outdir / "diagram.png"), "--preview", str(outdir / "preview.png"), "--report", str(validation_path)])
        result = finalize(case_path, outdir, ir_path, validation_path, export_path, Path(args.contract_values) if args.contract_values else None, [Path(path) for path in args.change])
        return 0 if result["status"] == "success" else 1
    except Exception as exc:
        record(outdir, "partial", f"Pipeline stopped after saved partial work: {exc}", "error")
        finalize(case_path, outdir, ir_path if ir_path.exists() else None)
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
