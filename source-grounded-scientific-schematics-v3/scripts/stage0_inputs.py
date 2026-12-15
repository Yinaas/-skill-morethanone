"""Stage 0: inventory inputs, probe tools, and extract real source content.

Inputs: /input/case.json, /input/task.md, source materials, resources.yaml.
Outputs: env_summary.json, input_summary.json, materials.json, extracted text.
Dependencies: stdlib; optional pypdf, openpyxl, pdftotext, pdftoppm, tesseract.
Degradation: PDF fallback is PyPDF→Poppler→declared OCR; unreadable content is listed, never fabricated.
"""
from __future__ import annotations

import csv
import importlib.util
import json
import os
import posixpath
import random
import re
import sys
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from common import (INPUT, SEED, WORK, RunLogger, budget_guard, case_identifier,
                    command_string, ensure_dirs, finish, read_json, relative_input_path,
                    sha256_file, write_json)

from common import resume_skip

STAGE = "0_inputs"
MODULES = ["pypdf", "openpyxl", "yaml", "PIL", "cairosvg", "matplotlib"]
TOOLS = ["dot", "neato", "pdftotext", "pdftoppm", "pdffonts", "pdfinfo", "rsvg-convert",
         "inkscape", "tesseract", "fc-list", "fc-match"]


def resource_path() -> Path | None:
    candidates = [
        INPUT / "environment" / "resources.yaml",
        INPUT / "resources.yaml",
        Path("/app/environment/resources.yaml"),
        Path.cwd() / "environment" / "resources.yaml",
    ]
    return next((path for path in candidates if path.is_file()), None)


def input_files() -> list[Path]:
    return sorted((path for path in INPUT.rglob("*") if path.is_file()),
                  key=lambda path: relative_input_path(path))


def parse_pdf(path: Path, relative: str, tools: dict[str, str | None],
              modules: dict[str, bool], logger: RunLogger) -> tuple[list[dict], list[str]]:
    pages: list[dict] = []
    issues: list[str] = []
    if modules.get("pypdf"):
        try:
            from pypdf import PdfReader
            reader = PdfReader(str(path))
            for index, page in enumerate(reader.pages, 1):
                pages.append({"page": index, "text": page.extract_text() or ""})
            logger.record("pdf_parsed", decision="pypdf page text extraction",
                          details={"file": relative, "pages": len(pages)})
        except Exception as exc:
            issues.append(f"pypdf failed: {type(exc).__name__}: {exc}")
            pages = []
    if (not pages or not any(item["text"].strip() for item in pages)) and tools.get("pdftotext"):
        result = logger.command([tools["pdftotext"], "-layout", str(path), "-"], timeout=90)
        if result.returncode == 0:
            pages = [{"page": index, "text": text}
                     for index, text in enumerate(result.stdout.split("\f"), 1)]
            if pages and not pages[-1]["text"].strip():
                pages.pop()
            issues = [item for item in issues if not item.startswith("pypdf failed")] if any(
                item["text"].strip() for item in pages) else issues
            logger.record("pdf_parsed", decision="pdftotext layout fallback",
                          details={"file": relative, "pages": len(pages)})
        else:
            issues.append("pdftotext failed: " + result.stderr.strip())
    if (not pages or not any(item["text"].strip() for item in pages)) and tools.get("pdftoppm") and tools.get("tesseract"):
        page_count = max(1, len(pages))
        ocr_dir = WORK / "ocr" / path.stem
        ocr_dir.mkdir(parents=True, exist_ok=True)
        prefix = ocr_dir / "page"
        render = logger.command([tools["pdftoppm"], "-r", "180", "-png", str(path), str(prefix)], timeout=180)
        if render.returncode == 0:
            ocr_pages = []
            for index, image in enumerate(sorted(ocr_dir.glob("page-*.png")), 1):
                result = logger.command([tools["tesseract"], str(image), "stdout"], timeout=60)
                ocr_pages.append({"page": index, "text": result.stdout if result.returncode == 0 else ""})
            pages = ocr_pages
            logger.record("pdf_ocr", decision="full-page OCR after text extraction failure",
                          details={"file": relative, "pages": len(pages)})
        else:
            issues.append("OCR rendering failed: " + render.stderr.strip())
            pages = [{"page": index, "text": ""} for index in range(1, page_count + 1)]
    if not pages:
        issues.append("PDF text unavailable; no scientific content inferred from filename")
    return pages, issues


