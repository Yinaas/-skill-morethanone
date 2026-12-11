#!/usr/bin/env python3
"""Run Tesseract only on preflight-selected pages, or record honest unreadability."""
from __future__ import annotations

import argparse
import csv
import io
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from pdf_common import (
    ProcessingError, bbox, clean_message, decode_stdout, empty_source,
    password_args, poppler_versions, process_error, read_png_size, require_tool,
    run_process, source_anchor, validate_pdf_path, write_bytes, write_jsonl,
)


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="OCR only pages selected by matching preflight evidence; preserve native text and images."
    )
    parser.add_argument("pdf", metavar="PDF", help="input PDF")
    parser.add_argument("--preflight", required=True, metavar="PREFLIGHT.json", help="matching preflight report")
    parser.add_argument("--out", required=True, metavar="OCR.jsonl", help="JSON Lines OCR report")
    parser.add_argument("--work", required=True, metavar="DIR", help="directory for selected-page PNG and TSV files")
    parser.add_argument("--dpi", type=int, default=300, help="OCR raster resolution (default: 300)")
    parser.add_argument("--lang", default="eng", help="installed Tesseract language (default: eng)")
    parser.add_argument("--low-confidence", type=float, default=50.0,
                        help="word confidence below which OCR characters are unreadable (default: 50)")
    parser.add_argument("--password", help="authorized user password when required; never written to output")
    parser.add_argument("--timeout", type=float, default=240.0, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.dpi < 72 or args.dpi > 1200:
        parser.error("--dpi must be between 72 and 1200")
    if not 0 <= args.low_confidence <= 100:
        parser.error("--low-confidence must be between 0 and 100")
    if not re_full_language(args.lang):
        parser.error("--lang may contain only letters, digits, underscore, hyphen, and plus")
    return args


def re_full_language(value: str) -> bool:
    if not value or len(value) > 100:
        return False
    return all(ch.isalnum() or ch in "_-+" for ch in value)


def load_matching_preflight(path: str, pdf: str) -> tuple[dict[str, Any], str, str]:
    source_file, digest = validate_pdf_path(pdf)
    with open(path, "r", encoding="utf-8") as handle:
        report = json.load(handle)
    if report.get("status") not in {"success", "partial"}:
        raise ProcessingError("The preflight report is not a usable completed inspection")
    if report.get("sha256") != digest:
        raise ProcessingError("The PDF SHA256 does not match the preflight report")
    return report, source_file, digest


def selected_pages(report: dict[str, Any]) -> list[int]:
    pages = {int(p) for p in report.get("needs_ocr", [])}
    for page in report.get("pages", []):
        if page.get("ocr_recommended") or page.get("severe_garble_risk"):
            pages.add(int(page["page"]))
    count = int(report.get("page_count", 0))
    return sorted(p for p in pages if 1 <= p <= count)


def tesseract_details(executable: str | None, timeout: float) -> dict[str, Any]:
    if not executable:
        return {"available": False, "path": None, "version": None, "languages": []}
    version_result = run_process([executable, "--version"], timeout=min(timeout, 30.0))
    version_text = clean_message(decode_stdout(version_result), 1000)
    version = next((line for line in version_text.splitlines() if line.strip()), None)
    languages: list[str] = []
    listing = run_process([executable, "--list-langs"], timeout=min(timeout, 30.0))
    if listing.returncode == 0:
        for line in decode_stdout(listing).splitlines()[1:]:
            value = line.strip()
            if value and " " not in value:
                languages.append(value)
    return {"available": version_result.returncode == 0, "path": executable,
            "version": version, "languages": languages,
            "language_listing_available": listing.returncode == 0}


def page_record_unreadable(
    page: int, source_file: str, reason: str, native_text: str,
) -> dict[str, Any]:
    return {
        "record_type": "page", "page": page, "status": "unreadable",
        "source_extraction": "none", "words": [], "ocr_performed": False,
        "original_text": native_text, "ocr_text": None,
        "native_text_preserved": True, "rendered_image": None,
        "uncertainty": reason, "source_file": source_file, "block_id": None, "bbox": None,
        "confidence": 0.0,
        "source": source_anchor(source_file, page, None, None, native_text, "unreadable", 0.0),
    }


def parse_tsv(
    data: bytes, page: int, source_file: str, width: float, height: float,
    pixel_width: int, pixel_height: int, threshold: float,
) -> tuple[list[dict[str, Any]], str]:
    text = data.decode("utf-8", "replace")
    reader = csv.DictReader(io.StringIO(text), delimiter="\t")
    required = {"level", "left", "top", "width", "height", "conf", "text"}
    if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
        raise ProcessingError("Tesseract TSV does not contain the required coordinate and confidence columns")
    words: list[dict[str, Any]] = []
    for row in reader:
        try:
            if int(row.get("level", "0")) != 5:
                continue
            original = row.get("text") or ""
            if not original.strip():
                continue
            left, top = float(row["left"]), float(row["top"])
            word_width, word_height = float(row["width"]), float(row["height"])
            confidence = float(row["conf"])
        except (TypeError, ValueError):
            continue
        if pixel_width <= 0 or pixel_height <= 0:
            raise ProcessingError("Cannot convert OCR pixels with an empty raster")
        box = bbox(left * width / pixel_width, top * height / pixel_height,
                   (left + word_width) * width / pixel_width,
                   (top + word_height) * height / pixel_height)
        normalized_confidence = max(0.0, min(1.0, confidence / 100.0))
        low = confidence < threshold or "\ufffd" in original
        status = "unreadable" if low else "reported"
        block_id = f"p{page:04d}-ocr-w{len(words) + 1:05d}"
        # TSV supplies word, not character, boxes. Character records therefore have null boxes.
        characters = [{
            "character": ch, "original_text": ch, "bbox": None,
            "page": page, "block_id": f"{block_id}-c{char_index:03d}",
            "parent_block_id": block_id, "source_file": source_file,
            "source_extraction": "ocr", "status": "unreadable" if low else "reported",
            "confidence": normalized_confidence,
            "source": source_anchor(source_file, page, None, f"{block_id}-c{char_index:03d}",
                                     ch, "unreadable" if low else "reported", normalized_confidence),
        } for char_index, ch in enumerate(original)]
        words.append({
            "block_id": block_id, "page": page, "bbox": box,
            "text": original, "original_text": original,
            "source_extraction": "ocr", "status": status,
            "confidence": normalized_confidence, "characters": characters,
            "tesseract_coordinates_pixels": [left, top, word_width, word_height],
            "tesseract_confidence": confidence,
            "tesseract_hierarchy": {key: row.get(key) for key in ("block_num", "par_num", "line_num", "word_num")},
            "source_file": source_file,
            "source": source_anchor(source_file, page, box, block_id, original, status, normalized_confidence),
        })
    ocr_text = " ".join(w["text"] for w in words)
    return words, ocr_text


def execute(args: argparse.Namespace) -> list[dict[str, Any]]:
    pdf = str(Path(args.pdf).expanduser().resolve())
    preflight_path = str(Path(args.preflight).expanduser().resolve())
    report, source_file, digest = load_matching_preflight(preflight_path, pdf)
    work = Path(args.work).expanduser().resolve()
    work.mkdir(parents=True, exist_ok=True)
    selected = selected_pages(report)
    page_map = {int(p["page"]): p for p in report.get("pages", [])}
    executable = shutil.which("tesseract")
    tesseract = tesseract_details(executable, args.timeout)
    tools = {"tesseract": tesseract, "poppler": poppler_versions()}
    base = {
        "schema_version": "1.0", "source_file": source_file, "sha256": digest,
        "preflight_file": preflight_path, "selected_pages": selected,
        "selection_rule": "Only preflight needs_ocr, ocr_recommended, or severe_garble_risk pages; normal text pages excluded",
        "coordinate_system": "PDF points, upper-left origin", "dpi": args.dpi,
        "tools": tools, "ocr_language": args.lang,
        "native_layer_notice": "The PDF, native preflight text, rendered selected-page PNG files, and raw TSV are not overwritten by OCR text.",
        "password_notice": "No password or command line containing a password is stored.",
    }
    if not selected:
        return [{**base, "record_type": "run", "status": "success", "pages": [],
                 "unreadable_pages": [], "uncertainty": [],
                 "message": "No pages met the preflight OCR selection rule; no OCR was run."}]
    if not executable or not tesseract["available"]:
        reason = "Tesseract is unavailable; no OCR text, confidence, or coordinates were produced."
        pages = [page_record_unreadable(p, source_file, reason, str(page_map.get(p, {}).get("original_text", "")))
                 for p in selected]
        return [{**base, "record_type": "run", "status": "partial",
                 "pages": selected, "unreadable_pages": selected, "uncertainty": [reason]},
                *pages]

    requested_languages = args.lang.split("+")
    listing_available = tesseract.get("language_listing_available", False)
    missing_languages = [lang for lang in requested_languages if lang not in tesseract.get("languages", [])]
    if listing_available and missing_languages:
        reason = "Requested Tesseract language data are unavailable: " + ", ".join(missing_languages)
        pages = [page_record_unreadable(p, source_file, reason, str(page_map.get(p, {}).get("original_text", "")))
                 for p in selected]
        return [{**base, "record_type": "run", "status": "partial", "pages": selected,
                 "unreadable_pages": selected, "uncertainty": [reason]}, *pages]

    records: list[dict[str, Any]] = []
    unreadable: list[int] = []
    uncertainties: list[str] = []
    completed: list[int] = []
    for page in selected:
        info = page_map.get(page, {})
        native_text = str(info.get("original_text", ""))
        prefix = work / f"page-{page:04d}"
        render = run_process([require_tool("pdftoppm"), *password_args(args.password),
                              "-f", str(page), "-l", str(page), "-singlefile", "-r", str(args.dpi),
                              "-png", pdf, str(prefix)], timeout=args.timeout,
                             sensitive=args.password is not None)
        image = prefix.with_suffix(".png")
        if render.returncode != 0 or not image.is_file():
            reason = clean_message(process_error("pdftoppm", render))
            unreadable.append(page)
            uncertainties.append(f"Page {page}: rendering failed: {reason}")
            records.append(page_record_unreadable(page, source_file, reason, native_text))
            continue
        ocr = run_process([executable, str(image), "stdout", "-l", args.lang,
                           "--dpi", str(args.dpi), "tsv"], timeout=args.timeout)
        tsv_path = work / f"page-{page:04d}.tsv"
        write_bytes(tsv_path, ocr.stdout)
        if ocr.returncode != 0:
            reason = clean_message(process_error("tesseract", ocr))
            unreadable.append(page)
            uncertainties.append(f"Page {page}: OCR failed: {reason}")
            failure = page_record_unreadable(page, source_file, reason, native_text)
            failure.update({"ocr_performed": True, "rendered_image": str(image), "raw_tsv": str(tsv_path)})
            records.append(failure)
            continue
        try:
            pixel_width, pixel_height = read_png_size(image)
            width = float(info.get("width", 0))
            height = float(info.get("height", 0))
            if width <= 0 or height <= 0:
                raise ProcessingError("Preflight has no valid page dimensions for coordinate conversion")
            words, ocr_text = parse_tsv(ocr.stdout, page, source_file, width, height,
                                        pixel_width, pixel_height, args.low_confidence)
        except Exception as exc:
            reason = clean_message(exc)
            unreadable.append(page)
            uncertainties.append(f"Page {page}: OCR coordinates unusable: {reason}")
            failure = page_record_unreadable(page, source_file, reason, native_text)
            failure.update({"ocr_performed": True, "rendered_image": str(image), "raw_tsv": str(tsv_path)})
            records.append(failure)
            continue
        low_words = [w["block_id"] for w in words if w["status"] == "unreadable"]
        status = "unreadable" if not words or len(low_words) == len(words) else "reported"
        page_box = bbox(0, 0, width, height)
        if not words:
            unreadable.append(page)
            uncertainties.append(f"Page {page}: Tesseract returned no nonempty OCR words")
        records.append({
            "record_type": "page", "page": page, "status": status,
            "source_extraction": "ocr", "ocr_performed": True,
            "source_file": source_file, "block_id": None, "bbox": page_box,
            "original_text": native_text, "ocr_text": ocr_text,
            "native_text_preserved": True, "rendered_image": str(image), "raw_tsv": str(tsv_path),
            "rendered_pixels": [pixel_width, pixel_height],
            "coordinate_conversion": "x_pt=x_pixel*page_width_pt/png_width_px; y_pt=y_pixel*page_height_pt/png_height_px",
            "words": words, "low_confidence_word_ids": low_words,
            "confidence": round(sum(w["confidence"] for w in words) / len(words), 4) if words else 0.0,
            "uncertainty": "Low-confidence words and all their characters are marked unreadable; TSV has no character boxes." if low_words else None,
            "source": source_anchor(source_file, page, page_box, None, ocr_text, status,
                                     sum(w["confidence"] for w in words) / len(words) if words else 0.0),
        })
        completed.append(page)
    run_status = "partial" if unreadable else "success"
    return [{**base, "record_type": "run", "status": run_status,
             "pages": completed, "unreadable_pages": sorted(set(unreadable)),
             "uncertainty": uncertainties}, *records]


def main() -> int:
    args = arguments()
    output = Path(args.out).expanduser().resolve()
    try:
        write_jsonl(output, [{
            "record_type": "run", "schema_version": "1.0", "status": "failed",
            "source_file": str(Path(args.pdf).expanduser()), "selected_pages": [],
            "pages": [], "unreadable_pages": [],
            "uncertainty": ["Processing did not complete; no OCR claims are available."],
        }])
        records = execute(args)
        write_jsonl(output, records)
        return 0 if records[0].get("status") in {"success", "partial"} else 2
    except Exception as exc:
        reason = clean_message(exc)
        write_jsonl(output, [{
            "record_type": "run", "schema_version": "1.0", "status": "failed",
            "source_file": str(Path(args.pdf).expanduser()), "selected_pages": [],
            "pages": [], "unreadable_pages": [], "uncertainty": [reason],
        }])
        print(f"ocr_fallback: {reason}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
