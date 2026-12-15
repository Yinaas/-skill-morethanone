#!/usr/bin/env python3
"""Export real PNG and vector PDF files, recording tools and verifiable evidence.

Backend preference is Inkscape, rsvg-convert, CairoSVG, then headless
Chrome/Chromium plus Poppler.  Only the selected backend is executed; the record
never claims that untested fallbacks work.  PDF previews are rendered by
pdftoppm and all successful PNGs receive a verified pHYs chunk before hashing.
"""

from __future__ import annotations

import argparse
import binascii
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from typing import Any
import xml.etree.ElementTree as ET
import zlib

VERSION = "3.0.0"
BACKEND_PREFERENCE = ["inkscape", "rsvg-convert", "cairosvg", "chrome+poppler"]
CSS_PIXELS_PER_INCH = 96.0
PDF_POINTS_PER_INCH = 72.0


def atomic_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        with temporary.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def atomic_json(path: Path, value: Any) -> None:
    atomic_bytes(path, (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def svg_dimensions(path: Path) -> tuple[float, float, float, float]:
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError) as exc:
        raise ValueError(f"Cannot parse SVG {path}: {exc}") from exc
    view_box = root.get("viewBox")
    vb_width = vb_height = None
    if view_box:
        values = re.split(r"[\s,]+", view_box.strip())
        if len(values) == 4:
            vb_width, vb_height = float(values[2]), float(values[3])

    def css_pixels(value: str | None, fallback: float | None) -> float:
        if not value:
            if fallback is None or fallback <= 0:
                raise ValueError(f"SVG {path} needs positive width/height or viewBox dimensions")
            return fallback
        match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*(px|pt|pc|in|cm|mm)?\s*", value)
        if not match:
            raise ValueError(f"Unsupported SVG dimension {value!r} in {path}")
        number = float(match.group(1))
        unit = match.group(2) or "px"
        factor = {"px": 1.0, "pt": 96 / 72, "pc": 16.0, "in": 96.0, "cm": 96 / 2.54, "mm": 96 / 25.4}[unit]
        return number * factor

    width = css_pixels(root.get("width"), vb_width)
    height = css_pixels(root.get("height"), vb_height)
    if width <= 0 or height <= 0:
        raise ValueError(f"SVG dimensions must be positive: {path}")
    return width, height, vb_width or width, vb_height or height


def png_chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Invalid PNG signature")
    result = []
    offset = 8
    while offset + 12 <= len(data):
        length = struct.unpack(">I", data[offset:offset + 4])[0]
        kind = data[offset + 4:offset + 8]
        payload = data[offset + 8:offset + 8 + length]
        crc = data[offset + 8 + length:offset + 12 + length]
        if len(payload) != length or len(crc) != 4:
            raise ValueError("Truncated PNG chunk")
        expected = struct.pack(">I", binascii.crc32(kind + payload) & 0xffffffff)
        if crc != expected:
            raise ValueError(f"PNG CRC mismatch in {kind.decode('ascii', 'replace')}")
        result.append((kind, payload))
        offset += length + 12
        if kind == b"IEND":
            break
    if not result or result[-1][0] != b"IEND":
        raise ValueError("PNG has no complete IEND")
    return result


def encode_chunk(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", binascii.crc32(kind + payload) & 0xffffffff)


def set_png_resolution(path: Path, dpi: int) -> dict[str, Any]:
    """Insert/replace pHYs without changing image pixels; pHYs uses pixels/metre."""
    data = path.read_bytes()
    chunks = png_chunks(data)
    ppm = round(dpi / 0.0254)
    output = bytearray(data[:8])
    inserted = False
    for kind, payload in chunks:
        if kind == b"pHYs":
            if inserted:
                continue
            payload = struct.pack(">IIB", ppm, ppm, 1)
            inserted = True
        output.extend(encode_chunk(kind, payload))
        if kind == b"IHDR" and not inserted:
            output.extend(encode_chunk(b"pHYs", struct.pack(">IIB", ppm, ppm, 1)))
            inserted = True
    atomic_bytes(path, bytes(output))
    return {"unit": "metre", "pixels_per_unit_x": ppm, "pixels_per_unit_y": ppm, "dpi_x": ppm * 0.0254, "dpi_y": ppm * 0.0254, "pHYs_present": True}


def png_evidence(path: Path) -> dict[str, Any]:
    data = path.read_bytes()
    chunks = png_chunks(data)
    ihdr = next(payload for kind, payload in chunks if kind == b"IHDR")
    width, height, depth, color, compression, filtering, interlace = struct.unpack(">IIBBBBB", ihdr)
    phys = next((payload for kind, payload in chunks if kind == b"pHYs"), None)
    resolution = None
    if phys and len(phys) == 9:
        x, y, unit = struct.unpack(">IIB", phys)
        resolution = {"pixels_per_unit_x": x, "pixels_per_unit_y": y, "unit": "metre" if unit == 1 else str(unit), "dpi_x": x * 0.0254 if unit == 1 else None, "dpi_y": y * 0.0254 if unit == 1 else None}
    return {"openable": True, "signature": "PNG", "width_px": width, "height_px": height, "bit_depth": depth, "color_type": color, "compression": compression, "filter": filtering, "interlace": interlace, "resolution": resolution, "chunks": [kind.decode("ascii") for kind, _ in chunks]}


def pil_png_evidence(path: Path, expected_dimensions: tuple[int, int]) -> dict[str, Any]:
    """Decode with Pillow and test the white-composited RGB pixels for nonblankness."""
    try:
        image_module = importlib.import_module("PIL.Image")
        chops_module = importlib.import_module("PIL.ImageChops")
    except (ImportError, OSError) as exc:
        return {"status": "pending", "decode_attempted": False, "reason": f"Pillow is unavailable: {type(exc).__name__}: {exc}", "nonblank": None}
    try:
        with image_module.open(path) as image:
            image.load()
            decoded_size = list(image.size)
            original_mode = image.mode
            has_alpha = "A" in image.getbands() or "transparency" in image.info
            if has_alpha:
                rgba = image.convert("RGBA")
                white = image_module.new("RGBA", rgba.size, (255, 255, 255, 255))
                rgb = image_module.alpha_composite(white, rgba).convert("RGB")
                color_assumption = "Alpha/transparency composited over opaque white; nonblank means at least one RGB pixel differs from white."
            else:
                rgb = image.convert("RGB")
                color_assumption = "Pixels converted to RGB; nonblank means at least one RGB pixel differs from white."
            extrema = rgb.getextrema()
            difference = chops_module.difference(rgb, image_module.new("RGB", rgb.size, (255, 255, 255)))
            nonwhite_bbox = difference.getbbox()
            nonblank = nonwhite_bbox is not None
            if decoded_size != list(expected_dimensions):
                raise ValueError(f"Pillow decoded dimensions {decoded_size} do not match PNG IHDR {list(expected_dimensions)}")
            return {"status": "passed" if nonblank else "failed", "decode_attempted": True, "decoded": True, "pillow_version": getattr(image_module, "__version__", "unknown"), "original_mode": original_mode, "decoded_size_px": decoded_size, "rgb_extrema": extrema, "nonwhite_bbox": list(nonwhite_bbox) if nonwhite_bbox else None, "nonblank": nonblank, "color_assumption": color_assumption, "error": None if nonblank else "All white-composited RGB pixels are white"}
    except Exception as exc:
        return {"status": "failed", "decode_attempted": True, "decoded": False, "nonblank": None, "error": f"{type(exc).__name__}: {exc}"}


def pdf_evidence(path: Path) -> dict[str, Any]:
    data = path.read_bytes()
    openable = data.startswith(b"%PDF-") and b"%%EOF" in data[-2048:]
    decompressed = bytearray()
    streams = 0
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.DOTALL):
        payload = match.group(1)
        try:
            decompressed.extend(zlib.decompress(payload))
            streams += 1
        except zlib.error:
            decompressed.extend(payload)
    # Cairo and other exporters may place page/image dictionaries in compressed
    # object streams, so inspect both the container and all decoded streams.
    searchable = data + b"\n" + bytes(decompressed)
    image_tokens = len(re.findall(rb"/Subtype\s*/Image\b", searchable))
    page_tokens = len(re.findall(rb"/Type\s*/Page\b", searchable))
    # Path construction/painting operators are evidence, not a full PDF semantic validation.
    path_ops = len(re.findall(rb"(?<!\S)(?:m|l|c|re|S|s|f|F|B|b)(?!\S)", decompressed))
    evidence = {"header": data[:8].decode("latin-1", "replace"), "eof_marker": b"%%EOF" in data[-2048:], "page_objects": page_tokens, "raster_image_objects": image_tokens, "decoded_streams": streams, "path_operator_tokens": path_ops}
    return {"openable": openable, "vector_evidence": {"likely_vector": bool(openable and page_tokens and path_ops and not image_tokens), **evidence}, "limitation": "Token inspection supports vector content but does not prove visual/scientific correctness, that every element is vector, or full PDF conformance."}


def run_command(arguments: list[str], timeout: int = 120, output_limit: int | None = 4000) -> dict[str, Any]:
    try:
        result = subprocess.run(arguments, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout, check=False)
        stdout = result.stdout if output_limit is None else result.stdout[-output_limit:]
        stderr = result.stderr if output_limit is None else result.stderr[-output_limit:]
        return {"command": arguments, "returncode": result.returncode, "stdout": stdout, "stderr": stderr, "timed_out": False}
    except subprocess.TimeoutExpired as exc:
        return {"command": arguments, "returncode": None, "stdout": "", "stderr": f"Timed out after {exc.timeout} seconds", "timed_out": True}
    except OSError as exc:
        return {"command": arguments, "returncode": None, "stdout": "", "stderr": str(exc), "timed_out": False}


def command_version(executable: str) -> str | None:
    # Poppler utilities use -v; treating --version as a PDF filename produces an
    # I/O error rather than a version and must not be recorded as a version.
    flag = "-v" if os.path.basename(executable) in {"pdfinfo", "pdffonts", "pdftoppm"} else "--version"
    result = run_command([executable, flag], timeout=15)
    if result["returncode"] != 0:
        return None
    lines = (result["stdout"] + "\n" + result["stderr"]).strip().splitlines()
    return next((line.strip() for line in lines if line.strip()), None)


def discover_backends() -> tuple[tuple[str, Any, str | None] | None, list[dict[str, Any]]]:
    """Discover in strict preference order without executing any fallback export."""
    candidates: list[dict[str, Any]] = []
    selected: tuple[str, Any, str | None] | None = None
    inkscape = shutil.which("inkscape")
    candidates.append({"name": "inkscape", "available": bool(inkscape), "executable": inkscape, "version": command_version(inkscape) if inkscape else None})
    if inkscape:
        selected = ("inkscape", inkscape, candidates[-1]["version"])
    rsvg = shutil.which("rsvg-convert")
    candidates.append({"name": "rsvg-convert", "available": bool(rsvg), "executable": rsvg, "version": command_version(rsvg) if rsvg else None})
    if selected is None and rsvg:
        selected = ("rsvg-convert", rsvg, candidates[-1]["version"])
    cairo_module = None
    cairo_version = None
    cairo_error = None
    # Avoid importing a lower-priority backend when a preferred executable exists.
    if selected is None:
        try:
            cairo_module = importlib.import_module("cairosvg")
            cairo_version = getattr(cairo_module, "__version__", "unknown")
        except (ImportError, OSError) as exc:
            cairo_error = f"{type(exc).__name__}: {exc}"
    candidates.append({"name": "cairosvg", "available": (cairo_module is not None) if selected is None else None, "version": cairo_version, "discovery_skipped_because_preferred_backend_selected": selected is not None, "error": cairo_error})
    if selected is None and cairo_module is not None:
        selected = ("cairosvg", cairo_module, cairo_version)
    chrome_path = None
    chrome_name = None
    if selected is None:
        for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "chrome"):
            chrome_path = shutil.which(name)
            if chrome_path:
                chrome_name = name
                break
    pdftoppm = shutil.which("pdftoppm")
    chrome_available = bool(chrome_path and pdftoppm)
    candidates.append({"name": "chrome+poppler", "available": chrome_available if selected is None else None, "browser_name": chrome_name, "browser_executable": chrome_path, "browser_version": command_version(chrome_path) if chrome_path else None, "pdftoppm": pdftoppm, "pdftoppm_version": command_version(pdftoppm) if pdftoppm and selected is None else None, "discovery_skipped_because_preferred_backend_selected": selected is not None, "requires": "headless Chrome/Chromium and pdftoppm"})
    if selected is None and chrome_available:
        selected = ("chrome+poppler", chrome_path, candidates[-1]["browser_version"])
    for candidate in candidates:
        candidate["selected"] = bool(selected and candidate["name"] == selected[0])
    return selected, candidates


