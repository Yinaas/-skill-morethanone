"""Track model calls and wall-clock reserves without making model requests.

Inputs: stage0-created budget.json or a fresh state; consume/status commands.
Outputs: work/budget.json and a nonzero exit code if the requested calls exceed 64.
Dependencies: Python standard library only.
Degradation: deny requests beyond budget or reserve and leave state available for honest partial output.
"""
from __future__ import annotations

import argparse
import json
import time

from common import WORK, read_json, utc_now, write_json

ALLOCATIONS = {"parsing": 0.15, "extraction": 0.20, "render_export_time": 0.40,
               "verification": 0.15, "summary": 0.10}


def main() -> int:
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="action", required=True)
    consume = subparsers.add_parser("consume")
    consume.add_argument("--stage", required=True)
    consume.add_argument("--calls", type=int, default=1)
    subparsers.add_parser("status")
    args = parser.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    path = WORK / "budget.json"
    if path.is_file():
        state = read_json(path)
    else:
        state = {"model_calls": 0, "max_model_calls": 64, "started_at": utc_now(),
                 "started_at_epoch": time.time(), "by_stage": {}, "warnings": []}
    if args.action == "consume":
        if args.calls < 1:
            raise ValueError("calls must be positive")
        if state["model_calls"] + args.calls > state["max_model_calls"]:
            return 2
        state["model_calls"] += args.calls
        state["by_stage"][args.stage] = state["by_stage"].get(args.stage, 0) + args.calls
        allocation = ALLOCATIONS.get(args.stage)
        if allocation and state["by_stage"][args.stage] > int(state["max_model_calls"] * allocation):
            state["warnings"].append(f"{args.stage} exceeded suggested model-call share")
        write_json(path, state)
    elapsed = time.time() - float(state["started_at_epoch"])
    print(json.dumps({"model_calls": state["model_calls"], "remaining_calls": 64 - state["model_calls"],
                      "elapsed_s": round(elapsed, 3), "remaining_s": round(max(0, 900 - elapsed), 3),
                      "allocations": ALLOCATIONS, "warnings": state["warnings"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
