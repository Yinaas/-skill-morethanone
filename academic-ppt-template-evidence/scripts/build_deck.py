#!/usr/bin/env python3
"""Build native editable objects on actual template layouts without altering scientific text."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import tempfile
import zipfile

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.enum.text import MSO_AUTO_SIZE
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

from common import clean_text, load_rules, read_json, record, setup_logging, sha256, update_manifest, write_json
from fit_text import measure
from figures import verify_source_crop


def protected_hashes(path: Path) -> dict[str, str]:
    with zipfile.ZipFile(path) as archive:
        return {name: hashlib.sha256(archive.read(name)).hexdigest() for name in archive.namelist()
                if name.startswith(("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/")) and not name.endswith("/")}


def remove_slide(prs: Presentation, slide_id) -> None:
    prs.part.drop_rel(slide_id.rId); prs.slides._sldIdLst.remove(slide_id)


def write_paragraphs(shape, paragraphs: list[dict], fallback_style: dict | None = None) -> None:
    frame = shape.text_frame; frame.clear(); frame.word_wrap = True; frame.auto_size = MSO_AUTO_SIZE.NONE
    for index, item in enumerate(paragraphs):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.text = item["text"]; paragraph.level = item.get("level", 0)
        if item.get("no_bullet"):
            properties = paragraph._p.get_or_add_pPr()
            for child in list(properties):
                if child.tag.split("}")[-1].startswith("bu"): properties.remove(child)
            bullet = OxmlElement("a:buNone")
            position = next((idx for idx, child in enumerate(properties) if child.tag.split("}")[-1] in {"tabLst", "defRPr", "extLst"}), len(properties))
            properties.insert(position, bullet)
        if fallback_style:
            for run in paragraph.runs:
                run.font.name = fallback_style["body_font"]; run.font.size = Pt(item.get("size", 18))
                run.font.color.rgb = RGBColor.from_string(fallback_style["text_color"])


def textbox(slide, left, top, width, height, name: str):
    shape = slide.shapes.add_textbox(left, top, width, height); shape.name = name
    return shape


def add_contained_picture(slide, image_path: str, left: int, top: int, width: int, height: int):
    from PIL import Image
    with Image.open(image_path) as image:
        aspect = image.width / image.height
    if aspect >= width / height:
        pic_width, pic_height = width, int(width / aspect)
    else:
        pic_height, pic_width = height, int(height * aspect)
    pic = slide.shapes.add_picture(image_path, left + (width - pic_width) // 2, top + (height - pic_height) // 2, pic_width, pic_height)
    locks = pic._element.find(".//{http://schemas.openxmlformats.org/presentationml/2006/main}cNvPicPr")
    if locks is not None:
        lock = OxmlElement("a:picLocks"); lock.set("noChangeAspect", "1"); locks.append(lock)
    return pic


def source_line(slide: dict, evidence: dict[str, dict], source_name: str) -> str:
    refs = []
    for eid in slide.get("claim_evidence_ids", []):
        item = evidence[eid]
        ref = f"{source_name} physical p.{item['physical_page']}"
        if item.get("printed_page") is not None: ref += f" / printed p.{item['printed_page']}"
        if item.get("figure_id"): ref += f", {item['figure_id']}"
        if item.get("panel_id"): ref += f" {item['panel_id']}"
        if ref not in refs: refs.append(ref)
    return "Sources: " + ("; ".join(refs) if refs else "structural slide; no scientific claim")


def notes_text(slide: dict) -> str:
    notes = slide["notes"]
    sections = [("Opening", notes["opening"]), ("Core point", notes["core_point"]),
                ("Figure explanation", notes["figure_explanation"]), ("Key data", notes["key_data"]),
                ("Conditions and limitations", notes["limitations"]), ("Transition", notes["transition"])]
    for index, qa in enumerate(notes.get("qa", []), 1):
        sections.append((f"Q&A ({qa['answer_status']})", f"{clean_text(qa['question'])}\n{clean_text(qa['answer'])}\nEvidence: {', '.join(qa['evidence_ids']) or 'insufficient material'}"))
    return "\n\n".join(f"{title}: {clean_text(text)}" for title, text in sections if clean_text(text))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", default="/app/work"); parser.add_argument("--output", default="/app/output")
    parser.add_argument("--mode", choices=["replace", "edit"], default="replace")
    args = parser.parse_args()
    work, output = Path(args.work), Path(args.output); output.mkdir(parents=True, exist_ok=True)
    logger = setup_logging(work, "build")
    manifest, plan = read_json(work / "manifest.json"), read_json(work / "page_plan.json")
    figure_rows = read_json(work / "figure_map.json", {"figures": []})["figures"]
    figures = {row.get("figure_id", row.get("id")): row for row in figure_rows}
    evidence = {row["evidence_id"]: row for row in plan["evidence"]}
    source_name = plan["sources"][0]["source_filename"]
    source_hash = plan["sources"][0]["source_sha256"]
    rules = load_rules()
    source_path = Path(((manifest.get("starting_deck") or {}).get("path") or manifest["template_path"]) if args.mode == "edit" else manifest["template_path"])
    prs = Presentation(str(source_path))
    original_ids = list(prs.slides._sldIdLst)
    original_slides = list(prs.slides)
    layouts = {}
    for master in prs.slide_masters:
        for layout in master.slide_layouts:
            row = next((item for item in manifest["template"]["layouts"] if item["part"] == str(layout.part.partname)), None)
            if row: layouts[row["layout_id"]] = layout
    records, errors = [], []
    slide_logs = []
    if args.mode == "edit":
        for slide in original_slides:
            if not any(shape.is_placeholder for shape in slide.shapes):
                errors.append("Existing slide has no editable placeholders; edit mode refused.")
            for shape in slide.shapes:
                if not shape.is_placeholder:
                    errors.append(f"Existing non-placeholder shape {shape.name} cannot be safely classified; remove or explicitly migrate it before edit mode.")
    for index, spec in enumerate(plan["slides"]):
        if args.mode == "edit" and index < len(original_slides):
            slide = original_slides[index]
        else:
            layout = layouts.get(spec["layout"]["layout_id"])
            if layout is None:
                errors.append(f"{spec['slide_id']}: requested real layout {spec['layout']['layout_id']} is unavailable")
                continue
            slide = prs.slides.add_slide(layout)
        title = slide.shapes.title
        body = next((shape for shape in slide.placeholders if shape.placeholder_format.type in {PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT, PP_PLACEHOLDER.SUBTITLE}), None)
        if title is None:
            title = textbox(slide, Inches(0.55), Inches(0.25), prs.slide_width - Inches(1.1), Inches(0.75), "Controlled title")
            records.append(record("build", "controlled-layout-addition", "title placeholder absent", spec["slide_id"], severity="WARN"))
        write_paragraphs(title, [{"text": spec["title"], "no_bullet": True}])
        title_measurement = measure(spec["title"], title.width, title.height, rules["text"]["default_title_pt"], "template-inherited", rules["text"]["line_spacing"], rules["text"]["box_padding_in"])
        if not title_measurement["fits"]:
            errors.append(f"{spec['slide_id']}: estimated title overflow; write a concise takeaway title rather than clipping it")
        paragraphs = []
        if spec["page_type"] not in {"title", "qa"} and spec.get("claim"):
            paragraphs.append({"text": spec["claim"], "no_bullet": True, "role": "claim"})
        bullet_aliases = {}
        for bullet in spec.get("bullets", []):
            if bullet["text"] == spec.get("claim"):
                bullet_aliases[bullet["bullet_id"]] = "claim"
            else:
                bullet_aliases[bullet["bullet_id"]] = len(paragraphs)
                paragraphs.append({"text": bullet["text"], "role": bullet["bullet_id"]})
        if body is None and paragraphs:
            body = textbox(slide, Inches(0.6), Inches(1.25), prs.slide_width - Inches(1.2), prs.slide_height - Inches(2.0), "Controlled body")
            records.append(record("build", "controlled-layout-addition", "body placeholder absent", spec["slide_id"], severity="WARN"))
        if body is not None:
            write_paragraphs(body, paragraphs)
        media, caption_shape = [], None
        if spec.get("figure_ids"):
            if body is not None and body.height < Inches(2):
                body = textbox(slide, Inches(0.55), Inches(1.25), int(prs.slide_width * 0.40), prs.slide_height - Inches(2.15), "Controlled figure body")
                write_paragraphs(body, paragraphs)
                records.append(record("build", "controlled-layout-addition", "picture-layout body placeholder is caption-sized", spec["slide_id"], after="independent left body column", severity="WARN"))
            if body is not None:
                original_height = body.height
                body.width = int(prs.slide_width * 0.40); body.height = original_height
            picture_placeholders = [shape for shape in slide.placeholders if shape.placeholder_format.type == PP_PLACEHOLDER.PICTURE]
            for figure_index, figure_id in enumerate(spec["figure_ids"]):
                figure = figures.get(figure_id)
                valid = bool(figure and figure.get("status") in {"available", "PASS"} and figure.get("deck_safe") is True and
                             figure.get("source_sha256") == source_hash and figure.get("file") and Path(figure["file"]).is_file() and
                             sha256(figure["file"]) == figure.get("sha256") and verify_source_crop(read_json(work / "paper.json"), figure))
                figure_count = len(spec["figure_ids"])
                left = int(prs.slide_width * (0.47 if figure_count == 1 else 0.47 + 0.25 * figure_index)); top = Inches(1.25)
                width, height = int(prs.slide_width * (0.46 if figure_count == 1 else 0.24)), prs.slide_height - Inches(2.3)
                if not valid:
                    errors.append(f"{spec['slide_id']}: figure {figure_id} is missing, unsafe, or has wrong source/image hash")
                    caption_shape = textbox(slide, left, top, width, height, f"Missing {figure_id}")
                    write_paragraphs(caption_shape, [{"text": f"Figure unavailable: {figure_id}. See evidence map; no substitute image inserted."}], {"body_font": "Arial", "text_color": "AA0000"})
                    continue
                try:
                    if figure_index < len(picture_placeholders):
                        picture = picture_placeholders[figure_index].insert_picture(figure["file"])
                    else:
                        picture = add_contained_picture(slide, figure["file"], left, top, width, height)
                    placed_dpi = figure["width_px"] / (picture.width / 914400) if picture.width else 0
                    if 0 < placed_dpi < rules["figures"]["minimum_dpi"]:
                        factor = placed_dpi / rules["figures"]["minimum_dpi"]
                        center_x, center_y = picture.left + picture.width / 2, picture.top + picture.height / 2
                        picture.width, picture.height = int(picture.width * factor), int(picture.height * factor)
                        picture.left, picture.top = int(center_x - picture.width / 2), int(center_y - picture.height / 2)
                        placed_dpi = figure["width_px"] / (picture.width / 914400) if picture.width else 0
                        records.append(record("build", "picture-dpi-downsize", "placed source figure exceeded the minimum-DPI size", figure_id, after=round(placed_dpi, 2), severity="WARN"))
                    placed_aspect = picture.width / picture.height if picture.height else 0
                    media.append({"figure_id": figure_id, "shape_id": picture.shape_id, "media_sha256": figure["sha256"], "source_sha256": source_hash,
                                  "effective_dpi": round(placed_dpi, 2), "aspect_ratio": placed_aspect,
                                  "aspect_ratio_delta": abs(placed_aspect - figure["aspect_ratio"])})
                except Exception as exc:
                    errors.append(f"{spec['slide_id']}: figure insertion failed: {exc}")
            caption = next((evidence[eid]["caption"] for eid in spec.get("claim_evidence_ids", []) if evidence[eid].get("caption")), "")
            if caption:
                caption_shape = textbox(slide, int(prs.slide_width * 0.47), prs.slide_height - Inches(0.95), int(prs.slide_width * 0.48), Inches(0.4), "Figure caption")
                write_paragraphs(caption_shape, [{"text": caption, "no_bullet": True, "size": 10}], {"body_font": "Arial", "text_color": "555555"})
        if body is not None and paragraphs:
            measurement = measure("\n".join(p["text"] for p in paragraphs), body.width, body.height,
                                  rules["text"]["default_body_pt"], "template-inherited", rules["text"]["line_spacing"], rules["text"]["box_padding_in"])
            if not measurement["fits"]:
                errors.append(f"{spec['slide_id']}: estimated body overflow (width={body.width}, height={body.height}, {measurement}); replan/split instead of dropping or shrinking scientific content")
        footer = None
        if spec["page_type"] not in {"title", "qa"}:
            footer = textbox(slide, Inches(0.55), prs.slide_height - Inches(0.52), prs.slide_width - Inches(1.1), Inches(0.28), "Evidence source")
            write_paragraphs(footer, [{"text": source_line(spec, evidence, source_name), "no_bullet": True, "size": 10}], {"body_font": "Arial", "text_color": "555555"})
        number_shape = next((shape for shape in slide.placeholders if shape.placeholder_format.type == PP_PLACEHOLDER.SLIDE_NUMBER), None)
        if number_shape is None:
            number_shape = textbox(slide, prs.slide_width - Inches(0.52), prs.slide_height - Inches(0.48), Inches(0.3), Inches(0.22), "Slide number")
            records.append(record("build", "controlled-layout-addition", "slide-number placeholder absent", spec["slide_id"], after="template-position footer fallback", severity="WARN"))
        write_paragraphs(number_shape, [{"text": str(index + 1), "no_bullet": True, "size": 10}], {"body_font": "Arial", "text_color": "555555"})
        used_ids = {title.shape_id, number_shape.shape_id} | ({body.shape_id} if body is not None else set()) | {row["shape_id"] for row in media}
        for placeholder in slide.placeholders:
            if placeholder.shape_id not in used_ids and placeholder.placeholder_format.type not in {PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.DATE, PP_PLACEHOLDER.SLIDE_NUMBER}:
                if getattr(placeholder, "has_text_frame", False) and placeholder.text: placeholder.text_frame.clear()
        notes = notes_text(spec)
        slide.notes_slide.notes_text_frame.text = notes
        slide_logs.append({"slide_id": spec["slide_id"], "claim_id": spec["claim_id"], "layout_id": spec["layout"]["layout_id"],
                           "layout_part": str(slide.slide_layout.part.partname), "shape_map": {"title": title.shape_id, "body": body.shape_id if body is not None else None, "footer": footer.shape_id if footer is not None else None, "caption": caption_shape.shape_id if caption_shape is not None else None, "slide_number": number_shape.shape_id, "pictures": [row["shape_id"] for row in media], "bullet_paragraphs": bullet_aliases},
                           "expected": {"title": spec["title"], "body_paragraphs": [p["text"] for p in paragraphs], "notes": notes,
                                        "caption": caption_shape.text if caption_shape is not None else "", "footer": footer.text if footer is not None else "", "slide_number": str(index + 1)},
                           "media": media, "spec": spec})
    if args.mode == "replace":
        for slide_id in original_ids: remove_slide(prs, slide_id)
    elif len(original_ids) > len(plan["slides"]):
        for slide_id in original_ids[len(plan["slides"]):]: remove_slide(prs, slide_id)
    if len(prs.slides) != len(plan["slides"]):
        errors.append(f"Built {len(prs.slides)} slides; expected {len(plan['slides'])}")
    deck = output / "deck.pptx"
    fd, temporary = tempfile.mkstemp(prefix="deck-", suffix=".pptx", dir=str(output)); os.close(fd)
    try:
        prs.save(temporary)
        with zipfile.ZipFile(temporary) as archive:
            corrupt = archive.testzip()
        if corrupt: errors.append(f"Corrupt PPTX member: {corrupt}")
        before = protected_hashes(source_path); after = protected_hashes(Path(temporary))
        changed = [name for name in before if after.get(name) != before[name]]
        added = sorted(set(after) - set(before))
        if changed: errors.append(f"Protected template parts changed: {changed}")
        if any(not name.startswith("ppt/theme/theme") for name in added): errors.append(f"Unexpected protected additions: {added}")
        if not errors:
            os.replace(temporary, deck)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)
    status = "failed" if errors else "success_with_warnings" if records else "success"
    build_log = {"case_id": plan["case_id"], "deck": str(deck), "deck_sha256": sha256(deck) if deck.is_file() else None,
                 "page_plan_sha256": sha256(work / "page_plan.json"), "mainline_sha256": sha256(work / "mainline.json"),
                 "slides": len(slide_logs), "status": status, "errors": errors, "slide_specs": slide_logs,
                 "change_records": records, "overflow_repairs": 0, "mode": args.mode}
    write_json(work / "build_log.json", build_log); write_json(output / "build_log.json", build_log)
    update_manifest(work / "manifest.json", "build", {"deck_sha256": build_log["deck_sha256"], "build_status": status, "errors": errors}, records)
    logger.info("build status=%s slides=%d errors=%d", status, len(slide_logs), len(errors))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
