# structured-paper-notes

A loadable Agent skill that turns a scientific paper (PDF/TXT/MD) into
structured, section-aligned, evidence-anchored reading notes: six-field paper
card, per-section notes in the paper's own order, deduplicated key points,
glossary, search index, and a verifiable `{page, block_id, bbox, quote}`
anchor for every key note — with anchor re-sourcing, number/citation
fidelity checks, hedge-drop detection, and honest success/partial/failed
status.

Built for the Agentic Science Playground challenge
**Reading 10 · Paper Summaries and Structured Notes**
(`product-arena-06-6d8cf72b`).

- Skill entry point and full documentation: [`SKILL.md`](SKILL.md)
- Pipeline (stdlib-only, zero model calls, zero network):
  [`scripts/notes_pipeline.py`](scripts/notes_pipeline.py)
- Configurable vocabularies: [`resources/`](resources/)
- Minimal worked example (synthetic input, illustrative output):
  [`examples/minimal_example.md`](examples/minimal_example.md)
- Self-tests: `python3 tests/run_selftest.py`

Quick start:

```bash
python3 scripts/notes_pipeline.py --mode prepare  --input /input --work /app/work --output /app/output
# agent writes work/generated/card.json and work/generated/batch-XX.json
python3 scripts/notes_pipeline.py --mode finalize --input /input --work /app/work --output /app/output
```
