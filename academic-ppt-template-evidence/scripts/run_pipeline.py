#!/usr/bin/env python3
"""Run S1-S5 with checkpoints, gates, resumable stages and honest partial delivery."""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys
import traceback

from common import (case_constraints, public_result, read_json, record, run_cmd,
                    setup_logging, update_manifest, write_json)

STAGES = ["ingest", "story", "build", "verify", "deliver"]


def failure_result(work: Path, output: Path, status: str, reason: str) -> None:
    manifest = read_json(work / "manifest.json", {})
    case = manifest.get("case", read_json("/input/case.json", {}))
    constraints = manifest.get("constraints", case_constraints(case, ""))
    result = public_result(output, constraints["case_id"], status, reason)
    contract = case.get("output_contract", {}) if isinstance(case, dict) else {}
    if isinstance(contract, dict):
        merged = dict(contract); merged.update(result); result = merged
    result["sources"] = manifest.get("sources", [])
    result["change_records"] = manifest.get("change_records", [])
    result["gate_status"] = {k: manifest[k] for k in ("gate1", "gate2", "gate3", "gate4") if k in manifest}
    for key, filename in (("inheritance_coverage", "inheritance_report.json"),
                          ("numeric_consistency_rate", "reconciliation_report.json"),
                          ("render_pass_rate", "render_report.json")):
        data = read_json(output / filename, {})
        if key in data: result["metrics"][key] = data[key]
    if (work / "manifest.json").exists(): shutil.copyfile(work / "manifest.json", output / "manifest.json")
    if (work / "run.log").exists(): shutil.copyfile(work / "run.log", output / "run.log")
    write_json(output / "result.json", result)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--start-from", choices=STAGES, default="ingest")
    ap.add_argument("--stop-after", choices=STAGES)
    args = ap.parse_args()
    work, output = Path(args.work), Path(args.output)
    work.mkdir(parents=True, exist_ok=True); output.mkdir(parents=True, exist_ok=True)
    logger = setup_logging(work, "pipeline")
    scripts = Path(__file__).resolve().parent
    commands = {
        "ingest": [(["ingest.py", "--input", args.input, "--work", args.work, "--output", args.output], {0})],
        "story": [(["story.py", "--work", args.work], {0})],
        "build": [(["figures.py", "--work", args.work, "--output", args.output], {0}),
                  (["build_deck.py", "--work", args.work, "--output", args.output], {0})],
        "verify": [(["verify_inheritance.py", "--deck", args.output + "/deck.pptx",
                     "--template-json", args.work + "/template.json", "--output", args.output + "/inheritance_report.json"], {0, 5}),
                   (["check_consistency.py", "--deck", args.output + "/deck.pptx", "--work", args.work,
                     "--output", args.output + "/consistency_report.json"], {0, 6}),
                   (["reconcile.py", "--deck", args.output + "/deck.pptx", "--work", args.work,
                     "--output", args.output + "/reconciliation_report.json"], {0}),
                   (["render_export.py", "--deck", args.output + "/deck.pptx", "--work", args.work,
                     "--output", args.output], {0, 8})],
        "deliver": [(["evidence.py", "--work", args.work, "--output", args.output], {0, 9}),
                    (["report.py", "--work", args.work, "--output", args.output], {0, 10})]
    }
    try:
        for stage in STAGES[STAGES.index(args.start_from):]:
            logger.info("stage %s started", stage)
            for script_args, accepted in commands[stage]:
                cmd = [sys.executable, str(scripts / script_args[0])] + script_args[1:]
                proc = run_cmd(cmd, logger, timeout=420, check=False)
                if proc.returncode not in accepted:
                    raise RuntimeError(f"{script_args[0]} failed with exit {proc.returncode}")
                if proc.returncode != 0:
                    logger.warning("%s retained diagnostics with exit %d", script_args[0], proc.returncode)
            if stage == "verify":
                manifest = read_json(work / "manifest.json")
                inheritance = read_json(output / "inheritance_report.json", {"status": "FAIL"})
                consistency = read_json(output / "consistency_report.json", {"status": "FAIL"})
                render = read_json(output / "render_report.json", {"status": "FAIL"})
                gate = "FAIL" if "FAIL" in (inheritance["status"], consistency["status"], render["status"]) else "PASS"
                update_manifest(work / "manifest.json", "verify", {"gate3": inheritance["status"], "gate4": gate})
            logger.info("stage %s checkpoint saved", stage)
            if args.stop_after == stage:
                logger.info("stopped after %s by request", stage)
                return 0
        result = read_json(output / "result.json", {})
        return 0 if result.get("status") == "complete" else 10
    except Exception as exc:
        logger.error("pipeline stopped: %s", exc)
        logger.debug("%s", traceback.format_exc())
        failure_result(work, output, "partial" if (work / "manifest.json").exists() else "failed", str(exc))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
