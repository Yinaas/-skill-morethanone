#!/usr/bin/env python3
"""Independently validate IR/SVG structure, legend semantics, geometry, and exports."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
from typing import Any
import xml.etree.ElementTree as ET

from ontology import (COMPARTMENTS, ENCODINGS, ENTITY_TYPES, MEMBRANES, MISSING_ALIASES, MODIFICATION_RELATIONS,
                      RELATIONS as RELATION_REGISTRY, canonical_encoding, edge_directed,
                      relation_style as registry_relation_style, schema_validation_errors,
                      semantic_errors, source_bound_errors)
from entity_registry import typography as entity_typography, visual_units

VERSION = "3.0.0"
RELATIONS = set(RELATION_REGISTRY)
KINDS = set(ENTITY_TYPES)
COMPARTMENT_KINDS = COMPARTMENTS
EVIDENCE_LEVELS = {"direct", "indirect", "uncertain"}
SHA256_HEX = re.compile(r"^[0-9a-fA-F]{64}$")
ENCODING_ALIASES = {"color": "fill", "line": "line_style", "dash": "line_style"}
SCALES = {"linear", "log", "symlog", "ordinal", "categorical", "identity"}
CONFIDENCE_LEVELS = {"high", "medium", "low", "unknown"}
DEFAULT_CONTINUOUS_COLORMAP = ["#2166ac", "#f7f7f7", "#b2182b"]
REQUIRED_LAYERS = {"layer:compartments", "layer:entities", "layer:edges", "layer:legend", "layer:annotations"}


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def local(name: str) -> str:
    return name.rsplit("}", 1)[-1]


def refs(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
        return value
    return []


def valid_locator(value: Any) -> bool:
    return isinstance(value, dict) and bool(value)


def finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def valid_confidence(value: Any) -> bool:
    if isinstance(value, str):
        return value in CONFIDENCE_LEVELS
    if not isinstance(value, dict) or set(value) - {"level", "basis", "reported_value"}:
        return False
    if value.get("level") not in CONFIDENCE_LEVELS or not isinstance(value.get("basis"), str) or not value["basis"].strip():
        return False
    reported = value.get("reported_value")
    return reported is None or isinstance(reported, str) or finite_number(reported)


def evidence_level(edge: dict[str, Any]) -> str:
    """Independent normalization of the directness alias to evidence."""
    return edge.get("evidence", edge.get("directness", "direct"))


def expected_relation_style(style: dict[str, Any], edge: dict[str, Any]) -> tuple[dict[str, Any], str, str | None, str | None]:
    relation = edge.get("relation")
    config = registry_relation_style(relation, evidence_level(edge), edge.get("modifier"), style)
    marker = str(config.get("marker", "")).lower()
    marker_url = None if marker == "none" else f"url(#marker:{relation}:{marker})"
    return config, marker, marker_url, config.get("dash")


def normalized_encoding(value: Any) -> Any:
    return canonical_encoding(value)


def category_key(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def color_stop(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value) is not None


def normalized_mapping(mapping: dict[str, Any]) -> dict[str, Any]:
    """Independent implementation of the renderer's documented mapping contract."""
    result = dict(mapping)
    mid = mapping.get("id", "<unknown>")
    raw_encoding = mapping.get("encoding")
    encoding = normalized_encoding(raw_encoding)
    if raw_encoding == "stroke_width" or (raw_encoding == "stroke" and isinstance(mapping.get("range"), list) and mapping.get("range") and all(finite_number(item) for item in mapping["range"])):
        encoding = "stroke_width"
    if encoding not in ENCODINGS:
        raise ValueError(f"data mapping {mid}: unknown encoding {raw_encoding!r}")
    result["encoding"] = encoding
    result["source_encoding"] = raw_encoding
    scale = mapping.get("scale")
    if scale not in SCALES:
        raise ValueError(f"data mapping {mid}: invalid scale {scale!r}")
    domain, values_range = mapping.get("domain"), mapping.get("range")
    if not isinstance(domain, list) or not domain:
        raise ValueError(f"data mapping {mid}: domain must be a nonempty array")
    if scale in {"categorical", "ordinal"}:
        if len({category_key(value) for value in domain}) != len(domain):
            raise ValueError(f"data mapping {mid}: categorical domain values must be unique")
        if not isinstance(values_range, list) or len(values_range) != len(domain):
            raise ValueError(f"data mapping {mid}: categorical range must match domain length")
        if encoding == "fill" and not all(color_stop(value) for value in values_range):
            raise ValueError(f"data mapping {mid}: categorical fill range must contain six-digit hex colors")
        if encoding in {"size", "opacity", "stroke_width"} and not all(finite_number(value) for value in values_range):
            raise ValueError(f"data mapping {mid}: categorical {encoding} range must contain finite numbers")
        if encoding == "stroke" and not all(color_stop(value) for value in values_range):
            raise ValueError(f"data mapping {mid}: categorical stroke range must contain colors")
    elif scale == "identity":
        if values_range is not None and (not isinstance(values_range, list) or not values_range):
            raise ValueError(f"data mapping {mid}: identity range, when supplied, must be nonempty")
    else:
        if len(domain) != 2 or not all(finite_number(value) for value in domain) or float(domain[0]) == float(domain[1]):
            raise ValueError(f"data mapping {mid}: continuous domain must contain two distinct finite numbers")
        if scale == "log" and any(float(value) <= 0 for value in domain):
            raise ValueError(f"data mapping {mid}: log domain endpoints must be positive")
        color_range = encoding == "fill" or (encoding == "stroke" and isinstance(values_range, list) and bool(values_range) and all(isinstance(value, str) for value in values_range))
        if color_range:
            if encoding == "stroke" and (not values_range or not all(color_stop(value) for value in values_range)):
                raise ValueError(f"data mapping {mid}: continuous stroke colors must be six-digit hex")
            if encoding == "fill" and values_range is not None and (not isinstance(values_range, list) or not values_range or not all(color_stop(value) for value in values_range)):
                raise ValueError(f"data mapping {mid}: continuous fill range must contain six-digit hex colors")
        elif not isinstance(values_range, list) or len(values_range) != 2 or not all(finite_number(value) for value in values_range):
            raise ValueError(f"data mapping {mid}: continuous {encoding} range must contain two finite numbers")
    if mapping.get("missing_value", "unknown") not in {"neutral", "hatched", "omit_encoding", "unknown", "default", "omit", "gray", "hatch", "error"}:
        raise ValueError(f"data mapping {mid}: invalid missing_value policy")
    return result


def resolved_color_stops(mapping: dict[str, Any], style: dict[str, Any]) -> list[str]:
    configured = mapping.get("range")
    stops = configured if isinstance(configured, list) and configured else style.get("data", {}).get("continuous_colormap", DEFAULT_CONTINUOUS_COLORMAP)
    if not isinstance(stops, list) or not stops or not all(color_stop(value) for value in stops):
        raise ValueError(f"data mapping {mapping.get('id', '<unknown>')}: no valid mapping.range or style.data.continuous_colormap stops")
    return list(stops)


def evidence_label(style: dict[str, Any], level: str) -> str:
    definition = style.get("evidence_definitions", {}).get(level, {})
    label = definition.get("label") if isinstance(definition, dict) else None
    if isinstance(label, str) and label.strip():
        return label
    if isinstance(label, dict):
        values = [str(label[key]).strip() for key in ("en", "zh") if isinstance(label.get(key), str) and label[key].strip()]
        if not values:
            values = [str(label[key]).strip() for key in sorted(label) if isinstance(label[key], str) and label[key].strip()]
        if values:
            return " / ".join(values)
    return f"{level} evidence"


class Report:
    def __init__(self) -> None:
        self.checks: list[dict[str, Any]] = []
        self.errors: list[dict[str, Any]] = []
        self.warnings: list[str] = []

    def check(self, name: str, condition: bool, detail: str, *, error: bool = True) -> bool:
        status = "passed" if condition else ("failed" if error else "warning")
        self.checks.append({"name": name, "status": status, "detail": detail})
        if not condition:
            if error:
                self.errors.append({"check": name, "message": detail})
            else:
                self.warnings.append(f"{name}: {detail}")
        return condition

    def failure(self, name: str, detail: str) -> None:
        self.check(name, False, detail)