def choose_tool() -> tuple[str, Any, str | None] | None:
    """Compatibility wrapper returning the first actually discovered backend."""
    return discover_backends()[0]


def pdfinfo_evidence(pdf: Path, expected_points: tuple[float, float]) -> dict[str, Any]:
    executable = shutil.which("pdfinfo")
    if not executable:
        return {"status": "pending", "reason": "pdfinfo is not installed; page count and MediaBox dimensions were not independently read", "executable": None}
    execution = run_command([executable, str(pdf)])
    result: dict[str, Any] = {"status": "pending", "executable": executable, "version": command_version(executable), "execution": execution, "units": "PostScript points (1/72 inch)"}
    if execution["returncode"] != 0:
        result["status"] = "failed"
        result["error"] = "pdfinfo returned nonzero"
        return result
    output = execution["stdout"]
    pages_match = re.search(r"^Pages:\s*(\d+)\s*$", output, re.MULTILINE)
    size_match = re.search(r"^Page size:\s*([0-9]+(?:\.[0-9]+)?)\s+x\s+([0-9]+(?:\.[0-9]+)?)\s+([A-Za-z]+)", output, re.MULTILINE)
    result["page_count"] = int(pages_match.group(1)) if pages_match else None
    if size_match:
        width, height = float(size_match.group(1)), float(size_match.group(2))
        unit = size_match.group(3)
        result["page_size"] = {"width": width, "height": height, "unit_reported": unit, "width_inches": width / 72 if unit == "pts" else None, "height_inches": height / 72 if unit == "pts" else None}
    else:
        result["page_size"] = None
    if result["page_count"] is None or result["page_size"] is None:
        result["status"] = "failed"
        result["error"] = "Could not parse Pages and Page size from pdfinfo"
        return result
    if result["page_count"] != 1:
        result["status"] = "failed"
        result["error"] = f"Expected one PDF page, found {result['page_count']}"
        return result
    if size_match.group(3) != "pts":
        result["status"] = "failed"
        result["error"] = f"Unsupported pdfinfo page-size unit {size_match.group(3)!r}"
        return result
    actual = (result["page_size"]["width"], result["page_size"]["height"])
    tolerance = 0.75
    result["expected_page_size_points"] = {"width": expected_points[0], "height": expected_points[1]}
    result["page_size_tolerance_points"] = tolerance
    result["page_size_matches"] = all(abs(a - e) <= tolerance for a, e in zip(actual, expected_points))
    result["status"] = "passed" if result["page_size_matches"] else "failed"
    if not result["page_size_matches"]:
        result["error"] = f"PDF page size {actual} pt differs from expected {expected_points} pt"
    return result


