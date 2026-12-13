# Public interface example — not an evaluation case

`case.json`, `task.md`, `toy.csv`, and `chart_spec.json` form a complete synthetic example. The two response values are invented solely to demonstrate the interface and are labelled synthetic in the caption. They are not scientific findings or prepared answers to any fixed case.

Run from the installed Skill root:

```bash
mkdir -p /tmp/figure-example/input /tmp/figure-example/work /tmp/figure-example/output
cp /skills/weekly-skill/assets/examples/{case.json,task.md,toy.csv} /tmp/figure-example/input/
python3 /skills/weekly-skill/scripts/ingest.py --input /tmp/figure-example/input --work /tmp/figure-example/work
python3 /skills/weekly-skill/scripts/chart_factory.py \
  --data /tmp/figure-example/work/data.json \
  --spec /skills/weekly-skill/assets/examples/chart_spec.json \
  --output /tmp/figure-example/output --work /tmp/figure-example/work
python3 /skills/weekly-skill/scripts/export.py \
  --svg /tmp/figure-example/output/figure.svg \
  --pdf /tmp/figure-example/output/figure.pdf \
  --png /tmp/figure-example/output/figure.png \
  --report /tmp/figure-example/work/export_report.json --dpi 300
python3 /skills/weekly-skill/scripts/make_result.py \
  --case /tmp/figure-example/input/case.json --data /tmp/figure-example/work/data.json \
  --output /tmp/figure-example/output --work /tmp/figure-example/work
python3 /skills/weekly-skill/scripts/validate.py \
  --data /tmp/figure-example/output/source_data.json \
  --spec /tmp/figure-example/output/figure_spec.json \
  --mapping /tmp/figure-example/output/mapping.json \
  --render-state /tmp/figure-example/output/render_state.json \
  --export-report /tmp/figure-example/work/export_report.json \
  --svg /tmp/figure-example/output/figure.svg \
  --report /tmp/figure-example/work/validation_report.json
python3 /skills/weekly-skill/scripts/provenance.py \
  --data /tmp/figure-example/work/data.json --mapping /tmp/figure-example/output/mapping.json \
  --spec /tmp/figure-example/output/figure_spec.json \
  --output /tmp/figure-example/output --work /tmp/figure-example/work
python3 /skills/weekly-skill/scripts/make_result.py \
  --case /tmp/figure-example/input/case.json --data /tmp/figure-example/work/data.json \
  --output /tmp/figure-example/output --work /tmp/figure-example/work
```

`example_result.json` is a condensed record of the actual synthetic example run. The complete development test, including fault injection, is reproducible with `python3 /skills/weekly-skill/scripts/self_test.py --extended`.
