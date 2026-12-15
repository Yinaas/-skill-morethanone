# Validation record — 2026-12-15

## Evidence categories

This document separates three categories:

1. **Synthetic automated tests:** generated fixtures with declared synthetic values; no Agent visual approval is fabricated.
2. **Public-paper integration run:** Vaswani et al., *Attention Is All You Need*, arXiv:1706.03762, with Agent scientific and visual review. [Public paper](https://arxiv.org/pdf/1706.03762)
3. **Organizer cases and baseline-Agent comparisons:** not run locally; no score or comparative gain is asserted.

No paper, template, PPTX, PDF, PNG, credential, organizer case or precomputed answer is bundled in this text-only Skill.

## Automated test execution

Command:

```bash
python3 -B tests/run_tests.py \
  --root /tmp/academic-ppt-tests-final \
  --complete-run /tmp/academic-ppt-v2/public-run
```

Observed result: **39/39 checks passed, 0 failed**. The complete-run argument performed read-only regression against the separately reviewed public run. The generated synthetic deck integration intentionally ended as `partial` because visual review was absent; every nonvisual gate passed.

| Test area | Executed checks and observed behavior |
|---|---|
| Numeric/unit boundaries | `137%` and `37%` remain distinct; `2.0 BLEU`, sentence-final `28.4.`, thousands separators and units tokenize correctly; citation/figure locators are not scientific measurements |
| Capacity | A 10,000-character unbroken token produced 715 estimated lines and `overflow-unresolved`, not `fits` |
| Template structure | Synthetic two-master package enumerated 2 masters and 22 layout references; real POTX conversion produced a valid PPTX and 11 layouts |
| Edit-mode integration | Nine native slides were produced from a starting PPTX; final title/body/caption/notes/picture edit probes passed without changing non-target parts |
| Research planning | Unnumbered Introduction/Methods/Results/Discussion/Conclusion boundaries were resolved; the null secondary result was retained; eight QA topics were present |
| Honest missing review | Synthetic `result.json.status=partial`, `visual=failed`; evidence, numeric, timing, editability, inheritance, consistency and real render gates passed |
| Missing/invalid inputs | Explicit missing PDF returned exit 2; changed input refused resume; panel extraction without an exact manual crop failed |
| Arbitrary figure attack | Replacing `F001.png` with a red PNG and editing its map/hash was rejected by PDF/caption/crop replay |
| Final PPTX number attack | Changing `37%` to `987654%` in the final PPTX failed numeric audit; final reporting could not preserve success |
| Media attack | Replacing PPTX media bytes failed final evidence audit |
| Chart attack | Injecting a chart cached value `987654` failed numeric audit; chart formulas were not treated as evidence |
| Stale plan/render | Post-build plan changes produced stale-gate uncertainty and `partial`; stale render reuse returned exit 3 with a `FAIL` render report |
| Missing font | `NoSuchResearchFontXYZ` was reported as not installed and not PDF-matched; the render remained explicitly `WARN` |
| Repeatability | Two independent runs had identical mainline/page-plan/source-figure hashes and nine pixel-identical PNG pages. PPTX and PDF binary hashes differed because package/render metadata is not defined as deterministic; these hashes were reported separately rather than hidden |
| Versioning | Snapshot verification and restore to an empty separate target passed. A deliberate post-restore `REPORT.md` snapshot mutation was then detected by hash verification |

The test root contains `test-results.json` with individual outcomes. That runtime directory is not part of the submission package.

## Public-paper integration run

Local source copy: 15 pages, SHA-256 `bdfaa68d8984f0dc02beaca527b76f207d99b666d31d1da728ee0728182df697`. The runtime template contained real default masters/layouts and one labeled demonstration slide; final slides used actual layouts rather than a blank imitation.

The Agent reviewed `mainline.json` and `page_plan.json`, shortened titles without deleting source claims, confirmed transitions and Figure 1, annotated numeric semantics, and supplied eight evidence-bound QA topics. Final command:

```bash
python3 -B scripts/run_pipeline.py \
  --input /tmp/academic-ppt-v2/public-run/input \
  --work /tmp/academic-ppt-v2/public-run/work \
  --output /tmp/academic-ppt-v2/public-run/output \
  --start-from build \
  --visual-review /tmp/academic-ppt-v2/public-run/work/visual_input.json
```

Observed final result: `status=success`.

| Metric or gate | Observed value |
|---|---:|
| Slides / PDF pages / PNG previews | 8 / 8 / 8 |
| Scientific-claim evidence coverage | 1.0; title, Q&A and explicit extraction-limit slide excluded from denominator |
| Numeric semantic checks | 5/5; mismatch count 0 |
| Layout→master→theme inheritance | 8/8; coverage 1.0 |
| All-slide consistency | 8/8 PASS |
| Real render | PASS; LibreOffice→PDF and Poppler→PNG |
| Agent visual review | 8/8 current-hash previews passed |
| Native Speaker Notes / QA | Six-part notes; 8 QA topics |
| Speaking-time model | 600 seconds allocated; 194 seconds estimated; `passed_with_warnings` because allocation is not an empirical rehearsal measurement |
| Final snapshot | `2026-12-15T131900.727582+0000-50135774` |

All eight final previews were actually opened. The reviewed Figure 1 shows the source encoder/decoder schematic with an independent matching caption. Background, main BLEU result, limitation and conclusion text remained within their page regions; source footers and page numbers were visible. Earlier previews with duplicate truncated bullets, text overflow and an undersized figure were rejected and rebuilt, not counted as visual successes.

## Failure-driven corrections retained in regression

The implementation runs exposed and corrected concrete defects rather than only static issues:

- `python-pptx` placeholder width assignment created an incomplete `xfrm` and set inherited height to zero; width and original height are now written together.
- Draft claim text was duplicated as a truncated bullet; duplicate same-source bullets are no longer generated.
- Title/body fitting could calculate a smaller font without applying it; build now measures at the required default size and refuses unresolved capacity.
- Picture-placeholder insertion could fall below 200 effective DPI; placement is downscaled proportionally and rechecked.
- Whitespace-trimmed crops initially used pre-trim physical width for DPI; the calculation now uses the trimmed source region.
- PyMuPDF text extraction before rasterization changed subsequent pixels; crop replay reproduces caption lookup before rendering.
- `pdffonts` columns and zero-based visual preview indexing were corrected.
- Snapshot verification now compares logical payload paths, and restore was exercised on real files.
- Unnumbered section headings, paper-title/Methods collisions, Discussion/Conclusion priority and key null-result selection are covered by the synthetic integration fixture.

## Verification boundaries

OCR, scanned-page semantics, complex rotated/multi-panel layouts and Microsoft PowerPoint desktop rendering were not exercised by the public paper. Font and geometry checks do not replace scientific peer review. Numeric semantic annotations are Agent-reviewed records, not automatic proof of causal or clinical interpretation. Public-paper success does not imply organizer-case performance.
