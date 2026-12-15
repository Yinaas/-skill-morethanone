#!/usr/bin/env python3
"""Export a PPTX to a real PDF and per-page PNGs with LibreOffice.

Rendering uses an isolated LibreOffice profile and verifies package/PDF/PNG
counts and dimensions.  Fontconfig observations are reported as observations,
never as proof of visual fidelity.  PDF and PNG artifacts are runtime outputs.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from build_deck import slide_part_map
from common import file_record, issue, read_json, relative_output, sha256_file, utc_now, write_json

WORK = Path("/app/work")
OUTPUT = Path("/app/output")
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"


class RenderFailure(Exception):
    pass


def command_record(executable: str, arguments: list[str], timeout: int = 60,
                   full_stdout: bool = False) -> dict[str, Any]:
    command = [executable] + arguments
    record: dict[str, Any] = {"command": command, "status": "started"}
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
        record.update({"returncode": completed.returncode,
                       "stdout": completed.stdout if full_stdout else completed.stdout[-8000:],
                       "stderr": completed.stderr[-8000:],
                       "status": "completed" if completed.returncode == 0 else "failed"})
    except subprocess.TimeoutExpired as exc:
        record.update({"status": "timeout", "returncode": None,
                       "stdout": str(exc.stdout or ""), "stderr": str(exc.stderr or "")})
    except OSError as exc:
        record.update({"status": "not_available", "returncode": None, "error": str(exc)})
    return record


def probe() -> dict[str, Any]:
    libreoffice = shutil.which("libreoffice") or shutil.which("soffice")
    return {
        "libreoffice": libreoffice,
        "pdftoppm": shutil.which("pdftoppm"),
        "pdfinfo": shutil.which("pdfinfo"),
        "fc-list": shutil.which("fc-list"),
        "fc-match": shutil.which("fc-match"),
        "fitz": importlib.util.find_spec("fitz") is not None,
    }


def version_records(tools: dict[str, Any]) -> list[dict[str, Any]]:
    records = []
    if tools.get("libreoffice"):
        record = command_record(tools["libreoffice"], ["--version"], 30)
        record["tool"] = "libreoffice"
        records.append(record)
    if tools.get("pdftoppm"):
        record = command_record(tools["pdftoppm"], ["-v"], 30)
        record["tool"] = "pdftoppm"
        records.append(record)
    if tools.get("pdfinfo"):
        record = command_record(tools["pdfinfo"], ["-v"], 30)
        record["tool"] = "pdfinfo"
        records.append(record)
    for name in ("fc-list", "fc-match"):
        if tools.get(name):
            record = command_record(tools[name], ["--version"], 30)
            record["tool"] = name
            records.append(record)
    if tools.get("fitz"):
        try:
            import fitz
            records.append({"tool": "fitz", "status": "completed",
                            "version": getattr(fitz, "__version__", getattr(fitz, "VersionBind", "unknown"))})
        except Exception as exc:
            records.append({"tool": "fitz", "status": "failed", "error": str(exc)})
    return records


def normalized_family(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())


def inspect_fonts(deck: Path, tools: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Inspect actual PPTX declarations, theme tokens, and Fontconfig matches."""
    direct: dict[str, set[str]] = {}
    theme: dict[str, str] = {}
    theme_details: list[dict[str, Any]] = []
    with zipfile.ZipFile(deck) as archive:
        for name in archive.namelist():
            if not name.startswith("ppt/") or not name.endswith(".xml"):
                continue
            try:
                root = ET.fromstring(archive.read(name))
            except ET.ParseError:
                continue
            for tag in ("latin", "ea", "cs", "font"):
                # Theme script-supplement fonts cover many languages that the
                # deck may never use. They are not page-level declarations;
                # major/minor latin/ea/cs defaults are collected separately.
                if name.startswith("ppt/theme/") and tag == "font":
                    continue
                for node in root.findall(".//{%s}%s" % (A_NS, tag)):
                    typeface = (node.attrib.get("typeface") or "").strip()
                    if not typeface:
                        continue
                    direct.setdefault(typeface, set()).add(name)
            if name.startswith("ppt/theme/"):
                for role in ("majorFont", "minorFont"):
                    for tag in ("latin", "ea", "cs"):
                        node = root.find(".//{%s}%s/{%s}%s" % (A_NS, role, A_NS, tag))
                        if node is not None:
                            value = (node.attrib.get("typeface") or "").strip()
                            key = ("mj" if role == "majorFont" else "mn") + "-" + tag
                            theme[key] = value
                            theme_details.append({"theme_part": name, "role": role, "script": tag, "typeface": value})
    resolved: dict[str, dict[str, Any]] = {}
    for requested, parts in direct.items():
        token = requested.lstrip("+")
        actual = theme.get(token, "") if requested.startswith("+") else requested
        resolved[requested] = {"requested": requested, "resolved": actual or None,
                               "declared_in": sorted(parts), "theme_token": requested.startswith("+")}
    # Include theme defaults even when no run explicitly repeats their typeface.
    for token, actual in theme.items():
        requested = "+" + token
        if actual and requested not in resolved:
            resolved[requested] = {"requested": requested, "resolved": actual,
                                   "declared_in": sorted({item["theme_part"] for item in theme_details
                                                          if "+" + (("mj" if item["role"] == "majorFont" else "mn") + "-" + item["script"]) == requested}),
                                   "theme_token": True}
    commands: list[dict[str, Any]] = []
    installed: set[str] = set()
    fc_list_status = "not_available"
    if tools.get("fc-list"):
        listing = command_record(tools["fc-list"], [":", "family"], 60, full_stdout=True)
        listing["tool"] = "fc-list"
        commands.append(listing)
        fc_list_status = listing["status"]
        if listing["returncode"] == 0:
            for line in listing["stdout"].splitlines():
                for family in line.split(","):
                    if family.strip():
                        installed.add(normalized_family(family))
            if len(listing["stdout"]) > 4000:
                listing["stdout"] = listing["stdout"][:4000] + "\n...[truncated in report after complete parsing]"
                listing["stdout_truncated"] = True
    observations = []
    for requested in sorted(resolved):
        declaration = resolved[requested]
        actual = declaration.get("resolved")
        observation = dict(declaration)
        observation.update({"matched": None, "matched_file": None, "fallback": None,
                            "status": "not_checked" if not actual else "requested"})
        if actual and tools.get("fc-match"):
            match = command_record(tools["fc-match"], ["-f", "%{family}\n%{file}\n", actual], 30)
            match["tool"] = "fc-match"
            match["requested"] = actual
            # Full command output is retained in commands, but not confused with a guaranteed used font.
            commands.append(match)
            if match["returncode"] == 0:
                lines = match["stdout"].splitlines()
                families = lines[0].strip() if lines else ""
                observation["matched"] = families or None
                observation["matched_file"] = lines[1].strip() if len(lines) > 1 else None
                observation["status"] = "matched"
                if fc_list_status == "completed":
                    wanted = normalized_family(actual)
                    matches = {normalized_family(item) for item in families.split(",") if item.strip()}
                    observation["fallback"] = wanted not in matches
                    if wanted not in installed and not observation["fallback"]:
                        observation["status"] = "matched_with_incomplete_fc_list"
            else:
                observation["status"] = "match_failed"
        elif actual:
            observation["status"] = "fc_match_unavailable"
        observations.append(observation)
    result = {"declarations": observations, "theme": theme_details,
              "fc_list_status": fc_list_status, "installed_family_count": len(installed),
              "note": "Requested/matched/fallback are Fontconfig observations; they do not prove which glyphs LibreOffice used."}
    return result, commands


