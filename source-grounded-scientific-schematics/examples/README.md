# Minimal synthetic invocation example

**This is a pipeline example, not an official test case or a prepared answer.** The four pathway statements and all numerical values are synthetic.

## Input

- `input/case.json`: `case_id` and a deliberately small `output_contract`, including one custom field.
- `input/task.md`: requested mechanism, chart, panel label, and intentional missing-font condition.
- `input/material.txt`: four source statements covering activation, phosphorylation, inhibition, and containment.
- `input/data.csv`: four rows with `condition`, `group`, and `value`.
- `agent/*.draft.json`: the structured extraction/FigureSpec interface that an Agent authors after reading the extracted materials.

## Call

From the installed Skill root, run:

```bash
bash /skills/weekly-skill/examples/run_selftest.sh
```

For a manually controlled local run, copy `input/*` to an input directory and `agent/*.json` to a work directory, set `SKILL_INPUT`, `SKILL_WORK`, and `SKILL_OUTPUT`, then execute Stage 0–7 scripts in that order. `scripts/common.py` resolves `/input`, `/app/work`, and `/app/output` by default.

## Expected result

With CairoSVG, `rsvg-convert`, or Inkscape plus Pillow and Poppler available, the final gate reports `status=success` and produces editable SVG, PDF, PNG, TIFF, chart CSV, source mapping, export report, change log, and run log. The intentionally missing font is replaced by an installed fallback and recorded as a medium-severity uncertainty. The chart redraw check changes a value only under `work/redraw`; the formal source-bound figure remains unchanged.

Without an SVG exporter, the SVG and evidence remain available and the result is honestly marked `partial` with the missing export step. `illustrative_result.json` shows the interface shape only; it is not runtime evidence.
