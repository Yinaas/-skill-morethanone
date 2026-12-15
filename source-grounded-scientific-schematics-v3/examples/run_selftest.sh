#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
export SKILL_INPUT="$TMP/input" SKILL_WORK="$TMP/work" SKILL_OUTPUT="$TMP/output"
mkdir -p "$SKILL_INPUT"
cp "$ROOT/examples/input/"* "$SKILL_INPUT/"
mkdir -p "$SKILL_WORK"
cp "$ROOT/examples/extraction.json" "$SKILL_WORK/extraction.json"
cd "$ROOT"
python3 scripts/init_run.py
bash scripts/run_pipeline.sh
python3 scripts/finalize.py
# Inject an arrow into the inhibitory relation and require mechanical rejection.
python3 - <<'PY'
import json, os, xml.etree.ElementTree as ET
from pathlib import Path
out = Path(os.environ['SKILL_OUTPUT'])
spec = json.loads((Path(os.environ['SKILL_WORK'])/'figure_spec.json').read_text())
svg = out/'figures'/(spec['case_id']+'_figure03.editable.svg')
root = ET.parse(svg).getroot()
edge = next(e for e in root.iter() if e.attrib.get('data-relation-id') == 'r3')
edge.set('marker-end', 'url(#arrow)')
backup = svg.read_text(encoding='utf-8')
ET.ElementTree(root).write(svg, encoding='unicode')
import sys
sys.path.insert(0, 'scripts')
import verify
issues = verify.mechanical_checks()
assert any(i['code'] == 'glyph_polarity' for i in issues), issues
svg.write_text(backup, encoding='utf-8')
print('injected_inhibition_glyph=DETECTED')
PY
python3 - <<'PY'
import json, os
from pathlib import Path
out = Path(os.environ['SKILL_OUTPUT'])
r = json.loads((out/'result.json').read_text())
assert list(r)[0] == 'case_id'
assert r['status'] == 'success', (r['status'], r['limits'])
assert all(r['checks'].values()), r['checks']
print('example_label=synthetic; not an official case')
print(json.dumps({'status':r['status'],'checks':r['checks'],'artifacts':len(r['artifacts']),'output':str(out)},indent=2))
PY
