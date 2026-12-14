#!/usr/bin/env python3
"""Export real PDF/PNGs, inspect every page/font/image, and run bounded repair iterations."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

import numpy as np
from PIL import Image, ImageStat
from pptx import Presentation

from common import (file_record, load_rules, read_json, record, run_cmd, setup_logging, sha256,
                    update_manifest, write_json)


def pdf_pages(pdf: Path) -> int:
    proc = run_cmd(["pdfinfo", str(pdf)], check=False)
    match = re.search(r"^Pages:\s+(\d+)", proc.stdout, re.M)
    return int(match.group(1)) if match else 0


def installed_families() -> set[str]:
    if not shutil.which("fc-list"): return set()
    proc = run_cmd(["fc-list", "-f", "%{family}\n"], check=False)
    return {part.strip().lower() for line in proc.stdout.splitlines() for part in line.split(",") if part.strip()}


def pdf_fonts(pdf: Path) -> list[str]:
    if not shutil.which("pdffonts"): return []
    proc = run_cmd(["pdffonts", str(pdf)], check=False)
    return [line.split()[0] for line in proc.stdout.splitlines()[2:] if line.split()]


def inspect_page(path: Path, number: int, slide, slide_width: int, slide_height: int, rules: dict) -> dict:
    image = Image.open(path).convert("RGB")
    gray = np.asarray(image.convert("L"), dtype=np.float32)
    foreground = float(np.mean(gray < 245))
    stddev = float(gray.std())
    issues = []
    if foreground < rules["blank_foreground_fraction"] or stddev < rules["blank_stddev"]:
        issues.append({"type": "blank-page", "severity": "FAIL"})
    band = rules["edge_band_px"]
    edge = np.concatenate([gray[:band, :].ravel(), gray[-band:, :].ravel(), gray[:, :band].ravel(), gray[:, -band:].ravel()])
    edge_ink = float(np.mean(edge < 220))
    if edge_ink > rules["edge_ink_fraction"]:
        issues.append({"type": "edge-ink", "severity": "WARN", "fraction": round(edge_ink, 5)})
    image_checks = []
    sx, sy = image.width / slide_width, image.height / slide_height
    for shape in slide.shapes:
        if str(shape.shape_type) != "PICTURE (13)": continue
        box = (max(0, int(shape.left * sx)), max(0, int(shape.top * sy)),
               min(image.width, int((shape.left + shape.width) * sx)),
               min(image.height, int((shape.top + shape.height) * sy)))
        crop = gray[box[1]:box[3], box[0]:box[2]]
        region_std = float(crop.std()) if crop.size else 0.0
        present = bool(crop.size and region_std >= rules["image_region_stddev"])
        image_checks.append({"shape": shape.name, "bbox_px": box, "stddev": round(region_std, 4),
                             "present": present})
        if not present: issues.append({"type": "image-missing", "severity": "FAIL", "shape": shape.name})
    return {"page": number, "file": path.name, "width_px": image.width, "height_px": image.height,
            "foreground_fraction": round(foreground, 6), "stddev": round(stddev, 4),
            "edge_ink_fraction": round(edge_ink, 6), "image_checks": image_checks,
            "issues": issues, "status": "FAIL" if any(i["severity"] == "FAIL" for i in issues) else
                                         ("WARN" if issues else "PASS")}


def font_report(prs: Presentation, pdf: Path, fallbacks: dict) -> dict:
    requested = set()
    for slide in prs.slides:
        for shape in slide.shapes:
            if not getattr(shape, "has_text_frame", False): continue
            for paragraph in shape.text_frame.paragraphs:
                for run in paragraph.runs:
                    if run.font.name: requested.add(run.font.name)
    installed = installed_families()
    exported = pdf_fonts(pdf)
    rows = []
    for family in sorted(requested):
        is_installed = family.lower() in installed
        exported_match = any(family.lower().replace(" ", "") in name.lower().replace(" ", "") for name in exported)
        fallback = None if is_installed else fallbacks.get(family, "system sans-serif")
        rows.append({"requested": family, "installed": is_installed, "pdf_match": exported_match,
                     "fallback": fallback, "status": "PASS" if is_installed and exported_match else "WARN"})
    return {"requested": sorted(requested), "pdf_fonts": exported, "fonts": rows,
            "fallbacks": [r for r in rows if r["fallback"]],
            "note": "Font substitutions are reported; metric compatibility of generic fallbacks is not assumed."}


def export_once(deck: Path, output: Path, work: Path, rules: dict, logger) -> dict:
    pdf = output / "deck.pdf"
    previews = output / "previews"; previews.mkdir(parents=True, exist_ok=True)
    for old in previews.glob("page-*.png"): old.unlink()
    profile = work / "libreoffice-profile"; profile.mkdir(exist_ok=True)
    run_cmd(["libreoffice", "-env:UserInstallation=file://" + str(profile), "--headless",
             "--convert-to", "pdf", "--outdir", str(output), str(deck)], logger,
            timeout=rules["timeout_seconds"])
    run_cmd(["pdftoppm", "-r", str(load_rules()["figures"]["preview_dpi"]), "-png", str(pdf), str(previews / "page")],
            logger, timeout=240)
    pages = sorted(previews.glob("page-*.png"))
    for index, path in enumerate(pages, 1):
        desired = previews / f"page-{index:02d}.png"
        if path != desired:
            if desired.exists(): desired.unlink()
            path.rename(desired)
    previews = sorted(previews.glob("page-*.png"))
    prs = Presentation(str(deck))
    page_count = pdf_pages(pdf)
    if page_count != len(prs.slides) or len(previews) != len(prs.slides):
        count_issue = {"type": "page-count", "severity": "FAIL", "pptx": len(prs.slides),
                       "pdf": page_count, "png": len(previews)}
    else: count_issue = None
    page_rows = [inspect_page(previews[i], i + 1, prs.slides[i], prs.slide_width, prs.slide_height, rules)
                 for i in range(min(len(previews), len(prs.slides)))]
    if count_issue:
        for row in page_rows: row["issues"].append(count_issue); row["status"] = "FAIL"
    fonts = font_report(prs, pdf, load_rules()["font_fallbacks"])
    fails = sum(row["status"] == "FAIL" for row in page_rows)
    warns = sum(row["status"] == "WARN" for row in page_rows) + len(fonts["fallbacks"])
    status = "FAIL" if fails or count_issue else ("WARN" if warns else "PASS")
    return {"pdf": file_record(pdf), "previews": [file_record(p) for p in previews],
            "pptx_pages": len(prs.slides), "pdf_pages": page_count, "png_pages": len(previews),
            "pages": page_rows, "fonts": fonts, "failed_pages": fails, "warning_count": warns,
            "status": status}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--deck", default="/app/output/deck.pptx")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    args = ap.parse_args()
    deck, work, output = Path(args.deck), Path(args.work), Path(args.output)
    logger = setup_logging(work, "S4-render")
    rules = load_rules()["render"]
    history, repair_records = [], []
    final = None
    for iteration in range(1, rules["max_iterations"] + 1):
        final = export_once(deck, output, work, rules, logger)
        final["iteration"] = iteration
        history.append({"iteration": iteration, "status": final["status"],
                        "failed_pages": final["failed_pages"], "warning_count": final["warning_count"]})
        if final["status"] == "PASS" or iteration >= rules["max_iterations"]: break
        repair_log = work / f"render-repair-{iteration}.json"
        # The repair script consumes the current report, then the loop re-exports changed slides.
        write_json(output / "render_report.json", final)
        proc = run_cmd([sys.executable, str(Path(__file__).with_name("repair_deck.py")), "--deck", str(deck),
                        "--render-report", str(output / "render_report.json"), "--log", str(repair_log)], logger, check=False)
        repairs = read_json(repair_log, {"repairs": []})["repairs"]
        repair_records.extend(repairs)
        if not repairs: break
    final["iterations"] = history
    final["repair_records"] = repair_records
    final["deck_sha256"] = sha256(deck)
    if repair_records:
        # Repairs change the delivered PPTX: refresh every deck-derived verification report.
        scripts = Path(__file__).resolve().parent
        commands = [
            ["verify_inheritance.py", "--deck", str(deck), "--template-json", str(work / "template.json"),
             "--output", str(output / "inheritance_report.json")],
            ["check_consistency.py", "--deck", str(deck), "--work", str(work),
             "--output", str(output / "consistency_report.json")],
            ["reconcile.py", "--deck", str(deck), "--work", str(work),
             "--output", str(output / "reconciliation_report.json")]]
        for command in commands:
            run_cmd([sys.executable, str(scripts / command[0])] + command[1:], logger, check=False)
    final["render_pass_rate"] = round(sum(p["status"] != "FAIL" for p in final["pages"]) / max(1, len(final["pages"])), 6)
    write_json(output / "render_report.json", final)
    update_manifest(work / "manifest.json", "render", {"render_report": str(output / "render_report.json"),
                    "gate4": "FAIL" if final["status"] == "FAIL" else "PASS_WITH_WARN" if final["status"] == "WARN" else "PASS"}, repair_records)
    logger.info("render status=%s pages=%s iterations=%d", final["status"], len(final["pages"]), len(history))
    return 0 if final["status"] != "FAIL" else 8


if __name__ == "__main__":
    raise SystemExit(main())