def pdf_count(path: Path, tools: dict[str, Any]) -> tuple[int, str, list[dict[str, Any]]]:
    if tools.get("fitz"):
        try:
            import fitz
            with fitz.open(str(path)) as document:
                return document.page_count, "fitz", []
        except Exception:
            pass  # Fall through to pdfinfo and record its actual result.
    if tools.get("pdfinfo"):
        record = command_record(tools["pdfinfo"], [str(path)], 60)
        record["tool"] = "pdfinfo"
        if record["returncode"] == 0:
            match = re.search(r"(?m)^Pages:\s+(\d+)\s*$", record["stdout"])
            if match:
                return int(match.group(1)), "pdfinfo", [record]
        raise RenderFailure("pdfinfo could not establish the PDF page count: %s" % record.get("stderr", "unknown error"))
    raise RenderFailure("Neither fitz nor pdfinfo is available to verify the real PDF page count.")


def png_size(path: Path) -> tuple[int, int]:
    with path.open("rb") as stream:
        header = stream.read(24)
    if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise RenderFailure("Invalid PNG header: %s" % path)
    width, height = struct.unpack(">II", header[16:24])
    if width < 1 or height < 1:
        raise RenderFailure("Zero-sized PNG: %s" % path)
    return width, height


def png_blank_screen(path: Path) -> dict[str, Any]:
    """Conservative blank-page screen; never substitutes for visual review."""
    if importlib.util.find_spec("PIL") is None:
        return {"blank": None, "status": "unavailable", "reason": "Pillow is not installed."}
    try:
        from PIL import Image
        with Image.open(path) as image:
            gray = image.convert("L")
            gray.thumbnail((480, 480))
            histogram = gray.histogram()
            total = max(1, sum(histogram))
            ink = sum(histogram[:250]) / total
        return {"blank": bool(ink < 0.0005), "ink_ratio": round(ink, 6), "status": "screened"}
    except Exception as exc:
        return {"blank": None, "status": "unavailable", "reason": f"{type(exc).__name__}: {exc}"}


