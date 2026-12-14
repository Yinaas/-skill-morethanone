#!/usr/bin/env python3
"""Inventory and actually read input materials; never derive facts from filenames."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys
sys.dont_write_bytecode = True

from common import atomic_write_text, find_tool, run_command, save_json, sha256_file

TEXT_SUFFIXES = {".txt", ".md", ".json", ".jsonl", ".csv", ".tsv", ".xml", ".svg", ".yaml", ".yml"}


def extract_pdf(source: Path, destination: Path, allow_ocr: bool) -> tuple[str, str, list[str]]:
    warnings: list[str] = []
    pdftotext = find_tool("pdftotext")
    if pdftotext:
        result = run_command([pdftotext, "-layout", str(source), "-"])
        if result["returncode"] == 0 and result["stdout"].strip():
            pages = result["stdout"].split("\f")
            text = "\n\n".join(f"[page {index}]\n{page.strip()}" for index, page in enumerate(pages, 1) if page.strip())
            atomic_write_text(destination, text + "\n")
            return "pdftotext -layout", text, warnings
        warnings.append("pdftotext returned no usable text; trying a declared Python PDF reader or OCR")
    try:
        from pypdf import PdfReader  # type: ignore
        reader = PdfReader(str(source))
        pages = [(page.extract_text() or "").strip() for page in reader.pages]
        if any(pages):
            text = "\n\n".join(f"[page {index}]\n{page}" for index, page in enumerate(pages, 1) if page)
            atomic_write_text(destination, text + "\n")
            return "pypdf", text, warnings
    except Exception as exc:
        warnings.append(f"pypdf unavailable or failed: {exc}")
    if allow_ocr:
        pdftoppm, tesseract = find_tool("pdftoppm"), find_tool("tesseract")
        if pdftoppm and tesseract:
            image_dir = destination.parent / f"{destination.stem}_ocr_pages"
            image_dir.mkdir(parents=True, exist_ok=True)
            prefix = image_dir / "page"
            rendered = run_command([pdftoppm, "-png", "-r", "180", str(source), str(prefix)], timeout=180)
            if rendered["returncode"] == 0:
                page_texts = []
                for index, image in enumerate(sorted(image_dir.glob("page-*.png")), 1):
                    ocr = run_command([tesseract, str(image), "stdout", "-l", "eng"], timeout=120)
                    if ocr["returncode"] == 0:
                        page_texts.append(f"[page {index}; OCR language=eng]\n{ocr['stdout'].strip()}")
                    else:
                        warnings.append(f"OCR failed for rendered page {index}: {ocr['stderr']}")
                if page_texts:
                    text = "\n\n".join(page_texts)
                    atomic_write_text(destination, text + "\n")
                    return "pdftoppm + tesseract OCR", text, warnings
        else:
            warnings.append("OCR fallback unavailable: pdftoppm and tesseract are both required")
    atomic_write_text(destination, "")
    warnings.append("No PDF text extracted; render and visually inspect the actual PDF before drawing")
    return "unavailable", "", warnings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default="/input")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--no-ocr", action="store_true")
    args = parser.parse_args()
    root, work = Path(args.input).resolve(), Path(args.work).resolve()
    if not root.is_dir():
        print(f"Input directory does not exist: {root}", file=sys.stderr)
        return 2
    extracted = work / "materials"
    extracted.mkdir(parents=True, exist_ok=True)
    entries = []
    for index, source in enumerate(sorted(path for path in root.rglob("*") if path.is_file()), 1):
        relative = source.relative_to(root).as_posix()
        digest = sha256_file(source)
        suffix = source.suffix.lower()
        record = {
            "material_id": f"m{index:03d}", "file": relative, "absolute_path": str(source),
            "sha256": digest, "version": f"sha256:{digest}", "bytes": source.stat().st_size,
            "suffix": suffix, "extraction_method": "not_applicable", "text_path": None,
            "page_count": None, "warnings": [],
        }
        destination = extracted / f"m{index:03d}.txt"
        if suffix == ".pdf":
            method, text, warnings = extract_pdf(source, destination, not args.no_ocr)
            record.update(extraction_method=method, text_path=str(destination), warnings=warnings)
            record["page_count"] = text.count("[page ") if text else None
        elif suffix in TEXT_SUFFIXES:
            try:
                raw = source.read_text(encoding="utf-8")
                if suffix == ".jsonl":
                    lines = [line for line in raw.splitlines() if line.strip()]
                    raw = "\n".join(f"[line {number}] {line}" for number, line in enumerate(lines, 1))
                elif suffix in {".csv", ".tsv"}:
                    delimiter = "\t" if suffix == ".tsv" else ","
                    rows = list(csv.reader(raw.splitlines(), delimiter=delimiter))
                    raw = "\n".join(f"[row {number}] " + " | ".join(row) for number, row in enumerate(rows, 1))
                else:
                    raw = "\n".join(f"[line {number}] {line}" for number, line in enumerate(raw.splitlines(), 1))
                atomic_write_text(destination, raw + "\n")
                record.update(extraction_method="UTF-8 direct read", text_path=str(destination))
            except UnicodeDecodeError:
                record["warnings"].append("Not valid UTF-8; use the declared renderer/OCR and record any unreadable region")
        else:
            record["warnings"].append("Binary material inventoried; inspect with the declared format-specific renderer or OCR")
        entries.append(record)
    manifest = {
        "schema_version": "1.0.0", "input_root": str(root), "materials": entries,
        "scientific_content_inference_from_filenames": False,
        "notes": "Use file+sha256 as version. Cite page/line/row or a rendered source-object locator in every source_ref.",
    }
    save_json(work / "material_manifest.json", manifest)
    save_json(work / "extraction_status.json", {
        "status": "success" if entries else "failed",
        "material_count": len(entries),
        "files_with_warnings": [entry["file"] for entry in entries if entry["warnings"]],
        "manifest": str(work / "material_manifest.json"),
    })
    print(json.dumps({"materials": len(entries), "manifest": str(work / "material_manifest.json")}, ensure_ascii=False))
    return 0 if entries else 1


if __name__ == "__main__":
    raise SystemExit(main())
