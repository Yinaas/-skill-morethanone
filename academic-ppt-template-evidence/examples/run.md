# Minimal local self-test — EXAMPLE ONLY

This is an interface test, not an organizer case, whiteboard, baseline, or precomputed answer. Use any lawfully obtained public research PDF and generate the PPTX template at runtime.

```bash
python3 -m pip install -r /skills/weekly-skill/requirements.txt
python3 /skills/weekly-skill/examples/run_selftest.py \
  --paper /path/to/public-paper.pdf --root /tmp/academic-ppt-selftest --slides 10
```

The script creates `/tmp/academic-ppt-selftest/input/{case.json,task.md,paper.pdf,template.pptx}`, then invokes the same pipeline used in formal runs. The template contains one clearly labeled demonstration slide; S1/S3 must retain its masters/layouts/themes but remove that demonstration content.

## Expected stage evidence and pass criteria

| Stage | Expected artifacts | Pass criterion |
|---|---|---|
| S1 | `work/manifest.json`, `paper.json`, `template.json`, rendered paper pages | Actual 15-page PDF is parsed as supplied (page count varies by chosen paper); `gate1=PASS`; layout/master/theme entries are nonempty |
| S2 | `work/outline.json` | Exactly 10 slides; each numeric bullet has a source-page anchor; no demonstration-slide claim enters the outline |
| S3 | `output/deck.pptx`, `build_log.json`, `figure_map.json` | Real layout instances; notes present; no stretched picture; changes have reasons |
| S4 | `inheritance_report.json`, `reconciliation_report.json`, `consistency_report.json`, `deck.pdf`, `previews/page-01.png` … `page-10.png`, `render_report.json` | Inheritance 10/10; no off-slide shape or font-floor violation; PDF/PPTX/PNG counts agree; no blank/missing image remains unresolved |
| S5 | `result.json`, `evidence_map.json`, `evidence_map.md`, `REPORT.md`, `page_cards.json`, `artifact_hashes.json`, `run.log` | Original example contract fields plus metrics are populated; all artifacts except self-hashes have SHA-256 records; WARN/FAIL limits are explicit |

The self-test exits zero only when the pipeline exits zero, all required files exist, and exactly 10 previews are present. For the missing-template failure case, temporarily use an input directory without a PPTX/POTX: S1 must exit nonzero, produce `result.json` with `status=failed`, and name the missing template. Do not treat that deliberate failure as a successful deck run.
