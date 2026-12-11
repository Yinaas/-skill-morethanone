#!/usr/bin/env python3
"""Mechanically audit result contracts, evidence anchors, and source proximity.

This program does not perform visual review or assess scientific correctness.
Numeric checks are intentionally conservative source-presence checks, not a
statistical or domain-level validation of a claim.
"""

import argparse
import json
import math
import re
import sys
from pathlib import Path

RUN_STATES = {"success", "partial", "failed"}
QUOTE_KEYS = ("original_quote", "quote", "anchor_quote", "short_quote", "evidence_anchor")
AUDIT_FIELDS = ("status", "sources", "uncertainty", "change_record")
SCHEMA_META_KEYS = {
    "type", "title", "description", "$schema", "$id", "additionalProperties",
    "required", "properties", "fields", "items", "oneOf", "anyOf", "allOf", "$ref",
}
SKIP_NUMERIC_KEYS = {
    "case_id", "block_id", "matched_block_id", "page", "physical_page", "bbox", "order_index",
    "native_index", "confidence", "match_score", "imrad_assignment_confidence", "row_index",
    "column_index", "row_count", "row_count_before_merge", "status", "sources", "source",
    "original_quote", "quote", "anchor_quote", "short_quote", "evidence_anchor", "hit_id", "id",
}
NUMBER_UNIT_RE = re.compile(
    r"(?<![A-Za-z0-9_])[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?"
    r"(?:\s*(?:%|‰|°C|°F|K|mg|kg|g|µg|ug|ng|mL|ml|L|l|mmol|mol|nM|µM|uM|mM|M|"
    r"cm|mm|µm|um|nm|km|h|hr|hrs|min|s|ms|Hz|kHz|MHz|Gy|bp|kb|kDa|Da|IU|U|"
    r"cells?/mL|mg/kg|mg/dL|mmHg|ppm|ppb))?"
)


def finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def load_json(path):
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def load_jsonl(path):
    records = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError("%s:%d is not a JSON object" % (path, line_number))
            value["_audit_position"] = len(records)
            records.append(value)
    return records


def add_issue(items, code, path, detail):
    items.append({"code": code, "path": path, "detail": detail})


def check_case_and_contract(result, case, fatal, missing, warnings):
    case_id = case.get("case_id")
    result_case_id = result.get("case_id")
    if case_id is None:
        add_issue(fatal, "case_id_missing", "case.case_id", "case 未提供 case_id，无法确认 result 对应同一 case。")
    elif result_case_id is None:
        add_issue(fatal, "case_id_missing", "result.case_id", "result 缺少 case_id，不能确认对应同一 case。")
    elif result_case_id != case_id:
        add_issue(fatal, "case_id_mismatch", "result.case_id", "result.case_id 与 case.case_id 不一致。")

    contract = case.get("output_contract")
    fields, contract_warnings = contract_field_names(contract)
    warnings.extend(contract_warnings)
    if not fields:
        add_issue(missing, "output_contract_unavailable", "case.output_contract", "没有可机械展开的字段列表；未根据复杂结构猜测字段。")
    for field in fields:
        if field not in result:
            add_issue(missing, "contract_field_missing", "result." + field, "output_contract 字段在 result 顶层缺失。")
    for field in AUDIT_FIELDS:
        if field not in result:
            add_issue(missing, "audit_field_missing", "result." + field, "必需审计字段缺失。")
    if "status" in result and result["status"] not in RUN_STATES:
        add_issue(missing, "audit_status_invalid", "result.status", "运行状态必须是 success、partial 或 failed。")
    if "sources" in result and not isinstance(result["sources"], (list, dict)):
        add_issue(missing, "sources_shape_invalid", "result.sources", "sources 应为数组或对象，无法机械追踪当前值。")
    if "change_record" in result and not isinstance(result["change_record"], (list, dict, str)):
        add_issue(missing, "change_record_shape_invalid", "result.change_record", "change_record 无法按常见记录形式读取。")
    return fields


