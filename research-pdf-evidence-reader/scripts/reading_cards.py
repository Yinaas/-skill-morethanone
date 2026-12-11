#!/usr/bin/env python3
"""Create source-grounded reading cards without inferring unsupported meaning."""

import argparse
import json
import math
import re
import sys
from pathlib import Path

EVIDENCE_STATES = {"reported", "derived", "inferred", "external", "missing", "conflicting", "unreadable"}
QUERY_KEYS = ("question", "questions", "query", "queries", "prompt")
STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "did", "do", "does",
    "for", "from", "how", "in", "into", "is", "it", "its", "of", "on", "or", "our",
    "that", "the", "their", "these", "this", "those", "to", "was", "were", "what",
    "when", "where", "which", "who", "why", "with", "we", "you", "your", "about",
    "between", "during", "using", "used", "use", "according", "paper", "study",
    "请", "什么", "哪些", "如何", "是否", "文中", "论文", "研究", "结果", "说明", "介绍",
}
METHOD_ALIASES = {
    "method", "methods", "material and methods", "materials and methods",
    "patient and methods", "patients and methods", "experimental", "experimental section",
    "experimental procedures", "experimental procedure", "online methods", "star methods",
    "methodology", "methods and materials", "materials methods", "research methods",
    "方法", "材料与方法", "患者与方法", "实验方法", "实验部分", "在线方法",
}
RESULT_ALIASES = {"result", "results", "findings", "study results", "结果", "研究结果"}
DISCUSSION_ALIASES = {"discussion", "discussions", "讨论"}
INTRODUCTION_ALIASES = {"introduction", "background", "background and aims", "引言", "介绍", "背景"}
CONCLUSION_ALIASES = {"conclusion", "conclusions", "summary and conclusions", "结论", "总结"}
ABSTRACT_ALIASES = {"abstract", "summary", "摘要"}


def read_json(path):
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def read_jsonl(path):
    records = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError("%s:%d is not a JSON object" % (path, line_number))
            records.append(value)
    return records


def add_query(values, value):
    if isinstance(value, str) and value.strip():
        if value.strip() not in values:
            values.append(value.strip())
    elif isinstance(value, (list, tuple)):
        for item in value:
            add_query(values, item)
    elif isinstance(value, dict):
        for key in ("question", "query", "prompt", "term", "text", "label"):
            if key in value:
                add_query(values, value[key])


def extract_queries(case):
    queries = []
    for key in QUERY_KEYS:
        if key in case:
            add_query(queries, case[key])
    explicit_terms = case.get("terms")
    if isinstance(explicit_terms, (list, tuple)):
        add_query(queries, explicit_terms)
    elif isinstance(explicit_terms, str):
        add_query(queries, explicit_terms)
    return queries


def normalize_heading(value):
    text = re.sub(r"^\s*(?:\d+(?:\.\d+)*[.):]?\s*)", "", str(value or ""))
    text = re.sub(r"[\s_\-]+", " ", text).strip().casefold()
    return text.rstrip(":.")


def classify_section(block):
    supplied_confidence = block.get("imrad_assignment_confidence")
    has_supplied_confidence = (
        isinstance(supplied_confidence, (int, float))
        and not isinstance(supplied_confidence, bool) and math.isfinite(supplied_confidence)
    )

    def confidence(default):
        return float(supplied_confidence) if has_supplied_confidence else default

    candidates = []
    if block.get("imrad") not in (None, ""):
        candidates.append(("imrad", str(block["imrad"])))
    if block.get("section_title") not in (None, ""):
        candidates.append(("section_title", str(block["section_title"])))
    if block.get("role") not in (None, ""):
        candidates.append(("role", str(block["role"])))
    for origin, candidate in candidates:
        normalized = normalize_heading(candidate)
        if normalized in METHOD_ALIASES or any(alias in normalized for alias in ("materials and methods", "patients and methods", "online methods", "experimental section", "材料与方法", "患者与方法")):
            return "Methods", confidence(0.98 if origin == "imrad" else 0.92)
        if normalized in RESULT_ALIASES:
            return "Results", confidence(0.98 if origin == "imrad" else 0.92)
        if normalized in DISCUSSION_ALIASES:
            return "Discussion", confidence(0.98 if origin == "imrad" else 0.92)
        if normalized in INTRODUCTION_ALIASES:
            return "Introduction", confidence(0.98 if origin == "imrad" else 0.92)
        if normalized in CONCLUSION_ALIASES:
            return "Conclusion", confidence(0.98 if origin == "imrad" else 0.92)
        if normalized in ABSTRACT_ALIASES:
            return "Abstract", confidence(0.98 if origin == "imrad" else 0.92)
    supplied = block.get("imrad")
    if supplied in {"Introduction", "Methods", "Results", "Discussion"}:
        return supplied, confidence(0.85)
    if has_supplied_confidence:
        return (str(supplied) if supplied else "missing"), confidence("missing")
    return "missing", "missing"


