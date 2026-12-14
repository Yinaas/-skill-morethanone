#!/usr/bin/env python3
"""Run source preflight before deterministic render, fresh exports and final checks."""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys
sys.dont_write_bytecode = True

from common import flatten_sources, initialize_contract_result, load_json, object_sha256, run_command, save_json, sha256_file
from finalize_result import finalize
from edit_svg import verify_operation_refs

HERE = Path(__file__).resolve().parent


def execute(arguments: list[str]) -> dict:
    return run_command([sys.executable, *arguments], timeout=300)


def record(outdir: Path, status: str, reason: str, stage: str, execution: dict | None = None) -> None:
    path = outdir / "result.json"
    result = load_json(path)
    result.update(status=status, reason=reason, last_completed_stage=stage)
    change = {"change_id": f"stage-{stage}", "action": reason, "stage": stage, "status": status}
    if execution is not None:
        change["process_returncode"] = execution["returncode"]
        if execution["returncode"] != 0:
            change["stderr"] = execution["stderr"]
    result.setdefault("change_records", []).append(change)
    save_json(path, result)
    save_json(outdir / "changelog.json", {"schema_version": "2.0.0", "case_id": result["case_id"], "records": result["change_records"]})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default="/input")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--ir", help="Model-authored source-bound IR; omit with --extract-only")
    parser.add_argument("--extract-only", action="store_true")
    parser.add_argument("--contract-values")
    parser.add_argument("--change", action="append", default=[], help="Previously applied edit_svg change JSON")
    parser.add_argument("--edited", action="store_true", help="Validate the first change record's edited SVG as the primary figure")
    args = parser.parse_args()
    input_dir, work, outdir = Path(args.input).resolve(), Path(args.work).resolve(), Path(args.output).resolve()
    work.mkdir(parents=True, exist_ok=True)
    outdir.mkdir(parents=True, exist_ok=True)
    case_path = Path(args.case)
    if not case_path.exists():
        result = {"case_id": "unknown", "output_contract": {}, "status": "failed", "reason": f"Missing case file: {case_path}", "primary_results": {}, "sources": [], "uncertainty": [{"id": "missing-case", "kind": "missing_material", "message": str(case_path), "blocks_export": True}], "change_records": [], "validation": {}, "export_checks": {}}
        save_json(outdir / "result.json", result)
        save_json(outdir / "changelog.json", {"case_id": "unknown", "records": []})
        return 2
    case = load_json(case_path)
    save_json(outdir / "result.json", initialize_contract_result(case))
    record(outdir, "failed", "Pipeline initialized; source preflight and rendering have not completed", "initialized")
    extraction = execute([str(HERE / "extract_materials.py"), "--input", str(input_dir), "--work", str(work)])
    manifest_path = work / "material_manifest.json"
    if manifest_path.exists():
        shutil.copyfile(manifest_path, outdir / "inputs_manifest.json")
    if extraction["returncode"] != 0:
        record(outdir, "failed", "Material extraction failed; no content was inferred from filenames", "extraction", extraction)
        result = load_json(outdir / "result.json")
        result["uncertainty"].append({"id": "material-extraction", "kind": "missing_material", "message": extraction["stderr"] or "No readable input materials", "source_refs": [], "blocks_export": True})
        save_json(outdir / "result.json", result)
        finalize(case_path, outdir)
        return 1
    record(outdir, "partial", "Actual materials inventoried and read; source-bound IR preflight pending", "extraction", extraction)
    if args.extract_only:
        finalize(case_path, outdir)
        return 0
    ir_argument = args.ir or str(work / "ir.json")
    if not Path(ir_argument).exists():
        record(outdir, "failed", "Extraction complete; no IR supplied, so no unsupported figure was generated", "awaiting-ir")
        finalize(case_path, outdir)
        return 1
    ir_path = outdir / "figure.ir.json"
    shutil.copyfile(ir_argument, ir_path)
    try:
        ir = load_json(ir_path)
        expected_case = str(case.get("case_id", case.get("id", "unknown")))
        if ir.get("case_id") != expected_case:
            raise ValueError(f"IR case_id {ir.get('case_id')!r} does not match input case {expected_case!r}")
        record(outdir, "partial", "IR saved; mandatory source and schema preflight is running before rendering", "ir-loaded")
        preflight_path = work / "preflight.json"
        preflight = execute([str(HERE / "validate_ir.py"), "--ir", str(ir_path), "--manifest", str(manifest_path), "--report", str(preflight_path), "--preflight"])
        shutil.copyfile(preflight_path, outdir / "validation.json")
        if preflight["returncode"] != 0:
            record(outdir, "failed", "IR/source preflight failed; rendering was not attempted", "preflight", preflight)
            save_json(outdir / "sources.json", {"schema_version": "2.0.0", "case_id": expected_case, "status": "invalid", "ir_sha256": object_sha256(ir), "sources": flatten_sources(ir)})
            finalize(case_path, outdir, ir_path, preflight_path)
            return 1
        save_json(outdir / "sources.json", {"schema_version": "2.0.0", "case_id": expected_case, "status": "verified", "ir_sha256": object_sha256(ir), "sources": flatten_sources(ir)})
        record(outdir, "partial", "IR schema, all source hashes/versions/excerpts and section references passed preflight", "preflight", preflight)
        svg = outdir / "figure.svg"
        rendering = execute([str(HERE / "render_svg.py"), "--ir", str(ir_path), "--output", str(svg), "--layout", str(outdir / "layout_plan.json")])
        if rendering["returncode"] != 0:
            record(outdir, "failed", "Preflight passed but fixed-canvas SVG rendering failed; no text was silently omitted", "rendering", rendering)
            finalize(case_path, outdir, ir_path, preflight_path)
            return 1
        record(outdir, "partial", "Fixed four-panel layered SVG saved; fresh export and final checks pending", "rendering", rendering)
        export_svg = svg
        if args.edited:
            if not args.change:
                raise ValueError("--edited requires --change pointing to an applied edit_svg record")
            edit_record = load_json(args.change[0])
            if edit_record.get("status") != "success":
                raise ValueError("Edited mode requires a successful guarded edit record")
            source_issues = verify_operation_refs(edit_record.get("operations_applied", []), manifest_path)
            if source_issues:
                raise ValueError("Edited operation sources failed verification: " + "; ".join(source_issues))
            edited = Path(edit_record["edited"]).resolve()
            if edit_record.get("source_sha256") != sha256_file(svg) or sha256_file(edited) != edit_record.get("edited_sha256"):
                raise ValueError("Edited SVG or original hash differs from the guarded change record")
            export_svg = outdir / "figure.edited.svg"
            shutil.copyfile(edited, export_svg)
        export_path = outdir / "export_report.json"
        exporting = execute([str(HERE / "export_diagram.py"), "--svg", str(export_svg), "--outdir", str(outdir), "--report", str(export_path), "--dpi", "300"])
        record(outdir, "partial", "Fresh export attempt completed; final validation pending (SVG retained on failure)", "export", exporting)
        validation_path = outdir / "validation.json"
        validation_args = [str(HERE / "validate_ir.py"), "--ir", str(ir_path), "--svg", str(export_svg), "--manifest", str(manifest_path), "--layout", str(outdir / "layout_plan.json"), "--pdf", str(outdir / "figure.pdf"), "--png", str(outdir / "figure.png"), "--preview", str(outdir / "preview.png"), "--export-report", str(export_path), "--report", str(validation_path)]
        if args.edited:
            validation_args.append("--edited")
        validation = execute(validation_args)
        record(outdir, "partial", "Final validation executed; result finalization pending", "validation", validation)
        result = finalize(case_path, outdir, ir_path, validation_path, export_path, Path(args.contract_values) if args.contract_values else None, [Path(path) for path in args.change], export_svg)
        return 0 if result["status"] == "success" else 1
    except Exception as exc:
        record(outdir, "partial" if (outdir / "figure.svg").exists() else "failed", f"Pipeline stopped with saved honest state: {exc}", "error")
        finalize(case_path, outdir, ir_path if ir_path.exists() else None)
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
