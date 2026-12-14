#!/usr/bin/env python3
"""S3: instantiate real template layouts, fit text, place figures and write speaker notes."""
from __future__ import annotations

import argparse
import copy
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

from common import load_rules, read_json, record, sentence_clip, setup_logging, update_manifest, write_json
from fit_text import fit


def remove_slides(prs: Presentation) -> None:
    # Keep masters/layouts/themes; remove only template demonstration slides.
    for slide_id in list(prs.slides._sldIdLst):
        rel_id = slide_id.rId
        prs.part.drop_rel(rel_id)
        prs.slides._sldIdLst.remove(slide_id)


def theme_style(manifest: dict) -> dict:
    themes = manifest["template"].get("themes", [])
    theme = themes[0] if themes else {}
    major = theme.get("major_fonts", {}).get("latin") or "Arial"
    minor = theme.get("minor_fonts", {}).get("latin") or major
    color = theme.get("colors", {}).get("dk1", {}).get("value", "111111")
    accent = theme.get("colors", {}).get("accent1", {}).get("value", "26547C")
    import re
    if not re.fullmatch(r"[0-9A-Fa-f]{6}", str(color)): color = "111111"
    if not re.fullmatch(r"[0-9A-Fa-f]{6}", str(accent)): accent = "26547C"
    return {"title_font": major, "body_font": minor, "text_color": color, "accent": accent}


def set_run(run, size: float, family: str, color: str, bold: bool = False) -> None:
    run.font.size = Pt(size)
    run.font.name = family
    run.font.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)


def clear_and_write(shape, paragraphs: list[dict], font_size: float, family: str, color: str) -> None:
    tf = shape.text_frame
    tf.clear()
    tf.word_wrap = True
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.margin_left = tf.margin_right = Inches(0.06)
    tf.margin_top = tf.margin_bottom = Inches(0.04)
    tf.vertical_anchor = MSO_ANCHOR.TOP
    for i, item in enumerate(paragraphs):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = ""
        p.level = item.get("level", 0)
        p.space_after = Pt(6)
        p.line_spacing = 1.15
        run = p.add_run(); run.text = item["text"]
        set_run(run, item.get("size", font_size), family, item.get("color", color), item.get("bold", False))
        if item.get("no_bullet"):
            p_pr = p._p.get_or_add_pPr()
            p_pr.append(OxmlElement("a:buNone"))


def fit_paragraphs(paragraphs: list[dict], width: int, height: int, start: float,
                   family: str, target: str, rules: dict) -> tuple[list[dict], float, dict, list[dict]]:
    """Fit exactly the retained paragraphs; never leave unmeasured trailing text."""
    working = [dict(p) for p in paragraphs]
    records = []
    for item in working:
        cap = rules["text"]["max_claim_chars"] if item.get("bold") else rules["text"]["max_bullet_chars"]
        shortened = sentence_clip(item["text"], cap)
        if shortened != item["text"]:
            records.append(record("S3", "condense-paragraph", "paragraph capacity budget", target,
                                  before=len(item["text"]), after=len(shortened)))
            item["text"] = shortened
    while working:
        combined = "\n".join(p["text"] for p in working)
        _, pt, measurement, fit_records = fit(combined, width, height, start, rules["text"]["body_min_pt"],
                                               family, target, condense=False)
        records.extend(fit_records)
        if measurement["fits"]:
            return working, pt, measurement, records
        if len(working) > 1:
            removed = working.pop()
            records.append(record("S3", "drop-lower-priority-bullet", "fixed page count and font floor; preserve claim and leading evidence",
                                  target, after=removed["text"], severity="INFO"))
        else:
            shortened = sentence_clip(working[0]["text"], max(50, int(len(working[0]["text"]) * 0.65)))
            if shortened == working[0]["text"]:
                return working, pt, measurement, records
            records.append(record("S3", "clause-ellipsis", "last retained paragraph exceeds font-floor capacity",
                                  target, before=len(working[0]["text"]), after=len(shortened), severity="WARN"))
            working[0]["text"] = shortened
    return working, start, {"fits": True, "lines": 0}, records


def body_placeholder(slide):
    for shape in slide.placeholders:
        if shape.placeholder_format.type in (PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT,
                                               PP_PLACEHOLDER.SUBTITLE):
            return shape
    for shape in slide.placeholders:
        if shape.placeholder_format.idx != 0: return shape
    return None