def validate_ir(ir: Any, report: Report) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    entities: dict[str, dict[str, Any]] = {}
    edges: dict[str, dict[str, Any]] = {}
    mappings: dict[str, dict[str, Any]] = {}
    if not isinstance(ir, dict):
        report.failure("ir.root", "IR root must be a JSON object")
        return entities, edges, mappings
    required = ("case_id", "title", "species", "compartments", "entities", "edges", "data_mappings", "constraints", "sources", "uncertainty", "change_records")
    for key in required:
        report.check(f"ir.required.{key}", key in ir, f"Required top-level field {key} is present" if key in ir else f"Missing top-level field {key}")
    for key in ("compartments", "entities", "edges", "data_mappings", "constraints", "sources", "uncertainty", "change_records", "evidence_ledger"):
        if key in ir:
            report.check(f"ir.list.{key}", isinstance(ir[key], list), f"{key} must be a list")

    def entries(key: str) -> list[Any]:
        value = ir.get(key, [])
        return value if isinstance(value, list) else []

    report.check("ir.branch", ir.get("branch", "mechanism") == "mechanism", "Top-level branch, when present, must be mechanism")
    sources = {item.get("source_id", item.get("id")) for item in entries("sources") if isinstance(item, dict)}
    report.check("ir.sources.nonempty", bool(sources), "IR has named resolvable sources")
    for index, source in enumerate(entries("sources")):
        if not isinstance(source, dict):
            report.failure(f"ir.source.{index}", "Source must be an object")
            continue
        owner = f"ir.source.{source.get('source_id', index)}"
        report.check(f"{owner}.locator", valid_locator(source.get("locator")), f"{owner} locator must be a nonempty object")
        report.check(f"{owner}.quote", isinstance(source.get("quote"), str) and bool(source.get("quote", "").strip()), f"{owner} requires a nonempty verbatim quote")
    ledger: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(entries("evidence_ledger")):
        if not isinstance(item, dict):
            report.failure(f"ir.evidence_ledger.{index}", "Evidence ledger entry must be an object")
            continue
        key = item.get("key")
        owner = f"ir.evidence_ledger.{key or index}"
        valid_key = isinstance(key, str) and bool(key.strip()) and key not in ledger
        report.check(f"{owner}.key", valid_key, f"Evidence ledger key must be nonempty and unique: {key}")
        if valid_key:
            ledger[key] = item
        source = item.get("source")
        report.check(f"{owner}.source", isinstance(source, str) and bool(source.strip()) and source in sources, f"Evidence ledger {key or index} source must resolve to IR sources")
        report.check(f"{owner}.locator", valid_locator(item.get("locator")), f"Evidence ledger {key or index} requires a nonempty locator")
        report.check(f"{owner}.statement", isinstance(item.get("statement"), str) and bool(item.get("statement", "").strip()), f"Evidence ledger {key or index} requires a nonempty statement")
        report.check(f"{owner}.version", isinstance(item.get("version"), str) and bool(item.get("version", "").strip()), f"Evidence ledger {key or index} requires a nonempty version")
        digest = item.get("sha256")
        report.check(f"{owner}.sha256", isinstance(digest, str) and SHA256_HEX.fullmatch(digest) is not None, f"Evidence ledger {key or index} sha256 must be exactly 64 hexadecimal characters")
    compartment_defs: dict[str, dict[str, Any]] = {}
    for index, compartment in enumerate(entries("compartments")):
        if not isinstance(compartment, dict):
            report.failure(f"ir.compartment.{index}", "Compartment must be an object")
            continue
        cid = compartment.get("id")
        if not isinstance(cid, str) or not cid or cid in compartment_defs:
            report.failure(f"ir.compartment.{index}.id", f"Missing or duplicate compartment id: {cid}")
        else:
            compartment_defs[cid] = compartment
        if not isinstance(compartment.get("label"), str) or not compartment.get("label"):
            report.failure(f"ir.compartment.{cid}.label", "Compartment requires a label")
        report.check(f"ir.compartment.{cid}.kind", compartment.get("kind") in COMPARTMENT_KINDS, f"Compartment {cid} has an invalid semantic kind")
    compartments = set(compartment_defs)

    def check_provenance(owner: str, item: dict[str, Any], confidence_required: bool) -> None:
        # Ledger references are additive audit metadata, never a quote-check bypass.
        references = refs(item.get("source_ref"))
        has_references = report.check(f"{owner}.source_ref", bool(references), f"{owner} must have a source_ref object or nonempty list")
        if has_references:
            for index, ref in enumerate(references):
                report.check(f"{owner}.source_ref.{index}.resolvable", ref.get("source_id") in sources, f"{owner} reference source_id={ref.get('source_id')} must resolve to IR sources")
                report.check(f"{owner}.source_ref.{index}.locator", valid_locator(ref.get("locator")), f"{owner} reference locator must be a nonempty object")
                report.check(f"{owner}.source_ref.{index}.quote", isinstance(ref.get("quote"), str) and bool(ref.get("quote", "").strip()), f"{owner} reference requires a nonempty verbatim quote")
        evidence_refs: list[Any] = []
        if "evidence_ref" in item:
            value = item["evidence_ref"]
            report.check(f"{owner}.evidence_ref", isinstance(value, str) and bool(value.strip()), f"{owner} evidence_ref must be a nonempty ledger key")
            evidence_refs.append(value)
        if "evidence_refs" in item:
            values = item["evidence_refs"]
            valid = isinstance(values, list) and bool(values) and all(isinstance(value, str) and bool(value.strip()) for value in values)
            report.check(f"{owner}.evidence_refs", valid, f"{owner} evidence_refs must be a nonempty list of ledger keys")
            if valid:
                report.check(f"{owner}.evidence_refs.unique", len(set(values)) == len(values), f"{owner} evidence_refs must not contain duplicates")
                evidence_refs.extend(values)
        for index, value in enumerate(evidence_refs):
            if isinstance(value, str):
                report.check(f"{owner}.evidence_key.{index}", value in ledger, f"{owner} evidence key does not resolve to evidence_ledger: {value}")
        if confidence_required:
            confidence = item.get("confidence")
            report.check(f"{owner}.confidence", valid_confidence(confidence), f"{owner} confidence must be high/medium/low/unknown or an object with level, basis, and optional reported_value")

    def check_membrane(entity: dict[str, Any], eid: str) -> None:
        spanning = entity.get("membrane_spanning") is True
        if "membrane_spanning" in entity:
            report.check(f"ir.entity.{eid}.membrane_spanning_type", isinstance(entity["membrane_spanning"], bool), f"Entity {eid} membrane_spanning must be boolean")
        if spanning:
            report.check(f"ir.entity.{eid}.membrane_contract", "spans" in entity and "membrane" in entity, f"Membrane-spanning entity {eid} requires spans and membrane")
        if "spans" in entity:
            spans = entity["spans"]
            valid = isinstance(spans, list) and len(spans) == 2 and all(isinstance(cid, str) and bool(cid) for cid in spans) and len(set(spans)) == 2
            report.check(f"ir.entity.{eid}.spans", valid, f"Entity {eid} spans must contain exactly two distinct compartment IDs")
            if valid:
                for cid in spans:
                    definition = compartment_defs.get(cid)
                    report.check(f"ir.entity.{eid}.span.{cid}.reference", definition is not None, f"Entity {eid} span compartment does not resolve: {cid}")
                    if definition is not None:
                        report.check(f"ir.entity.{eid}.span.{cid}.kind", definition.get("kind") not in MEMBRANES | {"unknown"}, f"Entity {eid} span {cid} must be a known non-membrane compartment")
        if "membrane" in entity:
            membrane = entity["membrane"]
            definition = compartment_defs.get(membrane) if isinstance(membrane, str) else None
            report.check(f"ir.entity.{eid}.membrane.reference", definition is not None, f"Entity {eid} membrane compartment does not resolve: {membrane}")
            if definition is not None:
                report.check(f"ir.entity.{eid}.membrane.kind", definition.get("kind") in MEMBRANES, f"Entity {eid} membrane compartment must have kind=membrane")
            if spanning and isinstance(entity.get("spans"), list):
                report.check(f"ir.entity.{eid}.membrane.distinct", membrane not in entity["spans"], f"Entity {eid} membrane must be distinct from its spans")

    for index, entity in enumerate(entries("entities")):
        if not isinstance(entity, dict):
            report.failure(f"ir.entity.{index}", "Entity must be an object")
            continue
        eid = entity.get("id")
        if not isinstance(eid, str) or not eid or eid in entities:
            report.failure(f"ir.entity.{index}.id", f"Missing or duplicate entity id: {eid}")
            continue
        entities[eid] = entity
        report.check(f"ir.entity.{eid}.label", isinstance(entity.get("label"), str) and bool(entity.get("label")), f"Entity {eid} requires a label")
        report.check(f"ir.entity.{eid}.kind", entity.get("kind") in KINDS, f"Entity {eid} kind is unknown: {entity.get('kind')}")
        report.check(f"ir.entity.{eid}.compartment", entity.get("compartment") in compartments, f"Entity {eid} compartment does not resolve: {entity.get('compartment')}")
        check_membrane(entity, eid)
        check_provenance(f"ir.entity.{eid}", entity, True)
    for index, edge in enumerate(entries("edges")):
        if not isinstance(edge, dict):
            report.failure(f"ir.edge.{index}", "Edge must be an object")
            continue
        eid = edge.get("id")
        if not isinstance(eid, str) or not eid or eid in edges:
            report.failure(f"ir.edge.{index}.id", f"Missing or duplicate edge id: {eid}")
            continue
        edges[eid] = edge
        report.check(f"ir.edge.{eid}.source", edge.get("source") in entities, f"Edge {eid} source endpoint does not resolve: {edge.get('source')}")
        report.check(f"ir.edge.{eid}.target", edge.get("target") in entities, f"Edge {eid} target endpoint does not resolve: {edge.get('target')}")
        report.check(f"ir.edge.{eid}.relation", edge.get("relation") in RELATIONS, f"Edge {eid} relation is unknown: {edge.get('relation')}")
        report.check(f"ir.edge.{eid}.evidence", "evidence" not in edge or edge["evidence"] in EVIDENCE_LEVELS, f"Edge {eid} evidence must be direct, indirect, or uncertain")
        report.check(f"ir.edge.{eid}.directness", "directness" not in edge or edge["directness"] in EVIDENCE_LEVELS, f"Edge {eid} directness must be direct, indirect, or uncertain")
        report.check(f"ir.edge.{eid}.evidence_alias", "evidence" not in edge or "directness" not in edge or edge["evidence"] == edge["directness"], f"Edge {eid} evidence and directness aliases must agree when both are present")
        report.check(f"ir.edge.{eid}.condition", "condition" not in edge or (isinstance(edge["condition"], str) and bool(edge["condition"].strip())), f"Edge {eid} condition must be a nonempty string")
        report.check(f"ir.edge.{eid}.feedback", edge.get("feedback") in {None, "positive", "negative"}, f"Edge {eid} feedback must be positive, negative, or null")
        if edge.get("relation") in {"transport", "translocation", "secretion", "endocytosis"}:
            modifier = edge.get("modifier") if isinstance(edge.get("modifier"), dict) else {}
            source_entity = entities.get(edge.get("source"), {})
            target_entity = entities.get(edge.get("target"), {})
            distinct_nodes = bool(source_entity and target_entity and source_entity.get("compartment") in compartments and target_entity.get("compartment") in compartments and source_entity.get("compartment") != target_entity.get("compartment"))
            from_to = modifier.get("from"), modifier.get("to")
            explicit_transition = all(isinstance(value, str) and value in compartments for value in from_to) and from_to[0] != from_to[1]
            transported_entity = modifier.get("transported_entity")
            transported_ok = isinstance(transported_entity, str) and transported_entity in entities and transported_entity in {edge.get("source"), edge.get("target")}
            endpoints_match = bool(source_entity and target_entity and explicit_transition and source_entity.get("compartment") == from_to[0] and target_entity.get("compartment") == from_to[1])
            report.check(f"ir.edge.{eid}.compartment_transition", distinct_nodes and explicit_transition and transported_ok and endpoints_match, f"{edge.get('relation')} edge {eid} must connect distinct source/target compartment states, declare matching resolvable modifier.from/to, and identify transported_entity at one endpoint")
        check_provenance(f"ir.edge.{eid}", edge, True)
    for index, mapping in enumerate(entries("data_mappings")):
        if not isinstance(mapping, dict):
            report.failure(f"ir.data_mapping.{index}", "Data mapping must be an object")
            continue
        mid = mapping.get("id")
        if not isinstance(mid, str) or not mid or mid in mappings:
            report.failure(f"ir.data_mapping.{index}.id", f"Missing or duplicate mapping id: {mid}")
            continue
        mappings[mid] = mapping
        report.check(f"ir.data_mapping.{mid}.entity", (mapping.get("entity_id") in entities) ^ (mapping.get("edge_id") in edges), f"Mapping {mid} must resolve to exactly one entity or edge")
        report.check(f"ir.data_mapping.{mid}.encoding", normalized_encoding(mapping.get("encoding")) in ENCODINGS, f"Mapping {mid} encoding is unknown or unsupported: {mapping.get('encoding')}")
        report.check(f"ir.data_mapping.{mid}.column", isinstance(mapping.get("column"), str) and bool(mapping.get("column")), f"Mapping {mid} requires a source column")
        try:
            normalized_mapping(mapping)
            report.check(f"ir.data_mapping.{mid}.definition", True, f"Mapping {mid} scale/domain/range are well formed")
        except (ValueError, TypeError) as exc:
            report.failure(f"ir.data_mapping.{mid}.definition", str(exc))
        check_provenance(f"ir.data_mapping.{mid}", mapping, False)
    for message in semantic_errors(ir):
        report.failure("ir.semantic", message)
    return entities, edges, mappings

