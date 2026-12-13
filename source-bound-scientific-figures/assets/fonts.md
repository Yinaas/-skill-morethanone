# Font discovery and CJK fallback

No font binary is bundled in this UTF-8 text-only Skill. Font availability is discovered at runtime through Matplotlib's font manager and `fc-list`; the selected family names and paths are recorded in `font_report.json` and `mapping.json`. Font licensing and installation are therefore inherited from the execution environment's font packages.

## Fallback order

For `language: zh` or `auto`, the deterministic preference list is:

1. Noto Sans CJK SC
2. Noto Sans CJK JP
3. Source Han Sans SC / Source Han Sans CN
4. WenQuanYi Zen Hei / WenQuanYi Micro Hei
5. Microsoft YaHei / SimHei
6. PingFang SC / Hiragino Sans GB
7. Arial Unicode MS
8. DejaVu Sans

For English, the chain is Arial, Helvetica, Liberation Sans, Nimbus Sans, then DejaVu Sans. Only installed families are selected. Matplotlib receives the ordered family list, and SVG uses `svg.fonttype: none` so labels remain editable text.

## Glyph check

`style.py` uses fontTools' actual cmap tables when available. It removes characters covered by each successive font and reports any characters left uncovered. This detects a missing glyph before export; it does not claim that a missing-glyph box is acceptable. If fontTools is unavailable, the report states that cmap coverage is unavailable rather than asserting full coverage.

Run discovery directly:

```bash
python3 /skills/weekly-skill/scripts/style.py fonts \
  --language zh --text-file /app/work/labels.txt --output /app/work/font_report.json
```

The command returns status 2 if requested characters remain uncovered. Select another installed font or use the environment's `font-discovery` resource, rerender, and rerun validation. Do not replace Chinese scientific labels with transliteration to conceal font failure. PDF font embedding is independently inspected with `pdffonts` when available.

The bundled self-test renders a real Chinese toy chart and verifies that the selected chain covers its characters, Chinese labels remain live SVG text, and all six checkpoints pass.
