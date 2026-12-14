#!/usr/bin/env python3
"""Extract page-addressable text and optional embedded images from real sources.

PDF path: pdftotext/pdfinfo (Poppler), with PyMuPDF fallback. Plain-text sources
use direct UTF-8 reading. No OCR or missing scientific content is invented.
Python 3.9+; optional modules are selected from input_manifest tool probes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def run(command: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)


def pdfinfo_pages(executable: str | None, path: Path, timeout: int) -> int | None:
    if not executable:
        return None
    result = run([executable, str(path)], timeout)
    if result.returncode != 0:
        return None
    match = re.search(r"^Pages:\s+(\d+)\s*$", result.stdout, re.MULTILINE)
    return int(match.group(1)) if match else None


def extract_pdf(path: Path, tools: dict[str, Any], timeout: int) -> tuple[list[str], str, list[str]]:
    warnings: list[str] = []
    executables = tools.get("executables", {})
    page_count = pdfinfo_pages(executables.get("pdfinfo"), path, timeout)
    pdftotext = executables.get("pdftotext")
    if pdftotext:
        result = run([pdftotext, "-layout", "-enc", "UTF-8", str(path), "-"], timeout)
        if result.returncode == 0:
            pages = result.stdout.split("\f")
            if pages and pages[-1].strip() == "":
                pages.pop()
            if page_count is not None:
                pages = pages[:page_count] + [""] * max(0, page_count - len(pages))
            if pages:
                return pages, "pdftotext -layout", warnings
            warnings.append("pdftotext returned no page text; trying PyMuPDF.")
        else:
            warnings.append(f"pdftotext failed with exit {result.returncode}: {result.stderr.strip()}")
    if tools.get("python_modules", {}).get("fitz"):
        import fitz  # type: ignore
        with fitz.open(str(path)) as document:
            pages = [page.get_text("text") for page in document]
        return pages, "PyMuPDF get_text", warnings
    raise RuntimeError("No working PDF text extractor; install/provide Poppler or PyMuPDF as declared by resources.yaml.")


def export_pdf_images(path: Path, source_id: str, asset_dir: Path, timeout: int) -> tuple[list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    assets: list[dict[str, Any]] = []
    try:
        import fitz  # type: ignore
    except ImportError:
        return assets, ["Embedded-image export requested but PyMuPDF is unavailable."]
    asset_dir.mkdir(parents=True, exist_ok=True)
    try:
        with fitz.open(str(path)) as document:
            for page_index, page in enumerate(document):
                seen: set[int] = set()
                for image_index, image in enumerate(page.get_images(full=True), start=1):
                    xref = int(image[0])
                    if xref in seen:
                        continue
                    seen.add(xref)
                    try:
                        payload = document.extract_image(xref)
                        extension = payload.get("ext", "bin")
                        destination = asset_dir / f"{source_id}_p{page_index + 1:04d}_img{image_index:02d}.{extension}"
                        destination.write_bytes(payload["image"])
                        assets.append({
                            "source_id": source_id,
                            "page": page_index + 1,
                            "xref": xref,
                            "path": str(destination.resolve()),
                            "width": payload.get("width"),
                            "height": payload.get("height"),
                            "colorspace": payload.get("colorspace"),
                            "sha256": hashlib.sha256(payload["image"]).hexdigest(),
                            "status": "extracted"
                        })
                    except Exception as exc:
                        warnings.append(f"{source_id} page {page_index + 1} image xref {xref}: {type(exc).__name__}: {exc}")
    except Exception as exc:
        warnings.append(f"Image export failed for {source_id}: {type(exc).__name__}: {exc}")
    return assets, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("/app/work/input_manifest.json"))
    parser.add_argument("--out", type=Path, default=Path("/app/work/sources"))
    parser.add_argument("--images", action="store_true", help="Export embedded PDF raster images when PyMuPDF is available.")
    parser.add_argument("--timeout", type=int, default=60)
    args = parser.parse_args()
    manifest = read_json(args.manifest)
    args.out.mkdir(parents=True, exist_ok=True)
    catalog: dict[str, Any] = {"schema_version": "1.0", "case_id": manifest["case_id"], "sources": [], "warnings": []}
    allowed = {".pdf", ".txt", ".md", ".csv", ".tsv", ".json", ".tex", ".html", ".htm", ".xml"}
    source_files = [item for item in manifest.get("files", []) if item.get("role") == "source_material" and item.get("suffix") in allowed]
    for index, item in enumerate(source_files, start=1):
        source_id = f"S{index:02d}"
        path = Path(item["path"])
        entry: dict[str, Any] = {
            "source_id": source_id,
            "path": str(path),
            "sha256": item["sha256"],
            "suffix": path.suffix.lower(),
            "page_count": None,
            "extraction_status": "pending",
            "extraction_tool": None,
            "pages": [],
            "assets": []
        }
        try:
            if path.suffix.lower() == ".pdf":
                pages, tool, warnings = extract_pdf(path, manifest.get("tools", {}), args.timeout)
                entry["extraction_tool"] = tool
                catalog["warnings"].extend([{"source_id": source_id, "description": x} for x in warnings])
                if args.images:
                    assets, image_warnings = export_pdf_images(path, source_id, args.out / "assets", args.timeout)
                    entry["assets"] = assets
                    catalog["warnings"].extend([{"source_id": source_id, "description": x} for x in image_warnings])
            else:
                text = path.read_text(encoding="utf-8")
                pages = text.split("\f")
                entry["extraction_tool"] = "direct UTF-8 read"
            entry["pages"] = [{"page": number, "character_count": len(text), "text": text} for number, text in enumerate(pages, start=1)]
            entry["page_count"] = len(pages)
            entry["extraction_status"] = "success" if any(page.strip() for page in pages) else "empty_text"
            if not any(page.strip() for page in pages):
                catalog["warnings"].append({"source_id": source_id, "description": "No text extracted. Use actual page rendering/OCR if available; do not infer content."})
            text_path = args.out / f"{source_id}.txt"
            with text_path.open("w", encoding="utf-8") as handle:
                for number, text in enumerate(pages, start=1):
                    handle.write(f"===== {source_id} PAGE {number} =====\n{text}\n")
            entry["text_path"] = str(text_path.resolve())
            page_json = args.out / f"{source_id}.json"
            write_json(page_json, {"source_id": source_id, "path": str(path), "sha256": item["sha256"], "pages": entry["pages"]})
            entry["page_json"] = str(page_json.resolve())
            # Keep full text only in page JSON/TXT; the catalog stays bounded metadata.
            entry["pages"] = [{"page": page["page"], "character_count": page["character_count"]} for page in entry["pages"]]
        except Exception as exc:
            entry["extraction_status"] = "failed"
            entry["error"] = f"{type(exc).__name__}: {exc}"
            catalog["warnings"].append({"source_id": source_id, "description": entry["error"]})
        catalog["sources"].append(entry)
    write_json(args.out / "source_catalog.json", catalog)
    print(json.dumps({"catalog": str((args.out / "source_catalog.json").resolve()), "sources": len(catalog["sources"]), "failed": sum(x["extraction_status"] == "failed" for x in catalog["sources"])}, ensure_ascii=False))
    if not catalog["sources"]:
        return 3
    if all(item["extraction_status"] in {"failed", "empty_text"} for item in catalog["sources"]):
        return 4
    return 1 if any(item["extraction_status"] == "failed" for item in catalog["sources"]) else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"extract_sources.py: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(2)