def number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def same_number(actual: Any, expected: Any) -> bool:
    a, b = number(actual), number(expected)
    return a is not None and b is not None and abs(a - b) < 1e-6


def normalize_dash(value: str | None) -> str | None:
    if value is None or value.strip().lower() in {"", "none"}:
        return None
    return " ".join(value.split())


def element_bounds(node: ET.Element) -> tuple[float, float, float, float] | None:
    """Read actual SVG geometry, not generator-supplied data-bbox metadata."""
    kind = local(node.tag)
    try:
        if kind == "rect":
            x, y = float(node.get("x", 0)), float(node.get("y", 0))
            width, height = float(node.get("width", "")), float(node.get("height", ""))
            return x, y, x + width, y + height
        if kind == "ellipse":
            cx, cy = float(node.get("cx", "")), float(node.get("cy", ""))
            rx, ry = float(node.get("rx", "")), float(node.get("ry", ""))
            return cx - rx, cy - ry, cx + rx, cy + ry
        if kind == "circle":
            cx, cy, radius = float(node.get("cx", "")), float(node.get("cy", "")), float(node.get("r", ""))
            return cx - radius, cy - radius, cx + radius, cy + radius
        if kind in {"polygon", "polyline"}:
            values = [float(value) for value in re.split(r"[\s,]+", node.get("points", "").strip()) if value]
            if len(values) >= 4 and len(values) % 2 == 0:
                xs, ys = values[0::2], values[1::2]
                return min(xs), min(ys), max(xs), max(ys)
    except (TypeError, ValueError):
        return None
    return None


def rectangles_intersect(first: tuple[float, float, float, float], second: tuple[float, float, float, float]) -> bool:
    """Require positive two-dimensional overlap, not mere edge contact."""
    return min(first[2], second[2]) > max(first[0], second[0]) and min(first[3], second[3]) > max(first[1], second[1])


def direct_child(node: ET.Element, name: str) -> list[ET.Element]:
    return [child for child in list(node) if local(child.tag) == name]


def color_mix(colors: list[str], fraction: float) -> str:
    if not colors:
        raise ValueError("continuous_colormap is empty")
    if len(colors) == 1:
        return colors[0]
    parsed = []
    for color in colors:
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise ValueError(f"invalid continuous colormap color: {color}")
        parsed.append(tuple(int(color[index:index + 2], 16) for index in (1, 3, 5)))
    scaled = min(1.0, max(0.0, fraction)) * (len(colors) - 1)
    left = min(int(scaled), len(colors) - 2)
    local_fraction = scaled - left
    return "#" + "".join(f"{round(parsed[left][channel] + (parsed[left + 1][channel] - parsed[left][channel]) * local_fraction):02x}" for channel in range(3))


def expected_visual(entity: dict[str, Any], mapping: dict[str, Any], style: dict[str, Any]) -> Any:
    mapping = normalized_mapping(mapping)
    value = entity.get("data", {}).get(mapping.get("column"))
    if value is None:
        return None
    encoding, scale = mapping["encoding"], mapping["scale"]
    domain, values_range = mapping.get("domain"), mapping.get("range")
    if scale == "identity":
        if encoding == "fill" and not color_stop(value):
            raise ValueError("identity fill value must be a six-digit hex color")
        if encoding == "stroke" and not (color_stop(value) or finite_number(value)):
            raise ValueError("identity stroke value must be a six-digit hex color or finite width")
        if encoding in {"size", "opacity", "stroke_width"} and not finite_number(value):
            raise ValueError(f"identity {encoding} value must be finite")
        return value
    if scale in {"categorical", "ordinal"}:
        try:
            index = [category_key(item) for item in domain].index(category_key(value))
        except ValueError as exc:
            raise ValueError(f"value {value!r} is absent from categorical domain") from exc
        return values_range[index]
    try:
        numeric_value = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"continuous value must be numeric, got {value!r}") from exc
    if not math.isfinite(numeric_value):
        raise ValueError("continuous value must be finite")
    low, high = float(domain[0]), float(domain[1])
    if scale == "log" and numeric_value <= 0:
        raise ValueError("log mapping requires positive value/domain")
    transform = {"log": math.log, "symlog": math.asinh}.get(scale, lambda item: item)
    fraction = (transform(numeric_value) - transform(low)) / (transform(high) - transform(low))
    fraction = min(1.0, max(0.0, fraction))
    if encoding == "fill":
        return color_mix(resolved_color_stops(mapping, style), fraction)
    if encoding == "stroke" and all(isinstance(item, str) for item in values_range):
        return color_mix(list(values_range), fraction)
    return float(values_range[0]) + fraction * (float(values_range[1]) - float(values_range[0]))


def expected_edge_config(style: dict[str, Any], edge: dict[str, Any], mappings: dict[str, dict[str, Any]]) -> dict[str, Any]:
    config = registry_relation_style(edge["relation"], evidence_level(edge), edge.get("modifier"), style)
    for mapping in sorted((item for item in mappings.values() if item.get("edge_id") == edge.get("id")), key=lambda item: item["id"]):
        visual = expected_visual(edge, mapping, style)
        channel = normalized_encoding(mapping.get("encoding"))
        if visual is None:
            if channel == "stroke" and MISSING_ALIASES.get(mapping.get("missing_value", "unknown")) == "gray":
                config["color"] = "#BDBDBD"
            continue
        if channel == "stroke":
            config["color"] = visual
        elif channel == "stroke_width":
            config["width"] = visual
        elif channel == "opacity":
            config["opacity"] = visual
        elif channel == "marker":
            config["marker"] = str(visual).lower()
        elif channel == "line_style":
            config["line"] = visual
            config["dash"] = {"solid": None, "dotted": "1 4", "dashed": "6 4"}[visual]
        elif channel == "label":
            config["label_override"] = str(visual)
    return config


