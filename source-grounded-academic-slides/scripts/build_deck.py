#!/usr/bin/env python3
"""Build or locally edit an editable academic PPTX from a grounded slide plan.

The source template/starting deck is loaded in place: its masters, layouts, theme,
and non-target slides are never reconstructed.  This script does not render or
make any claim about visual quality; use export_render.py and check_layout.py for
those separate operations.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from common import compact, file_record, issue, read_json, sha256_file, slide_count_policy, utc_now, write_json

WORK = Path("/app/work")
OUTPUT = Path("/app/output")
SKILL_DIR = Path("/skills/weekly-skill")
SLIDE_RE = re.compile(r"^ppt/slides/slide(\d+)\.xml$")
PROTECTED_RE = re.compile(r"^ppt/(?:slideMasters|slideLayouts|theme)/[^/]+\.xml$")


def canonical_hash(data: bytes) -> str:
    """Return a stable C14N hash, with a conservative fallback for odd XML."""
    try:
        canonical = ET.canonicalize(xml_data=data, with_comments=False)
        if isinstance(canonical, str):
            canonical = canonical.encode("utf-8")
    except (ET.ParseError, ValueError):
        canonical = ET.tostring(ET.fromstring(data), encoding="utf-8")
    return hashlib.sha256(canonical).hexdigest()


def package_hashes(path: Path, pattern: Any) -> dict[str, str]:
    result: dict[str, str] = {}
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            if pattern.match(name):
                result[name] = canonical_hash(archive.read(name))
    return result


def raw_package_hashes(path: Path) -> dict[str, str]:
    """Byte-level hashes for every existing package file, including relationships."""
    result = {}
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            if not info.is_dir():
                result[info.filename] = hashlib.sha256(archive.read(info.filename)).hexdigest()
    return result


def local_allowed_parts(path: Path, target_part: str) -> set[str]:
    """Only the target slide/notes and required package registrations may differ."""
    allowed = {target_part, "[Content_Types].xml"}
    rel_name = str(Path(target_part).parent / "_rels" / (Path(target_part).name + ".rels")).replace("\\", "/")
    allowed.add(rel_name)
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        # A deck without an existing notes master needs one shared registration
        # when native notes are first created. No slide ID/order change is allowed.
        if not any(name.startswith("ppt/notesMasters/") and name.endswith(".xml") for name in names):
            allowed.update({"ppt/presentation.xml", "ppt/_rels/presentation.xml.rels"})
        if rel_name in names:
            root = ET.fromstring(archive.read(rel_name))
            for rel in root:
                if rel.attrib.get("Type", "").endswith("/notesSlide"):
                    target = rel.attrib.get("Target", "")
                    notes = str(Path(target_part).parent / target).replace("\\", "/")
                    parts = []
                    for part in notes.split("/"):
                        if part == ".." and parts:
                            parts.pop()
                        elif part not in ("", "."):
                            parts.append(part)
                    notes = "/".join(parts)
                    allowed.add(notes)
                    allowed.add(str(Path(notes).parent / "_rels" / (Path(notes).name + ".rels")).replace("\\", "/"))
    return allowed


def slide_part_map(path: Path) -> dict[int, str]:
    """Map one-based presentation order to slide part names, not filename order."""
    ns = {"p": "http://schemas.openxmlformats.org/presentationml/2006/main",
          "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
          "pr": "http://schemas.openxmlformats.org/package/2006/relationships"}
    with zipfile.ZipFile(path) as archive:
        presentation = ET.fromstring(archive.read("ppt/presentation.xml"))
        rels = ET.fromstring(archive.read("ppt/_rels/presentation.xml.rels"))
        targets = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rels.findall("pr:Relationship", ns)}
        result: dict[int, str] = {}
        for index, slide_id in enumerate(presentation.findall("p:sldIdLst/p:sldId", ns), 1):
            rid = slide_id.attrib["{%s}id" % ns["r"]]
            target = targets[rid].replace("\\", "/")
            if target.startswith("/"):
                name = target.lstrip("/")
            else:
                name = str(Path("ppt") / target)
            # Normalize ppt/../media style paths without touching the filesystem.
            parts: list[str] = []
            for part in name.split("/"):
                if part == "..":
                    if parts:
                        parts.pop()
                elif part not in ("", "."):
                    parts.append(part)
            result[index] = "/".join(parts)
        return result


def restore_package_parts(output: Path, baseline: Path, names: set[str]) -> None:
    """Restore protected parts byte-for-byte after python-pptx serialization."""
    if not names:
        return
    with zipfile.ZipFile(baseline) as source:
        baseline_info = {info.filename: info for info in source.infolist() if info.filename in names}
        baseline_data = {name: source.read(name) for name in names if name in source.namelist()}
    fd, temporary = tempfile.mkstemp(prefix=output.name + ".", suffix=".pptx", dir=str(output.parent))
    os.close(fd)
    try:
        with zipfile.ZipFile(output) as current, zipfile.ZipFile(temporary, "w") as merged:
            current_names = set(current.namelist())
            for info in current.infolist():
                data = baseline_data.get(info.filename, current.read(info.filename))
                merged.writestr(info, data)
            # Restoration also covers a serializer dropping a protected part.
            for name in sorted(set(baseline_data) - current_names):
                merged.writestr(baseline_info[name], baseline_data[name])
        os.replace(temporary, output)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def integrity_record(baseline: Path | None, output: Path, local_edit: bool,
                     target_part: str | None, allowed_parts: set[str] | None = None) -> dict[str, Any]:
    record: dict[str, Any] = {
        "method": "canonical XML SHA-256; protected parts also restored byte-for-byte",
        "baseline_path": str(baseline) if baseline else None,
        "changed": [], "missing": [], "added": [], "status": "not_checked",
    }
    if not baseline or not baseline.exists():
        record["uncertainty"] = "No source deck was available for integrity comparison."
        return record
    before_master = package_hashes(baseline, PROTECTED_RE)
    after_master = package_hashes(output, PROTECTED_RE)
    before_slides = package_hashes(baseline, SLIDE_RE)
    after_slides = package_hashes(output, SLIDE_RE)
    changed = sorted(name for name in before_master.keys() & after_master.keys()
                     if before_master[name] != after_master[name])
    record.update({
        "master_layout_theme_before": before_master,
        "master_layout_theme_after": after_master,
        "changed": changed,
        "missing": sorted(before_master.keys() - after_master.keys()),
        "added": sorted(after_master.keys() - before_master.keys()),
    })
    if local_edit:
        non_target_before = {name: digest for name, digest in before_slides.items() if name != target_part}
        non_target_after = {name: digest for name, digest in after_slides.items() if name != target_part}
        non_target_changed = sorted(
            name for name in non_target_before.keys() & non_target_after.keys()
            if non_target_before[name] != non_target_after[name]
        )
        record.update({
            "target_slide_part": target_part,
            "non_target_slide_hashes_before": non_target_before,
            "non_target_slide_hashes_after": non_target_after,
            "non_target_changed": non_target_changed,
            "non_target_missing": sorted(non_target_before.keys() - non_target_after.keys()),
            "non_target_added": sorted(non_target_after.keys() - non_target_before.keys()),
        })
    else:
        non_target_changed = []
    if local_edit:
        allowed = allowed_parts or {target_part, "[Content_Types].xml"}
        before_all = raw_package_hashes(baseline)
        after_all = raw_package_hashes(output)
        protected_names = set(before_all) - allowed
        part_changed = sorted(name for name in protected_names & after_all.keys() if before_all[name] != after_all[name])
        part_missing = sorted(protected_names - after_all.keys())
        record.update({
            "allowed_changed_parts": sorted(allowed),
            "non_target_part_hashes_before": {name: before_all[name] for name in sorted(protected_names)},
            "non_target_part_hashes_after": {name: after_all.get(name) for name in sorted(protected_names)},
            "non_target_parts_changed": part_changed,
            "non_target_parts_missing": part_missing,
            "new_parts": sorted(set(after_all) - set(before_all)),
        })
    non_target_missing = record.get("non_target_missing", [])
    non_target_added = record.get("non_target_added", [])
    part_changed = record.get("non_target_parts_changed", [])
    part_missing = record.get("non_target_parts_missing", [])
    record["status"] = "passed" if not (changed or record["missing"] or non_target_changed
                                           or non_target_missing or non_target_added or part_changed or part_missing) else "failed"
    return record


def placeholder_type(shape: Any) -> Any:
    try:
        return shape.placeholder_format.type
    except (AttributeError, ValueError):
        return None


def placeholder_shapes(slide: Any, pptx_enum: Any) -> dict[str, list[Any]]:
    groups = {"title": [], "body": [], "picture": [], "other": []}
    footer_types = {pptx_enum.FOOTER, pptx_enum.DATE, pptx_enum.SLIDE_NUMBER}
    title_types = {pptx_enum.TITLE, pptx_enum.CENTER_TITLE}
    body_types = {pptx_enum.BODY, pptx_enum.OBJECT}
    for shape in slide.shapes:
        if not getattr(shape, "is_placeholder", False):
            continue
        kind = placeholder_type(shape)
        if kind in footer_types:  # Deliberately never populate or repurpose footer placeholders.
            continue
        if kind in title_types:
            groups["title"].append(shape)
        elif kind == pptx_enum.PICTURE:
            groups["picture"].append(shape)
        elif kind in body_types:
            groups["body"].append(shape)
        else:
            groups["other"].append(shape)
    return groups


def set_shape_name(shape: Any, name: str) -> None:
    try:
        shape.name = name
    except (AttributeError, ValueError):
        pass


def write_title(slide: Any, title: str, groups: dict[str, list[Any]], pptx_module: Any,
                slots: list[dict[str, Any]], changes: list[dict[str, Any]], page: int) -> None:
    if groups["title"]:
        shape = groups["title"][0]
        shape.text_frame.clear()
        shape.text_frame.paragraphs[0].text = title
        method = "title_placeholder"
    else:
        width = slide.part.package.presentation_part.presentation.slide_width
        height = slide.part.package.presentation_part.presentation.slide_height
        shape = slide.shapes.add_textbox(int(width * 0.06), int(height * 0.04),
                                         int(width * 0.88), int(height * 0.14))
        set_shape_name(shape, "Academic Title")
        shape.text_frame.word_wrap = True
        shape.text_frame.paragraphs[0].text = title
        for run in shape.text_frame.paragraphs[0].runs:
            run.font.size = pptx_module.util.Pt(26)
            # Font family and color remain inherited from the theme.
        method = "fallback_textbox"
        changes.append(issue("fallback_slot", "Title placeholder unavailable; a theme-inherited text box was used.",
                             page=page, role="title", shape=shape.name))
    slots.append({"page": page, "role": "title", "shape": shape.name,
                  "shape_id": shape.shape_id, "method": method, "characters": len(title)})


def bullet_text(item: Any) -> str:
    if isinstance(item, dict):
        return compact(item.get("text"))
    return compact(item)


def write_bullets(slide: Any, bullets: list[str], groups: dict[str, list[Any]], area: tuple[int, int, int, int],
                  pptx_module: Any, slots: list[dict[str, Any]], changes: list[dict[str, Any]],
                  page: int) -> None:
    if not bullets:
        return
    if groups["body"]:
        shape = groups["body"][0]
        method = "body_placeholder"
    else:
        shape = slide.shapes.add_textbox(*area)
        set_shape_name(shape, "Academic Bullets")
        method = "fallback_textbox"
        changes.append(issue("fallback_slot", "Body placeholder unavailable; a theme-inherited text box was used.",
                             page=page, role="bullets", shape=shape.name))
    if method == "body_placeholder":
        shape.left, shape.top, shape.width, shape.height = area
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    for index, text in enumerate(bullets):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.text = text if method == "body_placeholder" else "• " + text
        paragraph.level = 0
        if method == "fallback_textbox":
            for run in paragraph.runs:
                run.font.size = pptx_module.util.Pt(16)
    slots.append({"page": page, "role": "bullets", "shape": shape.name,
                  "shape_id": shape.shape_id, "method": method, "count": len(bullets)})


def picture_area(area: tuple[int, int, int, int], index: int, count: int,
                 caption: bool) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    left, top, width, height = area
    rows = max(1, (count + 1) // 2)
    columns = 1 if count == 1 else 2
    row, column = divmod(index, columns)
    cell_w = width // columns
    cell_h = height // rows
    cell = (left + column * cell_w, top + row * cell_h, cell_w, cell_h)
    caption_h = min(int(cell_h * 0.24), 700000) if caption else 0
    gap = 50000 if caption else 0
    image = (cell[0], cell[1], cell[2], max(1, cell[3] - caption_h - gap))
    caption_box = (cell[0], cell[1] + cell[3] - caption_h, cell[2], max(1, caption_h))
    return image, caption_box


def contain_picture(picture: Any, area: tuple[int, int, int, int]) -> None:
    """Fit a picture without cropping and never expand it to a whole-slide image."""
    left, top, width, height = area
    try:
        px_w, px_h = picture.image.size
        ratio = min(width / px_w, height / px_h)
        pic_w, pic_h = max(1, int(px_w * ratio)), max(1, int(px_h * ratio))
    except Exception:
        pic_w, pic_h = width, height
    picture.crop_left = picture.crop_right = picture.crop_top = picture.crop_bottom = 0
    picture.left = left + (width - pic_w) // 2
    picture.top = top + (height - pic_h) // 2
    picture.width, picture.height = pic_w, pic_h


def resolve_figure(figure: dict[str, Any], report_items: dict[str, dict[str, Any]]) -> Path | None:
    report = report_items.get(str(figure.get("id") or ""), {})
    # Full-page review images and automatic crops awaiting visual review are
    # deliberately ineligible for deck insertion.
    if figure.get("deck_safe") is False or (report and report.get("deck_safe") is not True):
        return None
    values: list[Any] = [figure.get("file")]
    values.extend(report.get(key) for key in ("file", "path", "output", "output_file"))
    candidates: list[Path] = []
    for value in values:
        if not isinstance(value, str) or not value:
            continue
        path = Path(value)
        if path.is_absolute():
            candidates.append(path)
        else:
            candidates.extend((WORK / "figures" / path, WORK / path, path.resolve()))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    return None


def write_caption(slide: Any, caption: str, area: tuple[int, int, int, int], pptx_module: Any,
                  slots: list[dict[str, Any]], page: int, figure_id: str) -> None:
    if not caption:
        return
    shape = slide.shapes.add_textbox(*area)
    set_shape_name(shape, "Academic Caption " + figure_id)
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    # Only surrounding whitespace is removed; the supplied excerpt is not paraphrased or truncated.
    frame.paragraphs[0].text = caption.strip()
    for run in frame.paragraphs[0].runs:
        run.font.size = pptx_module.util.Pt(11)
    slots.append({"page": page, "role": "caption", "figure_id": figure_id,
                  "shape": shape.name, "shape_id": shape.shape_id,
                  "method": "fallback_textbox", "verbatim_from_plan": True})


def write_figures(slide: Any, figures: list[dict[str, Any]], groups: dict[str, list[Any]],
                  content_area: tuple[int, int, int, int], pptx_module: Any,
                  report_items: dict[str, dict[str, Any]], slots: list[dict[str, Any]],
                  changes: list[dict[str, Any]], uncertainties: list[dict[str, Any]], page: int) -> None:
    for index, figure in enumerate(figures):
        figure_id = str(figure.get("id") or "figure-%d" % (index + 1))
        caption = figure.get("caption") if isinstance(figure.get("caption"), str) else ""
        source = resolve_figure(figure, report_items)
        use_placeholder = index < len(groups["picture"])
        if use_placeholder:
            placeholder = groups["picture"][index]
            area = (int(placeholder.left), int(placeholder.top), int(placeholder.width), int(placeholder.height))
            image_area, caption_area = picture_area(area, 0, 1, bool(caption.strip()))
            method = "picture_placeholder"
        else:
            image_area, caption_area = picture_area(content_area, index, len(figures), bool(caption.strip()))
            method = "content_area_picture"
        if source is None:
            uncertainties.append(issue("figure_missing", "Figure source was not found or was not deck-safe; no image was inserted.",
                                       page=page, figure_id=figure_id,
                                       requested=figure.get("file")))
            changes.append(issue("figure_omitted", "A missing figure was recorded rather than replaced with invented content.",
                                 page=page, figure_id=figure_id))
            missing = slide.shapes.add_textbox(*image_area)
            set_shape_name(missing, "Academic Missing Figure " + figure_id)
            missing.text_frame.word_wrap = True
            missing.text_frame.paragraphs[0].text = "原图缺失 / source figure unavailable: " + figure_id
            for run in missing.text_frame.paragraphs[0].runs:
                run.font.size = pptx_module.util.Pt(14)
            slots.append({"page": page, "role": "missing_figure", "figure_id": figure_id,
                          "shape": missing.name, "method": "explicit_editable_missing_label"})
        else:
            try:
                if use_placeholder:
                    picture = groups["picture"][index].insert_picture(str(source))
                else:
                    picture = slide.shapes.add_picture(str(source), *image_area)
                contain_picture(picture, image_area)
                set_shape_name(picture, "Academic Figure " + figure_id)
                slots.append({"page": page, "role": "figure", "figure_id": figure_id,
                              "shape": picture.name, "shape_id": picture.shape_id,
                              "method": method, "source": str(source), "crop": 0})
                if not use_placeholder:
                    changes.append(issue("fallback_slot", "No picture placeholder was available; the source image was fitted inside the content area.",
                                         page=page, figure_id=figure_id, shape=picture.name))
            except Exception as exc:
                uncertainties.append(issue("figure_insert_failed", "The figure could not be inserted: %s" % exc,
                                           page=page, figure_id=figure_id, source=str(source)))
        write_caption(slide, caption, caption_area, pptx_module, slots, page, figure_id)


def evidence_notes(slide_plan: dict[str, Any]) -> list[str]:
    evidence: list[Any] = []
    evidence.extend(slide_plan.get("evidence") or [])
    for bullet in slide_plan.get("bullets") or []:
        if isinstance(bullet, dict):
            evidence.extend(bullet.get("evidence") or [])
    lines: list[str] = []
    for item in evidence:
        if not isinstance(item, dict):
            continue
        quote = str(item.get("quote") or "").strip()
        if not quote:
            continue
        location = "p. %s" % item.get("page") if item.get("page") is not None else "page not supplied"
        if item.get("section"):
            location += ", %s" % compact(item["section"])
        lines.append("Evidence (%s): %s" % (location, quote))
    return lines


def write_notes(slide: Any, slide_plan: dict[str, Any], slots: list[dict[str, Any]], page: int) -> None:
    supplied = [str(item) for item in (slide_plan.get("notes") or []) if str(item).strip()]
    lines = supplied + evidence_notes(slide_plan)
    if not lines:
        # Do not create a notes part merely to inspect one; check_layout will report it missing.
        return
    frame = slide.notes_slide.notes_text_frame
    if frame is None:
        return
    frame.text = "\n".join(lines)
    slots.append({"page": page, "role": "speaker_notes", "method": "native_notes", "lines": len(lines)})


def remove_slide(prs: Any, index: int) -> None:
    slide_id = prs.slides._sldIdLst[index]
    rel_id = slide_id.rId
    prs.part.drop_rel(rel_id)
    del prs.slides._sldIdLst[index]


def choose_layout(prs: Any, has_figure: bool, pptx_enum: Any) -> Any:
    best = prs.slide_layouts[0]
    best_score = -1000
    for layout in prs.slide_layouts:
        types = []
        title_shapes = []
        for shape in layout.placeholders:
            try:
                kind = shape.placeholder_format.type
                types.append(kind)
                if kind in (pptx_enum.TITLE, pptx_enum.CENTER_TITLE):
                    title_shapes.append(shape)
            except ValueError:
                pass
        score = 0
        if any(kind in (pptx_enum.TITLE, pptx_enum.CENTER_TITLE) for kind in types):
            score += 4
            # Assertion-evidence decks need a readable page-level claim before
            # the evidence. Picture-caption layouts often place titles at the
            # bottom, so geometry participates in layout selection.
            if title_shapes and min(int(shape.top) for shape in title_shapes) < int(prs.slide_height * 0.45):
                score += 5
            else:
                score -= 6
        if any(kind in (pptx_enum.BODY, pptx_enum.OBJECT) for kind in types):
            score += 3
        if has_figure and pptx_enum.PICTURE in types:
            score += 4
        score -= sum(kind in (pptx_enum.FOOTER, pptx_enum.DATE, pptx_enum.SLIDE_NUMBER) for kind in types)
        if score > best_score:
            best, best_score = layout, score
    return best


def report_figure_items(figure_report: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(figure_report, dict):
        return {}
    values = figure_report.get("figures") or figure_report.get("items") or []
    result = {}
    if isinstance(values, list):
        for item in values:
            if not isinstance(item, dict):
                continue
            # extract_figures.py calls the caption identifier "ref"; accepting
            # both names keeps the report schema explicit and interoperable.
            for key in (item.get("id"), item.get("ref")):
                if key is not None:
                    result[str(key)] = item
    return result


def load_pptx() -> tuple[Any, Any]:
    if importlib.util.find_spec("pptx") is None:
        raise RuntimeError("python-pptx is required to build a PPTX but is not installed. "
                           "Install the optional 'python-pptx' dependency; no deck was generated.")
    import pptx
    from pptx.enum.shapes import PP_PLACEHOLDER
    return pptx, PP_PLACEHOLDER


def edit_single_shape(slide: Any, edit: Any, requested_name: str, changes: list[dict[str, Any]], page: int) -> None:
    if not isinstance(edit, dict) or compact(edit.get("shape")) != requested_name or not compact(edit.get("text")):
        raise ValueError("Object edit requires object_edit.shape equal to --only-shape and non-empty object_edit.text.")
    matches = [shape for shape in slide.shapes if shape.name == requested_name]
    if len(matches) != 1 or not matches[0].has_text_frame:
        raise ValueError("--only-shape must identify exactly one existing text-capable shape on the target slide.")
    shape = matches[0]
    runs = [run for paragraph in shape.text_frame.paragraphs for run in paragraph.runs]
    if runs:
        runs[0].text = compact(edit["text"])
        for run in runs[1:]:
            run.text = ""
    else:
        shape.text = compact(edit["text"])
    changes.append(issue("local_shape_edited", "Only the requested existing shape text was changed; all other slide shapes and notes were left untouched.", page=page, shape=requested_name, statement_type=edit.get("statement_type")))


def build(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    plan = read_json(args.plan)
    task_spec = read_json(args.task_spec, {})
    figure_report = read_json(args.figure_report, {})
    uncertainties: list[dict[str, Any]] = []
    changes: list[dict[str, Any]] = []
    slots: list[dict[str, Any]] = []
    report: dict[str, Any] = {
        "status": "error", "case_id": (plan or {}).get("case_id") if isinstance(plan, dict) else None,
        "created_at": utc_now(), "skill_dir": str(SKILL_DIR), "visual_rendering": "not_performed",
        "changes": changes, "slot_use": slots, "uncertainties": uncertainties,
    }
    if not isinstance(plan, dict) or not isinstance(plan.get("slides"), list):
        report["errors"] = [issue("plan_invalid", "plan.json must contain a slides array.")]
        return report, 2
    uncertainties.extend(item for item in (plan.get("uncertainty") or []) if isinstance(item, dict))
    if isinstance(task_spec, dict):
        uncertainties.extend(item for item in (task_spec.get("uncertainty") or []) if isinstance(item, dict))
    if isinstance(figure_report, dict):
        uncertainties.extend(item for item in (figure_report.get("uncertainty") or figure_report.get("uncertainties") or [])
                             if isinstance(item, dict))
    constraints = task_spec.get("constraints", {}) if isinstance(task_spec, dict) else {}
    limit = constraints.get("slide_limit", 12)
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        limit = 12
        uncertainties.append(issue("constraint_default", "Invalid or absent slide limit; 12 was used."))
    slides = plan["slides"]
    report["slide_limit"] = limit
    report["requested_slide_count"] = len(slides)
    count_policy = slide_count_policy(constraints, slides)
    report["slide_count_policy"] = count_policy
    if not count_policy["compliant"]:
        report["errors"] = count_policy["errors"]
        return report, 1
    if args.only_slide is not None and (args.only_slide < 1 or args.only_slide > len(slides)):
        report["errors"] = [issue("target_invalid", "--only-slide is outside the plan slide range.",
                                  target=args.only_slide)]
        return report, 1
    try:
        pptx, pp_placeholder = load_pptx()
    except Exception as exc:
        report["errors"] = [issue("dependency_missing", str(exc), dependency="python-pptx")]
        report["dependency"] = {"python-pptx": False}
        return report, 2
    report["dependency"] = {"python-pptx": True, "version": getattr(pptx, "__version__", "unknown")}

    existing = Path(args.existing).resolve() if args.existing else None
    local_edit = existing is not None
    if local_edit and not existing.is_file():
        report["errors"] = [issue("existing_missing", "The existing deck does not exist.", path=str(existing))]
        return report, 2
    starting = (task_spec.get("starting_deck") or "") if isinstance(task_spec, dict) else ""
    template = (task_spec.get("template") or "") if isinstance(task_spec, dict) else ""
    source = existing or (Path(starting).resolve() if starting else None) or (Path(template).resolve() if template else None)
    if source and not source.is_file():
        report["errors"] = [issue("source_missing", "Template/starting deck was not found.", path=str(source))]
        return report, 2
    try:
        prs = pptx.Presentation(str(source)) if source else pptx.Presentation()
        if source is None:
            uncertainties.append(issue("template_missing", "No template was supplied; the python-pptx default deck was used and the result is partial."))
        report["source_role"] = "existing" if existing else ("starting_deck" if starting else ("template" if template else "default"))
        report["source_deck"] = file_record(source, report["source_role"]) if source else None
        if local_edit:
            if len(prs.slides) != len(slides):
                report["errors"] = [issue("local_edit_count", "Local edit requires the existing deck and full plan to have identical slide counts.",
                                          existing=len(prs.slides), plan=len(slides))]
                return report, 1
            before_parts = slide_part_map(existing)
            target_part = before_parts[args.only_slide]
        else:
            target_part = None
            # Adapt existing slides. Only surplus slides are removed, and only to match the plan/limit.
            while len(prs.slides) > len(slides):
                removed = len(prs.slides)
                remove_slide(prs, removed - 1)
                changes.append(issue("surplus_slide_removed", "A surplus starting-deck slide was removed to match the plan.",
                                     page=removed, reason="plan_count_and_slide_limit"))
            while len(prs.slides) < len(slides):
                next_plan = slides[len(prs.slides)]
                layout = choose_layout(prs, bool(next_plan.get("figures")), pp_placeholder)
                prs.slides.add_slide(layout)
                changes.append(issue("slide_added", "A slide was added from an existing layout without modifying the layout.",
                                     page=len(prs.slides), layout=layout.name))

        targets = [args.only_slide - 1] if local_edit else list(range(len(slides)))
        report_items = report_figure_items(figure_report)
        for index in targets:
            page = index + 1
            slide_plan = slides[index]
            slide = prs.slides[index]
            if local_edit and args.only_shape:
                edit_single_shape(slide, slide_plan.get("object_edit"), args.only_shape, changes, page)
                continue
            if local_edit:
                # Rebuild only shapes previously generated by this skill on the target slide.
                # This prevents duplicate fallback boxes/images on repeated local edits.
                for shape in list(slide.shapes):
                    if shape.name.startswith("Academic "):
                        element = shape._element
                        element.getparent().remove(element)
                changes.append(issue("local_slide_refreshed", "Only generated shapes on the requested slide were refreshed.",
                                     page=page))
            groups = placeholder_shapes(slide, pp_placeholder)
            figures = [item for item in (slide_plan.get("figures") or []) if isinstance(item, dict)]
            assertion = compact(slide_plan.get("assertion"))
            if not assertion:
                uncertainties.append(issue("assertion_missing", "The slide has no assertion; the title was left empty for repair.", page=page))
            write_title(slide, assertion, groups, pptx, slots, changes, page)
            raw_bullets = slide_plan.get("bullets") or []
            bullets = [bullet_text(item) for item in raw_bullets]
            bullets = [item for item in bullets if item]
            if len(bullets) > 5:
                uncertainties.append(issue("bullets_truncated", "Only five bullets were retained; omitted bullets require plan-level repair.",
                                           page=page, original_count=len(bullets), omitted=bullets[5:]))
                changes.append(issue("bullet_limit", "Bullets beyond five were not placed on the slide.", page=page))
                bullets = bullets[:5]
            if groups["body"]:
                base = groups["body"][0]
                content = (int(base.left), int(base.top), int(base.width), int(base.height))
            elif groups["other"]:
                candidates = [shape for shape in groups["other"] if hasattr(shape, "text_frame")]
                if candidates:
                    base = max(candidates, key=lambda item: int(item.width) * int(item.height))
                    content = (int(base.left), int(base.top), int(base.width), int(base.height))
                else:
                    content = (int(prs.slide_width * .06), int(prs.slide_height * .22),
                               int(prs.slide_width * .88), int(prs.slide_height * .68))
            else:
                content = (int(prs.slide_width * .06), int(prs.slide_height * .22),
                           int(prs.slide_width * .88), int(prs.slide_height * .68))
            text_area = content
            figure_area = content
            if figures and not groups["picture"]:
                if bullets:
                    text_width = int(content[2] * .47)
                    text_area = (content[0], content[1], text_width, content[3])
                    figure_area = (content[0] + text_width + 100000, content[1],
                                   content[2] - text_width - 100000, content[3])
            write_bullets(slide, bullets, groups, text_area, pptx, slots, changes, page)
            write_figures(slide, figures, groups, figure_area, pptx, report_items, slots,
                          changes, uncertainties, page)
            write_notes(slide, slide_plan, slots, page)

        output = Path(args.out).resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=output.name + ".", suffix=".pptx", dir=str(output.parent))
        os.close(fd)
        try:
            prs.save(temporary)
            # Verify and repair serialization before replacing output.  This also makes
            # --existing and --out safe when they name the same file: the baseline is
            # still untouched while protected bytes and hashes are compared.
            allowed_parts = None
            if source:
                protected = set(package_hashes(source, PROTECTED_RE))
                if local_edit:
                    allowed_parts = local_allowed_parts(source, target_part)
                    protected = set(raw_package_hashes(source)) - allowed_parts
                restore_package_parts(Path(temporary), source, protected)
            report["template_integrity"] = integrity_record(source, Path(temporary), local_edit, target_part, allowed_parts)
            os.replace(temporary, output)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        if report["template_integrity"]["status"] == "failed":
            report["errors"] = [issue("integrity_failed", "Protected template or non-target slide XML changed.",
                                      integrity=report["template_integrity"])]
            report["output_deck"] = file_record(output, "deck")
            return report, 1
        after_parts = slide_part_map(output)
        report["local_edit"] = local_edit
        report["only_slide"] = args.only_slide if local_edit else None
        report["only_shape"] = args.only_shape if local_edit else None
        report["non_target_slides_unchanged"] = (
            report["template_integrity"].get("non_target_changed") == [] if local_edit else None)
        report["non_target_parts_unchanged"] = (
            not report["template_integrity"].get("non_target_parts_changed")
            and not report["template_integrity"].get("non_target_parts_missing") if local_edit else None)
        report["slide_count"] = len(after_parts)
        report["output_deck"] = file_record(output, "deck")
        report["status"] = "ok" if not uncertainties else "ok_with_uncertainties"
        return report, 0
    except Exception as exc:
        report["errors"] = [issue("build_failed", "%s: %s" % (type(exc).__name__, exc))]
        return report, 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", default=str(WORK / "plan.json"))
    parser.add_argument("--task-spec", default=str(WORK / "task_spec.json"))
    parser.add_argument("--figure-report", default=str(WORK / "figure_report.json"))
    parser.add_argument("--out", default=str(OUTPUT / "deck.pptx"))
    parser.add_argument("--report", default=str(WORK / "build_report.json"))
    parser.add_argument("--existing", help="Existing PPTX for a true one-slide local edit.")
    parser.add_argument("--only-slide", type=int, help="One-based target slide; required with --existing.")
    parser.add_argument("--only-shape", help="Existing shape name; restricts the local edit to object_edit.text.")
    args = parser.parse_args()
    if bool(args.existing) != bool(args.only_slide):
        parser.error("--existing and --only-slide must be supplied together")
    if args.only_shape and not args.existing:
        parser.error("--only-shape requires --existing and --only-slide")
    try:
        report, code = build(args)
    except Exception as exc:
        report = {"status": "error", "created_at": utc_now(), "visual_rendering": "not_performed",
                  "errors": [issue("catastrophic", "%s: %s" % (type(exc).__name__, exc))]}
        code = 2
    write_json(args.report, report)
    print(json.dumps({"status": report.get("status"), "slide_count": report.get("slide_count"),
                      "out": str(Path(args.out).resolve()), "report": str(Path(args.report).resolve())},
                     ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