def section_role(section):
    return {
        "Methods": "可复现操作参数：优先呈现材料、对象、步骤、条件、仪器与统计设置，不改写为结果。",
        "Results": "只报数据：保留观察值与统计报告，不在此处推导意义或局限。",
        "Discussion": "解释意义局限：只有原文或充分上下文明确支持时才记录解释。",
    }.get(section, "missing")


def query_terms(query):
    phrase = query.strip()
    terms = [phrase] if phrase else []
    for token in re.findall(r"[A-Za-z][A-Za-z0-9_+-]*|\d+(?:\.\d+)?", phrase):
        folded = token.casefold()
        if folded not in STOP_WORDS and (len(token) >= 3 or any(ch.isdigit() for ch in token)):
            terms.append(token)
    # Explicit Chinese phrases remain whole.  Delimited clauses provide less
    # ambiguous units than automatically inventing character n-grams.
    for token in re.split(r"[,，;；、。！？？:\s]+", phrase):
        token = token.strip()
        if len(token) >= 2 and re.search(r"[\u3400-\u9fff]", token) and token not in STOP_WORDS:
            terms.append(token)
    unique = []
    seen = set()
    for term in terms:
        key = term.casefold()
        if key and key not in seen:
            unique.append(term)
            seen.add(key)
    return unique


def find_match(text, term):
    folded_text = text.casefold()
    folded_term = term.casefold()
    if not folded_term:
        return None
    start = folded_text.find(folded_term)
    if start < 0:
        return None
    # Case-fold expansions are rare; only use these offsets when lengths agree.
    if len(folded_text) != len(text) or len(folded_term) != len(term):
        start = text.find(term)
        if start < 0:
            return None
        return start, start + len(term), term
    if re.fullmatch(r"[A-Za-z0-9_+-]+", term):
        before = text[start - 1] if start else ""
        end = start + len(term)
        after = text[end] if end < len(text) else ""
        if (before and (before.isalnum() or before == "_")) or (after and (after.isalnum() or after == "_")):
            return None
    return start, start + len(term), term


def match_block(query, block):
    text = block.get("text")
    if not isinstance(text, str) or not text.strip():
        return None
    matches = []
    score = 0.0
    for term in query_terms(query):
        match = find_match(text, term)
        if match:
            start, end, matched = match
            matches.append({"start": start, "end": end, "term": matched})
            if matched.strip() == query.strip():
                score += 5.0
            else:
                score += min(2.0, 0.4 + len(matched) / 12.0)
    if not matches:
        return None
    matches.sort(key=lambda m: (m["start"], -m["end"]))
    primary = max(matches, key=lambda m: (m["end"] - m["start"], m["term"].strip() == query.strip()))
    return {"score": score, "primary": primary, "matched_terms": [m["term"] for m in matches]}


def exact_quote(text, match):
    start = match["start"]
    end = match["end"]
    if end - start > 25:
        end = start + 25
    elif end - start < 25:
        left = min(start, 25 - (end - start))
        start -= left
        right = min(len(text) - end, 25 - (end - start))
        end += right
        if end - start < 25:
            start = max(0, end - 25)
    # Prefer boundaries but never insert, remove internal, or normalize content.
    if end < len(text) and not text[end].isspace():
        boundary = text.rfind(" ", start, end)
        if boundary >= match["end"] and boundary > start and end - boundary < 8:
            end = boundary
    return text[start:end]


def physical_page(block):
    page = block.get("page")
    if page is None and isinstance(block.get("source"), dict):
        page = block["source"].get("page")
    return page