def pdffonts_evidence(pdf: Path) -> dict[str, Any]:
    executable = shutil.which("pdffonts")
    if not executable:
        return {"status": "pending", "reason": "pdffonts is not installed; no font embedding claim is made", "executable": None, "fonts": [], "all_fonts_embedded": None}
    # Keep the complete font table: truncating it could hide an unembedded font.
    execution = run_command([executable, str(pdf)], output_limit=None)
    result: dict[str, Any] = {"status": "pending", "executable": executable, "version": command_version(executable), "execution": execution, "fonts": [], "all_fonts_embedded": None}
    if execution["returncode"] != 0:
        result["status"] = "failed"
        result["error"] = "pdffonts returned nonzero"
        return result
    lines = execution["stdout"].splitlines()
    for line in lines[2:]:
        if not line.strip() or set(line.strip()) <= {"-"}:
            continue
        # pdffonts' name/encoding/yes-no/object columns are whitespace separated;
        # the type column can contain spaces (for example, "CID TrueType").
        match = re.match(r"^\s*(\S+)\s+(.+?)\s+(\S+)\s+(yes|no)\s+(yes|no)\s+(yes|no)\s+(\d+)\s+(\d+)\s*$", line)
        if not match:
            result.setdefault("unparsed_lines", []).append(line)
            continue
        result["fonts"].append({"name": match.group(1), "type": match.group(2), "encoding": match.group(3), "embedded": match.group(4) == "yes", "subset": match.group(5) == "yes", "unicode": match.group(6) == "yes", "object": int(match.group(7)), "generation": int(match.group(8))})
    unembedded = [font["name"] for font in result["fonts"] if not font["embedded"]]
    result["actual_font_count"] = len(result["fonts"])
    result["unembedded_font_names"] = unembedded
    result["all_fonts_embedded"] = (not unembedded) if result["fonts"] else None
    result["status"] = "failed" if unembedded or result.get("unparsed_lines") else "passed" if result["fonts"] else "pending"
    if not result["fonts"] and not result.get("error"):
        result["error"] = "PDF contains no actual font rows; live-text export cannot be confirmed"
    if unembedded:
        result["error"] = f"Actual PDF fonts are not embedded: {unembedded}"
    elif result.get("unparsed_lines"):
        result["error"] = "Some pdffonts rows could not be parsed; embedding is not assumed"
    return result


