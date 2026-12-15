#!/usr/bin/env python3
"""Export real PDF/PNG artifacts in isolation, inspect every page/font and bind all hashes."""
from __future__ import annotations

import argparse
import re
import shutil
from pathlib import Path
import tempfile

import numpy as np
from PIL import Image
from pptx import Presentation

from common import file_record, load_rules, read_json, run_cmd, setup_logging, sha256, update_manifest, write_json


def pdf_page_count(pdf: Path) -> int:
    proc = run_cmd(["pdfinfo", str(pdf)], check=False)
    match = re.search(r"^Pages:\s+(\d+)", proc.stdout, re.M)
    return int(match.group(1)) if match else 0


def installed_families() -> set[str]:
    if not shutil.which("fc-list"): return set()
    proc = run_cmd(["fc-list", "-f", "%{family}\n"], check=False)
    return {part.strip().lower() for line in proc.stdout.splitlines() for part in line.split(",") if part.strip()}


def pdf_fonts(pdf: Path) -> list[dict]:
    if not shutil.which("pdffonts"): return []
    proc = run_cmd(["pdffonts", str(pdf)], check=False)
    rows = []
    for line in proc.stdout.splitlines()[2:]:
        match = re.search(r"\s+(yes|no)\s+(yes|no)\s+(yes|no)\s+\d+\s+\d+\s*$", line, re.I)
        if match:
            rows.append({"raw": line, "name": line[:match.start()].split()[0], "embedded": match.group(1).lower() == "yes",
                         "subset": match.group(2).lower() == "yes", "unicode": match.group(3).lower() == "yes"})
    return rows


def inspect_page(path: Path, number: int, slide, slide_width: int, slide_height: int, rules: dict) -> dict:
    image = Image.open(path).convert("RGB"); gray = np.asarray(image.convert("L"), dtype=np.float32)
    foreground, stddev = float(np.mean(gray < 245)), float(gray.std()); issues = []
    if foreground < rules["blank_foreground_fraction"] or stddev < rules["blank_stddev"]:
        issues.append({"type": "blank-page", "severity": "FAIL"})
    band = rules["edge_band_px"]
    edge = np.concatenate([gray[:band, :].ravel(), gray[-band:, :].ravel(), gray[:, :band].ravel(), gray[:, -band:].ravel()])
    edge_ink = float(np.mean(edge < 220))
    if edge_ink > rules["edge_ink_fraction"]: issues.append({"type": "edge-ink", "severity": "WARN", "fraction": round(edge_ink, 5)})
    image_checks = []; sx, sy = image.width / slide_width, image.height / slide_height
    for shape in slide.shapes:
        if str(shape.shape_type) != "PICTURE (13)": continue
        box = (max(0, int(shape.left * sx)), max(0, int(shape.top * sy)), min(image.width, int((shape.left + shape.width) * sx)), min(image.height, int((shape.top + shape.height) * sy)))
        crop = gray[box[1]:box[3], box[0]:box[2]]; region_std = float(crop.std()) if crop.size else 0.0
        present = bool(crop.size and region_std >= rules["image_region_stddev"])
        image_checks.append({"shape": shape.name, "bbox_px": box, "stddev": round(region_std, 4), "present": present})
        if not present: issues.append({"type": "image-missing", "severity": "FAIL", "shape": shape.name})
    return {"page": number, "file": path.name, "width_px": image.width, "height_px": image.height,
            "foreground_fraction": round(foreground, 6), "stddev": round(stddev, 4), "edge_ink_fraction": round(edge_ink, 6),
            "image_checks": image_checks, "issues": issues,
            "status": "FAIL" if any(issue["severity"] == "FAIL" for issue in issues) else "WARN" if issues else "PASS"}


def font_report(prs: Presentation, pdf: Path, fallbacks: dict, template: dict) -> dict:
    requested = set()
    for slide in prs.slides:
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                for paragraph in shape.text_frame.paragraphs:
                    for run in paragraph.runs:
                        if run.font.name: requested.add(run.font.name)
    for theme in template.get("themes", []):
        for style in ("major_fonts", "minor_fonts"):
            for script in ("latin", "ea"):
                if theme.get(style, {}).get(script): requested.add(theme[style][script])
    installed, exported = installed_families(), pdf_fonts(pdf); rows = []
    for family in sorted(requested):
        is_installed = family.lower() in installed
        exported_match = any(family.lower().replace(" ", "") in row["name"].lower().replace(" ", "") and row.get("embedded") for row in exported)
        fallback = None if is_installed and exported_match else fallbacks.get(family, "missing, substituted, or nonembedded font")
        rows.append({"requested": family, "installed": is_installed, "pdf_match": exported_match, "fallback": fallback,
                     "status": "PASS" if is_installed and exported_match else "WARN"})
    return {"requested": sorted(requested), "pdf_fonts": exported, "fonts": rows, "fallbacks": [row for row in rows if row["fallback"]],
            "note": "No Microsoft PowerPoint compatibility claim; only the recorded renderer was tested."}