def title_placeholder(slide):
    return slide.shapes.title


def textbox(slide, left, top, width, height, name="Fallback text"):
    shape = slide.shapes.add_textbox(left, top, width, height)
    shape.name = name
    return shape


def lock_aspect(picture) -> None:
    c_nv_pic_pr = picture._element.find(".//{http://schemas.openxmlformats.org/presentationml/2006/main}cNvPicPr")
    if c_nv_pic_pr is None: return
    locks = c_nv_pic_pr.find("{http://schemas.openxmlformats.org/drawingml/2006/main}picLocks")
    if locks is None:
        locks = OxmlElement("a:picLocks"); c_nv_pic_pr.append(locks)
    locks.set("noChangeAspect", "1")


def add_contained_picture(slide, image_path: str, left: int, top: int, width: int, height: int):
    from PIL import Image
    with Image.open(image_path) as im:
        aspect = im.width / im.height
    box_aspect = width / height
    if aspect >= box_aspect:
        pic_w = width; pic_h = int(width / aspect)
    else:
        pic_h = height; pic_w = int(height * aspect)
    pic_l = left + (width - pic_w) // 2; pic_t = top + (height - pic_h) // 2
    pic = slide.shapes.add_picture(image_path, pic_l, pic_t, width=pic_w, height=pic_h)
    lock_aspect(pic)
    return pic


