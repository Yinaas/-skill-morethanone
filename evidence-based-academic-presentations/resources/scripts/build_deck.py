#!/usr/bin/env python3
"""Build an editable deck from page_plan.json without changing template masters.

Requires python-pptx for PPTX/POTX input/output. If unavailable, writes editable
HTML and Markdown with the same claims/evidence and returns an explicit partial
build report. Existing scientific content is never invented or regenerated.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()


def theme_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with zipfile.ZipFile(path) as archive:
        for name in sorted(item for item in archive.namelist() if item.startswith("ppt/theme/") and item.endswith(".xml")):
            hasher.update(name.encode("utf-8"))
            hasher.update(archive.read(name))
    return hasher.hexdigest()


def evidence_footer(page: dict[str, Any], evidence_index: dict[str, Any]) -> str:
    locators = []
    for evidence_id in page.get("evidence_ids", []):
        item = evidence_index.get(evidence_id)
        if not item:
            locators.append(f"{evidence_id}: UNRESOLVED")
            continue
        locator = item.get("locator", {})
        text = f"{item.get('source_id')} p.{locator.get('page', '?')}"
        if locator.get("figure"):
            text += f", Fig. {locator['figure']}"
        if locator.get("table"):
            text += f", Table {locator['table']}"
        if locator.get("section"):
            text += f", {locator['section']}"
        locators.append(text)
    return "Evidence: " + "; ".join(locators) + f" | strength: {page.get('claim_strength', 'unknown')}"


def fallback_files(plan: dict[str, Any], evidence_index: dict[str, Any], output: Path) -> dict[str, str]:
    markdown_path = output.with_suffix(".md")
    html_path = output.with_suffix(".html")
    lines = [f"# {plan.get('objective', {}).get('statement', 'Academic presentation')}", "", "<!-- SYNTHETIC/ACTUAL STATUS IS DETERMINED BY INPUT; this is a page-level editable outline. -->", ""]
    html_parts = ["<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><title>Presentation outline</title><style>body{font-family:sans-serif;margin:2em}section.slide{page-break-after:always;border:1px solid #999;padding:2em;margin:1em auto;max-width:1100px;min-height:600px}section.slide[contenteditable]{background:#fff}.notes{border-top:1px dashed #777;margin-top:2em;color:#333}.evidence{font-size:.85em;color:#444}img{max-width:100%;max-height:420px;object-fit:contain}.missing{padding:2em;background:#eee}@page{size:13.333in 7.5in;margin:0}@media print{body{margin:0}section.slide{margin:0;border:0;width:12.333in;height:6.5in;min-height:0;overflow:hidden}.notes{display:none}}</style></head><body>"]
    for page in sorted(plan.get("pages", []), key=lambda x: x["slide_number"]):
        footer = evidence_footer(page, evidence_index)
        lines += [f"## {page['slide_number']}. {page['title']}", "", f"**Claim ({page['claim_strength']}):** {page['claim']}", ""]
        lines += [f"- {bullet}" for bullet in page.get("bullets", [])]
        for visual in page.get("visuals", []):
            if visual.get("status") == "available" and visual.get("path") and Path(visual["path"]).is_file():
                lines += [f"![{visual.get('alt_text', visual.get('caption', 'source visual'))}]({visual['path']})"]
            else:
                lines += [f"> Source visual {visual.get('status', 'missing')}: {visual.get('source_locator', '')}; {visual.get('caption', '')}"]
        lines += ["", footer, "", f"**Speaker notes ({page.get('timing_seconds', 0)} s):** {page.get('speaker_notes', '')}", ""]
        html_parts.append(f"<section class='slide' id='{html.escape(page['page_id'])}' contenteditable='true'><h2>{html.escape(page['title'])}</h2><p><strong>{html.escape(page['claim'])}</strong> [{html.escape(page['claim_strength'])}]</p><ul>")
        html_parts += [f"<li>{html.escape(str(bullet))}</li>" for bullet in page.get("bullets", [])]
        html_parts.append("</ul>")
        for visual in page.get("visuals", []):
            if visual.get("status") == "available" and visual.get("path") and Path(visual["path"]).is_file():
                source = html.escape(Path(visual["path"]).resolve().as_uri(), quote=True)
                html_parts.append(f"<figure><img src='{source}' alt='{html.escape(visual.get('alt_text', visual.get('caption', '')), quote=True)}'><figcaption>{html.escape(visual.get('caption', ''))}</figcaption></figure>")
            else:
                html_parts.append(f"<div class='missing'>Source visual {html.escape(visual.get('status', 'missing'))}: {html.escape(visual.get('source_locator', ''))}; {html.escape(visual.get('caption', ''))}</div>")
        html_parts.append(f"<p class='evidence'>{html.escape(footer)}</p><div class='notes'><strong>Speaker notes; {page.get('timing_seconds', 0)} s</strong><p>{html.escape(page.get('speaker_notes', ''))}</p></div></section>")
    html_parts.append("</body></html>")
    markdown_path.write_text("\n".join(lines), encoding="utf-8")
    html_path.write_text("\n".join(html_parts), encoding="utf-8")
    return {"markdown": str(markdown_path.resolve()), "html": str(html_path.resolve())}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--template", type=Path, default=None)
    parser.add_argument("--start-deck", type=Path, default=None)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--default-font", default=None)
    parser.add_argument("--keep-unplanned", action="store_true", help="Keep unplanned starting-deck slides after planned slides.")
    args = parser.parse_args()
    plan = read_json(args.plan)
    evidence = read_json(args.evidence)
    evidence_index = {item["evidence_id"]: item for page in evidence.get("pages", []) for item in page.get("evidence", [])}
    pages = sorted(plan.get("pages", []), key=lambda x: x["slide_number"])
    if [p["slide_number"] for p in pages] != list(range(1, len(pages) + 1)):
        raise ValueError("slide_number values must be contiguous and start at 1")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fallbacks = fallback_files(plan, evidence_index, args.output)
    report: dict[str, Any] = {
        "status": "partial",
        "case_id": plan.get("case_id"),
        "plan_sha256": sha256(args.plan),
        "evidence_map_sha256": sha256(args.evidence),
        "editable_pptx": None,
        "fallbacks": fallbacks,
        "template": None,
        "start_deck": None,
        "slides": [],
        "warnings": [],
        "changes": []
    }
    try:
        from pptx import Presentation  # type: ignore
        from pptx.enum.shapes import PP_PLACEHOLDER  # type: ignore
        from pptx.enum.text import MSO_AUTO_SIZE  # type: ignore
        from pptx.parts.image import Image as PptxImage  # type: ignore
        from pptx.util import Inches, Pt  # type: ignore
    except ImportError as exc:
        report["warnings"].append({"code": "python_pptx_unavailable", "message": str(exc), "mitigation": "Editable HTML and Markdown were written; no PPTX or master preservation is claimed."})
        write_json(args.report, report)
        print(json.dumps({"status": "partial", "fallbacks": fallbacks}, ensure_ascii=False))
        return 0

    template = args.template or (Path(plan.get("template", {})["path"]) if plan.get("template", {}).get("path") else None)
    start_deck = args.start_deck or (Path(plan.get("template", {})["start_deck_path"]) if plan.get("template", {}).get("start_deck_path") else None)
    source_path = start_deck or template
    if source_path:
        if not source_path.is_file():
            raise FileNotFoundError(f"Template/start deck not found: {source_path}")
        if source_path.suffix.lower() not in {".pptx", ".potx", ".pptm"}:
            report["warnings"].append({"code": "unsupported_template", "message": f"python-pptx cannot open {source_path.suffix}; HTML/Markdown retained.", "path": str(source_path)})
            write_json(args.report, report)
            return 0
        presentation = Presentation(str(source_path))
        if template and start_deck and template.resolve() != start_deck.resolve():
            template_presentation = Presentation(str(template))
            compatible = (
                presentation.slide_width == template_presentation.slide_width
                and presentation.slide_height == template_presentation.slide_height
                and theme_sha256(start_deck) == theme_sha256(template)
                and len(presentation.slide_masters) == len(template_presentation.slide_masters)
            )
            report["template_start_compatibility"] = {"compatible": compatible, "criteria": ["slide_size", "theme_xml_sha256", "master_count"]}
            if not compatible:
                report["status"] = "failed"
                report["errors"] = [{"code": "incompatible_template_and_start_deck", "message": "Refusing to silently ignore the supplied template. Use a verified OOXML/UNO slide-import path or resolve the conflict; HTML/Markdown are retained."}]
                write_json(args.report, report)
                return 1
            report["changes"].append({"action": "verified_template_start_compatibility", "reason": "The starting deck has the same slide size, theme XML and master count as the supplied template; template master is therefore not silently discarded."})
        report["template" if template else "start_deck"] = {"path": str(source_path.resolve()), "sha256": sha256(source_path)}
        if start_deck:
            report["start_deck"] = {"path": str(start_deck.resolve()), "sha256": sha256(start_deck)}
        if template:
            report["template"] = {"path": str(template.resolve()), "sha256": sha256(template)}
    else:
        presentation = Presentation()
        report["warnings"].append({"code": "no_template", "message": "No real template was supplied; default python-pptx master used and must be disclosed."})

    def remove_slide_at(index: int) -> None:
        slide_id = presentation.slides._sldIdLst[index]
        relationship_id = slide_id.rId
        presentation.part.drop_rel(relationship_id)
        del presentation.slides._sldIdLst[index]

    if template and not start_deck:
        for index in range(len(presentation.slides) - 1, -1, -1):
            remove_slide_at(index)
        report["changes"].append({"action": "remove_template_example_slides", "reason": "Retain master/layout/theme while excluding template sample content from this case."})

    def layout_for(page: dict[str, Any]) -> Any:
        requested = page.get("layout_name")
        layouts = list(presentation.slide_layouts)
        if requested:
            for layout in layouts:
                if layout.name == requested:
                    return layout
            report["warnings"].append({"code": "layout_not_found", "page_id": page["page_id"], "requested": requested})
        for layout in layouts:
            if layout.name == "Title and Content":
                return layout
        return layouts[min(1, len(layouts) - 1)]

    def set_font(text_frame: Any, size: int, bold: bool | None = None) -> None:
        for paragraph in text_frame.paragraphs:
            for run in paragraph.runs:
                if args.default_font:
                    run.font.name = args.default_font
                run.font.size = Pt(size)
                if bold is not None:
                    run.font.bold = bold

    def shape_by_name(slide: Any, name: str | None) -> Any:
        if name:
            for shape in slide.shapes:
                if shape.name == name:
                    return shape
        return None

    def title_shape(slide: Any, page: dict[str, Any]) -> Any:
        shape = shape_by_name(slide, page.get("slot_map", {}).get("title"))
        if shape is not None:
            return shape
        if slide.shapes.title is not None:
            return slide.shapes.title
        for shape in slide.placeholders:
            if shape.placeholder_format.type in {PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE}:
                return shape
        return slide.shapes.add_textbox(Inches(0.5), Inches(0.25), presentation.slide_width - Inches(1), Inches(0.7))

    def body_shapes(slide: Any) -> list[Any]:
        ignored = {PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE, PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.SLIDE_NUMBER, PP_PLACEHOLDER.DATE}
        shapes = [shape for shape in slide.placeholders if shape.placeholder_format.type not in ignored and getattr(shape, "has_text_frame", False)]
        return sorted(shapes, key=lambda shape: int(shape.width) * int(shape.height), reverse=True)

    def add_text(slide: Any, text: str, left: int, top: int, width: int, height: int, size: int = 14) -> Any:
        shape = slide.shapes.add_textbox(left, top, width, height)
        shape.text_frame.text = text
        shape.text_frame.word_wrap = True
        set_font(shape.text_frame, size)
        return shape

    def contain_picture(slide: Any, visual: dict[str, Any], left: int, top: int, width: int, height: int) -> Any:
        path = Path(visual["path"])
        px_width, px_height = PptxImage.from_file(str(path)).size
        if px_width <= 0 or px_height <= 0:
            raise ValueError(f"Invalid image dimensions: {path}")
        ratio = min(width / px_width, height / px_height)
        picture_width = int(px_width * ratio)
        picture_height = int(px_height * ratio)
        picture = slide.shapes.add_picture(str(path), int(left + (width - picture_width) / 2), int(top + (height - picture_height) / 2), width=picture_width, height=picture_height)
        picture._element.nvPicPr.cNvPr.set("descr", visual.get("alt_text") or visual.get("caption") or visual.get("source_locator", "source visual"))
        return picture

    ordered_slides = []
    used_existing: set[int] = set()
    existing = list(presentation.slides)
    for position, page in enumerate(pages):
        selected_index = int(page.get("source_slide_index", position + 1)) - 1
        if start_deck and page.get("source_slide_index") is not None and not (0 <= selected_index < len(existing) and selected_index not in used_existing):
            raise ValueError(f"Invalid or duplicate source_slide_index for {page['page_id']}: {selected_index + 1}")
        if start_deck and 0 <= selected_index < len(existing) and selected_index not in used_existing:
            slide = existing[selected_index]
            used_existing.add(selected_index)
            action = "reused_starting_slide"
        else:
            slide = presentation.slides.add_slide(layout_for(page))
            action = "added_from_template_layout"
        ordered_slides.append(slide)
        cleanup_count = 0
        if action == "reused_starting_slide":
            # The approved plan fully defines each reused page. Clear stale scientific
            # content while preserving master/layout elements and explicitly named shapes.
            keep_names = set(page.get("keep_shape_names", []))
            for old_shape in list(slide.shapes):
                if old_shape.name in keep_names:
                    continue
                if getattr(old_shape, "has_text_frame", False):
                    old_shape.text_frame.clear()
                    cleanup_count += 1
                if old_shape.shape_type in {6, 7, 10, 13, 16} or getattr(old_shape, "has_chart", False) or getattr(old_shape, "has_table", False):
                    old_shape._element.getparent().remove(old_shape._element)
                    cleanup_count += 1
        slide_report: dict[str, Any] = {"page_id": page["page_id"], "slide_number": page["slide_number"], "action": action, "layout": slide.slide_layout.name, "visuals": [], "notes_status": "pending", "starting_shapes_cleared": cleanup_count}
        title = title_shape(slide, page)
        title.text_frame.text = page["title"]
        title.text_frame.word_wrap = True
        title.text_frame.auto_size = MSO_AUTO_SIZE.NONE
        set_font(title.text_frame, 24 if len(page["title"]) > 75 else 28, True)
        bodies = body_shapes(slide)
        requested_body = shape_by_name(slide, page.get("slot_map", {}).get("body"))
        if requested_body is not None:
            bodies = [requested_body] + [shape for shape in bodies if shape != requested_body]
        body = bodies[0] if bodies else None
        if body is None:
            body = slide.shapes.add_textbox(Inches(0.6), Inches(1.3), presentation.slide_width - Inches(1.2), Inches(4.8))
        # Remove stale text from unused editable placeholders; fixed master elements remain untouched.
        for stale in bodies[1:]:
            if stale != body and stale.text_frame.text.strip():
                stale.text_frame.clear()
                slide_report["stale_placeholder_cleared"] = True
        bullets = list(page.get("bullets", []))
        if not bullets and page.get("claim") != page.get("title"):
            bullets = [page["claim"]]
        body.text_frame.clear()
        for index, bullet in enumerate(bullets):
            paragraph = body.text_frame.paragraphs[0] if index == 0 else body.text_frame.add_paragraph()
            paragraph.text = str(bullet)
            paragraph.level = 0
        body.text_frame.word_wrap = True
        body.text_frame.auto_size = MSO_AUTO_SIZE.NONE
        set_font(body.text_frame, int(page.get("body_font_size", 18)))
        if len("\n".join(bullets)) > int(page.get("max_body_characters", 1200)):
            slide_report["overflow_risk"] = "Body exceeds configured character budget; compress or move content before final export."
            report["warnings"].append({"code": "overflow_risk", "page_id": page["page_id"]})

        visuals = page.get("visuals", [])
        if visuals:
            visual_body = shape_by_name(slide, page.get("slot_map", {}).get("visual")) or (bodies[1] if len(bodies) > 1 else body)
            left, top, width, height = int(visual_body.left), int(visual_body.top), int(visual_body.width), int(visual_body.height)
            if visual_body == body:
                text_height = int(height * 0.34) if bullets else 0
                # Explicitly materialize all geometry: setting only height on an inherited
                # placeholder can produce width=0 in python-pptx 1.0.x.
                body.left = left
                body.top = top
                body.width = width
                body.height = max(text_height, Inches(0.4)) if bullets else Inches(0.4)
                visual_top = top + text_height
                visual_height = height - text_height
            else:
                visual_top, visual_height = top, height
            caption_height = Inches(0.32)
            columns = 2 if len(visuals) > 1 else 1
            rows = (len(visuals) + columns - 1) // columns
            cell_width = int(width / columns)
            cell_height = int(visual_height / rows)
            for index, visual in enumerate(visuals):
                cell_left = left + (index % columns) * cell_width
                cell_top = visual_top + (index // columns) * cell_height
                image_height = max(1, cell_height - caption_height)
                status = visual.get("status", "missing")
                path = Path(visual.get("path", ""))
                if status in {"available", "low_resolution"} and path.is_file():
                    try:
                        contain_picture(slide, visual, cell_left, cell_top, cell_width, image_height)
                        slide_report["visuals"].append({"visual_id": visual["visual_id"], "status": status, "path": str(path.resolve())})
                        if status == "low_resolution":
                            report["warnings"].append({"code": "low_resolution_source", "page_id": page["page_id"], "visual_id": visual["visual_id"]})
                    except Exception as exc:
                        status = "missing"
                        report["warnings"].append({"code": "image_insert_failed", "page_id": page["page_id"], "message": f"{type(exc).__name__}: {exc}"})
                if status not in {"available", "low_resolution"} or not path.is_file():
                    placeholder = f"源图缺失/不可用：{visual.get('source_locator', '')}\n{visual.get('caption', '')}\n仅使用源材料文字描述占位；未重绘数据。"
                    add_text(slide, placeholder, cell_left, cell_top, cell_width, image_height, 14)
                    slide_report["visuals"].append({"visual_id": visual.get("visual_id"), "status": "missing"})
                    report["warnings"].append({"code": "missing_visual", "page_id": page["page_id"], "visual_id": visual.get("visual_id")})
                add_text(slide, visual.get("caption", "") + (" [源图分辨率有限]" if status == "low_resolution" else ""), cell_left, cell_top + image_height, cell_width, caption_height, 10)

        footer = evidence_footer(page, evidence_index)
        footer_shape = None
        for shape in slide.placeholders:
            if shape.placeholder_format.type == PP_PLACEHOLDER.FOOTER:
                footer_shape = shape
                break
        if footer_shape is None:
            footer_shape = slide.shapes.add_textbox(Inches(0.45), presentation.slide_height - Inches(0.34), presentation.slide_width - Inches(0.9), Inches(0.22))
        footer_shape.text_frame.text = footer
        set_font(footer_shape.text_frame, 9)
        notes = page.get("speaker_notes", "") + f"\n\n预计用时：{page.get('timing_seconds', 0)} 秒。"
        if page.get("possible_questions"):
            notes += "\n可能追问：" + "；".join(page["possible_questions"])
        try:
            slide.notes_slide.notes_text_frame.text = notes
            slide_report["notes_status"] = "written"
        except Exception as exc:
            slide_report["notes_status"] = "failed"
            report["warnings"].append({"code": "notes_write_failed", "page_id": page["page_id"], "message": f"{type(exc).__name__}: {exc}; notes remain in Markdown/HTML."})
        slide_report["title_characters"] = len(page["title"])
        slide_report["body_characters"] = len("\n".join(bullets))
        report["slides"].append(slide_report)

    if start_deck and not args.keep_unplanned:
        for index in range(len(presentation.slides) - 1, -1, -1):
            slide = presentation.slides[index]
            if slide not in ordered_slides:
                remove_slide_at(index)
        report["changes"].append({"action": "prune_unplanned_starting_slides", "reason": "Match the approved page plan and fixed slide count in the output copy."})
    # Cache IDs before detaching list elements: python-pptx resolves slide_id through that list.
    ordered_slide_ids = [int(slide.slide_id) for slide in ordered_slides]
    if args.keep_unplanned:
        ordered_slide_ids += [int(element.id) for element in presentation.slides._sldIdLst if int(element.id) not in ordered_slide_ids]
    id_elements = {int(element.id): element for element in list(presentation.slides._sldIdLst)}
    for element in list(presentation.slides._sldIdLst):
        presentation.slides._sldIdLst.remove(element)
    for slide_id in ordered_slide_ids:
        presentation.slides._sldIdLst.append(id_elements[slide_id])

    fd, temporary = tempfile.mkstemp(prefix="deck-", suffix=".pptx", dir=str(args.output.parent))
    os.close(fd)
    try:
        presentation.save(temporary)
        os.replace(temporary, args.output)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    report["status"] = "completed_with_warnings" if report["warnings"] else "completed"
    report["editable_pptx"] = {"path": str(args.output.resolve()), "sha256": sha256(args.output), "slide_count": len(presentation.slides)}
    report["master_count"] = len(presentation.slide_masters)
    report["layout_count"] = len(presentation.slide_layouts)
    write_json(args.report, report)
    print(json.dumps({"status": report["status"], "pptx": str(args.output), "slides": len(presentation.slides), "warnings": len(report["warnings"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"build_deck.py: {type(exc).__name__}: {exc}", file=sys.stderr)
        try:
            argv = sys.argv[1:]
            report_path = Path(argv[argv.index("--report") + 1]) if "--report" in argv else None
            if report_path:
                existing = read_json(report_path) if report_path.is_file() else {}
                existing.update({"status": "failed", "error": {"type": type(exc).__name__, "message": str(exc)}})
                write_json(report_path, existing)
        except Exception as report_exc:
            print(f"build_deck.py: could not persist failure report: {report_exc}", file=sys.stderr)
        sys.exit(2)
