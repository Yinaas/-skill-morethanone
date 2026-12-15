"""Stage 5: export SVG to requested PDF/PNG/TIFF/EPS and run compliance gates.

Inputs: editable SVG, figure_spec.json, layout.json, env_summary.json.
Outputs: vector PDF/EPS, true raster PNG/TIFF, and export_report.json.
Dependencies: CairoSVG/rsvg-convert/Inkscape, then Matplotlib layout backend; Pillow for DPI/TIFF; optional Poppler.
Degradation: every backend is recorded; missing all backends retains SVG and returns a failed export report.
"""
from __future__ import annotations

import json
import math
import os
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from common import (OUTPUT, WORK, RunLogger, command_string, copy_incremental, finish,
                    normalize_space, read_json, slug, write_json)

from common import resume_skip

STAGE = "5_export"


def export_with_renderer(svg: Path, target: Path, fmt: str, width_px: int, height_px: int,
                         env: dict[str, Any], logger: RunLogger, layout: dict | None = None,
                         spec: dict | None = None, dpi: int = 300) -> tuple[bool, str]:
    errors = []
    if fmt in {"pdf", "png"} and env["modules"].get("cairosvg"):
        try:
            import cairosvg
            logger.record("export_command", command=f"cairosvg.svg2{fmt}(url={svg},write_to={target})")
            if fmt == "pdf":
                cairosvg.svg2pdf(url=str(svg), write_to=str(target))
            else:
                cairosvg.svg2png(url=str(svg), write_to=str(target), output_width=width_px, output_height=height_px)
            return target.is_file() and target.stat().st_size > 0, "cairosvg"
        except Exception as exc:
            errors.append(f"cairosvg: {type(exc).__name__}: {exc}")
            logger.record("export_failed", exit_code=1, decision="try rsvg-convert", details=errors[-1])
    tool = env["tools"].get("rsvg-convert")
    if tool and fmt in {"pdf", "png"}:
        if fmt == "pdf":
            argv = [tool, "-f", "pdf", "-o", str(target), str(svg)]
        else:
            argv = [tool, "-w", str(width_px), "-h", str(height_px), "-o", str(target), str(svg)]
        result = logger.command(argv, timeout=120)
        if result.returncode == 0 and target.is_file() and target.stat().st_size > 0:
            return True, "rsvg-convert"
        errors.append("rsvg-convert: " + result.stderr.strip())
    tool = env["tools"].get("inkscape")
    if tool:
        export_type = fmt
        argv = [tool, str(svg), f"--export-type={export_type}", f"--export-filename={target}"]
        if fmt == "png":
            argv.extend([f"--export-width={width_px}", f"--export-height={height_px}"])
        result = logger.command(argv, timeout=120)
        if result.returncode == 0 and target.is_file() and target.stat().st_size > 0:
            return True, "inkscape"
        errors.append("inkscape: " + result.stderr.strip())
    if env["modules"].get("matplotlib") and layout is not None and spec is not None:
        from matplotlib_backend import render_layout
        try:
            render_layout(layout, spec, target, fmt, width_px, height_px, dpi)
            return target.is_file() and target.stat().st_size > 0, "matplotlib-layout-backend"
        except Exception as exc:
            errors.append(f"Matplotlib fallback: {type(exc).__name__}: {exc}")
    logger.record("export_unavailable", exit_code=1, decision="retain SVG and report missing export",
                  details=errors or ["no renderer available"])
    return False, "; ".join(errors) if errors else "no renderer available"


