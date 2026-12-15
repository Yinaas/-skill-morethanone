#!/usr/bin/env python3
"""Run the unified fail-closed pipeline with input-bound resume and complete recovery snapshots."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import traceback

from common import case_constraints, file_record, public_result, read_json, run_cmd, setup_logging, sha256, update_manifest, write_json

STAGES = ["ingest", "plan", "build", "audit", "render", "visual", "deliver"]


def current_input_hashes(input_dir: Path) -> dict[str, str]:
    return {str(path.relative_to(input_dir)): sha256(path) for path in sorted(input_dir.rglob("*")) if path.is_file() and not path.is_symlink()}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default="/input"); parser.add_argument("--work", default="/app/work"); parser.add_argument("--output", default="/app/output")
    parser.add_argument("--start-from", choices=STAGES, default="ingest"); parser.add_argument("--stop-after", choices=STAGES)
    parser.add_argument("--visual-review"); parser.add_argument("--mode", choices=["replace", "edit"], default="replace"); parser.add_argument("--reuse-render", action="store_true")
    args = parser.parse_args()
    input_dir, work, output = Path(args.input), Path(args.work), Path(args.output)
    work.mkdir(parents=True, exist_ok=True); output.mkdir(parents=True, exist_ok=True)
    logger = setup_logging(work, "pipeline"); scripts = Path(__file__).resolve().parent
    starting_case = read_json(input_dir / "case.json", {})
    starting_case_id = str(starting_case.get("case_id", starting_case.get("id", "unknown-case")))
    running_result = public_result(output, starting_case_id, "partial", "Current pipeline run is in progress; previous success status is invalidated.")
    running_result["output_contract"] = starting_case.get("output_contract", {})
    write_json(output / "result.json", running_result)
    if args.start_from != "ingest":
        manifest = read_json(work / "manifest.json")
        if not manifest or manifest.get("input_hashes") != current_input_hashes(input_dir):
            logger.error("Resume refused: input files differ from manifest hashes or manifest is absent.")
            return 2
    commands = {
        "ingest": [(["ingest.py", "--input", str(input_dir), "--work", str(work), "--output", str(output)], True)],
        "plan": [(["story.py", "--work", str(work)], True), (["narrative_audit.py", "--work", str(work), "--output", str(output)], True)],
        "build": [(["figures.py", "--work", str(work), "--output", str(output)], True),
                  (["build_deck.py", "--work", str(work), "--output", str(output), "--mode", args.mode], True)],
        "audit": [(["evidence_audit.py", "--work", str(work), "--output", str(output)], False),
                  (["numeric_audit.py", "--work", str(work), "--output", str(output)], False),
                  (["script_timing.py", "--work", str(work), "--output", str(output)], False),
                  (["verify_inheritance.py", "--deck", str(output / "deck.pptx"), "--template-json", str(work / "template.json"), "--output", str(output / "inheritance_report.json")], False),
                  (["check_consistency.py", "--deck", str(output / "deck.pptx"), "--work", str(work), "--output", str(output / "consistency_report.json")], False),
                  (["editable_audit.py", "--work", str(work), "--output", str(output)], False)],
        "render": [(["render_export.py", "--deck", str(output / "deck.pptx"), "--work", str(work), "--output", str(output)] + (["--reuse-render"] if args.reuse_render else []), True)],
        "visual": [],
        "deliver": [(["report.py", "--work", str(work), "--output", str(output)], True)],
    }
    gate_failures = []
    try:
        for stage in STAGES[STAGES.index(args.start_from):]:
            logger.info("stage %s started", stage)
            if stage == "visual":
                if args.visual_review:
                    proc = run_cmd([sys.executable, str(scripts / "visual_review.py"), "--review", args.visual_review, "--work", str(work), "--output", str(output)], logger, check=False)
                    if proc.returncode:
                        logger.warning("Visual review failed; delivery will be partial."); gate_failures.append("visual review failed")
                else:
                    write_json(output / "visual_review.json", {"status": "failed", "errors": ["No Agent visual review supplied; success is impossible."],
                                                               "deck_sha256": sha256(output / "deck.pptx") if (output / "deck.pptx").is_file() else None})
                    update_manifest(work / "manifest.json", "visual", {"visual_status": "failed"})
                    gate_failures.append("visual review not supplied")
            for script_args, fatal in commands[stage]:
                command = [sys.executable, str(scripts / script_args[0])] + script_args[1:]
                proc = run_cmd(command, logger, timeout=480, check=False)
                if proc.returncode:
                    message = f"{script_args[0]} failed with exit {proc.returncode}"
                    if fatal: raise RuntimeError(message)
                    logger.warning("%s; independent audit aggregation continues", message); gate_failures.append(message)
            if args.stop_after == stage:
                logger.info("stopped after %s", stage); return 10 if gate_failures else 0
        result = read_json(output / "result.json", {})
        if (output / "deck.pptx").is_file():
            version_root = work / "versions"
            proc = run_cmd([sys.executable, str(scripts / "versioning.py"), "--versions", str(version_root), "create", "--input", str(input_dir), "--work", str(work), "--output", str(output), "--label", "final-current-state"], logger, check=False)
            if proc.returncode:
                logger.error("Snapshot creation failed; downgrading result to partial")
                result["status"] = "partial"; result.setdefault("uncertainty", []).append("Final immutable snapshot creation failed."); write_json(output / "result.json", result)
            else:
                version_id = json.loads(proc.stdout.strip().splitlines()[-1])["version_id"]
                write_json(output / "version.json", {"version_id": version_id, "verify_command": f"python scripts/versioning.py --versions {version_root} verify --snapshot {version_id}"})
        artifacts = [file_record(path, output) for path in sorted(output.rglob("*")) if path.is_file() and path.name != "artifact_hashes.json"]
        write_json(output / "artifact_hashes.json", {"algorithm": "sha256", "files": artifacts})
        return 0 if result.get("status") == "success" else 10 if result.get("status") == "partial" else 2
    except Exception as exc:
        failure = str(exc); logger.error("pipeline stopped: %s", failure); logger.debug("%s", traceback.format_exc())
        manifest = read_json(work / "manifest.json", {})
        case = manifest.get("case", read_json(input_dir / "case.json", {}))
        try: case_id = case_constraints(case, "")["case_id"]
        except Exception: case_id = str(case.get("case_id", "unknown-case"))
        result = public_result(output, case_id, "failed" if not (output / "deck.pptx").is_file() else "partial", failure)
        result["sources"] = manifest.get("sources", []); result["change_records"] = manifest.get("change_records", [])
        result["output_contract"] = case.get("output_contract", {}) if isinstance(case, dict) else {}
        write_json(output / "result.json", result)
        if (work / "manifest.json").is_file(): shutil.copyfile(work / "manifest.json", output / "manifest.json")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
