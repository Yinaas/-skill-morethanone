#!/usr/bin/env python3
"""EXAMPLE ONLY: generate a template and run any supplied public research PDF end to end."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from pptx import Presentation
from pptx.util import Inches


def make_template(path: Path) -> None:
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    # Demonstration slide proves that ingestion keeps layouts but removes template demo content.
    slide = prs.slides.add_slide(prs.slide_layouts[0])
    slide.shapes.title.text = "TEMPLATE DEMONSTRATION — NOT RESEARCH CONTENT"
    prs.save(path)
    tmp = path.with_suffix(".tmp")
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename.startswith("ppt/theme/theme") and info.filename.endswith(".xml"):
                text = data.decode("utf-8")
                text = text.replace('typeface="Calibri Light"', 'typeface="Lato"')
                text = text.replace('typeface="Calibri"', 'typeface="Lato"')
                data = text.encode("utf-8")
            dst.writestr(info, data)
    tmp.replace(path)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--paper", required=True, help="Local public paper PDF; not bundled with this Skill")
    ap.add_argument("--root", default="/tmp/academic-ppt-selftest")
    ap.add_argument("--slides", type=int, default=10)
    args = ap.parse_args()
    root = Path(args.root).resolve()
    input_dir, work, output = root / "input", root / "work", root / "output"
    input_dir.mkdir(parents=True, exist_ok=True); work.mkdir(exist_ok=True); output.mkdir(exist_ok=True)
    shutil.copyfile(args.paper, input_dir / "paper.pdf")
    make_template(input_dir / "template.pptx")
    case = {"case_id": "example-public-paper", "audience": "interdisciplinary researchers",
            "duration_minutes": 10, "slide_count": args.slides,
            "output_contract": {"case_id": "", "deck": "", "evidence_map": "", "render_report": "",
                                "status": "", "sources": [], "uncertainty": [], "change_records": []}}
    (input_dir / "case.json").write_text(json.dumps(case, indent=2), encoding="utf-8")
    (input_dir / "task.md").write_text(
        f"EXAMPLE ONLY. Create an editable {args.slides}-slide, 10-minute academic presentation. "
        "Use template.pptx; preserve all source numbers and uncertainty; render PDF and PNG previews.\n", encoding="utf-8")
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    cmd = [sys.executable, str(scripts / "run_pipeline.py"), "--input", str(input_dir),
           "--work", str(work), "--output", str(output)]
    proc = subprocess.run(cmd, check=False)
    expected = ["result.json", "deck.pptx", "deck.pdf", "REPORT.md", "evidence_map.json",
                "render_report.json", "inheritance_report.json", "reconciliation_report.json",
                "consistency_report.json", "run.log"]
    missing = [name for name in expected if not (output / name).exists()]
    previews = list((output / "previews").glob("page-*.png"))
    result = json.loads((output / "result.json").read_text(encoding="utf-8")) if (output / "result.json").exists() else {}
    print(json.dumps({"pipeline_exit": proc.returncode, "missing": missing, "preview_pages": len(previews),
                      "status": result.get("status"), "metrics": result.get("metrics"),
                      "stage_gates": {"S1": "inputs+template", "S2": "page count+anchors",
                                      "S3": "inheritance report", "S4": "no unresolved FAIL",
                                      "S5": "contract+hashes+page cards"}}, indent=2))
    return 1 if missing or len(previews) != args.slides or proc.returncode != 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