def parse_office_xml(path: Path) -> list[dict]:
    """Extract paragraphs from DOCX or slide text from PPTX without Office."""
    with zipfile.ZipFile(path) as archive:
        if path.suffix.lower() == ".docx":
            names = ["word/document.xml"]
        else:
            relationship_root = ET.fromstring(archive.read("ppt/_rels/presentation.xml.rels"))
            relationships = {node.attrib.get("Id"): node.attrib.get("Target", "")
                             for node in relationship_root}
            presentation = ET.fromstring(archive.read("ppt/presentation.xml"))
            names = []
            for node in presentation.iter():
                if node.tag.endswith("}sldId"):
                    relationship_id = next((value for key, value in node.attrib.items() if key.endswith("}id")), None)
                    target = relationships.get(relationship_id)
                    if target:
                        name = posixpath.normpath(target.lstrip("/") if target.startswith("/") else
                                                  target if target.startswith("ppt/") else "ppt/" + target)
                        if name in archive.namelist():
                            names.append(name)
            if not names:
                names = sorted((name for name in archive.namelist()
                                if name.startswith("ppt/slides/slide") and name.endswith(".xml")),
                               key=lambda name: int(re.search(r"slide(\d+)\.xml$", name).group(1)))
        pages = []
        for index, name in enumerate(names, 1):
            root = ET.fromstring(archive.read(name))
            text = "\n".join(node.text or "" for node in root.iter() if node.tag.endswith("}t"))
            pages.append({"page": index, "text": text, "locator": name})
        return pages


def parse_csv_cells(path: Path) -> list[dict]:
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle, delimiter=delimiter))
    cells = []
    for row_index, row in enumerate(rows, 1):
        for column_index, value in enumerate(row, 1):
            label = ""
            number = column_index
            while number:
                number, remainder = divmod(number - 1, 26)
                label = chr(65 + remainder) + label
            cells.append({"locator": f"{label}{row_index}", "row": row_index,
                          "column": column_index, "quote": value})
    return cells


def parse_xlsx_cells(path: Path) -> list[dict]:
    from openpyxl import load_workbook
    workbook = load_workbook(str(path), read_only=True, data_only=True)
    cells = []
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.value is not None:
                    cells.append({"locator": f"{sheet.title}!{cell.coordinate}",
                                  "row": cell.row, "column": cell.column,
                                  "quote": str(cell.value)})
    workbook.close()
    return cells