def chrome_html(svg: Path, css_width: float, css_height: float) -> str:
    source = svg.read_text(encoding="utf-8")
    # CSS px are exactly 1/96 inch for printing.  Zero margins and explicit page
    # dimensions make the PDF MediaBox match the SVG's CSS-pixel page size.
    size = f"{css_width:g}px {css_height:g}px"
    return f"<!doctype html><html><head><meta charset=\"utf-8\"><style>@page{{size:{size};margin:0}}html,body{{margin:0;padding:0;width:{css_width:g}px;height:{css_height:g}px;overflow:hidden}}svg{{display:block;width:{css_width:g}px;height:{css_height:g}px}}</style></head><body>{source}</body></html>"


def verify_png(path: Path, item: dict[str, Any], dpi: int, expected: tuple[int, int], output_key: str, preview: bool = False) -> None:
    try:
        resolution_write = set_png_resolution(path, dpi)
        checks = png_evidence(path)
        actual_dimensions = (checks["width_px"], checks["height_px"])
        tolerance = 1 if preview else 0
        if any(abs(a - e) > tolerance for a, e in zip(actual_dimensions, expected)):
            qualifier = "within one-pixel PDF rasterization tolerance" if preview else "exactly"
            raise ValueError(f"PNG dimensions {actual_dimensions} do not match requested {expected} {qualifier}")
        resolution = checks.get("resolution") or {}
        if resolution.get("unit") != "metre" or (resolution.get("dpi_x") or 0) + 0.01 < dpi or (resolution.get("dpi_y") or 0) + 0.01 < dpi:
            raise ValueError("PNG pHYs physical resolution is absent, has unknown units, or is below requested dpi")
        pixel_check = pil_png_evidence(path, actual_dimensions)
        if pixel_check["status"] == "failed":
            raise ValueError(f"Pillow PNG decode/nonblank check failed: {pixel_check.get('error')}")
        record = {"path": str(path), "size": path.stat().st_size, "resolution_write": resolution_write, "checks": checks, "pixel_check": pixel_check, "dimension_tolerance_px": tolerance, "color_assumptions": "pHYs metadata does not change pixels or color space; no ICC/color-fidelity equivalence is asserted.", "sha256": None}
        # Hash only after pHYs mutation and all other file mutations are complete.
        record["sha256"] = sha256(path)
        item["outputs"][output_key] = record
        if pixel_check["status"] == "pending":
            item["pending"].append(f"{output_key} decode/nonblank verification is pending because Pillow is unavailable")
    except Exception as exc:
        item["errors"].append(f"{output_key} verification failed: {type(exc).__name__}: {exc}")