def verify_pdf(path: Path) -> None:
    if not path.is_file() or path.stat().st_size < 100:
        raise RenderFailure("LibreOffice did not produce a non-empty PDF.")
    with path.open("rb") as stream:
        if not stream.read(8).startswith(b"%PDF-"):
            raise RenderFailure("The exported file lacks a PDF header.")
        stream.seek(max(0, path.stat().st_size - 2048))
        if b"%%EOF" not in stream.read():
            raise RenderFailure("The exported PDF lacks an EOF marker.")


def export(args: argparse.Namespace, report: dict[str, Any]) -> None:
    deck = Path(args.deck).resolve()
    out_dir = Path(args.out_dir).resolve()
    work_dir = Path(args.work_dir).resolve()
    if not deck.is_file():
        raise RenderFailure("PPTX deck not found: %s" % deck)
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    report["deck"] = file_record(deck, "input_deck")
    with zipfile.ZipFile(deck) as archive:
        if archive.testzip():
            raise RenderFailure("The PPTX package has a CRC error.")
    slide_count = len(slide_part_map(deck))
    if slide_count < 1:
        raise RenderFailure("The PPTX contains no slides.")
    report["slide_count"] = slide_count
    tools = probe()
    report["tools"] = tools
    report["commands"].extend(version_records(tools))
    fonts, font_commands = inspect_fonts(deck, tools)
    report["fonts"] = fonts
    report["commands"].extend(font_commands)
    if not tools.get("libreoffice"):
        raise RenderFailure("LibreOffice/soffice is unavailable; no PDF or PNG rendering was claimed.")
    if not tools.get("pdftoppm") and not tools.get("fitz"):
        raise RenderFailure("Neither pdftoppm nor fitz is available for per-page PNG rendering.")
    with tempfile.TemporaryDirectory(prefix="ppt-render-", dir=str(work_dir)) as temporary_name:
        temporary = Path(temporary_name)
        profile = temporary / "lo-profile"
        converted_dir = temporary / "converted"
        staged_pages = temporary / "pages"
        converted_dir.mkdir()
        staged_pages.mkdir()
        profile.mkdir()
        convert = command_record(tools["libreoffice"], [
            "-env:UserInstallation=" + profile.resolve().as_uri(), "--headless", "--convert-to", "pdf",
            "--outdir", str(converted_dir), str(deck)
        ], 240)
        convert["tool"] = "libreoffice_convert"
        report["commands"].append(convert)
        if convert["returncode"] != 0:
            raise RenderFailure("LibreOffice PDF conversion failed (return code %s)." % convert["returncode"])
        staged_pdf = converted_dir / (deck.stem + ".pdf")
        if not staged_pdf.exists():
            candidates = list(converted_dir.glob("*.pdf"))
            if len(candidates) == 1:
                staged_pdf = candidates[0]
        verify_pdf(staged_pdf)
        count, method, count_commands = pdf_count(staged_pdf, tools)
        report["commands"].extend(count_commands)
        report["pdf_page_count"] = count
        report["pdf_page_count_method"] = method
        if count != slide_count:
            raise RenderFailure("PDF page count %d does not match PPTX slide count %d." % (count, slide_count))
        renderer = "pdftoppm" if tools.get("pdftoppm") else "fitz"
        report["png_renderer"] = renderer
        dimensions = []
        if renderer == "pdftoppm":
            for page in range(1, count + 1):
                prefix = staged_pages / ("page-%03d" % page)
                raster = command_record(tools["pdftoppm"], [
                    "-f", str(page), "-l", str(page), "-singlefile", "-r", "144", "-png",
                    str(staged_pdf), str(prefix)
                ], 120)
                raster["tool"] = "pdftoppm_page"
                raster["page"] = page
                report["commands"].append(raster)
                if raster["returncode"] != 0:
                    raise RenderFailure("pdftoppm failed on page %d." % page)
                png = prefix.with_suffix(".png")
                width, height = png_size(png)
                dimensions.append((png, width, height))
        else:
            try:
                import fitz
                with fitz.open(str(staged_pdf)) as document:
                    for index, page in enumerate(document, 1):
                        png = staged_pages / ("page-%03d.png" % index)
                        page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False).save(str(png))
                        width, height = png_size(png)
                        dimensions.append((png, width, height))
                report["commands"].append({"tool": "fitz_pages", "status": "completed", "pages": count})
            except Exception as exc:
                raise RenderFailure("fitz PNG rendering failed: %s" % exc) from exc
        if len(dimensions) != slide_count or len(list(staged_pages.glob("page-*.png"))) != slide_count:
            raise RenderFailure("Rendered PNG count does not match PPTX slide count.")
        # Publish only after every artifact has passed verification.
        final_pdf = out_dir / "deck.pdf"
        pdf_fd, pdf_temp = tempfile.mkstemp(prefix="deck.", suffix=".pdf", dir=str(out_dir))
        os.close(pdf_fd)
        try:
            shutil.copyfile(staged_pdf, pdf_temp)
            os.replace(pdf_temp, final_pdf)
        finally:
            if os.path.exists(pdf_temp):
                os.unlink(pdf_temp)
        pages_dir = out_dir / "pages"
        pages_dir.mkdir(parents=True, exist_ok=True)
        for stale in pages_dir.glob("page-*.png"):
            if stale.is_file():
                stale.unlink()
        final_pages = []
        for staged, width, height in dimensions:
            destination = pages_dir / staged.name
            os.replace(staged, destination)
            record = file_record(destination, "rendered_page")
            record.update({"relative_output": relative_output(destination), "width": width, "height": height})
            record["blank_screen"] = png_blank_screen(destination)
            final_pages.append(record)
        pdf_record = file_record(final_pdf, "rendered_pdf")
        pdf_record["relative_output"] = relative_output(final_pdf)
        report.update({"pdf": pdf_record, "deck_pdf": str(final_pdf), "pages": final_pages,
                       "pages_dir": str(pages_dir), "png_count": len(final_pages), "out_dir": str(out_dir),
                       "render_status": "completed", "status": "ok", "visual_validation": "not_performed"})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deck", default=str(OUTPUT / "deck.pptx"))
    parser.add_argument("--out-dir", default=str(OUTPUT))
    parser.add_argument("--work-dir", default=str(WORK))
    parser.add_argument("--out", default=str(WORK / "render_report.json"))
    args = parser.parse_args()
    report: dict[str, Any] = {"status": "error", "render_status": "not_started", "created_at": utc_now(),
                              "visual_validation": "not_performed", "commands": [], "errors": [],
                              "uncertainties": []}
    code = 0
    try:
        export(args, report)
    except (RenderFailure, zipfile.BadZipFile, ET.ParseError, OSError, ValueError, KeyError) as exc:
        report["status"] = "error"
        report["render_status"] = "failed"
        report["errors"].append(issue("render_failed", "%s: %s" % (type(exc).__name__, exc)))
        code = 1
    except Exception as exc:
        report["status"] = "catastrophic"
        report["render_status"] = "failed"
        report["errors"].append(issue("catastrophic", "Unexpected renderer failure: %s: %s" % (type(exc).__name__, exc)))
        code = 2
    report["completed_at"] = utc_now()
    write_json(args.out, report)
    print(json.dumps({"status": report["status"], "render_status": report["render_status"],
                      "pdf": report.get("deck_pdf"), "png_count": report.get("png_count", 0),
                      "report": str(Path(args.out).resolve())}, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
