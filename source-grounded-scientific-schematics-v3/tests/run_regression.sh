#!/usr/bin/env bash
# Purpose: compile all scripts and run synthetic unit/integration regressions.
# Inputs: tests/regression.py and examples; no official case data.
# Outputs: unittest results and retained failed-case temporary workspaces.
# Dependencies: declared runtime parsers/renderers; openpyxl for XLSX coverage.
# Degradation: any failed assertion exits nonzero; missing software is never relabeled as pass.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m py_compile scripts/*.py tests/regression.py
python3 tests/regression.py
bash examples/run_selftest.sh
