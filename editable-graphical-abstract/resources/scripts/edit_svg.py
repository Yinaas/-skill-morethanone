#!/usr/bin/env python3
"""Apply guarded update_text/set_attribute/translate/remove operations to a new SVG."""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import sys
sys.dont_write_bytecode = True
import xml.etree.ElementTree as ET

from common import load_json, save_json, sha256_file
from render_svg import wrap
from validate_ir import locator_region, norm


def verify_operation_refs(operations: list[dict], manifest_path: str | Path) -> list[str]:
    manifest = load_json(manifest_path)
    entries = {entry["file"]: entry for entry in manifest.get("materials", [])}
    issues: list[str] = []
    for index, operation in enumerate(operations, 1):
        ref = operation.get("source_ref", {})
        entry = entries.get(ref.get("file"))
        if not entry:
            issues.append(f"operation {index}: source file absent from manifest")
            continue
        if ref.get("sha256") != entry.get("sha256") or ref.get("version") != entry.get("version"):
            issues.append(f"operation {index}: source hash/version mismatch")
        text_path = entry.get("text_path")
        if not text_path or not Path(text_path).is_file():
            issues.append(f"operation {index}: no extracted text for excerpt verification")
            continue
        raw = Path(text_path).read_text(encoding="utf-8")
        if norm(ref.get("excerpt", "")) not in norm(raw):
            issues.append(f"operation {index}: excerpt is not verbatim")
        region = locator_region(raw, ref.get("locator", ""))
        if region is not None and norm(ref.get("excerpt", "")) not in norm(region):
            issues.append(f"operation {index}: excerpt absent from cited locator")
    return issues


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
    parser.add_argument("--operations", required=True, help="JSON with original_sha256 and operations[]")
    parser.add_argument("--output", required=True)
    parser.add_argument("--changes", required=True)
    parser.add_argument("--manifest", help="When supplied, verify every operation source hash/version/excerpt/locator")
    args = parser.parse_args()
    source, output = Path(args.source).resolve(), Path(args.output).resolve()
    record = {"status": "failed", "mode": "source-preserving-edit", "source": str(source), "edited": str(output)}
    try:
        if source == output:
            raise ValueError("--output must differ from --source; the editable original is immutable")
        specification = load_json(args.operations)
        original_hash = sha256_file(source)
        record["source_sha256"] = original_hash
        if specification.get("original_sha256") != original_hash:
            raise ValueError("original_sha256 does not match the actual source; refusing stale edit")
        tree, namespaces = parse_preserving_namespaces(source)
        root = tree.getroot()
        parents = {child: parent for parent in root.iter() for child in parent}
        applied = []
        operations = specification.get("operations", [])
        if not isinstance(operations, list) or not operations:
            raise ValueError("operations must be a nonempty list")
        if args.manifest:
            source_issues = verify_operation_refs(operations, args.manifest)
            record["source_refs_verified"] = not source_issues
            record["source_ref_issues"] = source_issues
            if source_issues:
                raise ValueError("; ".join(source_issues))
        for index, operation in enumerate(operations, 1):
            op, target_id = operation.get("op"), operation.get("target_id")
            ref = operation.get("source_ref")
            if not op or not target_id or not operation.get("reason") or not isinstance(ref, dict) or not all(ref.get(key) for key in ("file", "locator", "sha256", "version", "excerpt")):
                raise ValueError(f"Operation {index} requires op, target_id, reason and complete source_ref")
            matches = [element for element in root.iter() if element.attrib.get("id") == target_id]
            if len(matches) != 1:
                raise ValueError(f"Operation {index}: target id {target_id!r} matched {len(matches)} elements")
            element = matches[0]
            before = ET.tostring(element, encoding="unicode")
            if op == "update_text":
                if element.tag.split("}")[-1] != "text" or not isinstance(operation.get("value"), str) or not operation["value"]:
                    raise ValueError("update_text requires a text element and nonempty string value")
                old_tspans = list(element)
                size = float(element.attrib.get("font-size", "12"))
                parent_box = parents[element].attrib.get("data-bbox", "") if element in parents else ""
                width = float(parent_box.split(",")[2]) - 22 if parent_box else 1000.0
                x = float(old_tspans[0].attrib.get("x", element.attrib.get("x", "0"))) if old_tspans else float(element.attrib.get("x", "0"))
                for child in old_tspans:
                    element.remove(child)
                element.text = None
                element.set("data-text", operation["value"])
                for line_index, line in enumerate(wrap(operation["value"], width, size) or [""]):
                    span = ET.SubElement(element, "{http://www.w3.org/2000/svg}tspan")
                    span.set("x", f"{x:.2f}")
                    span.set("dy", f"{0 if line_index == 0 else size * 1.25:.2f}")
                    span.text = line
            elif op == "set_attribute":
                attribute, value = operation.get("attribute"), operation.get("value")
                forbidden = {"href", "src", "data-ir-sha256"}
                if not attribute or attribute.lower().startswith("on") or attribute in forbidden or not isinstance(value, (str, int, float)):
                    raise ValueError("set_attribute requires a safe non-href attribute and scalar value")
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
        reparsed = ET.fromstring(ET.tostring(root, encoding="utf-8"))
        edited_ids = [element.attrib["id"] for element in reparsed.iter() if "id" in element.attrib]
        if len(edited_ids) != len(set(edited_ids)):
            raise ValueError("Edit introduced duplicate SVG ids")
        output.parent.mkdir(parents=True, exist_ok=True)
        tree.write(output, encoding="utf-8", xml_declaration=True)
        ET.parse(output)
        record.update({
            "status": "success", "edited_sha256": sha256_file(output), "namespace_count": len(namespaces),
            "operations_applied": applied, "unmodified_source_retained": source.exists() and sha256_file(source) == original_hash,
        })
        save_json(args.changes, record)
        print(json.dumps({"status": "success", "edited": str(output), "operations": len(applied)}, ensure_ascii=False))
        return 0
    except Exception as exc:
        record["reason"] = str(exc)
        record["original_not_modified"] = source.exists()
        save_json(args.changes, record)
        print(str(exc), file=__import__("sys").stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
