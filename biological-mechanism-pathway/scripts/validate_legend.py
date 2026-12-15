#!/usr/bin/env python3
"""Independent SVG legend/data-channel read-back for mechanism generation.

This validator deliberately reads emitted geometry/text and does not inspect the
renderer call stack. It does not judge whether the underlying biology is true.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import re
from typing import Any
import xml.etree.ElementTree as ET

from ontology import ENCODINGS, LINE_STYLES, MISSING_ALIASES, canonical_encoding

VERSION = "3.0.0"
SHAPES = {"rect", "roundrect", "rounded", "rounded_rect", "ellipse", "oval", "diamond", "hexagon", "pentagon", "gene", "cell", "organelle", "receptor"}


def local(node: ET.Element) -> str:
    return node.tag.rsplit("}", 1)[-1]


def close(actual: Any, expected: Any) -> bool:
    try:
        return math.isclose(float(actual), float(expected), rel_tol=1e-8, abs_tol=1e-6)
    except (TypeError, ValueError):
        return False


def category(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def color_mix(stops: list[str], fraction: float) -> str:
    if len(stops) == 1:
        return stops[0]
    scaled = min(1.0, max(0.0, fraction)) * (len(stops) - 1)
    left = min(int(scaled), len(stops) - 2)
    part = scaled - left
    a = [int(stops[left][i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(stops[left + 1][i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(a[i] + (b[i] - a[i]) * part):02x}" for i in range(3))


def normalize(mapping: dict[str, Any]) -> dict[str, Any]:
    result = dict(mapping)
    raw = mapping.get("encoding")
    channel = canonical_encoding(raw)
    values = mapping.get("range")
    if raw == "stroke_width" or (raw == "stroke" and isinstance(values, list) and values and all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in values)):
        channel = "stroke_width"
    if channel not in ENCODINGS:
        raise ValueError(f"unsupported channel {raw!r}")
    result["encoding"] = channel
    result["source_encoding"] = raw
    scale = mapping.get("scale")
    domain = mapping.get("domain")
    if scale not in {"linear", "log", "symlog", "ordinal", "categorical", "identity"} or not isinstance(domain, list) or not domain:
        raise ValueError("invalid scale/domain")
    if scale in {"categorical", "ordinal"}:
        if not isinstance(values, list) or len(values) != len(domain) or len({category(item) for item in domain}) != len(domain):
            raise ValueError("categorical domain/range mismatch")
        if channel == "shape" and not all(item in SHAPES for item in values):
            raise ValueError("unsupported shape range")
        if channel == "line_style" and not all(item in LINE_STYLES for item in values):
            raise ValueError("unsupported line-style range")
    elif scale != "identity":
        if len(domain) != 2 or not all(isinstance(item, (int, float)) and not isinstance(item, bool) and math.isfinite(item) for item in domain):
            raise ValueError("continuous domain must contain two finite numbers")
        if channel in {"shape", "label", "marker", "line_style"}:
            raise ValueError(f"{channel} does not support continuous scales")
        if channel not in {"fill", "stroke"} and (not isinstance(values, list) or len(values) != 2):
            raise ValueError("continuous numeric channel requires two range endpoints")
    if mapping.get("missing_value", "unknown") not in MISSING_ALIASES:
        raise ValueError("unsupported missing-value policy")
    if not mapping.get("evidence_refs") and not mapping.get("source_ref"):
        raise ValueError("mapping lacks evidence")
    return result


def visual(target: dict[str, Any], mapping: dict[str, Any], colormap: list[str]) -> Any:
    mapping = normalize(mapping)
    value = target.get("data", {}).get(mapping.get("column"))
    if value is None:
        return None
    scale = mapping["scale"]
    if scale == "identity":
        return value
    domain, values = mapping["domain"], mapping.get("range")
    if scale in {"categorical", "ordinal"}:
        return values[[category(item) for item in domain].index(category(value))]
    low, high = float(domain[0]), float(domain[1])
    number = float(value)
    transform = {"log": math.log, "symlog": math.asinh}.get(scale, lambda item: item)
    fraction = min(1.0, max(0.0, (transform(number) - transform(low)) / (transform(high) - transform(low))))
    channel = mapping["encoding"]
    if channel == "fill":
        return color_mix(values or colormap, fraction)
    if channel == "stroke" and values and all(isinstance(item, str) for item in values):
        return color_mix(values, fraction)
    return float(values[0]) + fraction * (float(values[1]) - float(values[0]))


def bounds(node: ET.Element) -> tuple[float, float, float, float] | None:
    try:
        if local(node) == "rect":
            x, y, w, h = float(node.get("x", 0)), float(node.get("y", 0)), float(node.get("width")), float(node.get("height"))
            return x, y, x + w, y + h
        if local(node) == "ellipse":
            cx, cy, rx, ry = (float(node.get(key)) for key in ("cx", "cy", "rx", "ry"))
            return cx - rx, cy - ry, cx + rx, cy + ry
        if local(node) == "polygon":
            values = [float(item) for item in re.split(r"[\s,]+", node.get("points", "").strip())]
            return min(values[0::2]), min(values[1::2]), max(values[0::2]), max(values[1::2])
    except (TypeError, ValueError):
        return None
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Independently verify actual mechanism SVG mapping and legend coverage")
    parser.add_argument("--ir", required=True)
    parser.add_argument("--svg", required=True, action="append", nargs="+")
    parser.add_argument("--style", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    spec = json.loads(Path(args.ir).read_text(encoding="utf-8"))
    style = json.loads(Path(args.style).read_text(encoding="utf-8"))
    checks = []
    errors = []
    def check(name: str, condition: bool, detail: str) -> None:
        checks.append({"name": name, "status": "passed" if condition else "failed", "detail": detail})
        if not condition:
            errors.append({"check": name, "message": detail})
    try:
        mappings = {item["id"]: item for item in spec.get("data_mappings", [])}
        for mapping in mappings.values():
            normalize(mapping)
        entities = {item["id"]: item for item in spec.get("entities", [])}
        edges = {item["id"]: item for item in spec.get("edges", [])}
        colormap = style.get("data", {}).get("continuous_colormap", ["#2166ac", "#f7f7f7", "#b2182b"])
        svg_values = [value for group in args.svg for value in group]
        for svg_value in svg_values:
            root = ET.parse(svg_value).getroot()
            nodes = [node for node in root.iter() if node.get("id")]
            ids = {node.get("id"): node for node in nodes}
            drawn_entities = {node.get("data-entity-id"): node for node in nodes if node.get("class") == "entity-glyph"}
            drawn_edges = {node.get("data-edge-id"): node for node in nodes if node.get("class") == "edge-glyph"}
            expected = {mid for mid, mapping in mappings.items() if mapping.get("entity_id") in drawn_entities or mapping.get("edge_id") in drawn_edges}
            observed = {key[len("legend:data:"):] for key in ids if key.startswith("legend:data:")}
            check(f"legend.coverage.{svg_value}", observed == expected, f"Actual mapping legends {sorted(observed)} must equal {sorted(expected)}")
            for mid, raw_mapping in mappings.items():
                mapping = normalize(raw_mapping)
                target_id = mapping.get("entity_id", mapping.get("edge_id"))
                target = entities.get(target_id, edges.get(target_id, {}))
                if MISSING_ALIASES[mapping.get("missing_value", "unknown")] == "omit" and target.get("data", {}).get(mapping.get("column")) is None:
                    absent = target_id not in drawn_entities and target_id not in drawn_edges and mid not in observed
                    check(f"mapping.omitted.{mid}", absent, f"Missing mapping {mid} with omit policy must remove its target and legend, not draw a default glyph")
            for mid in sorted(expected):
                mapping = normalize(mappings[mid])
                target_kind = "edge" if mapping.get("edge_id") is not None else "entity"
                check(f"mapping.applicability.{mid}", target_kind in ENCODINGS[mapping["encoding"]]["applies_to"], f"Mapping {mid} channel must apply to {target_kind}")
                check(f"mapping.gray_applicability.{mid}", MISSING_ALIASES[mapping.get("missing_value", "unknown")] != "gray" or mapping["encoding"] in {"fill", "stroke"}, f"Mapping {mid} gray policy applies only to fill/stroke")
                legend = ids.get(f"legend:data:{mid}")
                check(f"legend.exists.{mid}", legend is not None, f"Mapping {mid} requires one actual legend")
                if legend is None:
                    continue
                check(f"legend.channel.{mid}", legend.get("data-encoding") == mapping["encoding"] and legend.get("data-source-encoding") == mapping["source_encoding"], f"Legend channel {mid} must match normalized/source encoding")
                check(f"legend.domain.{mid}", json.loads(legend.get("data-domain", "null")) == mapping.get("domain") and json.loads(legend.get("data-range", "null")) == mapping.get("range"), f"Legend {mid} domain/range must be exact")
                target_id = mapping.get("entity_id", mapping.get("edge_id"))
                target = entities.get(target_id, edges.get(target_id, {}))
                group = drawn_entities.get(target_id, drawn_edges.get(target_id))
                records = json.loads(group.get("data-mappings", "[]")) if group is not None else []
                matches = [record for record in records if record.get("id") == mid]
                check(f"mapping.record.{mid}", len(matches) == 1, f"Mapping {mid} must occur once on its actual target")
                if not matches or group is None:
                    continue
                expected_visual = visual(target, mapping, colormap)
                record = matches[0]
                check(f"mapping.metadata.{mid}", record.get("visual_value") == expected_visual or close(record.get("visual_value"), expected_visual), f"Mapping {mid} visual metadata must be recomputed from source data")
                shape = next((node for node in group.iter() if node.get("class") in {"entity-shape", "edge-line"}), None)
                channel = mapping["encoding"]
                drawn = False
                if shape is not None and expected_visual is not None:
                    if channel == "fill":
                        drawn = shape.get("fill") == expected_visual
                    elif channel == "stroke":
                        drawn = shape.get("stroke") == expected_visual if isinstance(expected_visual, str) else close(shape.get("stroke-width"), expected_visual)
                    elif channel == "stroke_width":
                        drawn = close(shape.get("stroke-width"), expected_visual)
                    elif channel == "opacity":
                        drawn = close(shape.get("opacity"), expected_visual)
                    elif channel == "size":
                        box = bounds(shape)
                        drawn = box is not None and close(box[2] - box[0], expected_visual)
                    elif channel == "shape":
                        drawn = shape.get("data-shape") == expected_visual
                    elif channel == "label":
                        drawn = any("".join(node.itertext()) == str(expected_visual) for node in group.iter() if local(node) == "text")
                    elif channel == "line_style":
                        drawn = shape.get("stroke-dasharray") == LINE_STYLES[expected_visual] or (LINE_STYLES[expected_visual] is None and shape.get("stroke-dasharray") is None)
                    elif channel == "marker":
                        drawn = (shape.get("marker-end") or "").endswith(":" + str(expected_visual) + ")") or (expected_visual == "none" and shape.get("marker-end") is None)
                if expected_visual is not None:
                    check(f"mapping.drawn.{mid}", drawn, f"Mapping {mid} must affect actual SVG geometry/text/style; declarations alone are insufficient")
                if expected_visual is None:
                    policy = MISSING_ALIASES[mapping.get("missing_value", "unknown")]
                    check(f"mapping.missing_policy.{mid}", record.get("missing_policy") == policy, f"Mapping {mid} must record normalized missing policy {policy}")
                    if policy == "gray" and channel in {"fill", "stroke"}:
                        check(f"mapping.gray_drawn.{mid}", shape is not None and shape.get(channel) == "#BDBDBD", f"Missing {mid} must use actual neutral gray {channel}")
                    if policy == "hatch" and channel == "fill":
                        check(f"mapping.hatch_drawn.{mid}", shape is not None and shape.get("fill") == "url(#hatch:missing)" and any(node.get("id") == "hatch:missing" and local(node) == "pattern" for node in root.iter()), f"Missing {mid} must use an actual hatch fill and pattern definition")
                    if policy == "hatch" and channel != "fill":
                        indicators = []
                        for node in group.iter():
                            if local(node) != "text" or node.get("class") != "missing-value" or channel not in json.loads(node.get("data-channels", "[]")):
                                continue
                            try:
                                opacity = float(node.get("opacity", 1))
                            except ValueError:
                                opacity = 0
                            visible = "".join(node.itertext()).strip() == "?" and node.get("display") != "none" and node.get("visibility") not in {"hidden", "collapse"} and opacity > 0 and node.get("fill") != "none" and group.get("display") != "none" and group.get("visibility") not in {"hidden", "collapse"}
                            if visible:
                                indicators.append(node)
                        check(f"mapping.hatch_indicator.{mid}", bool(indicators), f"Missing non-fill mapping {mid} requires a visible nonempty missing-value ? with channel metadata")
    except Exception as exc:
        check("validation.runtime", False, f"{type(exc).__name__}: {exc}")
    result = {"status": "passed" if not errors else "failed", "validator": "validate_legend.py", "validator_version": VERSION, "summary": {"checks": len(checks), "errors": len(errors)}, "checks": checks, "errors": errors, "scope": "Independent emitted-SVG channel/legend read-back; not scientific truth validation."}
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp-{os.getpid()}")
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, output)
    print(f"Legend validation: {result['status']}; checks={len(checks)}; errors={len(errors)}")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
