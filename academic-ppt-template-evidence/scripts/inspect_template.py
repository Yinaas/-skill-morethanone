#!/usr/bin/env python3
"""Inspect every real master/layout/theme, editable placeholder and protected element."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import zipfile

from lxml import etree
from pptx import Presentation
from pptx.opc.constants import RELATIONSHIP_TYPE as RT

from common import file_record, write_json

NS = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}


def digest_bytes(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def part_info(part) -> dict:
    return {"path": str(part.partname), "sha256": digest_bytes(part.blob)} if part is not None else {"path": None, "sha256": None}


def theme_details(template: Path) -> list[dict]:
    result = []
    with zipfile.ZipFile(template) as archive:
        for name in sorted(n for n in archive.namelist() if n.startswith("ppt/theme/theme") and n.endswith(".xml")):
            root = etree.fromstring(archive.read(name))
            major = root.find(".//a:themeElements/a:fontScheme/a:majorFont", NS)
            minor = root.find(".//a:themeElements/a:fontScheme/a:minorFont", NS)
            def fonts(node):
                if node is None: return {}
                data = {tag: (node.find("a:" + tag, NS).get("typeface", "") if node.find("a:" + tag, NS) is not None else "") for tag in ("latin", "ea", "cs")}
                data["supplemental"] = {c.get("script"): c.get("typeface") for c in node.findall("a:font", NS)}
                return data
            colors = {}
            for child in root.findall(".//a:themeElements/a:clrScheme/*", NS):
                color = child[0] if len(child) else None
                if color is not None:
                    kind = etree.QName(color).localname
                    colors[etree.QName(child).localname] = {"kind": kind, "value": color.get("lastClr") if kind == "sysClr" else color.get("val")}
            result.append({"path": name, "sha256": digest_bytes(archive.read(name)), "name": root.get("name"), "major_fonts": fonts(major), "minor_fonts": fonts(minor), "colors": colors})
    return result


def inspect(template: str | Path) -> dict:
    template = Path(template).resolve()
    prs = Presentation(str(template))
    themes = theme_details(template)
    theme_by_path = {item["path"]: item for item in themes}
    layouts, inheritance = [], []
    global_index = 0
    for master_index, master in enumerate(prs.slide_masters):
        theme_part = next((rel.target_part for rel in master.part.rels.values() if rel.reltype == RT.THEME), None)
        for layout_index, layout in enumerate(master.slide_layouts):
            placeholders = [{"idx": shape.placeholder_format.idx, "type": str(shape.placeholder_format.type), "name": shape.name,
                             "x": shape.left, "y": shape.top, "width": shape.width, "height": shape.height} for shape in layout.placeholders]
            layout_id = "L" + digest_bytes(layout.part.blob)[:12]
            theme_info = part_info(theme_part)
            layouts.append({"index": global_index, "master_index": master_index, "layout_index": layout_index,
                            "layout_id": layout_id, "name": layout.name, "part": str(layout.part.partname),
                            "placeholders": placeholders, "shape_count": len(layout.shapes), "theme": theme_info})
            inheritance.append({"layout_id": layout_id, "layout": part_info(layout.part), "layout_name": layout.name,
                                "master": part_info(master.part), "master_name": master.name,
                                "theme": theme_info, "theme_name": theme_by_path.get(theme_info["path"], {}).get("name")})
            global_index += 1
    masters = [{"name": master.name, "part": str(master.part.partname), "master_sha256": digest_bytes(master.part.blob),
                "layout_parts": [str(layout.part.partname) for layout in master.slide_layouts]} for master in prs.slide_masters]
    existing = [{"slide": i, "layout_part": str(slide.slide_layout.part.partname),
                 "elements": [{"shape_id": shape.shape_id, "name": shape.name, "placeholder": shape.is_placeholder,
                               "shape_type": str(shape.shape_type), "text": shape.text if getattr(shape, "has_text_frame", False) else None} for shape in slide.shapes]}
                for i, slide in enumerate(prs.slides, 1)]
    return {"template": file_record(template), "slide_width": prs.slide_width, "slide_height": prs.slide_height,
            "slide_count": len(prs.slides), "layouts": layouts, "masters": masters, "inheritance": inheritance,
            "themes": themes, "existing_elements": existing,
            "protection_rule": "Original master/layout/theme parts and non-target slides are protected; controlled additions are recorded."}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("template"); parser.add_argument("output")
    args = parser.parse_args()
    data = inspect(args.template); write_json(args.output, data)
    print(f"layouts={len(data['layouts'])} masters={len(data['masters'])} themes={len(data['themes'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
