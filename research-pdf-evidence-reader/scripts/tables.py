#!/usr/bin/env python3
"""Recover conservative table candidates from PDF extraction blocks.

Only Python's standard library is used.  The module deliberately keeps ambiguous
cell relations instead of inventing spans or silently repairing irregular rows.
"""

import argparse
import copy
import json
import math
import re
import statistics
import sys
from pathlib import Path

EVIDENCE_STATES = {"reported", "derived", "inferred", "external", "missing", "conflicting", "unreadable"}
TABLE_ROLES = {"table", "table_body", "table_cell", "table_row", "table_header"}
TABLE_CAPTION_RE = re.compile(r"\b(?:table|tab\.?)\s*([A-Za-z]?\d+(?:[-_.–—]\d+)?)|表\s*([A-Za-z]?\d+(?:[-_.–—]\d+)?)", re.I)
CONTINUED_RE = re.compile(r"\bcontinued\b|续\s*表", re.I)
NUMBER_RE = re.compile(r"^[\s(+\-−–]?\d[\d,]*(?:\.\d+)?(?:\s*[%‰]|\s*[a-zA-Zµ°][\w/^°µ .-]*)?[)\s]*$")
HEADER_WORDS = {
    "name", "group", "variable", "parameter", "treatment", "characteristic",
    "item", "method", "condition", "sample", "patient", " patients", "组别",
    "项目", "指标", "参数", "处理", "样本", "名称", "方法", "条件", "编号",
}


def load_jsonl(path):
    records = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError("%s:%d is not a JSON object" % (path, line_number))
            value["_input_line"] = line_number
            records.append(value)
    return records


def finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def valid_bbox(value):
    return (
        isinstance(value, (list, tuple)) and len(value) == 4
        and all(finite_number(v) for v in value)
        and value[0] <= value[2] and value[1] <= value[3]
    )


def block_page(record):
    page = record.get("page")
    if page is None and isinstance(record.get("source"), dict):
        page = record["source"].get("page")
    return page if isinstance(page, int) and not isinstance(page, bool) else None


def record_bbox(record):
    bbox = record.get("bbox")
    if not valid_bbox(bbox) and isinstance(record.get("source"), dict):
        bbox = record["source"].get("bbox")
    return list(bbox) if valid_bbox(bbox) else None


def source_state(value, fallback="reported"):
    return value if value in EVIDENCE_STATES else fallback


