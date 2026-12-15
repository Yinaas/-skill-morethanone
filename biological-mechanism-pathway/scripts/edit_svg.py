#!/usr/bin/env python3
"""Inspect SVGs or apply exact-span edits without reserializing unrelated XML.

Nested tspan labels are replaced intentionally as inner content. Generic relation/data
edits remain limited to renderer-compatible SVG metadata and geometry; arbitrary
source-SVG relation/data restructuring is not supported.
"""

from __future__ import annotations

import argparse
import copy
import difflib
import hashlib
import html
import json
import math
import os
from pathlib import Path
import re
import sys
from typing import Any
import xml.etree.ElementTree as ET

from ontology import (ENCODINGS, LINE_STYLES, MODIFICATION_RELATIONS, RELATIONS as RELATION_REGISTRY,
                      canonical_encoding, relation_style as registry_relation_style)
from render import shape_svg as renderer_shape_svg
from validate import element_bounds

VERSION = "3.0.0"
RELATIONS = set(RELATION_REGISTRY)
ENCODING_ALIASES = {"color": "fill", "line": "line_style", "dash": "line_style"}
ID_RE = re.compile(r"\bid\s*=\s*([\"'])(.*?)\1", re.DOTALL)


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def atomic_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        with temporary.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def atomic_text(path: Path, text: str) -> None:
    atomic_bytes(path, text.encode("utf-8"))


def atomic_json(path: Path, value: Any) -> None:
    atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def parse_well_formed(text: str) -> ET.Element:
    try:
        return ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"SVG is not well-formed XML: {exc}") from exc


def local_name(name: str) -> str:
    return name.rsplit("}", 1)[-1]


def tag_tokens(text: str) -> list[tuple[int, int, str]]:
    """Scan XML tags without treating > inside quoted attributes as a terminator."""
    result = []
    position = 0
    while True:
        start = text.find("<", position)
        if start < 0:
            return result
        if text.startswith("<!--", start):
            end = text.find("-->", start + 4)
            if end < 0:
                raise ValueError("Unterminated XML comment")
            end += 3
        elif text.startswith("<![CDATA[", start):
            end = text.find("]]>", start + 9)
            if end < 0:
                raise ValueError("Unterminated CDATA")
            end += 3
        elif text.startswith("<?", start):
            end = text.find("?>", start + 2)
            if end < 0:
                raise ValueError("Unterminated processing instruction")
            end += 2
        else:
            quote = None
            cursor = start + 1
            while cursor < len(text):
                char = text[cursor]
                if quote:
                    if char == quote:
                        quote = None
                elif char in {"\"", "'"}:
                    quote = char
                elif char == ">":
                    break
                cursor += 1
            if cursor >= len(text) or quote:
                raise ValueError("Unterminated XML tag/attribute quote")
            end = cursor + 1
        result.append((start, end, text[start:end]))
        position = end


def spans(text: str) -> list[dict[str, Any]]:
    """Return element character spans while retaining the original string."""
    stack: list[dict[str, Any]] = []
    result: list[dict[str, Any]] = []
    for start_offset, end_offset, token in tag_tokens(text):
        if token.startswith(("<!--", "<?", "<!")):
            continue
        closing = token.startswith("</")
        self_closing = token.rstrip().endswith("/>")
        name_match = re.match(r"</?\s*([^\s>/]+)", token)
        if not name_match:
            continue
        name = name_match.group(1)
        if closing:
            if not stack or stack[-1]["name"] != name:
                raise ValueError(f"Cannot locate safe edit spans near mismatched closing tag {name}")
            opened = stack.pop()
            result.append({**opened, "end": end_offset, "close_start": start_offset})
        else:
            id_match = ID_RE.search(token)
            item = {"name": name, "id": html.unescape(id_match.group(2)) if id_match else None, "start": start_offset, "open_end": end_offset, "open_start": start_offset}
            if self_closing:
                result.append({**item, "end": end_offset, "close_start": end_offset})
            else:
                stack.append(item)
    if stack:
        raise ValueError("Cannot locate safe edit spans in unbalanced SVG")
    return sorted(result, key=lambda item: (item["start"], item["end"]))


def by_id(text: str) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {}
    for item in spans(text):
        if item["id"]:
            result.setdefault(item["id"], []).append(item)
    return result


def resolve_target(text: str, target: str, prefix: str) -> dict[str, Any]:
    index = by_id(text)
    candidates = [target] if target in index else [key for key in index if key.startswith(prefix + target + ":")]
    if len(candidates) != 1 or len(index[candidates[0]]) != 1:
        raise ValueError(f"Target {target!r} is missing or ambiguous; use an exact unique SVG id")
    return index[candidates[0]][0]


def replace_attr(opening: str, name: str, value: Any, expected: str | None = None) -> tuple[str, str | None]:
    pattern = re.compile(rf"(\s{re.escape(name)}\s*=\s*)([\"'])(.*?)\2", re.DOTALL)
    matches = list(pattern.finditer(opening))
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one {name!r} attribute in target opening tag")
    old = html.unescape(matches[0].group(3))
    if expected is not None and old != expected:
        raise ValueError(f"Expected {name}={expected!r}, found {old!r}")
    encoded = html.escape(str(value), quote=True)
    return opening[:matches[0].start(3)] + encoded + opening[matches[0].end(3):], old


def insert_tag_attribute(tag: str, attribute: str, value: Any) -> str:
    insertion = f' {attribute}="{esc(value)}"'
    return tag[:-2] + insertion + "/>" if tag.endswith("/>") else tag[:-1] + insertion + ">"


