#!/usr/bin/env python3
"""S1: parse actual inputs, extract page-anchored paper text and inspect template."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil

from common import (case_constraints, clean_text, file_record, find_inputs, public_result,
                    read_json, record, run_cmd, setup_logging, update_manifest, write_json)
from inspect_template import inspect

CAPTION = re.compile(r"^\s*(Figure|Fig\.?|Table)\s*([A-Za-z]?\d+(?:[.-]\d+)?)\s*[:.]\s*(.*)", re.I)
HEADING = re.compile(r"^\s*((?:\d+(?:\.\d+)*)[.)]?\s+)?([A-Z][A-Za-z][^\n]{2,100})$")


def pdf_pages(pdf: Path, work: Path, logger) -> tuple[list[str], str]:
    txt = work / (pdf.stem + ".txt")
    run_cmd(["pdftotext", "-layout", str(pdf), str(txt)], logger)
    pages = txt.read_text(encoding="utf-8", errors="replace").split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    quality = "native"
    if pages and sum(len(clean_text(p)) for p in pages) / len(pages) < 30 and shutil.which("tesseract"):
        quality = "ocr-fallback"
        rendered = work / "ocr-pages"
        rendered.mkdir(exist_ok=True)
        run_cmd(["pdftoppm", "-r", "180", "-png", str(pdf), str(rendered / "page")], logger, timeout=240)
        ocr_pages = []
        for image in sorted(rendered.glob("page-*.png")):
            proc = run_cmd(["tesseract", str(image), "stdout", "-l", "eng"], logger, check=False)
            ocr_pages.append(proc.stdout if proc.returncode == 0 else "")
        if sum(map(len, ocr_pages)) > sum(map(len, pages)):
            pages = ocr_pages
    elif pages and sum(len(clean_text(p)) for p in pages) / len(pages) < 30:
        quality = "low-text-no-ocr"
    return pages, quality


def structure(pages: list[str]) -> tuple[list[dict], list[dict]]:
    sections, captions = [], []
    seen_sections = set()
    for page_number, page in enumerate(pages, 1):
        for raw in page.splitlines():
            line = clean_text(raw)
            cap = CAPTION.match(line)
            if cap:
                kind = "table" if cap.group(1).lower().startswith("tab") else "figure"
                label = f"{cap.group(1)} {cap.group(2)}"
                captions.append({"id": re.sub(r"[^A-Za-z0-9]+", "-", label).strip("-").lower(),
                                 "kind": kind, "label": label, "caption": line,
                                 "page": page_number, "source_quote": line})
            head = HEADING.match(line)
            if head and len(line) < 105 and not line.endswith("."):
                title = clean_text(head.group(2))
                lower = title.lower()
                known = any(k in lower for k in ("introduction", "method", "model", "result", "experiment",
                                                   "discussion", "conclusion", "background", "limitation",
                                                   "abstract", "related work", "approach", "evaluation"))
                numbered = bool(head.group(1))
                heading_shaped = len(title.split()) <= 9 and len(line) <= 90
                if (numbered or (known and heading_shaped)) and lower not in seen_sections and not CAPTION.match(line):
                    sections.append({"title": title, "page": page_number, "numbered": numbered,
                                     "offset": max(0, page.find(raw))})
                    seen_sections.add(lower)
    deduplicated = {}
    for caption in captions:
        key = (caption["kind"], caption["label"].lower().replace("fig.", "fig"), caption["page"])
        if key not in deduplicated or len(caption["caption"]) > len(deduplicated[key]["caption"]):
            deduplicated[key] = caption
    return sections, list(deduplicated.values())


def geometric_title(pdf: Path, work: Path, logger) -> str:
    """Select the largest plausible title line on page 1, not header/affiliation text."""
    import xml.etree.ElementTree as ET
    bbox = work / "paper-bbox.html"
    run_cmd(["pdftotext", "-bbox-layout", str(pdf), str(bbox)], logger)
    root = ET.parse(bbox).getroot()
    page = next((n for n in root.iter() if n.tag.split("}")[-1] == "page"), None)
    if page is None: return ""
    candidates = []
    for line in page.iter():
        if line.tag.split("}")[-1] != "line": continue
        words = [w for w in line.iter() if w.tag.split("}")[-1] == "word"]
        if not words: continue
        text = clean_text(" ".join("".join(w.itertext()) for w in words))
        heights = sorted(float(w.get("yMax")) - float(w.get("yMin")) for w in words)
        height = heights[len(heights) // 2]
        if not 2 <= len(text.split()) <= 18 or not 6 <= len(text) <= 200: continue
        if any(k in text.lower() for k in ("arxiv", "permission", "attribution", "http", "proceedings", "abstract")): continue
        if "@" in text or any(mark in text for mark in ("∗", "†", "‡")): continue
        candidates.append((height, -float(line.get("yMin")), text))
    return max(candidates, default=(0, 0, ""), key=lambda row: (row[0], row[1]))[2]


def explicit_files(case: dict, input_dir: Path, suffixes: tuple[str, ...], keywords: tuple[str, ...]) -> tuple[list[Path], list[str]]:
    found, missing = [], []
    def visit(node, key=""):
        if isinstance(node, dict):
            for child_key, child in node.items(): visit(child, str(child_key).lower())
        elif isinstance(node, list):
            for child in node: visit(child, key)
        elif isinstance(node, str) and any(k in key for k in keywords) and node.lower().endswith(suffixes):
            candidate = Path(node)
            options = [candidate] if candidate.is_absolute() else [input_dir / candidate, input_dir / candidate.name]
            resolved = next((p.resolve() for p in options if p.exists() and p.is_file()), None)
            if resolved and resolved not in found: found.append(resolved)
            elif not resolved: missing.append(node)
    visit(case)
    return sorted(found), sorted(set(missing))


def input_role(case: dict, path: Path, kind: str) -> bool:
    """Honor explicit case paths when present, otherwise use actual files only."""
    for value in flatten(case):
        if isinstance(value, str) and value.lower().endswith(path.name.lower()) and kind in value.lower():
            return True
    return False


def flatten(value):
    if isinstance(value, dict):
        for child in value.values():
            yield from flatten(child)
    elif isinstance(value, list):
        for child in value:
            yield from flatten(child)
    else:
        yield value


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    args = ap.parse_args()
    work, output, input_dir = Path(args.work), Path(args.output), Path(args.input)
    work.mkdir(parents=True, exist_ok=True); output.mkdir(parents=True, exist_ok=True)
    logger = setup_logging(work, "S1-ingest")
    case_path = input_dir / "case.json"
    task_path = input_dir / "task.md"
    case = read_json(case_path, {})
    try:
        constraints = case_constraints(case, task_path.read_text(encoding="utf-8") if task_path.exists() else "")
    except ValueError as exc:
        case_id = str(case.get("case_id", case.get("id", "unknown-case")))
        write_json(output / "result.json", public_result(output, case_id, "failed", str(exc)))
        logger.error("%s", exc)
        return 2
    write_json(output / "result.json", public_result(output, constraints["case_id"], "partial", "S1 in progress"))
    pdfs = find_inputs(input_dir, [".pdf"])
    candidates = find_inputs(input_dir, [".pptx", ".potx"])
    primary_explicit, missing_primary = explicit_files(case, input_dir, (".pdf",), ("paper", "source_pdf", "research_pdf", "primary_pdf"))
    template_explicit, missing_template = explicit_files(case, input_dir, (".pptx", ".potx"), ("template", "target_deck"))
    starting_explicit, missing_starting = explicit_files(case, input_dir, (".pptx", ".potx"), ("starting_deck", "start_deck", "original_deck"))
    starting = starting_explicit or [p for p in candidates if any(k in p.stem.lower() for k in ("start", "source", "original", "deck"))]
    templates = template_explicit or [p for p in candidates if "template" in p.stem.lower() or input_role(case, p, "template")]
    if not templates and candidates:
        templates = [p for p in candidates if p not in starting] or candidates[:1]
    errors = []
    for missing in missing_primary + missing_template + missing_starting:
        errors.append(f"explicitly declared input is missing: {missing}")
    if len(primary_explicit) > 1: errors.append("multiple explicit primary PDFs; specify exactly one")
    if len(template_explicit) > 1: errors.append("multiple explicit target templates; specify exactly one")
    if len(starting_explicit) > 1: errors.append("multiple explicit starting decks; specify exactly one")
    if not primary_explicit and len(pdfs) > 1: errors.append("multiple PDFs but no explicit primary paper path in case.json")
    if not case_path.exists(): errors.append("missing /input/case.json")
    if not task_path.exists(): errors.append("missing /input/task.md")
    if not pdfs: errors.append("no PDF research material found")
    if not templates: errors.append("no PPTX/POTX template found")
    if errors:
        write_json(output / "result.json", public_result(output, constraints["case_id"], "failed", "; ".join(errors)))
        update_manifest(work / "manifest.json", "ingest", {"constraints": constraints, "gate1": "FAIL", "errors": errors})
        logger.error("; ".join(errors))
        return 2
    paper_path = primary_explicit[0] if primary_explicit else pdfs[0]
    template_path = templates[0]
    template_source_path = template_path
    conversion_record = None
    if template_path.suffix.lower() == ".potx":
        profile = work / "potx-convert-profile"; profile.mkdir(exist_ok=True)
        run_cmd(["libreoffice", "-env:UserInstallation=file://" + str(profile), "--headless", "--convert-to", "pptx", "--outdir", str(work), str(template_path)], logger, timeout=180)
        converted = work / (template_path.stem + ".pptx")
        if not converted.is_file():
            raise RuntimeError("POTX conversion did not produce a PPTX")
        from pptx import Presentation
        Presentation(str(converted))
        template_path = converted
        conversion_record = record("S1", "potx-conversion", "python-pptx requires PPTX input", template_source_path.name, after=str(converted))
    from common import sha256
    input_hashes = {str(path.relative_to(input_dir)): sha256(path) for path in sorted(input_dir.rglob("*")) if path.is_file()}
    previous_manifest = read_json(work / "manifest.json", {})
    if previous_manifest.get("input_hashes") and previous_manifest["input_hashes"] != input_hashes:
        reason = "Input hashes changed in an existing work directory; use a new work directory or an explicit version restore."
        write_json(output / "result.json", public_result(output, constraints["case_id"], "failed", reason))
        logger.error("%s", reason)
        return 2
    pages, quality = pdf_pages(paper_path, work, logger)
    sections, captions = structure(pages)
    import fitz
    document = fitz.open(paper_path)
    page_metadata = []
    for page_index, page in enumerate(document):
        paragraphs = []
        for block_index, block in enumerate(page.get_text("blocks"), 1):
            text = clean_text(block[4]) if len(block) > 4 else ""
            if text:
                paragraphs.append({"paragraph_id": f"P{page_index + 1:03d}-B{block_index:02d}", "text": text, "bbox": list(block[:4])})
        page_metadata.append({"page": page_index + 1, "printed_page": page.get_label() or str(page_index + 1), "paragraphs": paragraphs})
    if len(page_metadata) != len(pages):
        raise RuntimeError(f"PDF parser page-count disagreement: PyMuPDF={len(page_metadata)} pdftotext={len(pages)}")
    # Render page evidence once; later figure extraction uses the same PDF, never labels alone.
    page_dir = work / "paper-pages"
    page_dir.mkdir(exist_ok=True)
    run_cmd(["pdftoppm", "-r", "90", "-png", str(paper_path), str(page_dir / "page")], logger, timeout=300)
    template_data = inspect(template_path)
    write_json(work / "template.json", template_data)
    write_json(output / "template_report.json", template_data)
    starting_deck = None
    starting_path = next((p for p in starting if p != template_path), None)
    if starting_path:
        from pptx import Presentation
        start_prs = Presentation(str(starting_path))
        starting_deck = {"path": str(starting_path), "slides": [
            {"slide": i, "layout": slide.slide_layout.name,
             "text": [shape.text for shape in slide.shapes if getattr(shape, "has_text_frame", False) and shape.text.strip()],
             "notes": slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""}
            for i, slide in enumerate(start_prs.slides, 1)]}
        write_json(work / "starting_deck.json", starting_deck)
    paper = {"path": str(paper_path), "file": file_record(paper_path, input_dir),
             "title": geometric_title(paper_path, work, logger),
             "pages": [{"page": i + 1, "text": text, "printed_page": page_metadata[i]["printed_page"], "paragraphs": page_metadata[i]["paragraphs"]} for i, text in enumerate(pages)],
             "page_count": len(pages), "sections": sections, "captions": captions,
             "text_quality": quality}
    write_json(work / "paper.json", paper)
    resources = list(input_dir.rglob("resources.yaml")) + list(Path("/app").glob("environment/resources.yaml"))
    sources = [file_record(p, input_dir) for p in [paper_path, template_source_path] + [p for p in pdfs if p != paper_path] + ([starting_path] if starting_path else [])]
    for source_index, source in enumerate(sources, 1): source["source_id"] = f"S{source_index:03d}"
    patch = {"constraints": constraints, "case": case, "input_hashes": input_hashes, "paper": {"path": str(paper_path),
             "page_count": len(pages), "text_quality": quality, "sections": sections, "captions": captions},
             "template_path": str(template_path), "template": template_data,
             "starting_deck": starting_deck,
             "sources": sources, "resources_contract": [str(p) for p in resources],
             "gate1": "PASS", "errors": []}
    records = [conversion_record] if conversion_record else []
    if quality != "native":
        records.append(record("S1", "pdf-extraction", "native text layer insufficient", paper_path.name,
                              after=quality, severity="WARN"))
    existing = read_json(work / "manifest.json", {})
    existing["change_records"] = [r for r in existing.get("change_records", []) if r.get("stage") != "S1"]
    write_json(work / "manifest.json", existing)
    update_manifest(work / "manifest.json", "ingest", patch, records)
    logger.info("Gate1 PASS pages=%d captions=%d layouts=%d", len(pages), len(captions), len(template_data["layouts"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
