# Maintenance

- Skill and IR version: `1.0.0`. The IR schema uses JSON Schema draft 2020-12. Keep `schema_version`, renderer metadata, and documentation synchronized.
- Runtime entry point: `resources/scripts/run_pipeline.py`. Static package check: `resources/scripts/check_package.py`. Source of truth is the actual input plus its SHA-256 manifest.
- Keep resources as UTF-8 text, no symlinks, at most 50 files, 500KB per file, and 2MB total. Do not add formal-case answers, cached generated figures, credentials, environment files, or binary assets to the Skill.
- New glyphs require a source semantic, redundant line/text encoding, legend mapping, validator coverage, and a synthetic test. New exporters must be discovered from declared tools, produce real readback, and fail honestly when unavailable.
- Preserve stable element ids and layer names. Changes to automatic ranking or text wrapping require regeneration and visual inspection of the synthetic example plus failure tests.
- Optional Python modules must remain optional unless the runtime resource declaration changes. Do not add network installation or undeclared services.
- Maintenance tests: in-memory Python compilation, JSON parsing, package-limit check, synthetic end-to-end run, invalid endpoint/source test, guarded SVG edit test, fixed-canvas overflow test, and three fresh-directory repetitions. Record only actual outcomes.