def valid_reuse(report: dict, deck: Path, output: Path) -> bool:
    if report.get("deck_sha256") != sha256(deck): return False
    pdf = output / "rendered.pdf"
    if not pdf.is_file() or report.get("pdf", {}).get("sha256") != sha256(pdf): return False
    previews = sorted((output / "previews").glob("page-*.png"))
    return len(previews) == len(report.get("previews", [])) and all(sha256(path) == row["sha256"] for path, row in zip(previews, report["previews"]))


def export(deck: Path, output: Path, work: Path) -> dict:
    rules = load_rules()["render"]; template = read_json(work / "template.json")
    with tempfile.TemporaryDirectory(prefix="render-", dir=str(work)) as temporary:
        root = Path(temporary); export_dir = root / "export"; preview_dir = root / "previews"; export_dir.mkdir(); preview_dir.mkdir()
        profile = root / "lo-profile"
        version = run_cmd(["libreoffice", "--version"], check=False).stdout.strip()
        command = ["libreoffice", f"-env:UserInstallation=file://{profile}", "--headless", "--nologo", "--nodefault", "--nolockcheck", "--nofirststartwizard", "--convert-to", "pdf", "--outdir", str(export_dir), str(deck)]
        run_cmd(command, timeout=rules["timeout_seconds"])
        generated = export_dir / "deck.pdf"
        if not generated.is_file(): raise RuntimeError("LibreOffice returned without producing deck.pdf")
        run_cmd(["pdftoppm", "-r", str(load_rules()["figures"]["preview_dpi"]), "-png", str(generated), str(preview_dir / "page")], timeout=240)
        for index, path in enumerate(sorted(preview_dir.glob("page-*.png")), 1):
            target = preview_dir / f"page-{index:02d}.png"
            if path != target: path.rename(target)
        prs = Presentation(str(deck)); page_count = pdf_page_count(generated)
        previews = sorted(preview_dir.glob("page-*.png"))
        count_issue = None if page_count == len(previews) == len(prs.slides) else {"type": "page-count", "pptx": len(prs.slides), "pdf": page_count, "png": len(previews)}
        page_rows = [inspect_page(previews[index], index + 1, prs.slides[index], prs.slide_width, prs.slide_height, rules) for index in range(min(len(previews), len(prs.slides)))]
        if count_issue:
            for row in page_rows: row["issues"].append(count_issue); row["status"] = "FAIL"
        fonts = font_report(prs, generated, load_rules()["font_fallbacks"], template)
        fails = sum(row["status"] == "FAIL" for row in page_rows); warns = sum(row["status"] == "WARN" for row in page_rows) + len(fonts["fallbacks"])
        status = "FAIL" if fails or count_issue else "WARN" if warns else "PASS"
        if status == "FAIL":
            return {"deck_sha256": sha256(deck), "status": status, "pages": page_rows, "fonts": fonts, "renderer": {"version": version, "command": command}, "errors": [count_issue] if count_issue else []}
        target_pdf = output / "rendered.pdf"; target_previews = output / "previews"; target_previews.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(generated, target_pdf)
        for old in target_previews.glob("page-*.png"): old.unlink()
        for preview in previews: shutil.copyfile(preview, target_previews / preview.name)
        final_previews = sorted(target_previews.glob("page-*.png"))
        return {"deck_sha256": sha256(deck), "pdf": file_record(target_pdf, output), "previews": [file_record(path, output) for path in final_previews],
                "pptx_pages": len(prs.slides), "pdf_pages": page_count, "png_pages": len(final_previews), "pages": page_rows,
                "fonts": fonts, "failed_pages": fails, "warning_count": warns, "status": status, "errors": [],
                "render_pass_rate": round(sum(row["status"] != "FAIL" for row in page_rows) / max(1, len(page_rows)), 6),
                "renderer": {"name": "LibreOffice headless", "version": version, "command": command, "isolated_profile": True,
                             "poppler_preview_dpi": load_rules()["figures"]["preview_dpi"]},
                "compatibility_scope": "Actual LibreOffice export only; Microsoft PowerPoint was not tested."}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--deck", default="/app/output/deck.pptx"); parser.add_argument("--work", default="/app/work")
    parser.add_argument("--output", default="/app/output"); parser.add_argument("--reuse-render", action="store_true")
    args = parser.parse_args()
    deck, work, output = Path(args.deck), Path(args.work), Path(args.output); logger = setup_logging(work, "render")
    previous = read_json(output / "render_report.json", {})
    if args.reuse_render:
        if not valid_reuse(previous, deck, output):
            logger.error("Requested render reuse failed current deck/PDF/PNG hash validation.")
            write_json(output / "render_report.json", {"status": "FAIL", "reused": False, "errors": [{"code": "STALE_RENDER_REUSE", "detail": "Current deck/PDF/PNG hashes do not match the prior render report."}]})
            return 3
        final = previous; reused = True
    else:
        final = export(deck, output, work); reused = False
    final["reused"] = reused
    write_json(output / "render_report.json", final)
    update_manifest(work / "manifest.json", "render", {"render_status": final["status"], "deck_sha256": sha256(deck)})
    logger.info("render status=%s reused=%s", final["status"], reused)
    return 0 if final["status"] != "FAIL" else 8


if __name__ == "__main__":
    raise SystemExit(main())
