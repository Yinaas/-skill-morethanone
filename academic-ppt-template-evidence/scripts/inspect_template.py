#!/usr/bin/env python3
"""Inspect real PPTX inheritance, placeholders, geometry, theme fonts and colors."""
from __future__ import annotations

import argparse
from pathlib import Path
import posixpath
import zipfile

from lxml import etree
from pptx import Presentation

from common import file_record, sha256, write_json

NS = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}


def xml_chain(template: Path) -> list[dict]:
    """Resolve slideLayout -> slideMaster -> theme using relationship targets."""
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    prs = Presentation(str(template))
    rows = []
    for layout in prs.slide_layouts:
        master = layout.slide_master
        theme_part = None
        for rel in master.part.rels.values():
            if rel.reltype == RT.THEME:
                theme_part = rel.target_part
                break
        def part_info(part):
            if part is None:
                return {"path": None, "sha256": None}
            blob = part.blob
            import hashlib
            return {"path": str(part.partname), "sha256": hashlib.sha256(blob).hexdigest()}
        theme_name = None
        if theme_part is not None:
            root = etree.fromstring(theme_part.blob)
            theme_name = root.get("name")
        rows.append({"layout": part_info(layout.part), "layout_name": layout.name,
                     "master": part_info(master.part), "master_name": master.name,
                     "theme": part_info(theme_part), "theme_name": theme_name})
    return rows


def theme_details(template: Path) -> list[dict]:
    result = []
    with zipfile.ZipFile(template) as archive:
        for name in sorted(n for n in archive.namelist() if n.startswith("ppt/theme/theme") and n.endswith(".xml")):
            root = etree.fromstring(archive.read(name))
            major = root.find(".//a:themeElements/a:fontScheme/a:majorFont", NS)
            minor = root.find(".//a:themeElements/a:fontScheme/a:minorFont", NS)
            def fonts(node):
                if node is None:
                    return {}
                data = {}
                for tag in ("latin", "ea", "cs"):
                    child = node.find("a:" + tag, NS)
                    if child is not None:
                        data[tag] = child.get("typeface", "")
                data["supplemental"] = {c.get("script"): c.get("typeface") for c in node.findall("a:font", NS)}
                return data
            colors = {}
            for child in root.findall(".//a:themeElements/a:clrScheme/*", NS):
                color = child[0] if len(child) else None
                if color is not None:
                    kind = etree.QName(color).localname
                    value = color.get("lastClr") if kind == "sysClr" else (color.get("val") or color.get("lastClr"))
                    colors[etree.QName(child).localname] = {"kind": kind, "value": value,
                                                          "system_value": color.get("val") if kind == "sysClr" else None}
            result.append({"path": name, "sha256": sha256_bytes(archive.read(name)),
                           "name": root.get("name"), "major_fonts": fonts(major),
                           "minor_fonts": fonts(minor), "colors": colors})
    return result


def sha256_bytes(blob: bytes) -> str:
    import hashlib
    return hashlib.sha256(blob).hexdigest()


def inspect(template: str | Path) -> dict:
    template = Path(template).resolve()
    prs = Presentation(str(template))
    layouts = []
    for index, layout in enumerate(prs.slide_layouts):
        placeholders = []
        for shape in layout.placeholders:
            placeholders.append({"idx": shape.placeholder_format.idx,
                                 "type": str(shape.placeholder_format.type),
                                 "name": shape.name, "x": shape.left, "y": shape.top,
                                 "width": shape.width, "height": shape.height})
        layouts.append({"index": index, "name": layout.name,
                        "part": str(layout.part.partname), "placeholders": placeholders,
                        "shape_count": len(layout.shapes)})
    masters = [{"name": master.name, "part": str(master.part.partname),
                "layout_parts": [str(layout.part.partname) for layout in master.slide_layouts]}
               for master in prs.slide_masters]
    return {"template": file_record(template), "slide_width": prs.slide_width,
            "slide_height": prs.slide_height, "slide_count": len(prs.slides),
            "layouts": layouts, "masters": masters, "inheritance": xml_chain(template),
            "themes": theme_details(template)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("template")
    parser.add_argument("output")
    args = parser.parse_args()
    data = inspect(args.template)
    write_json(args.output, data)
    print(f"layouts={len(data['layouts'])} masters={len(data['masters'])} themes={len(data['themes'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
