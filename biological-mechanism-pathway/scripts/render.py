#!/usr/bin/env python3
"""Render mechanism IR into deterministic, layered, editable SVG using stdlib only."""

from __future__ import annotations

import argparse
import copy
import hashlib
import html
import json
import math
import os
from pathlib import Path
import re
import sys
from typing import Any, Iterable

from ontology import (COMPARTMENTS, ENCODINGS, ENTITY_TYPES, LINE_STYLES, MEMBRANES, MISSING_ALIASES,
                      MODIFICATION_RELATIONS, RELATIONS as RELATION_REGISTRY, canonical_encoding,
                      edge_directed, relation_style as registry_relation_style, schema_validation_errors,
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
COMPARTMENT_RANK = {"extracellular": 0, "membrane": 1, "cytoplasm": 2, "nucleus": 3, "organelle": 4, "tissue": 5, "other": 6, "unknown": 7}
SAFE_ID = re.compile(r"^[A-Za-z0-9_.:-]+$")

DEFAULT_STYLE: dict[str, Any] = {
    "version": "1",
    "canvas": {"width": 1200, "margin": 32, "band_height": 180, "membrane_band_height": 32, "entity_width": 150, "entity_height": 54, "column_gap": 42, "row_gap": 38, "legend_width": 290, "max_entities_per_panel": 24},
    "fonts": {"stack": "Arial, Helvetica, sans-serif"},
    "colors": {"background": "#ffffff", "compartment": "#f7f9fb", "membrane": "#fff3cd", "text": "#17202a", "compartment_stroke": "#9aa5b1"},
    "entity_kinds": {},
    "relations": {
        "activation": {"label": "activation", "marker": "arrow", "line": "solid", "color": "#2374ab", "width": 2},
        "inhibition": {"label": "inhibition", "marker": "t-bar", "line": "solid", "color": "#c43c39", "width": 2},
        "binding": {"label": "binding", "marker": "none", "line": "solid", "color": "#555555", "width": 2},
        "association": {"label": "association", "marker": "none", "line": "dotted", "color": "#555555", "width": 2},
        "phosphorylation": {"label": "phosphorylation", "marker": "diamond", "line": "solid", "color": "#6a4c93", "width": 2, "abbreviation": "P"},
        "dephosphorylation": {"label": "dephosphorylation", "marker": "diamond", "line": "solid", "color": "#6a4c93", "width": 2, "abbreviation": "deP"},
        "ubiquitination": {"label": "ubiquitination", "marker": "diamond", "line": "solid", "color": "#6a4c93", "width": 2, "abbreviation": "Ub"},
        "acetylation": {"label": "acetylation", "marker": "diamond", "line": "solid", "color": "#6a4c93", "width": 2, "abbreviation": "Ac"},
        "modification": {"label": "modification", "marker": "diamond", "line": "solid", "color": "#6a4c93", "width": 2, "abbreviation": "M"},
        "recruitment": {"label": "recruitment", "marker": "none", "directed_marker": "arrow", "line": "solid", "color": "#2374ab", "width": 2},
        "translocation": {"label": "translocation", "marker": "arrow", "line": "solid", "color": "#21867a", "width": 2, "abbreviation": "Transloc"},
        "transport": {"label": "transport", "marker": "arrow", "line": "solid", "color": "#21867a", "width": 2, "abbreviation": "Transport"},
        "expression": {"label": "expression", "marker": "arrow", "line": "solid", "color": "#b2182b", "width": 2, "abbreviation": "Expr"},
        "flow": {"label": "flow", "marker": "arrow", "line": "solid", "color": "#2166ac", "width": 3, "abbreviation": "Flow"},
        "cleavage": {"label": "cleavage", "marker": "diamond", "line": "solid", "color": "#6a4c93", "width": 2, "abbreviation": "Clv"},
        "unknown": {"label": "unknown", "marker": "question", "line": "dashed", "color": "#6c757d", "width": 2, "abbreviation": "?"},
        "uncertain": {"label": "uncertain", "marker": "question", "line": "dashed", "color": "#6c757d", "width": 2, "abbreviation": "?"},
    },
    "evidence": {"direct": None, "indirect": "7 4", "uncertain": "3 3"},
    "data": {"continuous_colormap": ["#2166ac", "#f7f7f7", "#b2182b"], "legend_ticks": 5},
}
for _relation, _definition in RELATION_REGISTRY.items():
    DEFAULT_STYLE["relations"].setdefault(_relation, {key: copy.deepcopy(value) for key, value in _definition.items() if key in {"label", "marker", "line", "color", "width", "abbreviation"}})


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def atomic_json(path: Path, value: Any) -> None:
    atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def ref_list(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
        return value
    return []


def valid_locator(value: Any) -> bool:
    return isinstance(value, dict) and bool(value)


def valid_confidence(value: Any) -> bool:
    if isinstance(value, str):
        return value in CONFIDENCE_LEVELS
    if not isinstance(value, dict) or set(value) - {"level", "basis", "reported_value"}:
        return False
    if value.get("level") not in CONFIDENCE_LEVELS or not isinstance(value.get("basis"), str) or not value["basis"].strip():
        return False
    reported = value.get("reported_value")
    return reported is None or isinstance(reported, str) or (isinstance(reported, (int, float)) and not isinstance(reported, bool) and math.isfinite(reported))


def normalized_encoding(value: Any) -> Any:
    return canonical_encoding(value)


def category_key(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def color_stop(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value) is not None


def normalized_mapping(mapping: dict[str, Any]) -> dict[str, Any]:
    """Normalize schema aliases and reject unsupported/malformed visual channels."""
    result = copy.deepcopy(mapping)
    mid = mapping.get("id", "<unknown>")
    raw_encoding = mapping.get("encoding")
    encoding = normalized_encoding(raw_encoding)
    # V2 numeric stroke ranges are widths; V3 uses stroke_width explicitly.
    if raw_encoding == "stroke_width" or (raw_encoding == "stroke" and isinstance(mapping.get("range"), list) and mapping.get("range") and all(finite_number(item) for item in mapping["range"])):
        encoding = "stroke_width"
    if encoding not in ENCODINGS:
        raise ValueError(f"data mapping {mid}: unknown encoding {raw_encoding!r}")
    result["encoding"] = encoding
    result["source_encoding"] = raw_encoding
    scale = mapping.get("scale")
    if scale not in SCALES:
        raise ValueError(f"data mapping {mid}: scale must be one of {sorted(SCALES)}")
    domain, values_range = mapping.get("domain"), mapping.get("range")
    if not isinstance(domain, list) or not domain:
        raise ValueError(f"data mapping {mid}: domain must be a nonempty array")
    if scale in {"categorical", "ordinal"}:
        if len({category_key(value) for value in domain}) != len(domain):
            raise ValueError(f"data mapping {mid}: categorical domain values must be unique")
        if not isinstance(values_range, list) or len(values_range) != len(domain):
            raise ValueError(f"data mapping {mid}: categorical range must have exactly one output per domain value")
    elif scale == "identity":
        if values_range is not None and (not isinstance(values_range, list) or not values_range):
            raise ValueError(f"data mapping {mid}: identity range, when supplied, must be a nonempty array")
    else:
        if len(domain) != 2 or not all(finite_number(value) for value in domain) or float(domain[0]) == float(domain[1]):
            raise ValueError(f"data mapping {mid}: {scale} domain must contain two distinct finite numbers")
        if scale == "log" and any(float(value) <= 0 for value in domain):
            raise ValueError(f"data mapping {mid}: log domain endpoints must be positive")
        if encoding == "fill" or (encoding == "stroke" and isinstance(values_range, list) and values_range and all(isinstance(value, str) for value in values_range)):
            stops = values_range if values_range is not None else (DEFAULT_STYLE["data"]["continuous_colormap"] if encoding == "fill" else None)
            if not isinstance(stops, list) or not stops or not all(color_stop(value) for value in stops):
                raise ValueError(f"data mapping {mid}: continuous color range must contain six-digit hex color stops")
        elif not isinstance(values_range, list) or len(values_range) != 2 or not all(finite_number(value) for value in values_range):
            raise ValueError(f"data mapping {mid}: continuous {encoding} range must contain exactly two finite numbers")
    if scale in {"categorical", "ordinal"}:
        if encoding == "fill" and not all(color_stop(value) for value in values_range):
            raise ValueError(f"data mapping {mid}: categorical fill range must contain six-digit hex colors")
        if encoding in {"size", "opacity", "stroke_width"} and not all(finite_number(value) for value in values_range):
            raise ValueError(f"data mapping {mid}: categorical {encoding} range must contain finite numbers")
        if encoding == "stroke" and not all(color_stop(value) for value in values_range):
            raise ValueError(f"data mapping {mid}: categorical stroke range must contain six-digit hex colors")
        if encoding == "shape" and not all(str(value) in {"rect", "roundrect", "rounded", "rounded_rect", "ellipse", "oval", "diamond", "hexagon", "pentagon", "gene", "cell", "organelle", "receptor"} for value in values_range):
            raise ValueError(f"data mapping {mid}: categorical shape range contains an unsupported shape")
        if encoding == "line_style" and not all(value in {"solid", "dashed", "dotted"} for value in values_range):
            raise ValueError(f"data mapping {mid}: line_style range must contain solid/dashed/dotted")
        if encoding == "marker" and not all(str(value).lower() in {"none", "arrow", "t-bar", "tbar", "bar", "circle", "dot", "question", "diamond"} for value in values_range):
            raise ValueError(f"data mapping {mid}: unsupported marker in range")
    if mapping.get("missing_value", "unknown") not in {"neutral", "hatched", "omit_encoding", "unknown", "default", "omit", "gray", "hatch", "error"}:
        raise ValueError(f"data mapping {mid}: invalid missing_value policy")
    return result


def resolved_color_stops(mapping: dict[str, Any], style: dict[str, Any]) -> list[str]:
    """The sole renderer rule for continuous fill stops: mapping.range, then style."""
    configured = mapping.get("range")
    stops = configured if isinstance(configured, list) and configured else style.get("data", {}).get("continuous_colormap", DEFAULT_STYLE["data"]["continuous_colormap"])
    if not isinstance(stops, list) or not stops or not all(color_stop(value) for value in stops):
        raise ValueError(f"data mapping {mapping.get('id', '<unknown>')}: resolved color stops must be nonempty six-digit hex colors")
    return list(stops)


def compartment_sort_key(compartment: dict[str, Any]) -> tuple[int, float, str]:
    kind = compartment.get("kind", "unknown")
    order = compartment.get("order")
    return COMPARTMENT_RANK.get(kind, COMPARTMENT_RANK["unknown"]), float(order) if isinstance(order, int) and not isinstance(order, bool) else math.inf, str(compartment.get("id", ""))


def evidence_level(edge: dict[str, Any]) -> str:
    """Normalize directness to the canonical evidence field without guessing."""
    return edge.get("evidence", edge.get("directness", "direct"))


def validate_ir(ir: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(ir, dict):
        return ["IR root must be a JSON object"]
    for key in ("case_id", "title", "species", "compartments", "entities", "edges", "data_mappings", "constraints", "sources", "uncertainty", "change_records"):
        if key not in ir:
            errors.append(f"missing top-level field: {key}")
    list_fields = ("compartments", "entities", "edges", "data_mappings", "constraints", "sources", "uncertainty", "change_records", "evidence_ledger")
    for key in list_fields:
        if key in ir and not isinstance(ir[key], list):
            errors.append(f"{key} must be a list")

    def entries(key: str) -> list[Any]:
        value = ir.get(key, [])
        return value if isinstance(value, list) else []

    if ir.get("branch", "mechanism") != "mechanism":
        errors.append("branch, when present, must be 'mechanism'")
    source_ids = {s.get("source_id", s.get("id")) for s in entries("sources") if isinstance(s, dict)}
    for index, source in enumerate(entries("sources")):
        if not isinstance(source, dict):
            errors.append("source entries must be objects")
            continue
        if not valid_locator(source.get("locator")):
            errors.append(f"source {source.get('source_id', index)} requires a nonempty object locator")
        if not isinstance(source.get("quote"), str) or not source["quote"].strip():
            errors.append(f"source {source.get('source_id', index)} requires a verbatim quote")
    ledger_keys: set[str] = set()
    for index, item in enumerate(entries("evidence_ledger")):
        if not isinstance(item, dict):
            errors.append(f"evidence_ledger entry {index} must be an object")
            continue
        key = item.get("key")
        owner = f"evidence_ledger {key or index}"
        if not isinstance(key, str) or not key.strip():
            errors.append(f"{owner} requires a nonempty key")
        elif key in ledger_keys:
            errors.append(f"duplicate evidence_ledger key: {key}")
        else:
            ledger_keys.add(key)
        if not isinstance(item.get("source"), str) or not item["source"].strip():
            errors.append(f"{owner} requires a nonempty source")
        elif item["source"] not in source_ids:
            errors.append(f"{owner} has unresolved source: {item['source']}")
        if not valid_locator(item.get("locator")):
            errors.append(f"{owner} requires a nonempty object locator")
        if not isinstance(item.get("statement"), str) or not item["statement"].strip():
            errors.append(f"{owner} requires a nonempty statement")
        if not isinstance(item.get("version"), str) or not item["version"].strip():
            errors.append(f"{owner} requires a nonempty version")
        if not isinstance(item.get("sha256"), str) or not SHA256_HEX.fullmatch(item["sha256"]):
            errors.append(f"{owner} sha256 must be exactly 64 hexadecimal characters")

    ids: set[str] = set()
    compartment_defs: dict[str, dict[str, Any]] = {}
    for compartment in entries("compartments"):
        if not isinstance(compartment, dict) or not compartment.get("id"):
            errors.append("every compartment requires an id")
            continue
        cid = compartment["id"]
        if cid in compartment_defs:
            errors.append(f"duplicate compartment id: {cid}")
        else:
            compartment_defs[cid] = compartment
        if compartment.get("kind") not in COMPARTMENT_KINDS:
            errors.append(f"compartment {cid} has unknown kind: {compartment.get('kind')}")

    def check_refs(owner: str, obj: dict[str, Any], confidence_required: bool = True) -> None:
        refs = ref_list(obj.get("source_ref"))
        if not refs:
            errors.append(f"{owner} requires a source_ref object or nonempty list")
        for ref in refs:
            if ref.get("source_id") not in source_ids:
                errors.append(f"{owner} has unresolved source_id: {ref.get('source_id')}")
            if not valid_locator(ref.get("locator")):
                errors.append(f"{owner} source_ref requires a nonempty object locator")
            if not isinstance(ref.get("quote"), str) or not ref["quote"].strip():
                errors.append(f"{owner} source_ref requires a verbatim quote")
        evidence_refs: list[Any] = []
        if "evidence_ref" in obj:
            evidence_refs.append(obj["evidence_ref"])
            if not isinstance(obj["evidence_ref"], str) or not obj["evidence_ref"].strip():
                errors.append(f"{owner} evidence_ref must be a nonempty ledger key")
        if "evidence_refs" in obj:
            values = obj["evidence_refs"]
            if not isinstance(values, list) or not values or not all(isinstance(value, str) and value.strip() for value in values):
                errors.append(f"{owner} evidence_refs must be a nonempty list of ledger keys")
            else:
                if len(set(values)) != len(values):
                    errors.append(f"{owner} evidence_refs must not contain duplicates")
                evidence_refs.extend(values)
        for ref in evidence_refs:
            if isinstance(ref, str) and ref not in ledger_keys:
                errors.append(f"{owner} has unresolved evidence ledger key: {ref}")
        if confidence_required and not valid_confidence(obj.get("confidence")):
            errors.append(f"{owner} confidence must be high/medium/low/unknown or an object with level, basis, and optional reported_value")

    def check_membrane(entity: dict[str, Any], eid: str) -> None:
        spanning = entity.get("membrane_spanning") is True
        spans, membrane = entity.get("spans"), entity.get("membrane")
        if spanning and ("spans" not in entity or "membrane" not in entity):
            errors.append(f"entity {eid} membrane_spanning=true requires both spans and membrane")
        if "spans" in entity:
            if not isinstance(spans, list) or len(spans) != 2 or not all(isinstance(cid, str) and cid for cid in spans) or len(set(spans)) != 2:
                errors.append(f"entity {eid} spans must contain exactly two distinct compartment IDs")
            else:
                for cid in spans:
                    definition = compartment_defs.get(cid)
                    if definition is None:
                        errors.append(f"entity {eid} spans unknown compartment: {cid}")
                    elif definition.get("kind") in MEMBRANES | {"unknown"}:
                        errors.append(f"entity {eid} span {cid} must be a known non-membrane compartment")
        if "membrane" in entity:
            definition = compartment_defs.get(membrane) if isinstance(membrane, str) else None
            if definition is None:
                errors.append(f"entity {eid} membrane references unknown compartment: {membrane}")
            elif definition.get("kind") not in MEMBRANES:
                errors.append(f"entity {eid} membrane compartment must have a membrane kind")
        if spanning and isinstance(spans, list) and isinstance(membrane, str) and membrane in spans:
            errors.append(f"entity {eid} membrane must be distinct from its two spans")

    entity_by_id: dict[str, dict[str, Any]] = {}
    for entity in entries("entities"):
        if not isinstance(entity, dict):
            errors.append("entity entries must be objects")
            continue
        eid = entity.get("id")
        if not isinstance(eid, str) or not eid or not SAFE_ID.match(eid):
            errors.append(f"invalid entity id (use only letters, digits, _, ., :, -): {eid}")
            continue
        if eid in ids:
            errors.append(f"duplicate entity id: {eid}")
        ids.add(eid)
        entity_by_id[eid] = entity
        if not isinstance(entity.get("label"), str) or not entity["label"]:
            errors.append(f"entity {eid} requires label")
        if entity.get("kind") not in KINDS:
            errors.append(f"entity {eid} has unknown kind: {entity.get('kind')}")
        if entity.get("compartment") not in compartment_defs:
            errors.append(f"entity {eid} references unknown compartment: {entity.get('compartment')}")
        if "membrane_spanning" in entity and not isinstance(entity["membrane_spanning"], bool):
            errors.append(f"entity {eid} membrane_spanning must be boolean")
        check_membrane(entity, eid)
        check_refs(f"entity {eid}", entity)
    edge_ids: set[str] = set()
    for edge in entries("edges"):
        if not isinstance(edge, dict):
            errors.append("edge entries must be objects")
            continue
        eid = edge.get("id")
        if not isinstance(eid, str) or not eid or not SAFE_ID.match(eid):
            errors.append(f"invalid edge id: {eid}")
            continue
        if eid in edge_ids:
            errors.append(f"duplicate edge id: {eid}")
        edge_ids.add(eid)
        if edge.get("source") not in ids or edge.get("target") not in ids:
            errors.append(f"edge {eid} has unresolved endpoint")
        if edge.get("relation") not in RELATIONS:
            errors.append(f"edge {eid} has unknown relation: {edge.get('relation')}")
        if "evidence" in edge and edge["evidence"] not in EVIDENCE_LEVELS:
            errors.append(f"edge {eid} has unknown evidence")
        if "directness" in edge and edge["directness"] not in EVIDENCE_LEVELS:
            errors.append(f"edge {eid} has unknown directness")
        if "evidence" in edge and "directness" in edge and edge["evidence"] != edge["directness"]:
            errors.append(f"edge {eid} evidence and directness aliases disagree")
        if "condition" in edge and (not isinstance(edge["condition"], str) or not edge["condition"].strip()):
            errors.append(f"edge {eid} condition must be a nonempty string")
        if edge.get("feedback") not in {None, "positive", "negative"}:
            errors.append(f"edge {eid} feedback must be positive, negative, or null")
        if edge.get("relation") in {"transport", "translocation", "secretion", "endocytosis"}:
            modifier = edge.get("modifier") if isinstance(edge.get("modifier"), dict) else {}
            source_entity, target_entity = entity_by_id.get(edge.get("source")), entity_by_id.get(edge.get("target"))
            distinct_nodes = bool(source_entity and target_entity and source_entity.get("compartment") in compartment_defs and target_entity.get("compartment") in compartment_defs and source_entity.get("compartment") != target_entity.get("compartment"))
            from_to = modifier.get("from"), modifier.get("to")
            explicit_transition = all(isinstance(value, str) and value in compartment_defs for value in from_to) and from_to[0] != from_to[1]
            transported_entity = modifier.get("transported_entity")
            transported_ok = isinstance(transported_entity, str) and transported_entity in ids and transported_entity in {edge.get("source"), edge.get("target")}
            endpoints_match = bool(source_entity and target_entity and explicit_transition and source_entity.get("compartment") == from_to[0] and target_entity.get("compartment") == from_to[1])
            if not (distinct_nodes and explicit_transition and transported_ok and endpoints_match):
                errors.append(f"edge {eid} {edge.get('relation')} requires distinct source/target compartment states, matching resolvable modifier.from/to, and transported_entity at one endpoint")
        check_refs(f"edge {eid}", edge)
    mapping_ids: set[str] = set()
    for mapping in entries("data_mappings"):
        if not isinstance(mapping, dict):
            errors.append("data mapping entries must be objects")
            continue
        mid = mapping.get("id")
        if not isinstance(mid, str) or not mid or not SAFE_ID.match(mid) or mid in mapping_ids:
            errors.append(f"invalid or duplicate data mapping id: {mid}")
            continue
        mapping_ids.add(mid)
        if mapping.get("entity_id") not in ids and mapping.get("edge_id") not in edge_ids:
            errors.append(f"data mapping {mid} references unknown entity/edge")
        if mapping.get("entity_id") is not None and mapping.get("edge_id") is not None:
            errors.append(f"data mapping {mid} must target exactly one entity or edge")
        if not isinstance(mapping.get("column"), str) or not mapping["column"]:
            errors.append(f"data mapping {mid} requires column")
        try:
            normalized_mapping(mapping)
        except (ValueError, TypeError) as exc:
            errors.append(str(exc))
        check_refs(f"data mapping {mid}", mapping, confidence_required=False)
    errors.extend(semantic_errors(ir))
    return errors


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def attr_text(attributes: dict[str, Any]) -> str:
    return " ".join(f'{key}="{esc(value)}"' for key, value in attributes.items() if value is not None)


def element(name: str, attributes: dict[str, Any], content: str | None = None) -> str:
    at = attr_text(attributes)
    if content is None:
        return f"<{name}{(' ' + at) if at else ''}/>"
    return f"<{name}{(' ' + at) if at else ''}>{content}</{name}>"


def json_attr(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def wrap_preserving(text: str, max_units: float) -> list[str]:
    """Wrap without deleting characters; concatenated tspan text equals input."""
    if not text:
        return [""]
    lines: list[str] = []
    remaining = text
    while visual_units(remaining) > max_units:
        used = 0.0
        cut = 0
        for index, char in enumerate(remaining):
            width = 1.0 if ord(char) > 0x2E7F else 0.54
            if used + width > max_units:
                break
            used += width
            cut = index + 1
        cut = max(1, cut)
        preferred = max(remaining.rfind(" ", 0, cut), remaining.rfind("/", 0, cut), remaining.rfind(";", 0, cut))
        if preferred >= max(1, int(cut * 0.55)):
            cut = preferred + 1
        lines.append(remaining[:cut])
        remaining = remaining[cut:]
    lines.append(remaining)
    return lines


def multiline_text(x: float, y: float, text: str, max_units: float, font_size: float, line_height: float, **attributes: Any) -> tuple[str, int]:
    lines = wrap_preserving(text, max_units)
    base = {"x": x, "y": y, "font-size": font_size, "xml:space": "preserve", **attributes}
    spans = "".join(element("tspan", {"x": x, "y": y + index * line_height}, esc(line)) for index, line in enumerate(lines))
    return element("text", base, spans), len(lines)


def contrasting_text(color: Any) -> str:
    if isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        red, green, blue = rgb(color)
        luminance = (0.2126 * red + 0.7152 * green + 0.0722 * blue) / 255
        return "#000000" if luminance > 0.52 else "#FFFFFF"
    return "#000000"


def slug(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "-", value).strip("-")
    return cleaned or "panel"


def topology_ranks(entities: list[dict[str, Any]], edges: list[dict[str, Any]]) -> dict[str, int]:
    ids = sorted(entity["id"] for entity in entities)
    outgoing = {eid: [] for eid in ids}
    indegree = {eid: 0 for eid in ids}
    for edge in sorted(edges, key=lambda e: e["id"]):
        # Unknown/uncertain relations or evidence and self-state loops carry no
        # justified upstream/downstream ordering signal and must not force a rank.
        if not edge_directed(edge) or edge.get("negated") is True or edge.get("feedback") is not None or edge.get("relation") in {"unknown", "uncertain"} or evidence_level(edge) == "uncertain":
            continue
        source, target = edge["source"], edge["target"]
        if source == target:
            continue
        outgoing[source].append(target)
        indegree[target] += 1
    queue = sorted(eid for eid in ids if indegree[eid] == 0)
    ranks = {eid: 0 for eid in ids}
    visited = 0
    while queue:
        current = queue.pop(0)
        visited += 1
        for target in sorted(outgoing[current]):
            ranks[target] = max(ranks[target], ranks[current] + 1)
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)
                queue.sort()
    if visited != len(ids):
        for eid in ids:
            if indegree[eid] > 0:
                ranks[eid] = 0
    return ranks


def panel_plan(ir: dict[str, Any], maximum: int) -> list[dict[str, Any]]:
    entities = {entity["id"]: entity for entity in ir["entities"]}
    explicit = ir.get("panels")
    raw: list[dict[str, Any]] = []
    if explicit:
        if not isinstance(explicit, list):
            raise ValueError("panels must be a list")
        seen: set[str] = set()
        for index, panel in enumerate(explicit, 1):
            if not isinstance(panel, dict):
                raise ValueError(f"panel {index} must be an object")
            values = panel.get("entity_ids", panel.get("entities"))
            if not isinstance(values, list):
                raise ValueError(f"panel {index} requires entity_ids (or entities) list")
            entity_ids = [item.get("id") if isinstance(item, dict) else item for item in values]
            if not entity_ids or any(eid not in entities for eid in entity_ids):
                raise ValueError(f"panel {index} contains missing or unknown entity IDs")
            if seen.intersection(entity_ids) or len(set(entity_ids)) != len(entity_ids):
                raise ValueError(f"panel {index} duplicates an entity assignment")
            seen.update(entity_ids)
            raw.append({"id": str(panel.get("id", f"panel-{index:03d}")), "title": panel.get("title", f"Panel {index}"), "entity_ids": entity_ids})
        if seen != set(entities):
            missing = sorted(set(entities) - seen)
            raise ValueError(f"IR panels do not cover every entity exactly once; missing: {missing}")
    elif len(entities) > maximum:
        ordered = sorted(entities)
        raw = [{"id": f"panel-{index:03d}", "title": f"Panel {index}", "entity_ids": ordered[start:start + maximum]} for index, start in enumerate(range(0, len(ordered), maximum), 1)]
    else:
        raw = [{"id": "mechanism", "title": ir["title"], "entity_ids": sorted(entities)}]
    # Oversized explicit panels are split deterministically rather than silently exceeding the style limit.
    result: list[dict[str, Any]] = []
    for panel in raw:
        ids = sorted(panel["entity_ids"])
        for start in range(0, len(ids), maximum):
            suffix = start // maximum + 1
            pid = panel["id"] if len(ids) <= maximum else f"{panel['id']}-{suffix:03d}"
            title = panel["title"] if len(ids) <= maximum else f"{panel['title']} ({suffix})"
            result.append({"id": pid, "title": title, "entity_ids": ids[start:start + maximum]})
    for index, panel in enumerate(result, 1):
        source_panel = {eid: panel["id"] for eid in panel["entity_ids"]}
        panel["edges"] = [edge["id"] for edge in ir["edges"] if edge["source"] in source_panel]
    return result


def rgb(color: str) -> tuple[int, int, int]:
    if not re.match(r"^#[0-9a-fA-F]{6}$", color):
        raise ValueError(f"Continuous colormap colors must be six-digit hex, got: {color}")
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]


def interpolate(colors: list[str], fraction: float) -> str:
    if len(colors) == 1:
        return colors[0]
    scaled = min(1.0, max(0.0, fraction)) * (len(colors) - 1)
    left = min(int(scaled), len(colors) - 2)
    local = scaled - left
    a, b = rgb(colors[left]), rgb(colors[left + 1])
    return "#" + "".join(f"{round(a[i] + (b[i] - a[i]) * local):02x}" for i in range(3))


def mapped_value(entity: dict[str, Any], mapping: dict[str, Any], style: dict[str, Any]) -> tuple[Any, Any, float | None]:
    mapping = normalized_mapping(mapping)
    mid = mapping["id"]
    value = entity.get("data", {}).get(mapping["column"])
    if value is None:
        if MISSING_ALIASES.get(mapping.get("missing_value", "unknown")) == "error":
            raise ValueError(f"data mapping {mid}: required value is missing")
        return None, None, None
    encoding, scale = mapping["encoding"], mapping["scale"]
    domain, values_range = mapping.get("domain"), mapping.get("range")
    if scale == "identity":
        visual = value
        if encoding == "fill" and not color_stop(visual):
            raise ValueError(f"data mapping {mid}: identity fill value must be a six-digit hex color, got {value!r}")
        if encoding == "stroke" and not (color_stop(visual) or finite_number(visual)):
            raise ValueError(f"data mapping {mid}: identity stroke value must be a six-digit hex color or finite width")
        if encoding in {"size", "opacity", "stroke_width"} and not finite_number(visual):
            raise ValueError(f"data mapping {mid}: identity {encoding} value must be a finite number")
        if encoding == "shape" and visual not in {"rect", "roundrect", "rounded", "rounded_rect", "ellipse", "oval", "diamond", "hexagon", "pentagon", "gene", "cell", "organelle", "receptor"}:
            raise ValueError(f"data mapping {mid}: unsupported identity shape {visual!r}")
        if encoding == "line_style" and visual not in {"solid", "dashed", "dotted"}:
            raise ValueError(f"data mapping {mid}: unsupported identity line_style")
        return value, visual, None
    if scale in {"categorical", "ordinal"}:
        keys = [category_key(item) for item in domain]
        try:
            index = keys.index(category_key(value))
        except ValueError as exc:
            raise ValueError(f"data mapping {mid}: value {value!r} is absent from the explicit categorical domain") from exc
        return value, values_range[index], None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"data mapping {mid}: continuous scale requires a numeric value, got {value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"data mapping {mid}: continuous value must be finite")
    low, high = float(domain[0]), float(domain[1])
    if scale == "log" and number <= 0:
        raise ValueError(f"data mapping {mid}: log scale requires a positive value")
    transform = {"log": math.log, "symlog": math.asinh}.get(scale, lambda item: item)
    fraction = (transform(number) - transform(low)) / (transform(high) - transform(low))
    fraction = min(1.0, max(0.0, fraction))
    if encoding == "fill" or (encoding == "stroke" and all(isinstance(item, str) for item in values_range)):
        stops = resolved_color_stops(mapping, style) if encoding == "fill" else list(values_range)
        return value, interpolate(stops, fraction), fraction
    return value, float(values_range[0]) + fraction * (float(values_range[1]) - float(values_range[0])), fraction


def relation_style(style: dict[str, Any], relation: str, evidence: str, edge: dict[str, Any] | None = None) -> dict[str, Any]:
    modifier = (edge or {}).get("modifier") if isinstance(edge, dict) else None
    return registry_relation_style(relation, evidence, modifier, style)


def apply_edge_mappings(edge: dict[str, Any], config: dict[str, Any], mappings: list[dict[str, Any]], style: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    result = dict(config)
    applied: list[dict[str, Any]] = []
    for mapping in sorted((item for item in mappings if item.get("edge_id") == edge["id"]), key=lambda item: item["id"]):
        value, visual, fraction = mapped_value(edge, mapping, style)
        policy = MISSING_ALIASES.get(mapping.get("missing_value", "unknown"), "hatch")
        record = {"id": mapping["id"], "encoding": mapping["encoding"], "source_encoding": mapping.get("source_encoding"), "column": mapping["column"], "value": value, "visual_value": visual, "normalized": fraction, "missing_policy": policy}
        applied.append(record)
        if visual is None:
            if policy == "gray" and mapping["encoding"] == "stroke":
                result["color"] = "#BDBDBD"
            continue
        if mapping["encoding"] == "stroke":
            result["color"] = visual
        elif mapping["encoding"] == "stroke_width":
            result["width"] = visual
        elif mapping["encoding"] == "opacity":
            result["opacity"] = visual
        elif mapping["encoding"] == "marker":
            result["marker"] = str(visual).lower()
        elif mapping["encoding"] == "line_style":
            result["line"] = visual
            result["dash"] = LINE_STYLES[visual]
            result["relation_dash"] = LINE_STYLES[visual]
        elif mapping["encoding"] == "label":
            result["label_override"] = str(visual)
    return result, applied


def marker_reference(relation: str, config: dict[str, Any]) -> str | None:
    marker = str(config.get("marker", "")).lower()
    if marker == "none":
        return None
    if marker not in {"arrow", "t-bar", "tbar", "bar", "circle", "dot", "question", "diamond"}:
        raise ValueError(f"Relation {relation} has unsupported marker: {marker}")
    return f"url(#marker:{relation}:{marker})"


def evidence_label(style: dict[str, Any], level: str) -> str:
    definition = style.get("evidence_definitions", {}).get(level, {})
    label = definition.get("label") if isinstance(definition, dict) else None
    if isinstance(label, str) and label.strip():
        return label
    if isinstance(label, dict):
        values = [str(label[key]).strip() for key in ("en", "zh") if isinstance(label.get(key), str) and label[key].strip()]
        if values:
            return " / ".join(values)
        values = [str(label[key]).strip() for key in sorted(label) if isinstance(label[key], str) and label[key].strip()]
        if values:
            return " / ".join(values)
    return f"{level} evidence"


def concise_edge_label(edge: dict[str, Any], config: dict[str, Any]) -> str:
    relation = edge["relation"]
    if relation in {"unknown", "uncertain"}:
        label = "?" if relation == "unknown" else "? (uncertain)"
    else:
        label = str(config.get("abbreviation") or config.get("modification_abbreviation") or relation)
    modifier = edge.get("modifier")
    details: list[str] = []
    if isinstance(modifier, dict) and relation in MODIFICATION_RELATIONS:
        for key in ("site", "residue", "modifier"):
            value = modifier.get(key)
            if isinstance(value, (str, int, float)) and not isinstance(value, bool) and str(value).strip():
                details.append(str(value).strip())
    if isinstance(edge.get("condition"), str) and edge["condition"].strip():
        details.append(f"if {edge['condition'].strip()}")
    if edge.get("feedback") in {"positive", "negative"}:
        details.append(f"{edge['feedback']} feedback")
    if edge.get("negated") is True:
        details.insert(0, "NOT")
    if edge.get("causal") is False:
        details.append("non-causal assertion")
    if isinstance(edge.get("scope"), str) and edge["scope"].strip():
        details.append(f"scope: {edge['scope'].strip()}")
    if details:
        label += " (" + "; ".join(dict.fromkeys(details)) + ")"
    return label


def box_center(box: dict[str, float]) -> tuple[float, float]:
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def box_boundary(box: dict[str, float], toward_x: float, toward_y: float) -> tuple[float, float]:
    """Intersect a center ray with the bounding box; never return the node center."""
    cx, cy = box_center(box)
    dx, dy = toward_x - cx, toward_y - cy
    if abs(dx) < 1e-12 and abs(dy) < 1e-12:
        return cx + box["width"] / 2, cy
    candidates: list[float] = []
    if abs(dx) > 1e-12:
        candidates.extend([(box["width"] / 2) / abs(dx)])
    if abs(dy) > 1e-12:
        candidates.extend([(box["height"] / 2) / abs(dy)])
    distance = min(candidates)
    return cx + dx * distance, cy + dy * distance


def marker_def(relation: str, config: dict[str, Any]) -> str:
    marker = str(config.get("marker", "")).lower()
    marker_reference(relation, config)  # Reject unsupported markers; none has no definition.
    if marker == "none":
        return ""
    color = config.get("color", "#333333")
    mid = f"marker:{relation}:{marker}"
    common = {"id": mid, "markerWidth": 12, "markerHeight": 12, "refX": 10, "refY": 6, "orient": "auto", "markerUnits": "strokeWidth", "viewBox": "0 0 12 12"}
    if marker in {"t-bar", "tbar", "bar"}:
        shape = element("path", {"d": "M 10 0 L 10 12", "stroke": color, "stroke-width": 2, "fill": "none"})
    elif marker in {"circle", "dot"}:
        shape = element("circle", {"cx": 8, "cy": 6, "r": 3.5, "fill": color})
    elif marker == "question":
        shape = element("text", {"x": 5, "y": 10, "font-size": 12, "font-weight": "bold", "fill": color}, "?")
    elif marker == "diamond":
        shape = element("polygon", {"points": "8,0 12,6 8,12 4,6", "fill": color, "stroke": color, "stroke-width": 1})
    elif marker == "arrow":
        shape = element("path", {"d": "M 0 0 L 12 6 L 0 12 z", "fill": color})
    else:  # marker_reference above makes this unreachable; keep failure explicit.
        raise ValueError(f"Relation {relation} has unsupported marker: {marker}")
    return element("marker", common, shape)


def shape_svg(entity: dict[str, Any], box: dict[str, float], config: dict[str, Any], visual: dict[str, Any]) -> str:
    kind = entity["kind"]
    shape = visual.get("shape", config.get("shape", "ellipse" if kind in {"small_molecule", "organelle", "cell"} else "roundrect"))
    x, y, width, height = box["x"], box["y"], box["width"], box["height"]
    attributes = {
        "class": "entity-shape", "data-shape": shape, "fill": visual.get("fill", config.get("fill", "#ffffff")),
        "stroke": visual.get("stroke", config.get("stroke", "#334155")), "stroke-width": visual.get("stroke-width", config.get("width", 1.5)),
        "stroke-dasharray": visual.get("stroke-dasharray"), "opacity": visual.get("opacity"),
    }
    if shape in {"ellipse", "oval", "cell", "organelle"}:
        return element("ellipse", {**attributes, "cx": x + width / 2, "cy": y + height / 2, "rx": width / 2, "ry": height / 2})
    if shape == "diamond":
        points = f"{x + width / 2},{y} {x + width},{y + height / 2} {x + width / 2},{y + height} {x},{y + height / 2}"
        return element("polygon", {**attributes, "points": points})
    if shape in {"hexagon", "receptor"}:
        offset = width * (0.22 if shape == "receptor" else 0.15)
        points = f"{x + offset},{y} {x + width - offset},{y} {x + width},{y + height / 2} {x + width - offset},{y + height} {x + offset},{y + height} {x},{y + height / 2}"
        return element("polygon", {**attributes, "points": points})
    if shape == "pentagon":
        points = f"{x + width / 2},{y} {x + width},{y + height * .38} {x + width * .82},{y + height} {x + width * .18},{y + height} {x},{y + height * .38}"
        return element("polygon", {**attributes, "points": points})
    if shape == "gene":
        points = f"{x},{y} {x + width * .78},{y} {x + width},{y + height / 2} {x + width * .78},{y + height} {x},{y + height}"
        return element("polygon", {**attributes, "points": points})
    if shape in {"rect", "roundrect", "rounded", "rounded_rect"}:
        return element("rect", {**attributes, "x": x, "y": y, "width": width, "height": height, "rx": 8 if shape != "rect" else 0})
    raise ValueError(f"Entity {entity.get('id', kind)} has unsupported shape {shape!r}; no silent rectangle fallback")


def spanning_vertical_bounds(entity: dict[str, Any], band_boxes: dict[str, dict[str, float]]) -> tuple[float, float]:
    """Return a rectangle interval that really crosses both side bands and the membrane."""
    referenced = list(entity["spans"]) + [entity["membrane"]]
    ordered = sorted((band_boxes[cid] for cid in referenced), key=lambda box: (box["y"], box["height"]))
    first, last = ordered[0], ordered[-1]
    overlap = 8.0
    top = first["y"] + first["height"] - overlap
    bottom = last["y"] + overlap
    if bottom <= top:
        raise ValueError(f"Cannot place membrane-spanning entity {entity['id']} across its declared bands")
    return top, bottom


def build_svg(ir: dict[str, Any], style: dict[str, Any], panel: dict[str, Any], all_panels: list[dict[str, Any]]) -> tuple[str, dict[str, Any]]:
    canvas = style["canvas"]
    margin = float(canvas["margin"])
    entity_width, entity_height = float(canvas["entity_width"]), float(canvas["entity_height"])
    column_gap, row_gap = float(canvas["column_gap"]), float(canvas["row_gap"])
    legend_width = float(canvas["legend_width"])
    entity_by_id = {entity["id"]: entity for entity in ir["entities"]}
    edge_by_id = {edge["id"]: edge for edge in ir["edges"]}
    selected = set(panel["entity_ids"])
    all_mappings = [normalized_mapping(m) for m in ir["data_mappings"]]
    omitted_entities = {mapping.get("entity_id") for mapping in all_mappings if mapping.get("entity_id") in selected and MISSING_ALIASES.get(mapping.get("missing_value", "unknown")) == "omit" and entity_by_id[mapping["entity_id"]].get("data", {}).get(mapping.get("column")) is None}
    omitted_edges = {mapping.get("edge_id") for mapping in all_mappings if mapping.get("edge_id") in panel["edges"] and MISSING_ALIASES.get(mapping.get("missing_value", "unknown")) == "omit" and edge_by_id[mapping["edge_id"]].get("data", {}).get(mapping.get("column")) is None}
    omitted_edges |= {eid for eid in panel["edges"] if edge_by_id[eid]["source"] in omitted_entities or edge_by_id[eid]["target"] in omitted_entities}
    panel = {**panel, "entity_ids": [eid for eid in panel["entity_ids"] if eid not in omitted_entities], "edges": [eid for eid in panel["edges"] if eid not in omitted_edges]}
    selected = set(panel["entity_ids"])
    used_mappings = [m for m in all_mappings if m.get("entity_id") in selected or m.get("edge_id") in panel["edges"]]
    for mapping in used_mappings:
        target = entity_by_id.get(mapping.get("entity_id"), edge_by_id.get(mapping.get("edge_id"), {}))
        if MISSING_ALIASES.get(mapping.get("missing_value", "unknown")) == "error" and target.get("data", {}).get(mapping.get("column")) is None:
            raise ValueError(f"Missing data for mapping {mapping['id']} uses required missing_value=error policy")
    # Resolve size before columns, row heights, coordinates and edge attachment.
    entity_sizes: dict[str, tuple[float, float]] = {}
    for eid in panel["entity_ids"]:
        entity = entity_by_id[eid]
        width_value, height_value = entity_width, entity_height
        for mapping in (m for m in used_mappings if m.get("entity_id") == eid and m["encoding"] == "size"):
            value, visual, _fraction = mapped_value(entity, mapping, style)
            if visual is not None:
                width_value = max(4.0, float(visual))
                height_value = max(4.0, width_value * entity_height / entity_width)
        entity_sizes[eid] = width_value, height_value
    max_entity_width = max(entity_sizes.values(), default=(entity_width, entity_height))[0]
    max_entity_height = max(entity_sizes.values(), default=(entity_width, entity_height))[1]
    width = max(float(canvas["width"]), max_entity_width + legend_width + 5 * margin + column_gap)
    plot_width = width - legend_width - 3 * margin
    columns = max(1, int((plot_width + column_gap) // (max_entity_width + column_gap)))
    ranks = topology_ranks(ir["entities"], ir["edges"])
    compartment_defs = {c["id"]: c for c in ir["compartments"]}
    ordered_compartments = [c["id"] for c in sorted(ir["compartments"], key=compartment_sort_key)]
    band_entities = {compartment: [] for compartment in ordered_compartments}
    for entity in (entity_by_id[eid] for eid in panel["entity_ids"]):
        # A spanning glyph is laid out in its declared membrane band, then its
        # rectangle is extended into both declared side bands below.
        band = entity["membrane"] if entity.get("membrane_spanning") is True else entity["compartment"]
        band_entities[band].append(entity)
    for values in band_entities.values():
        values.sort(key=lambda e: (ranks[e["id"]], e["label"], e["id"]))
    band_heights: dict[str, float] = {}
    for compartment, values in band_entities.items():
        rows = max(1, math.ceil(len(values) / columns))
        needed = rows * max_entity_height + max(0, rows - 1) * row_gap + 48
        if compartment_defs[compartment].get("kind") in MEMBRANES:
            # One spanning row uses a narrow, readable membrane. Extra rows and
            # ordinary membrane-resident glyphs still receive enough vertical room.
            narrow = float(canvas["membrane_band_height"])
            only_one_spanning_row = rows == 1 and all(entity.get("membrane_spanning") is True for entity in values)
            needed = narrow if only_one_spanning_row else needed
            band_heights[compartment] = max(narrow, needed)
        else:
            band_heights[compartment] = max(float(canvas["band_height"]), needed)
    used_relations = sorted({edge_by_id[eid]["relation"] for eid in panel["edges"]})
    used_kinds = sorted({entity_by_id[eid]["kind"] for eid in panel["entity_ids"]})
    used_evidence = sorted({evidence_level(edge_by_id[eid]) for eid in panel["edges"]}, key=lambda level: ({"direct": 0, "indirect": 1, "uncertain": 2}[level], level))
    def legend_relation_config(relation: str) -> dict[str, Any]:
        candidates = sorted((edge_by_id[eid] for eid in panel["edges"] if edge_by_id[eid]["relation"] == relation), key=lambda edge: ({"direct": 0, "indirect": 1, "uncertain": 2}[evidence_level(edge)], not edge_directed(edge), edge["id"]))
        representative = candidates[0]
        return apply_edge_mappings(representative, relation_style(style, relation, evidence_level(representative), representative), used_mappings, style)[0]
    # Estimate the actual wrapped legend layout rather than reserving a fixed
    # 100/70/230 px per item, which previously created a large blank canvas tail.
    legend_height = margin + 52 + len(used_kinds) * 36
    for relation in used_relations:
        config = legend_relation_config(relation)
        evidence_used = sorted({evidence_level(edge_by_id[eid]) for eid in panel["edges"] if edge_by_id[eid]["relation"] == relation})
        label = f"{config.get('label', relation)} [{', '.join(evidence_used)}]"
        label_lines = len(wrap_preserving(label, (legend_width - 86) / 12))
        legend_height += max(48, 18 + label_lines * 15)
    for level in used_evidence:
        evidence_lines = len(wrap_preserving(evidence_label(style, level), (legend_width - 86) / 12))
        legend_height += max(42, 18 + evidence_lines * 15)
    for mapping in sorted(used_mappings, key=lambda m: m["id"]):
        label = mapping.get("legend_label") or f"{mapping['column']} → {mapping['encoding']}"
        details = f"scale={mapping.get('scale')}; domain={json_attr(mapping.get('domain'))}; range={json_attr(mapping.get('range'))}"
        if mapping.get("units"):
            details += f"; units={mapping['units']}"
        title_lines = len(wrap_preserving(label, (legend_width - 10) / 12))
        details_lines = len(wrap_preserving(details, (legend_width - 10) / 10))
        legend_height += 8 + title_lines * 15 + details_lines * 13 + 57
    height = max(margin * 2 + sum(band_heights.values()), legend_height + margin + 24, 300)
    positions: dict[str, dict[str, float]] = {}
    compartments_svg: list[str] = []
    band_boxes: dict[str, dict[str, float]] = {}
    y = margin
    for compartment in ordered_compartments:
        band_height = band_heights[compartment]
        definition = compartment_defs.get(compartment, {})
        label = definition.get("label", compartment.replace("_", " ").title())
        kind = definition.get("kind", compartment)
        is_membrane = compartment == "membrane" or str(kind).lower() in MEMBRANES
        band_box = {"x": margin, "y": y, "width": plot_width + 2 * margin, "height": band_height}
        band_boxes[compartment] = band_box
        compartments_svg.append(element("rect", {
            "id": f"compartment:{compartment}", "class": "compartment-band", "data-compartment-id": compartment,
            "data-band": "membrane" if is_membrane else compartment, "data-y": y, "data-height": band_height,
            "x": margin, "y": y, "width": plot_width + 2 * margin, "height": band_height,
            "fill": style["colors"].get("membrane", "#fff3cd") if is_membrane else style["colors"].get("compartment", "#f7f9fb"),
            "stroke": style["colors"].get("compartment_stroke", "#9aa5b1"), "stroke-width": 1,
        }))
        compartments_svg.append(element("text", {"x": margin + 8, "y": y + 20, "class": "compartment-label", "font-size": 14, "font-weight": "bold", "fill": style["colors"].get("text", "#17202a")}, esc(label)))
        values = band_entities[compartment]
        for index, entity in enumerate(values):
            row = index // columns
            row_start = row * columns
            count = min(columns, len(values) - row_start)
            col = index % columns
            row_entities = values[row_start:row_start + count]
            row_width = sum(entity_sizes[item["id"]][0] for item in row_entities) + max(0, count - 1) * column_gap
            x = margin * 2 + (plot_width - row_width) / 2 + sum(entity_sizes[item["id"]][0] + column_gap for item in row_entities[:col])
            item_width, item_height = entity_sizes[entity["id"]]
            center_y = y + 40 + row * (max_entity_height + row_gap) + max_entity_height / 2
            if entity.get("membrane_spanning") is True and is_membrane:
                center_y = y + band_height / 2
            box = {"x": x, "y": center_y - item_height / 2, "width": item_width, "height": item_height}
            positions[entity["id"]] = box
        y += band_height
    entities_svg: list[str] = []
    mapping_records: dict[str, list[dict[str, Any]]] = {}
    for eid in panel["entity_ids"]:
        entity = entity_by_id[eid]
        box = dict(positions[eid])
        visual: dict[str, Any] = {}
        applied: list[dict[str, Any]] = []
        display_label = entity["label"]
        for mapping in sorted((m for m in used_mappings if m.get("entity_id") == eid), key=lambda m: m["id"]):
            value, visual_value, fraction = mapped_value(entity, mapping, style)
            policy = MISSING_ALIASES.get(mapping.get("missing_value", "unknown"), "hatch")
            record = {"id": mapping["id"], "encoding": mapping["encoding"], "source_encoding": mapping.get("source_encoding"), "column": mapping["column"], "value": value, "visual_value": visual_value, "normalized": fraction, "missing_policy": policy}
            applied.append(record)
            if visual_value is None:
                if policy == "gray":
                    if mapping["encoding"] in {"fill", "stroke"}:
                        visual[mapping["encoding"]] = "#BDBDBD"
                elif policy == "hatch" and mapping["encoding"] == "fill":
                    visual["fill"] = "url(#hatch:missing)"
                    visual["stroke-dasharray"] = "2 2"
                continue
            if mapping["encoding"] == "fill":
                visual["fill"] = visual_value
            elif mapping["encoding"] == "stroke":
                visual["stroke" if isinstance(visual_value, str) else "stroke-width"] = visual_value
            elif mapping["encoding"] == "stroke_width":
                visual["stroke-width"] = visual_value
            elif mapping["encoding"] == "opacity":
                visual["opacity"] = visual_value
            elif mapping["encoding"] == "shape":
                visual["shape"] = visual_value
            elif mapping["encoding"] == "label":
                display_label = str(visual_value)
            # Size was already applied to entity_sizes before layout.
        if entity.get("membrane_spanning") is True:
            # Reapply after size mappings so no mapping can collapse a required crossing.
            box["y"], bottom = spanning_vertical_bounds(entity, band_boxes)
            box["height"] = bottom - box["y"]
        positions[eid] = box
        mapping_records[eid] = applied
        kind_config = style.get("entity_kinds", {}).get(entity["kind"], {})
        group_attributes = {
            "id": f"entity:{eid}:{entity['kind']}", "class": "entity-glyph", "data-entity-id": eid,
            "data-kind": entity["kind"], "data-entity-type": entity.get("entity_type", entity["kind"]), "data-compartment": entity["compartment"], "data-confidence": json_attr(entity["confidence"]),
            "data-species": json_attr(entity.get("species", ir.get("species"))), "data-database-id": entity.get("database_id"), "data-identity-status": entity.get("identity_status", "unverified"),
            "data-source-ref": json_attr(entity["source_ref"]), "data-evidence-ref": json_attr(entity.get("evidence_ref")), "data-evidence-refs": json_attr(entity.get("evidence_refs")),
            "data-membrane-spanning": str(entity.get("membrane_spanning") is True).lower(), "data-spans": json_attr(entity.get("spans")), "data-membrane": entity.get("membrane"),
            "data-topology-rank": ranks[eid], "data-bbox": json_attr(box), "data-mappings": json_attr(applied),
        }
        content = [shape_svg(entity, box, kind_config, visual)]
        text_attributes = {"x": box["x"] + box["width"] / 2, "y": box["y"] + box["height"] / 2 + 5, "text-anchor": "middle", "font-size": 14, "fill": contrasting_text(visual.get("fill", kind_config.get("fill"))), "data-original-label": entity["label"]}
        type_style = entity_typography(entity)
        if type_style.get("font_style") != "normal":
            text_attributes["font-style"] = type_style["font_style"]
        content.append(element("text", text_attributes, esc(display_label)))
        missing_channels = [record["encoding"] for record in applied if record.get("value") is None and record.get("missing_policy") == "hatch"]
        if missing_channels:
            content.append(element("text", {"class": "missing-value", "x": box["x"] + box["width"] - 3, "y": box["y"] - 5, "font-size": 14, "font-weight": "bold", "fill": "#9E6A00", "data-channels": json_attr(missing_channels)}, "?"))
        if entity.get("complex_members"):
            content.append(element("title", {}, esc("Members: " + ", ".join(map(str, entity["complex_members"])))))
        entities_svg.append(element("g", group_attributes, "".join(content)))
    defs: list[str] = []
    if any(MISSING_ALIASES.get(mapping.get("missing_value", "unknown")) == "hatch" for mapping in used_mappings):
        defs.append(element("pattern", {"id": "hatch:missing", "width": 8, "height": 8, "patternUnits": "userSpaceOnUse"}, element("rect", {"width": 8, "height": 8, "fill": "#FFFFFF"}) + element("path", {"d": "M 0 8 L 8 0", "stroke": "#777777", "stroke-width": 1})))
    relation_configs: dict[str, dict[str, Any]] = {}
    marker_configs: dict[tuple[str, str], dict[str, Any]] = {}
    for relation in used_relations:
        config = legend_relation_config(relation)
        relation_configs[relation] = config
        marker_configs[(relation, str(config.get("marker", "")).lower())] = config
    for eid in panel["edges"]:
        edge = edge_by_id[eid]
        config = apply_edge_mappings(edge, relation_style(style, edge["relation"], evidence_level(edge), edge), used_mappings, style)[0]
        marker_configs[(edge["relation"], str(config.get("marker", "")).lower())] = config
    for (relation, _marker), config in sorted(marker_configs.items()):
        definition = marker_def(relation, config)
        if definition:
            defs.append(definition)
    edges_svg: list[str] = []
    annotations: list[str] = []
    pair_totals: dict[tuple[str, str], int] = {}
    for eid in panel["edges"]:
        edge = edge_by_id[eid]
        key = (edge["source"], edge["target"])
        pair_totals[key] = pair_totals.get(key, 0) + 1
    pair_seen: dict[tuple[str, str], int] = {}
    occupied_label_boxes: list[tuple[float, float, float, float]] = []
    for edge_index, eid in enumerate(sorted(panel["edges"])):
        edge = edge_by_id[eid]
        source, target = edge["source"], edge["target"]
        source_box = positions[source]
        source_cx, source_cy = box_center(source_box)
        target_present = target in positions
        if target_present:
            target_box = positions[target]
            target_cx, target_cy = box_center(target_box)
        else:
            target_cx, target_cy = margin * 2 + plot_width - 10, source_cy + ((edge_index % 5) - 2) * 20
            annotations.append(element("text", {"x": target_cx - 5, "y": target_cy - 10, "text-anchor": "end", "font-size": 11, "class": "external-endpoint", "data-endpoint-ref": target}, esc(f"→ {entity_by_id[target]['label']} (other panel)")))
        feedback = edge.get("feedback") is not None or (edge["relation"] not in {"unknown", "uncertain"} and evidence_level(edge) != "uncertain" and target_present and ranks[target] <= ranks[source] and source != target)
        fanout = ((edge_index % 7) - 3) * 9
        label_x, label_y = source_cx, source_cy - 12
        if source == target:
            sx, sy = source_box["x"] + source_box["width"] * 0.25, source_box["y"]
            tx, ty = source_box["x"] + source_box["width"] * 0.75, source_box["y"]
            control_1 = (sx - 60, sy - 100)
            control_2 = (tx + 60, ty - 100)
            path = f"M {sx} {sy} C {control_1[0]} {control_1[1]}, {control_2[0]} {control_2[1]}, {tx} {ty}"
            label_x, label_y = (sx + 3 * control_1[0] + 3 * control_2[0] + tx) / 8, (sy + 3 * control_1[1] + 3 * control_2[1] + ty) / 8 - 8
        else:
            sx, sy = box_boundary(source_box, target_cx, target_cy)
            if target_present:
                tx, ty = box_boundary(target_box, source_cx, source_cy)
            else:
                tx, ty = target_cx, target_cy
            if feedback:
                direction = -1 if edge_index % 2 == 0 else 1
                control_x = min(sx, tx) - 100 if direction < 0 else max(sx, tx) + 100
                control_1 = (control_x, sy + fanout)
                control_2 = (control_x, ty + fanout)
                path = f"M {sx} {sy} C {control_1[0]} {control_1[1]}, {control_2[0]} {control_2[1]}, {tx} {ty}"
                label_x = (sx + 3 * control_1[0] + 3 * control_2[0] + tx) / 8
                label_y = (sy + 3 * control_1[1] + 3 * control_2[1] + ty) / 8 - 8
            else:
                control_1 = (sx, (sy + ty) / 2 + fanout)
                control_2 = (tx, (sy + ty) / 2 + fanout)
                start_y = sy + fanout
                path = f"M {sx} {start_y} C {control_1[0]} {control_1[1]}, {control_2[0]} {control_2[1]}, {tx} {ty}"
                label_x = (sx + 3 * control_1[0] + 3 * control_2[0] + tx) / 8
                label_y = (start_y + 3 * control_1[1] + 3 * control_2[1] + ty) / 8 - 8
        pair_key = (source, target)
        occurrence = pair_seen.get(pair_key, 0)
        pair_seen[pair_key] = occurrence + 1
        pair_count = pair_totals[pair_key]
        if pair_count > 1 and source != target:
            dx, dy = target_cx - source_cx, target_cy - source_cy
            length = math.hypot(dx, dy)
            if length > 1e-9:
                offset = (occurrence - (pair_count - 1) / 2) * 24
                label_x += -dy / length * offset
                label_y += dx / length * offset
        label_x = min(max(label_x, margin + 20), width - legend_width - 20)
        label_y = min(max(label_y, margin + 12), height - 30)
        config, edge_mapping_records = apply_edge_mappings(edge, relation_style(style, edge["relation"], evidence_level(edge), edge), used_mappings, style)
        mapping_records[f"edge:{eid}"] = edge_mapping_records
        group_attributes = {
            "id": f"edge:{eid}:{edge['relation']}", "class": "edge-glyph", "data-edge-id": eid,
            "data-source": source, "data-target": target, "data-target-present": str(target_present).lower(),
            "data-relation": edge["relation"], "data-relation-parents": json_attr(RELATION_REGISTRY[edge["relation"]].get("parent")), "data-evidence": evidence_level(edge), "data-directness": evidence_level(edge), "data-condition": edge.get("condition"), "data-feedback": edge.get("feedback"),
            "data-causal": json_attr(edge.get("causal")), "data-negated": str(edge.get("negated") is True).lower(), "data-scope": edge.get("scope"), "data-polarity": edge.get("polarity"), "data-mappings": json_attr(edge_mapping_records),
            "data-confidence": json_attr(edge["confidence"]), "data-source-ref": json_attr(edge["source_ref"]),
            "data-evidence-ref": json_attr(edge.get("evidence_ref")), "data-evidence-refs": json_attr(edge.get("evidence_refs")),
        }
        line_attributes = {
            "class": "edge-line", "d": path, "fill": "none", "stroke": config.get("color", "#333333"),
            "stroke-width": config.get("width", 2), "stroke-dasharray": config.get("dash"), "opacity": config.get("opacity"),
            "marker-end": marker_reference(edge["relation"], config), "data-relation-style": json_attr(config),
        }
        label = str(config["label_override"]) if config.get("label_override") is not None else concise_edge_label(edge, config)
        label_width = max(18.0, visual_units(label) * 12.0)
        candidate_offsets = [(0, 0), (0, -24), (0, 24), (-32, -30), (32, -30), (-48, 32), (48, 32), (0, -48), (0, 48), (-70, 0), (70, 0)]
        candidate_offsets += [(radius * math.cos(angle * math.pi / 8), radius * math.sin(angle * math.pi / 8)) for radius in (70, 100, 140, 190, 250) for angle in range(16)]
        chosen_box = None
        for dx, dy in candidate_offsets:
            candidate_x = max(margin + label_width / 2, min(width - legend_width - label_width / 2, label_x + dx))
            candidate_y = max(margin + 12, min(height - 30, label_y + dy))
            candidate_box = (candidate_x - label_width / 2, candidate_y - 11, candidate_x + label_width / 2, candidate_y + 4)
            overlaps = lambda a, b: a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]
            if any(overlaps(candidate_box, box) for box in occupied_label_boxes):
                continue
            if any(overlaps(candidate_box, (b["x"] - 2, b["y"] - 2, b["x"] + b["width"] + 2, b["y"] + b["height"] + 2)) for b in positions.values()):
                continue
            label_x, label_y, chosen_box = candidate_x, candidate_y, candidate_box
            break
        if chosen_box is None:
            chosen_box = (label_x - label_width / 2, label_y - 11, label_x + label_width / 2, label_y + 4)
        occupied_label_boxes.append(chosen_box)
        content = [element("path", line_attributes), element("text", {"class": "edge-label", "x": label_x, "y": label_y, "text-anchor": "middle", "font-size": 12, "fill": config.get("color", "#333333"), "opacity": config.get("opacity"), "stroke": "#FFFFFF", "stroke-width": 2.6, "paint-order": "stroke", "stroke-linejoin": "round"}, esc(label))]
        missing_edge_channels = [record["encoding"] for record in edge_mapping_records if record.get("value") is None and record.get("missing_policy") == "hatch"]
        if missing_edge_channels:
            content.append(element("text", {"class": "missing-value", "x": label_x, "y": label_y - 16, "text-anchor": "middle", "font-size": 14, "font-weight": "bold", "fill": "#9E6A00", "data-channels": json_attr(missing_edge_channels)}, "?"))
        edges_svg.append(element("g", group_attributes, "".join(content)))
    legend: list[str] = [element("text", {"x": width - legend_width, "y": margin + 20, "font-size": 17, "font-weight": "bold"}, "Legend")]
    legend_y = margin + 52
    for kind in used_kinds:
        x = width - legend_width
        kind_config = style.get("entity_kinds", {}).get(kind, {})
        swatch = shape_svg({"kind": kind}, {"x": x, "y": legend_y - 14, "width": 36, "height": 24}, kind_config, {})
        label = element("text", {"x": x + 48, "y": legend_y + 5, "font-size": 12}, esc(kind.replace("_", " ")))
        legend.append(element("g", {"id": f"legend:kind:{kind}", "class": "legend-kind", "data-kind": kind}, swatch + label))
        legend_y += 36
    for relation in used_relations:
        config = legend_relation_config(relation)
        evidence_used = sorted({evidence_level(edge_by_id[eid]) for eid in panel["edges"] if edge_by_id[eid]["relation"] == relation})
        # Direct evidence preserves the relation's own solid/dotted/dashed semantics;
        # indirect/uncertain evidence dashes are independently labelled below.
        line = element("line", {"class": "legend-relation-line", "x1": width - legend_width, "y1": legend_y, "x2": width - legend_width + 62, "y2": legend_y, "stroke": config.get("color"), "stroke-width": config.get("width", 2), "stroke-dasharray": config.get("dash"), "opacity": config.get("opacity"), "marker-end": marker_reference(relation, config), "data-relation-style": json_attr(config)})
        label_text, label_lines = multiline_text(width - legend_width + 76, legend_y + 5, f"{config.get('label', relation)} [{', '.join(evidence_used)}]", (legend_width - 86) / 12, 12, 15)
        legend.append(element("g", {"id": f"legend:relation:{relation}", "class": "legend-relation", "data-relation": relation, "data-evidence": json_attr(evidence_used)}, line + label_text))
        legend_y += max(48, 18 + label_lines * 15)
    for level in used_evidence:
        x = width - legend_width
        dash = style.get("evidence", {}).get(level)
        line = element("line", {"class": "legend-evidence-line", "x1": x, "y1": legend_y, "x2": x + 62, "y2": legend_y, "stroke": style["colors"].get("text", "#17202a"), "stroke-width": 2, "stroke-dasharray": dash, "data-evidence-style": json_attr({"dash": dash})})
        text, evidence_lines = multiline_text(x + 76, legend_y + 5, evidence_label(style, level), (legend_width - 86) / 12, 12, 15)
        legend.append(element("g", {"id": f"legend:evidence:{level}", "class": "legend-evidence", "data-evidence": level, "data-dash": json_attr(dash)}, line + text))
        legend_y += max(42, 18 + evidence_lines * 15)
    for mapping in sorted(used_mappings, key=lambda m: m["id"]):
        x = width - legend_width
        label = mapping.get("legend_label") or f"{mapping['column']} → {mapping['encoding']}"
        details = f"scale={mapping.get('scale')}; domain={json_attr(mapping.get('domain'))}; range={json_attr(mapping.get('range'))}"
        if mapping.get("units"):
            details += f"; units={mapping['units']}"
        title_text, title_lines = multiline_text(x, legend_y, label, (legend_width - 10) / 12, 12, 15, **{"font-weight": "bold"})
        details_y = legend_y + 8 + title_lines * 15
        details_text, details_lines = multiline_text(x, details_y, details, (legend_width - 10) / 10, 10, 13)
        content = [title_text, details_text]
        swatch_y = details_y + details_lines * 13 + 5
        resolved_stops: list[str] | None = None
        if mapping["encoding"] == "fill" and mapping.get("scale") != "identity":
            resolved_stops = resolved_color_stops(mapping, style) if mapping.get("scale") not in {"categorical", "ordinal"} else list(mapping["range"])
            for index, color in enumerate(resolved_stops):
                content.append(element("rect", {"class": "legend-data-swatch", "x": x + index * 34, "y": swatch_y, "width": 34, "height": 12, "fill": color, "stroke": "none"}))
        else:
            sample = mapping.get("range", [None])[0] if isinstance(mapping.get("range"), list) and mapping.get("range") else (mapping.get("domain", [None])[0] if mapping.get("scale") == "identity" else None)
            channel = mapping["encoding"]
            if channel in {"stroke", "stroke_width", "opacity", "line_style", "marker"}:
                sample_config = {"color": sample if channel == "stroke" else "#334155", "width": sample if channel == "stroke_width" else 2, "opacity": sample if channel == "opacity" else None, "marker": sample if channel == "marker" else "none", "dash": LINE_STYLES.get(sample) if channel == "line_style" else None}
                content.append(element("line", {"class": "legend-data-swatch", "x1": x, "y1": swatch_y + 6, "x2": x + 70, "y2": swatch_y + 6, "stroke": sample_config["color"], "stroke-width": sample_config["width"], "opacity": sample_config["opacity"], "stroke-dasharray": sample_config["dash"], "marker-end": marker_reference(mapping["id"], sample_config) if channel == "marker" and sample else None, "data-visual-value": sample}))
                if channel == "marker" and sample:
                    defs.append(marker_def(mapping["id"], sample_config))
            elif channel == "shape":
                content.append(shape_svg({"kind": "other"}, {"x": x, "y": swatch_y, "width": 70, "height": 18}, {}, {"shape": sample}))
            elif channel == "label":
                content.append(element("text", {"class": "legend-data-swatch", "x": x, "y": swatch_y + 12, "font-size": 11, "data-visual-value": sample}, esc(str(sample))))
            else:
                content.append(element("rect", {"class": "legend-data-swatch", "x": x, "y": swatch_y, "width": 70, "height": 12, "fill": "#ffffff", "stroke": "#334155", "data-visual-value": sample}))
        if mapping.get("scale") in {"linear", "log", "symlog"}:
            low, high = float(mapping["domain"][0]), float(mapping["domain"][1])
            transform = {"log": math.log, "symlog": math.asinh}.get(mapping["scale"], lambda item: item)
            inverse = {"log": math.exp, "symlog": math.sinh}.get(mapping["scale"], lambda item: item)
            tick_count = int(style.get("data", {}).get("legend_ticks", 5))
            tick_values = [inverse(transform(low) + (transform(high) - transform(low)) * index / (tick_count - 1)) for index in range(tick_count)] if tick_count > 1 else [low]
            tick_spacing = min(80.0, (legend_width - 20) / max(1, tick_count - 1))
            for index, tick in enumerate(tick_values):
                tick_x = x + index * tick_spacing
                tick_text = f"{tick:.4g}"
                content.append(element("text", {"class": "legend-data-tick", "data-value": tick_text, "x": tick_x, "y": swatch_y + 27, "font-size": 9, "text-anchor": "middle"}, esc(tick_text)))
        legend.append(element("g", {"id": f"legend:data:{mapping['id']}", "class": "legend-data", "data-mapping-id": mapping["id"], "data-entity-id": mapping.get("entity_id"), "data-edge-id": mapping.get("edge_id"), "data-missing-policy": mapping.get("missing_value", "unknown"), "data-encoding": mapping["encoding"], "data-source-encoding": mapping.get("source_encoding"), "data-column": mapping["column"], "data-domain": json_attr(mapping.get("domain")), "data-range": json_attr(mapping.get("range")), "data-resolved-stops": json_attr(resolved_stops), "data-scale": mapping.get("scale"), "data-units": mapping.get("units")}, "".join(content)))
        legend_y = swatch_y + 52
    evidence_items = sorted({evidence_level(edge_by_id[eid]) for eid in panel["edges"]})
    annotations.extend(element("text", {"x": margin, "y": height - 12, "font-size": 10, "class": "evidence-note"}, esc(f"Evidence line styles: {', '.join(evidence_items) or 'none'}; source references and confidence are embedded in metadata and data attributes.")) for _ in [0])
    metadata = {
        "ir": ir,
        "case_id": ir["case_id"], "title": ir["title"], "species": ir["species"], "branch": ir.get("branch", "mechanism"), "generator": {"name": "render.py", "version": VERSION},
        "panel": {"id": panel["id"], "title": panel["title"], "entity_ids": panel["entity_ids"], "edge_ids": panel["edges"]},
        "sources": ir["sources"], "evidence_ledger": ir.get("evidence_ledger", []),
        "entities": [{"id": e["id"], "source_ref": e["source_ref"], "evidence_ref": e.get("evidence_ref"), "evidence_refs": e.get("evidence_refs"), "confidence": e["confidence"], "uncertainty": e.get("uncertainty"), "membrane_spanning": e.get("membrane_spanning", False), "spans": e.get("spans"), "membrane": e.get("membrane")} for e in ir["entities"] if e["id"] in selected],
        "edges": [{"id": e["id"], "source_ref": e["source_ref"], "evidence_ref": e.get("evidence_ref"), "evidence_refs": e.get("evidence_refs"), "confidence": e["confidence"], "condition": e.get("condition"), "evidence": evidence_level(e)} for e in ir["edges"] if e["id"] in panel["edges"]],
        "data_mappings": [{"id": m["id"], "source_ref": m["source_ref"], "evidence_ref": m.get("evidence_ref"), "evidence_refs": m.get("evidence_refs")} for m in used_mappings],
    }
    background = element("rect", {"id": "canvas:background", "x": 0, "y": 0, "width": width, "height": height, "fill": style["colors"].get("background", "#FFFFFF")})
    layers = [
        element("g", {"id": "layer:compartments"}, background + "".join(compartments_svg)),
        element("g", {"id": "layer:edges"}, "".join(edges_svg)),
        element("g", {"id": "layer:entities"}, "".join(entities_svg)),
        element("g", {"id": "layer:legend"}, "".join(legend)),
        element("g", {"id": "layer:annotations"}, "".join(annotations)),
    ]
    css = f"text {{ font-family: {style['fonts']['stack']}; }} .entity-glyph text, .edge-label {{ stroke: none; }}"
    svg = '<?xml version="1.0" encoding="UTF-8"?>\n' + element("svg", {
        "xmlns": "http://www.w3.org/2000/svg", "version": "1.1", "width": round(width, 3), "height": round(height, 3),
        "viewBox": f"0 0 {round(width, 3)} {round(height, 3)}", "data-case-id": ir["case_id"], "data-panel-id": panel["id"], "data-generator-version": VERSION,
    }, element("title", {}, esc(panel["title"])) + element("desc", {}, esc(ir["title"])) + element("metadata", {"id": "metadata:mechanism"}, esc(json.dumps(metadata, ensure_ascii=False, sort_keys=True))) + element("defs", {}, element("style", {}, esc(css)) + "".join(defs)) + "".join(layers)) + "\n"
    record = {"panel_id": panel["id"], "title": panel["title"], "width": width, "height": height, "entity_ids": panel["entity_ids"], "edge_ids": panel["edges"], "bands": band_boxes, "positions": positions, "mapping_records": mapping_records, "relation_styles": relation_configs}
    return svg, record


def numeric_canvas(style: dict[str, Any]) -> None:
    canvas = style.get("canvas")
    if not isinstance(canvas, dict):
        raise ValueError("style.canvas must be an object")
    for key, default in DEFAULT_STYLE["canvas"].items():
        value = canvas.get(key, default)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
            raise ValueError(f"style.canvas.{key} must be a positive number")
        canvas[key] = value
    if not isinstance(style.get("fonts", {}).get("stack"), str) or not style["fonts"]["stack"]:
        raise ValueError("style.fonts.stack must be a nonempty replaceable font stack")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate mechanism IR and render deterministic layered SVG; no raster content is embedded. Panels are used when IR panels exist or the entity limit is exceeded.")
    parser.add_argument("--ir", required=True, help="Mechanism IR JSON input")
    parser.add_argument("--style", required=True, help="Shared style JSON; relation and legend styling both come from this file")
    parser.add_argument("--input", help="Optional real input root for locator and mechanism data-cell read-back")
    parser.add_argument("--schema", help="JSON Schema path; defaults to the packaged mechanism schema")
    parser.add_argument("--output", required=True, help="Output directory for mechanism.svg or panel-*.svg and render-record.json")
    parser.add_argument("--template", help="Optional JSON object with canvas/layout scalar overrides; arbitrary SVG templates are rejected")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output = Path(args.output).expanduser().resolve()
    record_path = output / "render-record.json"
    warnings: list[str] = []
    try:
        output.mkdir(parents=True, exist_ok=True)
        ir = load_json(Path(args.ir))
        errors = validate_ir(ir)
        schema_path = Path(args.schema).expanduser().resolve() if args.schema else Path(__file__).resolve().parents[1] / "schema" / "mechanism.schema.json"
        if schema_path.is_file():
            errors.extend(schema_validation_errors(ir, schema_path))
        else:
            errors.append(f"Packaged JSON Schema is missing: {schema_path}")
        if args.input:
            errors.extend(source_bound_errors(ir, Path(args.input).expanduser().resolve()))
        if errors:
            raise ValueError("IR validation failed:\n - " + "\n - ".join(errors))
        loaded_style = load_json(Path(args.style))
        if not isinstance(loaded_style, dict):
            raise ValueError("Style must be a JSON object")
        style = merge(DEFAULT_STYLE, loaded_style)
        if set(style.get("relations", {})) != RELATIONS:
            raise ValueError(f"Style relations must exactly cover canonical types: {sorted(RELATIONS)}")
        if not EVIDENCE_LEVELS.issubset(style.get("evidence", {})):
            raise ValueError("Style evidence must define direct, indirect, and uncertain dashes")
        if args.template:
            template = load_json(Path(args.template))
            if not isinstance(template, dict):
                raise ValueError("Template must be a JSON object with canvas/layout overrides, not an SVG template")
            overrides = template.get("canvas", template.get("layout", template))
            if not isinstance(overrides, dict) or any(key not in DEFAULT_STYLE["canvas"] for key in overrides):
                raise ValueError("Template overrides may contain only known canvas keys")
            style["canvas"] = merge(style["canvas"], overrides)
        numeric_canvas(style)
        maximum = int(style["canvas"]["max_entities_per_panel"])
        panels = panel_plan(ir, maximum)
        if len(panels) > 1:
            warnings.append("Edges are assigned to the source entity panel; an absent target is shown as a labelled external endpoint so each IR entity and edge appears exactly once.")
        files: list[dict[str, Any]] = []
        panel_records: list[dict[str, Any]] = []
        for index, panel in enumerate(panels, 1):
            svg, panel_record = build_svg(ir, style, panel, panels)
            filename = "mechanism.svg" if len(panels) == 1 else f"panel-{index:03d}-{slug(panel['id'])}.svg"
            path = output / filename
            atomic_text(path, svg)
            files.append({"path": str(path), "filename": filename, "panel_id": panel["id"], "sha256": sha256(path), "size": path.stat().st_size})
            panel_record["filename"] = filename
            panel_records.append(panel_record)
        record = {
            "status": "success", "generator": {"name": "render.py", "version": VERSION}, "case_id": ir["case_id"],
            "mode": "single" if len(panels) == 1 else "panels", "files": files, "panels": panel_records,
            "canvas": style["canvas"], "dimensions": [{"filename": p["filename"], "width": p["width"], "height": p["height"]} for p in panel_records],
            "layout": {"compartment_order": "kind rank extracellular/membrane/cytoplasm/nucleus/organelle/tissue/other/unknown, then explicit order, then id", "topology": "deterministic Kahn ranks; feedback, unknown/uncertain relations, and uncertain-evidence edges excluded from ranking", "branch_fanout": "stable edge-ID ordering with deterministic offsets", "feedback": "cubic return curves", "edge_anchors": "shape bounding-box boundaries; self loops use top-edge anchors"},
            "limitations": ["Nine declared data encodings are implemented within registry target limits; arbitrary source-SVG template rendering is not supported."],
            "export_relevant": {"svg_units": "CSS pixels", "viewBox": True, "raster_images": False, "recommended_dpi": 300, "font_stack": style["fonts"]["stack"]},
            "style_sha256": sha256(Path(args.style)), "ir_sha256": sha256(Path(args.ir)), "warnings": warnings, "errors": [],
        }
        atomic_json(record_path, record)
        print(f"Rendered {len(files)} SVG file(s) to {output}")
        return 0
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        try:
            output.mkdir(parents=True, exist_ok=True)
            atomic_json(record_path, {"status": "failed", "generator": {"name": "render.py", "version": VERSION}, "files": [], "warnings": warnings, "errors": [message]})
        except Exception as secondary:
            print(f"ERROR: could not save render failure record: {secondary}", file=sys.stderr)
        print(f"ERROR: render failed: {message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
