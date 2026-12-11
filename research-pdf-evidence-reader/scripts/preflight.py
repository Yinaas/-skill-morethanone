#!/usr/bin/env python3
"""Inspect a PDF with Poppler and identify pages that may need OCR or review."""
from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path
from typing import Any

from pdf_common import (
    ProcessingError, bbox, clean_message, decode_stdout, page_text_from_bbox,
    parse_bbox_xhtml, password_args, poppler_versions, process_error,
    require_tool, run_process, sha256_file, source_anchor, validate_pdf_path,
    write_json,
)


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Inspect PDF text, fonts, page geometry, and nominal image-area heuristics."
    )
    parser.add_argument("pdf", metavar="PDF", help="input PDF")
    parser.add_argument("--out", required=True, metavar="OUT.json", help="structured preflight report")
    parser.add_argument("--password", help="authorized user password for an encrypted PDF; never written to output")
    parser.add_argument("--timeout", type=float, default=180.0, help=argparse.SUPPRESS)
    return parser.parse_args()


def info_dictionary(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in text.splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            result[key.strip()] = value.strip()
    return result


def page_sizes(info: dict[str, str], count: int) -> dict[int, tuple[float, float]]:
    sizes: dict[int, tuple[float, float]] = {}
    pattern = re.compile(r"([0-9.]+)\s*x\s*([0-9.]+)\s*pts", re.I)
    for page in range(1, count + 1):
        value = info.get(f"Page {page} size", "")
        match = pattern.search(value)
        if match:
            sizes[page] = (float(match.group(1)), float(match.group(2)))
    if not sizes:
        match = pattern.search(info.get("Page size", ""))
        if match:
            sizes = {page: (float(match.group(1)), float(match.group(2))) for page in range(1, count + 1)}
    return sizes


def font_rows(text: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 8 or parts[0] in {"name", "------"} or set(parts[0]) == {"-"}:
            continue
        # The final columns are emb, sub, uni, object number, generation.
        if parts[-3].lower() not in {"yes", "no"}:
            continue
        try:
            object_number = int(parts[-2])
            generation = int(parts[-1])
        except ValueError:
            continue
        if len(parts) < 7:
            continue
        rows.append({
            "name": parts[0],
            "type": " ".join(parts[1:-6]),
            "encoding": parts[-6],
            "embedded": parts[-5].lower() == "yes",
            "subset": parts[-4].lower() == "yes",
            "unicode_mapping": parts[-3].lower() == "yes",
            "object": [object_number, generation],
        })
    return rows


def image_rows(text: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 16:
            continue
        try:
            page = int(parts[0])
            number = int(parts[1])
            width = int(parts[3])
            height = int(parts[4])
            x_ppi = float(parts[-4])
            y_ppi = float(parts[-3])
        except (ValueError, IndexError):
            continue
        rows.append({
            "page": page, "number": number, "type": parts[2],
            "intrinsic_pixels": [width, height],
            "x_ppi": x_ppi, "y_ppi": y_ppi,
        })
    return rows


def text_risk(text: str) -> dict[str, Any]:
    count = len(text)
    replacement = text.count("\ufffd")
    controls = sum(1 for ch in text if ord(ch) < 32 and ch not in "\n\t\r")
    private = sum(1 for ch in text if 0xE000 <= ord(ch) <= 0xF8FF)
    suspicious = replacement + controls + private
    return {
        "characters": count,
        "replacement_characters": replacement,
        "control_characters": controls,
        "private_use_characters": private,
        "garble_ratio": round(suspicious / count, 6) if count else 0.0,
    }


def inspect(pdf: str, password: str | None, timeout: float) -> dict[str, Any]:
    source_file, digest = validate_pdf_path(pdf)
    tools = poppler_versions()
    for name in ("pdfinfo", "pdftotext", "pdffonts", "pdfimages"):
        require_tool(name)

    info_result = run_process(
        [require_tool("pdfinfo"), *password_args(password), "-f", "1", "-l", "1000000", source_file],
        timeout=timeout, sensitive=password is not None,
    )
    if info_result.returncode != 0:
        diagnostic = info_result.stderr.decode("utf-8", "replace")
        if password is None and re.search(r"(?i)password|encrypted", diagnostic):
            raise ProcessingError("The PDF is encrypted and requires an authorized password; no decryption was attempted")
        raise process_error("pdfinfo", info_result)
    info = info_dictionary(decode_stdout(info_result))
    try:
        page_count = int(info.get("Pages", "0"))
    except ValueError as exc:
        raise ProcessingError("pdfinfo returned an invalid page count") from exc
    if page_count < 1:
        raise ProcessingError("pdfinfo reported no pages")
    encrypted = info.get("Encrypted", "no").lower().startswith("yes")
    if encrypted and password is None:
        raise ProcessingError("The PDF is encrypted and requires an authorized password; no decryption was attempted")
    sizes = page_sizes(info, page_count)

    bbox_result = run_process(
        [require_tool("pdftotext"), *password_args(password), "-bbox-layout", source_file, "-"],
        timeout=max(timeout, min(1800.0, page_count * 10.0)), sensitive=password is not None,
    )
    if bbox_result.returncode != 0:
        raise process_error("pdftotext -bbox-layout", bbox_result)
    bbox_data = bbox_result.stdout
    extracted_pages = parse_bbox_xhtml(bbox_data)
    if len(extracted_pages) != page_count:
        raise ProcessingError(
            f"bbox page count differs from pdfinfo: observed {len(extracted_pages)} and {page_count}"
        )

    image_result = run_process(
        [require_tool("pdfimages"), *password_args(password), "-list", source_file],
        timeout=timeout, sensitive=password is not None,
    )
    warnings: list[str] = []
    errors: list[dict[str, Any]] = []
    images: list[dict[str, Any]] = []
    if image_result.returncode == 0:
        images = image_rows(decode_stdout(image_result))
    else:
        message = clean_message(process_error("pdfimages -list", image_result))
        warnings.append("Image inventory failed; nominal image-area estimates are unavailable")
        errors.append({"tool": "pdfimages", "message": message, "page": None})

    images_by_page: dict[int, list[dict[str, Any]]] = {p: [] for p in range(1, page_count + 1)}
    for image in images:
        images_by_page.setdefault(image["page"], []).append(image)

    pages: list[dict[str, Any]] = []
    readable: list[int] = []
    needs_ocr: list[int] = []
    needs_manual: list[int] = []
    for number, extracted in enumerate(extracted_pages, 1):
        width, height = sizes.get(number, (extracted["width"], extracted["height"]))
        if extracted["width"] > 0 and extracted["height"] > 0:
            width, height = extracted["width"], extracted["height"]
        page_box = bbox(0, 0, width, height)
        area = width * height
        original_text = page_text_from_bbox(extracted)
        nonspace = [word["text"] for b in extracted["blocks"] for line in b["lines"] for word in line["words"]]
        compact = "".join(nonspace)
        risks = text_risk(compact)
        char_count = len(compact)

        font_result = run_process(
            [require_tool("pdffonts"), *password_args(password), "-f", str(number), "-l", str(number), source_file],
            timeout=timeout, sensitive=password is not None,
        )
        page_incomplete = False
        fonts: list[dict[str, Any]] = []
        if font_result.returncode == 0:
            fonts = font_rows(decode_stdout(font_result))
        else:
            page_incomplete = True
            message = clean_message(process_error("pdffonts", font_result))
            warnings.append(f"Page {number}: font inspection failed")
            errors.append({"tool": "pdffonts", "message": message, "page": number})
        no_unicode = [font for font in fonts if not font["unicode_mapping"]]

        nominal_area = 0.0
        image_estimates: list[dict[str, Any]] = []
        for image in images_by_page.get(number, []):
            x_ppi, y_ppi = image["x_ppi"], image["y_ppi"]
            px_w, px_h = image["intrinsic_pixels"]
            if x_ppi <= 0 or y_ppi <= 0:
                image_estimates.append({**image, "nominal_display_area_points2": None,
                                        "calculation_status": "unreadable"})
                continue
            display_w = px_w * 72.0 / x_ppi
            display_h = px_h * 72.0 / y_ppi
            display_area = display_w * display_h
            nominal_area += display_area
            image_estimates.append({
                **image,
                "nominal_display_width_points": round(display_w, 4),
                "nominal_display_height_points": round(display_h, 4),
                "nominal_display_area_points2": round(display_area, 4),
                "calculation_status": "derived",
            })
        ratio = nominal_area / area if area > 0 else 0.0
        sparse = char_count < 40 or (area > 0 and char_count / area * 1000.0 < 0.12)
        suspected_scan = ((sparse and ratio >= 0.45) or (char_count == 0 and ratio >= 0.15))
        severe_garble = char_count > 0 and (
            risks["garble_ratio"] >= 0.02 or
            risks["replacement_characters"] >= 3 or
            risks["private_use_characters"] >= 3
        )
        ocr_recommended = suspected_scan or severe_garble
        font_risk = bool(no_unicode) and char_count > 0
        manual = severe_garble or font_risk or page_incomplete or (char_count == 0 and not suspected_scan)
        is_readable = char_count >= 20 and not suspected_scan and not severe_garble and not page_incomplete

        if ocr_recommended:
            needs_ocr.append(number)
        if manual:
            needs_manual.append(number)
        if is_readable:
            readable.append(number)
        if suspected_scan:
            warnings.append(f"Page {number}: suspected scan based on sparse text and nominal image area")
        if font_risk:
            warnings.append(f"Page {number}: fonts without Unicode mappings occur on a page with extracted text")
        if severe_garble:
            warnings.append(f"Page {number}: replacement, private-use, or control characters indicate garbled text")
        if ratio > 1.0:
            warnings.append(f"Page {number}: summed nominal image areas exceed page area; overlap and masks are not resolved")

        if page_incomplete:
            evidence_status = "unreadable"
            confidence = 0.35
        elif severe_garble:
            evidence_status = "unreadable"
            confidence = 0.45
        elif suspected_scan or font_risk:
            evidence_status = "derived"
            confidence = 0.6
        else:
            evidence_status = "reported"
            confidence = 0.98
        pages.append({
            "page": number,
            "source_file": source_file,
            "bbox": page_box,
            "block_id": None,
            "width": round(width, 4),
            "height": round(height, 4),
            "page_area_points2": round(area, 4),
            "original_text": original_text,
            "text_layer_characters": char_count,
            "text_layer_nonspace_characters": sum(1 for ch in original_text if not ch.isspace()),
            "text_layer_words": len(nonspace),
            "text_risk": risks,
            "fonts": fonts,
            "fonts_without_unicode": no_unicode,
            "font_unicode_risk": font_risk,
            "images": image_estimates,
            "nominal_image_area_points2_heuristic": round(nominal_area, 4),
            "nominal_image_area_ratio_heuristic": round(ratio, 6),
            "image_area_method": "sum((intrinsic_width/x_ppi*72)*(intrinsic_height/y_ppi*72))/page_area; no clipping, visibility, mask, or overlap resolution",
            "sparse_text_layer": sparse,
            "suspected_scan": suspected_scan,
            "severe_garble_risk": severe_garble,
            "ocr_recommended": ocr_recommended,
            "inspection_incomplete": page_incomplete,
            "readable": is_readable,
            "needs_ocr": ocr_recommended,
            "needs_manual_review": manual,
            "status": evidence_status,
            "confidence": confidence,
            "source": source_anchor(source_file, number, page_box, None, original_text,
                                     evidence_status, confidence),
        })

    run_status = "partial" if errors else "success"
    return {
        "schema_version": "1.0",
        "status": run_status,
        "source_file": source_file,
        "sha256": digest,
        "page_count": page_count,
        "encrypted": encrypted,
        "pdf_version": info.get("PDF version"),
        "page_sizes": {str(p): {"width": s[0], "height": s[1]} for p, s in sorted(sizes.items())},
        "pages": pages,
        "readable": readable,
        "needs_ocr": needs_ocr,
        "needs_manual_review": needs_manual,
        "warnings": warnings,
        "errors": errors,
        "tools": tools,
        "heuristic_notice": "Nominal image area is a screening heuristic, not measured visible coverage. Scan and OCR labels require confirmation from extracted evidence or page rendering.",
        "password_notice": "No password or command line containing a password is stored in this report.",
    }


def main() -> int:
    args = arguments()
    output = Path(args.out).expanduser().resolve()
    initial = {
        "schema_version": "1.0",
        "status": "failed",
        "source_file": str(Path(args.pdf).expanduser()),
        "sha256": None,
        "page_count": 0,
        "encrypted": None,
        "pages": [],
        "readable": [],
        "needs_ocr": [],
        "needs_manual_review": [],
        "warnings": [],
        "errors": [{"tool": "preflight", "page": None,
                    "message": "Processing did not complete; no inspection claims are available."}],
        "tools": {},
    }
    try:
        write_json(output, initial)
        report = inspect(str(Path(args.pdf).expanduser().resolve()), args.password, args.timeout)
        write_json(output, report)
        return 0 if report["status"] in {"success", "partial"} else 2
    except Exception as exc:
        failure = dict(initial)
        failure["errors"] = [{"tool": "preflight", "page": None, "message": clean_message(exc)}]
        try:
            source = Path(args.pdf).expanduser().resolve()
            if source.is_file():
                failure["source_file"] = str(source)
                failure["sha256"] = sha256_file(source)
        except Exception:
            pass
        write_json(output, failure)
        print(f"preflight: {clean_message(exc)}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
