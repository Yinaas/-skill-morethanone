#!/usr/bin/env python3
"""Export SVG to PDF and 300-dpi PNG, then render the PDF back to a preview."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import struct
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
            break
        offset += 12 + length
    return (width, height), dpi


def ensure_png_dpi(path: Path, dpi: int = 300) -> None:
    """Write standards-compliant pHYs metadata without changing rendered pixels."""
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


def convert_svg_to_pdf(svg: Path, pdf: Path, temp: Path) -> dict:
    attempts = []
    try:
        import cairosvg  # type: ignore
        cairosvg.svg2pdf(url=str(svg), write_to=str(pdf))
        return {"status": "pass", "method": "cairosvg", "attempts": attempts}
    except ImportError:
        attempts.append({"method": "cairosvg", "status": "unavailable"})
    except Exception as exc:
        attempts.append({"method": "cairosvg", "status": "failed", "message": str(exc)})
    rsvg = find_tool("rsvg-convert")
    if rsvg:
        result = run_command([rsvg, "-f", "pdf", "-o", str(pdf), str(svg)])
        attempts.append({"method": "rsvg-convert", "returncode": result["returncode"], "stderr": result["stderr"]})
        if result["returncode"] == 0 and pdf.stat().st_size:
            return {"status": "pass", "method": "rsvg-convert", "attempts": attempts}
    inkscape = find_tool("inkscape")
    if inkscape:
        result = run_command([inkscape, str(svg), "--export-type=pdf", f"--export-filename={pdf}"], timeout=180)
        attempts.append({"method": "inkscape", "returncode": result["returncode"], "stderr": result["stderr"]})
        if result["returncode"] == 0 and pdf.exists() and pdf.stat().st_size:
            return {"status": "pass", "method": "inkscape", "attempts": attempts}
    office = find_tool("libreoffice", "soffice")
    if office:
        source_copy = temp / "source.svg"
        shutil.copyfile(svg, source_copy)
        profile = temp / "office-profile"
        result = run_command([office, "--headless", f"-env:UserInstallation={profile.as_uri()}", "--convert-to", "pdf", "--outdir", str(temp), str(source_copy)], timeout=180)
        generated = temp / "source.pdf"
        attempts.append({"method": "office-renderer", "returncode": result["returncode"], "stdout": result["stdout"], "stderr": result["stderr"]})
        if result["returncode"] == 0 and generated.exists() and generated.stat().st_size:
            shutil.copyfile(generated, pdf)
            return {"status": "pass", "method": "office-renderer", "attempts": attempts}
    return {"status": "fail", "message": "No declared SVG-to-PDF backend succeeded", "attempts": attempts}


def render_pdf_to_png(pdf: Path, target: Path, dpi: int, preview: bool = False) -> dict:
    pdftoppm = find_tool("pdftoppm")
    if not pdftoppm:
        return {"status": "fail", "message": "pdf-render-tool pdftoppm is unavailable"}
    base = target.with_suffix("")
    result = run_command([pdftoppm, "-png", "-r", str(dpi), "-singlefile", str(pdf), str(base)], timeout=240)
    if result["returncode"] != 0 or not target.exists() or not target.stat().st_size:
        return {"status": "fail", "returncode": result["returncode"], "stderr": result["stderr"]}
    if not preview:
        ensure_png_dpi(target, dpi)
    return {"status": "pass", "method": "pdftoppm", "requested_dpi": dpi, "readback": preview}


def check_pdf_fonts(pdf: Path) -> dict:
    pdffonts = find_tool("pdffonts")
    if not pdffonts:
        return {"status": "unknown", "message": "pdffonts unavailable; font embedding not proven"}
    result = run_command([pdffonts, str(pdf)])
    if result["returncode"] != 0:
        return {"status": "fail", "message": result["stderr"]}
    rows = []
    for line in result["stdout"].splitlines()[2:]:
        match = re.search(r"\s+(yes|no)\s+(yes|no)\s+(yes|no)\s+\d+\s+\d+\s*$", line)
        if match:
            rows.append({"font": line.split()[0], "embedded": match.group(1), "subset": match.group(2), "unicode": match.group(3)})
    if not rows:
        return {"status": "fail", "message": "No embedded text fonts detected; PDF may contain outlines or no text", "raw": result["stdout"]}
    not_embedded = [row["font"] for row in rows if row["embedded"] != "yes"]
    return {"status": "pass" if not not_embedded else "fail", "fonts": rows, "not_embedded": not_embedded}


def check_pixels(path: Path) -> dict:
    dimensions, dpi = png_dimensions_and_dpi(path)
    if not dimensions:
        return {"status": "fail", "message": "Invalid PNG signature or IHDR"}
    result = {"status": "pass", "dimensions_px": dimensions, "dpi": dpi, "bytes": path.stat().st_size}
    try:
        from PIL import Image, ImageStat  # type: ignore
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            sample = image.convert("RGB")
            sample.thumbnail((600, 600))
            extrema = sample.getextrema()
            result["nonblank_pixel_evidence"] = any(low != high for low, high in extrema)
            if not result["nonblank_pixel_evidence"]:
                result["status"] = "fail"
                result["message"] = "Rendered preview is blank or uniform"
    except ImportError:
        result["pixel_decode"] = "PIL unavailable; PNG structure checked only"
    except Exception as exc:
        result["status"] = "fail"
        result["message"] = f"PNG decode failed: {exc}"
    return result


def check_svg_colors(svg: Path) -> dict:
    root = ET.parse(svg).getroot()
    colors = set()
    invalid = []
    for element in root.iter():
        for attribute in ("fill", "stroke"):
            value = element.attrib.get(attribute)
            if not value or value in {"none", "transparent"} or value.startswith("url("):
                continue
            if re.match(r"^#[0-9A-Fa-f]{6}$", value):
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
        parser.error("This workorder requires exactly --dpi 300")
    svg, outdir = Path(args.svg).resolve(), Path(args.outdir).resolve()
    outdir.mkdir(parents=True, exist_ok=True)
    pdf, png, preview = outdir / "diagram.pdf", outdir / "diagram.png", outdir / "preview.png"
    report = {"status": "failed", "source_svg": str(svg), "source_sha256": sha256_file(svg), "requested_dpi": 300}
    report["color_checks"] = check_svg_colors(svg)
    save_json(args.report, report)
    temp_path = Path(tempfile.mkdtemp(prefix=".export-", dir=outdir))
    try:
        report["svg_to_pdf"] = convert_svg_to_pdf(svg, pdf, temp_path)
        save_json(args.report, report)
        if pdf.exists() and pdf.stat().st_size:
            report["pdf"] = {"path": str(pdf), "bytes": pdf.stat().st_size, "sha256": sha256_file(pdf), "format_signature": pdf.read_bytes()[:8].decode("latin-1")}
            pdfinfo = find_tool("pdfinfo")
            if pdfinfo:
                info = run_command([pdfinfo, str(pdf)])
                if info["returncode"] == 0:
                    for line in info["stdout"].splitlines():
                        if line.startswith(("Pages:", "Page size:")):
                            key, value = line.split(":", 1)
                            report["pdf"][key.lower().replace(" ", "_")] = value.strip()
            report["font_embedding"] = check_pdf_fonts(pdf)
            report["pdf_to_png_300dpi"] = render_pdf_to_png(pdf, png, 300)
            report["pdf_readback_preview"] = render_pdf_to_png(pdf, preview, 144, preview=True)
        else:
            report["font_embedding"] = {"status": "fail", "message": "PDF was not created"}
        if png.exists():
            report["png"] = {"path": str(png), **check_pixels(png)}
            dimensions, dpi = png_dimensions_and_dpi(png)
            if dpi is None or abs(dpi - 300) > 0.02:
                report["png"]["status"] = "fail"
                report["png"]["message"] = f"PNG pHYs resolution is {dpi}, not 300 dpi"
        else:
            report["png"] = {"status": "fail", "message": "PNG was not created"}
        if preview.exists():
            report["preview"] = {"path": str(preview), **check_pixels(preview)}
        else:
            report["preview"] = {"status": "fail", "message": "PDF readback preview was not created"}
        required = [report.get("svg_to_pdf", {}), report.get("font_embedding", {}), report.get("pdf_to_png_300dpi", {}), report.get("pdf_readback_preview", {}), report.get("png", {}), report.get("preview", {}), report.get("color_checks", {})]
        report["status"] = "pass" if all(item.get("status") == "pass" for item in required) else "fail"
        layout_path = svg.with_suffix(".layout.json")
        if layout_path.exists():
            report["font_discovery"] = load_json(layout_path).get("font", {})
        report["outputs"] = {"svg": str(svg), "pdf": str(pdf), "png": str(png), "preview": str(preview)}
        save_json(args.report, report)
        print(json.dumps({"status": report["status"], "report": args.report}, ensure_ascii=False))
        return 0 if report["status"] == "pass" else 1
    finally:
        shutil.rmtree(temp_path, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
