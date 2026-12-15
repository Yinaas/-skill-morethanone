"""Stage 3: deterministic semantic layout for schematics and bound charts.

Inputs: figure_spec.json, verified entities/relations, chart snapshots.
Outputs: layout.json with nodes, routed edges, labels, marks, legends, and issues.
Dependencies: Python standard library only; no model calls or network access.
Degradation: cycles, missing nodes, overlap and overflow are retained as layout issues for verification.
"""
from __future__ import annotations

import math
import time
import unicodedata
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from typing import Any

from common import (INPUT, WORK, RunLogger, command_string, element_id, finish, normalize_space,
                    read_json, slug, source_id, write_json)

from common import resume_skip

STAGE = "3_layout"
PX_PER_MM = 6.0


class DisjointSet:
    def __init__(self, values: list[str]):
        self.parent = {value: value for value in values}

    def find(self, value: str) -> str:
        while self.parent[value] != value:
            self.parent[value] = self.parent[self.parent[value]]
            value = self.parent[value]
        return value

    def union(self, left: str, right: str) -> None:
        left_root, right_root = self.find(left), self.find(right)
        if left_root == right_root:
            return
        if right_root < left_root:
            left_root, right_root = right_root, left_root
        self.parent[right_root] = left_root


def display_width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1 for char in text)


def text_lines(label: str, maximum: int = 18) -> list[str]:
    """Wrap by conservative display width, including unbroken and CJK labels."""
    lines, current, width = [], "", 0
    for char in label:
        weight = 2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1
        if current and width + weight > maximum:
            lines.append(current.strip())
            current, width = "", 0
        current += char
        width += weight
    if current or not lines:
        lines.append(current.strip())
    return lines


def topological_ranks(entity_ids: list[str], relations: list[dict[str, Any]],
                      logger: RunLogger) -> tuple[dict[str, int], list[str]]:
    issues = []
    dsu = DisjointSet(entity_ids)
    for relation in relations:
        if relation["type"] in {"parallel", "binding", "correlation"}:
            dsu.union(relation["source"], relation["target"])
    groups = sorted({dsu.find(item) for item in entity_ids})
    members: dict[str, list[str]] = defaultdict(list)
    for entity in entity_ids:
        members[dsu.find(entity)].append(entity)
    directed = [item for item in relations if item["type"] in
                {"activation", "promotion", "inhibition", "phosphorylation", "degradation", "transport",
                  "regulation", "localization", "upstream", "causation", "sequence", "transformation", "dependence"}]
    adjacency: dict[str, set[str]] = defaultdict(set)
    indegree = {group: 0 for group in groups}
    for relation in directed:
        source, target = dsu.find(relation["source"]), dsu.find(relation["target"])
        if source != target and target not in adjacency[source]:
            adjacency[source].add(target)
            indegree[target] += 1
    ranks = {group: 0 for group in groups}
    queue = sorted(group for group in groups if indegree[group] == 0)
    visited = []
    while queue:
        group = queue.pop(0)
        visited.append(group)
        for target in sorted(adjacency[group]):
            ranks[target] = max(ranks[target], ranks[group] + 1)
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)
                queue.sort()
    if len(visited) != len(groups):
        issues.append("directed relations contain a cycle; cyclic edges are retained but ranks use deterministic partial order")
        logger.record("layout_cycle", decision="retain relations and mark layout uncertainty", details={"groups": sorted(set(groups) - set(visited))})
        for group in sorted(set(groups) - set(visited)):
            ranks[group] = max([ranks[item] for item in visited] or [0]) + 1
    result = {entity: ranks[dsu.find(entity)] for entity in entity_ids}
    return result, issues


