# Synthetic minimal example

**This is a three-line invented pathway for environment self-test, not an official case or benchmark answer.**

```text
Ligand L activates Receptor R.
Receptor R phosphorylates Kinase K.
Kinase K inhibits Effector E.
```

`extraction.json` demonstrates the only Agent-authored semantic input. It contains no coordinates, SVG, colors or legend geometry. Run:

```bash
bash examples/run_selftest.sh
```

Expected result: `status=success`, all final checks true, real SVG/PDF/PNG plus evidence in the temporary output, and `injected_inhibition_glyph=DETECTED`. TIFF/EPS are covered separately as opt-in formats in `tests/regression.py`. The script deliberately mutates the inhibitory relation into an arrow in a temporary SVG, requires `verify.mechanical_checks()` to reject it, then restores the original file. Missing declared dependencies can instead produce an honest `partial` with limits; this must not be relabeled as success.

`input/data.csv` is additional synthetic material for route-B maintenance tests; it is not used by the route-A example.
