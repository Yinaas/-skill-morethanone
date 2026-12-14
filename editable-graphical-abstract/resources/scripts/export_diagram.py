#!/usr/bin/env python3
"""Fresh SVG→PDF, single-page PDF→300dpi PNG, and real PDF readback export."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import struct
import sys
sys.dont_write_bytecode = True
import tempfile
import xml.etree.ElementTree as ET
import zlib

from common import find_tool, load_json, run_command, save_json, sha256_file


def png_dimensions_and_dpi(path: Path) -> tuple[tuple[int, int] | None, float | None]:
    data = path.read_bytes()
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return None, None
    width, height = struct.unpack(">II", data[16:24])
    offset, dpi = 8, None
    while offset + 12 <= len(data):
        length = struct.unpack(">I", data[offset:offset + 4])[0]
        kind = data[offset + 4:offset + 8]
        if kind == b"pHYs" and length == 9:
            x_ppu, y_ppu, unit = struct.unpack(">IIB", data[offset + 8:offset + 17])
            if unit == 1:
                dpi = x_ppu * 0.0254
        offset += 12 + length
    return (width, height), dpi


def ensure_png_dpi(path: Path, dpi: int = 300) -> None:
    """Set standards-compliant pHYs metadata without changing rendered pixels."""
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Not a PNG file")
    chunks, offset = [], 8
    ppm = round(dpi / 0.0254)
    while offset + 12 <= len(data):
        length = struct.unpack(">I", data[offset:offset + 4])[0]
        chunk = data[offset:offset + 12 + length]
        if data[offset + 4:offset + 8] != b"pHYs":
            chunks.append(chunk)
            if data[offset + 4:offset + 8] == b"IHDR":
                payload = struct.pack(">IIB", ppm, ppm, 1)
                phys = b"pHYs" + payload
                chunks.append(struct.pack(">I", len(payload)) + phys + struct.pack(">I", zlib.crc32(phys) & 0xFFFFFFFF))
        offset += 12 + length
    temporary = path.with_suffix(".dpi.tmp")
    temporary.write_bytes(data[:8] + b"".join(chunks))
    os.replace(temporary, path)


def valid_pdf(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 8 and path.read_bytes()[:5] == b"%PDF-"


def convert_svg_to_pdf(svg: Path, pdf: Path, temp: Path) -> dict:
    attempts: list[dict] = []

    def accept(method: str, candidate: Path, attempt: dict) -> dict | None:
        attempt["output_confirmed"] = valid_pdf(candidate)
        attempts.append(attempt)
        if attempt["output_confirmed"]:
            shutil.copyfile(candidate, pdf)
            return {"status": "pass", "method": method, "attempts": attempts, "fresh_output": True}
        return None

    candidate = temp / "cairosvg.pdf"
    try:
        import cairosvg  # type: ignore
        try:
            cairosvg.svg2pdf(url=str(svg), write_to=str(candidate))
            accepted = accept("cairosvg", candidate, {"method": "cairosvg", "returncode": 0})
            if accepted:
                return accepted
        except Exception as exc:
            attempts.append({"method": "cairosvg", "status": "failed", "message": str(exc), "output_confirmed": False})
    except ImportError:
        attempts.append({"method": "cairosvg", "status": "unavailable", "output_confirmed": False})

    rsvg = find_tool("rsvg-convert")
    if rsvg:
        candidate = temp / "rsvg.pdf"
        result = run_command([rsvg, "-f", "pdf", "-o", str(candidate), str(svg)])
        accepted = accept("rsvg-convert", candidate, {"method": "rsvg-convert", "returncode": result["returncode"], "stderr": result["stderr"]})
        if accepted:
            return accepted
    else:
        attempts.append({"method": "rsvg-convert", "status": "unavailable", "output_confirmed": False})

    inkscape = find_tool("inkscape")
    if inkscape:
        candidate = temp / "inkscape.pdf"
        result = run_command([inkscape, str(svg), "--export-type=pdf", f"--export-filename={candidate}"], timeout=180)
        accepted = accept("inkscape", candidate, {"method": "inkscape", "returncode": result["returncode"], "stderr": result["stderr"]})
        if accepted:
            return accepted
    else:
        attempts.append({"method": "inkscape", "status": "unavailable", "output_confirmed": False})

    office = find_tool("libreoffice", "soffice")
    if office:
        source_copy = temp / "office-source.svg"
        shutil.copyfile(svg, source_copy)
        profile = temp / "office-profile"
        result = run_command([office, "--headless", f"-env:UserInstallation={profile.as_uri()}", "--convert-to", "pdf", "--outdir", str(temp), str(source_copy)], timeout=180)
        candidate = temp / "office-source.pdf"
        accepted = accept("office-renderer", candidate, {"method": "office-renderer", "returncode": result["returncode"], "stdout": result["stdout"], "stderr": result["stderr"]})
        if accepted:
            return accepted
    else:
        attempts.append({"method": "office-renderer", "status": "unavailable", "output_confirmed": False})
    return {"status": "fail", "message": "No SVG-to-PDF backend produced a fresh, valid PDF", "attempts": attempts}


def inspect_pdf(pdf: Path) -> dict:
    """Enforce one page using pdfinfo or a declared pypdf fallback."""
    pdfinfo = find_tool("pdfinfo")
    if pdfinfo:
        result = run_command([pdfinfo, str(pdf)])
        report: dict = {"status": "pass" if result["returncode"] == 0 else "fail", "method": "pdfinfo", "stdout_bytes": result.get("stdout_bytes"), "stderr": result["stderr"]}
        if result["returncode"] == 0:
            for line in result["stdout"].splitlines():
                if line.startswith(("Pages:", "Page size:")):
                    key, value = line.split(":", 1)
                    report[key.lower().replace(" ", "_")] = value.strip()
            try:
                report["page_count"] = int(report["pages"])
            except (KeyError, ValueError):
                report["status"] = "fail"
                report["message"] = "pdfinfo did not expose a parseable page count"
        return report
    try:
        from pypdf import PdfReader  # type: ignore
        reader = PdfReader(str(pdf))
        box = reader.pages[0].mediabox if reader.pages else None
        report = {"status": "pass", "method": "pypdf fallback (pdfinfo unavailable)", "page_count": len(reader.pages), "pages": str(len(reader.pages))}
        if box:
            report["page_width_pt"] = float(box.width)
            report["page_height_pt"] = float(box.height)
        return report
    except ImportError:
        return {"status": "fail", "message": "Cannot enforce single-page PDF: both pdfinfo and pypdf are unavailable"}
    except Exception as exc:
        return {"status": "fail", "message": f"PDF page inspection failed: {exc}"}


def check_pdf_fonts(pdf: Path) -> dict:
    pdffonts = find_tool("pdffonts")
    if not pdffonts:
        return {"status": "unknown", "message": "pdffonts unavailable; embedding not proven and not silently treated as checked"}
    result = run_command([pdffonts, str(pdf)])
    if result["returncode"] != 0:
        return {"status": "fail", "message": result["stderr"], "stdout": result["stdout"]}
    rows = []
    for line in result["stdout"].splitlines()[2:]:
        match = re.search(r"\s+(yes|no)\s+(yes|no)\s+(yes|no)\s+\d+\s+\d+\s*$", line)
        if match:
            rows.append({"font": line.split()[0], "embedded": match.group(1), "subset": match.group(2), "unicode": match.group(3)})
    if not rows:
        return {"status": "fail", "message": "No text fonts detected; PDF may contain outlines or no real text", "raw": result["stdout"]}
    not_embedded = [row["font"] for row in rows if row["embedded"] != "yes"]
    return {"status": "pass" if not not_embedded else "fail", "fonts": rows, "not_embedded": not_embedded, "stdout_bytes": result.get("stdout_bytes")}


def render_pdf_to_png(pdf: Path, target: Path, dpi: int, preview: bool = False) -> dict:
    pdftoppm = find_tool("pdftoppm")
    if not pdftoppm:
        return {"status": "fail", "message": "pdftoppm unavailable; no real PDF raster readback can be claimed"}
    if target.exists():
        target.unlink()
    base = target.with_suffix("")
    result = run_command([pdftoppm, "-png", "-r", str(dpi), "-singlefile", str(pdf), str(base)], timeout=240)
    fresh = target.is_file() and target.stat().st_size > 0
    if result["returncode"] != 0 or not fresh:
        return {"status": "fail", "returncode": result["returncode"], "stderr": result["stderr"], "fresh_output": fresh}
    if not preview:
        ensure_png_dpi(target, dpi)
    return {"status": "pass", "method": "pdftoppm", "requested_dpi": dpi, "readback": preview, "fresh_output": True}


def png_structure(path: Path) -> dict:
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Invalid PNG signature")
    offset, seen_iend, idat = 8, False, []
    while offset + 12 <= len(data):
        length = struct.unpack(">I", data[offset:offset + 4])[0]
        kind = data[offset + 4:offset + 8]
        payload = data[offset + 8:offset + 8 + length]
        crc = struct.unpack(">I", data[offset + 8 + length:offset + 12 + length])[0]
        if zlib.crc32(kind + payload) & 0xFFFFFFFF != crc:
            raise ValueError(f"PNG CRC mismatch in {kind!r}")
        if kind == b"IDAT":
            idat.append(payload)
        if kind == b"IEND":
            seen_iend = True
        offset += 12 + length
    if not seen_iend or not idat:
        raise ValueError("PNG lacks IDAT or IEND")
    return {"idat_bytes": sum(map(len, idat)), "crc_valid": True}


def stdlib_nonblank_png(path: Path) -> dict:
    """Decode common 8-bit non-interlaced pdftoppm PNGs when Pillow is absent."""
    data = path.read_bytes()
    width, height = struct.unpack(">II", data[16:24])
    depth, color, interlace = data[24], data[25], data[28]
    channels = {0: 1, 2: 3, 4: 2, 6: 4}.get(color)
    if depth != 8 or interlace != 0 or channels is None:
        raise ValueError(f"Stdlib fallback supports 8-bit non-interlaced grayscale/RGB(A), got depth={depth}, color={color}, interlace={interlace}")
    compressed = []
    offset = 8
    while offset + 12 <= len(data):
        length = struct.unpack(">I", data[offset:offset + 4])[0]
        if data[offset + 4:offset + 8] == b"IDAT":
            compressed.append(data[offset + 8:offset + 8 + length])
        offset += 12 + length
    raw = zlib.decompress(b"".join(compressed))
    stride = width * channels
    if len(raw) != height * (stride + 1):
        raise ValueError("Decoded PNG scanline size mismatch")
    previous = bytearray(stride)
    extrema: list[list[int]] | None = None
    position = 0
    for _ in range(height):
        filter_type = raw[position]
        scan = bytearray(raw[position + 1:position + 1 + stride])
        position += stride + 1
        for index in range(stride):
            left = scan[index - channels] if index >= channels else 0
            up = previous[index]
            upper_left = previous[index - channels] if index >= channels else 0
            if filter_type == 1:
                scan[index] = (scan[index] + left) & 255
            elif filter_type == 2:
                scan[index] = (scan[index] + up) & 255
            elif filter_type == 3:
                scan[index] = (scan[index] + ((left + up) // 2)) & 255
            elif filter_type == 4:
                estimate = left + up - upper_left
                pa, pb, pc = abs(estimate - left), abs(estimate - up), abs(estimate - upper_left)
                predictor = left if pa <= pb and pa <= pc else up if pb <= pc else upper_left
                scan[index] = (scan[index] + predictor) & 255
            elif filter_type != 0:
                raise ValueError(f"Unknown PNG filter {filter_type}")
        current = [[min(scan[channel::channels]), max(scan[channel::channels])] for channel in range(channels)]
        if extrema is None:
            extrema = current
        else:
            extrema = [[min(old[0], new[0]), max(old[1], new[1])] for old, new in zip(extrema, current)]
        previous = scan
    return {"nonblank_pixel_evidence": any(low != high for low, high in extrema or []), "extrema": extrema, "decode_method": "stdlib zlib/filter fallback"}


def check_pixels(path: Path) -> dict:
    dimensions, dpi = png_dimensions_and_dpi(path)
    if not dimensions:
        return {"status": "fail", "message": "Invalid PNG signature or IHDR"}
    result = {"status": "pass", "dimensions_px": dimensions, "dpi": dpi, "bytes": path.stat().st_size}
    try:
        result.update(png_structure(path))
        try:
            from PIL import Image  # type: ignore
            with Image.open(path) as image:
                image.verify()
            with Image.open(path) as image:
                sample = image.convert("RGB")
                sample.thumbnail((600, 600))
                extrema = sample.getextrema()
            result.update({"nonblank_pixel_evidence": any(low != high for low, high in extrema), "extrema": extrema, "decode_method": "Pillow"})
        except ImportError:
            result.update(stdlib_nonblank_png(path))
        if not result["nonblank_pixel_evidence"]:
            result["status"] = "fail"
            result["message"] = "Rendered PNG is blank or uniform"
    except Exception as exc:
        result["status"] = "fail"
        result["message"] = f"PNG decode/nonblank validation failed: {exc}"
    return result


def check_svg_colors(svg: Path) -> dict:
    root = ET.parse(svg).getroot()
    colors, invalid = set(), []
    for element in root.iter():
        for attribute in ("fill", "stroke"):
            value = element.attrib.get(attribute)
            if not value or value in {"none", "transparent"} or value.startswith("url("):
                continue
            if re.fullmatch(r"#[0-9A-Fa-f]{6}", value):
                colors.add(value.upper())
            else:
                invalid.append({"element": element.attrib.get("id"), "attribute": attribute, "value": value})
    return {"status": "pass" if not invalid else "fail", "color_space": "sRGB hexadecimal source colors", "colors": sorted(colors), "invalid_values": invalid}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--svg", required=True)
    parser.add_argument("--outdir", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--dpi", type=int, default=300)
    args = parser.parse_args()
    if args.dpi != 300:
        parser.error("graphical_abstract requires exactly --dpi 300")
    svg, outdir = Path(args.svg).resolve(), Path(args.outdir).resolve()
    outdir.mkdir(parents=True, exist_ok=True)
    pdf, png, preview = outdir / "figure.pdf", outdir / "figure.png", outdir / "preview.png"
    for old in (pdf, png, preview):
        if old.exists():
            old.unlink()
    report = {"status": "failed", "source_svg": str(svg), "source_sha256": sha256_file(svg), "requested_dpi": 300, "stale_outputs_removed": True}
    checklist_path = Path(__file__).resolve().parents[1] / "export_checklist.json"
    report["checklist"] = load_json(checklist_path)
    report["color_checks"] = check_svg_colors(svg)
    save_json(args.report, report)
    temp_path = Path(tempfile.mkdtemp(prefix=".export-", dir=outdir))
    try:
        report["svg_to_pdf"] = convert_svg_to_pdf(svg, pdf, temp_path)
        save_json(args.report, report)
        if valid_pdf(pdf):
            report["pdf"] = {"path": str(pdf), "bytes": pdf.stat().st_size, "sha256": sha256_file(pdf), "format_signature": pdf.read_bytes()[:8].decode("latin-1"), "fresh_output": True}
            report["pdf_page_checks"] = inspect_pdf(pdf)
            if report["pdf_page_checks"].get("page_count") != 1:
                report["pdf_page_checks"]["status"] = "fail"
                report["pdf_page_checks"]["message"] = f"Expected exactly one page, got {report['pdf_page_checks'].get('page_count')}"
            else:
                report["pdf_page_checks"]["status"] = "pass"
            report["font_embedding"] = check_pdf_fonts(pdf)
            if report["pdf_page_checks"]["status"] == "pass":
                report["pdf_to_png_300dpi"] = render_pdf_to_png(pdf, png, 300)
                report["pdf_readback_preview"] = render_pdf_to_png(pdf, preview, 144, preview=True)
            else:
                report["pdf_to_png_300dpi"] = {"status": "fail", "message": "Raster export refused until one-page PDF is proven"}
                report["pdf_readback_preview"] = {"status": "fail", "message": "Readback refused until one-page PDF is proven"}
        else:
            report["pdf_page_checks"] = {"status": "fail", "message": "Fresh PDF was not created"}
            report["font_embedding"] = {"status": "fail", "message": "Fresh PDF was not created"}
            report["pdf_to_png_300dpi"] = {"status": "fail", "message": "No PDF to rasterize"}
            report["pdf_readback_preview"] = {"status": "fail", "message": "No PDF to read back"}
        report["png"] = {"path": str(png), **check_pixels(png)} if png.exists() else {"status": "fail", "message": "Fresh PNG was not created"}
        if png.exists():
            dimensions, dpi = png_dimensions_and_dpi(png)
            if dpi is None or abs(dpi - 300) > 0.02:
                report["png"]["status"] = "fail"
                report["png"]["message"] = f"PNG pHYs resolution is {dpi}, not 300 dpi"
            page = report.get("pdf_page_checks", {})
            page_size = page.get("page_size", "")
            match = re.search(r"([0-9.]+)\s+x\s+([0-9.]+)\s+pts", page_size)
            if match and dimensions:
                pw, ph = map(float, match.groups())
                expected = (round(pw * 300 / 72), round(ph * 300 / 72))
                report["png"]["expected_dimensions_from_pdf"] = expected
                if abs(dimensions[0] - expected[0]) > 1 or abs(dimensions[1] - expected[1]) > 1:
                    report["png"]["status"] = "fail"
                    report["png"]["message"] = f"PNG dimensions {dimensions} differ from 300-dpi PDF expectation {expected}"
            elif page.get("page_width_pt") and dimensions:
                expected = (round(float(page["page_width_pt"]) * 300 / 72), round(float(page["page_height_pt"]) * 300 / 72))
                report["png"]["expected_dimensions_from_pdf"] = expected
                if abs(dimensions[0] - expected[0]) > 1 or abs(dimensions[1] - expected[1]) > 1:
                    report["png"]["status"] = "fail"
            svg_root = ET.parse(svg).getroot()
            sw, sh = float(svg_root.attrib["width"]), float(svg_root.attrib["height"])
            if dimensions and abs((dimensions[0] / dimensions[1]) - (sw / sh)) > 0.002:
                report["png"]["status"] = "fail"
                report["png"]["message"] = "PNG and SVG aspect ratios differ"
            report["png"]["svg_aspect_ratio"] = sw / sh
        report["preview"] = {"path": str(preview), **check_pixels(preview)} if preview.exists() else {"status": "fail", "message": "Real PDF readback preview was not created"}
        if preview.exists() and png.exists() and report["preview"].get("dimensions_px") == report["png"].get("dimensions_px"):
            report["preview"]["status"] = "fail"
            report["preview"]["message"] = "Preview must be an independent lower-resolution PDF readback, not a copied 300-dpi PNG"
        required = [report.get("svg_to_pdf", {}), report.get("pdf_page_checks", {}), report.get("pdf_to_png_300dpi", {}), report.get("pdf_readback_preview", {}), report.get("png", {}), report.get("preview", {}), report.get("color_checks", {})]
        critical_pass = all(item.get("status") == "pass" for item in required)
        font_status = report.get("font_embedding", {}).get("status")
        report["status"] = "pass" if critical_pass and font_status == "pass" else "fail"
        report["outputs"] = {"svg": str(svg), "pdf": str(pdf), "png": str(png), "preview": str(preview)}
        save_json(args.report, report)
        print(json.dumps({"status": report["status"], "report": args.report}, ensure_ascii=False))
        return 0 if report["status"] == "pass" else 1
    finally:
        shutil.rmtree(temp_path, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
