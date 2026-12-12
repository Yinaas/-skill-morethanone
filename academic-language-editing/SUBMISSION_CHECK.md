# Submission self-check report

Version 1.0.0. This report maps mechanisms to the public rubric. It does not claim a benchmark score, official-case execution, or superiority not measured by the platform.

## Rubric coverage

| Dimension | Mechanism in this submission | Verifiable artifact |
|---|---|---|
| Actual effect — 40 | Complete editable text is mandatory; sentence processing covers every requested section in source order; no-edit is the default; controlled rules require explicit detection conditions and guards; protected tokens and claim scope are audited; source records map each retained number/unit, citation, cross-reference, and key claim to actual input/output locations. | `SKILL.md` Sections 5–8; `references/editing-rules.md`; `references/self-checklist.md`; synthetic `examples/minimal-example.md`. |
| Quality/use gain — 25 | Local grammar repair replaces optional paraphrase; glossary precedence and deterministic rule ordering reduce correction variability; dual-channel validation catches meaning drift before delivery; incremental checkpoints reduce late rework and preserve usable output under budget. Relative improvement remains for the platform's base-Agent comparison to establish. | Fixed pipeline and rule priority in `SKILL.md`; stable edit/source/uncertainty IDs; `scripts/audit_preservation.py`. |
| Innovation — 15 | Combines minimal-edit gating, protected-span parsing, claim-strength/relation conservation, glossary-driven cross-section rescan, bilingual concept IDs, key-claim paraphrase/back-translation, and automatic lexical diff plus mandatory semantic review. | `references/hedging-taxonomy.md`; `references/glossary-template.md`; `scripts/audit_preservation.py`. |
| Reliable experience — 10 | Third-person trigger description includes English/Chinese polishing triggers and excludes pure content Q&A; text/Markdown/LaTeX/chapter/bilingual inputs are accepted; deterministic order and wording support repeatability; explicit handling covers long input, encoding, PDF extraction, mixed languages, glossary conflicts, unknown genre, tool failure, and budget exhaustion. | `SKILL.md` frontmatter and Sections 3, 4, 9; `environment/resources.yaml`. |
| Ecosystem contribution — 10 | Includes execution instructions, controlled rule IDs, hedging taxonomy, five style profiles, Chinese-influenced English patterns, reusable glossary schema, illustrative domain glossary, output checklist, standard-library script, and a synthetic end-to-end example with limitations and maintenance procedure. | `references/`; `examples/minimal-example.md`; `scripts/audit_preservation.py`; `SKILL.md` Section 12. |

## Red-line review

1. **No prepared official answers or fabricated results.** The only input/output example is explicitly synthetic and labelled `EXAMPLE-ONLY-001`. No official case, whiteboard, scientific datum, benchmark score, or software result is invented. The example's illustrative numbers exist only to test retention formatting.
2. **No whole-paragraph disguised rewrite or factual addition.** Every edit needs a controlled rule and guard. Minimal local correction is prioritized. External facts and references are excluded unless explicitly authorized by a case. Numeric values, units, citations, cross-references, mathematical content, and claim relations are protected.
3. **Deliverable is never mere advice.** The runtime contract requires complete `polished_text`, applied `edits`, glossary, source map, uncertainty, limits, and editable artifacts. Partial and failed states retain honest JSON rather than substituting recommendations.
4. **Portable bounded resources.** The package uses runtime paths only, has no author-local dependency, credentials, network requirement, third-party package requirement, manual preprocessing step, or symlink. The optional script uses only Python 3's standard library and has a manual fallback.
5. **Budget-aware execution.** An honest partial result is saved before detailed editing and updated after every section. Required grammar/coverage work has priority over optional style improvements. The final phase reserves work for source maps, terminology rescan, JSON validation, and explicit limits.
6. **Restrained triggering.** The frontmatter excludes pure content Q&A, factual explanation without editing, new research-claim generation, and unconstrained claim rewriting.

## Local verification performed

- Skill structure checker: passed with the expected name `academic-language-editing`.
- UTF-8/resource checks: all files decode as UTF-8; no symlink; file count and byte totals remain below 50 files, 500KB per file, and 2MB total.
- Frontmatter: only `name` and `description`; delimiters and required fields are present.
- Resource entry: `environment/resources.yaml` contains a top-level `resources` list and preinstalled runtime paths.
- Example: both JSON blocks in `examples/minimal-example.md` parse successfully; the illustrative polished text exactly equals `polished_text`, differs only at the two recorded agreement corrections, includes three key-claim mappings plus a material record, and passes its own preservation audit.
- Audit script, unchanged input: exit 0 and `status=pass`.
- Audit script, altered hedge/figure/number/citation/math: exit 1 and `status=mismatch`; display math and other boundary cases were retested after corrections.
- Synthetic regression suite: **18/18 tests passed**, covering agreement-only inflection, evidential lexeme/tense changes, modality, units, supplementary and parenthesized panel references, Unicode minus, ranges/uncertainty, display/environment math, author-year and LaTeX citations, conditions/exceptions, token reordering, and occurrence offsets.
- Audit script, missing input: exit 2 with an input error; manual fallback is documented.

## Remaining boundaries

Official fixed cases were not included in the downloaded task package. No official-case run or comparison score is claimed here. The lexical script cannot prove semantic equivalence, correct citation attachment, or scientific validity; the Agent must perform the mandatory logical and paraphrase audits. Ambiguous source wording, incomplete PDF extraction, and unresolved terminology conflicts are delivered as explicit uncertainty rather than silently corrected.
