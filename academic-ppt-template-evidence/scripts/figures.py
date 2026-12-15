#!/usr/bin/env python3
"""Extract only source-bound caption crops; unsafe redraw/vector routes are disabled by default."""
from __future__ import annotations

import argparse
import hashlib
import io
from pathlib import Path

import fitz
from PIL import Image

from common import file_record, load_rules, read_json, record, setup_logging, sha256, update_manifest, write_json


def caption_geometry(page: fitz.Page, caption: dict) -> tuple[fitz.Rect, float] | None:
    label = caption["label"].lower().replace("fig.", "fig")
    candidates = []
    for block in page.get_text("dict")["blocks"]:
        if block.get("type") != 0: continue
        for line in block.get("lines", []):
            text = "".join(span.get("text", "") for span in line.get("spans", [])).strip()
            normalized = text.lower().replace("fig.", "fig")
            if normalized.startswith(label):
                sizes = [span.get("size", 0) for span in line.get("spans", []) if span.get("text", "").strip()]
                candidates.append((fitz.Rect(line["bbox"]), sorted(sizes)[len(sizes) // 2] if sizes else 0))
    if not candidates: return None
    return candidates[0]


def verify_source_crop(paper: dict, figure: dict) -> bool:
    """Replay the recorded source crop in memory and compare the delivered PNG bytes."""
    try:
        if sha256(paper["path"]) != paper["file"]["sha256"] or figure.get("source_sha256") != paper["file"]["sha256"]:
            return False
        rect_values = figure["crop_box_pt"]
        document = fitz.open(paper["path"]); page = document[figure["page"] - 1]
        caption = next(item for item in paper.get("captions", []) if item["id"] == figure.get("caption_id"))
        caption_geometry(page, caption)
        rect = fitz.Rect(*rect_values); dpi = load_rules()["figures"]["raster_dpi"]
        pixmap = page.get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72), clip=rect, alpha=False)
        rgb = Image.open(io.BytesIO(pixmap.tobytes("png"))).convert("RGB")
        foreground = rgb.convert("L").point(lambda value: 255 if value < 250 else 0)
        bounds = foreground.getbbox()
        if bounds:
            padding = 16
            trim_box = (max(0, bounds[0] - padding), max(0, bounds[1] - padding), min(rgb.width, bounds[2] + padding), min(rgb.height, bounds[3] + padding))
            rgb = rgb.crop(trim_box)
        buffer = io.BytesIO(); rgb.save(buffer, format="PNG", dpi=(dpi, dpi))
        return hashlib.sha256(buffer.getvalue()).hexdigest() == figure.get("sha256")
    except (OSError, KeyError, ValueError, IndexError):
        return False


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", default="/app/work"); parser.add_argument("--output", default="/app/output")
    args = parser.parse_args()
    work, output = Path(args.work), Path(args.output); output.mkdir(parents=True, exist_ok=True)
    logger = setup_logging(work, "figures")
    paper, plan = read_json(work / "paper.json"), read_json(work / "page_plan.json")
    if sha256(paper["path"]) != paper["file"]["sha256"]:
        raise RuntimeError("Source PDF hash changed after ingest; figure extraction refused.")
    wanted = {fid for slide in plan["slides"] for fid in slide.get("figure_ids", [])}
    core = {fid for slide in plan["slides"] if slide["page_type"] in {"main_results", "secondary_results", "mechanism"} for fid in slide.get("figure_ids", [])}
    evidence_by_figure = {}
    for item in plan["evidence"]:
        if item.get("figure_id") in wanted: evidence_by_figure.setdefault(item["figure_id"], []).append(item)
    captions = {item["caption"]: item for item in paper.get("captions", [])}
    rules = load_rules()["figures"]; dpi = rules["raster_dpi"]
    figure_dir = work / "figures"; figure_dir.mkdir(exist_ok=True)
    document = fitz.open(paper["path"]); mapping, records, errors = [], [], []
    for figure_id in sorted(wanted):
        linked = evidence_by_figure.get(figure_id, [])
        item = {"figure_id": figure_id, "id": figure_id, "status": "FAIL", "deck_safe": False,
                "source_sha256": paper["file"]["sha256"], "core_evidence": figure_id in core, "warnings": []}
        if not linked:
            item["warnings"].append("No figure-bearing evidence entry is linked to this page-plan figure ID.")
            mapping.append(item); errors.append(figure_id); continue
        caption_text = next((row["caption"] for row in linked if row.get("caption")), "")
        caption = captions.get(caption_text)
        if not caption or caption["kind"] != "figure":
            item["warnings"].append("Figure ID does not resolve to a source figure caption.")
            mapping.append(item); errors.append(figure_id); continue
        page = document[caption["page"] - 1]
        geometry = caption_geometry(page, caption)
        panel_ids = sorted({row["panel_id"] for row in linked if row.get("panel_id")})
        manual = next((row for row in linked if row.get("crop_box")), None)
        if panel_ids and (len(panel_ids) > 1 or not manual or manual.get("extraction_method") != "manual_panel_crop"):
            item["warnings"].append("Panel extraction requires one exact panel ID, normalized crop_box and extraction_method=manual_panel_crop.")
        if geometry is None and not manual:
            item["warnings"].append("Caption geometry could not be resolved.")
        if item["warnings"]:
            mapping.append(item); errors.append(figure_id); continue
        caption_rect, caption_size = geometry if geometry else (fitz.Rect(0, 0, 0, 0), 0)
        if manual:
            x0, y0, x1, y1 = manual["crop_box"]
            if not x0 < x1 <= 1 or not y0 < y1 <= 1:
                item["warnings"].append("Invalid normalized crop_box."); mapping.append(item); errors.append(figure_id); continue
            rect = fitz.Rect(x0 * page.rect.width, y0 * page.rect.height, x1 * page.rect.width, y1 * page.rect.height)
            method = "manual_panel_crop"
        else:
            caption_center = (caption_rect.x0 + caption_rect.x1) / (2 * page.rect.width)
            full_width = caption_rect.width > page.rect.width * 0.52 or 0.42 < caption_center < 0.58
            if full_width:
                x0, x1 = page.rect.width * 0.05, page.rect.width * 0.95
            else:
                left = caption_center < page.rect.width / 2
                x0, x1 = (page.rect.width * 0.05, page.rect.width * 0.51) if left else (page.rect.width * 0.49, page.rect.width * 0.95)
            max_height = page.rect.height * rules["max_crop_height_page_fraction"]
            y1 = max(0, caption_rect.y0 - rules["caption_gap_pt"])
            y0 = max(0, y1 - max_height)
            rect = fitz.Rect(x0, y0, x1, y1); method = "caption_crop"
        target = figure_dir / f"{figure_id}.png"
        pixmap = page.get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72), clip=rect, alpha=False)
        pixmap.save(str(target))
        with Image.open(target) as source_image:
            rgb = source_image.convert("RGB")
            foreground = rgb.convert("L").point(lambda value: 255 if value < 250 else 0)
            bounds = foreground.getbbox()
            if bounds:
                padding = 16
                trim_box = (max(0, bounds[0] - padding), max(0, bounds[1] - padding), min(rgb.width, bounds[2] + padding), min(rgb.height, bounds[3] + padding))
                rgb = rgb.crop(trim_box)
            else:
                trim_box = (0, 0, rgb.width, rgb.height)
            rgb.save(target, dpi=(dpi, dpi))
            width, height = rgb.size; aspect = width / height
        trimmed_width_pt = (trim_box[2] - trim_box[0]) / (dpi / 72)
        effective_dpi = width / (trimmed_width_pt / 72) if trimmed_width_pt else 0
        warnings = []
        if width < rules["minimum_source_width_px"]: warnings.append("Source crop width is below the minimum pixel threshold.")
        if effective_dpi < rules["minimum_dpi"]: warnings.append("Source effective DPI is below threshold.")
        if caption_size and caption_size * dpi / 72 < rules["minimum_axis_text_height_px"]: warnings.append("Caption-scale text-height proxy is below threshold.")
        agent_verified = all(row.get("verification_status") == "agent_verified" for row in linked if row.get("figure_id") == figure_id)
        if not agent_verified: warnings.append("Agent figure/caption/panel confirmation is missing.")
        status = "PASS" if not warnings else "WARN"
        item.update({"label": caption["label"], "caption_id": caption["id"], "kind": "figure", "page": caption["page"],
                     "caption": caption["caption"], "source_quote": caption["source_quote"], "panel_ids": panel_ids,
                     "file": str(target), "sha256": sha256(target), "width_px": width, "height_px": height,
                     "aspect_ratio": aspect, "effective_dpi": round(effective_dpi, 2), "caption_text_height_proxy_px": round(caption_size * dpi / 72, 2),
                     "crop_box_pt": [rect.x0, rect.y0, rect.x1, rect.y1], "crop_box_px": list(trim_box),
                     "crop_provenance": {"method": method, "source_page": caption["page"], "caption": caption["caption"], "panel_ids": panel_ids, "whitespace_trim_px": list(trim_box)},
                     "status": status, "warnings": warnings, "deck_safe": not warnings, "vector_status": "disabled_by_default"})
        mapping.append(item)
        records.append(record("figures", "source-crop", "caption/panel-bound source extraction", figure_id,
                              after={"file": str(target), "sha256": item["sha256"], "method": method}, severity=status))
    result = {"source_sha256": paper["file"]["sha256"], "figures": mapping, "errors": errors}
    write_json(work / "figure_map.json", result); write_json(output / "figure_map.json", result)
    update_manifest(work / "manifest.json", "figures", {"figure_map": "figure_map.json", "figure_errors": errors}, records)
    logger.info("figures=%d safe=%d failed=%d", len(mapping), sum(row.get("deck_safe") is True for row in mapping), len(errors))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
