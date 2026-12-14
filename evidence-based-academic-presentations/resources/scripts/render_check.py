#!/usr/bin/env python3
"""Really render PPTX/HTML, inspect PDF/PNG output, and report concrete failures.

Office rendering: LibreOffice/soffice. PDF rasterization: Poppler pdftoppm or
PyMuPDF. Font discovery: fontconfig. Optional font repair edits only the output
PPTX package and records original/replacement fonts. Python 3.9+.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unicodedata
import zipfile
from pathlib import Path
from typing import Any


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def public_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: public_value(child) for key, child in value.items() if key not in {"_stdout", "_stderr"}}
    if isinstance(value, list):
        return [public_value(child) for child in value]
    return value


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(public_value(value), ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()


def norm(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value)).replace("−", "-").replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", "", text).lower()


def run(command: list[str], timeout: int) -> dict[str, Any]:
    try:
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)
        return {"command": command, "returncode": result.returncode, "stdout": result.stdout[-4000:], "stderr": result.stderr[-4000:], "_stdout": result.stdout, "_stderr": result.stderr}
    except subprocess.TimeoutExpired as exc:
        return {"command": command, "returncode": 124, "stdout": str(exc.stdout or "")[-1000:], "stderr": str(exc.stderr or "")[-1000:], "_stdout": "", "_stderr": "", "timeout_seconds": timeout}


def installed_fonts() -> set[str]:
    executable = shutil.which("fc-list")
    if not executable:
        return set()
    result = run([executable, ":", "family"], 30)
    if result["returncode"] != 0:
        return set()
    families: set[str] = set()
    for line in result["_stdout"].splitlines():
        for family in line.split(","):
            if family.strip():
                families.add(family.strip().lower())
    return families


def declared_fonts(deck: Path) -> set[str]:
    """Return fonts used by slide/layout/master runs plus primary theme fonts.

    Supplemental theme script fonts (for example Thai or Korean fallbacks) are not
    treated as required when no slide uses those scripts.
    """
    fonts: set[str] = set()
    with zipfile.ZipFile(deck) as archive:
        for name in archive.namelist():
            if not name.endswith(".xml"):
                continue
            text = archive.read(name).decode("utf-8", errors="replace")
            if name.startswith(("ppt/slides/", "ppt/slideLayouts/", "ppt/slideMasters/", "ppt/notesSlides/")):
                fonts.update(re.findall(r"typeface=[\"']([^\"']+)[\"']", text))
            elif name.startswith("ppt/theme/"):
                for block in re.findall(r"<a:(?:majorFont|minorFont)>.*?</a:(?:majorFont|minorFont)>", text, re.DOTALL):
                    fonts.update(re.findall(r"<a:(?:latin|ea|cs)\b[^>]*typeface=[\"']([^\"']+)[\"']", block))
    return {font for font in fonts if font and not font.startswith("+")}


def repair_fonts(deck: Path, missing: list[str], fallback: str) -> None:
    fd, temporary_name = tempfile.mkstemp(prefix="font-repair-", suffix=".pptx", dir=str(deck.parent))
    os.close(fd)
    temporary = Path(temporary_name)
    try:
        with zipfile.ZipFile(deck, "r") as source, zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as target:
            for item in source.infolist():
                payload = source.read(item.filename)
                if item.filename.endswith(".xml"):
                    text = payload.decode("utf-8")
                    for font in missing:
                        text = re.sub(r"(typeface=[\"'])" + re.escape(font) + r"([\"'])", lambda m: m.group(1) + fallback + m.group(2), text)
                    payload = text.encode("utf-8")
                target.writestr(item, payload)
        os.replace(temporary, deck)
    finally:
        if temporary.exists():
            temporary.unlink()


def pdf_page_count(pdf: Path) -> int | None:
    executable = shutil.which("pdfinfo")
    if executable:
        result = run([executable, str(pdf)], 30)
        match = re.search(r"^Pages:\s+(\d+)\s*$", result["_stdout"], re.MULTILINE)
        if result["returncode"] == 0 and match:
            return int(match.group(1))
    try:
        import fitz  # type: ignore
        with fitz.open(str(pdf)) as document:
            return len(document)
    except Exception:
        return None


def pdf_pages_text(pdf: Path) -> list[str]:
    executable = shutil.which("pdftotext")
    if executable:
        result = run([executable, "-layout", "-enc", "UTF-8", str(pdf), "-"], 60)
        if result["returncode"] == 0:
            pages = result["_stdout"].split("\f")
            if pages and not pages[-1].strip():
                pages.pop()
            return pages
    try:
        import fitz  # type: ignore
        with fitz.open(str(pdf)) as document:
            return [page.get_text("text") for page in document]
    except Exception:
        return []


def rasterize(pdf: Path, out_dir: Path, dpi: int) -> tuple[list[Path], list[dict[str, Any]]]:
    commands: list[dict[str, Any]] = []
    for stale in out_dir.glob("slide-*.png"):
        stale.unlink()
    executable = shutil.which("pdftoppm")
    if executable:
        log = run([executable, "-png", "-r", str(dpi), str(pdf), str(out_dir / "slide")], 180)
        commands.append(log)
        if log["returncode"] == 0:
            paths = sorted(out_dir.glob("slide-*.png"))
            for index, path in enumerate(paths, start=1):
                desired = out_dir / f"slide-{index:03d}.png"
                if path != desired:
                    path.rename(desired)
            return sorted(out_dir.glob("slide-*.png")), commands
    try:
        import fitz  # type: ignore
        paths = []
        with fitz.open(str(pdf)) as document:
            for index, page in enumerate(document, start=1):
                destination = out_dir / f"slide-{index:03d}.png"
                page.get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72), alpha=False).save(str(destination))
                paths.append(destination)
        return paths, commands
    except Exception as exc:
        commands.append({"command": ["PyMuPDF rasterization"], "returncode": 2, "stderr": f"{type(exc).__name__}: {exc}"})
        return [], commands


def png_metadata(path: Path) -> dict[str, Any]:
    payload = path.read_bytes()
    if len(payload) < 24 or payload[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Not a valid PNG file")
    width, height = struct.unpack(">II", payload[16:24])
    result: dict[str, Any] = {"path": str(path.resolve()), "size_bytes": len(payload), "sha256": sha256(path), "width": width, "height": height, "blank": None}
    if width < 1 or height < 1:
        raise ValueError("PNG has invalid dimensions")
    try:
        from PIL import Image, ImageStat  # type: ignore
        with Image.open(path) as image:
            result["blank"] = bool(ImageStat.Stat(image.convert("L")).stddev[0] < 0.5)
    except ImportError:
        pass
    return result


def inspect_pptx(deck: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    try:
        from pptx import Presentation  # type: ignore
        from pptx.parts.image import Image as PptxImage  # type: ignore
    except ImportError:
        warnings.append({"code": "pptx_inspection_unavailable", "message": "python-pptx unavailable; geometry/image checks skipped."})
        return errors, warnings
    presentation = Presentation(str(deck))
    for slide_number, slide in enumerate(presentation.slides, start=1):
        for shape in slide.shapes:
            if shape.left < 0 or shape.top < 0 or shape.left + shape.width > presentation.slide_width or shape.top + shape.height > presentation.slide_height:
                errors.append({"code": "shape_off_slide", "slide_number": slide_number, "shape": shape.name})
            if shape.shape_type == 13:
                try:
                    image = PptxImage.from_blob(shape.image.blob)
                    px_width, px_height = image.size
                    source_ratio = px_width / px_height
                    shape_ratio = shape.width / shape.height
                    if abs(source_ratio - shape_ratio) / source_ratio > 0.03:
                        errors.append({"code": "image_aspect_ratio_changed", "slide_number": slide_number, "shape": shape.name, "source_ratio": source_ratio, "shape_ratio": shape_ratio})
                except Exception as exc:
                    errors.append({"code": "embedded_image_unreadable", "slide_number": slide_number, "shape": shape.name, "message": str(exc)})
            if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
                for paragraph in shape.text_frame.paragraphs:
                    text = paragraph.text.strip()
                    if not text:
                        continue
                    sizes = [run.font.size.pt for run in paragraph.runs if run.font.size]
                    font_size = max(sizes) if sizes else 18.0
                    width_inches = max(shape.width / 914400, 0.1)
                    height_inches = max(shape.height / 914400, 0.1)
                    weighted = sum(1.0 if unicodedata.east_asian_width(char) in {"W", "F", "A"} else 0.55 for char in text)
                    capacity = max(width_inches * 72 / font_size, 1)
                    lines = max(1, int((weighted + capacity - 1) // capacity))
                    estimated_height = lines * font_size * 1.2 / 72
                    if estimated_height > height_inches * 1.15:
                        warnings.append({"code": "estimated_text_overflow", "slide_number": slide_number, "shape": shape.name, "estimated_height_inches": round(estimated_height, 2), "shape_height_inches": round(height_inches, 2), "action": "Inspect rendered PNG and compress/move content if clipping or crowding is visible."})
    return errors, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deck", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--expected-slides", type=int, default=None)
    parser.add_argument("--evidence-report", type=Path, default=None)
    parser.add_argument("--visual-review", type=Path, default=None, help="JSON array with page_id,status,reviewer,observed for every rendered page.")
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--dpi", type=int, default=120)
    parser.add_argument("--repair-fonts", action="store_true")
    parser.add_argument("--fallback-font", default=None)
    args = parser.parse_args()
    plan = read_json(args.plan)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {
        "status": "failed",
        "case_id": plan.get("case_id"),
        "plan_sha256": sha256(args.plan),
        "visual_review_complete": False,
        "deck": {"path": str(args.deck.resolve()), "exists": args.deck.is_file()},
        "pdf": None,
        "png_pages": [],
        "commands": [],
        "font_repairs": [],
        "errors": [],
        "warnings": [],
        "checks": {}
    }
    if not args.deck.is_file() or args.deck.stat().st_size == 0:
        report["errors"].append({"code": "editable_file_missing", "path": str(args.deck)})
        write_json(args.report, report)
        return 1
    report["deck"]["sha256_before"] = sha256(args.deck)

    if args.deck.suffix.lower() in {".pptx", ".potx", ".pptm"}:
        try:
            fonts = sorted(declared_fonts(args.deck))
            available = installed_fonts()
            missing = sorted(font for font in fonts if available and font.lower() not in available)
            report["checks"]["declared_fonts"] = fonts
            report["checks"]["missing_fonts_before_repair"] = missing
            if not available:
                report["warnings"].append({"code": "font_discovery_unavailable", "message": "fc-list unavailable or failed; font substitution cannot be verified."})
            if missing and args.repair_fonts:
                fallback = args.fallback_font
                if not fallback:
                    fallback = next((name for name in ["Noto Sans CJK SC", "Noto Sans", "Liberation Sans", "DejaVu Sans", "Arial"] if name.lower() in available), None)
                if fallback and fallback.lower() not in available:
                    report["errors"].append({"code": "fallback_font_not_installed", "font": fallback})
                    fallback = None
                if fallback:
                    repair_fonts(args.deck, missing, fallback)
                    report["font_repairs"] = [{"original": font, "replacement": fallback} for font in missing]
                    report["deck"]["sha256_after_font_repair"] = sha256(args.deck)
                    remaining = sorted(font for font in declared_fonts(args.deck) if available and font.lower() not in available)
                    report["checks"]["missing_fonts_after_repair"] = remaining
                    if remaining:
                        report["errors"].append({"code": "font_repair_incomplete", "fonts": remaining})
                else:
                    report["errors"].append({"code": "no_fallback_font", "missing": missing})
            elif missing:
                report["errors"].append({"code": "missing_fonts", "fonts": missing, "action": "Rerun with --repair-fonts and an installed fallback, then inspect all pages."})
        except Exception as exc:
            report["errors"].append({"code": "font_scan_failed", "message": f"{type(exc).__name__}: {exc}"})
        geometry_errors, geometry_warnings = inspect_pptx(args.deck)
        report["errors"].extend(geometry_errors)
        report["warnings"].extend(geometry_warnings)

    pdf_path = args.out_dir / f"{args.deck.stem}.pdf"
    if pdf_path.exists():
        pdf_path.unlink()
    suffix = args.deck.suffix.lower()
    if suffix in {".pptx", ".potx", ".pptm"}:
        office = shutil.which("soffice") or shutil.which("libreoffice")
        if office:
            for attempt in range(2):
                with tempfile.TemporaryDirectory(prefix="lo-profile-") as profile:
                    command = [office, f"-env:UserInstallation={Path(profile).resolve().as_uri()}", "--headless", "--convert-to", "pdf", "--outdir", str(args.out_dir), str(args.deck)]
                    log = run(command, args.timeout)
                    log["attempt"] = attempt + 1
                    report["commands"].append(log)
                    if log["returncode"] == 0 and pdf_path.is_file() and pdf_path.stat().st_size > 0:
                        break
            if report["commands"] and report["commands"][-1]["returncode"] != 0:
                report["errors"].append({"code": "office_render_command_failed", "returncode": report["commands"][-1]["returncode"]})
        else:
            report["errors"].append({"code": "office_renderer_unavailable", "message": "Neither soffice nor libreoffice is available."})
    elif suffix in {".html", ".htm"}:
        browser = shutil.which("chromium") or shutil.which("google-chrome")
        if browser:
            log = run([browser, "--headless", "--no-sandbox", "--disable-gpu", f"--print-to-pdf={pdf_path}", args.deck.resolve().as_uri()], args.timeout)
            report["commands"].append(log)
            if log["returncode"] != 0:
                report["errors"].append({"code": "html_render_command_failed", "returncode": log["returncode"]})
        else:
            report["errors"].append({"code": "html_renderer_unavailable", "message": "No Chromium executable is available for HTML to PDF."})
    else:
        report["errors"].append({"code": "unsupported_editable_format", "suffix": suffix})

    if not pdf_path.is_file() or pdf_path.stat().st_size == 0:
        report["errors"].append({"code": "pdf_export_failed", "message": "No nonempty PDF was produced after the declared render path/retry."})
        report["status"] = "failed"
        write_json(args.report, report)
        print(json.dumps({"status": "failed", "errors": len(report["errors"]), "report": str(args.report)}, ensure_ascii=False))
        return 1
    report["pdf"] = {"path": str(pdf_path.resolve()), "sha256": sha256(pdf_path), "size_bytes": pdf_path.stat().st_size}
    page_count = pdf_page_count(pdf_path)
    report["checks"]["pdf_page_count"] = page_count
    expected = args.expected_slides if args.expected_slides is not None else len(plan.get("pages", []))
    if page_count is None:
        report["errors"].append({"code": "pdf_page_count_unknown"})
    elif page_count != expected:
        report["errors"].append({"code": "slide_count_mismatch", "expected": expected, "actual": page_count})
    pngs, raster_commands = rasterize(pdf_path, args.out_dir, args.dpi)
    report["commands"].extend(raster_commands)
    try:
        report["png_pages"] = [png_metadata(path) for path in pngs]
        if any(item["blank"] for item in report["png_pages"]):
            report["errors"].append({"code": "blank_rendered_page", "pages": [item["path"] for item in report["png_pages"] if item["blank"]]})
    except Exception as exc:
        report["errors"].append({"code": "png_decode_failed", "message": f"{type(exc).__name__}: {exc}"})
    if len(pngs) != expected or any(path.stat().st_size < 100 for path in pngs):
        report["errors"].append({"code": "png_page_mismatch_or_empty", "expected": expected, "actual": len(pngs)})

    rendered_text = pdf_pages_text(pdf_path)
    if len(rendered_text) == len(plan.get("pages", [])):
        for index, page in enumerate(sorted(plan["pages"], key=lambda x: x["slide_number"])):
            actual = norm(rendered_text[index])
            expected_texts = [page.get("title", "")] + page.get("bullets", [])
            for text in expected_texts:
                if norm(text) and norm(text) not in actual:
                    report["errors"].append({"code": "text_missing_from_render", "slide_number": page["slide_number"], "text": text, "action": "Inspect overflow, glyph loss and font substitution; do not mark rendering passed."})
    else:
        report["errors"].append({"code": "render_text_check_unavailable", "message": "Could not align extracted PDF pages to planned slides; rendering cannot be marked fully checked."})
    for page in plan.get("pages", []):
        for visual in page.get("visuals", []):
            if visual.get("status") in {"available", "low_resolution"} and not Path(visual.get("path", "")).is_file():
                report["errors"].append({"code": "dangling_visual_path", "slide_number": page["slide_number"], "visual_id": visual.get("visual_id")})
            if not visual.get("source_locator"):
                report["errors"].append({"code": "visual_source_missing", "slide_number": page["slide_number"], "visual_id": visual.get("visual_id")})
    if args.evidence_report:
        evidence_report = read_json(args.evidence_report)
        if evidence_report.get("status") == "failed":
            report["errors"].append({"code": "evidence_lint_failed", "path": str(args.evidence_report)})
        if evidence_report.get("plan_sha256") not in {None, report["plan_sha256"]}:
            report["errors"].append({"code": "stale_evidence_report", "message": "Evidence report was generated for a different page_plan hash."})
    if args.visual_review:
        review_payload = read_json(args.visual_review)
        reviews = review_payload.get("pages", []) if isinstance(review_payload, dict) else review_payload
        review_by_id = {item.get("page_id"): item for item in reviews}
        report["visual_reviews"] = reviews
        for page in plan.get("pages", []):
            review = review_by_id.get(page.get("page_id"))
            if not review or review.get("status") != "passed" or not review.get("observed") or not review.get("reviewer"):
                report["errors"].append({"code": "visual_review_missing_or_failed", "page_id": page.get("page_id")})
        report["visual_review_complete"] = not any(item["code"] == "visual_review_missing_or_failed" for item in report["errors"])
    else:
        report["warnings"].append({"code": "visual_review_not_supplied", "message": "Technical checks passed only at their stated scope; every PNG still requires actual visual review before result status=success."})
    report["status"] = "failed" if report["errors"] else "passed_with_warnings" if report["warnings"] else "passed"
    report["scope"] = "Technical checks do not certify scientific alignment; inspect real PNGs and complete semantic evidence review."
    write_json(args.report, report)
    print(json.dumps({"status": report["status"], "pdf": str(pdf_path), "png_pages": len(pngs), "errors": len(report["errors"]), "warnings": len(report["warnings"])}, ensure_ascii=False))
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"render_check.py: {type(exc).__name__}: {exc}", file=sys.stderr)
        try:
            argv = sys.argv[1:]
            if "--report" in argv:
                report_path = Path(argv[argv.index("--report") + 1])
                existing = read_json(report_path) if report_path.is_file() else {}
                existing.update({"status": "failed", "errors": existing.get("errors", []) + [{"code": "render_runtime_failure", "type": type(exc).__name__, "message": str(exc)}]})
                write_json(report_path, existing)
        except Exception as report_exc:
            print(f"render_check.py: could not persist failure report: {report_exc}", file=sys.stderr)
        sys.exit(2)
