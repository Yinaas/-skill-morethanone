"""Export real PDF/300-DPI PNG/TIFF and independently reopen each artifact.

Inputs: editable SVG, layout.json, figure_spec.json, env_summary.json.
Outputs: figures PDF/PNG/TIFF and export_report.json with measured compliance.
Dependencies: CairoSVG → rsvg-convert → Inkscape → Matplotlib; Pillow; Poppler/PyPDF.
Degradation: preserve SVG and enumerate unavailable/failed checks; never claim unverified exports.
"""
import time

from common import WORK, RunLogger, finish, read_json
import stage5_export


def main() -> int:
    started = time.monotonic()
    logger = RunLogger("export")
    stage5_export.main()
    report = read_json(WORK / "export_report.json")
    finish("export", logger, started, [WORK / "export_report.json"], {"pass": report["pass"]})
    return 0 if report["pass"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
