#!/usr/bin/env python3
"""Apply guarded, element-level edits while retaining the source SVG structure."""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from common import load_json, save_json, sha256_file


def parse_preserving_namespaces(path: Path) -> tuple[ET.ElementTree, list[tuple[str, str]]]:
    namespaces = []
    for event, item in ET.iterparse(path, events=("start-ns",)):
        namespaces.append(item)
    for prefix, uri in namespaces:
        ET.register_namespace(prefix, uri)
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    return ET.parse(path, parser=parser), namespaces


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True)
    parser.add_argument("--operations", required=True, help="JSON: original_sha256 plus operations[]")
    parser.add_argument("--output", required=True)
    parser.add_argument("--changes", required=True)
    args = parser.parse_args()
    source, output = Path(args.source).resolve(), Path(args.output).resolve()
    if source == output:
        parser.error("--output must differ from --source; never destroy the editable original")
    specification = load_json(args.operations)
    original_hash = sha256_file(source)
    if specification.get("original_sha256") != original_hash:
        parser.error("original_sha256 does not match the actual source; refusing stale edit")
    tree, namespaces = parse_preserving_namespaces(source)
    root = tree.getroot()
    parents = {child: parent for parent in root.iter() for child in parent}
    applied = []
    for index, operation in enumerate(specification.get("operations", []), 1):
        op, target_id = operation.get("op"), operation.get("target_id")
        if not op or not target_id or not operation.get("reason") or not operation.get("source_ref"):
            raise ValueError(f"Operation {index} requires op, target_id, reason and source_ref")
        matches = [element for element in root.iter() if element.attrib.get("id") == target_id]
        if len(matches) != 1:
            raise ValueError(f"Operation {index}: target id {target_id!r} matched {len(matches)} elements")
        element = matches[0]
        before = ET.tostring(element, encoding="unicode")
        if op == "update_text":
            if element.tag.split("}")[-1] != "text" or not isinstance(operation.get("value"), str):
                raise ValueError("update_text requires a text element and string value")
            for child in list(element):
                element.remove(child)
            element.text = operation["value"]
        elif op == "set_attribute":
            attribute, value = operation.get("attribute"), operation.get("value")
            if not attribute or attribute.startswith("on") or not isinstance(value, (str, int, float)):
                raise ValueError("set_attribute requires a safe attribute and scalar value")
            element.set(attribute, str(value))
        elif op == "translate":
            dx, dy = float(operation.get("dx", 0)), float(operation.get("dy", 0))
            previous = element.attrib.get("transform", "").strip()
            element.set("transform", (previous + " " if previous else "") + f"translate({dx:g} {dy:g})")
        elif op == "remove":
            if element is root:
                raise ValueError("Cannot remove SVG root")
            parents[element].remove(element)
        else:
            raise ValueError(f"Unsupported operation: {op}")
        applied.append({**copy.deepcopy(operation), "before_xml": before, "after_xml": None if op == "remove" else ET.tostring(element, encoding="unicode")})
    output.parent.mkdir(parents=True, exist_ok=True)
    tree.write(output, encoding="utf-8", xml_declaration=True)
    reparsed = ET.parse(output).getroot()
    edited_ids = [element.attrib["id"] for element in reparsed.iter() if "id" in element.attrib]
    if len(edited_ids) != len(set(edited_ids)):
        raise ValueError("Edit introduced duplicate SVG ids")
    record = {
        "status": "success", "mode": "source-preserving-edit", "source": str(source),
        "source_sha256": original_hash, "edited": str(output), "edited_sha256": sha256_file(output),
        "namespace_count": len(namespaces), "operations_applied": applied,
        "unmodified_source_retained": source.exists(),
    }
    save_json(args.changes, record)
    print(json.dumps({"status": "success", "edited": str(output), "operations": len(applied)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
