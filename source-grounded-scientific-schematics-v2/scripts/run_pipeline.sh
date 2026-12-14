#!/usr/bin/env bash
# Purpose: fixed post-extraction validate/build/layout/render/export/verify chain.
# Inputs: work/extraction.json and initialized runtime environment.
# Outputs: figure_spec, SVG, real exports and structured verification reports.
# Dependencies: Python scripts beside this file; honors SKILL_* path overrides.
# Degradation: stops on semantic/render failure; export/verify exit 2 remains finalizable as partial.
set -u
python3 scripts/validate_spec.py || exit $?
python3 scripts/build_spec.py || exit $?
python3 scripts/layout.py || exit $?
python3 scripts/render.py || exit $?
python3 scripts/export.py
export_code=$?
python3 scripts/verify.py
verify_code=$?
if [ "$export_code" -ne 0 ]; then exit "$export_code"; fi
exit "$verify_code"