def set_attribute(text: str, operation: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """Change one existing visual attribute on an arbitrary uniquely identified SVG element.

    This is a guarded primitive for source-preserving relation/data edits. Semantic
    consistency still requires separate sourced operations for labels and legends.
    """
    target = operation.get("target_id")
    attribute = operation.get("attribute")
    allowed = {"fill", "stroke", "stroke-width", "stroke-dasharray", "opacity", "marker-end", "marker-start"}
    if not isinstance(target, str) or not target or attribute not in allowed:
        raise ValueError(f"set_attribute requires an exact target_id and one allowed visual attribute: {sorted(allowed)}")
    for key in ("old", "new", "reason", "source_ref"):
        if key not in operation:
            raise ValueError(f"set_attribute requires {key}; old=null explicitly asserts attribute absence")
    index = by_id(text)
    candidates = index.get(target, [])
    if len(candidates) != 1:
        raise ValueError(f"Target {target!r} is missing or ambiguous; set_attribute does not infer prefixed IDs")
    item = candidates[0]
    opening = text[item["open_start"]:item["open_end"]]
    pattern = re.compile(rf"(\s{re.escape(attribute)}\s*=\s*)([\"'])(.*?)\2", re.DOTALL)
    matches = list(pattern.finditer(opening))
    if len(matches) > 1:
        raise ValueError(f"Target {target!r} contains duplicate {attribute!r} attributes")
    actual = html.unescape(matches[0].group(3)) if matches else None
    expected = operation["old"]
    if (expected is None and actual is not None) or (expected is not None and actual != str(expected)):
        raise ValueError(f"Old {attribute} mismatch for {target}: expected {expected!r}, found {actual!r}")
    new = operation["new"]
    if new is not None and not isinstance(new, (str, int, float)):
        raise ValueError("set_attribute new value must be a string, finite number, or null for removal")
    if isinstance(new, float) and not math.isfinite(new):
        raise ValueError("set_attribute numeric value must be finite")
    if matches:
        match = matches[0]
        if new is None:
            updated = opening[:match.start()] + opening[match.end():]
        else:
            updated = opening[:match.start(3)] + esc(new) + opening[match.end(3):]
    elif new is None:
        raise ValueError("Cannot remove an attribute already asserted absent; no edit applied")
    else:
        insertion = f' {attribute}="{esc(new)}"'
        updated = opening[:-2] + insertion + "/>" if opening.endswith("/>") else opening[:-1] + insertion + ">"
    edited = apply_replacements(text, [{"start": item["open_start"], "end": item["open_end"], "new": updated}])
    return edited, [{"target_id": target, "attribute": attribute, "span": [item["open_start"], item["open_end"]], "before": actual, "after": new, "description": "guarded visual attribute edit"}]


def apply_replacements(text: str, replacements: list[dict[str, Any]]) -> str:
    ordered = sorted(replacements, key=lambda item: item["start"], reverse=True)
    previous_start = len(text) + 1
    for replacement in ordered:
        if replacement["end"] > previous_start:
            raise ValueError("Refusing overlapping textual edits")
        previous_start = replacement["start"]
    for replacement in ordered:
        text = text[:replacement["start"]] + replacement["new"] + text[replacement["end"]:]
    return text


def _operation_target(operation: dict[str, Any]) -> str:
    target = operation.get("target_id", operation.get("target_edge_id", operation.get("target_entity_id")))
    if not isinstance(target, str) or not target:
        raise ValueError("Operation requires a nonempty target ID before editing")
    return target


def _resolve_original_operation_target(text: str, index: dict[str, list[dict[str, Any]]], operation: dict[str, Any], operation_type: str, aliases: dict[str, str]) -> tuple[dict[str, Any], str]:
    """Resolve every operation target against the archived original, including relation-renamed aliases."""
    target = _operation_target(operation)
    exact_only = operation_type == "set_attribute"
    candidates = index.get(target, [])
    if candidates:
        if len(candidates) != 1:
            raise ValueError(f"Target {target!r} is ambiguous in the original SVG")
        return candidates[0], target
    if target in aliases and aliases[target] in index and len(index[aliases[target]]) == 1:
        return index[aliases[target]][0], aliases[target]
    if not exact_only:
        prefix = "edge:" if operation_type == "set_relation" else "entity:"
        prefixed = [key for key in index if key.startswith(prefix + target + ":")]
        aliased = [key for key, original in aliases.items() if key.startswith(prefix + target + ":") and original in index]
        possible = sorted(set(prefixed + [aliases[key] for key in aliased]))
        if len(possible) == 1 and len(index[possible[0]]) == 1:
            return index[possible[0]][0], possible[0]
    raise ValueError(f"Target {target!r} is missing or ambiguous in the original SVG; no edit was started")


def derive_authorized_targets(text: str, operations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Derive original byte spans before editing, without trusting post-edit offsets.

    Operation targets authorize only their original element spans.  Relation edits
    also authorize the exact renderer legend/defs elements that set_relation may
    update.  Later references to a relation-renamed ID are aliases of the same
    original target rather than authorization for a new, unrelated element.
    """
    index = by_id(text)
    all_spans = spans(text)
    authorized: list[dict[str, Any]] = []
    aliases: dict[str, str] = {}
    byte_cache: dict[int, int] = {}

    def byte_offset(character_offset: int) -> int:
        if character_offset not in byte_cache:
            byte_cache[character_offset] = len(text[:character_offset].encode("utf-8"))
        return byte_cache[character_offset]

    def add(item: dict[str, Any], operation_index: int, operation_type: str, requested: str | None, scope: str, source: str) -> None:
        start, end = byte_offset(item["start"]), byte_offset(item["end"])
        target_id = item.get("id") or ("<defs>" if item.get("name") == "defs" else None)
        for existing in authorized:
            if existing["span"] == [start, end] and existing["target_id"] == target_id and existing["scope"] == scope:
                if operation_index not in existing["operation_indices"]:
                    existing["operation_indices"].append(operation_index)
                if operation_type not in existing["operation_types"]:
                    existing["operation_types"].append(operation_type)
                if requested and requested not in existing["requested_target_ids"]:
                    existing["requested_target_ids"].append(requested)
                return
        authorized.append({"target_id": target_id, "requested_target_ids": [requested] if requested else [], "operation_indices": [operation_index], "operation_types": [operation_type], "scope": scope, "source": source, "element": item.get("name"), "span": [start, end], "span_units": "zero-based UTF-8 byte offsets in source.original.svg; end exclusive", "original_opening_tag_span": [byte_offset(item["open_start"]), byte_offset(item["open_end"])]})

    for operation_index, operation in enumerate(operations):
        if not isinstance(operation, dict):
            raise ValueError(f"Operation {operation_index + 1} must be an object")
        operation_type = operation.get("type", operation.get("operation"))
        if operation_type not in {"replace_label", "set_relation", "set_data", "set_attribute"}:
            raise ValueError(f"Operation {operation_index + 1} has unsupported type: {operation_type}")
        requested = _operation_target(operation)
        item, original_id = _resolve_original_operation_target(text, index, operation, operation_type, aliases)
        scope = "shared_definition" if original_id.startswith(("legend:", "marker:")) else "instance"
        add(item, operation_index, operation_type, requested, scope, "operation target ID resolved before editing")
        if operation_type != "set_relation":
            continue
        # These are renderer-owned shared definitions, not instance targets.
        old_relation = operation.get("old_relation", operation.get("expected_relation"))
        new_relation = operation.get("relation")
        for relation in (old_relation, new_relation):
            if isinstance(relation, str):
                for legend in index.get(f"legend:relation:{relation}", []):
                    add(legend, operation_index, operation_type, None, "shared_definition", "renderer legend span required by set_relation")
        for layer in index.get("layer:legend", []):
            add(layer, operation_index, operation_type, None, "shared_definition", "renderer legend insertion/update container")
        # set_relation inserts into the first literal </defs>, matching the first
        # unnamespaced defs element found here.  Its whole original span is explicit.
        defs = next((candidate for candidate in all_spans if candidate.get("name") == "defs"), None)
        if defs is not None:
            add(defs, operation_index, operation_type, None, "shared_definition", "renderer defs insertion container required when marker is absent")
        if isinstance(new_relation, str):
            current = original_id.rsplit(":", 1)[-1]
            if original_id.startswith("edge:") and current:
                new_id = original_id[:-(len(current))] + new_relation
                aliases[new_id] = original_id
    return sorted(authorized, key=lambda item: (item["span"][0], item["span"][1], str(item["target_id"])))


def prove_byte_preservation(original: bytes, final: bytes, authorized_spans: list[dict[str, Any]]) -> dict[str, Any]:
    """Return an exact byte-diff proof; unauthorized hunks make the proof fail.

    SequenceMatcher opcodes are checked for complete coverage and exact equal-block
    equality.  Each non-equal original interval must be contained in an authorized
    original interval.  A pure insertion is a zero-length original position and is
    accepted only at a position inside (including the boundary of) an authorized
    element span.  The final byte sequence is reconstructed from the opcodes as an
    additional consistency check.
    """
    normalized: list[dict[str, Any]] = []
    for entry in authorized_spans:
        span = entry.get("span") if isinstance(entry, dict) else entry
        if not isinstance(span, (list, tuple)) or len(span) != 2:
            raise ValueError("Authorized spans must contain [start, end] byte offsets")
        start, end = int(span[0]), int(span[1])
        if start < 0 or end < start or end > len(original):
            raise ValueError(f"Invalid authorized original byte span {span!r}")
        normalized.append({"start": start, "end": end, "entry": entry})

    matcher = difflib.SequenceMatcher(a=original, b=final, autojunk=False)
    opcodes = matcher.get_opcodes()
    hunks: list[dict[str, Any]] = []
    reconstructed = bytearray()
    original_position = final_position = 0
    opcodes_valid = True
    for opcode_index, (tag, i1, i2, j1, j2) in enumerate(opcodes):
        if i1 != original_position or j1 != final_position:
            opcodes_valid = False
        original_position, final_position = i2, j2
        if tag == "equal":
            if original[i1:i2] != final[j1:j2]:
                opcodes_valid = False
            reconstructed.extend(final[j1:j2])
            continue
        containing = []
        for candidate in normalized:
            if i1 == i2:
                contained = candidate["start"] <= i1 <= candidate["end"]
            else:
                contained = candidate["start"] <= i1 and i2 <= candidate["end"]
            if contained:
                containing.append(candidate)
        reconstructed.extend(final[j1:j2])
        hunks.append({"opcode_index": opcode_index, "tag": tag, "original_range": [i1, i2], "final_range": [j1, j2], "original_length": i2 - i1, "final_length": j2 - j1, "authorized": bool(containing), "authorized_by": [{"target_id": candidate["entry"].get("target_id"), "scope": candidate["entry"].get("scope"), "span": [candidate["start"], candidate["end"]]} if isinstance(candidate["entry"], dict) else {"span": [candidate["start"], candidate["end"]]} for candidate in containing]})
    if original_position != len(original) or final_position != len(final) or bytes(reconstructed) != final:
        opcodes_valid = False
    unauthorized = [hunk for hunk in hunks if not hunk["authorized"]]
    unchanged = opcodes_valid and not unauthorized
    return {"status": "success" if unchanged else "failed", "method": "exact UTF-8 byte opcodes from difflib.SequenceMatcher(autojunk=False); complete opcode coverage, equal-byte and reconstruction checks, and containment of every non-equal original interval in a pre-edit authorized byte span", "original_sha256": sha_bytes(original), "final_sha256": sha_bytes(final), "original_size_bytes": len(original), "final_size_bytes": len(final), "original": {"sha256": sha_bytes(original), "size_bytes": len(original), "archive": "source.original.svg"}, "final": {"sha256": sha_bytes(final), "size_bytes": len(final)}, "authorized_target_ids": sorted({str(entry.get("target_id")) for entry in authorized_spans if isinstance(entry, dict) and entry.get("target_id")}), "authorized_spans": authorized_spans, "diff_opcode_count": len(opcodes), "diff_hunks": hunks, "unauthorized_diff_hunks": unauthorized, "opcode_coverage_and_reconstruction_valid": opcodes_valid, "unchanged_outside_spans": unchanged, "insertion_rule": "For tag=insert, the zero-length original position must lie within an authorized original element span (boundaries included); no unrelated insertion is accepted.", "limitations": ["This proves byte containment relative to the derived authorization, not scientific correctness or whether the requested new value is semantically appropriate.", "Authorization spans are derived from original IDs before edits; legend/defs spans are explicitly marked shared_definition."]}


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def marker_svg(relation: str, config: dict[str, Any]) -> str:
    marker = str(config.get("marker", "arrow")).lower()
    if marker == "none":
        return ""
    color = esc(config.get("color", "#333333"))
    mid = esc(f"marker:{relation}:{marker}")
    if marker in {"t-bar", "tbar", "bar"}:
        shape = f'<path d="M 10 0 L 10 12" stroke="{color}" stroke-width="2" fill="none"/>'
    elif marker in {"circle", "dot"}:
        shape = f'<circle cx="8" cy="6" r="3.5" fill="{color}"/>'
    elif marker == "question":
        shape = f'<text x="5" y="10" font-size="12" font-weight="bold" fill="{color}">?</text>'
    elif marker == "diamond":
        shape = f'<polygon points="8,0 12,6 8,12 4,6" fill="{color}" stroke="{color}" stroke-width="1"/>'
    elif marker == "arrow":
        shape = f'<path d="M 0 0 L 12 6 L 0 12 z" fill="{color}"/>'
    else:
        raise ValueError(f"Relation {relation} has unsupported marker: {marker}")
    return f'<marker id="{mid}" markerWidth="12" markerHeight="12" refX="10" refY="6" orient="auto" markerUnits="strokeWidth" viewBox="0 0 12 12">{shape}</marker>'


def resolved_relation_config(style: dict[str, Any], relation: str, evidence: str, modifier: Any = None) -> dict[str, Any]:
    return registry_relation_style(relation, evidence, modifier, style)


def legend_svg(relation: str, config: dict[str, Any], x: float, y: float, evidence: list[str] | None = None) -> str:
    marker = str(config.get("marker", "arrow")).lower()
    color, width = esc(config.get("color", "#333333")), esc(config.get("width", 2))
    evidence = evidence or ["direct"]
    label = esc(f"{config.get('label', relation)} [{', '.join(evidence)}]")
    marker_attribute = "" if marker == "none" else f' marker-end="url(#marker:{esc(relation)}:{esc(marker)})"'
    dash = config.get("relation_dash")
    dash_attribute = "" if dash is None else f' stroke-dasharray="{esc(dash)}"'
    line = f'<line class="legend-relation-line" x1="{x}" y1="{y}" x2="{x + 62}" y2="{y}" stroke="{color}" stroke-width="{width}"{dash_attribute}{marker_attribute} data-relation-style="{esc(compact({**config, "dash": dash}))}"/>'
    text = f'<text x="{x + 76}" y="{y + 5}" font-size="12">{label}</text>'
    return f'<g id="legend:relation:{esc(relation)}" class="legend-relation" data-relation="{esc(relation)}" data-evidence="{esc(compact(evidence))}">{line}{text}</g>'


def inspect_svg(text: str, source: Path) -> dict[str, Any]:
    root = parse_well_formed(text)
    index = by_id(text)
    layers = sorted(key for key in index if key.startswith("layer:"))
    entities = sorted(key for key in index if key.startswith("entity:"))
    edges = sorted(key for key in index if key.startswith("edge:"))
    legends = sorted(key for key in index if key.startswith("legend:"))
    texts = [{"text": "".join(node.itertext()), "attributes": dict(node.attrib)} for node in root.iter() if local_name(node.tag) == "text"]
    return {"source": str(source), "sha256": sha_bytes(source.read_bytes()), "root": local_name(root.tag), "layers": layers, "entity_ids": entities, "edge_ids": edges, "legend_ids": legends, "all_ids": sorted(index), "text": texts}


def replace_label(text: str, operation: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    target = operation.get("target_id")
    if not isinstance(target, str) or not target:
        raise ValueError("replace_label requires target_id")
    for key in ("old_text", "new_text", "reason", "source_ref"):
        if key not in operation:
            raise ValueError(f"replace_label requires {key}")
    if not isinstance(operation["old_text"], str) or not isinstance(operation["new_text"], str):
        raise ValueError("replace_label old_text and new_text must be strings")
    item = resolve_target(text, target, "entity:")
    body = text[item["start"]:item["end"]]
    text_matches = list(re.finditer(r"<text\b[^>]*>(.*?)</text>", body, re.DOTALL))
    candidates: list[dict[str, Any]] = []
    for match in text_matches:
        inner = match.group(1)
        nested = "<" in inner
        try:
            node = ET.fromstring(match.group(0))
        except ET.ParseError:
            continue
        descendants = list(node.iter())[1:]
        if nested and (not descendants or any(local_name(child.tag) != "tspan" for child in descendants)):
            continue
        actual = "".join(node.itertext())
        candidates.append({"match": match, "actual": actual, "nested": nested})
    matches = [candidate for candidate in candidates if candidate["actual"] == operation["old_text"]]
    if len(matches) != 1:
        if len(candidates) == 1 and not matches:
            raise ValueError(f"Old label mismatch: expected {operation['old_text']!r}, found {candidates[0]['actual']!r}")
        raise ValueError("Label edit requires exactly one target SVG text element whose plain or nested-tspan content collectively matches old_text; no match or ambiguous matches are refused")
    selected = matches[0]
    match = selected["match"]
    actual = selected["actual"]
    start = item["start"] + match.start(1)
    end = item["start"] + match.end(1)
    nested = selected["nested"]
    description = "nested label inner content; tspan markup intentionally replaced" if nested else "label text inner span"
    replacement = {"start": start, "end": end, "new": esc(operation["new_text"]), "description": description}
    change = {"target_id": item["id"], "span": [start, end], "before": actual, "after": operation["new_text"], "description": description, "nested_label_markup_replaced": nested}
    return apply_replacements(text, [replacement]), [change]


def update_legend(text: str, old: str, new: str, config: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    index = by_id(text)
    old_id, new_id = f"legend:relation:{old}", f"legend:relation:{new}"
    old_used = any(key.startswith("edge:") and key.endswith(":" + old) for key in index)
    new_item = index.get(new_id, [])
    evidence_values: set[str] = set()
    for key, items in index.items():
        if not key.startswith("edge:") or not key.endswith(":" + new):
            continue
        opening = text[items[0]["open_start"]:items[0]["open_end"]]
        match = re.search(r'\sdata-evidence\s*=\s*(["\'])(.*?)\1', opening)
        evidence_values.add(html.unescape(match.group(2)) if match else "direct")
    evidence = sorted(evidence_values) or ["direct"]
    if len(new_item) > 1:
        raise ValueError(f"Ambiguous existing legend item {new_id}")
    if old_used:
        if not new_item:
            layer = index.get("layer:legend", [])
            if len(layer) != 1:
                raise ValueError("Cannot insert required relation legend without a unique legend layer")
            existing = [index[key][0] for key in index if key.startswith("legend:relation:")]
            x, y = 32.0, 52.0
            if existing:
                opening = text[existing[-1]["start"]:existing[-1]["open_end"]]
                del opening
                body = text[existing[-1]["start"]:existing[-1]["end"]]
                line = re.search(r'<line\b[^>]*\bx1="([0-9.]+)"[^>]*\by1="([0-9.]+)"', body)
                if line:
                    x = float(line.group(1))
                    y = max(float(line.group(2)) for key in index if key.startswith("legend:relation:") for line2 in [re.search(r'<line\b[^>]*\by1="([0-9.]+)"', text[index[key][0]["start"]:index[key][0]["end"]])] if line2) + 48
            insertion = legend_svg(new, config, x, y, evidence)
            point = layer[0]["close_start"]
            return apply_replacements(text, [{"start": point, "end": point, "new": insertion}]), [{"target_id": new_id, "span": [point, point], "before": None, "after": "inserted legend item"}]
        return text, []
    if not new_item:
        if old_id not in index or len(index[old_id]) != 1:
            raise ValueError("Relation marker change would leave the auto-generated legend inconsistent")
        item = index[old_id][0]
        body = text[item["start"]:item["end"]]
        line = re.search(r'<line\b[^>]*\bx1="([0-9.]+)"[^>]*\by1="([0-9.]+)"', body)
        if not line:
            raise ValueError("Cannot safely preserve legend position during relation edit")
        new_legend = legend_svg(new, config, float(line.group(1)), float(line.group(2)), evidence)
        replacement = {"start": item["start"], "end": item["end"], "new": new_legend}
        return apply_replacements(text, [replacement]), [{"target_id": old_id, "span": [item["start"], item["end"]], "before": old_id, "after": new_id}]
    # New legend exists and old relation is no longer used: remove only the obsolete legend element.
    if old_id in index:
        item = index[old_id][0]
        return apply_replacements(text, [{"start": item["start"], "end": item["end"], "new": ""}]), [{"target_id": old_id, "span": [item["start"], item["end"]], "before": old_id, "after": None}]
    return text, []


def set_relation(text: str, operation: dict[str, Any], style: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    target = operation.get("target_id", operation.get("target_edge_id"))
    relation = operation.get("relation")
    expected = operation.get("old_relation", operation.get("expected_relation"))
    if not isinstance(target, str) or relation not in RELATIONS:
        raise ValueError("set_relation requires a target edge id and a known relation")
    if not isinstance(expected, str):
        raise ValueError("set_relation requires old_relation (or expected_relation) to prevent unintended edits")
    for key in ("reason", "source_ref"):
        if key not in operation:
            raise ValueError(f"set_relation requires {key}")
    item = resolve_target(text, target, "edge:")
    current = item["id"].rsplit(":", 1)[-1]
    if current != expected:
        raise ValueError(f"Old relation mismatch: expected {expected}, found {current}")
    if relation == current:
        raise ValueError("Requested relation equals the existing relation; no edit applied")
    config = style.get("relations", {}).get(relation)
    if not isinstance(config, dict):
        raise ValueError(f"Style does not define requested relation {relation}")
    opening = text[item["open_start"]:item["open_end"]]
    edge_identifier = item["id"][len("edge:"):].rsplit(":", 1)[0]
    opening, _ = replace_attr(opening, "id", f"edge:{edge_identifier}:{relation}", item["id"])
    opening, _ = replace_attr(opening, "data-relation", relation, current)
    if "condition" in operation:
        condition = operation["condition"]
        if condition is not None and not isinstance(condition, str):
            raise ValueError("set_relation condition must be a string or null")
        condition_pattern = re.compile(r'\sdata-condition\s*=\s*(["\'])(.*?)\1', re.DOTALL)
        condition_matches = list(condition_pattern.finditer(opening))
        if condition_matches:
            if condition is None:
                match = condition_matches[0]
                opening = opening[:match.start()] + opening[match.end():]
            else:
                opening, _ = replace_attr(opening, "data-condition", condition)
        elif condition is not None:
            opening = insert_tag_attribute(opening, "data-condition", condition)
    replacements = [{"start": item["open_start"], "end": item["open_end"], "new": opening, "description": "edge identity, relation, and optional condition attributes"}]
    body = text[item["start"]:item["end"]]
    paths = [match for match in re.finditer(r"<path\b[^>]*>", body) if re.search(r'class="edge-line"', match.group(0))]
    if len(paths) != 1:
        raise ValueError("Relation edit requires exactly one renderer-compatible path.edge-line")
    path_tag = paths[0].group(0)
    updated = path_tag
    updated, _ = replace_attr(updated, "stroke", config.get("color", "#333333"))
    updated, _ = replace_attr(updated, "stroke-width", config.get("width", 2))
    evidence_match = re.search(r'\sdata-evidence\s*=\s*(["\'])(.*?)\1', text[item["open_start"]:item["open_end"]])
    evidence = html.unescape(evidence_match.group(2)) if evidence_match else "direct"
    config = resolved_relation_config(style, relation, evidence, operation.get("modifier"))
    dash = config["dash"]
    if "stroke-dasharray" in updated:
        updated, _ = replace_attr(updated, "stroke-dasharray", dash if dash is not None else "none")
    elif dash is not None:
        updated = insert_tag_attribute(updated, "stroke-dasharray", dash)
    marker = str(config.get("marker", "arrow")).lower()
    if marker == "none":
        marker_pattern = re.compile(r'\smarker-end\s*=\s*(["\'])(.*?)\1', re.DOTALL)
        marker_matches = list(marker_pattern.finditer(updated))
        if len(marker_matches) > 1:
            raise ValueError("Relation edit found duplicate marker-end attributes")
        if marker_matches:
            match = marker_matches[0]
            updated = updated[:match.start()] + updated[match.end():]
    else:
        marker_reference = f"url(#marker:{relation}:{marker})"
        if re.search(r'\smarker-end\s*=', updated):
            updated, _ = replace_attr(updated, "marker-end", marker_reference)
        else:
            updated = insert_tag_attribute(updated, "marker-end", marker_reference)
    updated, _ = replace_attr(updated, "data-relation-style", compact(config))
    path_start = item["start"] + paths[0].start()
    replacements.append({"start": path_start, "end": path_start + len(path_tag), "new": updated, "description": "edge path style and marker"})
    labels = [match for match in re.finditer(r'<text\b[^>]*class="edge-label"[^>]*>(.*?)</text>', body, re.DOTALL)]
    if len(labels) != 1:
        raise ValueError("Relation edit requires exactly one plain edge label")
    if relation == "unknown":
        label = "?"
    elif relation == "uncertain":
        label = "? (uncertain)"
    else:
        label = str(config.get("abbreviation") or config.get("modification_abbreviation") or relation)
    previous_label = html.unescape(labels[0].group(1))
    previous_modifier = re.search(r"(\s+\([^)]*\))\s*$", previous_label)
    modification_relations = MODIFICATION_RELATIONS
    details: list[str] = []
    if operation.get("modifier") and relation in modification_relations:
        modifier = operation["modifier"]
        if isinstance(modifier, dict):
            for key in ("site", "residue", "modifier"):
                value = modifier.get(key)
                if isinstance(value, (str, int, float)) and not isinstance(value, bool) and str(value).strip():
                    details.append(str(value).strip())
        elif isinstance(modifier, (str, int, float)) and not isinstance(modifier, bool):
            details.append(str(modifier))
    condition = operation.get("condition")
    if condition is None:
        condition_match = re.search(r'\sdata-condition\s*=\s*(["\'])(.*?)\1', opening)
        condition = html.unescape(condition_match.group(2)) if condition_match else None
    if isinstance(condition, str) and condition.strip():
        details.append(f"if {condition.strip()}")
    feedback_match = re.search(r'\sdata-feedback\s*=\s*(["\'])(.*?)\1', opening)
    feedback = html.unescape(feedback_match.group(2)) if feedback_match else None
    if feedback in {"positive", "negative"}:
        details.append(f"{feedback} feedback")
    if details:
        label += " (" + "; ".join(dict.fromkeys(details)) + ")"
    elif previous_modifier and current in modification_relations and relation in modification_relations:
        label += previous_modifier.group(1)
    label_start = item["start"] + labels[0].start(1)
    replacements.append({"start": label_start, "end": item["start"] + labels[0].end(1), "new": esc(label), "description": "edge label text"})
    edited = apply_replacements(text, replacements)
    changes = [{"target_id": item["id"], "span": [r["start"], r["end"]], "description": r["description"]} for r in replacements]
    marker_id = f"marker:{relation}:{marker}"
    index = by_id(edited)
    if marker_id not in index:
        close = edited.find("</defs>")
        if close < 0:
            raise ValueError("Requested marker is absent and no unique defs container can accept it")
        insertion = marker_svg(relation, config)
        edited = apply_replacements(edited, [{"start": close, "end": close, "new": insertion}])
        changes.append({"target_id": marker_id, "span": [close, close], "before": None, "after": "inserted marker definition"})
    edited, legend_changes = update_legend(edited, current, relation, config)
    changes.extend(legend_changes)
    return edited, changes


def set_data(text: str, operation: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    target = operation.get("target_id", operation.get("target_entity_id"))
    encoding = canonical_encoding(operation.get("encoding"))
    if not isinstance(target, str) or encoding not in ENCODINGS:
        raise ValueError("set_data requires a target entity id and a known encoding")
    for key in ("old_value", "value", "reason", "source_ref"):
        if key not in operation:
            raise ValueError(f"set_data requires {key}; old_value is mandatory")
    index = by_id(text)
    is_edge = target.startswith("edge:") or any(key.startswith("edge:" + target + ":") for key in index)
    item = resolve_target(text, target, "edge:" if is_edge else "entity:")
    opening = text[item["open_start"]:item["open_end"]]
    pattern = re.compile(r'\sdata-mappings\s*=\s*(["\'])(.*?)\1', re.DOTALL)
    match = pattern.search(opening)
    if not match:
        raise ValueError("set_data requires renderer-compatible data-mappings metadata")
    mappings = json.loads(html.unescape(match.group(2)))
    original_mappings = copy.deepcopy(mappings)
    candidates = [entry for entry in mappings if entry.get("encoding") == encoding and (not operation.get("mapping_id") or entry.get("id") == operation["mapping_id"])]
    if len(candidates) != 1:
        raise ValueError("Data mapping is missing or ambiguous; supply mapping_id")
    record = candidates[0]
    if record.get("value") != operation["old_value"]:
        raise ValueError(f"Old data value mismatch: expected {operation['old_value']!r}, found {record.get('value')!r}")
    if "visual_value" not in operation and "visual_attributes" not in operation:
        raise ValueError("set_data requires visual_value or explicit visual_attributes so data and drawing cannot diverge")
    if "visual_value" in operation:
        if "old_visual_value" not in operation:
            raise ValueError("set_data visual_value requires old_visual_value to guard the actual drawing state")
        if record.get("visual_value") != operation["old_visual_value"]:
            raise ValueError(f"Old visual value mismatch: expected {operation['old_visual_value']!r}, found {record.get('visual_value')!r}")
    record["value"] = operation["value"]
    if "visual_value" in operation:
        record["visual_value"] = operation["visual_value"]
    if "normalized" in operation:
        record["normalized"] = operation["normalized"]
    updated_opening, _ = replace_attr(opening, "data-mappings", compact(mappings), compact(original_mappings))
    replacements = [{"start": item["open_start"], "end": item["open_end"], "new": updated_opening, "description": "entity data-mappings value"}]
    body = text[item["start"]:item["end"]]
    target_class = "edge-line" if is_edge else "entity-shape"
    shape_match = re.search(rf"<(?:rect|ellipse|circle|polygon|path)\b[^>]*\bclass=\"{target_class}\"[^>]*>", body)
    if not shape_match:
        candidates_shape = [m for m in re.finditer(r"<(?:rect|ellipse|circle|polygon|path)\b[^>]*>", body) if re.search(rf'class="{target_class}"', m.group(0))]
        if len(candidates_shape) != 1:
            raise ValueError(f"set_data requires one renderer-compatible {target_class}")
        shape_match = candidates_shape[0]
    shape = shape_match.group(0)
    updated_shape = shape
    if "visual_value" in operation:
        attribute = {"fill": "fill", "stroke": "stroke" if isinstance(operation["visual_value"], str) else "stroke-width", "stroke_width": "stroke-width", "opacity": "opacity", "shape": "data-shape"}.get(encoding)
        if encoding == "size":
            raise ValueError("Size edits require explicit visual_attributes including expected old values")
        if is_edge and encoding in {"fill", "size", "shape"}:
            raise ValueError(f"Encoding {encoding} is not applicable to an edge-line edit")
        if encoding == "shape":
            parsed_shape = ET.fromstring(shape)
            if parsed_shape.get("data-shape") != str(operation["old_visual_value"]):
                raise ValueError("Old shape does not match the actual entity-shape data-shape")
            bounds = element_bounds(parsed_shape)
            if bounds is None:
                raise ValueError("Cannot safely derive actual geometry for shape edit")
            box = {"x": bounds[0], "y": bounds[1], "width": bounds[2] - bounds[0], "height": bounds[3] - bounds[1]}
            updated_shape = renderer_shape_svg({"kind": "other"}, box, {}, {"shape": operation["visual_value"], "fill": parsed_shape.get("fill"), "stroke": parsed_shape.get("stroke"), "stroke-width": parsed_shape.get("stroke-width"), "stroke-dasharray": parsed_shape.get("stroke-dasharray"), "opacity": parsed_shape.get("opacity")})
        elif encoding == "label":
            label_matches = [match for match in re.finditer(r"<text\b[^>]*>(.*?)</text>", body, re.DOTALL) if html.unescape(re.sub(r"<[^>]+>", "", match.group(1))) == str(operation["old_visual_value"])]
            if len(label_matches) != 1:
                raise ValueError("Label data edit requires one text element matching old_visual_value")
            match = label_matches[0]
            replacements.append({"start": item["start"] + match.start(1), "end": item["start"] + match.end(1), "new": esc(operation["visual_value"]), "description": "entity data-mapped live label"})
        elif encoding in {"marker", "line_style"}:
            if not is_edge:
                raise ValueError("marker/line_style data edits require an edge target")
            if encoding == "line_style":
                old_dash = LINE_STYLES.get(str(operation["old_visual_value"]), "INVALID")
                new_dash = LINE_STYLES.get(str(operation["visual_value"]), "INVALID")
                if old_dash == "INVALID" or new_dash == "INVALID":
                    raise ValueError("line_style old/new values must be solid/dashed/dotted")
                updated_shape, _ = replace_attr(updated_shape, "stroke-dasharray", new_dash or "none", old_dash or "none")
            else:
                relation = item["id"].rsplit(":", 1)[-1]
                old_marker = str(operation["old_visual_value"]).lower()
                new_marker = str(operation["visual_value"]).lower()
                old_url = None if old_marker == "none" else f"url(#marker:{relation}:{old_marker})"
                new_url = None if new_marker == "none" else f"url(#marker:{relation}:{new_marker})"
                if new_url and f'id="marker:{relation}:{new_marker}"' not in text:
                    raise ValueError("Requested marker definition is absent; refusing an unrenderable marker edit")
                if old_url is None:
                    if new_url is None:
                        raise ValueError("No marker change requested")
                    updated_shape = insert_tag_attribute(updated_shape, "marker-end", new_url)
                elif new_url is None:
                    updated_shape, _ = replace_attr(updated_shape, "marker-end", "", old_url)
                    updated_shape = re.sub(r'\smarker-end=""', "", updated_shape)
                else:
                    updated_shape, _ = replace_attr(updated_shape, "marker-end", new_url, old_url)
        elif attribute is not None:
            updated_shape, _ = replace_attr(updated_shape, str(attribute), operation["visual_value"], str(operation["old_visual_value"]))
        else:
            raise ValueError(f"Unsupported entity data encoding {encoding}")
    visual_attributes = operation.get("visual_attributes", {})
    if not isinstance(visual_attributes, dict):
        raise ValueError("visual_attributes must be an object")
    for name, change in visual_attributes.items():
        if not re.match(r"^[A-Za-z_:][-A-Za-z0-9_:.]*$", name) or not isinstance(change, dict) or "old" not in change or "new" not in change:
            raise ValueError("Each visual_attributes entry must be {old, new} with a safe attribute name")
        updated_shape, _ = replace_attr(updated_shape, name, change["new"], str(change["old"]))
    shape_start = item["start"] + shape_match.start()
    replacements.append({"start": shape_start, "end": shape_start + len(shape), "new": updated_shape, "description": "entity visual encoding"})
    edited = apply_replacements(text, replacements)
    return edited, [{"target_id": item["id"], "mapping_id": record.get("id"), "span": [r["start"], r["end"]], "description": r["description"], "before": operation["old_value"], "after": operation["value"]} for r in replacements]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Inspect SVG IDs/text or apply minimal exact-span edits while preserving all unrelated bytes.")
    subparsers = parser.add_subparsers(dest="mode", required=True)
    inspect_parser = subparsers.add_parser("inspect", help="Write layers, IDs, and editable text inventory as JSON")
    inspect_parser.add_argument("--source", required=True, help="Existing SVG to inspect")
    inspect_parser.add_argument("--output", help="Optional inspection JSON path; stdout is always emitted")
    apply_parser = subparsers.add_parser("apply", help="Apply replace_label, set_relation, set_data, and guarded set_attribute operations atomically")
    apply_parser.add_argument("--source", required=True, help="Existing SVG; set_relation/set_data additionally require renderer-compatible metadata")
    apply_parser.add_argument("--operations", required=True, help="UTF-8 JSON file containing a list or {operations: [...]} object")
    apply_parser.add_argument("--style", required=True, help="Shared style JSON used for relation markers, labels, and line styles")
    apply_parser.add_argument("--output", required=True, help="Directory for source.original.svg, mechanism.svg, edit-map.json, change-records.json, and byte-preservation.json")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    source = Path(args.source).expanduser().resolve()
    if args.mode == "inspect":
        try:
            text = source.read_text(encoding="utf-8")
            report = inspect_svg(text, source)
            rendered = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
            if args.output:
                inspection_output = Path(args.output).expanduser().resolve()
                if inspection_output == source:
                    raise ValueError("Inspection output must not overwrite the input SVG")
                atomic_text(inspection_output, rendered)
            sys.stdout.write(rendered)
            return 0
        except Exception as exc:
            print(f"ERROR: SVG inspection failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
    output = Path(args.output).expanduser().resolve()
    original_bytes = b""
    proof_report: dict[str, Any] | None = None
    mechanism_path = (output / "mechanism.svg").resolve()
    archive_path = (output / "source.original.svg").resolve()
    reserved_outputs = {mechanism_path, archive_path} | {(output / name).resolve() for name in ("edit-map.json", "change-records.json", "byte-preservation.json")}
    if source in reserved_outputs:
        print("ERROR: SVG edit failed: output paths must not overwrite the input SVG; choose a different output directory or source", file=sys.stderr)
        return 1
    try:
        output.mkdir(parents=True, exist_ok=True)
        original_bytes = source.read_bytes()
        text = original_bytes.decode("utf-8")
        parse_well_formed(text)
        # The archive is an exact byte copy, not a decode/re-encode or XML round trip.
        atomic_bytes(archive_path, original_bytes)
        loaded = load_json(Path(args.operations))
        operations = loaded.get("operations") if isinstance(loaded, dict) else loaded
        if not isinstance(operations, list) or not operations:
            raise ValueError("Operations JSON must be a nonempty list or an object with a nonempty operations list")
        # All authorization is fixed against original IDs and original byte offsets
        # before the first edit; post-edit text can never expand this authority.
        authorized = derive_authorized_targets(text, operations)
        style = load_json(Path(args.style))
        if not isinstance(style, dict):
            raise ValueError("Style must be a JSON object")
        edited = text
        records: list[dict[str, Any]] = []
        for index, operation in enumerate(operations):
            operation_type = operation.get("type", operation.get("operation"))
            before = edited
            if operation_type == "replace_label":
                edited, changes = replace_label(edited, operation)
            elif operation_type == "set_relation":
                edited, changes = set_relation(edited, operation, style)
            elif operation_type == "set_data":
                edited, changes = set_data(edited, operation)
            elif operation_type == "set_attribute":
                edited, changes = set_attribute(edited, operation)
            else:  # derive_authorized_targets normally catches this before editing.
                raise ValueError(f"Operation {index + 1} has unsupported type: {operation_type}")
            parse_well_formed(edited)
            for change in changes:
                change_id = str(change.get("target_id", ""))
                description = str(change.get("description", ""))
                shared = change_id.startswith(("legend:", "marker:")) or "legend" in description or "marker definition" in description
                change["scope"] = "shared_definition" if shared else "instance"
                change["span_coordinate_space"] = "intermediate Unicode character offsets for this operation; original authorization uses byte-preservation.json byte spans"
            bindings = [copy.deepcopy(entry) for entry in authorized if index in entry["operation_indices"]]
            records.append({"index": index, "operation": operation_type, "reason": operation.get("reason"), "source_ref": operation.get("source_ref"), "before_sha256": sha_bytes(before.encode("utf-8")), "after_sha256": sha_bytes(edited.encode("utf-8")), "authorized_original_targets": bindings, "changes": changes, "status": "applied"})
        result_bytes = edited.encode("utf-8")
        parse_well_formed(result_bytes.decode("utf-8"))
        proof_report = prove_byte_preservation(original_bytes, result_bytes, authorized)
        proof_report["generator_version"] = VERSION
        proof_report["source"] = str(source)
        proof_report["accepted_output"] = None
        if not proof_report["unchanged_outside_spans"]:
            proof_report["status"] = "failed"
            proof_report["error"] = "Unauthorized byte change detected; edited SVG rejected"
            atomic_json(output / "byte-preservation.json", proof_report)
            raise ValueError("Byte-preservation proof failed: at least one diff hunk is outside authorized original target/legend/defs spans")
        atomic_bytes(mechanism_path, result_bytes)
        if sha_bytes(mechanism_path.read_bytes()) != sha_bytes(result_bytes):
            raise IOError("Accepted SVG bytes changed while writing the output")
        proof_report["accepted_output"] = str(mechanism_path)
        edit_map = {"status": "success", "generator_version": VERSION, "source": str(source), "source_sha256": sha_bytes(original_bytes), "edited_sha256": sha_bytes(result_bytes), "operations_applied": len(records), "method": "ordered exact character spans; no XML pretty reserialization; final exact byte-opcode containment proof", "byte_preservation_proof": "byte-preservation.json", "unchanged_outside_spans": True, "limitations": ["replace_label intentionally replaces the matched text element's inner tspan markup when present.", "set_relation and set_data require renderer-compatible SVG; arbitrary source-SVG relation/data edits are not supported.", "The proof establishes byte locality, not scientific correctness."], "changes": records}
        atomic_json(output / "edit-map.json", edit_map)
        atomic_json(output / "change-records.json", records)
        atomic_json(output / "byte-preservation.json", proof_report)
        print(f"Applied {len(records)} edit(s); byte-preservation proof passed; output: {mechanism_path}")
        return 0
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        try:
            output.mkdir(parents=True, exist_ok=True)
            if original_bytes and archive_path != source:
                atomic_bytes(archive_path, original_bytes)
            stale = output / "mechanism.svg"
            if stale.is_file() and stale.resolve() != source:
                stale.unlink()
            failure = {"status": "failed", "generator_version": VERSION, "source": str(source), "source_sha256": sha_bytes(original_bytes) if original_bytes else None, "edited_sha256": None, "error": message, "operations_applied": 0, "note": "No edited SVG was accepted; all operations are treated atomically."}
            atomic_json(output / "edit-map.json", failure)
            atomic_json(output / "change-records.json", [])
            if proof_report is None:
                proof_report = {"status": "failed", "generator_version": VERSION, "source": str(source), "original_sha256": sha_bytes(original_bytes) if original_bytes else None, "final_sha256": None, "original": {"sha256": sha_bytes(original_bytes) if original_bytes else None, "archive": "source.original.svg"}, "final": None, "authorized_target_ids": [], "authorized_spans": [], "diff_hunks": [], "unchanged_outside_spans": False, "method": "Proof not reached because validation/editing failed; no edited SVG accepted", "error": message}
            else:
                proof_report["status"] = "failed"
                proof_report["accepted_output"] = None
                proof_report["error"] = message
            atomic_json(output / "byte-preservation.json", proof_report)
        except Exception as secondary:
            print(f"ERROR: could not save edit failure records: {secondary}", file=sys.stderr)
        print(f"ERROR: SVG edit failed: {message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
