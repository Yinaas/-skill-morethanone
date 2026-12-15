---
name: academic-ppt-template-evidence
description: Build or adapt an editable academic presentation from real research PDFs and a real PPTX/POTX template, especially for /input/case.json and task.md tasks with fixed audience, duration, slide count, source-evidence and uncertainty rules. Use when research mainline planning, slide-master/layout inheritance, source figures, native Speaker Notes, final-object numeric audits, real PDF/PNG rendering, visual review, recovery snapshots, or reproducible delivery is required. Do not use for a generic presentation without research sources, brochure design, or scientific image generation unrelated to source figures.
---

# Academic PPT template and evidence adaptation

Convert the actual research materials into an editable `deck.pptx`, real `rendered.pdf` and `previews/page-XX.png`, with native Speaker Notes, bidirectional evidence, final-object audits and an immutable recovery snapshot. Never infer paper content from filenames, this documentation, examples, or prepared answers.

## 1. Responsibilities and runtime contract

**Agent responsibilities:** determine paper type and contribution; review the research mainline; select and condense page claims without changing strength; confirm figure/caption/panel identity; annotate numeric semantics; write evidence-bound Q&A; inspect every rendered preview; decide `reported/inferred/unsupported` where scientific judgment is required.

**Deterministic scripts:** parse files; enforce schemas and IDs; calculate hashes; instantiate real layouts; inspect final OOXML objects; measure time; export PDF/PNG; create and verify snapshots. Scripts do not replace scientific or visual review.

1. Read `/input/case.json`, `task.md`, all explicitly declared sources and the real template. An existing deck is supplemental input, never a higher-priority scientific source. Explicitly declared missing files fail; do not substitute unrelated files from the directory.
2. Preserve every original `output_contract` field and map its semantics explicitly. Contract-provided status cannot override validation gates.
3. Keep state in `/app/work/manifest.json` and deliver runtime artifacts to `/app/output`. Do not place runtime binaries in this Skill package.
4. Install `requirements.txt`; probe LibreOffice, Poppler, fontconfig and OCR availability. Missing required tools stop dependent steps and produce `partial/failed` with the concrete reason.
5. Use only `success`, `partial`, or `failed` in `result.json.status`. A stale hash, unverified numeric semantics, unsafe figure, failed final-object audit, absent real render, missing visual review, or failed snapshot prevents `success`.

## 2. Reviewed end-to-end workflow

### Phase A — ingest and draft

```bash
python3 /skills/weekly-skill/scripts/run_pipeline.py \
  --input /input --work /app/work --output /app/output --stop-after plan
```

Exit 10 can be expected at this checkpoint while review gates are unresolved. Review `work/paper.json` against the source PDF, then edit:

- `mainline.json`: paper type/status, contribution, background, question, objectives, design, all key and negative results, limitations and conclusion;
- `page_plan.json`: fixed slide count, concise takeaway titles, one claim per slide, evidence IDs, figure IDs, real layout IDs, six-part notes, nonuniform time allocation and adjacent-slide transitions.

The shared IDs are `S` source, `P` physical PDF page, `F` figure, `T` table, `C` claim, `E` evidence and `SL` slide. Preserve physical and printed page labels separately. Every displayed scientific statement must have an appropriate evidence or explicit unsupported status; do not turn missing extraction into “the paper has no limitations.”

### Phase B — scientific and visual review

For every numeric occurrence in titles, claims, bullets, tables, chart caches, captions and notes, record its object-specific `text`, `value`, `unit`, `variable`, `group`, `statistic`, `effect_measure`, `adjusted`, `outcome_level`, `evidence_id` and verification status. Repeated identical values need separate occurrence capacity. Figure/table locators and bracketed citation numbers are locators, not experimental measurements; dataset years and scientific values are not automatically exempt.

Cover all eight QA topics: design/controls, confounding/adjustment, sample size/power, statistics/significance, reproducibility/code/data, external validity, practical/clinical significance, and limitations/negative findings. Unsupported answers must say what material is insufficient rather than fabricate an answer. Q&A does not consume presentation-speaking time.

Run narrative validation and build through real rendering:

```bash
python3 /skills/weekly-skill/scripts/narrative_audit.py \
  --work /app/work --output /app/output
python3 /skills/weekly-skill/scripts/run_pipeline.py \
  --input /input --work /app/work --output /app/output \
  --start-from build --stop-after render
```

Open every current PNG. Write `visual_input.json` with one entry per `slide_id`, current `preview_sha256`, a slide-specific observation, issues, and six booleans: `text_legible`, `no_overflow_or_clipping`, `figure_content_matches`, `caption_matches`, `template_style_preserved`, `research_logic_visible`. Set figure evidence to `agent_verified` only after actual inspection. Never auto-generate a visual pass from geometry or file presence.

### Phase C — final delivery

```bash
python3 /skills/weekly-skill/scripts/run_pipeline.py \
  --input /input --work /app/work --output /app/output \
  --start-from build --visual-review /app/work/visual_input.json
```

For a starting deck that must be edited rather than replaced, add `--mode edit` to both initial ingestion and subsequent build commands. Edit mode protects non-target slides/notes and refuses unclassified non-placeholder content rather than silently deleting it.

## 3. Stages, contracts and gates

