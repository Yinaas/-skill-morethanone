# Public-paper interface example — not an organizer case

Use a lawfully obtained research PDF. The script generates a real PPTX template at runtime; neither source files nor prepared slide answers are bundled.

## Phase 1: create and review the research plan

```bash
python3 -m pip install -r /skills/weekly-skill/requirements.txt
python3 /skills/weekly-skill/examples/run_selftest.py \
  --paper /path/to/public-paper.pdf --root /tmp/academic-ppt-selftest --slides 8 --phase draft
```

The draft phase creates real inputs and invokes `ingest → plan`. Exit 10 is expected while draft transitions or other review gates remain unresolved. Inspect the source PDF and `work/paper.json`, then review:

- `work/mainline.json`: contribution, question, design, all key and negative results, limitations and conclusion;
- `work/page_plan.json`: one claim per slide, source IDs, physical/printed pages, figure IDs, concise titles, transitions and six-part notes;
- every scientific number's variable, group, statistic, unit, effect, adjustment, outcome level and evidence ID;
- all eight QA topics and their `reported/inferred/unsupported` answers;
- figure/caption/panel confirmation. Set `agent_verified` only after actual source inspection.

Run:

```bash
python3 /skills/weekly-skill/scripts/narrative_audit.py \
  --work /tmp/academic-ppt-selftest/work --output /tmp/academic-ppt-selftest/output
python3 /skills/weekly-skill/scripts/run_pipeline.py \
  --input /tmp/academic-ppt-selftest/input --work /tmp/academic-ppt-selftest/work \
  --output /tmp/academic-ppt-selftest/output --start-from build --stop-after render
```

Open every `output/previews/page-XX.png`. Record slide-specific observations, all six checks and each current PNG SHA-256 in `work/visual_input.json`, following `schemas`-conformant `visual_review.py --help` input conventions.

## Phase 2: final audited delivery

```bash
python3 /skills/weekly-skill/examples/run_selftest.py \
  --paper /path/to/public-paper.pdf --root /tmp/academic-ppt-selftest --slides 8 \
  --phase final --visual-review /tmp/academic-ppt-selftest/work/visual_input.json
```

Success requires `deck.pptx`, `rendered.pdf`, the exact PNG count, `evidence_map.json`, final-object numeric/editability audits, inheritance and consistency reports, `result.json.status=success`, artifact hashes and a verified immutable snapshot. Missing visual review yields an honest `partial`, not a passing deck.

For automated synthetic/unit/adversarial/repeatability tests, use an empty directory:

```bash
python3 /skills/weekly-skill/tests/run_tests.py --root /tmp/academic-ppt-tests
```

These tests use explicitly synthetic fixtures and deliberately finish the deck integration as `partial` because no Agent visual review is fabricated. They do not run organizer cases or establish a baseline-Agent comparison.