def source_line(slide: dict, source_name: str) -> str:
    refs = []
    for item in slide.get("evidence", []):
        ref = f"{item.get('source', source_name)} p.{item['page']}"
        label = item.get("figure") or item.get("table")
        if label: ref += f", {label}"
        if ref not in refs: refs.append(ref)
    return "Sources: " + ("; ".join(refs) if refs else "structural slide; no external scientific claim")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    args = ap.parse_args()
    work, output = Path(args.work), Path(args.output)
    output.mkdir(parents=True, exist_ok=True); logger = setup_logging(work, "S3-build")
    manifest = read_json(work / "manifest.json")
    slides = read_json(work / "outline.json")["slides"]
    figure_map = {f["id"]: f for f in read_json(work / "figure_map.json", {"figures": []})["figures"]}
    rules = load_rules(); style = theme_style(manifest)
    prs = Presentation(manifest["template_path"])
    remove_slides(prs)
    figure_files = {f["id"]: f["file"] for f in figure_map.values()}
    records = [r for r in manifest.get("change_records", []) if r.get("stage") != "S3" or
               (r.get("action") == "figure-extraction" and figure_files.get(r.get("target")) == r.get("after", {}).get("file"))]
    manifest["change_records"] = []
    write_json(work / "manifest.json", manifest)
    fit_count = 0
    source_name = Path(read_json(work / "paper.json")["path"]).name
    for spec in slides:
        slide = prs.slides.add_slide(prs.slide_layouts[spec["layout_index"]])
        title = title_placeholder(slide)
        if title is None:
            title = textbox(slide, Inches(0.55), Inches(0.28), prs.slide_width - Inches(1.1), Inches(0.65), "Fallback title")
            records.append(record("S3", "placeholder-substitution", "title placeholder missing", f"slide {spec['slide']}",
                                  after="textbox with theme title font/color", severity="WARN"))
        title_text, title_pt, title_measure, title_records = fit(spec["title"], title.width, title.height,
                rules["text"]["default_title_pt"], rules["text"]["title_min_pt"], style["title_font"],
                f"slide {spec['slide']} title")
        records.extend(title_records)
        clear_and_write(title, [{"text": title_text, "bold": True}], title_pt, style["title_font"], style["accent"])
        body = body_placeholder(slide)
        is_cover = spec["page_type"] == "cover"
        if is_cover:
            body_text = spec.get("subtitle", "")
            paragraphs = [{"text": body_text, "no_bullet": True}]
        else:
            paragraphs = [{"text": spec["claim"], "bold": True, "color": style["accent"], "no_bullet": True}]
            paragraphs += [{"text": b["text"], "level": 0} for b in spec.get("bullets", []) if b["text"] != spec["claim"]]
            body_text = "\n".join(p["text"] for p in paragraphs)
        figure = figure_map.get(spec.get("figure_ids", [None])[0]) if spec.get("figure_ids") else None
        if figure:
            if body is None:
                body = textbox(slide, Inches(0.55), Inches(1.25), int(prs.slide_width * 0.39), Inches(3.8), "Fallback body")
                records.append(record("S3", "placeholder-substitution", "body placeholder missing", f"slide {spec['slide']}",
                                      after="left text column", severity="WARN"))
            body.left, body.top = Inches(0.55), Inches(1.25)
            body.width, body.height = int(prs.slide_width * 0.40), prs.slide_height - Inches(2.15)
            pic_left, pic_top = int(prs.slide_width * 0.49), Inches(1.18)
            pic_width, pic_height = int(prs.slide_width * 0.46), prs.slide_height - Inches(2.15)
            try:
                add_contained_picture(slide, figure["file"], pic_left, pic_top, pic_width, pic_height)
            except Exception as exc:
                placeholder = textbox(slide, pic_left, pic_top, pic_width, pic_height, "Missing figure placeholder")
                clear_and_write(placeholder, [{"text": f"Figure unavailable: {figure['label']}\n{exc}", "size": 14}], 14,
                                style["body_font"], style["text_color"])
                records.append(record("S3", "figure-placeholder", "image insertion failed", figure["id"], after=str(exc), severity="WARN"))
        elif body is None and body_text:
            body = textbox(slide, Inches(0.6), Inches(1.25), prs.slide_width - Inches(1.2), prs.slide_height - Inches(2.05), "Fallback body")
            records.append(record("S3", "placeholder-substitution", "body placeholder missing", f"slide {spec['slide']}",
                                  after="textbox with theme body font/color", severity="WARN"))
        if body is not None and body_text:
            start = 20 if not is_cover else 22
            paragraphs, body_pt, measurement, body_records = fit_paragraphs(
                    paragraphs, body.width, body.height, start, style["body_font"],
                    f"slide {spec['slide']} body", rules)
            records.extend(body_records)
            if not is_cover and paragraphs:
                original_bullets = spec.get("bullets", [])
                spec["claim"] = paragraphs[0]["text"]
                retained = []
                for paragraph in paragraphs[1:]:
                    match = next((b for b in original_bullets if b["text"] == paragraph["text"] or
                                  paragraph["text"].replace(" …", "") in b["text"]), None)
                    if match: retained.append({"text": paragraph["text"], "evidence": match.get("evidence", [])})
                spec["bullets"] = retained
            clear_and_write(body, paragraphs, body_pt, style["body_font"], style["text_color"])
            if body_records: fit_count += 1
            if not measurement["fits"]:
                spec["build_status"] = "WARN"
        if not is_cover and spec["page_type"] != "qa":
            footer = textbox(slide, Inches(0.55), prs.slide_height - Inches(0.55), prs.slide_width - Inches(1.1), Inches(0.28), "Evidence source")
            clear_and_write(footer, [{"text": source_line(spec, source_name)}], 10, style["body_font"], "666666")
        number = textbox(slide, prs.slide_width - Inches(0.52), prs.slide_height - Inches(0.48), Inches(0.3), Inches(0.22), "Slide number")
        clear_and_write(number, [{"text": str(spec["slide"])}], 10, style["body_font"], "666666")
        for shape in number.text_frame.paragraphs: shape.alignment = PP_ALIGN.RIGHT
        slide.notes_slide.notes_text_frame.text = spec.get("notes", "")
        spec["layout_part"] = str(slide.slide_layout.part.partname)
        spec["build_status"] = spec.get("build_status", "PASS")
    prs.core_properties.title = slides[0]["title"] if slides else "Academic presentation"
    prs.core_properties.subject = "Template-inherited, evidence-grounded academic presentation"
    prs.core_properties.comments = "Generated from actual source files; see evidence_map.json and render_report.json."
    deck = output / "deck.pptx"
    prs.save(deck)
    build_log = {"deck": str(deck), "slides": len(prs.slides), "overflow_repairs": fit_count,
                 "change_records": records, "slide_specs": slides}
    write_json(work / "build_log.json", build_log)
    write_json(output / "build_log.json", build_log)
    update_manifest(work / "manifest.json", "build", {"deck": str(deck), "gate3": "PENDING"}, records)
    logger.info("deck=%s slides=%d overflow_repairs=%d changes=%d", deck, len(prs.slides), fit_count, len(records))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
