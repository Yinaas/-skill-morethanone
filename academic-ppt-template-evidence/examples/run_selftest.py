#!/usr/bin/env python3
"""Two-phase public-paper example; it never substitutes automation for Agent review.

Phase 1 creates real inputs and a reviewable mainline/page plan. The Agent must
then inspect the PDF, edit both JSON files, complete numeric/figure/QA semantics,
and write preview-bound visual_input.json. Phase 2 executes all final gates.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

from pptx import Presentation
from pptx.util import Inches


def make_template(path: Path) -> None:
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    slide = prs.slides.add_slide(prs.slide_layouts[0])
    slide.shapes.title.text = "TEMPLATE DEMONSTRATION — NOT RESEARCH CONTENT"
    prs.save(path)
    temporary = path.with_suffix(".tmp")
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            data = source.read(info.filename)
            if info.filename.startswith("ppt/theme/theme") and info.filename.endswith(".xml"):
                data = data.decode("utf-8").replace('typeface="Calibri Light"', 'typeface="Lato"').replace('typeface="Calibri"', 'typeface="Lato"').encode("utf-8")
            target.writestr(info, data)
    temporary.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--paper", required=True, help="Local public research PDF; never bundled")
    parser.add_argument("--root", default="/tmp/academic-ppt-selftest")
    parser.add_argument("--slides", type=int, default=8)
    parser.add_argument("--phase", choices=["draft", "final"], default="draft")
    parser.add_argument("--visual-review", help="Agent-written review JSON required for final success")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    input_dir, work, output = root / "input", root / "work", root / "output"
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    pipeline = [sys.executable, "-B", str(scripts / "run_pipeline.py"), "--input", str(input_dir), "--work", str(work), "--output", str(output)]

    if args.phase == "draft":
        if root.exists() and any(root.iterdir()):
            parser.error(f"Draft root must be empty: {root}")
        input_dir.mkdir(parents=True); work.mkdir(); output.mkdir()
        shutil.copyfile(args.paper, input_dir / "paper.pdf")
        make_template(input_dir / "template.pptx")
        case = {"case_id": "example-public-paper", "audience": "interdisciplinary researchers", "duration_minutes": 10, "slide_count": args.slides,
                "sources": [{"source_id": "S001", "path": "paper.pdf"}], "template": "template.pptx",
                "output_contract": {"case_id": "", "deck": "", "evidence_map": "", "render_report": "", "status": "", "sources": [], "uncertainty": [], "change_records": []}}
        (input_dir / "case.json").write_text(json.dumps(case, indent=2), encoding="utf-8")
        (input_dir / "task.md").write_text(f"EXAMPLE ONLY. Create an editable {args.slides}-slide, 10-minute academic presentation with real PDF/PNG and native notes.\n", encoding="utf-8")
        proc = subprocess.run(pipeline + ["--stop-after", "plan"], check=False)
        # Unresolved draft transitions intentionally produce exit 10.
        if proc.returncode not in {0, 10}:
            return proc.returncode
        print(json.dumps({"phase": "draft_complete", "next": ["Inspect paper.json and source PDF", "Review mainline.json and page_plan.json", "Run narrative_audit.py", "Complete build/render, inspect every PNG, write visual_input.json", "Rerun with --phase final --visual-review /app/work/visual_input.json"]}, indent=2))
        return 0

    if not (work / "mainline.json").is_file() or not (work / "page_plan.json").is_file():
        parser.error("Run the draft phase and review both planning files first.")
    narrative = subprocess.run([sys.executable, "-B", str(scripts / "narrative_audit.py"), "--work", str(work), "--output", str(output)], check=False)
    if narrative.returncode:
        return narrative.returncode
    command = pipeline + ["--start-from", "build"]
    if args.visual_review:
        command += ["--visual-review", args.visual_review]
    proc = subprocess.run(command, check=False)
    expected = ["result.json", "deck.pptx", "rendered.pdf", "REPORT.md", "evidence_map.json", "numeric_audit.json", "editable_object_audit.json",
                "render_report.json", "inheritance_report.json", "consistency_report.json", "manifest.json", "artifact_hashes.json", "version.json"]
    missing = [name for name in expected if not (output / name).exists()]
    previews = list((output / "previews").glob("page-*.png"))
    result = json.loads((output / "result.json").read_text(encoding="utf-8")) if (output / "result.json").exists() else {}
    print(json.dumps({"pipeline_exit": proc.returncode, "missing": missing, "preview_pages": len(previews), "status": result.get("status"), "metrics": result.get("metrics")}, indent=2))
    return 1 if missing or len(previews) != args.slides or proc.returncode != 0 or result.get("status") != "success" else 0


if __name__ == "__main__":
    raise SystemExit(main())