def normalize_space(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def normalized_cells(cells):
    return [re.sub(r"\s+", "", cell.get("text", "")).casefold() for cell in cells]


def caption_number(text):
    match = TABLE_CAPTION_RE.search(text or "")
    if not match:
        return None
    return (match.group(1) or match.group(2)).replace("–", "-").replace("—", "-").casefold()


def explicit_table_role(block):
    role = str(block.get("role", "")).strip().casefold()
    return role in TABLE_ROLES or role.startswith("table_")


def get_words(line):
    words = []
    for word in line.get("words", []) if isinstance(line, dict) else []:
        if not isinstance(word, dict) or not valid_bbox(word.get("bbox")):
            continue
        text = str(word.get("text", ""))
        if text:
            words.append({"text": text, "bbox": [float(v) for v in word["bbox"]]})
    return sorted(words, key=lambda w: (w["bbox"][0], w["bbox"][1]))


def line_from_words(words, original=None):
    if not words:
        return None
    bbox = [
        min(w["bbox"][0] for w in words), min(w["bbox"][1] for w in words),
        max(w["bbox"][2] for w in words), max(w["bbox"][3] for w in words),
    ]
    original_words = get_words(original or {})
    text = original.get("text") if isinstance(original, dict) else None
    if not isinstance(text, str) or not text.strip() or len(original_words) != len(words):
        text = " ".join(w["text"] for w in words)
    return {"words": words, "bbox": bbox, "text": text}


def crop_to_caption_column(lines, caption_bbox, page):
    """Remove words belonging to the opposite half of a two-column page.

    Cropping is only attempted when both the caption and extraction geometry show
    that a column choice is meaningful.  Full-width captions are left untouched.
    """
    if not caption_bbox or not page:
        return lines, False
    width = page.get("width")
    if not finite_number(width) or width <= 0:
        return lines, False
    middle = width / 2.0
    caption_width = caption_bbox[2] - caption_bbox[0]
    crosses_middle = caption_bbox[0] < middle < caption_bbox[2]
    if crosses_middle or caption_width >= 0.72 * width:
        return lines, False
    side = "left" if (caption_bbox[0] + caption_bbox[2]) / 2.0 < middle else "right"
    bounds = (0.0, middle) if side == "left" else (middle, width)
    cropped = []
    changed = False
    for line in lines:
        selected = [w for w in line["words"] if bounds[0] <= (w["bbox"][0] + w["bbox"][2]) / 2.0 <= bounds[1]]
        if len(selected) != len(line["words"]):
            changed = True
        rebuilt = line_from_words(selected, line)
        if rebuilt:
            cropped.append(rebuilt)
    return cropped, changed


def character_width(lines):
    widths = []
    for line in lines:
        for word in line["words"]:
            if word["text"]:
                widths.append((word["bbox"][2] - word["bbox"][0]) / len(word["text"]))
    return statistics.median(widths) if widths else 4.0


def split_segments(line, gap_threshold):
    segments = []
    current = []
    previous = None
    for word in line["words"]:
        if previous is not None and word["bbox"][0] - previous["bbox"][2] > gap_threshold:
            if current:
                segments.append(current)
            current = []
        current.append(word)
        previous = word
    if current:
        segments.append(current)
    return segments


def cluster_starts(starts, tolerance):
    clusters = []
    for start in sorted(starts):
        if not clusters or start - clusters[-1]["mean"] > tolerance:
            clusters.append({"values": [start], "mean": start})
        else:
            cluster = clusters[-1]
            cluster["values"].append(start)
            cluster["mean"] = sum(cluster["values"]) / len(cluster["values"])
    return clusters


def structural_table_score(lines):
    if len(lines) < 2:
        return 0.0
    char_width = character_width(lines)
    threshold = max(7.0, char_width * 1.8)
    segmented = [split_segments(line, threshold) for line in lines]
    multi = [parts for parts in segmented if len(parts) >= 2]
    if len(multi) < max(1, len(lines) // 2):
        return 0.0
    starts = [part[0]["bbox"][0] for parts in multi for part in parts]
    columns = cluster_starts(starts, max(10.0, char_width * 2.5))
    if len(columns) < 2:
        return 0.0
    aligned = sum(
        1 for parts in multi for part in parts
        if min(abs(part[0]["bbox"][0] - c["mean"]) for c in columns) <= max(10.0, char_width * 2.5)
    )
    total = sum(len(parts) for parts in multi)
    regularity = len({len(parts) for parts in multi}) <= 2
    return min(1.0, 0.45 + 0.35 * aligned / max(total, 1) + (0.2 if regularity else 0.0))


def make_source(block, page, bbox, quote):
    original = block.get("source") if isinstance(block.get("source"), dict) else {}
    source_file = original.get("source_file")
    return {
        "source_file": source_file,
        "page": page,
        "bbox": [round(float(v), 4) for v in bbox],
        "block_id": block.get("block_id"),
        "quote": quote,
        "status": source_state(original.get("status"), "reported") if source_file else "missing",
        "confidence": original.get("confidence", block.get("confidence")),
    }


def looks_numeric(text):
    return bool(NUMBER_RE.match(normalize_space(text)))


def choose_header(rows):
    """Return a reported one-row header and conservative ambiguity notes."""
    if not rows:
        return None, ["表格没有可恢复的表头"], True
    first = rows[0]
    texts = [cell["text"] for cell in first]
    first_numeric = sum(looks_numeric(t) for t in texts)
    later = [cell for row in rows[1:] for cell in row]
    later_numeric = sum(looks_numeric(cell["text"]) for cell in later)
    words = " ".join(texts).casefold()
    named = any(word.strip() in words for word in HEADER_WORDS)
    is_header = bool(texts) and first_numeric == 0 and (named or (later and later_numeric >= max(1, len(later) // 3)))
    if not is_header:
        return None, [], False
    notes = []
    ambiguous = False
    if len(rows) > 2:
        second_numeric = sum(looks_numeric(cell["text"]) for cell in rows[1])
        if second_numeric == 0 and later_numeric > 0:
            notes.append("可能存在多层表头；未推测层级或合并关系")
            ambiguous = True
    return [first], notes, ambiguous


def parse_table_block(block, caption, page_info, table_id):
    page = block_page(block)
    lines = [line_from_words(get_words(line), line) for line in block.get("lines", []) if isinstance(line, dict)]
    lines = [line for line in lines if line]
    pairing = {"same_baseline": False, "cross_column_words_removed": False}
    if not lines:
        return None
    caption_bbox = record_bbox(caption) if caption else None
    if caption_bbox:
        block_bbox = record_bbox(block)
        pairing["same_baseline"] = bool(
            block_bbox and min(block_bbox[3], caption_bbox[3]) >= max(block_bbox[1], caption_bbox[1])
        )
    lines, cropped = crop_to_caption_column(lines, caption_bbox, page_info)
    pairing["cross_column_words_removed"] = cropped
    if not lines:
        return None
    char_width = character_width(lines)
    gap_threshold = max(7.0, char_width * 1.8)
    segmented = [split_segments(line, gap_threshold) for line in lines]
    starts = [parts[0]["bbox"][0] for parts_list in segmented for parts in parts_list]
    tolerance = max(10.0, char_width * 2.5)
    columns = cluster_starts(starts, tolerance)
    if len(columns) < 2 and not explicit_table_role(block):
        return None

    raw_rows = []
    for row_index, (line, parts) in enumerate(zip(lines, segmented), 1):
        cells = []
        occupied = []
        alignment_ambiguous = False
        for part_index, part in enumerate(parts, 1):
            start = part[0]["bbox"][0]
            distances = [abs(start - column["mean"]) for column in columns]
            column_index = distances.index(min(distances)) + 1
            far_from_column = min(distances) > tolerance * 1.5
            alignment_ambiguous = alignment_ambiguous or far_from_column
            occupied.append(column_index)
            quote = " ".join(word["text"] for word in part)
            bbox = [
                min(w["bbox"][0] for w in part), min(w["bbox"][1] for w in part),
                max(w["bbox"][2] for w in part), max(w["bbox"][3] for w in part),
            ]
            cells.append({
                "cell_id": "%s:r%04d:c%04d:p%04d" % (table_id, row_index, column_index, part_index),
                "row_index": row_index,
                "column_index": column_index,
                "text": quote,
                "status": "reported",
                "column_relation_status": "unreadable" if far_from_column else "reported",
                "source": make_source(block, page, bbox, quote),
            })
        if len(set(occupied)) != len(occupied):
            alignment_ambiguous = True
        if cells:
            raw_rows.append({
                "cells": sorted(cells, key=lambda cell: (cell["column_index"], cell["cell_id"])),
                "line_bbox": line["bbox"], "occupied_columns": set(occupied),
                "alignment_ambiguous": alignment_ambiguous,
            })
    if not raw_rows:
        return None

    header_rows, header_notes, ambiguous_header = choose_header([row["cells"] for row in raw_rows])
    body_start = 1 if header_rows else 0
    body_rows = raw_rows[body_start:]
    expected = len(columns)
    expected_columns = set(range(1, expected + 1))
    ragged = any(
        row["occupied_columns"] != expected_columns or row["alignment_ambiguous"]
        for row in raw_rows
    )
    merged_hint = bool(re.search(r"rowspan|colspan|合并单元格", str(block.get("text", "")), re.I))
    review_reasons = list(header_notes)
    if ragged:
        review_reasons.append("列数不一致；未补齐单元格，也未推测 rowspan/colspan")
    if merged_hint:
        review_reasons.append("检测到合并单元格线索；合并关系不可机械确定")
    if not explicit_table_role(block) and ragged:
        review_reasons.append("无边框候选的结构存在歧义")
    for row_index, row in enumerate(raw_rows, 1):
        row["row_id"] = "%s:r%04d" % (table_id, row_index)
        row["status"] = "unreadable" if (ragged or merged_hint or (ambiguous_header and row_index == 2)) else "reported"
        row["missing_columns"] = [
            {"column_index": index, "status": "missing", "reason": "原行在对应全局 x 列没有候选单元格；未补造空单元格"}
            for index in range(1, expected + 1) if index not in row["occupied_columns"]
        ]
        if ragged or merged_hint:
            for cell in row["cells"]:
                cell["column_relation_status"] = "unreadable"
        row.pop("line_bbox", None)
    if header_rows:
        marked_header = copy.deepcopy(raw_rows[0]["cells"])
        for cell in marked_header:
            cell["is_header"] = True
            if ambiguous_header:
                cell["column_relation_status"] = "unreadable"
        header_rows = [marked_header]
    stored_body = []
    for row in raw_rows[body_start:]:
        stored_body.append({
            k: copy.deepcopy(v) for k, v in row.items()
            if k not in {"line_bbox", "occupied_columns", "alignment_ambiguous"}
        })
    caption_text = str(caption.get("text", "")) if caption else ""
    number = caption_number(caption_text)
    source = caption.get("source") if caption and isinstance(caption.get("source"), dict) else {}
    return {
        "table_id": table_id,
        "caption_id": caption.get("caption_id") if caption else None,
        "label": (caption.get("label") if caption else None) or (("Table " + number) if number else None),
        "table_number": number,
        "continued": bool(CONTINUED_RE.search(caption_text)),
        "caption_text": caption_text or None,
        "caption_source": source or None,
        "page_start": page,
        "page_end": page,
        "pages": [page],
        "header_rows": header_rows or [],
        "rows": stored_body,
        "row_count_before_merge": len(stored_body),
        "row_count": len(stored_body),
        "continuation_of": None,
        "continuation_caption_ids": [],
        "merge_actions": [],
        "header_restorations": [],
        "machine_candidate": True,
        "requires_visual_review": bool(review_reasons),
        "review_reasons": review_reasons,
        "pairing": pairing,
        "column_candidates": [
            {"column_index": index, "x0": round(column["mean"], 4), "status": "derived"}
            for index, column in enumerate(columns, 1)
        ],
        "column_relation_status": "unreadable" if (ragged or merged_hint or ambiguous_header) else "reported",
        "candidate_method": "explicit_role_and_whitespace_columns" if explicit_table_role(block) else "caption_adjacent_whitespace_columns",
        "body_block_id": block.get("block_id"),
        "body_source_file": source.get("source_file") or (block.get("source", {}) or {}).get("source_file"),
    }


def caption_candidates(captions):
    candidates = []
    for caption in captions:
        kind = str(caption.get("kind", "")).casefold()
        text = str(caption.get("text", ""))
        if kind and kind not in {"table", "table_caption"}:
            continue
        if not caption_number(text) and kind not in {"table", "table_caption"}:
            continue
        if record_bbox(caption) and block_page(caption) is not None:
            candidates.append(caption)
    return candidates


def pair_captions(captions, blocks, pages):
    possible = []
    for ci, caption in enumerate(captions):
        cbbox = record_bbox(caption)
        cpage = block_page(caption)
        page_info = pages.get(cpage, {})
        height = page_info.get("height", 1000)
        if not finite_number(height) or height <= 0:
            height = 1000
        for bi, block in enumerate(blocks):
            if block_page(block) != cpage or not valid_bbox(block.get("bbox")):
                continue
            if str(block.get("role", "")).casefold() in {"caption", "table_caption", "figure_caption"}:
                continue
            if not block.get("lines"):
                continue
            bbbox = block["bbox"]
            vertical_overlap = min(cbbox[3], bbbox[3]) >= max(cbbox[1], bbbox[1])
            below = max(0.0, bbbox[1] - cbbox[3])
            above = max(0.0, cbbox[1] - bbbox[3])
            distance = 0.0 if vertical_overlap else min(below, above)
            if distance > height * 0.45 and not explicit_table_role(block):
                continue
            lines = [line_from_words(get_words(line), line) for line in block.get("lines", []) if isinstance(line, dict)]
            lines = [line for line in lines if line]
            if not explicit_table_role(block) and structural_table_score(lines) < 0.65:
                continue
            direction_penalty = 0.0 if below == 0.0 else 0.08 * height
            if explicit_table_role(block):
                direction_penalty -= 0.04 * height
            possible.append((distance + direction_penalty, ci, bi))
    assigned_captions = set()
    assigned_blocks = set()
    pairs = []
    for _, ci, bi in sorted(possible):
        if ci in assigned_captions or bi in assigned_blocks:
            continue
        assigned_captions.add(ci)
        assigned_blocks.add(bi)
        pairs.append((ci, bi))
    return pairs, assigned_blocks


def merge_tables(primary, continuation):
    """Merge continuation data while retaining provenance and review markers.

    The input dictionaries are not mutated.  A repeated reported header is not
    duplicated as data.  A missing continuation header is copied from primary
    and explicitly marked derived with its physical origin page.
    """
    result = copy.deepcopy(primary)
    cont = copy.deepcopy(continuation)
    result.setdefault("merge_actions", [])
    result.setdefault("header_restorations", [])
    result.setdefault("continuation_caption_ids", [])
    result.setdefault("row_count_before_merge", len(primary.get("rows", [])))
    result["row_count_before_merge"] = primary.get("row_count_before_merge", len(primary.get("rows", [])))
    primary_header = primary.get("header_rows", [])
    continuation_header = cont.get("header_rows", [])
    same_header = bool(primary_header and continuation_header) and all(
        normalized_cells(a) == normalized_cells(b)
        for a, b in zip(primary_header, continuation_header)
    ) and len(primary_header) == len(continuation_header)
    if continuation.get("caption_id") is not None:
        result["continuation_caption_ids"].append(continuation["caption_id"])
    if same_header:
        result["merge_actions"].append({
            "action": "retain_repeated_header",
            "caption_id": cont.get("caption_id"),
            "page": cont.get("page_start"),
            "status": "reported",
        })
        result["header_restorations"].append({
            "page": cont.get("page_start"), "status": "reported",
            "header_rows": continuation_header,
        })
    elif primary_header and not continuation_header:
        derived_rows = copy.deepcopy(primary_header)
        origin = primary.get("page_start")
        for row in derived_rows:
            for cell in row:
                cell["status"] = "derived"
                cell["header_origin_page"] = origin
                cell["review_note"] = "需要人工复核：续表未重复表头，此表头复制自第一页，不是续表原文"
                cell["cell_id"] = "%s:derived:p%s:%s" % (
                    result.get("table_id", "table"), origin, cell.get("cell_id", "cell")
                )
        result["merge_actions"].append({
            "action": "copy_primary_header_to_continuation",
            "caption_id": cont.get("caption_id"),
            "page": cont.get("page_start"),
            "header_origin_page": origin,
            "status": "derived",
            "review_note": "需要人工复核",
        })
        result["header_restorations"].append({
            "page": cont.get("page_start"), "status": "derived",
            "header_origin_page": origin, "review_note": "需要人工复核",
            "header_rows": derived_rows,
        })
        result["requires_visual_review"] = True
        result.setdefault("review_reasons", []).append("续表表头为复制所得 derived，需要人工复核")
    elif continuation_header:
        result["merge_actions"].append({
            "action": "preserve_nonmatching_continuation_header",
            "caption_id": cont.get("caption_id"), "page": cont.get("page_start"),
            "status": "unreadable", "reason": "续表表头与第一页不一致，未统一或改写成原文以外的内容",
        })
        result["header_restorations"].append({
            "page": cont.get("page_start"), "status": "unreadable",
            "header_rows": continuation_header, "review_note": "需要人工复核",
        })
        result["requires_visual_review"] = True
        result.setdefault("review_reasons", []).append("续表表头与第一页不同，关系不可读")
    start_index = len(result.get("rows", []))
    for offset, row in enumerate(cont.get("rows", []), 1):
        moved = copy.deepcopy(row)
        moved["continuation_page"] = cont.get("page_start")
        moved["merged_row_index"] = start_index + offset
        result.setdefault("rows", []).append(moved)
    result["merge_actions"].append({
        "action": "append_body_rows", "caption_id": cont.get("caption_id"),
        "page": cont.get("page_start"), "row_count": len(cont.get("rows", [])),
        "status": "reported",
    })
    result["pages"] = sorted({p for p in result.get("pages", []) + cont.get("pages", []) if isinstance(p, int)})
    result["page_end"] = max(result["pages"]) if result["pages"] else cont.get("page_end")
    result["continued"] = bool(result.get("continued") or cont.get("continued"))
    result["row_count"] = len(result.get("rows", []))
    result["requires_visual_review"] = bool(result.get("requires_visual_review") or cont.get("requires_visual_review"))
    for reason in cont.get("review_reasons", []):
        if reason not in result.setdefault("review_reasons", []):
            result["review_reasons"].append(reason)
    return result


def merge_continuations(fragments):
    groups = []
    by_number = {}
    relations = []
    ordered = sorted(fragments, key=lambda f: (f.get("page_start") or 10**9, f.get("table_id", "")))
    for fragment in ordered:
        number = fragment.get("table_number")
        previous = by_number.get(number) if number else None
        if fragment.get("continued") and previous is not None:
            merged = merge_tables(previous["table"], fragment)
            previous["table"] = merged
            previous["fragment_ids"].append(fragment["table_id"])
            relations.append({
                "table_number": number, "primary_table_id": previous["table"]["table_id"],
                "primary_caption_id": previous["table"].get("caption_id"),
                "continuation_caption_id": fragment.get("caption_id"),
                "continuation_page": fragment.get("page_start"),
                "relationship_status": "reported",
            })
        else:
            if fragment.get("continued") and previous is None:
                fragment["requires_visual_review"] = True
                fragment.setdefault("review_reasons", []).append("续表找不到同编号的前序候选，未强行续接")
            group = {"table": fragment, "fragment_ids": [fragment["table_id"]]}
            groups.append(group)
            if number:
                by_number[number] = group
    for group in groups:
        table = group["table"]
        table["fragment_table_ids"] = group["fragment_ids"]
        if table["rows"]:
            data_count = sum(1 for row in table["rows"] if row.get("status") in EVIDENCE_STATES)
            table["row_count"] = len(table["rows"])
            table["machine_readable_nonheader_rows"] = data_count
        else:
            table["machine_readable_nonheader_rows"] = 0
    return [group["table"] for group in groups], relations


def prepare_native_blocks(blocks):
    """Restore line arrays and group segments from the same native PDF block.

    parse.py emits reading-order segments, while table geometry belongs to the
    original native block.  Grouping by source_block_id reverses only that
    segmentation; it does not adopt reading order as table row order.
    """
    grouped = {}
    for position, original in enumerate(blocks):
        block = copy.deepcopy(original)
        if not isinstance(block.get("lines"), list) or not block["lines"]:
            words = get_words(block)
            line = line_from_words(words, block)
            block["lines"] = [line] if line else []
        key = (block_page(block), block.get("source_block_id"))
        if not block.get("source_block_id"):
            key = ("ungrouped", position)
        grouped.setdefault(key, []).append(block)

    prepared = []
    for members in grouped.values():
        members.sort(key=lambda b: (b.get("native_segment_index", 0), b.get("native_index", 0)))
        if len(members) == 1:
            prepared.append(members[0])
            continue
        block = copy.deepcopy(members[0])
        block["block_id"] = str(members[0]["source_block_id"]) + "-native"
        # Segments can be horizontal pieces of one native line.  Reassemble only
        # pieces carrying the same parser-assigned line_id, ordered by x.
        by_line = {}
        for member in members:
            for line in member.get("lines", []):
                line_key = member.get("line_id") or (member.get("page"), tuple(line.get("bbox", [])))
                by_line.setdefault(line_key, []).append(line)
        lines = []
        for pieces in by_line.values():
            words = [word for piece in pieces for word in get_words(piece)]
            words.sort(key=lambda w: (w["bbox"][0], w["bbox"][1]))
            line = line_from_words(words)
            if line:
                lines.append(line)
        lines.sort(key=lambda line: (line["bbox"][1], line["bbox"][0]))
        block["lines"] = lines
        if lines:
            block["bbox"] = [
                min(line["bbox"][0] for line in lines), min(line["bbox"][1] for line in lines),
                max(line["bbox"][2] for line in lines), max(line["bbox"][3] for line in lines),
            ]
        block["text"] = "\n".join(line["text"] for line in lines)
        noncaption = next((m for m in members if str(m.get("role", "")).casefold() not in
                           {"caption", "table_caption", "figure_caption"}), None)
        if noncaption is not None:
            block["role"] = noncaption.get("role")
        prepared.append(block)
    return spatial_table_candidates(prepared)


def spatial_table_candidates(blocks):
    """Build additional candidates when Poppler makes each cell a native block.

    Same-baseline words are joined only across small observed horizontal gaps.
    Adjacent candidates must share their left edge and page; original blocks are
    retained, so this geometry-only layer never replaces native extraction.
    """
    units = []
    for block in blocks:
        for line in block.get("lines", []):
            words = get_words(line)
            rebuilt = line_from_words(words, line)
            if rebuilt and block_page(block) is not None:
                units.append({"page": block_page(block), "line": rebuilt, "parent": block})
    units.sort(key=lambda u: (u["page"], u["line"]["bbox"][1], u["line"]["bbox"][0]))
    baseline_groups = []
    for unit in units:
        box = unit["line"]["bbox"]
        center = (box[1] + box[3]) / 2.0
        height = max(0.1, box[3] - box[1])
        eligible = []
        for index, group in enumerate(baseline_groups):
            if group["page"] != unit["page"]:
                continue
            last_box = group["units"][-1]["line"]["bbox"]
            gap = box[0] - last_box[2]
            if (abs(center - group["center"]) <= max(height, group["height"]) * 0.30
                    and 3.0 <= gap <= 100.0):
                eligible.append(index)
        if eligible:
            group = baseline_groups[eligible[-1]]
            group["units"].append(unit)
            group["center"] = (group["center"] + center) / 2.0
            group["height"] = max(group["height"], height)
        else:
            baseline_groups.append({"page": unit["page"], "center": center,
                                    "height": height, "units": [unit]})

    rows = []
    for group in baseline_groups:
        if len(group["units"]) < 2:
            continue
        if any(str(unit["parent"].get("role", "")).casefold() in
               {"caption", "table_caption", "figure_caption"} for unit in group["units"]):
            continue
        pieces = sorted(group["units"], key=lambda u: u["line"]["bbox"][0])
        words = [word for unit in pieces for word in get_words(unit["line"])]
        line = line_from_words(words)
        if not line:
            continue
        rows.append({"page": group["page"], "line": line,
                     "parent": pieces[0]["parent"], "parts": len(pieces)})

    rows.sort(key=lambda r: (r["page"], r["line"]["bbox"][1], r["line"]["bbox"][0]))
    runs = []
    for row in rows:
        box = row["line"]["bbox"]
        if runs:
            run = runs[-1]
            previous = run[-1]["line"]["bbox"]
            vertical_gap = box[1] - previous[3]
            same_column = row["page"] == run[-1]["page"] and abs(box[0] - previous[0]) <= 12.0
            row_height = max(box[3] - box[1], previous[3] - previous[1], 0.1)
            if same_column and -1.0 <= vertical_gap <= max(30.0, row_height * 2.5):
                run.append(row)
                continue
        runs.append([row])

    composites = []
    for run in runs:
        if len(run) < 2:
            continue
        lines = [row["line"] for row in run]
        parent = copy.deepcopy(run[0]["parent"])
        identifiers = [row["parent"].get("block_id") for row in run]
        parent.update({
            "block_id": "spatial-table-candidate-%04d" % (len(composites) + 1),
            "source_block_id": None,
            "role": "body",
            "lines": lines,
            "bbox": [min(line["bbox"][0] for line in lines), min(line["bbox"][1] for line in lines),
                     max(line["bbox"][2] for line in lines), max(line["bbox"][3] for line in lines)],
            "text": "\n".join(line["text"] for line in lines),
            "spatial_candidate": True,
            "spatial_candidate_status": "derived",
            "component_block_ids": identifiers,
        })
        composites.append(parent)
    return blocks + composites


def run(blocks_path, captions_path, pages_path):
    blocks = prepare_native_blocks(load_jsonl(blocks_path))
    captions = load_jsonl(captions_path)
    with Path(pages_path).open("r", encoding="utf-8") as handle:
        pages_value = json.load(handle)
    # parse.py writes {"pages": [...], "dpi": ...}; retain array support too.
    pages_list = pages_value.get("pages") if isinstance(pages_value, dict) else pages_value
    if not isinstance(pages_list, list):
        raise ValueError("pages JSON must be an array or an object containing a pages array")
    pages = {p.get("page"): p for p in pages_list if isinstance(p, dict) and isinstance(p.get("page"), int)}
    table_captions = caption_candidates(captions)
    pairs, used_blocks = pair_captions(table_captions, blocks, pages)
    fragments = []
    warnings = []
    for sequence, (ci, bi) in enumerate(pairs, 1):
        table_id = "table-%04d" % sequence
        fragment = parse_table_block(blocks[bi], table_captions[ci], pages.get(block_page(blocks[bi]), {}), table_id)
        if fragment:
            fragments.append(fragment)
        else:
            warnings.append("题注 %s 找不到可恢复的单元格候选" % table_captions[ci].get("caption_id"))
    for block_index, block in enumerate(blocks):
        if block_index in used_blocks or not explicit_table_role(block):
            continue
        table_id = "table-%04d" % (len(fragments) + 1)
        fragment = parse_table_block(block, None, pages.get(block_page(block), {}), table_id)
        if fragment:
            fragment["requires_visual_review"] = True
            fragment["review_reasons"].append("无匹配题注的显式表格候选，需要人工确认边界")
            fragments.append(fragment)
    tables, relations = merge_continuations(fragments)
    missing_pairings = len(table_captions) - len(pairs)
    if missing_pairings > 0:
        warnings.append("有 %d 个表格题注没有配对到合格候选；未将普通段落默认当表格" % missing_pairings)
    index = {
        "run_status": "partial" if warnings or any(t["requires_visual_review"] for t in tables) else "success",
        "table_count": len(tables),
        "candidate_fragment_count": len(fragments),
        "machine_candidate_count": sum(bool(t.get("machine_candidate")) for t in tables),
        "requires_visual_review_count": sum(bool(t.get("requires_visual_review")) for t in tables),
        "tables": [{
            "table_id": table["table_id"], "caption_id": table.get("caption_id"),
            "table_number": table.get("table_number"), "pages": table.get("pages", []),
            "row_count_before_merge": table.get("row_count_before_merge", 0),
            "row_count": table.get("row_count", 0),
            "machine_candidate": True,
            "requires_visual_review": table.get("requires_visual_review", True),
            "continuation_caption_ids": table.get("continuation_caption_ids", []),
        } for table in tables],
        "continuations": relations,
        "warnings": warnings,
        "notes": ["derived 表头不是续表原文，均需视觉复核", "未推测合并单元格的 rowspan/colspan"],
    }
    return tables, index


def main(argv=None):
    parser = argparse.ArgumentParser(description="Extract conservative table candidates with cell provenance")
    parser.add_argument("--blocks", required=True)
    parser.add_argument("--captions", required=True)
    parser.add_argument("--pages", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--index", required=True)
    args = parser.parse_args(argv)
    try:
        tables, index = run(args.blocks, args.captions, args.pages)
        with Path(args.out).open("w", encoding="utf-8") as handle:
            for table in tables:
                handle.write(json.dumps(table, ensure_ascii=False) + "\n")
        with Path(args.index).open("w", encoding="utf-8") as handle:
            json.dump(index, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        failure = {"run_status": "failed", "table_count": 0, "error": str(exc), "tables": [], "continuations": []}
        try:
            with Path(args.index).open("w", encoding="utf-8") as handle:
                json.dump(failure, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            Path(args.out).write_text("", encoding="utf-8")
        except OSError:
            pass
        print("tables.py: %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