def validate_svgs(paths: list[Path], style: dict[str, Any], entities: dict[str, dict[str, Any]], edges: dict[str, dict[str, Any]], mappings: dict[str, dict[str, Any]], report: Report) -> None:
    def omitted_policy(mapping: dict[str, Any]) -> bool:
        return MISSING_ALIASES.get(mapping.get("missing_value", "unknown")) == "omit"
    omitted_entities = {mapping.get("entity_id") for mapping in mappings.values() if mapping.get("entity_id") in entities and omitted_policy(mapping) and entities[mapping["entity_id"]].get("data", {}).get(mapping.get("column")) is None}
    omitted_edges = {mapping.get("edge_id") for mapping in mappings.values() if mapping.get("edge_id") in edges and omitted_policy(mapping) and edges[mapping["edge_id"]].get("data", {}).get(mapping.get("column")) is None}
    omitted_edges |= {eid for eid, edge in edges.items() if edge.get("source") in omitted_entities or edge.get("target") in omitted_entities}
    entity_expected = {f"entity:{eid}:{entity.get('kind')}": eid for eid, entity in entities.items()}
    edge_expected = {f"edge:{eid}:{edge.get('relation')}": eid for eid, edge in edges.items()}
    drawn_entities: dict[str, list[tuple[Path, ET.Element]]] = {eid: [] for eid in entities}
    drawn_edges: dict[str, list[tuple[Path, ET.Element]]] = {eid: [] for eid in edges}
    all_known_relations = style.get("relations", {}) if isinstance(style, dict) else {}
    all_known_kinds = style.get("entity_kinds", {}) if isinstance(style, dict) else {}
    evidence_style = style.get("evidence", {}) if isinstance(style, dict) else {}
    for path in paths:
        # Legends are panel-local: repetitions across panels are required, not errors.
        legend_relations: dict[str, list[ET.Element]] = {}
        legend_evidence: dict[str, list[ET.Element]] = {}
        legend_data: dict[str, list[ET.Element]] = {}
        legend_kinds: dict[str, list[ET.Element]] = {}
        try:
            root = ET.parse(path).getroot()
        except (ET.ParseError, OSError) as exc:
            report.failure(f"svg.parse.{path.name}", f"SVG cannot be parsed: {exc}")
            continue
        report.check(f"svg.root.{path.name}", local(root.tag) == "svg", f"{path.name} root must be svg")
        id_nodes: dict[str, list[ET.Element]] = {}
        duplicates: set[str] = set()
        raster: list[str] = []
        for node in root.iter():
            node_id = node.get("id")
            if node_id:
                if node_id in id_nodes:
                    duplicates.add(node_id)
                id_nodes.setdefault(node_id, []).append(node)
            if local(node.tag) == "image":
                raster.append(node_id or "unidentified image")
            for key, value in node.attrib.items():
                if local(key) == "href" and value.startswith("data:image/"):
                    raster.append(node_id or "embedded data image")
        report.check(f"svg.unique_ids.{path.name}", not duplicates, f"Duplicate XML IDs in {path.name}: {sorted(duplicates)}" if duplicates else f"All XML IDs unique in {path.name}")
        layers = {key for key in id_nodes if key.startswith("layer:")}
        report.check(f"svg.layers.{path.name}", REQUIRED_LAYERS.issubset(layers), f"Missing required layers in {path.name}: {sorted(REQUIRED_LAYERS - layers)}" if not REQUIRED_LAYERS.issubset(layers) else f"Required layers present in {path.name}")
        report.check(f"svg.no_raster.{path.name}", not raster, f"Raster image content found in {path.name}: {raster}" if raster else f"No raster image elements in {path.name}")
        for svg_id, nodes in id_nodes.items():
            if svg_id.startswith("entity:"):
                if svg_id not in entity_expected:
                    report.failure(f"svg.entity.unmapped.{path.name}.{svg_id}", f"Drawn entity ID does not match an IR entity and kind: {svg_id}")
                    continue
                eid = entity_expected[svg_id]
                drawn_entities[eid].append((path, nodes[0]))
                node = nodes[0]
                try:
                    confidence_matches = json.loads(node.get("data-confidence", "")) == entities[eid].get("confidence")
                except json.JSONDecodeError:
                    confidence_matches = False
                report.check(f"svg.entity.confidence.{path.name}.{eid}", confidence_matches, f"Entity {eid} data-confidence must be JSON equal to the qualitative IR confidence")
                text_nodes = [child for child in node.iter() if local(child.tag) == "text"]
                labels = ["".join(child.itertext()) for child in text_nodes]
                expected_label = entities[eid].get("label")
                for candidate in mappings.values():
                    if candidate.get("entity_id") == eid and normalized_encoding(candidate.get("encoding")) == "label":
                        expected_label = str(expected_visual(entities[eid], candidate, style))
                report.check(f"svg.entity.text.{path.name}.{eid}", expected_label in labels, f"Entity {eid} source/data-mapped label must remain an editable SVG text element")
                matching = [child for child in text_nodes if "".join(child.itertext()) == expected_label]
                expected_type = entity_typography(entities[eid])
                report.check(f"svg.entity.typography.{path.name}.{eid}", bool(matching) and all((child.get("font-style") or "normal") == expected_type["font_style"] for child in matching), f"Entity {eid} typography must follow entity type/species without case-only gene inference")
                mappings_raw = node.get("data-mappings")
                applied: list[dict[str, Any]] = []
                if mappings_raw:
                    try:
                        decoded = json.loads(mappings_raw)
                        if isinstance(decoded, list):
                            applied = decoded
                        else:
                            raise ValueError("not a list")
                    except (json.JSONDecodeError, ValueError) as exc:
                        report.failure(f"svg.entity.data_mappings.{path.name}.{eid}", f"Invalid data-mappings metadata: {exc}")
                expected_mappings = [mapping for mapping in mappings.values() if mapping.get("entity_id") == eid]
                applied_ids = [entry.get("id") for entry in applied if isinstance(entry, dict)]
                report.check(f"svg.entity.mapping_set.{path.name}.{eid}", sorted(applied_ids) == sorted(mapping["id"] for mapping in expected_mappings), f"Entity {eid} drawn data mappings must exactly match IR mappings")
                for mapping in expected_mappings:
                    matching = [entry for entry in applied if isinstance(entry, dict) and entry.get("id") == mapping["id"]]
                    if matching:
                        entry = matching[0]
                        expected_value = entities[eid].get("data", {}).get(mapping.get("column"))
                        report.check(f"svg.mapping.value.{path.name}.{mapping['id']}", entry.get("value") == expected_value and entry.get("encoding") == normalized_encoding(mapping.get("encoding")) and entry.get("source_encoding") == mapping.get("encoding"), f"Mapping {mapping['id']} drawn value and normalized/source encoding must match entity data and IR")
                        shapes = [child for child in node.iter() if child.get("class") == "entity-shape"]
                        if expected_value is not None:
                            try:
                                visual = expected_visual(entities[eid], mapping, style)
                                metadata_matches = entry.get("visual_value") == visual or same_number(entry.get("visual_value"), visual)
                                encoding = normalized_encoding(mapping.get("encoding"))
                                if len(shapes) != 1:
                                    drawing_matches = False
                                elif encoding == "fill":
                                    drawing_matches = shapes[0].get("fill") == visual
                                elif encoding == "opacity":
                                    drawing_matches = same_number(shapes[0].get("opacity"), visual)
                                elif encoding == "stroke":
                                    drawing_matches = shapes[0].get("stroke") == visual if isinstance(visual, str) else same_number(shapes[0].get("stroke-width"), visual)
                                elif encoding == "stroke_width":
                                    drawing_matches = same_number(shapes[0].get("stroke-width"), visual)
                                elif encoding == "shape":
                                    drawing_matches = shapes[0].get("data-shape") == visual
                                elif encoding == "label":
                                    drawing_matches = any("".join(child.itertext()) == str(visual) for child in text_nodes)
                                elif encoding == "size":
                                    bounds = element_bounds(shapes[0])
                                    drawing_matches = bounds is not None and same_number(bounds[2] - bounds[0], visual)
                                else:
                                    drawing_matches = False
                                report.check(f"svg.mapping.visual.{path.name}.{mapping['id']}", metadata_matches and drawing_matches, f"Mapping {mapping['id']} encoded visual and actual SVG geometry/text must match its domain/range/scale")
                            except (ValueError, TypeError, KeyError, IndexError, ZeroDivisionError, json.JSONDecodeError) as exc:
                                report.failure(f"svg.mapping.visual.{path.name}.{mapping['id']}", f"Cannot verify mapping {mapping['id']} visual encoding: {exc}")
            elif svg_id.startswith("edge:"):
                if svg_id not in edge_expected:
                    report.failure(f"svg.edge.unmapped.{path.name}.{svg_id}", f"Drawn edge ID does not match IR edge and relation: {svg_id}")
                    continue
                eid = edge_expected[svg_id]
                drawn_edges[eid].append((path, nodes[0]))
                node, edge = nodes[0], edges[eid]
                try:
                    confidence_matches = json.loads(node.get("data-confidence", "")) == edge.get("confidence")
                except json.JSONDecodeError:
                    confidence_matches = False
                report.check(f"svg.edge.confidence.{path.name}.{eid}", confidence_matches, f"Edge {eid} data-confidence must be JSON equal to the qualitative IR confidence")
                relation = edge.get("relation")
                config = all_known_relations.get(relation)
                if not isinstance(config, dict):
                    report.failure(f"svg.edge.style_config.{eid}", f"Style does not define relation {relation}")
                    continue
                lines = [child for child in node.iter() if local(child.tag) in {"path", "line"} and child.get("class") == "edge-line"]
                if not report.check(f"svg.edge.line.{path.name}.{eid}", len(lines) == 1, f"Edge {eid} requires one edge-line path"):
                    continue
                line = lines[0]
                try:
                    config, marker, expected_marker, expected_dash = expected_relation_style(style, edge)
                    config = expected_edge_config(style, edge, mappings)
                    marker = str(config.get("marker", "")).lower()
                    expected_marker = None if marker == "none" else f"url(#marker:{relation}:{marker})"
                    expected_dash = config.get("dash")
                    style_matches = (
                        line.get("stroke") == config.get("color")
                        and same_number(line.get("stroke-width"), config.get("width", 2))
                        and normalize_dash(line.get("stroke-dasharray")) == normalize_dash(expected_dash)
                        and line.get("marker-end") == expected_marker
                        and (config.get("opacity") is None or same_number(line.get("opacity"), config.get("opacity")))
                    )
                    report.check(f"svg.edge.style.{path.name}.{eid}", style_matches, f"Edge {eid} line color, width, independent evidence/relation dash, and marker must exactly match style config")
                    if expected_marker is None:
                        report.check(f"svg.edge.marker_none.{path.name}.{eid}", "marker-end" not in line.attrib, f"Arrowless relation {relation} must omit marker-end")
                    else:
                        marker_id = expected_marker[len("url(#"):-1]
                        definitions = id_nodes.get(marker_id, [])
                        valid_definition = len(definitions) == 1 and local(definitions[0].tag) == "marker"
                        if valid_definition and marker == "diamond":
                            valid_definition = any(local(child.tag) == "polygon" for child in definitions[0].iter())
                        if valid_definition and marker == "question":
                            valid_definition = any(local(child.tag) == "text" and "?" in "".join(child.itertext()) for child in definitions[0].iter())
                        report.check(f"svg.edge.marker_def.{path.name}.{eid}", valid_definition, f"Edge {eid} marker definition must exist and implement {marker}")
                except ValueError as exc:
                    report.failure(f"svg.edge.style.{path.name}.{eid}", str(exc))
                report.check(f"svg.edge.endpoints.{path.name}.{eid}", node.get("data-source") == edge.get("source") and node.get("data-target") == edge.get("target"), f"Edge {eid} drawn endpoint metadata must match IR")
                report.check(f"svg.edge.evidence_alias.{path.name}.{eid}", node.get("data-evidence") == evidence_level(edge) and node.get("data-directness") == evidence_level(edge), f"Edge {eid} must normalize directness to evidence in rendered metadata")
                report.check(f"svg.edge.condition.{path.name}.{eid}", node.get("data-condition") == edge.get("condition"), f"Edge {eid} condition metadata must match IR")
                text_labels = ["".join(child.itertext()) for child in node.iter() if local(child.tag) == "text" and child.get("class") == "edge-label"]
                if relation in {"unknown", "uncertain"}:
                    report.check(f"svg.uncertainty.visible.{path.name}.{eid}", any("?" in value for value in text_labels) and (relation != "uncertain" or any("uncertain" in value for value in text_labels)), f"{relation} edge {eid} must have a visible question mark and uncertainty semantics")
                if config.get("label_override") is not None:
                    report.check(f"svg.edge.mapped_label.{path.name}.{eid}", text_labels == [config["label_override"]], f"Edge {eid} must use the actual data-mapped label")
                if relation in MODIFICATION_RELATIONS and config.get("label_override") is None:
                    abbreviation = config.get("abbreviation") or config.get("modification_abbreviation")
                    report.check(f"svg.modification.label.{path.name}.{eid}", any(isinstance(abbreviation, str) and value.startswith(abbreviation) for value in text_labels), f"Edge {eid} must use its configured concise modification label {abbreviation}")
                if relation in {"expression", "flow", "transport", "translocation", "secretion", "endocytosis"} and config.get("label_override") is None:
                    abbreviation = config.get("abbreviation")
                    report.check(f"svg.directional.label.{path.name}.{eid}", any(isinstance(abbreviation, str) and value.startswith(abbreviation) for value in text_labels), f"Edge {eid} must use configured distinguishable label {abbreviation}")
                if edge.get("feedback") in {"positive", "negative"} and config.get("label_override") is None:
                    expected_feedback = f"{edge['feedback']} feedback"
                    report.check(f"svg.feedback.visible.{path.name}.{eid}", any(expected_feedback in value for value in text_labels), f"Edge {eid} must visibly state {expected_feedback}")
                report.check(f"svg.edge.concise_label.{path.name}.{eid}", all("{" not in value and "}" not in value for value in text_labels), f"Edge {eid} label must not contain a Python/JSON modifier object representation")
            elif svg_id.startswith("legend:relation:"):
                relation = svg_id[len("legend:relation:"):]
                legend_relations.setdefault(relation, []).append(nodes[0])
            elif svg_id.startswith("legend:evidence:"):
                level = svg_id[len("legend:evidence:"):]
                legend_evidence.setdefault(level, []).append(nodes[0])
            elif svg_id.startswith("legend:data:"):
                mid = svg_id[len("legend:data:"):]
                legend_data.setdefault(mid, []).append(nodes[0])
            elif svg_id.startswith("legend:kind:"):
                kind = svg_id[len("legend:kind:"):]
                legend_kinds.setdefault(kind, []).append(nodes[0])
        # Independently compare actual glyph geometry with the three actual
        # compartment rectangles; metadata alone can never satisfy this contract.
        compartment_rectangles: dict[str, list[ET.Element]] = {}
        for rectangle in root.iter():
            cid = rectangle.get("data-compartment-id")
            if local(rectangle.tag) == "rect" and rectangle.get("class") == "compartment-band" and cid:
                compartment_rectangles.setdefault(cid, []).append(rectangle)
        membrane_rects = [node for node in root.iter() if node.get("data-band") == "membrane"]
        membrane_required = any(entity.get("membrane_spanning") is True and any(candidate == path for candidate, _ in drawn_entities[eid]) for eid, entity in entities.items())
        report.check(f"svg.membrane_band.{path.name}", bool(membrane_rects) or not membrane_required, f"{path.name} requires membrane geometry only when a membrane-spanning entity is declared")
        for svg_id, eid in ((key, value) for key, value in entity_expected.items()):
            for node in id_nodes.get(svg_id, []):
                entity = entities[eid]
                shapes = [child for child in node.iter() if child.get("class") == "entity-shape"]
                glyph_bounds = element_bounds(shapes[0]) if len(shapes) == 1 else None
                if entity.get("membrane_spanning") is True:
                    raw_references = list(entity.get("spans", [])) + [entity.get("membrane")] if isinstance(entity.get("spans"), list) else []
                    references = [cid for cid in raw_references if isinstance(cid, str)]
                    intersections: dict[str, bool] = {}
                    for cid in references:
                        rectangles = compartment_rectangles.get(cid, [])
                        compartment_bounds = element_bounds(rectangles[0]) if len(rectangles) == 1 else None
                        intersects = glyph_bounds is not None and compartment_bounds is not None and rectangles_intersect(glyph_bounds, compartment_bounds)
                        intersections[str(cid)] = intersects
                        report.check(f"svg.membrane_spanning.intersection.{path.name}.{eid}.{cid}", intersects, f"Membrane-spanning entity {eid} actual glyph rectangle must have positive 2-D intersection with actual compartment rectangle {cid}")
                    report.check(f"svg.membrane_spanning.geometry.{path.name}.{eid}", len(references) == 3 and len(set(references)) == 3 and len(intersections) == 3 and all(intersections.values()), f"Membrane-spanning entity {eid} must independently intersect both spans and its membrane")
                elif entity.get("membrane") is not None:
                    # Membrane association is not spanning: keep the glyph in the
                    # source-supported entity.compartment rather than moving it.
                    rectangles = compartment_rectangles.get(entity.get("compartment"), [])
                    compartment_bounds = element_bounds(rectangles[0]) if len(rectangles) == 1 else None
                    contained = glyph_bounds is not None and compartment_bounds is not None and glyph_bounds[0] >= compartment_bounds[0] and glyph_bounds[1] >= compartment_bounds[1] and glyph_bounds[2] <= compartment_bounds[2] and glyph_bounds[3] <= compartment_bounds[3]
                    report.check(f"svg.membrane_associated.source_side.{path.name}.{eid}", node.get("data-compartment") == entity.get("compartment") and contained, f"Non-spanning membrane-associated entity {eid} must remain in its declared source-supported compartment")
        canvas_width, canvas_height = number(root.get("width")), number(root.get("height"))
        current_shapes: dict[str, tuple[float, float, float, float]] = {}
        for eid, occurrences in drawn_entities.items():
            for candidate, group in occurrences:
                if candidate != path:
                    continue
                shapes = [child for child in group.iter() if child.get("class") == "entity-shape"]
                bounds = element_bounds(shapes[0]) if len(shapes) == 1 else None
                if bounds is not None:
                    current_shapes[eid] = bounds
                inside = bounds is not None and canvas_width is not None and canvas_height is not None and bounds[0] >= 0 and bounds[1] >= 0 and bounds[2] <= canvas_width and bounds[3] <= canvas_height
                report.check(f"svg.entity.canvas.{path.name}.{eid}", inside, f"Entity {eid} actual geometry must be nonnegative and inside the SVG canvas")
                entity = entities[eid]
                if entity.get("membrane_spanning") is not True:
                    rectangles = compartment_rectangles.get(entity.get("compartment"), [])
                    compartment_bounds = element_bounds(rectangles[0]) if len(rectangles) == 1 else None
                    contained = bounds is not None and compartment_bounds is not None and bounds[0] >= compartment_bounds[0] and bounds[1] >= compartment_bounds[1] and bounds[2] <= compartment_bounds[2] and bounds[3] <= compartment_bounds[3]
                    report.check(f"svg.entity.compartment_containment.{path.name}.{eid}", contained, f"Entity {eid} actual shape must be contained by its declared compartment band")
        for index, (first_id, first_bounds) in enumerate(sorted(current_shapes.items())):
            for second_id, second_bounds in sorted(current_shapes.items())[index + 1:]:
                report.check(f"svg.entity.no_overlap.{path.name}.{first_id}.{second_id}", not rectangles_intersect(first_bounds, second_bounds), f"Entity shapes {first_id} and {second_id} must not overlap in {path.name}")
        edge_label_boxes: list[tuple[str, tuple[float, float, float, float]]] = []
        for label_node in root.iter():
            if local(label_node.tag) != "text" or label_node.get("class") != "edge-label":
                continue
            x, y = number(label_node.get("x")), number(label_node.get("y"))
            size = number(label_node.get("font-size")) or 12.0
            label_text = "".join(label_node.itertext())
            half_width = max(9.0, visual_units(label_text) * size / 2)
            label_box = (x - half_width, y - size * 0.85, x + half_width, y + size * 0.25) if x is not None and y is not None else (0, 0, 0, 0)
            edge_label_boxes.append((label_text, label_box))
            inside_label = canvas_width is not None and canvas_height is not None and label_box[0] >= 0 and label_box[1] >= 0 and label_box[2] <= canvas_width and label_box[3] <= canvas_height
            report.check(f"svg.edge_label.canvas.{path.name}.{len(edge_label_boxes)}", inside_label, f"Edge label {label_text!r} actual estimated box must remain inside canvas")
            for eid, entity_box in current_shapes.items():
                report.check(f"svg.edge_label.entity_overlap.{path.name}.{len(edge_label_boxes)}.{eid}", not rectangles_intersect(label_box, entity_box), f"Edge label {label_text!r} must not cover entity {eid}")
        for index, (first_text, first_box) in enumerate(edge_label_boxes):
            for second_text, second_box in edge_label_boxes[index + 1:]:
                report.check(f"svg.edge_label.no_overlap.{path.name}.{index}", not rectangles_intersect(first_box, second_box), f"Edge labels must not overlap: {first_text!r} / {second_text!r}")
        report.check(f"svg.live_text.{path.name}", any(local(node.tag) == "text" and "".join(node.itertext()).strip() for node in root.iter()), f"{path.name} must retain live text")
        for node in root.iter():
            if local(node.tag) == "text" and node.get("class") in {"edge-label", "compartment-label"}:
                x, y = number(node.get("x")), number(node.get("y"))
                report.check(f"svg.text.canvas.{path.name}.{len(report.checks)}", x is not None and y is not None and canvas_width is not None and canvas_height is not None and 0 <= x <= canvas_width and 0 <= y <= canvas_height, "Text anchors must lie inside the actual canvas")
        panel_entity_ids = {eid for eid, occurrences in drawn_entities.items() if any(candidate == path for candidate, _ in occurrences)}
        panel_edge_ids = {eid for eid, occurrences in drawn_edges.items() if any(candidate == path for candidate, _ in occurrences)}
        expected_relations = {edges[eid].get("relation") for eid in panel_edge_ids}
        expected_evidence = {evidence_level(edges[eid]) for eid in panel_edge_ids}
        expected_data = {mid for mid, mapping in mappings.items() if mapping.get("entity_id") in panel_entity_ids or mapping.get("edge_id") in panel_edge_ids}
        expected_kinds = {entities[eid].get("kind") for eid in panel_entity_ids}
        report.check(f"legend.kind.exact_set.{path.name}", set(legend_kinds) == expected_kinds, f"{path.name} entity-kind legends {sorted(legend_kinds)} must exactly equal panel kinds {sorted(expected_kinds)}")
        for kind in sorted(set(legend_kinds) | expected_kinds):
            occurrences = legend_kinds.get(kind, [])
            report.check(f"legend.kind.count.{path.name}.{kind}", len(occurrences) == 1, f"Entity kind {kind} must occur exactly once in panel {path.name}")
            if len(occurrences) == 1 and kind in all_known_kinds:
                group = occurrences[0]
                shapes = [child for child in group.iter() if child.get("class") == "entity-shape"]
                config = all_known_kinds[kind]
                valid = len(shapes) == 1 and group.get("data-kind") == kind
                if len(shapes) == 1:
                    valid = valid and shapes[0].get("fill") == config.get("fill") and shapes[0].get("stroke") == config.get("stroke")
                report.check(f"legend.kind.style.{path.name}.{kind}", valid, f"Entity-kind legend {kind} in {path.name} must match the shared fill and stroke")
        report.check(f"legend.relation.exact_set.{path.name}", set(legend_relations) == expected_relations, f"{path.name} relation legends {sorted(legend_relations)} must exactly equal panel relations {sorted(expected_relations)}")
        report.check(f"legend.evidence.exact_set.{path.name}", set(legend_evidence) == expected_evidence, f"{path.name} evidence legends {sorted(legend_evidence)} must exactly equal panel evidence {sorted(expected_evidence)}")
        report.check(f"legend.data.exact_set.{path.name}", set(legend_data) == expected_data, f"{path.name} data legends {sorted(legend_data)} must exactly equal panel mappings {sorted(expected_data)}")
        for relation in sorted(set(legend_relations) | expected_relations):
            occurrences = legend_relations.get(relation, [])
            report.check(f"legend.relation.count.{path.name}.{relation}", len(occurrences) == 1, f"Relation {relation} must occur exactly once in panel {path.name}")
            config = all_known_relations.get(relation)
            if len(occurrences) != 1 or not isinstance(config, dict):
                continue
            group = occurrences[0]
            lines = [child for child in group.iter() if local(child.tag) == "line" and child.get("class") == "legend-relation-line"]
            valid = len(lines) == 1
            if valid:
                line = lines[0]
                try:
                    relation_edges = sorted((edges[eid] for eid in panel_edge_ids if edges[eid].get("relation") == relation), key=lambda edge: ({"direct": 0, "indirect": 1, "uncertain": 2}[evidence_level(edge)], not edge_directed(edge), edge["id"]))
                    representative = relation_edges[0]
                    expected_config = expected_edge_config(style, representative, mappings)
                    expected_marker = None if str(expected_config.get("marker", "")).lower() == "none" else f"url(#marker:{relation}:{expected_config['marker']})"
                    expected_dash = expected_config.get("dash")
                    valid = line.get("stroke") == expected_config.get("color") and same_number(line.get("stroke-width"), expected_config.get("width", 2)) and line.get("marker-end") == expected_marker and normalize_dash(line.get("stroke-dasharray")) == normalize_dash(expected_dash) and (expected_config.get("opacity") is None or same_number(line.get("opacity"), expected_config.get("opacity")))
                except ValueError:
                    valid = False
            labels = ["".join(child.itertext()) for child in group.iter() if local(child.tag) == "text"]
            valid = valid and any(str(config.get("label", relation)) in label for label in labels)
            relation_evidence = {evidence_level(edges[eid]) for eid in panel_edge_ids if edges[eid].get("relation") == relation}
            try:
                valid = valid and set(json.loads(group.get("data-evidence", ""))) == relation_evidence
            except (json.JSONDecodeError, TypeError):
                valid = False
            report.check(f"legend.relation.style.{path.name}.{relation}", valid, f"Legend relation {relation} in {path.name} must match style, label, and panel evidence set")
        for level in sorted(set(legend_evidence) | expected_evidence):
            occurrences = legend_evidence.get(level, [])
            report.check(f"legend.evidence.count.{path.name}.{level}", len(occurrences) == 1, f"Evidence {level} must occur exactly once in panel {path.name}")
            if len(occurrences) != 1:
                continue
            group = occurrences[0]
            lines = [child for child in group.iter() if local(child.tag) == "line" and child.get("class") == "legend-evidence-line"]
            expected_dash = evidence_style.get(level)
            valid = len(lines) == 1 and group.get("data-evidence") == level
            if len(lines) == 1:
                valid = valid and normalize_dash(lines[0].get("stroke-dasharray")) == normalize_dash(expected_dash)
            labels = ["".join(child.itertext()) for child in group.iter() if local(child.tag) == "text"]
            valid = valid and evidence_label(style, level) in labels
            try:
                valid = valid and json.loads(group.get("data-dash", "")) == expected_dash
            except (json.JSONDecodeError, TypeError):
                valid = False
            report.check(f"legend.evidence.style.{path.name}.{level}", valid, f"Evidence legend {level} in {path.name} must use the actual dash and configured definition label")
        for mid in sorted(set(legend_data) | expected_data):
            occurrences = legend_data.get(mid, [])
            report.check(f"legend.data.count.{path.name}.{mid}", len(occurrences) == 1, f"Data mapping {mid} must occur exactly once in panel {path.name}")
            if len(occurrences) != 1 or mid not in mappings:
                continue
            mapping = normalized_mapping(mappings[mid])
            group = occurrences[0]
            matches = group.get("data-entity-id") == mapping.get("entity_id") and group.get("data-encoding") == mapping.get("encoding") and group.get("data-source-encoding") == mapping.get("source_encoding") and group.get("data-column") == mapping.get("column")
            try:
                matches = matches and json.loads(group.get("data-domain", "null")) == mapping.get("domain") and json.loads(group.get("data-range", "null")) == mapping.get("range")
                recorded_stops = json.loads(group.get("data-resolved-stops", "null"))
            except json.JSONDecodeError:
                matches, recorded_stops = False, None
            matches = matches and group.get("data-scale") == mapping.get("scale") and group.get("data-units") == mapping.get("units")
            expected_stops = None
            if mapping.get("encoding") == "fill" and mapping.get("scale") != "identity":
                expected_stops = list(mapping["range"]) if mapping.get("scale") in {"categorical", "ordinal"} else resolved_color_stops(mapping, style)
                swatches = [child.get("fill") for child in group.iter() if local(child.tag) == "rect" and child.get("class") == "legend-data-swatch"]
                matches = matches and swatches == expected_stops
            matches = matches and recorded_stops == expected_stops
            if mapping.get("scale") in {"linear", "log", "symlog"}:
                try:
                    low, high = float(mapping["domain"][0]), float(mapping["domain"][1])
                    transform = {"log": math.log, "symlog": math.asinh}.get(mapping["scale"], lambda item: item)
                    inverse = {"log": math.exp, "symlog": math.sinh}.get(mapping["scale"], lambda item: item)
                    tick_count = int(style.get("data", {}).get("legend_ticks", 5))
                    expected_ticks = [f"{inverse(transform(low) + (transform(high) - transform(low)) * index / (tick_count - 1)):.4g}" for index in range(tick_count)] if tick_count > 1 else [f"{low:.4g}"]
                    ticks = ["".join(child.itertext()) for child in group.iter() if local(child.tag) == "text" and child.get("class") == "legend-data-tick"]
                    matches = matches and ticks == expected_ticks
                except (ValueError, TypeError, KeyError, IndexError):
                    matches = False
            report.check(f"legend.data.encoding.{path.name}.{mid}", matches, f"Data legend {mid} in {path.name} must match normalized encoding, domain/range, scale, units, resolved color stops, and numeric scale ticks")
    for eid in entities:
        count = len(drawn_entities[eid])
        expected_count = 0 if eid in omitted_entities else 1
        report.check(f"coverage.entity.{eid}", count == expected_count, f"IR entity {eid} appears {count} times across panels; expected {expected_count} after missing_value=omit")
    for eid in edges:
        count = len(drawn_edges[eid])
        expected_count = 0 if eid in omitted_edges else 1
        report.check(f"coverage.edge.{eid}", count == expected_count, f"IR edge {eid} appears {count} times across panels; expected {expected_count} after missing_value=omit")