def barycentric_orders(ranks: dict[str, int], relations: list[dict[str, Any]]) -> dict[int, list[str]]:
    orders: dict[int, list[str]] = defaultdict(list)
    for entity, rank in ranks.items():
        orders[rank].append(entity)
    for rank in orders:
        orders[rank].sort()
    neighbors: dict[str, list[str]] = defaultdict(list)
    for relation in relations:
        if relation["type"] not in {"contains", "parallel"}:
            neighbors[relation["source"]].append(relation["target"])
            neighbors[relation["target"]].append(relation["source"])
    for _ in range(6):
        for rank in sorted(orders):
            positions = {node: index for level in orders.values() for index, node in enumerate(level)}
            def key(node: str) -> tuple[float, str]:
                values = [positions[item] for item in neighbors[node] if ranks.get(item) != rank]
                return (sum(values) / len(values) if values else positions[node], node)
            orders[rank].sort(key=key)
    return orders


def boundary(rect: dict[str, Any], toward: tuple[float, float]) -> tuple[float, float]:
    cx, cy = rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2
    dx, dy = toward[0] - cx, toward[1] - cy
    if abs(dx) < 1e-9 and abs(dy) < 1e-9:
        return cx, cy
    scale = min((rect["width"] / 2) / abs(dx) if abs(dx) > 1e-9 else float("inf"),
                (rect["height"] / 2) / abs(dy) if abs(dy) > 1e-9 else float("inf"))
    return cx + dx * scale, cy + dy * scale