def minimum_line_width_pt(svg: Path, layout: dict[str, Any]) -> float | None:
    text = svg.read_text(encoding="utf-8")
    root = ET.fromstring(text)
    view_width = float(root.attrib.get("viewBox", f"0 0 {layout['width']} 1").split()[2])
    width_text = root.attrib.get("width", f"{layout['width_mm']}mm")
    if width_text.endswith("pt"):
        physical_width_pt = float(width_text[:-2])
    elif width_text.endswith("mm"):
        physical_width_pt = float(width_text[:-2]) * 72.0 / 25.4
    else:
        physical_width_pt = layout["width_mm"] * 72.0 / 25.4
    unit_points = physical_width_pt / view_width
    values = []
    for match in re.finditer(r"stroke-width\s*[:=]\s*[\"']?([0-9.]+)\s*(pt|px|mm)?", text):
        value = float(match.group(1))
        unit = match.group(2) or "viewBox"
        if unit == "pt":
            points = value
        elif unit == "mm":
            points = value * 72.0 / 25.4
        elif unit == "px":
            points = value * unit_points
        else:
            points = value * unit_points
        if points > 0:
            values.append(points)
    return round(min(values), 4) if values else None


def normalize_eps_metadata(path: Path) -> None:
    content = path.read_bytes()
    content = re.sub(rb"^%%CreationDate:.*$", b"%%CreationDate: Thu Jan  1 00:00:00 1970", content, flags=re.MULTILINE)
    temporary = path.with_suffix(".normalized.eps")
    temporary.write_bytes(content)
    os.replace(temporary, path)


def normalize_pdf_metadata(path: Path, env: dict[str, Any], logger: RunLogger) -> None:
    """Normalize only metadata; page content, fonts, and selectable text are retained."""
    if not env["modules"].get("pypdf"):
        logger.record("pdf_metadata_notice", decision="creation timestamp may differ; pypdf unavailable")
        return
    from pypdf import PdfReader, PdfWriter
    reader = PdfReader(str(path))
    writer = PdfWriter()
    writer.clone_document_from_reader(reader)
    writer.add_metadata({"/Producer": "source-grounded-schematic deterministic export",
                         "/CreationDate": "D:20000101000000Z", "/ModDate": "D:20000101000000Z"})
    temporary = path.with_suffix(".normalized.pdf")
    with temporary.open("wb") as handle:
        writer.write(handle)
    os.replace(temporary, path)
    logger.record("pdf_metadata_normalized", decision="fixed CreationDate/ModDate for reproducible bytes")


def pdf_properties(path: Path, env: dict[str, Any], logger: RunLogger,
                   expected_text: list[str]) -> tuple[int, bool | None, bool | None, list[str]]:
    issues, pages = [], 0
    if env["tools"].get("pdfinfo"):
        result = logger.command([env["tools"]["pdfinfo"], str(path)])
        match = re.search(r"^Pages:\s+(\d+)", result.stdout, re.MULTILINE)
        pages = int(match.group(1)) if match else 0
    elif env["modules"].get("pypdf"):
        from pypdf import PdfReader
        pages = len(PdfReader(str(path)).pages)
    else:
        issues.append("PDF page count not verified: pdfinfo and pypdf unavailable")
    embedded = None
    if env["tools"].get("pdffonts"):
        result = logger.command([env["tools"]["pdffonts"], str(path)])
        lines = [line for line in result.stdout.splitlines()[2:] if line.strip()]
        embedded = bool(lines) and all(re.search(r"\byes\s+yes\s+(?:yes|no)\s+\d+\s+\d+\s*$", line) for line in lines)
        if not lines:
            issues.append("no fonts reported by pdffonts")
    else:
        issues.append("font embedding not verified: pdffonts unavailable")
    selectable = None
    if env["tools"].get("pdftotext"):
        result = logger.command([env["tools"]["pdftotext"], str(path), "-"])
        extracted = normalize_space(result.stdout).casefold()
        extracted_compact = re.sub(r"\s+", "", extracted)
        checks = [re.sub(r"\s+", "", normalize_space(text).casefold()) for text in expected_text if normalize_space(text)]
        selectable = bool(extracted) and all(text in extracted_compact for text in checks)
    else:
        issues.append("selectable text not verified: pdftotext unavailable")
    return pages, embedded, selectable, issues


