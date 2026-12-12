#!/usr/bin/env python3
"""Run the interoperable stages and write an early recovery result.

Examples:
  python3 run_pipeline.py prepare --input /input --work /app/work --output /app/output
  python3 run_pipeline.py finalize --input /input --work /app/work --output /app/output
  python3 run_pipeline.py all --input /input --work /app/work --output /app/output
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from common import append_trace

HERE = Path(__file__).resolve().parent


def run(script: str, arguments: list[str]) -> int:
    command = [sys.executable, str(HERE / script)] + arguments
    completed = subprocess.run(command, check=False)
    return completed.returncode


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["prepare", "finalize", "all"])
    parser.add_argument("--input", required=True)
    parser.add_argument("--work", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--previous-graph")
    args = parser.parse_args()
    standard = ["--input", args.input, "--work", args.work, "--output", args.output]
    previous = ["--previous-graph", args.previous_graph] if args.previous_graph else []
    Path(args.work).mkdir(parents=True, exist_ok=True)
    Path(args.output).mkdir(parents=True, exist_ok=True)
    failures: list[dict[str, object]] = []

    if args.mode in {"prepare", "all"}:
        code = run("parse_inputs.py", ["--input", args.input, "--work", args.work])
        run("finalize_result.py", standard + ["--early"])
        if code != 0:
            failures.append({"stage": "parse", "returncode": code})
        if args.mode == "prepare":
            print(json.dumps({"mode": "prepare", "status": "partial", "next": "Read source-paragraphs.json and author entities.raw.json, relations.raw.json with verbatim evidence."}, ensure_ascii=False))
            return code

    code = run("validate_extractions.py", ["--work", args.work])
    if code != 0:
        failures.append({"stage": "extract_validate", "returncode": code})
    code = run("align_entities.py", ["--work", args.work] + previous)
    if code != 0:
        failures.append({"stage": "align", "returncode": code})
    code = run("build_graph.py", ["--work", args.work] + previous)
    if code != 0:
        failures.append({"stage": "build_graph", "returncode": code})
    code = run("query_graph.py", ["--work", args.work])
    if code != 0:
        failures.append({"stage": "query", "returncode": code})
    code = run("export_graph.py", ["--work", args.work, "--output", args.output])
    if code != 0:
        failures.append({"stage": "export", "returncode": code})
    run("finalize_result.py", standard)
    append_trace(Path(args.work), "pipeline", "partial" if failures else "success", {"failures": failures, "mode": args.mode})
    print(json.dumps({"mode": args.mode, "pipeline_return": "partial" if failures else "success", "failures": failures, "result": str(Path(args.output) / "result.json")}, ensure_ascii=False))
    return 1 if failures else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"run_pipeline.py failed: {exc}", file=sys.stderr)
        sys.exit(2)
