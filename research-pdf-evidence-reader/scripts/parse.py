#!/usr/bin/env python3
"""Extract native PDF text, derive reading order, and preserve source evidence."""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

from pdf_common import (
    ProcessingError, bbox_outside, clean_message, empty_source, natural_key,
    page_text_from_bbox, parse_bbox_xhtml, password_args, poppler_versions,
    process_error, read_png_size, require_tool, run_process, sha256_file,
    short_quote, source_anchor, union_bbox, validate_pdf_path, write_bytes,
    write_json, write_jsonl,
)


SECTION_ALIASES: dict[str, tuple[str, str]] = {
    "abstract": ("Abstract", "abstract"), "summary": ("Abstract", "abstract"),
    "摘要": ("Abstract", "abstract"),
    "introduction": ("Introduction", "introduction"), "background": ("Introduction", "introduction"),
    "引言": ("Introduction", "introduction"), "介绍": ("Introduction", "introduction"),
    "methods": ("Methods", "methods"), "method": ("Methods", "methods"),
    "methodology": ("Methods", "methods"), "materials and methods": ("Methods", "methods"),
    "materials & methods": ("Methods", "methods"), "experimental": ("Methods", "methods"),
    "experimental methods": ("Methods", "methods"), "experimental section": ("Methods", "methods"),
    "patients and methods": ("Methods", "methods"), "study design": ("Methods", "methods"),
    "方法": ("Methods", "methods"), "材料与方法": ("Methods", "methods"), "实验方法": ("Methods", "methods"),
    "results": ("Results", "results"), "findings": ("Results", "results"),
    "结果": ("Results", "results"),
    "discussion": ("Discussion", "discussion"), "讨论": ("Discussion", "discussion"),
    "conclusion": ("Conclusion", "conclusion"), "conclusions": ("Conclusion", "conclusion"),
    "结论": ("Conclusion", "conclusion"),
    "references": ("References", "references"), "bibliography": ("References", "references"),
    "参考文献": ("References", "references"),
    "supplementary": ("Supplementary", "supplementary"), "supplementary material": ("Supplementary", "supplementary"),
    "supporting information": ("Supplementary", "supplementary"), "appendix": ("Supplementary", "supplementary"),
    "appendices": ("Supplementary", "supplementary"), "补充材料": ("Supplementary", "supplementary"),
    "附录": ("Supplementary", "supplementary"),
}

RESPONSIBILITIES = {
    "Title": "Identify the work; no authorship or affiliation is inferred from proximity alone.",
    "Abstract": "Summarize the work as stated by the source.",
    "Introduction": "Present context, motivation, or the stated research question.",
    "Methods": "Describe materials, procedures, measurements, or analysis.",
    "Results": "Report observations, measurements, and findings.",
    "Discussion": "Interpret findings, compare evidence, and state limitations.",
    "Conclusion": "State the source's concluding claims or implications.",
    "References": "List cited works.",
    "Supplementary": "Contain appendices or supporting material identified by the source.",
    "Unknown": "No reliable semantic responsibility assigned.",
}

