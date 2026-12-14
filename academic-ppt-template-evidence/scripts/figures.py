#!/usr/bin/env python3
"""Extract caption-anchored figure regions without stretching; raster fallback >=200 dpi."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

from PIL import Image

from common import file_record, load_rules, read_json, record, run_cmd, setup_logging, update_manifest, write_json


def bbox_lines(pdf: Path, work: Path, logger) -> dict[int, dict]:
    xml_path = work / "paper-bbox.html"
    run_cmd(["pdftotext", "-bbox-layout", str(pdf), str(xml_path)], logger, timeout=180)
    root = ET.parse(xml_path).getroot()
    pages = {}
    for index, node in enumerate(root.iter(), 1):
        if node.tag.split("}")[-1] != "page": continue
        page = {"width": float(node.get("width")), "height": float(node.get("height")), "lines": []}
        for line in node.iter():
            if line.tag.split("}")[-1] != "line": continue
            words = [w for w in line.iter() if w.tag.split("}")[-1] == "word"]
            if not words: continue
            text = " ".join("".join(w.itertext()) for w in words)
            page["lines"].append({"text": text, "x0": float(line.get("xMin")), "y0": float(line.get("yMin")),
                                  "x1": float(line.get("xMax")), "y1": float(line.get("yMax")),
                                  "word_heights": [float(w.get("yMax")) - float(w.get("yMin")) for w in words]})
        pages[len(pages) + 1] = page
    return pages


def caption_line(page: dict, caption: dict) -> dict | None:
    label = re.sub(r"\s+", " ", caption["label"]).replace("Fig.", "Fig")
    best = None
    for line in page["lines"]:
        text = re.sub(r"\s+", " ", line["text"])
        normalized = text.replace("Fig.", "Fig")
        if normalized.lower().startswith(label.lower()) or (caption["label"].split()[-1] in normalized and
            ("figure" in normalized.lower() or "fig" in normalized.lower() or "table" in normalized.lower())):
            best = line
            if caption["caption"][:30].lower() in text.lower(): return line
    return best


def try_vector(pdf: Path, caption: dict, out_base: Path, logger) -> tuple[str | None, str]:
    """Try vector page extraction and EMF conversion; retain deterministic PNG fallback."""
    if not shutil.which("pdftocairo"):
        return None, "pdftocairo unavailable"
    svg = out_base.with_suffix(".svg")
    proc = run_cmd(["pdftocairo", "-svg", "-f", str(caption["page"]), "-l", str(caption["page"]),
                    str(pdf), str(svg)], logger, check=False)
    if proc.returncode or not svg.exists():
        return None, "SVG page extraction failed; raster fallback"
    if not shutil.which("inkscape"):
        return None, "vector SVG extracted; no EMF converter, using 240-dpi PNG"
    emf = out_base.with_suffix(".emf")
    proc = run_cmd(["inkscape", str(svg), "--export-type=emf", f"--export-filename={emf}"], logger, check=False)
    if proc.returncode == 0 and emf.exists():
        return str(emf), "EMF vector extracted; placement uses uncropped source unless converter preserves viewBox"
    return None, "EMF conversion failed; 240-dpi PNG fallback"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    args = ap.parse_args()
    work, output = Path(args.work), Path(args.output)
    logger = setup_logging(work, "S3-figures")
    manifest = read_json(work / "manifest.json")
    paper = read_json(work / "paper.json")
    outline = read_json(work / "outline.json")
    wanted = {fid for slide in outline["slides"] for fid in slide["figure_ids"]}
    captions = [c for c in paper["captions"] if c["id"] in wanted]
    if not captions:
        write_json(work / "figure_map.json", {"figures": [], "warnings": ["No requested caption anchors found"]})
        return 0
    rules = load_rules()["figures"]
    dpi = rules["raster_dpi"]
    pages = bbox_lines(Path(paper["path"]), work, logger)
    figure_dir = work / "figures"; figure_dir.mkdir(exist_ok=True)
    mapping, records = [], []
    for i, caption in enumerate(captions, 1):
        page_no = caption["page"]
        page = pages.get(page_no)
        base = figure_dir / f"fig-{i:02d}-{caption['id']}"
        vector, vector_note = try_vector(Path(paper["path"]), caption, base, logger)
        prefix = figure_dir / f"render-{i:02d}"
        png_full = prefix.with_suffix(".png")
        run_cmd(["pdftoppm", "-f", str(page_no), "-l", str(page_no), "-singlefile", "-r", str(dpi),
                 "-png", str(paper["path"]), str(prefix)], logger, timeout=180)
        image = Image.open(png_full).convert("RGB")
        scale = dpi / 72.0
        crop_box = (0, 0, image.width, image.height)
        text_height = 0.0
        if page:
            line = caption_line(page, caption)
            if line:
                caption_center = (line["x0"] + line["x1"]) / (2 * page["width"])
                full_width = ((line["x1"] - line["x0"]) > page["width"] * 0.52 or
                              0.42 < caption_center < 0.58)
                if full_width:
                    x0, x1 = page["width"] * 0.05, page["width"] * 0.95
                else:
                    left = line["x0"] + (line["x1"] - line["x0"]) / 2 < page["width"] / 2
                    x0, x1 = (page["width"] * 0.05, page["width"] * 0.51) if left else (page["width"] * 0.49, page["width"] * 0.95)
                max_h = page["height"] * rules["max_crop_height_page_fraction"]
                if caption["kind"] == "table":
                    y0 = max(0, line["y0"] - rules["caption_gap_pt"])
                    y1 = min(page["height"], y0 + min(max_h, page["height"] * 0.55))
                else:
                    y1 = min(page["height"], line["y1"] + rules["caption_gap_pt"])
                    y0 = max(0, y1 - max_h)
                crop_box = tuple(round(v * scale) for v in (x0, y0, x1, y1))
                text_height = sorted(line["word_heights"])[len(line["word_heights"]) // 2] * scale
        crop = image.crop(crop_box)
        target = base.with_suffix(".png")
        crop.save(target, dpi=(dpi, dpi))
        status = "PASS"
        warnings = []
        if crop.width < rules["minimum_source_width_px"]:
            warnings.append("source width below threshold")
        if text_height and text_height < rules["minimum_axis_text_height_px"]:
            warnings.append("caption-scale text height below axis/legibility proxy threshold")
        if warnings: status = "WARN"
        item = {"id": caption["id"], "label": caption["label"], "kind": caption["kind"],
                "page": page_no, "caption": caption["caption"], "source_quote": caption["source_quote"],
                "file": str(target), "sha256": file_record(target)["sha256"], "width_px": crop.width,
                "height_px": crop.height, "aspect_ratio": crop.width / crop.height,
                "effective_dpi": dpi, "caption_text_height_proxy_px": round(text_height, 2),
                "status": status, "warnings": warnings, "vector_status": vector_note}
        mapping.append(item)
        records.append(record("S3", "figure-extraction", "caption-anchored crop", caption["id"],
                              after={"file": str(target), "status": status, "vector": vector_note},
                              severity=status))
        if vector:
            item["vector_file"] = vector
    write_json(work / "figure_map.json", {"figures": mapping})
    write_json(output / "figure_map.json", {"figures": mapping})
    manifest["change_records"] = [r for r in manifest.get("change_records", []) if r.get("action") != "figure-extraction"]
    write_json(work / "manifest.json", manifest)
    update_manifest(work / "manifest.json", "figures", {"figure_map": str(work / "figure_map.json")}, records)
    logger.info("figures=%d pass=%d warn=%d", len(mapping), sum(f["status"] == "PASS" for f in mapping),
                sum(f["status"] == "WARN" for f in mapping))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
