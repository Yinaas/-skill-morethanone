#!/usr/bin/env python3
"""Render missing previews and audit editable SVG/PDF/PNG export properties."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List
from xml.etree import ElementTree as ET

import yaml
from common import SCHEMA_VERSION, atomic_write_json, sha256_file


def run(command: List[str], timeout: int = 180) -> subprocess.CompletedProcess:
    return subprocess.run(command, capture_output=True, text=True, timeout=timeout)


def convert_pdf(svg: Path, pdf: Path, report: Dict[str, Any]) -> None:
    try:
        import cairosvg
        cairosvg.svg2pdf(url=str(svg), write_to=str(pdf))
        report["conversion"].append("SVG to PDF: cairosvg")
        return
    except ImportError:
        pass
    for executable in (shutil.which("rsvg-convert"), shutil.which("inkscape")):
        if executable and "rsvg" in executable:
            process = run([executable, "-f", "pdf", "-o", str(pdf), str(svg)])
        elif executable:
            process = run([executable, str(svg), "--export-type=pdf", f"--export-filename={pdf}"])
        else:
            continue
        if process.returncode == 0 and pdf.exists():
            report["conversion"].append(f"SVG to PDF: {executable}")
            return
        report["warnings"].append(f"PDF converter {executable} failed: {process.stderr[-500:]}")
    office = shutil.which("libreoffice") or shutil.which("soffice")
    if office:
        process = run([office, "--headless", "--convert-to", "pdf", "--outdir", str(pdf.parent), str(svg)])
        if process.returncode == 0 and pdf.exists():
            report["conversion"].append("SVG to PDF: office-renderer (LibreOffice)")
            return
        report["warnings"].append(f"office-renderer failed: {(process.stderr or process.stdout)[-500:]}")
    raise RuntimeError("No available SVG-to-PDF backend succeeded; install cairosvg, rsvg-convert, Inkscape, or LibreOffice")


def render_png(pdf: Path, png: Path, dpi: int, report: Dict[str, Any]) -> None:
    renderer = shutil.which("pdftoppm")
    if not renderer:
        raise RuntimeError("pdf-render-tool unavailable: pdftoppm not found")
    stem = png.with_suffix("")
    process = run([renderer, "-singlefile", "-r", str(dpi), "-png", str(pdf), str(stem)])
    if process.returncode != 0 or not png.exists():
        raise RuntimeError(f"pdftoppm failed: {process.stderr[-500:]}")
    from PIL import Image
    with Image.open(png) as image:
        metadata_dpi = image.info.get("dpi", (0, 0))
        if min(metadata_dpi or (0, 0)) < dpi - 1:
            image.save(png, dpi=(dpi, dpi))
    report["conversion"].append(f"PDF to PNG: pdftoppm at {dpi} dpi")


def pdf_fonts(pdf: Path) -> Dict[str, Any]:
    executable = shutil.which("pdffonts")
    if not executable:
        return {"status": "unavailable", "detail": "pdffonts not found; font embedding not independently inspected"}
    process = run([executable, str(pdf)], timeout=30)
    if process.returncode:
        return {"status": "error", "detail": process.stderr[-500:]}
    lines = process.stdout.splitlines()
    rows = []
    for line in lines[2:]:
        columns = line.split()
        if len(columns) >= 6:
            rows.append({"raw": line, "embedded": columns[-5].lower(), "subset": columns[-4].lower()})
    not_embedded = [row["raw"] for row in rows if row["embedded"] != "yes"]
    return {"status": "ok" if not not_embedded else "not_embedded", "fonts": rows,
            "not_embedded": not_embedded, "raw": process.stdout}


def inspect_svg(svg: Path, allow_raster: bool) -> Dict[str, Any]:
    root = ET.parse(svg).getroot()
    tags = [element.tag.rsplit("}", 1)[-1] for element in root.iter()]
    texts = [element for element in root.iter() if element.tag.rsplit("}", 1)[-1] == "text"]
    images = [element for element in root.iter() if element.tag.rsplit("}", 1)[-1] == "image"]
    ids = [element.attrib["id"] for element in root.iter() if "id" in element.attrib]
    external = []
    for image in images:
        href = image.attrib.get("href") or image.attrib.get("{http://www.w3.org/1999/xlink}href", "")
        if href and not href.startswith("data:") and not (svg.parent / href).exists():
            external.append(href)
    return {"width": root.attrib.get("width"), "height": root.attrib.get("height"),
            "viewBox": root.attrib.get("viewBox"), "live_text_count": len(texts),
            "live_text": ["".join(element.itertext()) for element in texts],
            "raster_image_count": len(images), "raster_allowed": allow_raster,
            "external_missing_images": external, "ids": ids, "duplicate_ids": sorted({value for value in ids if ids.count(value) > 1}),
            "element_counts": {tag: tags.count(tag) for tag in sorted(set(tags))}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--svg", required=True)
    parser.add_argument("--pdf", required=True)
    parser.add_argument("--png", required=True)
    parser.add_argument("--report", default="/app/work/export_report.json")
    parser.add_argument("--dpi", type=int)
    parser.add_argument("--preset", choices=["publication", "source_edit"])
    parser.add_argument("--allow-raster", action="store_true", default=None, help="Allow pre-existing raster layers in source-preserving edits")
    parser.add_argument("--require-live-text", action="store_true", default=True)
    args = parser.parse_args()
    preset = {}
    if args.preset:
        preset_path = Path(__file__).resolve().parents[1] / "assets" / "export_presets.yaml"
        with preset_path.open("r", encoding="utf-8") as handle:
            preset = (yaml.safe_load(handle) or {}).get("presets", {})[args.preset]
    args.dpi = args.dpi if args.dpi is not None else int(preset.get("dpi", 300))
    args.allow_raster = args.allow_raster if args.allow_raster is not None else bool(preset.get("allow_raster", False))
    args.require_live_text = bool(preset.get("require_live_text", args.require_live_text))
    svg, pdf, png = Path(args.svg), Path(args.pdf), Path(args.png)
    report: Dict[str, Any] = {"schema_version": SCHEMA_VERSION, "status": "failed", "requested_dpi": args.dpi,
                              "preset": args.preset or "command_line", "conversion": [], "checks": {}, "warnings": [], "errors": [], "artifacts": []}
    try:
        if args.dpi < 300:
            raise ValueError("Requested preview dpi is below 300")
        if not svg.exists() or svg.stat().st_size == 0:
            raise FileNotFoundError(f"Editable SVG is missing or empty: {svg}")
        report["checks"]["svg"] = inspect_svg(svg, args.allow_raster)
        svg_check = report["checks"]["svg"]
        if args.require_live_text and svg_check["live_text_count"] == 0:
            report["errors"].append("SVG has no live text elements; text may be converted to paths")
        if svg_check["raster_image_count"] and not args.allow_raster:
            report["errors"].append("New vector deliverable contains raster image elements")
        if svg_check["duplicate_ids"]:
            report["errors"].append("SVG contains duplicate element ids")
        if svg_check["external_missing_images"]:
            report["errors"].append("SVG links to missing external raster images")
        if not pdf.exists() or pdf.stat().st_size == 0:
            convert_pdf(svg, pdf, report)
            if png.exists():
                png.unlink()
        if not png.exists() or png.stat().st_size == 0:
            render_png(pdf, png, args.dpi, report)
        if not pdf.exists() or pdf.read_bytes()[:4] != b"%PDF":
            raise RuntimeError("PDF preview is absent or invalid")
        from PIL import Image
        with Image.open(png) as image:
            dpi_metadata = image.info.get("dpi", (0, 0))
            mode = image.mode
            dimensions = list(image.size)
        if min(dpi_metadata or (0, 0)) < 299:
            report["errors"].append(f"PNG resolution metadata is below 300 dpi: {dpi_metadata}")
        if mode not in {"RGB", "RGBA", "L", "LA"}:
            report["errors"].append(f"Unexpected PNG color mode {mode}; RGB export required")
        report["checks"]["png"] = {"dimensions_px": dimensions, "dpi": list(dpi_metadata), "mode": mode,
                                   "color_space": "RGB" if mode in {"RGB", "RGBA"} else "grayscale",
                                   "alpha": mode in {"RGBA", "LA"}}
        report["checks"]["pdf"] = {"header": "%PDF", "bytes": pdf.stat().st_size, "fonts": pdf_fonts(pdf)}
        if report["checks"]["pdf"]["fonts"].get("status") == "not_embedded":
            report["errors"].append("PDF contains non-embedded fonts")
        for path in (svg, pdf, png):
            report["artifacts"].append({"path": str(path), "bytes": path.stat().st_size, "sha256": sha256_file(path)})
        report["status"] = "ok" if not report["errors"] else "failed"
    except Exception as exc:
        report["errors"].append(str(exc))
        report["status"] = "failed"
    atomic_write_json(args.report, report)
    print(json.dumps({"report": str(args.report), "status": report["status"], "errors": report["errors"]}, ensure_ascii=False))
    return 0 if report["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
