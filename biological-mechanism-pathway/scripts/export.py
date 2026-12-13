#!/usr/bin/env python3
"""Export real PNG and vector PDF files, recording tools and verifiable evidence."""

from __future__ import annotations

import argparse
import binascii
import hashlib
import importlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
from typing import Any
import xml.etree.ElementTree as ET
import zlib

VERSION = "1.1.0"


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
        resolution = {"pixels_per_unit_x": x, "pixels_per_unit_y": y, "unit": unit, "dpi_x": x * 0.0254 if unit == 1 else None, "dpi_y": y * 0.0254 if unit == 1 else None}
    return {"openable": True, "signature": "PNG", "width_px": width, "height_px": height, "bit_depth": depth, "color_type": color, "compression": compression, "filter": filtering, "interlace": interlace, "resolution": resolution, "chunks": [kind.decode("ascii") for kind, _ in chunks]}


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
    return {"openable": openable, "vector_evidence": {"likely_vector": bool(openable and page_tokens and path_ops and not image_tokens), **evidence}, "limitation": "Token inspection supports vector content but does not prove visual/scientific correctness or full PDF conformance."}


def command_version(executable: str) -> str | None:
    try:
        result = subprocess.run([executable, "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=15, check=False)
        return (result.stdout.strip().splitlines() or [None])[0]
    except (OSError, subprocess.TimeoutExpired):
        return None


def choose_tool() -> tuple[str, Any, str | None] | None:
    try:
        module = importlib.import_module("cairosvg")
        return "cairosvg", module, getattr(module, "__version__", "unknown")
    except (ImportError, OSError):
        pass
    for name in ("rsvg-convert", "inkscape"):
        executable = shutil.which(name)
        if executable:
            return name, executable, command_version(executable)
    return None


def run_command(arguments: list[str]) -> dict[str, Any]:
    try:
        result = subprocess.run(arguments, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=120, check=False)
        return {"returncode": result.returncode, "stdout": result.stdout[-4000:], "stderr": result.stderr[-4000:]}
    except subprocess.TimeoutExpired as exc:
        return {"returncode": None, "stdout": "", "stderr": f"Timed out after {exc.timeout} seconds"}
    except OSError as exc:
        return {"returncode": None, "stdout": "", "stderr": str(exc)}


def export_one(tool: tuple[str, Any, str | None], svg: Path, output: Path, dpi: int) -> dict[str, Any]:
    name, backend, version = tool
    css_width, css_height, _, _ = svg_dimensions(svg)
    width, height = max(1, round(css_width * dpi / 96)), max(1, round(css_height * dpi / 96))
    png = output / f"{svg.stem}.png"
    pdf = output / f"{svg.stem}.pdf"
    item: dict[str, Any] = {"svg": str(svg), "svg_sha256": sha256(svg), "tool": name, "tool_version": version, "dpi_requested": dpi, "css_dimensions": {"width": css_width, "height": css_height}, "expected_pixel_dimensions": {"width": width, "height": height}, "outputs": {}, "errors": []}
    output.mkdir(parents=True, exist_ok=True)
    if name == "cairosvg":
        parameters = {"url": str(svg), "write_to": str(png), "output_width": width, "output_height": height, "dpi": dpi}
        item["png_parameters"] = parameters
        try:
            backend.svg2png(**parameters)
            item["png_execution"] = {"returncode": 0}
        except Exception as exc:
            item["png_execution"] = {"returncode": None, "stderr": f"{type(exc).__name__}: {exc}"}
        pdf_parameters = {"url": str(svg), "write_to": str(pdf), "dpi": dpi}
        item["pdf_parameters"] = pdf_parameters
        try:
            backend.svg2pdf(**pdf_parameters)
            item["pdf_execution"] = {"returncode": 0}
        except Exception as exc:
            item["pdf_execution"] = {"returncode": None, "stderr": f"{type(exc).__name__}: {exc}"}
    elif name == "rsvg-convert":
        png_arguments = [backend, "--format=png", f"--output={png}", f"--dpi-x={dpi}", f"--dpi-y={dpi}", f"--width={width}", f"--height={height}", str(svg)]
        pdf_arguments = [backend, "--format=pdf", f"--output={pdf}", f"--dpi-x={dpi}", f"--dpi-y={dpi}", str(svg)]
        item["png_parameters"], item["pdf_parameters"] = png_arguments, pdf_arguments
        item["png_execution"], item["pdf_execution"] = run_command(png_arguments), run_command(pdf_arguments)
    else:
        png_arguments = [backend, str(svg), "--export-type=png", f"--export-filename={png}", f"--export-width={width}", f"--export-height={height}", f"--export-dpi={dpi}"]
        pdf_arguments = [backend, str(svg), "--export-type=pdf", f"--export-filename={pdf}"]
        item["png_parameters"], item["pdf_parameters"] = png_arguments, pdf_arguments
        item["png_execution"], item["pdf_execution"] = run_command(png_arguments), run_command(pdf_arguments)
    if png.is_file() and item["png_execution"].get("returncode") == 0:
        try:
            resolution_write = set_png_resolution(png, dpi)
            checks = png_evidence(png)
            # pHYs replacement changes the bytes. Verify first; only then hash the final file.
            actual = checks
            if (actual["width_px"], actual["height_px"]) != (width, height):
                raise ValueError(f"PNG dimensions {actual['width_px']}x{actual['height_px']} do not match requested {width}x{height}")
            resolution = actual.get("resolution") or {}
            if (resolution.get("dpi_x") or 0) + 0.01 < dpi or (resolution.get("dpi_y") or 0) + 0.01 < dpi:
                raise ValueError("PNG physical resolution is below requested dpi")
            item["outputs"]["png"] = {"path": str(png), "size": png.stat().st_size, "sha256": sha256(png), "resolution_write": resolution_write, "checks": checks}
        except Exception as exc:
            item["errors"].append(f"PNG verification failed: {type(exc).__name__}: {exc}")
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
        except Exception as exc:
            item["errors"].append(f"PDF verification failed: {type(exc).__name__}: {exc}")
    else:
        item["errors"].append(f"PDF was not produced successfully: {item['pdf_execution'].get('stderr', 'unknown exporter failure')}")
    item["status"] = "success" if not item["errors"] else "failed"
    return item


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export every supplied SVG to real PNG and vector PDF. CairoSVG is preferred; installed rsvg-convert or Inkscape are fallbacks. Partial exports produce a record and a nonzero exit.")
    parser.add_argument("--svg", required=True, action="append", nargs="+", metavar="PATH", help="SVG path(s); repeat --svg for additional panels")
    parser.add_argument("--output", required=True, help="Directory for PNG/PDF outputs and export-record.json")
    parser.add_argument("--dpi", type=int, default=300, help="PNG dots per inch and pixel scaling relative to 96 CSS px/in (default: 300; minimum: 300)")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output = Path(args.output).expanduser().resolve()
    record_path = output / "export-record.json"
    files = [Path(value).expanduser().resolve() for group in args.svg for value in group]
    record: dict[str, Any] = {"status": "failed", "generator_version": VERSION, "dpi": args.dpi, "inputs": [str(path) for path in files], "exports": [], "errors": [], "limitations": ["Openability, dimensions, pHYs and PDF token evidence do not establish scientific correctness or rendering fidelity."]}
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
        tool = choose_tool()
        if tool is None:
            raise RuntimeError("No exporter available: CairoSVG import failed and neither rsvg-convert nor inkscape was found in PATH")
        record["tool"] = {"name": tool[0], "version": tool[2], "backend": tool[1] if isinstance(tool[1], str) else "Python module"}
        for svg in files:
            try:
                record["exports"].append(export_one(tool, svg, output, args.dpi))
            except Exception as exc:
                record["exports"].append({"svg": str(svg), "status": "failed", "outputs": {}, "errors": [f"{type(exc).__name__}: {exc}"]})
        failures = [item for item in record["exports"] if item["status"] != "success"]
        record["status"] = "success" if not failures and len(record["exports"]) == len(files) else "partial"
        if failures:
            record["errors"].append(f"{len(failures)} of {len(files)} SVG exports failed or lacked verification")
        atomic_json(record_path, record)
        if record["status"] != "success":
            print("ERROR: export incomplete; inspect export-record.json", file=sys.stderr)
            return 1
        print(f"Exported {len(files)} SVG file(s) with {tool[0]} to {output}")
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