def contract_field_names(contract):
    warnings = []
    fields = []

    def visit(value, path, nested=False):
        if isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, str):
                    if item not in fields:
                        fields.append(item)
                elif isinstance(item, dict):
                    names = [item[k] for k in ("name", "key", "field") if isinstance(item.get(k), str)]
                    if len(names) == 1:
                        if names[0] not in fields:
                            fields.append(names[0])
                        if any(key in item for key in ("properties", "fields", "items", "oneOf", "anyOf", "allOf")):
                            warnings.append("%s[%d] 含嵌套结构；仅检查其顶层名称，未猜测子字段。" % (path, index))
                    else:
                        warnings.append("%s[%d] 不是简单字段名；仅给 warning，未展开复杂定义。" % (path, index))
                else:
                    warnings.append("%s[%d] 无法识别为字段名。" % (path, index))
            return
        if not isinstance(value, dict):
            warnings.append("%s 不是可直接展开的 contract 表示。" % path)
            return
        if isinstance(value.get("properties"), dict):
            for name in value["properties"]:
                if isinstance(name, str) and name not in fields:
                    fields.append(name)
            if any(key in value for key in ("allOf", "oneOf", "anyOf", "$ref")):
                warnings.append("%s 含组合或引用 schema；只检查 properties 顶层字段。" % path)
            return
        if "fields" in value:
            visit(value["fields"], path + ".fields", True)
            return
        if isinstance(value.get("required"), list) and value.get("type") == "object":
            warnings.append("%s 只有 required 数组；只检查其中明确列出的字段，未声称覆盖隐藏 schema。" % path)
            visit(value["required"], path + ".required", True)
            return
        direct = [key for key in value if key not in SCHEMA_META_KEYS]
        if direct and not nested:
            for key in direct:
                if key not in fields:
                    fields.append(key)
            if any(isinstance(value[key], (dict, list)) for key in direct):
                warnings.append("%s 含嵌套字段定义；只检查直接映射中的顶层键。" % path)
            return
        warnings.append("%s 是复杂或空 contract；未猜测其他必需字段。" % path)

    visit(contract, "case.output_contract")
    return fields, warnings


def block_page(block):
    page = block.get("page")
    if page is None and isinstance(block.get("source"), dict):
        page = block["source"].get("page")
    return page


def block_identifier(block):
    value = block.get("block_id")
    return str(value) if value is not None and not isinstance(value, (dict, list)) else None


def valid_bbox(value):
    return (
        isinstance(value, (list, tuple)) and len(value) == 4
        and all(finite_number(component) for component in value)
        and value[0] <= value[2] and value[1] <= value[3]
    )