def card_source(block):
    source = block.get("source") if isinstance(block.get("source"), dict) else {}
    bbox = source.get("bbox", block.get("bbox"))
    return {
        "filename": source.get("source_file"),
        "page": physical_page(block),
        "block_id": block.get("block_id"),
        "bbox": bbox,
        "status": source.get("status") if source.get("status") in EVIDENCE_STATES else "missing",
        "confidence": source.get("confidence", block.get("confidence")),
    }


def missing_explanation(reason):
    return {"content": "missing", "status": "missing", "note": reason}


def item_value(item, field):
    value = item.get(field)
    if isinstance(value, dict):
        if value.get("status") != "external":
            return None
        value = value.get("value")
    if isinstance(value, list):
        value = " ".join(str(v) for v in value if isinstance(v, (str, int, float)))
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def external_explanation(query, ledger):
    if not isinstance(ledger, dict) or ledger.get("run_status") == "failed":
        return None
    records = ledger.get("queries", ledger.get("records", []))
    if not isinstance(records, list):
        return None
    for record in records:
        if not isinstance(record, dict) or str(record.get("query", "")).strip().casefold() != query.strip().casefold():
            continue
        if record.get("access_status") != "visited":
            continue
        pieces = []
        references = []
        for item in record.get("items", []) if isinstance(record.get("items"), list) else []:
            if not isinstance(item, dict):
                continue
            for field in ("scope_note", "abstract", "label", "title"):
                value = item_value(item, field)
                if value:
                    pieces.append("%s: %s" % (field, value))
            hit_id = item.get("hit_id", item.get("id"))
            if hit_id:
                references.append({"database": record.get("database"), "hit_id": str(hit_id)})
        if pieces:
            return {
                "content": "\n".join(pieces), "status": "external",
                "note": "仅转录已核实账本实际返回的题名、标签、摘要或 scope note；不修改论文数据。",
                "references": references,
            }
    return None


def make_card(case, query, block, match, ledger):
    section, imrad_confidence = classify_section(block)
    text = block["text"]
    quote = exact_quote(text, match["primary"])
    explanation = external_explanation(query, ledger)
    if case.get("synthetic") is True:
        explanation = {
            "content": "synthetic 测试文本：此卡仅演示查询与原文片段的机械匹配，不代表真实科学事实。",
            "status": "derived",
            "note": "case 显式标记 synthetic；未生成外部科学释义。",
        }
        relation = {
            "content": "synthetic 测试匹配：不表示 support 或 limitation，也不构成结论关系判断。",
            "status": "derived",
            "note": "需要 Agent 阅读上下文后才能建立真实结论关系。",
        }
    else:
        if explanation is None:
            explanation = missing_explanation("没有匹配的外部释义账本记录；需要 Agent 阅读上下文/外部条文，当前不推测含义。")
        relation = missing_explanation("上下文不足，不能判断 support/limitation 或与结论的关系；需要 Agent 阅读上下文。")
    card = {
        "query": query,
        "matched_block_id": block.get("block_id"),
        "matched_terms": match["matched_terms"],
        "match_score": round(match["score"], 4),
        "section_imrad": section,
        "section_role": section_role(section),
        "imrad_assignment_confidence": imrad_confidence,
        "source": card_source(block),
        "original_quote": quote,
        "original_quote_status": "reported",
        "professional_explanation": explanation,
        "relation_to_conclusion": relation,
    }
    return card


def build_cards(case, blocks, ledger=None):
    cards = []
    queries = extract_queries(case)
    for query in queries:
        matches = []
        for position, block in enumerate(blocks):
            match = match_block(query, block)
            if match:
                matches.append((match["score"], -position, block, match))
        matches.sort(key=lambda item: (item[0], item[1]), reverse=True)
        # Bound noisy broad queries while retaining deterministic block order.
        for _, _, block, match in matches[:12]:
            cards.append(make_card(case, query, block, match, ledger))
    return cards


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build exact-quote reading cards from case queries")
    parser.add_argument("--case", required=True)
    parser.add_argument("--blocks", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--external-ledger")
    args = parser.parse_args(argv)
    try:
        case = read_json(args.case)
        if not isinstance(case, dict):
            raise ValueError("case JSON must be an object")
        blocks = read_jsonl(args.blocks)
        ledger = read_json(args.external_ledger) if args.external_ledger else None
        cards = build_cards(case, blocks, ledger)
        with Path(args.out).open("w", encoding="utf-8") as handle:
            json.dump(cards, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print("reading_cards.py: %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