def png_check(path: Path) -> tuple[bool, str, float | None]:
    try:
        data = path.read_bytes()
        if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) < 33:
            return False, "Invalid PNG signature or truncated IHDR", None
        width, height = struct.unpack(">II", data[16:24])
        if width <= 0 or height <= 0:
            return False, "Invalid PNG dimensions", None
        offset, dpi = 8, None
        while offset + 12 <= len(data):
            length = struct.unpack(">I", data[offset:offset + 4])[0]
            kind = data[offset + 4:offset + 8]
            payload = data[offset + 8:offset + 8 + length]
            if len(payload) != length:
                return False, "Truncated PNG chunk", dpi
            if kind == b"pHYs" and len(payload) == 9:
                x, y, unit = struct.unpack(">IIB", payload)
                if unit == 1:
                    dpi = min(x, y) * 0.0254
            offset += 12 + length
            if kind == b"IEND":
                break
        return True, f"PNG header/chunks readable ({width}x{height})", dpi
    except OSError as exc:
        return False, str(exc), None


def validate_exports(record_path: Path, report: Report, svg_paths: list[Path] | None = None) -> None:
    try:
        record = load_json(record_path)
    except Exception as exc:
        report.failure("export.record.parse", f"Cannot read export record: {exc}")
        return
    report.check("export.record.status", isinstance(record, dict) and record.get("status") == "success", "Export record status must be success")
    if not isinstance(record, dict):
        return
    exports = record.get("exports")
    if not isinstance(exports, list) or not exports:
        report.failure("export.record.entries", "Export record exports must be a nonempty list")
        return
    if svg_paths is not None:
        recorded_paths = [Path(item.get("svg", "")).resolve() for item in exports if isinstance(item, dict)]
        report.check("export.current_svg_set", len(recorded_paths) == len(set(recorded_paths)) and set(recorded_paths) == {path.resolve() for path in svg_paths}, "Export entries must bind one-to-one to exactly the current SVG set")
    for index, item in enumerate(exports):
        if not isinstance(item, dict):
            report.failure(f"export.entry.{index}", "Export entry must be an object")
            continue
        svg_path = Path(item.get("svg", "")).resolve()
        svg_name = Path(item.get("svg", str(index))).name
        report.check(f"export.status.{svg_name}", item.get("status") == "success", f"Export entry {svg_name} must be successful")
        report.check(f"export.current_svg_hash.{svg_name}", svg_path.is_file() and isinstance(item.get("svg_sha256"), str) and sha256(svg_path) == item.get("svg_sha256"), f"Export entry {svg_name} must match the current SVG bytes")
        outputs = item.get("outputs", {})
        if not isinstance(outputs, dict):
            report.failure(f"export.outputs.{svg_name}", "Export outputs must be an object")
            continue
        png = outputs.get("png", {})
        pdf = outputs.get("pdf", {})
        png_path = Path(png.get("path", "")) if isinstance(png, dict) else Path("")
        pdf_path = Path(pdf.get("path", "")) if isinstance(pdf, dict) else Path("")
        report.check(f"export.png.exists.{svg_name}", png_path.is_file(), f"PNG output does not exist: {png_path}")
        if png_path.is_file():
            openable, detail, dpi = png_check(png_path)
            report.check(f"export.png.openable.{svg_name}", openable, detail)
            report.check(f"export.png.dpi.{svg_name}", dpi is not None and dpi + 0.01 >= 300, f"PNG physical resolution must be >=300 dpi; observed {dpi}")
            try:
                png_width, png_height = struct.unpack(">II", png_path.read_bytes()[16:24])
                svg_root = ET.parse(svg_path).getroot()
                expected_width = int(round(float(svg_root.get("width")) / 96 * 300))
                expected_height = int(round(float(svg_root.get("height")) / 96 * 300))
            except Exception:
                expected_width = expected_height = None
            report.check(f"export.png.pixel_dimensions.{svg_name}", expected_width is not None and abs(png_width - expected_width) <= 1 and abs(png_height - expected_height) <= 1, f"PNG pixels must equal current SVG dimensions at 300 dpi; expected {expected_width}x{expected_height}")
            expected_hash = png.get("sha256") if isinstance(png, dict) else None
            if expected_hash:
                report.check(f"export.png.hash.{svg_name}", sha256(png_path) == expected_hash, f"PNG hash must match export record: {png_path}")
            expected_size = png.get("size") if isinstance(png, dict) else None
            if expected_size is not None:
                report.check(f"export.png.size.{svg_name}", png_path.stat().st_size == expected_size, f"PNG size must match final post-pHYs bytes: {png_path}")
        report.check(f"export.pdf.exists.{svg_name}", pdf_path.is_file(), f"PDF output does not exist: {pdf_path}")
        if pdf_path.is_file():
            try:
                data = pdf_path.read_bytes()
                basic = data.startswith(b"%PDF-") and b"%%EOF" in data[-2048:]
            except OSError:
                basic = False
            report.check(f"export.pdf.openable.{svg_name}", basic, f"PDF must have a valid header and nearby EOF marker: {pdf_path}")
            vector = pdf.get("checks", {}).get("vector_evidence", {}).get("likely_vector") is True if isinstance(pdf, dict) else False
            report.check(f"export.pdf.vector.{svg_name}", vector, f"Export record must contain positive vector path evidence for {pdf_path}")
            expected_hash = pdf.get("sha256") if isinstance(pdf, dict) else None
            if expected_hash:
                report.check(f"export.pdf.hash.{svg_name}", sha256(pdf_path) == expected_hash, f"PDF hash must match export record: {pdf_path}")
            try:
                text_run = subprocess.run(["pdftotext", str(pdf_path), "-"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False)
                extracted = text_run.stdout.decode("utf-8", errors="replace").strip()
                report.check(f"export.pdf.text_readback.{svg_name}", text_run.returncode == 0 and bool(extracted), "PDF text must be extractable and nonempty")
                font_run = subprocess.run(["pdffonts", str(pdf_path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False)
                font_lines = [line for line in font_run.stdout.decode("utf-8", errors="replace").splitlines()[2:] if line.strip()]
                embedded = bool(font_lines) and all(bool(re.search(r"\s+yes\s+(?:yes|no)\s+(?:yes|no)\s+\d+\s+\d+", line)) for line in font_lines)
                report.check(f"export.pdf.fonts_embedded.{svg_name}", font_run.returncode == 0 and embedded, "Every actual PDF font must be embedded; zero-font output is not accepted")
            except (OSError, subprocess.SubprocessError) as exc:
                report.failure(f"export.pdf.readback.{svg_name}", f"Poppler read-back unavailable/failed: {exc}")


def validate_edit_svgs(paths: list[Path], edit_map_path: Path | None, ir: dict[str, Any], report: Report) -> None:
    """Validate preservation evidence without imposing generator IDs on source SVG."""
    report.check("edit.single_svg", len(paths) == 1, "Source-preserving validation requires exactly one edited SVG")
    report.check("edit.map.supplied", edit_map_path is not None, "--mode edit requires --edit-map")
    if len(paths) != 1 or edit_map_path is None:
        return
    path = paths[0]
    try:
        edit_map = load_json(edit_map_path)
    except Exception as exc:
        report.failure("edit.map.parse", f"Cannot read edit map: {exc}")
        return
    if not isinstance(edit_map, dict):
        report.failure("edit.map.root", "Edit map must be an object")
        return
    report.check("edit.map.status", edit_map.get("status") == "success", "Edit map status must be success")
    try:
        edited_bytes = path.read_bytes()
        root = ET.fromstring(edited_bytes)
        report.check("edit.svg.parse", local(root.tag) == "svg", "Edited source must be a well-formed SVG")
    except Exception as exc:
        report.failure("edit.svg.parse", f"Cannot parse edited SVG: {exc}")
        return
    report.check("edit.final_hash", sha256(path) == edit_map.get("edited_sha256"), "Edited SVG hash must equal the edit-map final hash")
    original = path.parent / "source.original.svg"
    report.check("edit.original.exists", original.is_file(), "Original source backup must exist beside the edited SVG")
    original_root = None
    if original.is_file():
        report.check("edit.original.hash", sha256(original) == edit_map.get("source_sha256"), "Original backup hash must equal the edit-map source hash")
        try:
            original_root = ET.parse(original).getroot()
        except (ET.ParseError, OSError) as exc:
            report.failure("edit.original.parse", f"Original backup cannot be parsed: {exc}")
    ids: dict[str, list[ET.Element]] = {}
    for node in root.iter():
        if node.get("id"):
            ids.setdefault(node.get("id"), []).append(node)
    duplicates = sorted(key for key, values in ids.items() if len(values) != 1)
    report.check("edit.unique_ids", not duplicates, f"Edited SVG contains duplicate IDs: {duplicates}")
    texts = [node for node in root.iter() if local(node.tag) == "text"]
    report.check("edit.live_text", bool(texts), "Edited SVG must retain editable text")
    layers = sorted(key for key in ids if key.startswith("layer:"))
    report.check("edit.layers.inventory", True, f"Preserved source layers/IDs: {layers or 'no generator-style layer IDs; original structure retained'}")
    if original_root is not None:
        original_raster = sum(1 for node in original_root.iter() if local(node.tag) == "image")
        edited_raster = sum(1 for node in root.iter() if local(node.tag) == "image")
        report.check("edit.no_new_raster", edited_raster <= original_raster, "Source-preserving edit must not add raster image elements")
    records = edit_map.get("changes")
    report.check("edit.records.list", isinstance(records, list) and bool(records), "Edit map must contain applied change records")
    if not isinstance(records, list):
        return
    report.check("edit.records.count", edit_map.get("operations_applied") == len(records), "operations_applied must equal the number of change records")
    sources = {item.get("source_id") for item in ir.get("sources", []) if isinstance(item, dict)}
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            report.failure(f"edit.record.{index}", "Change record must be an object")
            continue
        report.check(f"edit.record.{index}.status", record.get("status") == "applied", "Each recorded operation must be applied")
        report.check(f"edit.record.{index}.reason", isinstance(record.get("reason"), str) and bool(record.get("reason", "").strip()), "Each edit requires a reason")
        references = refs(record.get("source_ref"))
        report.check(f"edit.record.{index}.source", bool(references) and all(ref.get("source_id") in sources and valid_locator(ref.get("locator")) and isinstance(ref.get("quote"), str) and bool(ref.get("quote", "").strip()) for ref in references), "Each edit requires a resolvable source_ref with locator and verbatim quote")
        if record.get("operation") == "replace_label":
            for change in record.get("changes", []):
                target = change.get("target_id") if isinstance(change, dict) else None
                expected_text = change.get("after") if isinstance(change, dict) else None
                targets = ids.get(target, [])
                report.check(f"edit.record.{index}.label_target", len(targets) == 1, f"Edited label target must remain uniquely addressable: {target}")
                if len(targets) == 1:
                    actual = "".join(targets[0].itertext())
                    report.check(f"edit.record.{index}.label_value", expected_text in actual, f"Edited label target {target} must contain the recorded new text")
        if record.get("operation") == "set_attribute":
            for change in record.get("changes", []):
                target = change.get("target_id") if isinstance(change, dict) else None
                attribute = change.get("attribute") if isinstance(change, dict) else None
                expected_value = change.get("after") if isinstance(change, dict) else None
                targets = ids.get(target, [])
                report.check(f"edit.record.{index}.attribute_target", len(targets) == 1, f"Edited attribute target must remain uniquely addressable: {target}")
                if len(targets) == 1:
                    actual_value = targets[0].get(attribute)
                    matches = actual_value is None if expected_value is None else actual_value == str(expected_value)
                    report.check(f"edit.record.{index}.attribute_value", matches, f"Edited attribute {target}/@{attribute} must equal the recorded new value")


def collect_svgs(values: list[str]) -> list[Path]:
    paths: list[Path] = []
    for value in values:
        path = Path(value).expanduser().resolve()
        if path.is_dir():
            paths.extend(sorted((item for item in path.glob("*.svg") if item.name != "source.original.svg"), key=lambda item: item.name))
        else:
            paths.append(path)
    unique: list[Path] = []
    seen: set[Path] = set()
    for path in paths:
        if path not in seen:
            unique.append(path)
            seen.add(path)
    return unique


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Independently check IR provenance/schema, layered SVG IDs/coverage/styles/legends/text/membrane geometry, and optional real exports. Structural checks do not claim scientific correctness.")
    parser.add_argument("--ir", required=True, help="Mechanism IR JSON")
    parser.add_argument("--svg", required=True, action="append", help="SVG path or panel directory; repeat for multiple inputs")
    parser.add_argument("--style", required=True, help="Shared style JSON used to independently compare edge and legend styles")
    parser.add_argument("--input", help="Actual input root for locator-aware evidence and source-cell read-back")
    parser.add_argument("--schema", help="Mechanism JSON Schema; defaults to packaged schema")
    parser.add_argument("--mode", choices=("generate", "edit"), default="generate", help="generate enforces IR/SVG IDs and legends; edit checks source-preservation evidence without imposing generator structure")
    parser.add_argument("--edit-map", help="Required with --mode edit: edit-map.json produced by edit_svg.py")
    parser.add_argument("--export-record", help="Optional export-record.json; existing PNG/PDF files and >=300dpi/vector evidence are checked")
    parser.add_argument("--output", required=True, help="Destination validation.json")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output = Path(args.output).expanduser().resolve()
    report = Report()
    paths: list[Path] = []
    try:
        ir = load_json(Path(args.ir))
        entities, edges, mappings = validate_ir(ir, report)
        if args.mode == "generate":
            schema_path = Path(args.schema).expanduser().resolve() if args.schema else Path(__file__).resolve().parents[1] / "schema" / "mechanism.schema.json"
            for message in schema_validation_errors(ir, schema_path):
                report.failure("ir.json_schema", message)
            if args.input:
                for message in source_bound_errors(ir, Path(args.input).expanduser().resolve()):
                    report.failure("source.readback", message)
        style = load_json(Path(args.style))
        report.check("style.object", isinstance(style, dict), "Style root must be an object")
        if not isinstance(style, dict):
            style = {}
        configured_relations = style.get("relations", {}) if isinstance(style.get("relations"), dict) else {}
        report.check("style.relations.canonical", set(configured_relations) == RELATIONS, f"Style relations must exactly cover all canonical types; missing={sorted(RELATIONS - set(configured_relations))}, extra={sorted(set(configured_relations) - RELATIONS)}")
        for relation in sorted(RELATIONS & set(configured_relations)):
            try:
                expected_relation_style(style, {"relation": relation, "evidence": "direct"})
                report.check(f"style.relation.{relation}", True, f"Relation {relation} marker and line semantics are supported")
            except ValueError as exc:
                report.failure(f"style.relation.{relation}", str(exc))
        paths = collect_svgs(args.svg)
        report.check("svg.inputs.nonempty", bool(paths), "At least one SVG/panel input is required")
        for path in paths:
            report.check(f"svg.exists.{path.name}", path.is_file(), f"SVG input does not exist: {path}")
        existing = [path for path in paths if path.is_file()]
        if existing:
            if args.mode == "edit":
                validate_edit_svgs(existing, Path(args.edit_map).expanduser().resolve() if args.edit_map else None, ir, report)
            else:
                if args.edit_map:
                    report.failure("mode.edit_map", "--edit-map is only valid with --mode edit")
                validate_svgs(existing, style, entities, edges, mappings, report)
        if args.export_record:
            validate_exports(Path(args.export_record).expanduser().resolve(), report, existing)
        status = "failed" if report.errors else "passed"
        result = {
            "status": status, "validator_version": VERSION, "ir": str(Path(args.ir).resolve()), "svg": [str(path) for path in paths],
            "style": str(Path(args.style).resolve()), "mode": args.mode, "edit_map": str(Path(args.edit_map).resolve()) if args.edit_map else None, "export_record": str(Path(args.export_record).resolve()) if args.export_record else None,
            "summary": {"checks": len(report.checks), "errors": len(report.errors), "warnings": len(report.warnings)},
            "checks": report.checks, "errors": report.errors, "warnings": report.warnings,
            "scope": "Structural, provenance-resolution, style-consistency, geometry, and file-format checks only; scientific correctness is not established.",
        }
        atomic_json(output, result)
        if report.errors:
            print(f"ERROR: validation failed with {len(report.errors)} error(s); see {output}", file=sys.stderr)
            return 1
        print(f"Validation passed {len(report.checks)} structural checks; report: {output}")
        return 0
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        report.failure("validation.runtime", message)
        try:
            atomic_json(output, {"status": "failed", "validator_version": VERSION, "summary": {"checks": len(report.checks), "errors": len(report.errors), "warnings": len(report.warnings)}, "checks": report.checks, "errors": report.errors, "warnings": report.warnings, "scope": "Validation did not complete; no scientific correctness claim is made."})
        except Exception as secondary:
            print(f"ERROR: could not write validation report: {secondary}", file=sys.stderr)
        print(f"ERROR: validation could not complete: {message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
