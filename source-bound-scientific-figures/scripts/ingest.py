#!/usr/bin/env python3
"""Read case inputs and source materials into a provenance-rich data.json.

No domain facts or numeric values are inferred from filenames. CSV/TSV/Excel/JSON
cells retain physical row numbers. PDFs are parsed with pdftotext; OCR is attempted
only when page text is empty and both pdftoppm and tesseract are available.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List

from common import SCHEMA_VERSION, atomic_write_json, load_json, relative_path, sha256_file

NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
NULLS = {"", "na", "n/a", "nan", "null", "none", "."}
SUPPORTED_TABLES = {".csv", ".tsv", ".txt", ".xlsx", ".xlsm", ".json"}
SKIP_NAMES = {"case.json", "task.md"}


def scalar(value: Any) -> Any:
    if value is None or isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(value, float) and not math.isfinite(value):
            return None
        return value
    if not isinstance(value, str):
        return value
    text = value.strip()
    if text.lower() in NULLS:
        return None
    if NUMBER.match(text):
        if re.match(r"^[+-]?0\d+$", text):
            return text
        try:
            number = float(text)
            if math.isfinite(number):
                return int(number) if number.is_integer() and "." not in text and "e" not in text.lower() else number
        except ValueError:
            pass
    return text


def clean_header(values: List[Any], fallback_prefix: str = "column") -> List[str]:
    headers: List[str] = []
    seen: Dict[str, int] = {}
    for index, value in enumerate(values, 1):
        base = str(value).strip() if value is not None and str(value).strip() else f"{fallback_prefix}_{index}"
        seen[base] = seen.get(base, 0) + 1
        headers.append(base if seen[base] == 1 else f"{base}__{seen[base]}")
    return headers


def read_delimited(path: Path) -> List[Dict[str, Any]]:
    sample = path.read_text(encoding="utf-8-sig", errors="replace")[:16384]
    if path.suffix.lower() == ".tsv":
        delimiter = "\t"
    else:
        try:
            delimiter = csv.Sniffer().sniff(sample, delimiters=",\t;|").delimiter
        except csv.Error:
            delimiter = ","
    datasets: List[Dict[str, Any]] = []
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            with path.open("r", encoding=encoding, newline="") as handle:
                reader = csv.reader(handle, delimiter=delimiter)
                raw_header = next(reader)
                headers = clean_header(raw_header)
                rows = []
                for values in reader:
                    if not values or all(not str(item).strip() for item in values):
                        continue
                    record: Dict[str, Any] = {"__row__": reader.line_num}
                    for index, header in enumerate(headers):
                        record[header] = scalar(values[index]) if index < len(values) else None
                    if len(values) > len(headers):
                        record["__extra_cells__"] = values[len(headers):]
                    rows.append(record)
            datasets.append({"table": path.stem, "columns": headers, "rows": rows,
                             "row_locator": "__row__ is the 1-based physical line returned by csv.reader; header is line 1 for single-line headers",
                             "parser": f"python csv ({encoding}, delimiter={delimiter!r})"})
            return datasets
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Cannot decode delimited file {path}")


def read_excel(path: Path) -> List[Dict[str, Any]]:
    try:
        import openpyxl
    except ImportError as exc:
        raise RuntimeError("openpyxl is required for xlsx/xlsm input") from exc
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    datasets = []
    for sheet in workbook.worksheets:
        values = list(sheet.iter_rows(values_only=True))
        if not values:
            datasets.append({"table": sheet.title, "columns": [], "rows": [], "parser": "openpyxl data_only"})
            continue
        header_row = next((i for i, row in enumerate(values) if any(v is not None for v in row)), 0)
        headers = clean_header(list(values[header_row]))
        rows = []
        for offset, raw in enumerate(values[header_row + 1:], header_row + 2):
            if not any(v is not None for v in raw):
                continue
            record = {"__row__": offset}
            for index, header in enumerate(headers):
                record[header] = scalar(raw[index]) if index < len(raw) else None
            rows.append(record)
        datasets.append({"table": sheet.title, "columns": headers, "rows": rows,
                         "row_locator": "__row__ is the 1-based Excel worksheet row", "parser": "openpyxl data_only"})
    workbook.close()
    return datasets


def read_json_tables(path: Path) -> List[Dict[str, Any]]:
    value = load_json(path)
    candidates: List[Any] = []
    if isinstance(value, list):
        candidates = [value]
    elif isinstance(value, dict):
        for key in ("rows", "data", "records", "values"):
            if isinstance(value.get(key), list):
                candidates = [value[key]]
                break
        if not candidates:
            candidates = [[{"field": str(k), "value": v if isinstance(v, (str, int, float, bool)) or v is None else json.dumps(v, ensure_ascii=False)}
                           for k, v in value.items()]]
    datasets = []
    for candidate in candidates:
        if not candidate or not all(isinstance(item, dict) for item in candidate):
            raise ValueError("JSON does not contain a rectangular list of objects")
        headers = clean_header(list(dict.fromkeys(key for item in candidate for key in item)))
        rows = []
        for index, item in enumerate(candidate, 1):
            row = {"__row__": index}
            row.update({header: scalar(item.get(header)) for header in headers})
            rows.append(row)
        datasets.append({"table": path.stem, "columns": headers, "rows": rows,
                         "row_locator": "__row__ is the 1-based JSON record index", "parser": "json records"})
    return datasets


def pdf_text(path: Path, work: Path) -> Dict[str, Any]:
    result: Dict[str, Any] = {"pages": [], "parser": None, "warnings": []}
    executable = shutil.which("pdftotext")
    text = ""
    if executable:
        process = subprocess.run([executable, "-layout", str(path), "-"], capture_output=True, text=True, timeout=120)
        if process.returncode == 0:
            text = process.stdout
            result["parser"] = "pdf-text-tool: pdftotext -layout"
        else:
            result["warnings"].append(f"pdftotext failed: {process.stderr.strip()[:500]}")
    else:
        result["warnings"].append("pdf-text-tool unavailable: pdftotext not found")
    pages = text.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    result["pages"] = [{"page": index, "text": page} for index, page in enumerate(pages, 1)]
    if any(page["text"].strip() for page in result["pages"]):
        return result
    renderer, ocr = shutil.which("pdftoppm"), shutil.which("tesseract")
    if not (renderer and ocr):
        result["warnings"].append("PDF has no extracted text; OCR not attempted because pdftoppm/tesseract is unavailable")
        return result
    result["warnings"].append("PDF text layer empty; used OCR fallback")
    result["parser"] = "ocr-tool: pdftoppm + tesseract"
    with tempfile.TemporaryDirectory(dir=work) as temporary:
        prefix = str(Path(temporary) / "page")
        subprocess.run([renderer, "-r", "300", "-png", str(path), prefix], check=True, capture_output=True, timeout=180)
        ocr_pages = []
        for index, image in enumerate(sorted(Path(temporary).glob("page-*.png")), 1):
            process = subprocess.run([ocr, str(image), "stdout"], capture_output=True, text=True, timeout=120)
            ocr_pages.append({"page": index, "text": process.stdout if process.returncode == 0 else "",
                              "ocr_warning": process.stderr.strip()[:500] if process.returncode else None})
        result["pages"] = ocr_pages
    return result


def svg_inventory(path: Path) -> Dict[str, Any]:
    root = ET.parse(path).getroot()
    elements = []
    for element in root.iter():
        tag = element.tag.rsplit("}", 1)[-1]
        element_id = element.attrib.get("id")
        if element_id or tag == "text":
            text = "".join(element.itertext()).strip() if tag == "text" else None
            elements.append({"id": element_id, "tag": tag, "text": text})
    return {"elements": elements, "root_attributes": {k.rsplit("}", 1)[-1]: v for k, v in root.attrib.items()}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default="/input")
    parser.add_argument("--work", default="/app/work")
    args = parser.parse_args()
    input_root, work = Path(args.input), Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    case_path = input_root / "case.json"
    case = load_json(case_path) if case_path.exists() else {}
    task_path = input_root / "task.md"
    output: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION, "case_id": case.get("case_id", case.get("id")),
        "case": case, "output_contract": case.get("output_contract", {}),
        "task_md": task_path.read_text(encoding="utf-8") if task_path.exists() else "",
        "source_files": [], "datasets": [], "texts": [], "editable_sources": [],
        "warnings": [], "uncertainty": [],
    }
    if not case_path.exists():
        output["warnings"].append("case.json is missing")
    if not task_path.exists():
        output["warnings"].append("task.md is missing")
    for special_path in (case_path, task_path):
        if special_path.exists():
            output["source_files"].append({
                "id": f"source_{len(output['source_files']) + 1:03d}", "path": special_path.name,
                "absolute_path": str(special_path), "sha256": sha256_file(special_path),
                "bytes": special_path.stat().st_size, "format": special_path.suffix.lstrip("."), "status": "parsed"
            })
    files = sorted(p for p in input_root.rglob("*") if p.is_file() and not p.is_symlink() and p.name not in SKIP_NAMES)
    for path in files:
        relative = relative_path(path, input_root)
        suffix = path.suffix.lower()
        source = {"id": f"source_{len(output['source_files']) + 1:03d}", "path": relative,
                  "absolute_path": str(path), "sha256": sha256_file(path), "bytes": path.stat().st_size,
                  "format": suffix.lstrip("."), "status": "registered"}
        output["source_files"].append(source)
        try:
            if suffix in SUPPORTED_TABLES and not (suffix == ".txt" and "\t" not in path.read_text(encoding="utf-8", errors="ignore")[:4096]):
                if suffix in {".xlsx", ".xlsm"}:
                    tables = read_excel(path)
                elif suffix == ".json":
                    tables = read_json_tables(path)
                else:
                    tables = read_delimited(path)
                for table in tables:
                    dataset_id = f"dataset_{len(output['datasets']) + 1:03d}"
                    table.update({"id": dataset_id, "source": {k: source[k] for k in ("path", "sha256", "id")}})
                    output["datasets"].append(table)
                    null_count = sum(value is None for row in table["rows"] for key, value in row.items() if not key.startswith("__"))
                    if null_count:
                        output["warnings"].append(f"{relative}, table {table['table']}: {null_count} empty/non-finite cells retained as null")
                source["status"] = "parsed"
            elif suffix == ".pdf":
                parsed = pdf_text(path, work)
                output["texts"].append({"source": {k: source[k] for k in ("path", "sha256", "id")},
                                        "pages": parsed["pages"], "parser": parsed["parser"]})
                output["warnings"].extend(f"{relative}: {warning}" for warning in parsed["warnings"])
                if not any(page.get("text", "").strip() for page in parsed["pages"]):
                    source["status"] = "no_text"
                    output["uncertainty"].append(f"No machine-readable text extracted from {relative}; visual inspection is required")
                else:
                    source["status"] = "parsed"
            elif suffix == ".svg":
                inventory = svg_inventory(path)
                output["editable_sources"].append({"source": {k: source[k] for k in ("path", "sha256", "id")}, **inventory})
                source["status"] = "parsed"
            elif suffix in {".md", ".txt", ".xml", ".html", ".yaml", ".yml"}:
                text = path.read_text(encoding="utf-8", errors="replace")
                output["texts"].append({"source": {k: source[k] for k in ("path", "sha256", "id")},
                                        "pages": [{"page": None, "text": text}], "parser": "UTF-8 text"})
                source["status"] = "parsed"
            else:
                output["uncertainty"].append(f"{relative}: binary/unsupported format registered but not automatically interpreted")
        except Exception as exc:
            source["status"] = "error"
            source["error"] = str(exc)
            output["warnings"].append(f"{relative}: parse failed: {exc}")
    atomic_write_json(work / "data.json", output)
    print(json.dumps({"data": str(work / "data.json"), "sources": len(output["source_files"]),
                      "datasets": len(output["datasets"]), "warnings": len(output["warnings"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