CAPTION_RE = re.compile(r"^\s*(Figure|Fig\.?|Table|图|表)\s*([A-Za-z]?\d+(?:[.:-]\d+)?)?\s*(?:[.:：]|\b)?", re.I)
SUBFIG_RE = re.compile(r"(?<!\w)\(([A-Za-z]|\d{1,2})\)")
SECTION_NUMBER_RE = re.compile(r"^\s*((?:\d+\.)*\d+(?:\.\d+)*)[.)]?\s+(.+?)\s*$")
ROMAN_SECTION_RE = re.compile(r"^\s*(?:[IVXLCDM]+|[A-Z])[.)]\s+(.+?)\s*$")
CJK_SECTION_RE = re.compile(r"^\s*[一二三四五六七八九十百]+[、.)．]\s*(.+?)\s*$")
EQUATION_NUMBER_RE = re.compile(r"^\s*\(?((?:\d+\.)*\d+|[A-Z]\d*)\)?\s*$")
MATH_CHARS = set("=±×÷∓⋅∑∏∫∮√∞≈≠≤≥≪≫∈∉⊂⊃∪∩∂∇→←↔⇒⇔∝°αβγδεζηθικλμνξοπρστυφχψωΓΔΘΛΞΠΣΦΨΩ⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎")


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extract native text with Poppler, preserve source anchors, and derive document structure."
    )
    parser.add_argument("pdf", metavar="PDF", help="input PDF")
    parser.add_argument("--preflight", required=True, metavar="PREFLIGHT.json", help="matching preflight report")
    parser.add_argument("--outdir", required=True, metavar="OUTDIR", help="directory for structured outputs")
    parser.add_argument("--work", required=True, dest="workdir", metavar="WORKDIR", help="directory for page previews")
    parser.add_argument("--dpi", type=int, default=150, help="preview raster resolution (default: 150)")
    parser.add_argument("--password", help="authorized user password when required; never written to outputs")
    parser.add_argument("--timeout", type=float, default=180.0, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.dpi < 36 or args.dpi > 1200:
        parser.error("--dpi must be between 36 and 1200")
    return args


def load_preflight(path: str, pdf: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as handle:
        report = json.load(handle)
    if report.get("status") not in {"success", "partial"}:
        raise ProcessingError("The preflight report does not contain a usable completed inspection")
    source_file, digest = validate_pdf_path(pdf)
    if report.get("sha256") != digest:
        raise ProcessingError("The PDF SHA256 does not match the preflight report")
    if report.get("source_file") != source_file:
        # Matching hashes establish identity, but retain both paths for an auditable warning.
        report.setdefault("warnings", []).append("Preflight and parse source paths differ; SHA256 values match")
    return report


def words_bbox(words: list[dict[str, Any]]) -> list[float]:
    return union_bbox([w["bbox"] for w in words]) or [0.0, 0.0, 0.0, 0.0]


def split_line(words: list[dict[str, Any]], page_width: float) -> list[list[dict[str, Any]]]:
    """Split native lines only at observed horizontal coordinate gaps."""
    ordered = sorted(words, key=lambda w: (w["bbox"][0], w["bbox"][1]))
    if len(ordered) < 2:
        return [ordered]
    heights = [max(0.1, w["bbox"][3] - w["bbox"][1]) for w in ordered]
    line_height = statistics.median(heights)
    threshold = max(10.0, min(page_width * 0.09, line_height * 1.65))
    groups = [[ordered[0]]]
    gaps: list[float] = []
    for word in ordered[1:]:
        gap = word["bbox"][0] - groups[-1][-1]["bbox"][2]
        gaps.append(gap)
        if gap >= threshold:
            groups.append([word])
        else:
            groups[-1].append(word)
    return groups


def native_segments(pages: list[dict[str, Any]], source_file: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    segments: list[dict[str, Any]] = []
    page_ranges: list[dict[str, Any]] = []
    native_index = 0
    native_segment_index = 0
    for page_number, page in enumerate(pages, 1):
        start = len(segments)
        width = page["width"]
        for native_block in page["blocks"]:
            source_block_id = f"p{page_number:04d}-b{native_index:06d}"
            for line_number, line in enumerate(native_block["lines"]):
                line_id = f"{source_block_id}-l{line_number:03d}"
                for segment_number, words in enumerate(split_line(line["words"], width)):
                    box = words_bbox(words)
                    text = " ".join(w["text"] for w in words)
                    block_id = f"p{page_number:04d}-s{native_segment_index:06d}"
                    status = "unreadable" if "\ufffd" in text else "reported"
                    confidence = 0.45 if status == "unreadable" else 0.98
                    word_records = []
                    for word_number, word in enumerate(words):
                        word_status = "unreadable" if "\ufffd" in word["text"] else "reported"
                        word_confidence = 0.45 if word_status == "unreadable" else confidence
                        word_id = f"{block_id}-w{word_number:03d}"
                        word_records.append({
                            **word, "word_id": word_id, "block_id": word_id,
                            "parent_block_id": block_id, "page": page_number,
                            "source_file": source_file, "source_extraction": "native_pdftotext_bbox_layout",
                            "status": word_status, "confidence": word_confidence,
                            "source": source_anchor(source_file, page_number, word["bbox"], word_id,
                                                     word["text"], word_status, word_confidence),
                        })
                    segments.append({
                        "block_id": block_id,
                        "source_block_id": source_block_id,
                        "line_id": line_id,
                        "line_segment_index": segment_number,
                        "page": page_number,
                        "bbox": box,
                        "text": text,
                        "original_text": text,
                        "words": word_records,
                        # Downstream table and audit CLIs consume native line records.
                        # A segment contains only its observed portion of this line;
                        # no reading-order or cross-line text is represented as native.
                        "lines": [{"bbox": box, "words": word_records}],
                        "native_index": native_index,
                        "native_segment_index": native_segment_index,
                        "order_index": None,
                        "source_extraction": "native_pdftotext_bbox_layout",
                        "status": status,
                        "confidence": confidence,
                        "source": source_anchor(source_file, page_number, box, block_id, text, status, confidence),
                        "_height": max(0.1, box[3] - box[1]),
                        "_width": width,
                        "_page_height": page["height"],
                    })
                    native_segment_index += 1
            native_index += 1
        page_ranges.append({"page": page_number, "start": start, "end": len(segments)})
    return segments, page_ranges


def widest_central_gutter(items: list[dict[str, Any]], width: float) -> tuple[float, float] | None:
    if len(items) < 4 or width <= 0:
        return None
    lo, hi = width * 0.34, width * 0.66
    steps = max(20, int((hi - lo) / 2.0))
    xs = [lo + (hi - lo) * i / steps for i in range(steps + 1)]
    allowance = max(1, int(len(items) * 0.15))
    clear: list[bool] = []
    for x in xs:
        crossings = sum(1 for item in items if item["bbox"][0] < x < item["bbox"][2])
        clear.append(crossings <= allowance)
    best: tuple[int, int] | None = None
    index = 0
    while index < len(xs):
        if not clear[index]:
            index += 1
            continue
        end = index
        while end + 1 < len(xs) and clear[end + 1]:
            end += 1
        if best is None or end - index > best[1] - best[0]:
            best = (index, end)
        index = end + 1
    if best is None:
        return None
    start, end = xs[best[0]], xs[best[1]]
    return (start, end) if end - start >= 8.0 else None


def order_band(items: list[dict[str, Any]], width: float) -> tuple[list[dict[str, Any]], bool]:
    if len(items) < 4:
        return sorted(items, key=lambda s: (round(s["bbox"][1], 1), s["bbox"][0])), False
    paired_centers: list[float] = []
    right_candidates = [s for s in items if width * 0.44 <= s["bbox"][0] <= width * 0.70
                        and s["bbox"][2] - s["bbox"][0] < width * 0.58]
    for right_item in right_candidates:
        partners = [s for s in items if s is not right_item and s["bbox"][0] < width * 0.35
                    and abs(s["bbox"][1] - right_item["bbox"][1]) <= max(2.0, s["_height"] * 0.4)
                    and s["bbox"][0] < right_item["bbox"][0]
                    and right_item["bbox"][0] - s["bbox"][2] >= -width * 0.04]
        if partners:
            left_item = max(partners, key=lambda s: s["bbox"][2])
            paired_centers.append((left_item["bbox"][2] + right_item["bbox"][0]) / 2)
    paired_support = len(paired_centers) >= 2
    gutter = widest_central_gutter(items, width)
    if paired_support:
        center = statistics.median(paired_centers)
        gutter = (center - 4.0, center + 4.0)
    if gutter is None:
        return sorted(items, key=lambda s: (round(s["bbox"][1], 1), s["bbox"][0])), False
    left_edge, right_edge = gutter
    if paired_support:
        center = statistics.median(paired_centers)
        left = [s for s in items if (s["bbox"][0] + s["bbox"][2]) / 2 < center
                and s["bbox"][0] < center and s["bbox"][2] - s["bbox"][0] < width * 0.62]
        right = [s for s in items if (s["bbox"][0] + s["bbox"][2]) / 2 > center
                 and s["bbox"][0] >= center - width * 0.06
                 and s["bbox"][2] - s["bbox"][0] < width * 0.62]
    else:
        left = [s for s in items if s["bbox"][2] <= left_edge + 3 and (s["bbox"][0] + s["bbox"][2]) / 2 < width / 2]
        right = [s for s in items if s["bbox"][0] >= right_edge - 3 and (s["bbox"][0] + s["bbox"][2]) / 2 > width / 2]
    assigned = {id(s) for s in left + right}
    other = [s for s in items if id(s) not in assigned]
    if len(left) < 2 or len(right) < 2 or len(left) + len(right) < len(items) * 0.62:
        return sorted(items, key=lambda s: (round(s["bbox"][1], 1), s["bbox"][0])), False
    left_y = (min(s["bbox"][1] for s in left), max(s["bbox"][3] for s in left))
    right_y = (min(s["bbox"][1] for s in right), max(s["bbox"][3] for s in right))
    overlap = max(0.0, min(left_y[1], right_y[1]) - max(left_y[0], right_y[0]))
    if overlap < min(left_y[1] - left_y[0], right_y[1] - right_y[0]) * 0.2:
        return sorted(items, key=lambda s: (round(s["bbox"][1], 1), s["bbox"][0])), False
    key = lambda s: (round(s["bbox"][1], 1), s["bbox"][0], s["native_segment_index"])
    # Deliberately finish one observed column before the other within this band.
    return sorted(left, key=key) + sorted(right, key=key) + sorted(other, key=key), True


def reading_order(segments: list[dict[str, Any]], page_ranges: list[dict[str, Any]]) -> list[dict[str, Any]]:
    decisions: list[dict[str, Any]] = []
    output: list[dict[str, Any]] = []
    for bounds in page_ranges:
        items = segments[bounds["start"]:bounds["end"]]
        if not items:
            decisions.append({"page": bounds["page"], "method": "empty", "column_bands": 0})
            continue
        width = items[0]["_width"]
        wide = [s for s in items if (
            s["bbox"][0] < width * 0.40 and s["bbox"][2] > width * 0.60 and
            s["bbox"][2] - s["bbox"][0] >= width * 0.64
        )]
        wide_ids = {id(s) for s in wide}
        narrow = [s for s in items if id(s) not in wide_ids]
        ordered_wide = sorted(wide, key=lambda s: (s["bbox"][1], s["bbox"][0]))
        page_output: list[dict[str, Any]] = []
        column_bands = 0
        emitted: set[int] = set()
        for wide_item in ordered_wide:
            band = [s for s in narrow if id(s) not in emitted and s["bbox"][1] < wide_item["bbox"][3]]
            if band:
                ordered, used_columns = order_band(band, width)
                page_output.extend(ordered)
                emitted.update(id(s) for s in band)
                column_bands += int(used_columns)
            page_output.append(wide_item)
            emitted.add(id(wide_item))
        remaining = [s for s in narrow if id(s) not in emitted]
        if remaining:
            ordered, used_columns = order_band(remaining, width)
            page_output.extend(ordered)
            column_bands += int(used_columns)
        # The algorithm above emits wide items in y order and all narrow items once.
        seen: set[str] = set()
        unique = []
        for item in page_output:
            if item["block_id"] not in seen:
                unique.append(item)
                seen.add(item["block_id"])
        missing = [s for s in items if s["block_id"] not in seen]
        unique.extend(sorted(missing, key=lambda s: s["native_segment_index"]))
        output.extend(unique)
        decisions.append({"page": bounds["page"], "method": "wide_elements_then_central_gutter_bands",
                          "wide_elements": len(wide), "column_bands": column_bands,
                          "status": "derived"})
    return output, decisions


def normalized_running_text(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\d+", "#", text.strip().lower()))


def repeated_and_footnotes(segments: list[dict[str, Any]], source_file: str) -> tuple[list[dict[str, Any]], set[str], set[str]]:
    candidates: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    median_height = statistics.median([s["_height"] for s in segments]) if segments else 10.0
    footnotes: list[dict[str, Any]] = []
    footnote_ids: set[str] = set()
    for item in segments:
        page_height = item["_page_height"]
        zone = None
        if item["bbox"][1] <= page_height * 0.12:
            zone = "running_header"
        elif item["bbox"][3] >= page_height * 0.88:
            zone = "running_footer"
        if zone:
            candidates[(zone, normalized_running_text(item["text"]))].append(item)
        text = item["text"].strip()
        bottom = item["bbox"][1] >= page_height * 0.70
        note_start = re.match(r"^(?:\d{1,3}[.)]|[*†‡§¶#])\s+\S", text)
        small = item["_height"] < median_height * 0.88
        if bottom and (note_start or (small and len(text) > 25)):
            footnote_ids.add(item["block_id"])
            footnotes.append({
                "extra_id": f"footnote-{item['block_id']}", "kind": "footnote_candidate",
                "page": item["page"], "bbox": item["bbox"], "text": item["text"],
                "original_text": item["text"], "associated_block_ids": [item["block_id"]],
                "status": "inferred", "confidence": 0.55 if note_start else 0.35,
                "source_extraction": "derived_from_native_bbox",
                "source": source_anchor(source_file, item["page"], item["bbox"], item["block_id"],
                                         item["text"], "inferred", 0.55 if note_start else 0.35),
                "deletion_applied": False,
            })
    extras: list[dict[str, Any]] = footnotes
    repeated_ids: set[str] = set()
    group_number = 0
    for (kind, normalized), items in sorted(candidates.items()):
        if len({s["page"] for s in items}) < 2 or not normalized:
            continue
        group_number += 1
        group_id = f"repeat-{group_number:04d}"
        for item in items:
            repeated_ids.add(item["block_id"])
            extras.append({
                "extra_id": f"{group_id}-{item['block_id']}", "kind": kind,
                "group_id": group_id, "normalized_text": normalized,
                "page": item["page"], "bbox": item["bbox"], "text": item["text"],
                "original_text": item["text"], "associated_block_ids": [item["block_id"]],
                "status": "derived", "confidence": min(0.95, 0.55 + 0.08 * len(items)),
                "source_extraction": "derived_from_native_bbox",
                "source": source_anchor(source_file, item["page"], item["bbox"], item["block_id"],
                                         item["text"], "derived", 0.8),
                "deletion_applied": False,
            })
    return extras, repeated_ids, footnote_ids


def heading_semantics(text: str, height: float, median_height: float) -> tuple[bool, str | None, int, str, float]:
    stripped = text.strip()
    if not stripped or len(stripped) > 180:
        return False, None, 1, "Unknown", 0.0
    numbered = SECTION_NUMBER_RE.match(stripped)
    roman_numbered = ROMAN_SECTION_RE.match(stripped) if not numbered else None
    cjk_numbered = CJK_SECTION_RE.match(stripped) if not numbered and not roman_numbered else None
    level = 1
    title_part = stripped
    if numbered:
        level = min(6, numbered.group(1).count(".") + 1)
        title_part = numbered.group(2).strip()
    elif roman_numbered or cjk_numbered:
        matched = roman_numbered or cjk_numbered
        title_part = matched.group(1).strip()
    alias_key = re.sub(r"[\s:：.]+", " ", title_part).strip().lower().rstrip(":：")
    alias_key = re.sub(r"\s+", " ", alias_key)
    if alias_key in SECTION_ALIASES:
        imrad = SECTION_ALIASES[alias_key][0]
        return True, stripped, level, imrad, 0.97
    looks_numbered = bool(numbered or roman_numbered or cjk_numbered) and len(title_part) <= 120
    looks_emphasized = height >= median_height * 1.17 and len(stripped) <= 100
    all_caps = stripped.isupper() and any(ch.isalpha() for ch in stripped) and len(stripped) <= 100
    if looks_numbered or looks_emphasized or all_caps:
        return True, stripped, level, "Unknown", 0.42 if looks_numbered else 0.32
    return False, None, level, "Unknown", 0.0


def formula_candidate(text: str) -> bool:
    stripped = text.strip()
    if not stripped or len(stripped) > 500:
        return False
    math_count = sum(ch in MATH_CHARS for ch in stripped)
    has_unicode_math = any(ch in MATH_CHARS - set("=°") for ch in stripped)
    words = stripped.split()
    natural_words = re.findall(r"(?<![A-Za-z])[A-Za-z]{2,}(?![A-Za-z])", stripped)
    ascii_expression = ("=" in stripped and len(words) <= 18 and len(natural_words) <= 2 and
                        (len(words) <= 3 or any(ch.isdigit() for ch in stripped) or
                         any(op in stripped for op in "+-*/^<>")))
    unicode_expression = has_unicode_math and len(words) <= 20 and len(natural_words) <= 4
    numbered = bool(re.search(r"\s\(?\d+(?:\.\d+)*\)?$", stripped)) and math_count > 0
    return unicode_expression or ascii_expression or numbered


GREEK = {
    "α": r"\alpha", "β": r"\beta", "γ": r"\gamma", "δ": r"\delta", "ε": r"\epsilon",
    "ζ": r"\zeta", "η": r"\eta", "θ": r"\theta", "ι": r"\iota", "κ": r"\kappa",
    "λ": r"\lambda", "μ": r"\mu", "ν": r"\nu", "ξ": r"\xi", "ο": "o", "π": r"\pi",
    "ρ": r"\rho", "σ": r"\sigma", "τ": r"\tau", "υ": r"\upsilon", "φ": r"\phi",
    "χ": r"\chi", "ψ": r"\psi", "ω": r"\omega", "Γ": r"\Gamma", "Δ": r"\Delta",
    "Θ": r"\Theta", "Λ": r"\Lambda", "Ξ": r"\Xi", "Π": r"\Pi", "Σ": r"\Sigma",
    "Φ": r"\Phi", "Ψ": r"\Psi", "Ω": r"\Omega",
}
OPERATORS = {
    "±": r"\pm", "∓": r"\mp", "×": r"\times", "÷": r"\div", "⋅": r"\cdot",
    "∑": r"\sum", "∏": r"\prod", "∫": r"\int", "∮": r"\oint", "√": r"\sqrt",
    "∞": r"\infty", "≈": r"\approx", "≠": r"\ne", "≤": r"\le", "≥": r"\ge",
    "≪": r"\ll", "≫": r"\gg", "∈": r"\in", "∉": r"\notin", "⊂": r"\subset",
    "⊃": r"\supset", "∪": r"\cup", "∩": r"\cap", "∂": r"\partial", "∇": r"\nabla",
    "→": r"\to", "←": r"\leftarrow", "↔": r"\leftrightarrow", "⇒": r"\Rightarrow",
    "⇔": r"\Leftrightarrow", "∝": r"\propto", "°": r"^\circ",
}
SUPERSCRIPT = dict(zip("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ", "0123456789+-=()ni"))
SUBSCRIPT = dict(zip("₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎", "0123456789+-=()"))


def unicode_to_latex(text: str, force_unreadable: bool) -> tuple[str | None, str, str]:
    if force_unreadable or "\ufffd" in text:
        return None, "unreadable", "Unicode mapping risk or replacement characters prevent a faithful restricted conversion."
    output: list[str] = []
    index = 0
    while index < len(text):
        ch = text[index]
        if ch in GREEK:
            output.append(GREEK[ch] + " ")
        elif ch in OPERATORS:
            output.append(OPERATORS[ch] + " ")
        elif ch in SUPERSCRIPT:
            run = []
            while index < len(text) and text[index] in SUPERSCRIPT:
                run.append(SUPERSCRIPT[text[index]])
                index += 1
            output.append("^{" + "".join(run) + "}")
            continue
        elif ch in SUBSCRIPT:
            run = []
            while index < len(text) and text[index] in SUBSCRIPT:
                run.append(SUBSCRIPT[text[index]])
                index += 1
            output.append("_{" + "".join(run) + "}")
            continue
        elif ch in "%#&":
            output.append("\\" + ch)
        elif ch == "_" or ch == "^":
            output.append("\\" + ch)
        elif ch.isascii() and (ch.isalnum() or ch in " +=-*/().,;:<>[]{}|'\\"):
            output.append(ch)
        elif ch.isspace():
            output.append(" ")
        else:
            return None, "unreadable", f"Unsupported character U+{ord(ch):04X}; no symbol or layout was inferred."
        index += 1
    latex = re.sub(r"[ \t]+", " ", "".join(output)).strip()
    return latex, "derived", "Restricted token conversion only: existing Greek letters, listed operators, and Unicode superscript/subscript runs; no missing symbols, fractions, matrices, or complex layout reconstructed."


def extract_formulas(segments: list[dict[str, Any]], preflight: dict[str, Any], source_file: str) -> tuple[list[dict[str, Any]], set[str]]:
    by_line: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in segments:
        by_line[item["line_id"]].append(item)
    formulas: list[dict[str, Any]] = []
    formula_ids: set[str] = set()
    page_risks = {int(p["page"]): bool(p.get("fonts_without_unicode")) or bool(p.get("severe_garble_risk"))
                  for p in preflight.get("pages", [])}
    for line_id, originals in sorted(by_line.items()):
        parts = sorted(originals, key=lambda s: s["bbox"][0])
        combined = " ".join(s["text"] for s in parts)
        if not formula_candidate(combined):
            continue
        page = parts[0]["page"]
        number = None
        tail = None
        body_parts = parts
        last_text = parts[-1]["text"].strip()
        match = EQUATION_NUMBER_RE.match(last_text)
        if match and len(parts) > 1:
            number = match.group(1)
            body_parts = parts[:-1]
        else:
            tail = re.search(r"\s+\(?((?:\d+\.)*\d+)\)?\s*$", combined)
            if tail and any(ch in MATH_CHARS for ch in combined[:tail.start()]):
                number = tail.group(1)
        body_text = " ".join(s["text"] for s in body_parts)
        if not formula_candidate(body_text) and not any(ch in MATH_CHARS for ch in body_text):
            continue
        latex_input = combined[:tail.start()] if tail is not None and number is not None else body_text
        box = union_bbox([s["bbox"] for s in parts]) or parts[0]["bbox"]
        formula_id = f"formula-p{page:04d}-{len(formulas) + 1:04d}"
        latex, latex_status, note = unicode_to_latex(latex_input, page_risks.get(page, False))
        status = "unreadable" if latex_status == "unreadable" else "derived"
        confidence = 0.42 if status == "unreadable" else 0.68
        sources = [source_anchor(source_file, s["page"], s["bbox"], s["block_id"], s["text"],
                                 "reported" if s["status"] == "reported" else "unreadable", s["confidence"])
                   for s in parts]
        formulas.append({
            "formula_id": formula_id, "page": page, "bbox": box,
            "original_text": combined, "text": combined,
            "native_fragments": [{"block_id": s["block_id"], "original_text": s["text"], "bbox": s["bbox"]} for s in parts],
            "equation_number": number, "latex_input_text": latex_input,
            "latex_input_status": "derived" if latex_input != combined else "reported",
            "latex": latex, "latex_status": latex_status,
            "latex_note": note, "assembly": "derived_same_baseline_native_line_segments",
            "source_extraction": "derived_same_baseline_native_line_segments",
            "associated_block_ids": [s["block_id"] for s in parts],
            "status": status, "confidence": confidence, "sources": sources,
            "source": source_anchor(source_file, page, box, parts[0]["block_id"], combined, status, confidence),
        })
        formula_ids.update(s["block_id"] for s in parts)
    return formulas, formula_ids


def extract_caption(item: dict[str, Any], source_file: str) -> dict[str, Any] | None:
    match = CAPTION_RE.match(item["text"])
    if not match:
        return None
    token = match.group(1).lower()
    kind = "table" if token.startswith("table") or token == "表" else "figure"
    label = match.group(0).strip().rstrip(".:：")
    subfigures = [{"label": m.group(0), "start": m.start(), "end": m.end()} for m in SUBFIG_RE.finditer(item["text"])]
    cid = f"caption-{item['block_id']}"
    return {
        "caption_id": cid, "kind": kind, "label": label,
        "text": item["text"], "original_text": item["text"],
        "page": item["page"], "bbox": item["bbox"], "subfigures": subfigures,
        "source_extraction": "derived_from_native_bbox", "associated_block_ids": [item["block_id"]],
        "status": "derived", "confidence": 0.9,
        "source": source_anchor(source_file, item["page"], item["bbox"], item["block_id"],
                                 item["text"], "derived", 0.9),
    }


def build_outline(
    ordered: list[dict[str, Any]], source_file: str,
) -> tuple[dict[str, Any], list[str]]:
    title_candidates: list[dict[str, Any]] = []
    roots: list[dict[str, Any]] = []
    stack: list[dict[str, Any]] = []
    section_ids: list[str] = []
    for item in ordered:
        if item["role"] == "title":
            title_candidates.append(item)
        if item["role"] != "section_heading":
            continue
        section_ids.append(item["block_id"])
        node = {
            "title": item["section_title"], "original_text": item["original_text"],
            "level": item["section_level"], "imrad": item["imrad"],
            "semantic_responsibility": RESPONSIBILITIES[item["imrad"]],
            "block_id": item["block_id"], "page": item["page"],
            "status": "derived" if item["imrad"] != "Unknown" else "inferred",
            "confidence": item.get("heading_confidence", 0.4),
            "source": item["source"], "children": [],
        }
        while stack and stack[-1]["level"] >= node["level"]:
            stack.pop()
        if stack:
            stack[-1]["children"].append(node)
        else:
            roots.append(node)
        stack.append(node)
    if title_candidates:
        title_value = " ".join(t["text"] for t in title_candidates)
        title = {
            "value": title_value, "status": "derived", "confidence": 0.62,
            "assembly": "derived_title_line_concatenation_not_a_native_text_layer",
            "sources": [t["source"] for t in title_candidates],
        }
    else:
        title = {"value": None, "status": "missing", "confidence": 0.0,
                 "sources": [empty_source(source_file, 1, "No sufficiently supported title candidate")]}
    unknown = {
        "value": None, "status": "missing", "confidence": 0.0,
        "sources": [empty_source(source_file, 1, "Not established without inference")],
    }
    return {"title": title, "authors": unknown, "affiliations": unknown,
            "sections": roots, "section_semantics": RESPONSIBILITIES}, section_ids


def classify(
    ordered: list[dict[str, Any]], preflight: dict[str, Any], repeated_ids: set[str],
    footnote_ids: set[str], formula_ids: set[str], source_file: str,
) -> list[dict[str, Any]]:
    median_height = statistics.median([s["_height"] for s in ordered]) if ordered else 10.0
    current_title: str | None = None
    current_imrad = "Unknown"
    title_finished = False
    title_previous: dict[str, Any] | None = None
    page_info = {int(p["page"]): p for p in preflight.get("pages", [])}
    captions: list[dict[str, Any]] = []
    for item in ordered:
        text = item["text"].strip()
        caption = extract_caption(item, source_file)
        is_heading, section_title, level, heading_imrad, heading_conf = heading_semantics(text, item["_height"], median_height)
        title_candidate = False
        if (item["page"] == 1 and not title_finished and (not is_heading or heading_imrad == "Unknown") and not caption and
                item["bbox"][1] < item["_page_height"] * 0.34 and
                item["_height"] >= median_height * 1.18 and len(text) >= 8 and
                item["block_id"] not in repeated_ids):
            if title_previous is None or (
                item["bbox"][1] - title_previous["bbox"][3] < item["_height"] * 1.4 and
                abs(item["_height"] - title_previous["_height"]) < item["_height"] * 0.3
            ):
                title_candidate = True
        risk = page_info.get(item["page"], {})
        if "\ufffd" in text or risk.get("severe_garble_risk"):
            item["status"] = "unreadable"
            item["confidence"] = min(item["confidence"], 0.45)
            item["source"]["status"] = "unreadable"
            item["source"]["confidence"] = item["confidence"]
        if title_candidate:
            item["role"] = "title"
            item["imrad"] = "Title"
            item["section_title"] = None
            item["section_level"] = None
            item["imrad_confidence"] = 0.62
            title_previous = item
        elif caption:
            item["role"] = "caption"
            item["imrad"] = current_imrad if current_imrad not in {"Title"} else "Unknown"
            item["section_title"] = current_title
            item["section_level"] = None
            item["imrad_confidence"] = 0.55 if current_imrad != "Unknown" else 0.2
            item["caption_id"] = caption["caption_id"]
            captions.append(caption)
            title_finished = True
        elif is_heading:
            item["role"] = "section_heading"
            item["section_title"] = section_title
            item["section_level"] = level
            item["imrad"] = heading_imrad
            item["heading_confidence"] = heading_conf
            item["imrad_confidence"] = heading_conf
            current_title = section_title
            current_imrad = heading_imrad
            title_finished = True
        elif item["block_id"] in formula_ids:
            item["role"] = "formula"
            item["section_title"] = current_title
            item["section_level"] = None
            item["imrad"] = current_imrad
            item["imrad_confidence"] = 0.55 if current_imrad != "Unknown" else 0.2
        elif item["block_id"] in footnote_ids:
            item["role"] = "footnote_candidate"
            item["section_title"] = current_title
            item["section_level"] = None
            item["imrad"] = current_imrad
            item["imrad_confidence"] = 0.5 if current_imrad != "Unknown" else 0.2
        elif item["block_id"] in repeated_ids:
            item["role"] = "running_header" if item["bbox"][1] < item["_page_height"] * 0.2 else "running_footer"
            item["section_title"] = current_title
            item["section_level"] = None
            item["imrad"] = "Unknown"
            item["imrad_confidence"] = 0.15
        else:
            item["role"] = "body"
            item["section_title"] = current_title
            item["section_level"] = None
            item["imrad"] = current_imrad if current_imrad != "Title" else "Unknown"
            item["imrad_confidence"] = 0.72 if current_imrad != "Unknown" else 0.2
            if item["page"] == 1 and text:
                title_finished = True
        item["imrad_status"] = "derived" if item["imrad"] != "Unknown" else "inferred"
        item["reading_order_status"] = "derived"
        item["source_file"] = source_file
        item["source_anchor"] = item["source"]
    return captions


def public_block(item: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in item.items() if not key.startswith("_")}


def execute(args: argparse.Namespace) -> tuple[dict[str, Any], dict[str, Any]]:
    pdf = str(Path(args.pdf).expanduser().resolve())
    source_file, digest = validate_pdf_path(pdf)
    preflight_path = str(Path(args.preflight).expanduser().resolve())
    preflight = load_preflight(preflight_path, pdf)
    outdir = Path(args.outdir).expanduser().resolve()
    workdir = Path(args.workdir).expanduser().resolve()
    raw_dir = outdir / "raw"
    preview_dir = workdir / "previews"
    raw_dir.mkdir(parents=True, exist_ok=True)
    preview_dir.mkdir(parents=True, exist_ok=True)
    tools = poppler_versions()
    errors: list[dict[str, Any]] = []
    warnings = list(preflight.get("warnings", []))

    outputs: dict[str, bytes] = {}
    for name, flags, filename in (
        ("pdftotext_default", [], "default.txt"),
        ("pdftotext_raw", ["-raw"], "raw.txt"),
        ("pdftotext_bbox_layout", ["-bbox-layout"], "bbox-layout.xhtml.txt"),
    ):
        result = run_process([require_tool("pdftotext"), *password_args(args.password), *flags, pdf, "-"],
                             timeout=args.timeout, sensitive=args.password is not None)
        if result.returncode != 0:
            raise process_error(name, result)
        outputs[filename] = result.stdout
        write_bytes(raw_dir / filename, result.stdout)
    parsed_pages = parse_bbox_xhtml(outputs["bbox-layout.xhtml.txt"])
    page_count = int(preflight["page_count"])
    if len(parsed_pages) != page_count:
        raise ProcessingError("bbox extraction page count does not match preflight")

    pages_output: list[dict[str, Any]] = []
    for index, page in enumerate(parsed_pages, 1):
        prefix = preview_dir / f"page-{index:04d}"
        result = run_process([require_tool("pdftoppm"), *password_args(args.password), "-f", str(index),
                              "-l", str(index), "-singlefile", "-r", str(args.dpi), "-png", pdf, str(prefix)],
                             timeout=args.timeout, sensitive=args.password is not None)
        preview = prefix.with_suffix(".png")
        record: dict[str, Any] = {
            "page": index, "width": page["width"], "height": page["height"],
            "bbox": [0.0, 0.0, page["width"], page["height"]],
            "source_file": source_file, "preview": None, "preview_pixels": None,
            "preview_status": "missing", "status": "reported", "confidence": 1.0,
            "block_id": None, "original_text": page_text_from_bbox(page),
        }
        if result.returncode == 0 and preview.is_file():
            try:
                pixels = read_png_size(preview)
                record.update({"preview": str(preview), "preview_pixels": list(pixels), "preview_status": "derived"})
            except Exception as exc:
                record["preview_status"] = "unreadable"
                record["status"] = "unreadable"
                errors.append({"tool": "png", "page": index, "message": clean_message(exc)})
        else:
            record["preview_status"] = "unreadable"
            record["status"] = "unreadable"
            errors.append({"tool": "pdftoppm", "page": index, "message": clean_message(process_error("pdftoppm", result))})
        pages_output.append(record)

    segments, ranges = native_segments(parsed_pages, source_file)
    original_positions = {s["block_id"]: s["native_segment_index"] for s in segments}
    ordered, order_decisions = reading_order(segments, ranges)
    for index, item in enumerate(ordered):
        item["order_index"] = index
    extras, repeated_ids, footnote_ids = repeated_and_footnotes(ordered, source_file)
    formulas, formula_ids = extract_formulas(ordered, preflight, source_file)
    captions = classify(ordered, preflight, repeated_ids, footnote_ids, formula_ids, source_file)
    outline, section_ids = build_outline(ordered, source_file)
    blocks = [public_block(s) for s in ordered]

    write_jsonl(outdir / "blocks.jsonl", blocks)
    write_json(outdir / "outline.json", outline)
    write_jsonl(outdir / "captions.jsonl", captions)
    write_jsonl(outdir / "formulas.jsonl", formulas)
    write_jsonl(outdir / "extras.jsonl", extras)
    write_json(outdir / "pages.json", {"pages": pages_output, "dpi": args.dpi,
                                       "coordinate_system": "PDF points, upper-left origin; physical pages are one-based"})

    out_of_bounds = []
    for item in ordered:
        page = parsed_pages[item["page"] - 1]
        if bbox_outside(item["bbox"], page["width"], page["height"]):
            out_of_bounds.append({"block_id": item["block_id"], "page": item["page"], "bbox": item["bbox"]})
    reordered = [s["block_id"] for s in ordered if original_positions[s["block_id"]] != s["order_index"]]
    font_risks = [int(p["page"]) for p in preflight.get("pages", []) if p.get("font_unicode_risk")]
    garble_risks = [int(p["page"]) for p in preflight.get("pages", []) if p.get("severe_garble_risk")]
    quality = {
        "status": "partial" if errors else "success",
        "source_file": source_file,
        "word_count": sum(len(s["words"]) for s in ordered),
        "native_segment_count": len(ordered),
        "reordered_segment_count": len(reordered),
        "reordered_block_ids": reordered,
        "reading_order_decisions": order_decisions,
        "out_of_bounds_bbox_count": len(out_of_bounds),
        "out_of_bounds_bboxes": out_of_bounds,
        "structure_candidates": {
            "title_lines": len([s for s in ordered if s["role"] == "title"]),
            "section_headings": len(section_ids), "captions": len(captions),
            "formula_lines": len(formulas), "extras": len(extras),
        },
        "text_layer_risk_pages": garble_risks,
        "font_unicode_risk_pages": font_risks,
        "manual_review_pages": preflight.get("needs_manual_review", []),
        "ocr_recommended_pages": preflight.get("needs_ocr", []),
        "unreadable_native_blocks": [s["block_id"] for s in ordered if s["status"] == "unreadable"],
        "measurement_notice": "Counts and coordinate checks are mechanical observations, not estimates of correctness.",
        "errors": errors,
    }
    write_json(outdir / "quality.json", quality)
    file_records = []
    for path in sorted(outdir.rglob("*")):
        if path.is_file() and path.name != "manifest.json":
            file_records.append({"path": str(path), "bytes": path.stat().st_size, "sha256": sha256_file(path)})
    for path in sorted(preview_dir.glob("*.png"), key=lambda p: natural_key(p.name)):
        file_records.append({"path": str(path), "bytes": path.stat().st_size, "sha256": sha256_file(path)})
    manifest = {
        "schema_version": "1.0", "status": "partial" if errors else "success",
        "source_file": source_file, "sha256": digest, "preflight_file": preflight_path,
        "page_count": page_count, "coordinate_system": "PDF points, upper-left origin",
        "source_extraction": "native_pdftotext_bbox_layout",
        "derived_layers": ["reading_order", "structure", "captions", "formula_line_assembly", "restricted_unicode_latex"],
        "native_layer_notice": "Segment splitting and reading-order changes are separately marked; no reordered or concatenated text is represented as the original native extraction.",
        "counts": {"blocks": len(blocks), "captions": len(captions), "formulas": len(formulas),
                   "extras": len(extras), "pages": len(pages_output)},
        "warnings": warnings, "errors": errors, "tools": tools, "files": file_records,
        "password_notice": "No password or command line containing a password is stored.",
    }
    write_json(outdir / "manifest.json", manifest)
    return manifest, quality


def main() -> int:
    args = arguments()
    outdir = Path(args.outdir).expanduser().resolve()
    try:
        outdir.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        print(f"parse: {clean_message(exc)}", file=sys.stderr)
        return 2
    initial = {"schema_version": "1.0", "status": "failed", "source_file": str(Path(args.pdf).expanduser()),
               "pages": [], "files": [], "warnings": [],
               "errors": [{"tool": "parse", "page": None, "message": "Processing did not complete."}]}
    write_json(outdir / "manifest.json", initial)
    try:
        manifest, _ = execute(args)
        return 0 if manifest["status"] in {"success", "partial"} else 2
    except Exception as exc:
        failure = dict(initial)
        failure["errors"] = [{"tool": "parse", "page": None, "message": clean_message(exc)}]
        write_json(outdir / "manifest.json", failure)
        write_json(outdir / "quality.json", {"status": "failed", "measurement_notice": "No extraction measurements are available.",
                                             "errors": failure["errors"]})
        print(f"parse: {clean_message(exc)}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