def traverse_json(value, path="result"):
    if isinstance(value, dict):
        yield path, value
        for key, child in value.items():
            if key != "_audit_position":
                yield from traverse_json(child, "%s.%s" % (path, key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from traverse_json(child, "%s[%d]" % (path, index))


def check_geometry(result):
    events = []
    pages = {}
    for path, node in traverse_json(result):
        page = None
        for key in ("page", "physical_page"):
            if key in node:
                page = node.get(key)
                if not isinstance(page, int) or isinstance(page, bool) or page < 1:
                    events.append({"path": path + "." + key, "page": page, "pass": False, "reason": "物理页必须是 >=1 的整数"})
                break
        if "bbox" in node:
            if not valid_bbox(node["bbox"]):
                events.append({"path": path + ".bbox", "page": page, "pass": False, "reason": "bbox 必须含四个有限数且 x0<=x1、top<=bottom"})
            else:
                events.append({"path": path + ".bbox", "page": page, "pass": True, "reason": "bbox 有限且未反序"})
        if isinstance(page, int) and not isinstance(page, bool) and page >= 1 and ("bbox" in node or "block_id" in node or "source_file" in node):
            pages.setdefault(str(page), {"page": page, "events": []})["events"].extend(
                event for event in events if event["path"].startswith(path + ".") and event["page"] == page
            )
    return events, pages


def anchor_records(result, blocks_by_id):
    anchors = []
    for path, node in traverse_json(result):
        block_id = node.get("block_id")
        if block_id is None and "original_quote" in node:
            block_id = node.get("matched_block_id")
        for quote_key in QUOTE_KEYS:
            quote = node.get(quote_key)
            if isinstance(quote, dict):
                continue
            if quote is None:
                continue
            anchors.append((path + "." + quote_key, block_id, quote))
    records = []
    seen = set()
    for path, block_id, quote in anchors:
        identity = (path, str(block_id), str(quote))
        if identity in seen:
            continue
        seen.add(identity)
        reasons = []
        block = blocks_by_id.get(str(block_id)) if block_id is not None else None
        if block_id is None:
            reasons.append("锚点缺少 block_id")
        elif block is None:
            reasons.append("对应 block_id 不在 blocks.jsonl 中或存在重复歧义")
        if not isinstance(quote, str) or not quote:
            reasons.append("锚点短引为空或不是字符串")
        elif len(quote) > 25:
            reasons.append("锚点短引超过 25 个 Unicode 字符")
        elif block is not None:
            text = block.get("text")
            if not isinstance(text, str):
                reasons.append("对应 block 没有可读 text")
            elif quote not in text:
                reasons.append("短引不是对应 block 原文的连续逐字片段")
        passed = not reasons
        if passed:
            reasons.append("短引不超过 25 个 Unicode 字符，且为对应 block 原文的连续逐字片段")
        records.append({
            "check_type": "anchor", "path": path, "block_id": block_id,
            "page": block_page(block) if block else None,
            "pass": passed, "result": "pass" if passed else "fail",
            "reasons": reasons,
        })
    return records


def source_block_ids(value):
    ids = []
    if isinstance(value, dict):
        for key in ("block_id", "matched_block_id"):
            if key in value and not isinstance(value[key], (dict, list)):
                ids.append(str(value[key]))
        for key, child in value.items():
            if key in QUOTE_KEYS or key in {"text", "content", "answer", "value", "claim", "statement"}:
                continue
            ids.extend(source_block_ids(child))
    elif isinstance(value, list):
        for child in value:
            ids.extend(source_block_ids(child))
    return ids


def numeric_claim_nodes(result):
    nodes = []
    for path, node in traverse_json(result):
        if not isinstance(node, dict):
            continue
        # The result envelope always has sources/execution metadata.  It is not
        # itself a scientific claim; otherwise timestamps, hashes, paths and
        # contract definitions are incorrectly audited as numeric assertions.
        if path == "result":
            continue
        is_source = "source_file" in node and "quote" in node and not any(
            key in node for key in ("answer", "claim", "statement", "content", "text", "value")
        )
        if is_source:
            continue
        if any(key in node for key in ("evidence", "sources", "source", "block_id", "matched_block_id")):
            nodes.append((path, node))
    # Prefer the smallest evidence objects; retaining their ancestors would count
    # the same response strings repeatedly.
    selected = []
    node_paths = {path for path, _ in nodes}
    for path, node in nodes:
        has_descendant = any(other != path and other.startswith(path + ".") for other in node_paths)
        if not has_descendant:
            selected.append((path, node))
    if not selected and isinstance(result.get("evidence"), (dict, list)):
        return [("result.evidence", result["evidence"])]
    return selected


def scalar_claims(node, path, in_source=False):
    values = []
    if isinstance(node, dict):
        for key, child in node.items():
            child_path = path + "." + str(key)
            child_in_source = in_source or key in {"source", "sources"}
            if key in SKIP_NUMERIC_KEYS or key in AUDIT_FIELDS or child_in_source:
                continue
            if isinstance(child, str):
                values.append((child_path, child))
            elif isinstance(child, (dict, list)):
                values.extend(scalar_claims(child, child_path, child_in_source))
            elif finite_number(child) and key in {"result_value", "measurement", "statistic", "p_value", "estimate"}:
                values.append((child_path, str(child)))
    elif isinstance(node, list):
        for index, child in enumerate(node):
            values.extend(scalar_claims(child, "%s[%d]" % (path, index), in_source))
    return values


def normalize_numeric_token(token):
    return re.sub(r"\s+", " ", token).strip()


def token_in_text(token, text, adjacent_texts):
    normalized = normalize_numeric_token(token)
    pattern = re.escape(normalized).replace(r"\ ", r"\s+")
    for candidate in [text] + adjacent_texts:
        if isinstance(candidate, str) and re.search(r"(?<![A-Za-z0-9_])" + pattern + r"(?![A-Za-z0-9_])", candidate, re.I):
            return True
    return False


def make_neighborhoods(blocks_by_id, ordered_blocks):
    neighborhoods = {}
    for index, block in enumerate(ordered_blocks):
        identifier = block_identifier(block)
        if identifier is None:
            continue
        neighbors = []
        for offset in (-1, 1):
            other_index = index + offset
            if 0 <= other_index < len(ordered_blocks):
                other = ordered_blocks[other_index]
                if block_page(other) == block_page(block):
                    neighbors.append(other.get("text"))
        neighborhoods[identifier] = (block.get("text"), neighbors)
    return neighborhoods


def audit_numeric_sources(result, blocks_by_id, neighborhoods):
    records = []
    seen = set()
    for path, node in numeric_claim_nodes(result):
        ids = list(dict.fromkeys(source_block_ids(node)))
        source_texts = []
        adjacent = []
        for identifier in ids:
            if identifier in neighborhoods:
                text, neighbors = neighborhoods[identifier]
                source_texts.append(text)
                adjacent.extend(neighbors)
        for scalar_path, text in scalar_claims(node, path):
            for match in NUMBER_UNIT_RE.finditer(text):
                token = match.group(0)
                # Ignore isolated list ordinals and bare signs; a real extraction
                # number remains exactly as written in the evidence neighborhood.
                if not re.search(r"\d", token):
                    continue
                identity = (scalar_path, match.start(), token, tuple(ids))
                if identity in seen:
                    continue
                seen.add(identity)
                sourced = any(token_in_text(token, source, adjacent) for source in source_texts)
                reasons = []
                if not ids:
                    reasons.append("数值所在证据节点没有可定位的 block_id")
                elif not source_texts:
                    reasons.append("数值对应 block 不在源文件中")
                if source_texts and not sourced:
                    reasons.append("完整数值字符串/单位未在证据块及同页相邻块中找到")
                records.append({
                    "check_type": "numeric_source", "path": scalar_path,
                    "token": token, "source_block_ids": ids,
                    "pass": bool(sourced), "result": "pass" if sourced else "fail",
                    "reasons": reasons if reasons else ["数值字符串及所写单位在证据邻域中逐字出现；未检查科学自洽性"],
                })
    return records


def equidistant_sample(blocks, sample_size):
    ordered = sorted(
        [block for block in blocks if finite_number(block.get("order_index"))],
        key=lambda block: (block["order_index"], block.get("_audit_position", 0)),
    )
    if not ordered:
        return [], ordered
    count = min(sample_size, len(ordered))
    if count == len(ordered):
        indices = list(range(len(ordered)))
    elif count == 1:
        indices = [len(ordered) // 2]
    else:
        indices = []
        for i in range(count):
            index = int(math.floor(i * (len(ordered) - 1) / (count - 1) + 0.5))
            if index not in indices:
                indices.append(index)
        # Rounding collisions are unlikely with count<=n; fill deterministically.
        for index in range(len(ordered)):
            if len(indices) == count:
                break
            if index not in indices:
                indices.append(index)
        indices.sort()
    return [ordered[index] for index in indices], ordered


def sample_audit(sampled):
    records = []
    for block in sampled:
        reasons = []
        identifier = block_identifier(block)
        if identifier is None:
            reasons.append("抽样块缺少 block_id")
        page = block_page(block)
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            reasons.append("抽样块物理页无效")
        if not valid_bbox(block.get("bbox")):
            reasons.append("抽样块 bbox 无效")
        if not isinstance(block.get("text"), str) or not block["text"].strip():
            reasons.append("抽样块 text 为空或不可读")
        if not isinstance(block.get("lines"), list) or not block["lines"]:
            reasons.append("抽样块没有 lines，需人工核对提取层")
        passed = not reasons
        if passed:
            reasons.append("真实抽样块的页码、bbox、text 和 lines 机械可读；未进行视觉复核")
        records.append({
            "check_type": "equidistant_block", "block_id": identifier,
            "page": page, "order_index": block.get("order_index"),
            "text_preview": block.get("text", "")[:80] if isinstance(block.get("text"), str) else "",
            "pass": passed, "result": "pass" if passed else "fail", "reasons": reasons,
        })
    return records


def page_audit(result, geometry_events, anchors, samples=None):
    pages = {}
    for event in geometry_events:
        page = event.get("page")
        if isinstance(page, int) and not isinstance(page, bool) and page >= 1:
            pages.setdefault(page, []).append(event)
    for evidence_event in anchors + (samples or []):
        page = evidence_event.get("page")
        if isinstance(page, int) and not isinstance(page, bool) and page >= 1:
            pages.setdefault(page, []).append(evidence_event)
    records = []
    for page in sorted(pages):
        events = pages[page]
        failed = [event for event in events if not event.get("pass", False)]
        records.append({
            "check_type": "page", "page": page,
            "pass": not failed, "result": "pass" if not failed else "fail",
            "reasons": ["本页有 %d 个机械检查事件未通过" % len(failed)] if failed else ["本页已记录的几何/锚点机械事件通过；不代表视觉复核"],
            "event_count": len(events),
        })
    return records


def run_audit(result, case, blocks, sample_size):
    fatal = []
    missing = []
    warnings = []
    if not isinstance(result, dict):
        add_issue(fatal, "result_shape", "result", "result 顶层必须是 JSON 对象。")
        result = {}
    if not isinstance(case, dict):
        add_issue(fatal, "case_shape", "case", "case 顶层必须是 JSON 对象。")
        case = {}
    fields = check_case_and_contract(result, case, fatal, missing, warnings)
    if not blocks:
        add_issue(missing, "blocks_empty", "blocks.jsonl", "源文件存在但没有真实块，无法抽样或验证锚点。")

    blocks_by_id = {}
    duplicates = set()
    for block in blocks:
        identifier = block_identifier(block)
        if identifier is None:
            continue
        if identifier in blocks_by_id:
            duplicates.add(identifier)
        else:
            blocks_by_id[identifier] = block
    for identifier in duplicates:
        blocks_by_id.pop(identifier, None)
        add_issue(warnings, "duplicate_block_id", "blocks.jsonl", "block_id %s 重复，相关锚点按不可唯一定位处理。" % identifier)

    geometry_events, _ = check_geometry(result)
    for event in geometry_events:
        if not event["pass"] and event["path"].endswith(".bbox"):
            add_issue(missing, "bbox_invalid", event["path"], event["reason"])
        elif not event["pass"]:
            add_issue(missing, "page_invalid", event["path"], event["reason"])
    anchors = anchor_records(result, blocks_by_id)
    sampled, ordered = equidistant_sample(blocks, sample_size)
    if ordered and not sampled:
        add_issue(missing, "sample_unavailable", "blocks.jsonl", "无法按 order_index 抽取样本。")
    if not ordered and blocks:
        add_issue(missing, "order_index_unavailable", "blocks.jsonl", "没有有效 order_index，不能执行等距抽样。")
    samples = sample_audit(sampled)
    neighborhoods = make_neighborhoods(blocks_by_id, ordered)
    numeric = audit_numeric_sources(result, blocks_by_id, neighborhoods)
    pages = page_audit(result, geometry_events, anchors, samples)
    evidence_audit = anchors + numeric + samples + pages

    anchor_passed = sum(record["pass"] for record in anchors)
    numeric_passed = sum(record["pass"] for record in numeric)
    sample_passed = sum(record["pass"] for record in samples)
    mechanical_failures = sum(not record["pass"] for record in evidence_audit)
    if fatal:
        run_status = "failed"
        mechanical_status = "failed"
    elif mechanical_failures or missing:
        run_status = "partial"
        mechanical_status = "partial"
    else:
        # Visual review remains outstanding even when every mechanical test passes.
        run_status = "partial"
        mechanical_status = "success"
    human_visual_review_required = True
    next_actions = []
    if fatal:
        next_actions.append("先修正致命问题：case_id 对应关系或输入结构，然后重新运行机械审计。")
    if missing:
        next_actions.append("逐项补齐 missing_items 中的字段、几何信息或源锚点；不要用无来源内容替代。")
    failed_anchors = len(anchors) - anchor_passed
    if failed_anchors:
        next_actions.append("人工打开失败锚点对应的物理页和块，逐字修正连续短引。")
    if len(numeric) - numeric_passed:
        next_actions.append("核查未通过数值的完整数字与单位；邻域匹配不是科学计算验证。")
    next_actions.append("由人工逐页执行视觉复核，重点覆盖表格、图像、版面和 requires_visual_review 对象。")
    if run_status == "partial" and mechanical_status == "success":
        next_actions.append("当前仅机械检查通过；完成并另行记录人工视觉复核前，不将结果视为全面验证。")

    quality = {
        "case_id": case.get("case_id"),
        "run_status": run_status,
        "mechanical_check": {
            "status": mechanical_status,
            "performed": True,
            "visual_review_performed": False,
            "scientific_correctness_assessed": False,
            "failed_event_count": mechanical_failures,
        },
        "human_visual_review_required": human_visual_review_required,
        "overall_verification_complete": False,
        "contract_fields_checked": fields,
        "counts": {
            "blocks_total": len(blocks),
            "contract_fields_total": len(fields),
            "anchors_total": len(anchors),
            "anchors_passed": anchor_passed,
            "anchors_failed": len(anchors) - anchor_passed,
            "numeric_tokens_total": len(numeric),
            "numeric_tokens_sourced": numeric_passed,
            "numeric_tokens_unresolved": len(numeric) - numeric_passed,
            "sampled_blocks_total": len(sampled),
            "sampled_blocks_passed": sample_passed,
            "sampled_blocks_failed": len(sampled) - sample_passed,
            "pages_checked": len(pages),
            "geometry_events_total": len(geometry_events),
            "evidence_events_total": len(evidence_audit),
            "fatal_issues_total": len(fatal),
            "missing_items_total": len(missing),
            "warnings_total": len(warnings),
        },
        "sampled_block_ids": [block_identifier(block) for block in sampled],
        "evidence_audit": evidence_audit,
        "fatal_issues": fatal,
        "missing_items": missing,
        "warnings": warnings,
        "next_actions": next_actions,
        "limitations": [
            "机械验证不等于视觉复核，也不证明科学正确性或数值推导自洽。",
            "数值检查只保守确认数字字符串及所写单位是否出现在证据块或同页相邻块中。",
            "复杂 output_contract 不能机械展开时只给 warning，不猜测字段。",
        ],
        "scientific_correctness_assessment": {
            "status": "missing", "reason": "本脚本未执行科学评审、视觉复核或统计复算。",
        },
    }
    return quality


def failure_quality(message):
    return {
        "run_status": "failed",
        "mechanical_check": {
            "status": "failed", "performed": False,
            "visual_review_performed": False, "scientific_correctness_assessed": False,
        },
        "human_visual_review_required": True,
        "overall_verification_complete": False,
        "counts": {
            "blocks_total": 0, "contract_fields_total": 0, "anchors_total": 0,
            "anchors_passed": 0, "anchors_failed": 0, "numeric_tokens_total": 0,
            "numeric_tokens_sourced": 0, "numeric_tokens_unresolved" : 0,
            "sampled_blocks_total": 0, "sampled_blocks_passed": 0, "sampled_blocks_failed": 0,
            "pages_checked": 0, "geometry_events_total": 0, "evidence_events_total": 0,
            "fatal_issues_total": 1, "missing_items_total": 0, "warnings_total": 0,
        },
        "sampled_block_ids": [], "evidence_audit": [],
        "fatal_issues": [{"code": "input_unreadable", "path": "input", "detail": message}],
        "missing_items": [], "warnings": [],
        "next_actions": ["确认 result、case、blocks 源文件存在且为有效 JSON/JSONL 后重试。"],
        "limitations": ["源文件读取失败，未执行机械验证、视觉复核或科学评审。"],
        "scientific_correctness_assessment": {"status": "missing", "reason": "输入不可读。"},
    }


def write_json(path, value):
    with Path(path).open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run conservative mechanical evidence audits")
    parser.add_argument("--result", required=True)
    parser.add_argument("--case", required=True)
    parser.add_argument("--blocks", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--sample-size", type=int, default=12)
    args = parser.parse_args(argv)
    try:
        result = load_json(args.result)
        case = load_json(args.case)
        blocks = load_jsonl(args.blocks)
        quality = run_audit(result, case, blocks, max(1, args.sample_size))
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        quality = failure_quality(str(exc))
    try:
        write_json(args.out, quality)
    except OSError as exc:
        print("audit.py: cannot write output: %s" % exc, file=sys.stderr)
        return 1
    return 1 if quality["run_status"] == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
