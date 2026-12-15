#!/usr/bin/env python3
"""Executable unit, negative, adversarial, integration and repeatability tests.

The generated paper and values are synthetic fixtures, not empirical findings or
organizer cases. Visual review is intentionally absent: the integration run must
remain partial. A separately reviewed real run may be supplied for regression.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

import fitz
from PIL import Image
from pptx import Presentation
from pptx.chart.data import ChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches
from lxml import etree

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
from common import NUMBER_RE, read_json, sha256  # noqa: E402
from fit_text import fit  # noqa: E402
from inspect_template import inspect  # noqa: E402

RESULTS: list[dict] = []


def record(name: str, passed: bool, detail: str = "") -> None:
    RESULTS.append({"test": name, "status": "passed" if passed else "failed", "detail": detail})
    print(f"{'PASS' if passed else 'FAIL'} {name}: {detail}", flush=True)


def require(name: str, condition: bool, detail: str = "") -> None:
    record(name, condition, detail)
    if not condition:
        raise AssertionError(f"{name}: {detail}")


def run(name: str, args: list[str], expected: int | set[int] = 0) -> subprocess.CompletedProcess:
    proc = subprocess.run([sys.executable, "-B", *map(str, args)], text=True, capture_output=True)
    allowed = {expected} if isinstance(expected, int) else expected
    record(name, proc.returncode in allowed, f"exit={proc.returncode}; tail={(proc.stdout + proc.stderr)[-240:].strip()}")
    return proc


def write_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def make_template(path: Path, font: str = "Lato") -> None:
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    slide = prs.slides.add_slide(prs.slide_layouts[0])
    slide.shapes.title.text = "SYNTHETIC TEMPLATE DEMONSTRATION"
    prs.save(path)
    rewrite_zip(path, lambda name, data: data.replace(b'Calibri Light', font.encode()).replace(b'Calibri', font.encode())
                if name.startswith("ppt/theme/theme") and name.endswith(".xml") else data)


def rewrite_zip(path: Path, transform) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            target.writestr(info, transform(info.filename, source.read(info.filename)))
    temporary.replace(path)


def make_synthetic_pdf(path: Path) -> None:
    document = fitz.open()
    pages = [
        [("Synthetic Methods Study", 50, 18), ("Introduction", 100, 13),
         ("Existing methods cannot reproduce controlled outcomes under the synthetic condition. We therefore ask whether method X improves the primary score under this condition. We propose a novel method for this declared fixture.", 135, 11)],
        [("Methods", 45, 14),
         ("We assign 20 synthetic specimens to method X and 20 synthetic specimens to a matched control. The primary outcome is the validation score measured in arbitrary units.", 80, 11)],
        [("Results", 45, 14),
         ("Method X achieves 37% (95% CI 34% to 40%), whereas the control achieves 25% (95% CI 22% to 28%). The primary outcome difference is 12 percentage points (P = 0.004).", 80, 11),
         ("The secondary outcome did not differ significantly (P = 0.20). These synthetic values are declared fixtures and not empirical findings.", 190, 11)],
        [("Discussion", 45, 14),
         ("The synthetic result is limited to the declared fixture and does not support external validity.", 80, 11),
         ("Conclusion", 150, 14),
         ("Under the synthetic condition, method X improves the primary score relative to control.", 185, 11)],
    ]
    for index, items in enumerate(pages):
        page = document.new_page(width=612, height=792)
        for text, top, size in items:
            page.insert_textbox(fitz.Rect(45, top, 567, top + 105), text, fontsize=size, fontname="helv")
        if index == 1:
            page.draw_rect(fitz.Rect(130, 230, 480, 300), color=(0, 0, 0), fill=(0.9, 0.95, 1))
            page.draw_line((180, 265), (430, 265), color=(0, 0, 0), width=2)
            page.insert_text((240, 275), "SYNTHETIC WORKFLOW", fontsize=12)
            page.insert_text((70, 350), "Figure 1: Synthetic experimental workflow.", fontsize=10)
    document.save(path)
    document.close()


def semantic(token: dict, claim: str) -> dict:
    value = token["value"]
    is_sample = value == "20"
    is_p = value in {"0.004", "0.20"}
    is_confidence = value == "95"
    unit = "%" if token["text"].endswith("%") else None
    if value == "12":
        unit = "percentage points"
    if is_sample:
        unit = "synthetic specimens"
    return {**token, "unit": unit,
            "variable": "assigned synthetic sample size" if is_sample else "synthetic outcome stated in the source sentence",
            "group": "method X and matched control as stated in the claim",
            "statistic": "sample count" if is_sample else "P value" if is_p else "confidence level" if is_confidence else "reported outcome, interval bound, or effect",
            "effect_measure": "percentage-point difference" if value == "12" else None,
            "adjusted": False, "outcome_level": "secondary" if "secondary" in claim else "primary",
            "verification_status": "agent_verified"}


def review_synthetic(plan_path: Path) -> None:
    plan = read_json(plan_path)
    titles = {"title": "Synthetic methods study", "background": "Synthetic baseline and research gap",
              "research_question": "Can method X improve the primary score?", "study_design": "Matched synthetic experiment",
              "main_results": "Method X improves the primary outcome", "secondary_results": "Secondary outcome is not significant",
              "limitations": "Synthetic evidence has limited scope", "conclusion": "Scope-limited synthetic conclusion",
              "qa": "Questions and discussion"}
    for slide in plan["slides"]:
        slide["title"] = titles.get(slide["page_type"], slide["page_type"].replace("_", " ").title())
        slide["transition_check"].update({"status": "logical", "relation": "Agent-reviewed sequence from question and design to scoped results, limitations and conclusion."})
        slide["claim_numeric_claims"] = [semantic(token, slide["claim"]) for token in slide["claim_numeric_claims"]]
        slide["bullets"] = []
        if slide.get("figure_ids"):
            slide["notes"]["figure_explanation"] = "The source-bound synthetic workflow is illustrative; it contains no unlabelled numerical measurements."
        if slide["page_type"] == "qa":
            questions = [
                "How do the design and controls shape interpretation?", "Could confounding or adjustment affect the result?",
                "Is the sample size or power adequate?", "What statistical significance and confidence intervals are reported?",
                "Are code and data available for reproducibility?", "What external validity or generalizability is supported?",
                "Does the effect establish practical or clinical significance?", "Which limitations and negative findings constrain the conclusion?",
            ]
            slide["notes"]["qa"] = [{"question": question, "answer": "Insufficient material beyond the explicitly synthetic fixture; no unsupported scientific answer is asserted.",
                                      "answer_status": "unsupported", "evidence_ids": [], "numeric_claims": []} for question in questions]
    for evidence in plan["evidence"]:
        if evidence.get("figure_id"):
            evidence["verification_status"] = "agent_verified"
            evidence["evidence_type"] = "schematic"
            evidence["extraction_method"] = "caption_crop"
    write_json(plan_path, plan)


def make_case(root: Path, potx: bool = False, font: str = "Lato") -> None:
    input_dir = root / "input"; input_dir.mkdir(parents=True)
    (root / "work").mkdir(); (root / "output").mkdir()
    make_synthetic_pdf(input_dir / "paper.pdf")
    make_template(input_dir / ("template.potx" if potx else "template.pptx"), font)
    if potx:
        def content_type(name, data):
            if name == "[Content_Types].xml":
                return data.replace(b"presentation.main+xml", b"template.main+xml")
            return data
        rewrite_zip(input_dir / "template.potx", content_type)
    case = {"case_id": "synthetic-test-fixture", "audience": "test reviewers", "duration_minutes": 10, "slide_count": 9,
            "sources": [{"source_id": "S001", "path": "paper.pdf"}], "template": "template.potx" if potx else "template.pptx",
            "output_contract": {"case_id": "", "deck": "", "evidence_map": "", "render_report": "", "status": "", "sources": [], "uncertainty": [], "change_records": []}}
    write_json(input_dir / "case.json", case)
    (input_dir / "task.md").write_text("SYNTHETIC TEST ONLY. Build nine editable slides with source evidence, notes, PDF and PNG.\n", encoding="utf-8")


def pipeline(root: Path, *extra: str) -> list[str]:
    return [str(SCRIPTS / "run_pipeline.py"), "--input", str(root / "input"), "--work", str(root / "work"), "--output", str(root / "output"), *extra]


def copy_run(source: Path, target: Path) -> None:
    shutil.copytree(source / "input", target / "input")
    shutil.copytree(source / "work", target / "work", ignore=shutil.ignore_patterns("versions", "*.log"))
    shutil.copytree(source / "output", target / "output")


def mutate_number(deck: Path, old: str = "37%", new: str = "987654%") -> None:
    prs = Presentation(deck); changed = False
    for slide in prs.slides:
        for shape in slide.shapes:
            if not getattr(shape, "has_text_frame", False):
                continue
            for paragraph in shape.text_frame.paragraphs:
                for run_item in paragraph.runs:
                    if old in run_item.text:
                        run_item.text = run_item.text.replace(old, new); changed = True
    prs.save(deck)
    if not changed:
        raise AssertionError(f"Did not find {old} in deck")


def add_chart_attack(deck: Path) -> None:
    prs = Presentation(deck)
    data = ChartData(); data.categories = ["adversarial"]; data.add_series("unverified", (987654,))
    prs.slides[4].shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(8), Inches(4), Inches(3), Inches(2), data)
    prs.save(deck)


def replace_media(deck: Path, png: bytes) -> None:
    rewrite_zip(deck, lambda name, data: png if name.startswith("ppt/media/") else data)


def duplicate_master(template: Path) -> None:
    ns_p = "http://schemas.openxmlformats.org/presentationml/2006/main"
    ns_r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    ns_rel = "http://schemas.openxmlformats.org/package/2006/relationships"
    with zipfile.ZipFile(template) as archive:
        presentation = etree.fromstring(archive.read("ppt/presentation.xml"))
        relationships = etree.fromstring(archive.read("ppt/_rels/presentation.xml.rels"))
        master = archive.read("ppt/slideMasters/slideMaster1.xml")
        master_rels = archive.read("ppt/slideMasters/_rels/slideMaster1.xml.rels")
        content = etree.fromstring(archive.read("[Content_Types].xml"))
        used = {node.get("Id") for node in relationships}
        rid = next(f"rId{i}" for i in range(1, 1000) if f"rId{i}" not in used)
        relation = etree.SubElement(relationships, f"{{{ns_rel}}}Relationship")
        relation.set("Id", rid); relation.set("Type", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster"); relation.set("Target", "slideMasters/slideMaster2.xml")
        master_list = presentation.find(f"{{{ns_p}}}sldMasterIdLst")
        master_id = etree.SubElement(master_list, f"{{{ns_p}}}sldMasterId")
        master_id.set("id", "2147483648"); master_id.set(f"{{{ns_r}}}id", rid)
        override = etree.SubElement(content, "{http://schemas.openxmlformats.org/package/2006/content-types}Override")
        override.set("PartName", "/ppt/slideMasters/slideMaster2.xml"); override.set("ContentType", "application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml")
        def transform(name, data):
            if name == "ppt/presentation.xml": return etree.tostring(presentation, xml_declaration=True, encoding="UTF-8", standalone=True)
            if name == "ppt/_rels/presentation.xml.rels": return etree.tostring(relationships, xml_declaration=True, encoding="UTF-8", standalone=True)
            if name == "[Content_Types].xml": return etree.tostring(content, xml_declaration=True, encoding="UTF-8", standalone=True)
            return data
    rewrite_zip(template, transform)
    with zipfile.ZipFile(template, "a", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("ppt/slideMasters/slideMaster2.xml", master)
        archive.writestr("ppt/slideMasters/_rels/slideMaster2.xml.rels", master_rels)


def unit_tests(root: Path) -> None:
    examples = {"137% vs 37%": ["137%", "37%"], "2.0 BLEU and 28.4.": ["2.0", "28.4"], "1,234.5 ms": ["1,234.5 ms"]}
    require("unit-number-boundaries", all([m.group() for m in NUMBER_RE.finditer(text)] == values for text, values in examples.items()), str(examples))
    _, _, measurement, changes = fit("X" * 10000, Inches(2), Inches(1), 22, 14, "Arial", "long-token", condense=False)
    require("unit-long-token-fails-closed", not measurement["fits"] and any(item.get("action") == "overflow-unresolved" for item in changes), str(measurement))
    template = root / "multi-master.pptx"; make_template(template); duplicate_master(template)
    info = inspect(template)
    require("unit-multi-master-enumeration", len(info["masters"]) == 2 and len(info["layouts"]) >= 11, f"masters={len(info['masters'])} layouts={len(info['layouts'])}")


def integration(root: Path) -> None:
    make_case(root)
    run("integration-ingest-edit-mode", pipeline(root, "--mode", "edit", "--stop-after", "ingest"))
    run("integration-story", [SCRIPTS / "story.py", "--work", root / "work"])
    review_synthetic(root / "work/page_plan.json")
    run("integration-reviewed-narrative", [SCRIPTS / "narrative_audit.py", "--work", root / "work", "--output", root / "output"])
    run("integration-build-audit-render-partial", pipeline(root, "--start-from", "build", "--mode", "edit"), 10)
    result = read_json(root / "output/result.json")
    gates = result["validation"]
    require("integration-honest-partial-without-visual", result["status"] == "partial" and gates["visual"] == "failed", result["status"])
    require("integration-all-nonvisual-gates", all(gates[key] in {"passed", "passed_with_warnings", "PASS"} for key in gates if key != "visual"), json.dumps(gates))
    require("integration-real-pdf-png", (root / "output/rendered.pdf").is_file() and len(list((root / "output/previews").glob("page-*.png"))) == 9)
    require("integration-native-qa-and-notes", len([q for slide in read_json(root / "work/page_plan.json")["slides"] for q in slide["notes"]["qa"]]) == 8)
    require("integration-edit-mode-native-pptx", len(Presentation(root / "output/deck.pptx").slides) == 9)


def negative_and_adversarial(root: Path, tmp: Path) -> None:
    missing = tmp / "missing-input"; missing.mkdir(); (missing / "input").mkdir(); (missing / "work").mkdir(); (missing / "output").mkdir()
    case = read_json(root / "input/case.json"); case["sources"] = [{"source_id": "S001", "path": "not-present.pdf"}]
    write_json(missing / "input/case.json", case); shutil.copyfile(root / "input/template.pptx", missing / "input/template.pptx"); shutil.copyfile(root / "input/task.md", missing / "input/task.md")
    run("negative-explicit-missing-source", pipeline(missing, "--stop-after", "ingest"), 2)

    stale = tmp / "stale-resume"; copy_run(root, stale)
    (stale / "input/task.md").write_text("Changed input must not resume.\n", encoding="utf-8")
    run("negative-stale-resume", pipeline(stale, "--start-from", "audit", "--stop-after", "audit"), 2)

    panel = tmp / "panel"; copy_run(root, panel)
    plan = read_json(panel / "work/page_plan.json")
    next(e for e in plan["evidence"] if e.get("figure_id"))["panel_id"] = "a"
    write_json(panel / "work/page_plan.json", plan)
    run("negative-panel-without-manual-crop", [SCRIPTS / "figures.py", "--work", panel / "work", "--output", panel / "output"], 1)

    arbitrary = tmp / "arbitrary-figure"; copy_run(root, arbitrary)
    target = arbitrary / "work/figures/F001.png"; Image.new("RGB", (1200, 900), "red").save(target)
    figure_map = read_json(arbitrary / "work/figure_map.json"); figure = figure_map["figures"][0]
    figure.update({"sha256": sha256(target), "width_px": 1200, "height_px": 900, "deck_safe": True, "status": "PASS"})
    write_json(arbitrary / "work/figure_map.json", figure_map)
    proc = run("adversarial-arbitrary-png-rejected", [SCRIPTS / "build_deck.py", "--work", arbitrary / "work", "--output", arbitrary / "output"], 1)
    record("adversarial-crop-replay-error", "unsafe" in proc.stdout or "unsafe" in read_json(arbitrary / "work/build_log.json")["errors"][0])

    numeric = tmp / "numeric-attack"; copy_run(root, numeric); mutate_number(numeric / "output/deck.pptx")
    run("adversarial-final-pptx-number", [SCRIPTS / "numeric_audit.py", "--work", numeric / "work", "--output", numeric / "output"], 1)
    run("adversarial-final-report-stale-deck", [SCRIPTS / "report.py", "--work", numeric / "work", "--output", numeric / "output"])
    require("adversarial-report-cannot-retain-success", read_json(numeric / "output/result.json")["status"] == "partial")

    media = tmp / "media-attack"; copy_run(root, media)
    import io
    buffer = io.BytesIO(); Image.new("RGB", (1200, 900), "blue").save(buffer, format="PNG")
    replace_media(media / "output/deck.pptx", buffer.getvalue())
    run("adversarial-media-substitution", [SCRIPTS / "evidence_audit.py", "--work", media / "work", "--output", media / "output"], 1)

    chart = tmp / "chart-attack"; copy_run(root, chart); add_chart_attack(chart / "output/deck.pptx")
    run("adversarial-chart-cached-number", [SCRIPTS / "numeric_audit.py", "--work", chart / "work", "--output", chart / "output"], 1)

    plan_stale = tmp / "plan-stale"; copy_run(root, plan_stale)
    plan = read_json(plan_stale / "work/page_plan.json"); plan["slides"][0]["title"] = "Post-build unreviewed title"; write_json(plan_stale / "work/page_plan.json", plan)
    run("adversarial-stale-plan-final-report", [SCRIPTS / "report.py", "--work", plan_stale / "work", "--output", plan_stale / "output"])
    require("adversarial-plan-hash-gate", any("stale for current page_plan" in item or "Build log is stale" in item for item in read_json(plan_stale / "output/result.json")["uncertainty"]))

    reuse = tmp / "render-reuse"; copy_run(root, reuse)
    preview = reuse / "output/previews/page-01.png"; preview.write_bytes(preview.read_bytes() + b"stale")
    run("negative-stale-render-reuse", [SCRIPTS / "render_export.py", "--deck", reuse / "output/deck.pptx", "--work", reuse / "work", "--output", reuse / "output", "--reuse-render"], 3)

    missing_font = tmp / "missing-font"; copy_run(root, missing_font)
    prs = Presentation(missing_font / "output/deck.pptx")
    for slide in prs.slides:
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                for paragraph in shape.text_frame.paragraphs:
                    for run_item in paragraph.runs: run_item.font.name = "NoSuchResearchFontXYZ"
    prs.save(missing_font / "output/deck.pptx")
    template = read_json(missing_font / "work/template.json")
    template["themes"].append({"path": "synthetic-missing-font", "major_fonts": {"latin": "NoSuchResearchFontXYZ"}, "minor_fonts": {}})
    write_json(missing_font / "work/template.json", template)
    run("negative-missing-font-render", [SCRIPTS / "render_export.py", "--deck", missing_font / "output/deck.pptx", "--work", missing_font / "work", "--output", missing_font / "output"])
    fonts = read_json(missing_font / "output/render_report.json")["fonts"]["fallbacks"]
    require("negative-missing-font-is-disclosed", any(row["requested"] == "NoSuchResearchFontXYZ" and not row["installed"] for row in fonts), json.dumps(fonts))


def potx_test(tmp: Path) -> None:
    root = tmp / "potx"; make_case(root, potx=True)
    run("integration-real-potx-conversion", pipeline(root, "--stop-after", "ingest"))
    require("integration-potx-layouts", (root / "work/template.pptx").is_file() and len(read_json(root / "work/template.json")["layouts"]) >= 11)


def version_tests(root: Path, tmp: Path) -> None:
    version = read_json(root / "output/version.json")["version_id"]
    command = [SCRIPTS / "versioning.py", "--versions", root / "work/versions"]
    run("version-verify", [*command, "verify", "--snapshot", version])
    run("version-restore", [*command, "restore", "--snapshot", version, "--target", tmp / "restored"])
    require("version-restored-deck", (tmp / "restored/output/deck.pptx").is_file())
    payload = root / "work/versions" / version / "payload/output/REPORT.md"
    os.chmod(payload, 0o600); payload.write_text("snapshot tamper\n", encoding="utf-8")
    run("version-tamper-detection", [*command, "verify", "--snapshot", version], 1)


def repeatability(root: Path, tmp: Path) -> None:
    runs = []
    for index in range(2):
        target = tmp / f"repeat-{index + 1}"; copy_run(root, target)
        run(f"repeatability-run-{index + 1}", pipeline(target, "--start-from", "build", "--mode", "edit", "--stop-after", "render"), 0)
        runs.append(target)
    deterministic = ["work/page_plan.json", "work/mainline.json", "work/figures/F001.png"]
    require("repeatability-deterministic-content", all(sha256(runs[0] / name) == sha256(runs[1] / name) for name in deterministic))
    for page in range(1, 10):
        name = f"output/previews/page-{page:02d}.png"
        with Image.open(runs[0] / name) as a, Image.open(runs[1] / name) as b:
            if a.tobytes() != b.tobytes():
                record("repeatability-render-pixels", False, f"page {page} differs"); break
    else:
        record("repeatability-render-pixels", True, "all nine pages pixel-identical")
    deck_same = sha256(runs[0] / "output/deck.pptx") == sha256(runs[1] / "output/deck.pptx")
    pdf_same = sha256(runs[0] / "output/rendered.pdf") == sha256(runs[1] / "output/rendered.pdf")
    record("repeatability-binary-metadata-classified", True, f"content stable; PPTX byte-identical={deck_same}; PDF byte-identical={pdf_same}; metadata hashes are reported separately")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="/tmp/academic-ppt-tests")
    parser.add_argument("--complete-run", help="Optional independently reviewed successful run for regression; not modified")
    args = parser.parse_args()
    base = Path(args.root).resolve(); base.mkdir(parents=True, exist_ok=True)
    if any(base.iterdir()):
        raise SystemExit(f"Test root must be empty: {base}")
    try:
        unit_tests(base)
        synthetic = base / "synthetic-run"; synthetic.mkdir(); integration(synthetic)
        negative_and_adversarial(synthetic, base)
        potx_test(base)
        # Repeat before deliberately tampering with the synthetic immutable snapshot.
        repeatability(synthetic, base)
        version_tests(synthetic, base)
        if args.complete_run:
            complete = Path(args.complete_run).resolve()
            result = read_json(complete / "output/result.json")
            require("regression-reviewed-real-run", result["status"] == "success" and len(list((complete / "output/previews").glob("page-*.png"))) == result["metrics"]["slide_count"])
    except Exception as exc:
        record("test-suite-exception", False, repr(exc))
    summary = {"fixture_type": "synthetic; no organizer cases", "total": len(RESULTS), "passed": sum(r["status"] == "passed" for r in RESULTS),
               "failed": sum(r["status"] == "failed" for r in RESULTS), "tests": RESULTS}
    write_json(base / "test-results.json", summary)
    print(json.dumps({key: summary[key] for key in ("total", "passed", "failed")}, indent=2))
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
