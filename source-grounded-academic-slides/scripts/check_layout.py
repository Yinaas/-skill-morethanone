#!/usr/bin/env python3
"""Validate PPTX structure, conservative text capacity, integrity, and render artifacts.

The deck is opened read-only and is never saved.  A successful render-artifact
check is not a visual-quality review; when no render report exists, visual
validation remains explicitly unperformed.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import posixpath
import re
import struct
import subprocess
import sys
import unicodedata
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from build_deck import PROTECTED_RE, SLIDE_RE, package_hashes, raw_package_hashes, slide_part_map
from common import compact, issue, read_json, sha256_file, slide_count_policy, utc_now, write_json

WORK = Path("/app/work")
OUTPUT = Path("/app/output")
NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
}
EMU_PER_PT = 12700


class Diagnostics:
    def __init__(self) -> None:
        self.errors: list[dict[str, Any]] = []
        self.warnings: list[dict[str, Any]] = []
        self.repair_targets: list[dict[str, Any]] = []

    def add(self, severity: str, code: str, message: str, page: int | None = None,
            shape: str | None = None, **details: Any) -> None:
        item = issue(code, message, **details)
        item["severity"] = severity
        if page is not None:
            item["page"] = page
        if shape is not None:
            item["shape"] = shape
        (self.errors if severity == "error" else self.warnings).append(item)
        if page is not None:
            target = next((entry for entry in self.repair_targets
                           if entry["page"] == page and entry.get("shape") == shape), None)
            if target is None:
                target = {"page": page, "shape": shape, "issues": []}
                self.repair_targets.append(target)
            if code not in target["issues"]:
                target["issues"].append(code)


def rel_targets(archive: zipfile.ZipFile, part_name: str) -> dict[str, dict[str, str]]:
    rel_name = posixpath.join(posixpath.dirname(part_name), "_rels", posixpath.basename(part_name) + ".rels")
    if rel_name not in archive.namelist():
        return {}
    root = ET.fromstring(archive.read(rel_name))
    result = {}
    for rel in root.findall("pr:Relationship", NS):
        target = rel.attrib.get("Target", "")
        if rel.attrib.get("TargetMode") == "External":
            resolved = target
        elif target.startswith("/"):
            resolved = target.lstrip("/")
        else:
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(part_name), target))
        result[rel.attrib["Id"]] = {"target": resolved, "type": rel.attrib.get("Type", "")}
    return result


def inheritance_chain(archive: zipfile.ZipFile, part: str, page: int, diagnostics: Diagnostics) -> dict[str, Any]:
    """Resolve the actual slide → layout → master → theme relationship chain."""
    chain = {"page": page, "slide": part, "layout": None, "master": None, "theme": None}
    current = part
    for field, relation in (("layout", "/slideLayout"), ("master", "/slideMaster"), ("theme", "/theme")):
        relationships = rel_targets(archive, current)
        match = next((rel for rel in relationships.values() if rel["type"].endswith(relation)), None)
        if not match:
            diagnostics.add("error", "inheritance_relationship_missing", "A required template inheritance relationship is absent.", page, relation=relation, source_part=current)
            chain["status"] = "failed"
            return chain
        target = match["target"]
        chain[field] = target
        if target not in archive.namelist():
            diagnostics.add("error", "inheritance_part_missing", "A template inheritance relationship target is absent.", page, target=target)
            chain["status"] = "failed"
            return chain
        chain[field + "_sha256"] = sha256_file_from_bytes(archive.read(target))
        current = target
    chain["status"] = "passed"
    return chain


def sha256_file_from_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def slide_size(archive: zipfile.ZipFile) -> tuple[int, int]:
    root = ET.fromstring(archive.read("ppt/presentation.xml"))
    size = root.find("p:sldSz", NS)
    if size is None:
        return 12192000, 6858000
    return int(size.attrib.get("cx", 12192000)), int(size.attrib.get("cy", 6858000))


def text_of(element: ET.Element) -> str:
    return compact("".join(node.text or "" for node in element.findall(".//a:t", NS)))


def xml_slide_details(archive: zipfile.ZipFile, part: str, page: int, width: int, height: int,
                      diagnostics: Diagnostics, max_title: int, max_bullet: int) -> dict[str, Any]:
    root = ET.fromstring(archive.read(part))
    title = ""
    body_count = 0
    for shape in root.findall(".//p:sp", NS):
        placeholder = shape.find("p:nvSpPr/p:nvPr/p:ph", NS)
        kind = placeholder.attrib.get("type", "body") if placeholder is not None else ""
        name_node = shape.find("p:nvSpPr/p:cNvPr", NS)
        name = name_node.attrib.get("name", "") if name_node is not None else ""
        value = text_of(shape)
        if kind in ("title", "ctrTitle") or name == "Academic Title":
            title = value
            if len(value) > max_title:
                diagnostics.add("error", "title_length", "Title exceeds the configured character limit.",
                                page, name or None, characters=len(value), limit=max_title)
        if kind in ("body", "obj") or name == "Academic Bullets":
            paragraphs = [text_of(p) for p in shape.findall(".//a:p", NS)]
            count = len([item for item in paragraphs if item])
            body_count = max(body_count, count)
            if count > 5:
                diagnostics.add("error", "bullet_count", "A body text shape contains more than five bullets.",
                                page, name or None, count=count, limit=5)
            for bullet_index, paragraph_text in enumerate(paragraphs, 1):
                measured = paragraph_text[1:].strip() if paragraph_text.startswith("•") else paragraph_text
                if len(measured) > max_bullet:
                    diagnostics.add("error", "bullet_length", "Deck body text exceeds the bullet character limit.",
                                    page, name or None, bullet=bullet_index, characters=len(measured), limit=max_bullet)
    if not title:
        diagnostics.add("error", "empty_title", "The slide has no non-empty assertion title.", page)
    relationships = rel_targets(archive, part)
    notes = [rel for rel in relationships.values() if rel["type"].endswith("/notesSlide")]
    notes_text = ""
    for rel in notes:
        if rel["target"] not in archive.namelist():
            diagnostics.add("error", "notes_part_missing", "The notes relationship target is absent.", page)
            continue
        notes_root = ET.fromstring(archive.read(rel["target"]))
        bodies = []
        for shape in notes_root.findall(".//p:sp", NS):
            placeholder = shape.find("p:nvSpPr/p:nvPr/p:ph", NS)
            if placeholder is not None and placeholder.attrib.get("type", "body") == "body":
                bodies.append(text_of(shape))
        notes_text = compact(" ".join(item for item in bodies if item))
    if not notes_text:
        diagnostics.add("error", "missing_notes", "Native speaker notes are absent or empty.", page)
    for picture in root.findall(".//p:pic", NS):
        name_node = picture.find("p:nvPicPr/p:cNvPr", NS)
        name = name_node.attrib.get("name", "picture") if name_node is not None else "picture"
        transform = picture.find("p:spPr/a:xfrm", NS)
        if transform is not None:
            offset, extent = transform.find("a:off", NS), transform.find("a:ext", NS)
            if offset is not None and extent is not None:
                left, top = int(offset.attrib.get("x", 0)), int(offset.attrib.get("y", 0))
                pic_w, pic_h = int(extent.attrib.get("cx", 0)), int(extent.attrib.get("cy", 0))
                if pic_w <= 0 or pic_h <= 0:
                    diagnostics.add("error", "picture_dimensions", "Picture dimensions are not positive.", page, name)
                if left < 0 or top < 0 or left + pic_w > width or top + pic_h > height:
                    diagnostics.add("error", "picture_outside_slide", "Picture extends outside the slide.", page, name,
                                    box=[left, top, pic_w, pic_h], slide=[width, height])
                if pic_w * pic_h > width * height * .85 and pic_w > width * .9 and pic_h > height * .9:
                    diagnostics.add("error", "whole_slide_picture", "A whole-slide image is not permitted.", page, name)
        crop = picture.find("p:blipFill/a:srcRect", NS)
        if crop is not None and any(int(crop.attrib.get(key, 0)) for key in ("l", "t", "r", "b")):
            diagnostics.add("warning", "picture_crop", "Picture has source cropping; verify that evidence is not cut off.",
                            page, name, crop={key: int(crop.attrib.get(key, 0)) for key in ("l", "t", "r", "b")})
        blip = picture.find("p:blipFill/a:blip", NS)
        if blip is not None:
            rid = blip.attrib.get("{%s}embed" % NS["r"])
            if rid and rid in relationships and relationships[rid]["target"] not in archive.namelist():
                diagnostics.add("error", "media_missing", "Picture media relationship target is absent.",
                                page, name, target=relationships[rid]["target"])
    return {"page": page, "part": part, "title": title, "body_paragraphs": body_count, "notes": bool(notes_text)}


def display_units(text: str) -> float:
    units = 0.0
    for char in text:
        if char == "\t":
            units += 2.0
        elif char.isspace():
            units += .30
        elif unicodedata.east_asian_width(char) in ("W", "F", "A"):
            units += 1.0
        elif char.isupper():
            units += .65
        else:
            units += .54
    return units


def inherited_font_size(paragraph: Any, default: float) -> float:
    sizes = [run.font.size.pt for run in paragraph.runs if run.font.size is not None]
    if sizes:
        return max(sizes)
    try:
        properties = paragraph._p.pPr
        if properties is not None:
            default_run = properties.find("{%s}defRPr" % NS["a"])
            if default_run is not None and default_run.attrib.get("sz"):
                return int(default_run.attrib["sz"]) / 100
    except (AttributeError, ValueError):
        pass
    return default


def estimate_text_shape(shape: Any, is_title: bool, page: int, diagnostics: Diagnostics) -> dict[str, Any] | None:
    if not getattr(shape, "has_text_frame", False) or not compact(shape.text):
        return None
    frame = shape.text_frame
    left_margin = int(frame.margin_left if frame.margin_left is not None else 91440)
    right_margin = int(frame.margin_right if frame.margin_right is not None else 91440)
    top_margin = int(frame.margin_top if frame.margin_top is not None else 45720)
    bottom_margin = int(frame.margin_bottom if frame.margin_bottom is not None else 45720)
    width_pt = max(1.0, (int(shape.width) - left_margin - right_margin) / EMU_PER_PT)
    height_pt = max(1.0, (int(shape.height) - top_margin - bottom_margin) / EMU_PER_PT)
    default_size = 28.0 if is_title else (11.0 if shape.name.startswith("Academic Caption") else 18.0)
    needed = 0.0
    line_count = 0
    for paragraph in frame.paragraphs:
        text = paragraph.text
        if not text:
            continue
        size = inherited_font_size(paragraph, default_size)
        usable = max(1.0, width_pt - int(getattr(paragraph, "level", 0) or 0) * size)
        paragraph_lines = 0
        for explicit_line in text.split("\v"):
            # CJK/full-width characters consume roughly 1em; Latin is conservatively 0.54em.
            paragraph_lines += max(1, math.ceil(display_units(explicit_line) * size / usable))
        line_count += paragraph_lines
        line_spacing = paragraph.line_spacing
        multiplier = float(line_spacing) if isinstance(line_spacing, float) else 1.20
        needed += paragraph_lines * size * max(1.05, multiplier) + size * .12
        if paragraph.space_before is not None:
            needed += paragraph.space_before.pt
        if paragraph.space_after is not None:
            needed += paragraph.space_after.pt
    ratio = needed / height_pt
    result = {"page": page, "shape": shape.name, "estimated_height_pt": round(needed, 2),
              "available_height_pt": round(height_pt, 2), "ratio": round(ratio, 3), "lines": line_count}
    if ratio > 1.0:
        # Inherited title metrics often live on the layout rather than the
        # slide. A conservative title estimate is therefore a visual-review
        # warning; body overflow remains a repair error.
        severity = "warning" if is_title else "error"
        diagnostics.add(severity, "estimated_text_overflow", "Conservative text-height estimate exceeds the shape capacity; verify the rendered PNG.",
                        page, shape.name, **{key: result[key] for key in ("estimated_height_pt", "available_height_pt", "ratio")})
    elif ratio > .85:
        diagnostics.add("warning", "possible_text_overflow", "Text is close to the conservative shape-capacity estimate.",
                        page, shape.name, ratio=result["ratio"])
    if frame.word_wrap is False:
        for paragraph in frame.paragraphs:
            size = inherited_font_size(paragraph, default_size)
            if display_units(paragraph.text) * size > width_pt:
                diagnostics.add("error", "unwrapped_text_overflow", "Text with wrapping disabled exceeds the shape width.",
                                page, shape.name)
                break
    return result


def pptx_checks(deck: Path, diagnostics: Diagnostics) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    dependency = {"python-pptx": importlib.util.find_spec("pptx") is not None}
    if not dependency["python-pptx"]:
        diagnostics.add("warning", "capacity_check_unavailable",
                        "python-pptx is not installed; XML checks ran, but text-capacity and effective-DPI estimates were not available.",
                        dependency="python-pptx")
        return [], dependency, []
    try:
        import pptx
        from pptx.enum.shapes import PP_PLACEHOLDER
        dependency["version"] = getattr(pptx, "__version__", "unknown")
        prs = pptx.Presentation(str(deck))
        estimates = []
        pictures = []
        for page, slide in enumerate(prs.slides, 1):
            for shape in slide.shapes:
                try:
                    image = shape.image
                    px_w, px_h = image.size
                    dpi_x = px_w / max(float(shape.width) / 914400.0, 1e-9)
                    dpi_y = px_h / max(float(shape.height) / 914400.0, 1e-9)
                    effective = min(dpi_x, dpi_y)
                    record = {"page": page, "shape": shape.name, "pixels": [px_w, px_h], "effective_dpi": round(effective, 1)}
                    pictures.append(record)
                    if effective < 96:
                        diagnostics.add("error", "figure_effective_dpi", "Placed source figure is below 96 effective DPI and is not delivery-safe.", page, shape.name, effective_dpi=record["effective_dpi"], pixels=record["pixels"])
                    elif effective < 150:
                        diagnostics.add("warning", "figure_effective_dpi", "Placed source figure is below 150 effective DPI; labels require visual review.", page, shape.name, effective_dpi=record["effective_dpi"], pixels=record["pixels"])
                except (AttributeError, ValueError, TypeError, ZeroDivisionError):
                    pass
                is_title = False
                try:
                    is_title = shape.placeholder_format.type in (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE)
                except (AttributeError, ValueError):
                    is_title = shape.name == "Academic Title"
                estimate = estimate_text_shape(shape, is_title, page, diagnostics)
                if estimate:
                    estimates.append(estimate)
        return estimates, dependency, pictures
    except Exception as exc:
        diagnostics.add("error", "pptx_read_failed", "python-pptx could not read the deck: %s" % exc)
        return [], dependency, []


def plan_checks(plan: Any, diagnostics: Diagnostics, max_title: int, max_bullet: int) -> None:
    if not isinstance(plan, dict) or not isinstance(plan.get("slides"), list):
        diagnostics.add("error", "plan_invalid", "The plan is absent or does not contain a slides array.")
        return
    for page, slide in enumerate(plan["slides"], 1):
        title = compact(slide.get("assertion"))
        if not title:
            diagnostics.add("error", "empty_title", "The planned assertion is empty.", page)
        elif len(title) > max_title:
            diagnostics.add("error", "title_length", "The planned assertion exceeds the title character limit.",
                            page, characters=len(title), limit=max_title)
        bullets = slide.get("bullets") or []
        if len(bullets) > 5:
            diagnostics.add("error", "bullet_count", "The plan contains more than five bullets.", page,
                            count=len(bullets), limit=5)
        for index, bullet in enumerate(bullets, 1):
            text = compact(bullet.get("text")) if isinstance(bullet, dict) else compact(bullet)
            if len(text) > max_bullet:
                diagnostics.add("error", "bullet_length", "A planned bullet exceeds the character limit.", page,
                                bullet=index, characters=len(text), limit=max_bullet)


def integrity_checks(deck: Path, task_spec: Any, build_report: Any,
                     diagnostics: Diagnostics) -> dict[str, Any]:
    baseline: Path | None = None
    if isinstance(build_report, dict) and isinstance(build_report.get("source_deck"), dict):
        value = build_report["source_deck"].get("path")
        if value:
            baseline = Path(value)
    if baseline is None and isinstance(task_spec, dict):
        value = task_spec.get("starting_deck") or task_spec.get("template")
        if value:
            baseline = Path(value)
    recorded = build_report.get("template_integrity", {}) if isinstance(build_report, dict) else {}
    use_baseline_file = bool(baseline and baseline.is_file())
    expected_source_hash = (build_report.get("source_deck", {}).get("sha256")
                            if isinstance(build_report, dict) and isinstance(build_report.get("source_deck"), dict) else None)
    if use_baseline_file and expected_source_hash and sha256_file(baseline) != expected_source_hash:
        # An in-place local edit replaces the baseline path.  Recorded pre-edit hashes
        # remain authoritative; the current output must not become its own baseline.
        use_baseline_file = False
    if use_baseline_file:
        before = package_hashes(baseline, PROTECTED_RE)
        baseline_name = str(baseline.resolve())
    elif recorded.get("master_layout_theme_before"):
        before = recorded["master_layout_theme_before"]
        baseline_name = (recorded.get("baseline_path") or "build_report recorded hashes") + " (recorded pre-build hashes)"
    else:
        diagnostics.add("warning", "integrity_not_checked", "No baseline template/starting deck or recorded hashes were available.")
        return {"status": "not_checked"}
    after = package_hashes(deck, PROTECTED_RE)
    changed = sorted(name for name in before.keys() & after.keys() if before[name] != after[name])
    missing = sorted(before.keys() - after.keys())
    for name in changed:
        diagnostics.add("error", "protected_xml_changed", "Master/layout/theme canonical XML differs from its baseline.", part=name)
    for name in missing:
        diagnostics.add("error", "protected_xml_missing", "A baseline master/layout/theme part is absent.", part=name)
    result: dict[str, Any] = {"status": "passed" if not (changed or missing) else "failed",
                              "baseline": baseline_name, "changed": changed, "missing": missing,
                              "before": before, "after": after}
    if isinstance(build_report, dict) and build_report.get("local_edit"):
        target = recorded.get("target_slide_part")
        if use_baseline_file:
            non_target_before = {name: value for name, value in package_hashes(baseline, SLIDE_RE).items() if name != target}
        else:
            non_target_before = recorded.get("non_target_slide_hashes_before", {})
        non_target_after = {name: value for name, value in package_hashes(deck, SLIDE_RE).items() if name != target}
        non_target_changed = sorted(name for name in non_target_before.keys() & non_target_after.keys()
                                    if non_target_before[name] != non_target_after[name])
        non_target_missing = sorted(non_target_before.keys() - non_target_after.keys())
        for name in non_target_changed + non_target_missing:
            diagnostics.add("error", "non_target_slide_changed", "A non-target slide changed during local edit.", part=name)
        result["non_target"] = {"status": "passed" if not (non_target_changed or non_target_missing) else "failed",
                                "changed": non_target_changed, "missing": non_target_missing,
                                "before": non_target_before, "after": non_target_after}
        recorded_parts = recorded.get("non_target_part_hashes_after", {})
        current_all = raw_package_hashes(deck)
        unauthorized = sorted(name for name, digest in recorded_parts.items() if current_all.get(name) != digest)
        for name in recorded.get("non_target_parts_changed", []) + recorded.get("non_target_parts_missing", []) + unauthorized:
            diagnostics.add("error", "non_target_part_changed", "A pre-existing non-target package part or its recorded post-edit hash differs.", part=name)
        result["non_target_package_parts"] = {"status": "passed" if not (recorded.get("non_target_parts_changed") or recorded.get("non_target_parts_missing") or unauthorized) else "failed", "checked": len(recorded_parts), "changed": unauthorized}
    return result


def png_dimensions(path: Path) -> tuple[int, int]:
    with path.open("rb") as stream:
        header = stream.read(24)
    if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise ValueError("not a valid PNG/IHDR")
    width, height = struct.unpack(">II", header[16:24])
    if width < 1 or height < 1:
        raise ValueError("zero PNG dimension")
    return width, height


def pdf_page_count(path: Path) -> tuple[int | None, str]:
    if importlib.util.find_spec("fitz") is not None:
        try:
            import fitz
            with fitz.open(str(path)) as document:
                return document.page_count, "fitz"
        except Exception:
            pass
    try:
        completed = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True, timeout=30, check=False)
        if completed.returncode == 0:
            match = re.search(r"(?m)^Pages:\s+(\d+)\s*$", completed.stdout)
            if match:
                return int(match.group(1)), "pdfinfo"
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None, "unavailable"


def render_checks(render_path: Path, deck: Path, slide_count: int,
                  diagnostics: Diagnostics) -> dict[str, Any]:
    initial_error_count = len(diagnostics.errors)
    report = read_json(render_path)
    if report is None:
        diagnostics.add("warning", "render_not_available", "No render report was supplied; rendering and visual quality are not validated.",
                        render_report=str(render_path))
        return {"status": "not_validated", "visual_validation": "not_performed", "report": str(render_path)}
    result: dict[str, Any] = {"status": "checking", "visual_validation": "not_performed",
                              "report": str(render_path), "reported_status": report.get("status")}
    if report.get("status") not in ("ok", "completed", "ok_with_uncertainties") or report.get("render_status") == "failed":
        diagnostics.add("error", "render_failed", "The render report records a failed export.", details=report.get("errors"))
    pdf_record = report.get("pdf") if isinstance(report.get("pdf"), dict) else {}
    pdf_value = pdf_record.get("path") or report.get("deck_pdf")
    out_dir = Path(report.get("out_dir") or OUTPUT)
    pdf = Path(pdf_value) if pdf_value else out_dir / "deck.pdf"
    if not pdf.is_file() or pdf.stat().st_size < 8:
        diagnostics.add("error", "pdf_missing", "The reported real PDF is absent or empty.", path=str(pdf))
    else:
        with pdf.open("rb") as stream:
            magic = stream.read(8)
            stream.seek(max(0, pdf.stat().st_size - 2048))
            tail = stream.read()
        if not magic.startswith(b"%PDF-") or b"%%EOF" not in tail:
            diagnostics.add("error", "pdf_invalid", "The PDF lacks a valid header or EOF marker.", path=str(pdf))
        expected_hash = pdf_record.get("sha256")
        if expected_hash and sha256_file(pdf) != expected_hash:
            diagnostics.add("error", "pdf_hash_mismatch", "PDF bytes differ from the render report.", path=str(pdf))
        pages, method = pdf_page_count(pdf)
        result["pdf_page_count_method"] = method
        result["pdf_page_count"] = pages
        if pages is None:
            diagnostics.add("error", "pdf_page_count_unverified", "The real PDF page count could not be independently read.")
        elif pages != slide_count:
            diagnostics.add("error", "pdf_page_count", "PDF page count does not match PPTX slide count.",
                            pdf_pages=pages, slides=slide_count)
    page_records = report.get("pages") if isinstance(report.get("pages"), list) else []
    reported_paths = [Path(item["path"]) for item in page_records if isinstance(item, dict) and item.get("path")]
    pages_dir = Path(report.get("pages_dir") or out_dir / "pages")
    disk_paths = sorted(pages_dir.glob("page-*.png")) if pages_dir.is_dir() else []
    paths = reported_paths or disk_paths
    expected_names = ["page-%03d.png" % index for index in range(1, slide_count + 1)]
    if len(paths) != slide_count or sorted(path.name for path in disk_paths) != expected_names:
        diagnostics.add("error", "png_count", "Per-page PNG files/count do not match PPTX slide count.",
                        reported=len(paths), on_disk=len(disk_paths), slides=slide_count,
                        expected_names=expected_names)
    checked = []
    for index, path in enumerate(paths, 1):
        try:
            width, height = png_dimensions(path)
            checked.append({"path": str(path), "width": width, "height": height})
            if index <= len(page_records) and isinstance(page_records[index - 1], dict):
                blank = page_records[index - 1].get("blank_screen", {})
                if blank.get("blank") is True:
                    diagnostics.add("error", "blank_rendered_page", "The rendered page is blank by the automated screen.", index, str(path))
                elif blank.get("blank") is None:
                    diagnostics.add("warning", "blank_screen_unavailable", "Blank-page screening was unavailable; visual review remains mandatory.", index, str(path))
                expected_hash = page_records[index - 1].get("sha256")
                if expected_hash and sha256_file(path) != expected_hash:
                    diagnostics.add("error", "png_hash_mismatch", "A page PNG differs from the render report.", path=str(path))
        except (OSError, ValueError) as exc:
            diagnostics.add("error", "png_invalid", "A page PNG is missing or invalid: %s" % exc, path=str(path))
    result.update({"pdf": str(pdf), "png_count": len(paths), "pngs": checked,
                   "status": "passed" if len(diagnostics.errors) == initial_error_count else "failed"})
    return result


def validate(args: argparse.Namespace) -> dict[str, Any]:
    diagnostics = Diagnostics()
    deck = Path(args.deck).resolve()
    plan = read_json(args.plan)
    task_spec = read_json(args.task_spec, {})
    build_report = read_json(args.build_report, {})
    constraints = task_spec.get("constraints", {}) if isinstance(task_spec, dict) else {}
    defaults = task_spec.get("defaults", {}) if isinstance(task_spec, dict) else {}
    limit = constraints.get("slide_limit", 12)
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        limit = 12
    max_title = defaults.get("max_title_chars", 110)
    max_bullet = defaults.get("max_bullet_chars", 180)
    if not isinstance(max_title, int) or max_title < 1:
        max_title = 110
    if not isinstance(max_bullet, int) or max_bullet < 1:
        max_bullet = 180
    result: dict[str, Any] = {"status": "error", "created_at": utc_now(), "deck": str(deck),
                              "slide_limit": limit, "visual_validation": "not_performed"}
    plan_checks(plan, diagnostics, max_title, max_bullet)
    with zipfile.ZipFile(deck) as archive:
        bad = archive.testzip()
        if bad:
            diagnostics.add("error", "zip_crc", "A PPTX package member fails its CRC check.", part=bad)
        parts = slide_part_map(deck)
        result["slide_count"] = len(parts)
        plan_slides = plan.get("slides", []) if isinstance(plan, dict) and isinstance(plan.get("slides"), list) else []
        count_policy = slide_count_policy(constraints, plan_slides)
        result["slide_count_policy"] = count_policy
        for item in count_policy["errors"]:
            diagnostics.add("error", item.get("code", "slide_count"), item.get("message", "Slide count violates the case contract."), **{k: v for k, v in item.get("details", {}).items()})
        if isinstance(plan, dict) and isinstance(plan.get("slides"), list) and len(parts) != len(plan["slides"]):
            diagnostics.add("error", "slide_count_mismatch", "PPTX and plan slide counts differ.",
                            deck=len(parts), plan=len(plan["slides"]))
        width, height = slide_size(archive)
        result["slide_size_emu"] = [width, height]
        result["xml_slides"] = [xml_slide_details(archive, parts[page], page, width, height,
                                                   diagnostics, max_title, max_bullet) for page in sorted(parts)]
        result["inheritance_chains"] = [inheritance_chain(archive, parts[page], page, diagnostics) for page in sorted(parts)]
    estimates, dependency, picture_quality = pptx_checks(deck, diagnostics)
    result["capacity_estimates"] = estimates
    result["picture_quality"] = picture_quality
    result["dependencies"] = dependency
    result["template_integrity"] = integrity_checks(deck, task_spec, build_report, diagnostics)
    result["render"] = render_checks(Path(args.render_report).resolve(), deck, len(parts), diagnostics) \
        if args.render_report else render_checks(WORK / "render_report.json", deck, len(parts), diagnostics)
    uncertainties = []
    for source in (plan, task_spec, build_report):
        if isinstance(source, dict):
            uncertainties.extend(item for item in (source.get("uncertainty") or source.get("uncertainties") or [])
                                 if isinstance(item, dict))
    uncertainties.extend(item for item in diagnostics.warnings if item["code"] in
                         {"render_not_available", "capacity_check_unavailable", "integrity_not_checked"})
    result["uncertainties"] = uncertainties
    result["errors"] = diagnostics.errors
    result["warnings"] = diagnostics.warnings
    result["repair_targets"] = diagnostics.repair_targets
    result["status"] = "error" if diagnostics.errors else ("ok_with_warnings" if diagnostics.warnings else "ok")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deck", default=str(OUTPUT / "deck.pptx"))
    parser.add_argument("--plan", default=str(WORK / "plan.json"))
    parser.add_argument("--task-spec", default=str(WORK / "task_spec.json"))
    parser.add_argument("--out", default=str(WORK / "layout_report.json"))
    parser.add_argument("--render-report", help="Optional render report; defaults to /app/work/render_report.json when present.")
    parser.add_argument("--build-report", default=str(WORK / "build_report.json"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        if not Path(args.deck).is_file():
            raise FileNotFoundError("deck not found: %s" % args.deck)
        report = validate(args)
        code = 1 if report["errors"] else 0
    except (zipfile.BadZipFile, ET.ParseError, KeyError, OSError, ValueError, TypeError) as exc:
        report = {"status": "catastrophic", "created_at": utc_now(), "visual_validation": "not_performed",
                  "errors": [issue("catastrophic", "%s: %s" % (type(exc).__name__, exc), severity="error")],
                  "warnings": [], "uncertainties": [], "repair_targets": []}
        code = 2
    except Exception as exc:
        report = {"status": "catastrophic", "created_at": utc_now(), "visual_validation": "not_performed",
                  "errors": [issue("catastrophic", "Unexpected validator failure: %s: %s" % (type(exc).__name__, exc), severity="error")],
                  "warnings": [], "uncertainties": [], "repair_targets": []}
        code = 2
    write_json(args.out, report)
    print(json.dumps({"status": report.get("status"), "errors": len(report.get("errors", [])),
                      "warnings": len(report.get("warnings", [])), "out": str(Path(args.out).resolve())},
                     ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