def png_dpi(path: Path, dpi: int) -> tuple[tuple[int, int], tuple[float, float] | None]:
    from PIL import Image
    with Image.open(path) as image:
        dimensions = image.size
        image.save(path, dpi=(dpi, dpi), optimize=False)
    with Image.open(path) as image:
        actual = image.info.get("dpi")
    return dimensions, actual


def main() -> int:
    started = time.monotonic()
    logger = RunLogger(STAGE)
    if resume_skip(STAGE, logger):
        return 0
    logger.record("stage_start", command=command_string())
    spec = read_json(WORK / "figure_spec.json")
    env = read_json(WORK / "env_summary.json")
    layouts = {item["id"]: item for item in read_json(WORK / "layout.json")["figures"]}
    reports = []
    artifacts = []
    for figure in spec["figures"]:
        layout = layouts[figure["id"]]
        stem = f"{slug(spec['case_id'])}_{slug(figure['id'])}"
        svg = OUTPUT / "figures" / f"{stem}.editable.svg"
        dpi = int(spec["dpi"])
        width_px = max(1, round(layout["width_mm"] / 25.4 * dpi))
        height_px = max(1, round(layout["height_mm"] / 25.4 * dpi))
        expected_text = [node["label"] for node in layout["nodes"]] + [label["text"] for label in layout["labels"]]
        common = {"figure": figure["id"], "physical_size_mm": [layout["width_mm"], layout["height_mm"]],
                  "min_line_width_pt": minimum_line_width_pt(svg, layout),
                  "color_space": "RGB", "requested_color_space": spec.get("color_space", "RGB"),
                   "overflow_detected": layout["overflow_detected"],
                  "overlap_detected": layout["overlap_detected"]}
        if common["min_line_width_pt"] is None or common["min_line_width_pt"] < spec["min_line_width_pt"]:
            logger.record("line_width_failure", decision="mark export noncompliant", details=common["min_line_width_pt"])
        line_ok = common["min_line_width_pt"] is not None and common["min_line_width_pt"] >= spec["min_line_width_pt"]
        line_issues = [] if line_ok else ["minimum line width is absent or below preset"]
        color_ok = spec.get("color_space", "RGB") == "RGB"
        color_issues = [] if color_ok else [f"requested {spec['color_space']} but the verified backend exports RGB; manual color conversion is required"]
        format_issues = line_issues + color_issues
        pdf_path = WORK / f"{stem}.pdf"
        ok, renderer = export_with_renderer(svg, pdf_path, "pdf", width_px, height_px, env, logger, layout, spec, dpi)
        pdf_report = {**common, "format": "pdf", "dpi": None, "fonts_embedded": None,
                      "text_selectable": None, "pass": False, "issues": format_issues.copy(), "renderer": renderer}
        if ok:
            normalize_pdf_metadata(pdf_path, env, logger)
            pages, embedded, selectable, issues = pdf_properties(pdf_path, env, logger, expected_text)
            pdf_report.update({"pages": pages, "fonts_embedded": embedded, "text_selectable": selectable,
                               "issues": issues})
            if pages < 1:
                pdf_report["issues"].append("PDF has no readable pages")
            pdf_report["pass"] = pages > 0 and embedded is True and selectable is True and line_ok and color_ok and not layout["overflow_detected"] and not layout["overlap_detected"]
            copy_incremental(pdf_path, OUTPUT / "figures" / pdf_path.name)
            artifacts.append(pdf_path)
        else:
            pdf_report["issues"].append("PDF export failed: " + renderer)
        reports.append(pdf_report)
        png_path = WORK / f"{stem}.png"
        ok, renderer = export_with_renderer(svg, png_path, "png", width_px, height_px, env, logger, layout, spec, dpi)
        png_report = {**common, "format": "png", "dpi": None, "fonts_embedded": None,
                      "text_selectable": False, "pass": False, "issues": format_issues.copy(), "renderer": renderer}
        if ok:
            try:
                dimensions, actual_dpi = png_dpi(png_path, dpi)
                png_report.update({"pixel_size": list(dimensions), "dpi": actual_dpi[0] if actual_dpi else None})
                if dimensions != (width_px, height_px):
                    png_report["issues"].append(f"pixel size {dimensions} differs from requested {(width_px, height_px)}")
                if not actual_dpi or abs(actual_dpi[0] - dpi) > 1:
                    png_report["issues"].append("PNG DPI metadata missing or incorrect")
                png_report["pass"] = dimensions == (width_px, height_px) and bool(actual_dpi) and abs(actual_dpi[0] - dpi) <= 1 and line_ok and color_ok and not layout["overflow_detected"] and not layout["overlap_detected"]
                copy_incremental(png_path, OUTPUT / "figures" / png_path.name)
                artifacts.append(png_path)
                if "tiff" in spec.get("export_formats", ["pdf", "png"]):
                    tiff_path = WORK / f"{stem}.tiff"
                    from PIL import Image
                    with Image.open(png_path) as image:
                        image.convert("RGB").save(tiff_path, format="TIFF", compression="tiff_lzw", dpi=(dpi, dpi))
                    with Image.open(tiff_path) as tiff_image:
                        tiff_dpi = tiff_image.info.get("dpi")
                        tiff_ok = (tiff_image.size == dimensions and tiff_image.mode == "RGB" and
                                   tiff_image.info.get("compression") == "tiff_lzw" and bool(tiff_dpi) and
                                   abs(float(tiff_dpi[0]) - dpi) <= 1)
                    copy_incremental(tiff_path, OUTPUT / "figures" / tiff_path.name)
                    reports.append({**common, "format": "tiff", "dpi": float(tiff_dpi[0]) if tiff_dpi else None, "pixel_size": list(dimensions),
                                    "fonts_embedded": None, "text_selectable": False,
                                    "pass": tiff_ok and line_ok and color_ok and not layout["overflow_detected"] and not layout["overlap_detected"],
                                    "issues": ([] if tiff_ok else ["actual TIFF size/DPI/RGB/LZW check failed"]) + format_issues.copy(),
                                    "renderer": "Pillow RGB LZW from verified PNG"})
                    artifacts.append(tiff_path)
            except Exception as exc:
                png_report["issues"].append(f"raster validation failed: {type(exc).__name__}: {exc}")
        else:
            png_report["issues"].append("PNG export failed: " + renderer)
        reports.append(png_report)
        if "eps" in spec.get("export_formats", ["pdf", "png"]):
            eps_path = WORK / f"{stem}.eps"
            ok, renderer = export_with_renderer(svg, eps_path, "eps", width_px, height_px, env, logger, layout, spec, dpi)
            eps_report = {**common, "format": "eps", "dpi": None, "fonts_embedded": None,
                          "text_selectable": None, "pass": False, "issues": format_issues.copy(), "renderer": renderer,
                          "manual_checks": ["font embedding", "final color conversion"]}
            if ok:
                normalize_eps_metadata(eps_path)
                content = eps_path.read_bytes()
                valid = content.startswith(b"%!PS-Adobe") and b"%%BoundingBox:" in content[:2048] and (b"%%EOF" in content[-2048:] or b"showpage" in content[-2048:])
                eps_report["pass"] = valid and line_ok and color_ok and not layout["overflow_detected"] and not layout["overlap_detected"]
                if not valid:
                    eps_report["issues"].append("actual EPS header, BoundingBox, or EOF marker is invalid")
                copy_incremental(eps_path, OUTPUT / "figures" / eps_path.name)
                artifacts.append(eps_path)
            else:
                eps_report["issues"].append("EPS export failed: " + renderer)
            reports.append(eps_report)
    report = {"case_id": spec["case_id"], "exports": reports,
              "pass": bool(reports) and all(item["pass"] for item in reports),
              "policy": "Requested PDF/EPS vector structure; PDF embedded+selectable; PNG/TIFF requested DPI; RGB verified; no overflow or overlap"}
    write_json(WORK / "export_report.json", report)
    finish(STAGE, logger, started, artifacts + [WORK / "export_report.json"],
           {"exports": len(reports), "pass": report["pass"]})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
