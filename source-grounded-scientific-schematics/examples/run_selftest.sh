#!/usr/bin/env bash
# Run the synthetic example without network access or formal case data.
set -euo pipefail
ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
TMP="$(mktemp -d)"
mkdir -p "$TMP/input" "$TMP/work" "$TMP/output"
cp "$ROOT/examples/input/"* "$TMP/input/"
cp "$ROOT/examples/agent/"*.json "$TMP/work/"
export SKILL_INPUT="$TMP/input" SKILL_WORK="$TMP/work" SKILL_OUTPUT="$TMP/output"
export PYTHONDONTWRITEBYTECODE=1
for stage in 0_inputs 1_validate 2_spec 3_layout 4_render 5_export 6_verify; do
  python3 "$ROOT/scripts/stage${stage}.py"
done
set +e
python3 "$ROOT/scripts/stage7_finalize.py"
RESULT_CODE=$?
set -e
python3 - "$TMP/output" "$RESULT_CODE" <<'PY'
import json, pathlib, sys
root = pathlib.Path(sys.argv[1])
result = json.loads((root / 'result.json').read_text())
print(json.dumps({'output': str(root), 'status': result['status'],
                  'checks': result['checks'], 'stage7_exit': int(sys.argv[2])}, indent=2))
if result['status'] == 'failed':
    raise SystemExit(1)
env = json.loads((root.parent / 'work' / 'env_summary.json').read_text())
renderer = env['modules'].get('cairosvg') or env['tools'].get('rsvg-convert') or env['tools'].get('inkscape')
if renderer and env['modules'].get('PIL') and env['tools'].get('pdffonts') and result['status'] != 'success':
    raise SystemExit('full-pass self-test required when renderer, Pillow, and pdffonts are available')
PY
