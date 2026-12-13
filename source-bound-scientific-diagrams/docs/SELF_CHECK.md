# Build self-check record

This record describes actual local synthetic tests, not hidden-case results or platform scores.

| Required item | Evidence and result |
|---|---|
| Valid frontmatter and trigger | `check_skill.py` passed; frontmatter contains only `name` and `description`, including a nearby non-trigger. |
| Runnable four-stage pipeline | Synthetic composite and step-primary technical-route runs completed extraction, IR, SVG, export, validation, and finalization. Both final results were `success`. |
| IR coverage and provenance | Draft 2020-12 Schema validation passed; entities, connections, steps, flows, legend, data mappings, and data points carry source refs with SHA-256 versions. |
| Automatic six-element checklist | `validation.json` reported all six checks passing in successful runs. |
| Editable/export outputs | SVG has named layers and real text; Office-rendered PDF embedded Noto CJK; PNG was 3129×3297 px at 299.9994 dpi; PDF-readback preview was nonblank and visually inspected. |
| Honest result contract | Synthetic `result.json` retained all three original custom fields, case id, status, sources, uncertainty, change records, export checks, and hashes. |
| Exception handling | Invalid endpoint returned exit 1 at `connections.endpoints_interfaces`; fixed 320×240 canvas identified overflowing nodes/routes; CairoSVG absence triggered a successful declared Office fallback. Missing pipe diameter remained disclosed. |
| Documentation and example | Usage, glyphs, layout, prompts, limitations, failure catalog, maintenance, verification, and a marked synthetic example are present. |
| Package limits/no prepared answers | Static package checker passed. The package contains only Skill resources and synthetic interface inputs, no formal cases or formal outputs. |
| Incremental saving | Initialization, extraction, IR, rendering, export, and finalization write `result.json`; stage return codes and limitations are retained. |

Additional reliability evidence:

- Three fresh composite runs all returned `success`; all three SVG files had SHA-256 `ba3d3b1000592baf959c58f3b96b6da33b176d5afd86bec904ca2d5e25034567`.
- A guarded `translate` edit applied one operation, preserved the original, and emitted before/after XML in its change record.
- The technical-route audit initially caught a deliberately inconsistent test expectation after chart removal; after aligning the independent checklist to the test input, the route passed and its three-line step title was visually inspected.
- Scientific correctness on the three hidden cases and base-Agent comparative gains remain for the platform to evaluate. No such result is claimed here.