def orientation(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def segments_cross(a: tuple[float, float], b: tuple[float, float],
                   c: tuple[float, float], d: tuple[float, float]) -> bool:
    if min(a, b) == min(c, d) or max(a, b) == max(c, d):
        return False
    values = orientation(a, b, c), orientation(a, b, d), orientation(c, d, a), orientation(c, d, b)
    return ((values[0] > 0) != (values[1] > 0)) and ((values[2] > 0) != (values[3] > 0))


def count_crossings(edges: list[dict[str, Any]]) -> int:
    count = 0
    for left_index, left in enumerate(edges):
        for right in edges[left_index + 1:]:
            if {left["source"], left["target"]} & {right["source"], right["target"]}:
                continue
            left_points, right_points = left["points"], right["points"]
            for a, b in zip(left_points, left_points[1:]):
                for c, d in zip(right_points, right_points[1:]):
                    count += int(segments_cross(tuple(a), tuple(b), tuple(c), tuple(d)))
    return count


def rectangles_overlap(left: dict[str, Any], right: dict[str, Any]) -> bool:
    return (left["x"] < right["x"] + right["width"] and left["x"] + left["width"] > right["x"] and
            left["y"] < right["y"] + right["height"] and left["y"] + left["height"] > right["y"])


def boxes_outside(boxes: list[dict[str, Any]], width: float, height: float) -> bool:
    return any(box["x"] < 0 or box["y"] < 0 or box["x"] + box["width"] > width or
               box["y"] + box["height"] > height for box in boxes)


def noncontainer_overlap(nodes: list[dict[str, Any]]) -> bool:
    regular = [node for node in nodes if node["kind"] != "container"]
    return any(rectangles_overlap(left, right) for index, left in enumerate(regular) for right in regular[index + 1:])


def schematic_layout(figure: dict[str, Any], spec: dict[str, Any], entities: dict[str, Any],
                     relations: dict[str, Any], logger: RunLogger) -> dict[str, Any]:
    case_id = spec["case_id"]
    selected = [dict(entities[item]) for item in figure["entity_ids"]]
    selected_relations = [dict(relations[item]) for item in figure["relation_ids"]
                          if relations[item]["source"] in figure["entity_ids"] and relations[item]["target"] in figure["entity_ids"]]
    conflicts = read_json(WORK / "conflicts.json") if (WORK / "conflicts.json").is_file() else []
    excluded = set()
    alternatives = set()
    for conflict in conflicts:
        group = [relations[item] for item in conflict["relation_ids"] if item in relations]
        if group:
            best = max(item["confidence"] for item in group)
            if sum(item["confidence"] == best for item in group) == 1:
                excluded.update(item["id"] for item in group if item["confidence"] < best)
            else:
                alternatives.update(item["id"] for item in group if item["confidence"] == best)
    selected_relations = [item for item in selected_relations if item["id"] not in excluded]
    issues: list[str] = []
    ranks, rank_issues = topological_ranks([item["id"] for item in selected], selected_relations, logger)
    issues.extend(rank_issues)
    if figure["kind"] == "structure" and any(item["type"] == "contains" for item in selected_relations):
        children = {item["target"] for item in selected_relations if item["type"] == "contains"}
        roots = sorted(set(ranks) - children)
        depth: dict[str, int] = {}
        def walk(node: str, level: int) -> None:
            depth[node] = level
            for edge in sorted(selected_relations, key=lambda row: row["id"]):
                if edge["type"] == "contains" and edge["source"] == node:
                    walk(edge["target"], level + 1)
        for root in roots:
            walk(root, 0)
        ranks.update(depth)
    orders = barycentric_orders(ranks, selected_relations)
    width = max(1, int(round(spec["width_mm"] * PX_PER_MM)))
    height = max(1, int(round(spec["height_mm"] * PX_PER_MM)))
    font_px = max(14.0, spec["min_font_pt"] * PX_PER_MM * 25.4 / 72.0)
    title_space = 65 if figure.get("title") else 28
    margin_x, margin_bottom = 54.0, 54.0
    rank_capacity = (width - 2 * margin_x) / max(1, len(orders))
    node_width = min(210.0, max(64.0, min(width / max(3, len(orders)) * 0.58, rank_capacity * 0.72)))
    node_width *= max(0.78, 1.0 - 0.06 * int(spec.get("layout_attempt", 0)))
    nodes: dict[str, dict[str, Any]] = {}
    max_rank = max(orders, default=0)
    for rank, identifiers in sorted(orders.items()):
        x = margin_x + (width - 2 * margin_x - node_width) * (rank / max(1, max_rank))
        available = height - title_space - margin_bottom
        spacing = max(78.0, available / max(1, len(identifiers)))
        for position, identifier in enumerate(identifiers):
            entity = entities[identifier]
            lines = text_lines(entity["label"], maximum=max(6, int((node_width - 16) / (font_px * 0.55))))
            node_height = max(56.0, len(lines) * font_px * 1.25 + 22)
            y = title_space + (position + 0.5) * available / len(identifiers) - node_height / 2
            nodes[identifier] = {"id": element_id(case_id, "entity", identifier), "entity_id": identifier,
                                 "label": entity["label"], "lines": lines, "kind": entity["kind"],
                                 "x": round(x, 3), "y": round(y, 3), "width": round(node_width, 3),
                                 "height": round(node_height, 3), "source": entity["source"],
                                 "confidence": entity.get("confidence", 0.0)}
    contains = [item for item in selected_relations if item["type"] == "contains"]
    children_by_parent: dict[str, list[str]] = defaultdict(list)
    for relation in contains:
        children_by_parent[relation["source"]].append(relation["target"])
    descendants_cache: dict[str, set[str]] = {}
    def descendants(node: str) -> set[str]:
        if node not in descendants_cache:
            descendants_cache[node] = {child for child in children_by_parent.get(node, [])}
            for child in list(descendants_cache[node]):
                descendants_cache[node].update(descendants(child))
        return descendants_cache[node]
    depths = {node: len(descendants(node)) for node in children_by_parent}
    for parent in sorted(children_by_parent, key=lambda item: (-depths[item], item)):
        offspring = descendants(parent)
        if offspring:
            boxes = [nodes[item] for item in offspring if item in nodes]
            nodes[parent].update({
                "x": round(min(box["x"] for box in boxes) - 28, 3),
                "y": round(min(box["y"] for box in boxes) - 45, 3),
                "width": round(max(box["x"] + box["width"] for box in boxes) - min(box["x"] for box in boxes) + 56, 3),
                "height": round(max(box["y"] + box["height"] for box in boxes) - min(box["y"] for box in boxes) + 73, 3),
                "kind": "container", "lines": []})
    edges = []
    drawable = [item for item in selected_relations if item["type"] != "contains"]
    for relation in sorted(drawable, key=lambda row: row["id"]):
        source_box, target_box = nodes[relation["source"]], nodes[relation["target"]]
        source_center = (source_box["x"] + source_box["width"] / 2, source_box["y"] + source_box["height"] / 2)
        target_center = (target_box["x"] + target_box["width"] / 2, target_box["y"] + target_box["height"] / 2)
        start = boundary(source_box, target_center)
        end = boundary(target_box, source_center)
        if ranks[relation["source"]] != ranks[relation["target"]] and relation["type"] not in {"parallel", "binding"}:
            direction = 1 if target_center[0] >= source_center[0] else -1
            gap = abs(target_center[0] - source_center[0]) * 0.5
            lane = (len(edges) % 5 - 2) * 7
            middle_x = (start[0] + end[0]) / 2 + lane * direction
            points = [[round(start[0], 3), round(start[1], 3)], [round(middle_x, 3), round(start[1], 3)],
                      [round(middle_x, 3), round(end[1], 3)], [round(end[0], 3), round(end[1], 3)]]
            points = [points[0]] + [point for index, point in enumerate(points[1:-1], 1)
                                    if point != points[index - 1]] + [points[-1]]
        else:
            points = [[round(start[0], 3), round(start[1], 3)], [round(end[0], 3), round(end[1], 3)]]
        edges.append({"id": element_id(case_id, "relation", relation["id"]), "relation_id": relation["id"],
                      "type": relation["type"], "source": relation["source"], "target": relation["target"],
                      "alternative": relation["id"] in alternatives,
                      "points": points, "source_evidence": relation["evidence"], "confidence": relation.get("confidence", 0.0)})
    crossings = count_crossings(edges)
    if crossings:
        issues.append(f"{crossings} edge-segment crossings remain after layered routing")
    labels = []
    if figure.get("title"):
        labels.append({"id": element_id(case_id, "label", figure["id"] + "_title"),
                       "text": figure["title"]["text"], "x": width / 2, "y": 38,
                       "anchor": "middle", "role": "title", "source": figure["title"]["source"]})
    for index, annotation in enumerate(figure.get("annotations", [])):
        labels.append({"id": element_id(case_id, "label", f"{figure['id']}_annotation_{index + 1}"),
                       "text": annotation["text"], "x": 24 + index * 30, "y": 30,
                       "anchor": "start", "role": "panel", "source": annotation["source"]})
    for edge in edges:
        relation = relations[edge["relation_id"]]
        if edge["type"] in {"phosphorylation", "localization"} or relation.get("display_label"):
            middle = edge["points"][len(edge["points"]) // 2]
            labels.append({"id": element_id(case_id, "label", edge["relation_id"]),
                           "text": relation.get("display_label") or ("P" if edge["type"] == "phosphorylation" else edge["type"]),
                           "x": middle[0] + 5, "y": middle[1] - 6, "anchor": "start",
                           "role": "edge", "source": relation["evidence"]})
    return {"id": figure["id"], "kind": figure["kind"], "mode": "generate", "width": width, "height": height,
            "width_mm": spec["width_mm"], "height_mm": spec["height_mm"],
            "nodes": sorted(nodes.values(), key=lambda row: row["id"]), "edges": edges,
            "contains": [{"id": element_id(case_id, "relation", relation["id"]),
                          "relation_id": relation["id"], "source": relation["source"], "target": relation["target"],
                          "source_evidence": relation["evidence"], "confidence": relation.get("confidence", 0.0)}
                         for relation in contains],
            "labels": labels, "legend": [], "marks": [], "axis_shapes": [], "issues": issues,
            "overlap_detected": noncontainer_overlap(list(nodes.values())) or labels_overlap(labels, []) or crossings > 0,
            "overflow_detected": boxes_outside(list(nodes.values()) + [label_box(label) for label in labels], width, height) or
            any(max((display_width(line) for line in node["lines"]), default=0) * font_px * 0.55 > node["width"] - 16
                for node in nodes.values())}


def derived_source(figure: dict[str, Any], column: str, derivation: str) -> dict[str, Any]:
    return {"file": "work/" + figure["chart"]["snapshot"], "page": 1,
            "locator": "derived:" + column, "quote": derivation,
            "id": "src_" + (figure["id"] + "_" + column + "_" + derivation).replace(" ", "_")[:80]}


def label_box(label: dict[str, Any]) -> dict[str, float]:
    width = max(8.0, display_width(str(label["text"])) * 8.0)
    height = 24.0
    if label.get("rotate"):
        return {"x": label["x"] - height / 2, "y": label["y"] - width / 2,
                "width": height, "height": width}
    x = label["x"] - width / 2 if label.get("anchor") == "middle" else label["x"]
    if label.get("anchor") == "end":
        x = label["x"] - width
    return {"x": x, "y": label["y"] - height + 4, "width": width, "height": height}


def labels_overlap(labels: list[dict[str, Any]], legend: list[dict[str, Any]]) -> bool:
    boxes = [label_box(label) for label in labels]
    for item in legend:
        width = 25 + display_width(item["label"]) * 8
        boxes.append({"x": item["x"], "y": item["y"] - 22, "width": width, "height": 24})
    return any(rectangles_overlap(left, right) for index, left in enumerate(boxes) for right in boxes[index + 1:])


def mark_boxes(marks: list[dict[str, Any]]) -> list[dict[str, float]]:
    boxes = []
    for mark in marks:
        if mark["type"] == "rect":
            boxes.append({key: float(mark[key]) for key in ("x", "y", "width", "height")})
        elif mark["type"] == "circle":
            boxes.append({"x": mark["cx"] - mark["r"], "y": mark["cy"] - mark["r"],
                          "width": 2 * mark["r"], "height": 2 * mark["r"]})
        elif mark["type"] == "polyline" and mark["points"]:
            xs, ys = [point[0] for point in mark["points"]], [point[1] for point in mark["points"]]
            boxes.append({"x": min(xs), "y": min(ys), "width": max(xs) - min(xs), "height": max(ys) - min(ys)})
    return boxes


def chart_layout(figure: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    case_id, chart = spec["case_id"], figure["chart"]
    width, height = max(1, int(round(spec["width_mm"] * PX_PER_MM))), max(1, int(round(spec["height_mm"] * PX_PER_MM)))
    left, right, top, bottom = 105.0, 42.0, 75.0 if figure.get("title") else 45.0, 100.0
    plot = {"x": left, "y": top, "width": width - left - right, "height": height - top - bottom}
    rows = chart["rows"]
    x_column, y_column, category_column = chart["x"], chart["y"], chart["category_column"]
    try:
        y_values = [float(row[y_column]) for row in rows]
        if not all(math.isfinite(value) for value in y_values):
            raise ValueError
    except ValueError as exc:
        raise ValueError("chart y column must contain only finite numeric values; no imputation is permitted") from exc
    if chart["type"] == "bar":
        y_min, y_max = min(0.0, min(y_values)), max(0.0, max(y_values))
    else:
        y_min, y_max = min(y_values), max(y_values)
    if y_min == y_max:
        y_min, y_max = y_min - 0.5, y_max + 0.5
    padding = (y_max - y_min) * 0.06
    y_min, y_max = y_min - padding, y_max + padding
    if chart["type"] == "bar":
        y_min, y_max = min(0.0, y_min), max(0.0, y_max)
    def y_pixel(value: float) -> float:
        return plot["y"] + plot["height"] * (y_max - value) / (y_max - y_min)
    if all(_numeric(str(row[x_column])) for row in rows):
        x_values = sorted({str(row[x_column]) for row in rows}, key=lambda value: (float(value), value))
    else:
        x_values = sorted({str(row[x_column]) for row in rows})
    x_positions = {value: plot["x"] + plot["width"] * (index + 0.5) / len(x_values)
                   for index, value in enumerate(x_values)}
    categories = chart["categories"]
    labels, marks, shapes = [], [], []
    axis_source = derived_source(figure, y_column, f"five linear ticks computed from {y_column}; min={y_min}; max={y_max}")
    for index in range(6):
        value = y_min + (y_max - y_min) * index / 5
        y = y_pixel(value)
        shapes.append({"type": "line", "x1": plot["x"], "y1": y, "x2": plot["x"] + plot["width"], "y2": y,
                       "role": "grid" if index not in {0, 5} else "axis"})
        labels.append({"id": element_id(case_id, "axis", f"{figure['id']}_y_tick_{index}"),
                       "text": f"{value:.4g}", "x": plot["x"] - 10, "y": y + 5, "anchor": "end",
                       "role": "axis", "source": axis_source, "derivation": "linear tick"})
    provenance_path = WORK / f"{slug(figure['id'])}_chart_provenance.json"
    provenance = read_json(provenance_path)["cells"]
    def cell_source(row: dict[str, Any], column: str) -> dict[str, Any]:
        return next(item["source"] for item in provenance
                    if item.get("source_row") == int(row["_source_row"]) and item["column"] == column)
    for value in x_values:
        row = next(row for row in rows if str(row[x_column]) == value)
        labels.append({"id": element_id(case_id, "axis", f"{figure['id']}_x_{value}"),
                       "text": value, "x": x_positions[value], "y": plot["y"] + plot["height"] + 26,
                       "anchor": "middle", "role": "axis", "source": cell_source(row, x_column)})
    shapes.extend([{"type": "line", "x1": plot["x"], "y1": plot["y"] + plot["height"],
                    "x2": plot["x"] + plot["width"], "y2": plot["y"] + plot["height"], "role": "axis"},
                   {"type": "line", "x1": plot["x"], "y1": plot["y"], "x2": plot["x"],
                    "y2": plot["y"] + plot["height"], "role": "axis"}])
    group_width = plot["width"] / len(x_values) * 0.72
    bar_width = group_width / max(1, len(categories))
    series_points: dict[str, list[list[float]]] = defaultdict(list)
    for row_index, row in enumerate(sorted(rows, key=lambda item: (str(item[x_column]), str(item[category_column]), item["_source_row"]))):
        x_value, category, value = str(row[x_column]), str(row[category_column]), float(row[y_column])
        source = cell_source(row, y_column)
        identifier = element_id(case_id, "data", f"{figure['id']}_{row_index}_{x_value}_{category}")
        color = chart["color_map"][category]
        if chart["type"] == "bar":
            category_index = categories.index(category)
            x = x_positions[x_value] - group_width / 2 + category_index * bar_width
            y_zero, y_value = y_pixel(0), y_pixel(value)
            marks.append({"id": identifier, "type": "rect", "x": x, "y": min(y_zero, y_value),
                          "width": max(1.0, bar_width - 2), "height": abs(y_zero - y_value),
                          "fill": color, "source": source, "category": category, "value": row[y_column]})
            labels.append({"id": element_id(case_id, "label", identifier), "text": row[y_column],
                           "x": x + bar_width / 2, "y": min(y_zero, y_value) - 5, "anchor": "middle",
                           "role": "data", "source": source})
        else:
            x = x_positions[x_value]
            series_points[category].append([x, y_pixel(value)])
            marks.append({"id": identifier, "type": "circle", "cx": x, "cy": y_pixel(value), "r": 5,
                          "fill": color, "source": source, "category": category, "value": row[y_column]})
    if chart["type"] in {"line", "scatter"}:
        for category in categories:
            points = sorted(series_points[category])
            if chart["type"] == "line" and len(points) > 1:
                marks.append({"id": element_id(case_id, "data", f"{figure['id']}_line_{category}"),
                              "type": "polyline", "points": points, "stroke": chart["color_map"][category],
                              "source": chart["legend"][categories.index(category)]["source"], "category": category})
    for role, x, y, anchor in (("x_label", plot["x"] + plot["width"] / 2, height - 24, "middle"),
                               ("y_label", 24, plot["y"] + plot["height"] / 2, "middle")):
        item = figure[role]
        labels.append({"id": element_id(case_id, "axis", figure["id"] + "_" + role), "text": item["text"],
                       "x": x, "y": y, "anchor": anchor, "role": role, "rotate": -90 if role == "y_label" else None,
                       "source": item["source"]})
    if figure.get("title"):
        labels.append({"id": element_id(case_id, "label", figure["id"] + "_title"), "text": figure["title"]["text"],
                       "x": width / 2, "y": 34, "anchor": "middle", "role": "title", "source": figure["title"]["source"]})
    for index, annotation in enumerate(figure.get("annotations", [])):
        labels.append({"id": element_id(case_id, "label", f"{figure['id']}_annotation_{index + 1}"),
                       "text": annotation["text"], "x": 20 + index * 30, "y": 28, "anchor": "start",
                       "role": "panel", "source": annotation["source"]})
    legend = []
    legend_x, legend_y = plot["x"], 24 if not figure.get("title") else 70
    for index, item in enumerate(chart["legend"]):
        legend.append({"id": element_id(case_id, "legend", figure["id"] + "_legend_" + item["label"]),
                       "label": item["label"], "color": item["color"], "x": legend_x + index * max(120, plot["width"] / len(categories)),
                       "y": legend_y, "source": item["source"]})
    return {"id": figure["id"], "kind": "chart", "mode": "generate", "chart_type": chart["type"],
            "width": width, "height": height, "width_mm": spec["width_mm"], "height_mm": spec["height_mm"],
            "nodes": [], "edges": [], "labels": labels, "legend": legend, "marks": marks, "axis_shapes": shapes,
            "snapshot": chart["snapshot"], "categories": categories, "issues": [], "overlap_detected": labels_overlap(labels, legend),
            "overflow_detected": boxes_outside([label_box(label) for label in labels] +
                [{"x": item["x"], "y": item["y"] - 22, "width": 25 + display_width(item["label"]) * 8, "height": 24}
                 for item in legend] + mark_boxes(marks), width, height)}


def _numeric(value: str) -> bool:
    try:
        float(value)
        return True
    except ValueError:
        return False


def existing_svg_layout(figure: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    path = INPUT / figure["base_svg"]
    root = ET.parse(path).getroot()
    view_box = root.attrib.get("viewBox", f"0 0 {spec['width_mm'] * PX_PER_MM} {spec['height_mm'] * PX_PER_MM}").split()
    width, height = float(view_box[2]), float(view_box[3])
    return {"id": figure["id"], "kind": figure["kind"], "mode": "edit",
            "base_svg": figure["base_svg"], "edits": figure["edits"], "base_mapping": figure["base_mapping"],
            "width": width, "height": height, "width_mm": width / PX_PER_MM, "height_mm": height / PX_PER_MM,
            "nodes": [], "edges": [], "labels": [{"text": edit["text"], "source": edit["source"]}
                                                  for edit in figure["edits"] if edit.get("edit_kind", "text") == "text"],
            "legend": [], "marks": [], "axis_shapes": [], "issues": [],
            "overlap_detected": False, "overflow_detected": False}


def main() -> int:
    started = time.monotonic()
    logger = RunLogger(STAGE)
    if resume_skip(STAGE, logger):
        return 0
    logger.record("stage_start", command=command_string())
    spec = read_json(WORK / "figure_spec.json")
    entities = {item["id"]: item for item in read_json(WORK / "entities.json")["entities"]}
    relations = {item["id"]: item for item in read_json(WORK / "relations.json")["relations"]}
    layouts = []
    for figure in spec["figures"]:
        if figure["mode"] == "edit":
            layout = existing_svg_layout(figure, spec)
        elif figure["kind"] == "chart":
            layout = chart_layout(figure, spec)
        else:
            layout = schematic_layout(figure, spec, entities, relations, logger)
        layouts.append(layout)
        logger.record("layout_complete", details={"figure": figure["id"], "nodes": len(layout["nodes"]),
                      "edges": len(layout["edges"]), "marks": len(layout["marks"]), "issues": layout["issues"]})
    write_json(WORK / "layout.json", {"case_id": spec["case_id"], "figures": layouts})
    finish(STAGE, logger, started, [WORK / "layout.json"], {"figures": len(layouts),
           "issues": sum(len(item["issues"]) for item in layouts)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