| Pipeline stage | Implementation | Required durable evidence |
|---|---|---|
| `ingest` | `ingest.py`, `inspect_template.py` | Input hashes; native/OCR status; pages, paragraphs, sections, captions; every master/layout/theme; real POTX→PPTX conversion when needed |
| `plan` | `story.py`, `narrative_audit.py` | Schema-valid `mainline.json` and `page_plan.json`; key/negative result and limitation coverage; no unsupported causal claim or unresolved transition |
| `build` | `figures.py`, `fit_text.py`, `build_deck.py` | Source-replayable figure crops; native PPTX from actual layouts; controlled additions; transactional publication; protected-part hashes; final shape/media map and native notes |
| `audit` | `evidence_audit.py`, `numeric_audit.py`, `script_timing.py`, `verify_inheritance.py`, `check_consistency.py`, `editable_audit.py` | Final-object evidence, numbers, notes/timing, inheritance, all-slide geometry and actual local edit probes |
| `render` | `render_export.py` | Real LibreOffice PDF and Poppler PNG for every slide; renderer/version/command, fonts, page counts and current hashes |
| `visual` | `visual_review.py` plus Agent observations | Every current preview reviewed and hash-bound; no automatic visual pass |
| `deliver` | `report.py`, `versioning.py` | `result.json`, `REPORT.md`, `page_cards.json`, runtime `CHANGELOG.md`, `manifest.json`, `artifact_hashes.json`, `version.json` and immutable snapshot |

Executable contracts are in `schemas/`; research strategies and causal-language restrictions are in `rules/research_types.json`; capacity, rendering, evidence and font thresholds are in `rules/defaults.json`. Schemas are enforced at runtime, not documentation-only.

Resume with `--start-from plan|build|audit|render|visual|deliver` only when all input hashes still match. `--reuse-render` additionally requires current deck, PDF and every PNG hash to match; stale reuse returns exit 3. `--stop-after audit` still returns nonzero when any audit failed.

## 4. Non-negotiable implementation rules

- **Template inheritance:** use the selected real slide layout and retain its layout→master→theme relationships. Enumerate all masters and layouts. Controlled text boxes are allowed only for missing or unsuitable placeholders and must be logged; a blank imitation template is not inheritance.
- **Evidence:** claims bind to source, physical page, printed page, section/paragraph and verbatim excerpt. `evidence_map.json` contains forward and reverse mappings and current plan/deck hashes. Evidence coverage does not include title/Q&A or explicitly marked extraction-limit slides in its scientific-claim denominator.
- **Figures:** use caption-anchored source crops. Multi-panel extraction requires one exact panel ID, normalized `crop_box` and `extraction_method=manual_panel_crop`. Unsafe redraw and vector substitution are disabled by default. Builder and auditor replay the recorded PDF→caption→crop→trim operation and compare SHA-256, so changing only `figure_map.json` cannot authorize an arbitrary PNG.
- **Numeric semantics:** presence in a source quote is necessary but insufficient. Audit final text, individual paragraphs, tables, chart cached `<v>` values, captions and notes. Chart formulas are not evaluated as scientific results; malformed chart parts fail rather than being skipped.
- **Capacity:** use real font metrics and direct default-size measurement. Replan or split when text cannot fit; do not silently delete bullets, shrink an unapplied font size, condense away qualifiers, or scale the whole slide. Original research figures remain pictures and are not redrawn merely to claim editability.
- **Native notes and editing:** notes contain opening, core point, figure explanation, key data, limitations, transition and QA. Edit probes start from pristine copies and modify title/body/caption/notes/pictures while proving every non-target slide and notes part remains unchanged. Full-slide bitmap delivery fails.
- **Rendering:** LibreOffice and Poppler versions/commands are recorded. Font fallback is disclosed from requested fonts, fontconfig and actual `pdffonts` columns. No Microsoft PowerPoint compatibility claim is made without testing it.

## 5. Exceptions and recovery

| Exception | Required behavior |
|---|---|
| Missing explicit input or ambiguous primary source | Stop with the specific missing/ambiguous item; never broaden the evidence scope silently |
| Missing suitable placeholder | Use a logged controlled object while retaining the real layout; clear or flag unmapped populated placeholders |
| Text cannot fit at required size | Fail build and revise the page plan; do not publish a clipped deck |
| Figure/caption/panel/source hash unresolved | Refuse insertion or delivery success; retain the evidence error and extraction report |
| Numeric semantics unverified or final deck changed | Fail numeric/final gates; old reports and self-declared success cannot bypass them |
| Font missing or substituted | Record requested/installed/PDF evidence and residual warning; never claim embedded-font fidelity |
| Export or visual review unavailable | Keep PPTX and diagnostics; produce real partial status without fabricated PDF/PNG or visual approval |
| Snapshot restore requested | Restore only into a separate empty target; in-place overwrite is refused |

Version commands:

```bash
python3 /skills/weekly-skill/scripts/versioning.py --versions /app/work/versions list
python3 /skills/weekly-skill/scripts/versioning.py --versions /app/work/versions verify --snapshot VERSION_ID
python3 /skills/weekly-skill/scripts/versioning.py --versions /app/work/versions diff --a OLD_ID --b NEW_ID
python3 /skills/weekly-skill/scripts/versioning.py --versions /app/work/versions restore --snapshot VERSION_ID --target /tmp/restored-empty
```

## 6. Validation and package checks

```bash
python3 /skills/weekly-skill/tests/run_tests.py --root /tmp/academic-ppt-tests
python3 /skills/weekly-skill/scripts/check_submission.py /skills/weekly-skill
```

The automated suite uses explicitly synthetic fixtures for unit, negative, adversarial, integration, regression and repeatability tests. It deliberately leaves synthetic visual review absent, so integration delivery must be `partial`. A successful public-paper run is a separate evidence category. Neither category is an organizer-fixed-case result or a baseline-Agent comparison.

See `ARCHITECTURE.md` for module I/O, `UPGRADE_AUDIT.md` for absorbed implementations and resolved defects, `VALIDATION.md` for actual runs, `LIMITATIONS.md` for remaining boundaries, and `examples/run.md` for the two-phase public-paper example.