def render_pdf_preview(pdf: Path, preview: Path, dpi: int) -> dict[str, Any]:
    executable = shutil.which("pdftoppm")
    if not executable:
        return {"status": "pending", "executable": None, "error": "pdftoppm is unavailable; no PDF-rendered preview was produced"}
    preview.parent.mkdir(parents=True, exist_ok=True)
    base = preview.with_suffix("")
    execution = run_command([executable, "-f", "1", "-l", "1", "-singlefile", "-r", str(dpi), "-png", str(pdf), str(base)])
    return {"status": "passed" if execution["returncode"] == 0 and preview.is_file() else "failed", "executable": executable, "version": command_version(executable), "execution": execution, "requested_dpi": dpi, "rendered_page": 1, "path": str(preview), "error": None if execution["returncode"] == 0 and preview.is_file() else "pdftoppm failed or did not create the expected preview PNG"}


def export_one(tool: tuple[str, Any, str | None], svg: Path, output: Path, dpi: int) -> dict[str, Any]:
    name, backend, version = tool
    css_width, css_height, _, _ = svg_dimensions(svg)
    width, height = max(1, round(css_width * dpi / CSS_PIXELS_PER_INCH)), max(1, round(css_height * dpi / CSS_PIXELS_PER_INCH))
    expected_points = (css_width * PDF_POINTS_PER_INCH / CSS_PIXELS_PER_INCH, css_height * PDF_POINTS_PER_INCH / CSS_PIXELS_PER_INCH)
    png = output / f"{svg.stem}.png"
    pdf = output / f"{svg.stem}.pdf"
    # A separate directory and distinctive suffix prevent collision with every
    # main panel PNG, including multi-panel exports.
    preview = output / "previews" / f"{svg.stem}.pdf-preview.png"
    if preview.resolve() == png.resolve():
        raise ValueError("Internal error: PDF preview path collides with main PNG")
    item: dict[str, Any] = {"svg": str(svg), "svg_sha256": sha256(svg), "tool": name, "tool_version": version, "dpi_requested": dpi, "unit_assumptions": {"css_pixel": "1/96 inch", "pdf_point": "1/72 inch", "png_pHYs": "pixels per metre; converted to DPI using 0.0254 m/in", "requested_dpi": dpi, "exporter_unit_dpi": CSS_PIXELS_PER_INCH}, "css_dimensions": {"width": css_width, "height": css_height, "unit": "CSS px"}, "expected_pdf_page_dimensions": {"width": expected_points[0], "height": expected_points[1], "unit": "pt"}, "expected_pixel_dimensions": {"width": width, "height": height, "unit": "px"}, "outputs": {}, "errors": [], "pending": [], "limitations": []}
    output.mkdir(parents=True, exist_ok=True)
    if name == "cairosvg":
        # Explicit output dimensions control raster scaling.  Unit conversion stays
        # at 96 DPI so PDF physical dimensions are not shrunk by the raster DPI.
        parameters = {"url": str(svg), "write_to": str(png), "output_width": width, "output_height": height, "dpi": CSS_PIXELS_PER_INCH}
        item["png_parameters"] = parameters
        try:
            backend.svg2png(**parameters)
            item["png_execution"] = {"api": "cairosvg.svg2png", "returncode": 0}
        except Exception as exc:
            item["png_execution"] = {"api": "cairosvg.svg2png", "returncode": None, "stderr": f"{type(exc).__name__}: {exc}"}
        pdf_parameters = {"url": str(svg), "write_to": str(pdf), "dpi": CSS_PIXELS_PER_INCH}
        item["pdf_parameters"] = pdf_parameters
        try:
            backend.svg2pdf(**pdf_parameters)
            item["pdf_execution"] = {"api": "cairosvg.svg2pdf", "returncode": 0}
        except Exception as exc:
            item["pdf_execution"] = {"api": "cairosvg.svg2pdf", "returncode": None, "stderr": f"{type(exc).__name__}: {exc}"}
    elif name == "rsvg-convert":
        png_arguments = [backend, "--format=png", f"--output={png}", "--dpi-x=96", "--dpi-y=96", f"--width={width}", f"--height={height}", str(svg)]
        pdf_arguments = [backend, "--format=pdf", f"--output={pdf}", "--dpi-x=96", "--dpi-y=96", str(svg)]
        item["png_parameters"], item["pdf_parameters"] = png_arguments, pdf_arguments
        item["png_execution"], item["pdf_execution"] = run_command(png_arguments), run_command(pdf_arguments)
    elif name == "inkscape":
        png_arguments = [backend, str(svg), "--export-type=png", f"--export-filename={png}", f"--export-width={width}", f"--export-height={height}", f"--export-dpi={dpi}"]
        pdf_arguments = [backend, str(svg), "--export-type=pdf", f"--export-filename={pdf}"]
        item["png_parameters"], item["pdf_parameters"] = png_arguments, pdf_arguments
        item["png_execution"], item["pdf_execution"] = run_command(png_arguments), run_command(pdf_arguments)
    elif name == "chrome+poppler":
        pdftoppm = shutil.which("pdftoppm")
        if not pdftoppm:
            raise RuntimeError("Chrome fallback requires pdftoppm")
        with tempfile.TemporaryDirectory(prefix="svg-chrome-print-") as temporary:
            html_path = Path(temporary) / "print.html"
            html_path.write_text(chrome_html(svg, css_width, css_height), encoding="utf-8")
            pdf_arguments = [backend, "--headless", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", "--no-pdf-header-footer", f"--print-to-pdf={pdf}", html_path.as_uri()]
            item["pdf_parameters"] = {"html_page_size_css_px": [css_width, css_height], "html_margin": 0, "temporary_html_created": True, "temporary_html_retained": False, "arguments": pdf_arguments}
            item["pdf_execution"] = run_command(pdf_arguments, timeout=180)
        png_arguments = [pdftoppm, "-f", "1", "-l", "1", "-singlefile", "-r", str(dpi), "-png", str(pdf), str(png.with_suffix(""))]
        item["png_parameters"] = png_arguments
        item["png_execution"] = run_command(png_arguments) if item["pdf_execution"]["returncode"] == 0 and pdf.is_file() else {"command": png_arguments, "returncode": None, "stderr": "Skipped because Chrome did not produce a PDF", "timed_out": False}
    else:
        raise ValueError(f"Unknown export backend {name!r}")

    if png.is_file() and item["png_execution"].get("returncode") == 0:
        verify_png(png, item, dpi, (width, height), "png")
    else:
        item["errors"].append(f"PNG was not produced successfully: {item['png_execution'].get('stderr', 'unknown exporter failure')}")

    if pdf.is_file() and item["pdf_execution"].get("returncode") == 0:
        try:
            evidence = pdf_evidence(pdf)
            item["outputs"]["pdf"] = {"path": str(pdf), "size": pdf.stat().st_size, "sha256": sha256(pdf), "checks": evidence}
            if not evidence["openable"]:
                raise ValueError("PDF header/EOF openability check failed")
            if not evidence["vector_evidence"]["likely_vector"]:
                raise ValueError("PDF lacks sufficient vector path evidence or contains a raster image object")
            page_evidence = pdfinfo_evidence(pdf, expected_points)
            font_evidence = pdffonts_evidence(pdf)
            item["outputs"]["pdf"]["pdfinfo"] = page_evidence
            item["outputs"]["pdf"]["pdffonts"] = font_evidence
            if page_evidence["status"] == "failed":
                raise ValueError(f"pdfinfo verification failed: {page_evidence.get('error')}")
            if font_evidence["status"] == "failed":
                raise ValueError(f"PDF font verification failed: {font_evidence.get('error')}")
            if page_evidence["status"] == "pending":
                item["limitations"].append(page_evidence["reason"])
                item["pending"].append(page_evidence["reason"])
            if font_evidence["status"] == "pending":
                item["limitations"].append(font_evidence["reason"])
                item["pending"].append(font_evidence["reason"])
            preview_evidence = render_pdf_preview(pdf, preview, dpi)
            item["outputs"]["pdf"]["preview_render"] = preview_evidence
            if preview_evidence["status"] != "passed":
                if preview_evidence["status"] == "pending":
                    item["pending"].append(preview_evidence["error"])
                else:
                    item["errors"].append(f"PDF preview rendering failed: {preview_evidence.get('error')}")
            elif preview.is_file():
                verify_png(preview, item, dpi, (width, height), "preview_png", preview=True)
            else:
                item["errors"].append("pdftoppm reported success but preview file is missing")
        except Exception as exc:
            item["errors"].append(f"PDF verification failed: {type(exc).__name__}: {exc}")
    else:
        item["errors"].append(f"PDF was not produced successfully: {item['pdf_execution'].get('stderr', 'unknown exporter failure')}")
    item["status"] = "failed" if item["errors"] else ("verification_pending" if item["pending"] else "success")
    return item


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export every supplied SVG to real PNG and vector PDF. Preference: Inkscape, rsvg-convert, CairoSVG, then headless Chrome/Chromium+Poppler. Only the selected backend is tested; partial or unverified exports produce a record and nonzero exit.")
    parser.add_argument("--svg", required=True, action="append", nargs="+", metavar="PATH", help="SVG path(s); repeat --svg for additional panels")
    parser.add_argument("--output", required=True, help="Directory for PNG/PDF outputs, PDF-rendered previews, and export-record.json")
    parser.add_argument("--dpi", type=int, default=300, help="PNG dots per inch and pixel scaling relative to 96 CSS px/in (default: 300; minimum: 300)")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output = Path(args.output).expanduser().resolve()
    record_path = output / "export-record.json"
    files = [Path(value).expanduser().resolve() for group in args.svg for value in group]
    record: dict[str, Any] = {"status": "failed", "generator_version": VERSION, "dpi": args.dpi, "inputs": [str(path) for path in files], "backend_policy": {"preference": BACKEND_PREFERENCE, "selection": "first available backend; no automatic claim or test of lower-priority fallback success", "untested_fallback_success_claimed": False, "candidates": []}, "exports": [], "errors": [], "limitations": ["Openability, dimensions, pHYs, font embedding, decoded/nonblank previews and PDF token evidence do not establish scientific correctness or exact rendering fidelity.", "PDF page sizes use 72 pt/in; SVG CSS pixels use 96 px/in; preview rasterization may differ from explicit main-PNG dimensions by at most one pixel due to rounding.", "If pdfinfo or pdffonts is unavailable its check is explicitly pending and no corresponding claim is made; missing pdftoppm or Pillow prevents fully verified success."]}
    try:
        output.mkdir(parents=True, exist_ok=True)
        if args.dpi < 300:
            raise ValueError("--dpi must be at least 300")
        if not files:
            raise ValueError("At least one --svg path is required")
        missing = [str(path) for path in files if not path.is_file()]
        if missing:
            raise ValueError(f"SVG input(s) do not exist: {missing}")
        stems: set[str] = set()
        for path in files:
            if path.stem in stems:
                raise ValueError(f"Duplicate SVG stem would overwrite exports: {path.stem}")
            stems.add(path.stem)
        tool, candidates = discover_backends()
        record["backend_policy"]["candidates"] = candidates
        if tool is None:
            raise RuntimeError("No exporter available in preference order: Inkscape, rsvg-convert, CairoSVG, or headless Chrome/Chromium with pdftoppm")
        record["tool"] = {"name": tool[0], "version": tool[2], "backend": tool[1] if isinstance(tool[1], str) else "Python module"}
        for svg in files:
            try:
                record["exports"].append(export_one(tool, svg, output, args.dpi))
            except Exception as exc:
                record["exports"].append({"svg": str(svg), "status": "failed", "outputs": {}, "errors": [f"{type(exc).__name__}: {exc}"], "pending": []})
        failures = [item for item in record["exports"] if item["status"] != "success"]
        record["status"] = "success" if not failures and len(record["exports"]) == len(files) else "partial"
        if failures:
            record["errors"].append(f"{len(failures)} of {len(files)} SVG exports failed or lacked complete verification")
        atomic_json(record_path, record)
        if record["status"] != "success":
            print("ERROR: export incomplete or verification pending; inspect export-record.json", file=sys.stderr)
            return 1
        print(f"Exported and verified {len(files)} SVG file(s) with {tool[0]} to {output}")
        return 0
    except Exception as exc:
        record["errors"].append(f"{type(exc).__name__}: {exc}")
        try:
            output.mkdir(parents=True, exist_ok=True)
            atomic_json(record_path, record)
        except Exception as secondary:
            print(f"ERROR: could not save export failure record: {secondary}", file=sys.stderr)
        print(f"ERROR: export failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