def main() -> int:
    ensure_dirs()
    if not (WORK / "budget.json").is_file():
        write_json(WORK / "budget.json", {"model_calls": 0, "max_model_calls": 64,
                                          "started_at_epoch": time.time(), "by_stage": {}, "warnings": []})
    random.seed(SEED)
    started = time.monotonic()
    logger = RunLogger(STAGE)
    if resume_skip(STAGE, logger):
        return 0
    logger.record("stage_start", command=command_string())
    # Required startup sequence, step 1: complete input listing.
    listing = logger.command(["ls", "-laR", str(INPUT)])
    if listing.returncode != 0:
        logger.record("input_listing_failed", exit_code=listing.returncode)

    # Step 2: case and output contract.
    case_path = INPUT / "case.json"
    task_path = INPUT / "task.md"
    if not case_path.is_file():
        raise FileNotFoundError("/input/case.json is required")
    case = read_json(case_path)
    task = task_path.read_text(encoding="utf-8") if task_path.is_file() else ""
    contract = case.get("output_contract", {})
    if isinstance(contract, dict):
        contract_fields = sorted(str(key) for key in contract)
    elif isinstance(contract, list):
        contract_fields = sorted(str(item.get("name", "")) if isinstance(item, dict) else str(item)
                                 for item in contract)
    else:
        contract_fields = []
    case_id = case_identifier(case)
    write_json(WORK / "input_summary.json", {
        "case_id": case_id, "output_contract": contract,
        "output_contract_fields": contract_fields,
        "task_sha256": sha256_file(task_path) if task_path.is_file() else None,
    })

    # Step 3: environment resource declaration.
    resources = resource_path()
    resource_text = resources.read_text(encoding="utf-8") if resources else ""
    resource_data = None
    if resources and importlib.util.find_spec("yaml"):
        import yaml
        resource_data = yaml.safe_load(resource_text)

    # Step 4: explicit dependency probes.
    modules: dict[str, bool] = {}
    for module in MODULES:
        result = logger.command([sys.executable, "-c", f"import {module}"])
        modules[module] = result.returncode == 0
    tools: dict[str, str | None] = {}
    for tool in TOOLS:
        result = logger.command(["which", tool])
        tools[tool] = result.stdout.strip().splitlines()[0] if result.returncode == 0 and result.stdout.strip() else None
    fonts = []
    if tools.get("fc-list"):
        result = logger.command([tools["fc-list"], ":", "family"])
        if result.returncode == 0:
            fonts = sorted({part.strip() for line in result.stdout.splitlines()
                            for part in line.split(",") if part.strip()})
    fallbacks = []
    if not modules["pypdf"] and not tools["pdftotext"]:
        fallbacks.append("PDF text: OCR only when pdftoppm and tesseract are available")
    if not modules["cairosvg"] and not tools["rsvg-convert"] and not tools["inkscape"]:
        if modules["matplotlib"]:
            fallbacks.append("CairoSVG/rsvg/Inkscape unavailable: use the real Matplotlib layout export backend")
        else:
            fallbacks.append("No SVG raster/PDF renderer or Matplotlib: retain editable SVG and mark exports failed")
    if not modules["openpyxl"]:
        fallbacks.append("XLSX: unavailable; request CSV or mark table source missing")
    if not tools["tesseract"]:
        fallbacks.append("OCR unavailable for image-only PDF pages")

    # Step 5: environment summary precedes material interpretation.
    write_json(WORK / "env_summary.json", {
        "python": sys.version.split()[0], "seed": SEED,
        "resources_file": str(resources) if resources else None,
        "resources_declared": resource_data if resource_data is not None else resource_text,
        "modules": modules, "tools": tools, "fonts": fonts,
        "fallbacks": fallbacks, "input_listing_exit_code": listing.returncode,
    })

    materials = []
    for path in input_files():
        relative = relative_input_path(path)
        suffix = path.suffix.lower()
        record = {"file": relative, "sha256": sha256_file(path), "kind": suffix.lstrip(".") or "text",
                  "pages": [], "cells": [], "issues": []}
        try:
            if suffix == ".pdf":
                record["pages"], record["issues"] = parse_pdf(path, relative, tools, modules, logger)
            elif suffix in {".csv", ".tsv"}:
                record["cells"] = parse_csv_cells(path)
                record["pages"] = [{"page": 1, "text": path.read_text(encoding="utf-8-sig")}]
            elif suffix == ".xlsx" and modules["openpyxl"]:
                record["cells"] = parse_xlsx_cells(path)
                record["pages"] = [{"page": 1, "text": "\n".join(
                    f"{cell['locator']}\t{cell['quote']}" for cell in record["cells"])}]
            elif suffix in {".docx", ".pptx"}:
                record["pages"] = parse_office_xml(path)
            elif suffix in {".txt", ".md", ".json", ".yaml", ".yml", ".svg", ".xml"}:
                record["pages"] = [{"page": 1, "text": path.read_text(encoding="utf-8")}]
            elif suffix in {".png", ".jpg", ".jpeg", ".tif", ".tiff"}:
                if tools["tesseract"]:
                    ocr = logger.command([tools["tesseract"], str(path), "stdout"], timeout=120)
                    if ocr.returncode == 0 and ocr.stdout.strip():
                        record["pages"] = [{"page": 1, "text": ocr.stdout}]
                    else:
                        record["issues"].append("Image OCR failed or returned no text; visual scientific content was not inferred")
                else:
                    record["issues"].append("Image material requires Tesseract OCR for text; no visual scientific content inferred")
            else:
                record["issues"].append("Unsupported binary material; no content inferred")
        except Exception as exc:
            record["issues"].append(f"Extraction failed: {type(exc).__name__}: {exc}")
        for page in record["pages"]:
            target = WORK / "extracted" / (relative.replace("/", "__") + f".page{page['page']:04d}.txt")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(page["text"], encoding="utf-8", newline="\n")
        materials.append(record)
        logger.record("material_extracted", details={"file": relative, "pages": len(record["pages"]),
                                                       "cells": len(record["cells"]), "issues": record["issues"]})
    write_json(WORK / "materials.json", {"case_id": case_id, "files": materials})
    if budget_guard(STAGE, logger):
        logger.record("budget_notice", decision="run stage7 after creating partial outputs")
    artifacts = [WORK / "env_summary.json", WORK / "input_summary.json", WORK / "materials.json"]
    finish(STAGE, logger, started, artifacts, {"materials": len(materials), "fallbacks": fallbacks})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
