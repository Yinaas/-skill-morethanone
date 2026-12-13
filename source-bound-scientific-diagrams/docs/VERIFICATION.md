# Verification and comparison method

## Self-check

Run the static contract check and synthetic integration example:

```bash
python3 resources/scripts/check_package.py /app/submission
python3 resources/scripts/run_pipeline.py \
  --input resources/examples --case resources/examples/case.json \
  --ir resources/examples/ir.json --contract-values resources/examples/contract-values.json \
  --work /tmp/source-diagram-example-work --output /tmp/source-diagram-example-output
```

The second command is an explicitly synthetic example, not a formal case. Expected artifacts are an editable layered SVG, PDF, 300-dpi PNG, PDF-readback preview, element-level sources, validation/export reports, and a contract-preserving `result.json`. Inspect the preview rather than relying on exit status alone.

For a failure test, copy the synthetic IR outside the package and change a connection endpoint or remove a source hash. `validate_ir.py` must return nonzero and identify the error. For canvas overflow, set `auto_resize` to false with a small canvas. For export failure, test in an environment without a backend; the SVG/IR must remain and result status must not be success.

## Reproduction

1. Hash the actual input materials and preserve `material_manifest.json`.
2. Save the model-authored IR and its canonical hash in SVG metadata/layout.
3. Rerun `render_svg.py` with the same IR and font environment. Compare semantic SVG elements, source refs, and geometry; inspect any environment-dependent font difference.
4. Rerun export and validation. Check `reproducibility_manifest` for actual artifact hashes and `export_checks.json` for backend, dimensions, dpi, embedded fonts, and readback.
5. Repeat the complete case three times in fresh work/output directories. Outputs should be consistently usable; no previous output is read as an answer cache.

## Baseline comparison

The platform runs the same fixed case, task, model/harness conditions, repetitions, and judge with and without this Skill. The comparison is the difference in native/judge outcomes and actual artifacts, especially scientific accuracy, completeness, source traceability, editable outputs, number of repair rounds, and runtime. Do not insert baseline scores into documentation or result files. A local synthetic pass demonstrates interface behavior only; it is not evidence of a platform score or scientific gain on hidden cases.

The IR-first boundary is important: direct LLM drawing may produce plausible lines without independently checkable coverage. Here, deterministic scripts enforce source references, endpoint/number/legend/numeric checks, canvas/export checks, and reproducible edits. Native or LLM scientific judgment remains necessary because code cannot establish every semantic relation.
