#!/usr/bin/env python3
"""Apply explicit local SVG edits without rasterizing or rebuilding unaffected nodes."""
from __future__ import annotations

import argparse
import copy
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List

from lxml import etree
from common import SCHEMA_VERSION, atomic_write_json, load_json, sha256_file, source_key
from style import resolve_fonts

SVG_NS = "http://www.w3.org/2000/svg"


def by_id(root: etree._Element, element_id: str) -> etree._Element:
    matches = root.xpath(f'//*[@id="{element_id}"]')
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one element id {element_id!r}; found {len(matches)}")
    return matches[0]


def all_ids(root: etree._Element) -> List[str]:
    return [value for value in root.xpath("//@id")]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--svg", required=True)
    parser.add_argument("--operations", required=True, help="JSON list of set_text/set_attribute/translate/add_text operations")
    parser.add_argument("--mapping", help="Optional original mapping.json to preserve and extend")
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--basename", default="figure")
    args = parser.parse_args()
    source_path = Path(args.svg)
    operations = load_json(args.operations)
    if not isinstance(operations, list) or not operations:
        raise ValueError("Edit operations must be a non-empty JSON list")
    output, work = Path(args.output), Path(args.work)
    output.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    parser_xml = etree.XMLParser(remove_blank_text=False, resolve_entities=False, no_network=True)
    tree = etree.parse(str(source_path), parser_xml)
    root = tree.getroot()
    original_ids = set(all_ids(root))
    if len(original_ids) != len(all_ids(root)):
        raise ValueError("Original SVG contains duplicate ids; edit aborted")
    changes = []
    for index, operation in enumerate(operations):
        action = operation.get("op")
        target_id = operation.get("target_id")
        change = {"sequence": index + 1, "operation": action, "target_id": target_id,
                  "reason": operation.get("reason", "Requested source-preserving edit"),
                  "source": operation.get("source", {})}
        if action == "set_text":
            target = by_id(root, target_id)
            if etree.QName(target).localname not in {"text", "tspan", "title", "desc"}:
                descendants = target.xpath(".//*[local-name()='text']")
                if len(descendants) == 1:
                    target = descendants[0]
                else:
                    raise ValueError(f"set_text target {target_id} is not text and contains {len(descendants)} text descendants")
            if etree.QName(target).localname not in {"text", "tspan", "title", "desc"}:
                raise ValueError(f"set_text target {target_id} is not a text element")
            before = "".join(target.itertext())
            for child in list(target):
                if etree.QName(child).localname == "tspan":
                    raise ValueError(f"Text {target_id} contains tspans; target one tspan id instead of flattening it")
            target.text = str(operation["text"])
            change.update({"before": before, "after": str(operation["text"])})
        elif action == "set_attribute":
            target = by_id(root, target_id)
            name = operation["name"]
            if name == "id":
                raise ValueError("Changing ids is forbidden because it breaks source mapping")
            before = target.get(name)
            target.set(name, str(operation["value"]))
            change.update({"attribute": name, "before": before, "after": str(operation["value"])})
        elif action == "translate":
            target = by_id(root, target_id)
            dx, dy = float(operation.get("dx", 0)), float(operation.get("dy", 0))
            before = target.get("transform")
            addition = f"translate({dx:g} {dy:g})"
            target.set("transform", f"{before} {addition}" if before else addition)
            change.update({"before": before, "after": target.get("transform")})
        elif action == "add_text":
            parent = by_id(root, operation.get("parent_id")) if operation.get("parent_id") else root
            if target_id in all_ids(root):
                raise ValueError(f"New id {target_id} already exists")
            element = etree.Element(f"{{{SVG_NS}}}text")
            element.set("id", target_id)
            for key in ("x", "y", "font-size", "text-anchor", "fill"):
                if key in operation:
                    element.set(key, str(operation[key]))
            element.text = str(operation["text"])
            parent.append(element)
            change.update({"before": None, "after": str(operation["text"])})
        else:
            raise ValueError(f"Unsupported edit operation {action!r}")
        changes.append(change)
    current_ids = all_ids(root)
    if len(current_ids) != len(set(current_ids)):
        raise ValueError("Edit introduced duplicate ids")
    removed = sorted(original_ids - set(current_ids))
    if removed:
        raise ValueError(f"Edit unexpectedly removed source ids: {removed}")
    target_path = output / f"{args.basename}.svg"
    tree.write(str(target_path), encoding="UTF-8", xml_declaration=True, pretty_print=False, doctype=tree.docinfo.doctype or None)
    shutil.copy2(source_path, output / f"{args.basename}_original.svg")
    if args.mapping:
        mapping = load_json(args.mapping)
    else:
        mapping = {"schema_version": SCHEMA_VERSION, "kind": "source_preserving_edit", "elements": [], "by_element": {}, "by_source": {}}
    mapping["kind"] = "source_preserving_edit"
    mapping["original_svg"] = {"path": str(source_path), "sha256": sha256_file(source_path)}
    mapping["edited_svg"] = {"path": str(target_path), "sha256": sha256_file(target_path)}
    mapping["preserved_source_ids"] = sorted(original_ids)
    for change in changes:
        element_id = change["target_id"]
        existing = next((item for item in mapping.get("elements", []) if item.get("element_id") == element_id), None)
        source = change.get("source") or {}
        if existing is not None:
            existing["last_change_sequence"] = change["sequence"]
            if change.get("after") is not None and existing.get("role") in {"scientific_entity", "annotation"}:
                existing["label"] = change["after"]
            if source and source not in existing.setdefault("sources", []):
                existing["sources"].append(source)
        else:
            existing = {"element_id": element_id, "role": "edited_element", "sources": [source] if source else [],
                        "last_change_sequence": change["sequence"]}
            mapping.setdefault("elements", []).append(existing)
            mapping.setdefault("by_element", {})[element_id] = {"mapping_index": len(mapping["elements"]) - 1}
        if source:
            mapping.setdefault("by_source", {}).setdefault(source_key(source), []).append(element_id)
    texts = [{"id": element.get("id"), "text": "".join(element.itertext())} for element in root.xpath("//*[local-name()='text']")]
    mapping["font"] = resolve_fonts("auto", "\n".join(item["text"] for item in texts))
    state = {"kind": "source_preserving_edit", "source_ids_before": sorted(original_ids), "source_ids_after": sorted(set(current_ids)),
             "removed_ids": removed, "texts": texts, "layout_warnings": []}
    atomic_write_json(output / "mapping.json", mapping)
    atomic_write_json(output / "render_state.json", state)
    atomic_write_json(work / "mapping.json", mapping)
    atomic_write_json(work / "render_state.json", state)
    atomic_write_json(work / "change_records.json", changes)
    shutil.copy2(args.operations, output / "edit_operations.json")
    print(json.dumps({"svg": str(target_path), "operations": len(changes), "preserved_ids": len(original_ids)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
