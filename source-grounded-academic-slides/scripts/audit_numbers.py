#!/usr/bin/env python3
"""Audit every visible PPTX numeric token and declared scientific symbol.

Matching is lexical after Unicode/whitespace normalization, never approximate.
Unmatched values are reported for correction or disclosure, never silently fixed.
Original figure pixels are audited by source binding; redraw values are checked by
extract_figures.py. No OCR is used to invent values from bitmap figures.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from build_deck import slide_part_map
from common import WORK, compact, issue, read_json, sha256_file, write_json

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS = {"a": A, "p": P}
NUMBER_RE = re.compile(
    r"(?<![\w.])[+\-−–]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+\-]?\d+)?\s*(?:%|‰)?(?!\w)(?!\.\d)"
)
VARIABLE_RE = re.compile(r"(?<![\w])([A-Za-zΑ-Ωα-ω](?:_[A-Za-z0-9{}]+)?)\s*(?==)")
CITATION_RE = re.compile(r"\[(?:\d+[-–,;]?\s*)+\]")


def normalize(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or ""))
    return text.replace("−", "-").replace("–", "-").replace("—", "-")


def normalize_number(value: Any) -> str:
    text = re.sub(r"\s+", "", normalize(value))
    if re.fullmatch(r"[+\-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?(?:[eE][+\-]?\d+)?[%‰]?", text):
        text = text.replace(",", "")
    return text


def kind_of(token: str) -> str:
    clean = normalize_number(token)
    if clean.endswith("%"):
        return "percentage"
    if clean.endswith("‰"):
        return "per_mille"
    if re.fullmatch(r"(?:19|20)\d{2}", clean):
        return "year"
    if "e" in clean.lower():
        return "scientific_notation"
    if "." in clean:
        return "decimal"
    return "integer"


def visible_slide_text(archive: zipfile.ZipFile, part: str) -> list[dict[str, str]]:
    root = ET.fromstring(archive.read(part))
    result = []
    for shape in root.findall(".//p:sp", NS):
        name_node = shape.find("p:nvSpPr/p:cNvPr", NS)
        name = name_node.attrib.get("name", "shape") if name_node is not None else "shape"
        placeholder = shape.find("p:nvSpPr/p:nvPr/p:ph", NS)
        ph_type = placeholder.attrib.get("type", "body") if placeholder is not None else ""
        if ph_type in {"ftr", "dt", "sldNum"}:
            continue
        for paragraph in shape.findall(".//a:p", NS):
            text = compact("".join(node.text or "" for node in paragraph.findall(".//a:t", NS)))
            if text:
                result.append({"shape": name, "text": text})
    # Chart and diagram text not held in ordinary shapes remains visible content.
    ordinary = "".join(item["text"] for item in result)
    all_text = compact("".join(node.text or "" for node in root.findall(".//a:t", NS)))
    if not ordinary and all_text:
        result.append({"shape": "slide", "text": all_text})
    return result


def source_index(paper: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    index: dict[str, list[dict[str, Any]]] = {}
    for page in paper.get("pages", []):
        text = normalize(page.get("text", ""))
        for match in NUMBER_RE.finditer(text):
            token = match.group(0)
            key = normalize_number(token)
            context = compact(text[max(0, match.start() - 110):match.end() + 110])
            index.setdefault(key, []).append({"page": page.get("page"), "source_value": compact(token), "excerpt": context})
    return index


def occurrences_for_text(text: str):
    normalized = normalize(text)
    for match in NUMBER_RE.finditer(normalized):
        token = match.group(0)
        yield {
            "value": compact(token),
            "normalized": normalize_number(token),
            "kind": kind_of(token),
            "context": compact(normalized[max(0, match.start() - 90):match.end() + 90]),
        }


def evidence_index(slide: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Bind numeric tokens to this slide's cited excerpts, not the whole paper."""
    refs = list(slide.get("evidence") or [])
    for bullet in slide.get("bullets") or []:
        if isinstance(bullet, dict):
            refs.extend(bullet.get("evidence") or [])
    for figure in slide.get("figures") or []:
        refs.extend(figure.get("evidence") or [])
        if figure.get("caption"):
            refs.append({"page": figure.get("source_page"), "figure": figure.get("id"), "quote": figure.get("caption")})
    index: dict[str, list[dict[str, Any]]] = {}
    for ref in refs:
        if not isinstance(ref, dict):
            continue
        quote = normalize(ref.get("quote", ""))
        for match in NUMBER_RE.finditer(quote):
            token = match.group(0)
            record = dict(ref)
            record.update({"source_value": compact(token), "excerpt": compact(quote)})
            index.setdefault(normalize_number(token), []).append(record)
    return index


def figure_checks(plan: dict[str, Any], paper: dict[str, Any]) -> list[dict[str, Any]]:
    source = {compact(f.get("id")).lower().replace("figure", "fig"): f for f in paper.get("figures", [])}
    results = []
    for slide in plan.get("slides", []):
        for figure in slide.get("figures", []):
            fid = compact(figure.get("id"))
            key = fid.lower().replace("figure", "fig")
            item = source.get(key)
            caption = compact(figure.get("caption"))
            expected = compact(item.get("caption")) if item else ""
            expected_asset = figure.get("asset_sha256")
            asset_match = None
            if expected_asset and figure.get("file") and Path(figure["file"]).is_file():
                asset_match = sha256_file(figure["file"]) == expected_asset
            results.append({
                "slide": slide.get("slide"), "figure": fid,
                "id_matched": item is not None,
                "source_page": item.get("caption_page") if item else None,
                "caption_verbatim_excerpt": bool(item and caption and caption in expected),
                "mode": figure.get("mode"),
                "deck_safe": figure.get("deck_safe"),
                "asset_sha256": expected_asset,
                "asset_sha256_match": asset_match,
                "data_source": figure.get("data_source") or figure.get("chart_spec", {}).get("data_source") if isinstance(figure.get("chart_spec"), dict) else figure.get("data_source"),
            })
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deck", default="/app/output/deck.pptx")
    parser.add_argument("--plan", default=str(WORK / "plan.json"))
    parser.add_argument("--paper", default=str(WORK / "paper.json"))
    parser.add_argument("--out", default="/app/output/audit_report.json")
    args = parser.parse_args()
    deck = Path(args.deck).resolve()
    plan, paper = read_json(args.plan), read_json(args.paper)
    if not isinstance(plan, dict) or not isinstance(paper, dict):
        raise ValueError("Valid plan.json and paper.json are required.")
    source = source_index(paper)
    occurrences: list[dict[str, Any]] = []
    with zipfile.ZipFile(deck) as archive:
        parts = slide_part_map(deck)
        for page, part in sorted(parts.items()):
            units = visible_slide_text(archive, part)
            plan_slide = plan.get("slides", [])[page - 1] if page <= len(plan.get("slides", [])) else {}
            # Notes talking points are scientific narration; automatically appended
            # evidence quotes are already audited through their source mapping.
            units.extend({"shape": "speaker_notes", "text": compact(note)} for note in plan_slide.get("notes", []) if compact(note))
            anchors = evidence_index(plan_slide)
            for unit in units:
                for item in occurrences_for_text(unit["text"]):
                    anchored = anchors.get(item["normalized"], [])
                    global_matches = source.get(item["normalized"], [])
                    status = "matched" if anchored else ("unanchored" if global_matches else "unmatched")
                    item.update({
                        "slide": page, "shape": unit["shape"], "status": status,
                        "source_matches": (anchored or global_matches)[:4],
                        "evidence_anchor_match": bool(anchored),
                        "unanchored_source_matches": global_matches[:4] if not anchored else [],
                    })
                    occurrences.append(item)
    symbol_occurrences = []
    for slide in plan.get("slides", []):
        declared = list(slide.get("symbols") or [])
        for unit in slide.get("bullets", []):
            text = unit.get("text", "") if isinstance(unit, dict) else str(unit)
            declared.extend(VARIABLE_RE.findall(text))
        anchor_quotes = []
        for ref in slide.get("evidence", []):
            anchor_quotes.append(normalize(ref.get("quote", "")))
        for bullet in slide.get("bullets", []):
            if isinstance(bullet, dict):
                anchor_quotes.extend(normalize(ref.get("quote", "")) for ref in bullet.get("evidence", []))
        for symbol in dict.fromkeys(compact(s) for s in declared if compact(s)):
            pages = [p.get("page") for p in paper.get("pages", []) if symbol in normalize(p.get("text", ""))]
            anchored = any(symbol in quote for quote in anchor_quotes)
            symbol_occurrences.append({"slide": slide.get("slide"), "symbol": symbol, "status": "matched" if anchored else ("unanchored" if pages else "unmatched"), "source_pages": pages, "evidence_anchor_match": anchored})
    refs = figure_checks(plan, paper)
    unmatched = [item for item in occurrences if item["status"] == "unmatched"]
    unanchored = [item for item in occurrences if item["status"] == "unanchored"]
    unmatched_symbols = [item for item in symbol_occurrences if item["status"] != "matched"]
    bad_figures = [item for item in refs if not item["id_matched"] or not item["caption_verbatim_excerpt"] or item.get("asset_sha256_match") is False]
    uncertainty = [issue("number_unmatched", "Visible numeric token did not exactly match PDF-extracted text; correct it from the source or disclose it.", **item) for item in unmatched]
    uncertainty += [issue("number_unanchored", "The number exists elsewhere in the PDF but not in this slide's cited evidence; bind the correct condition/excerpt.", **item) for item in unanchored]
    uncertainty += [issue("symbol_unmatched", "Declared scientific symbol did not match this slide's cited evidence.", **item) for item in unmatched_symbols]
    uncertainty += [issue("figure_reference_invalid", "Figure ID/caption did not match the parsed source.", **item) for item in bad_figures]
    report = {
        "schema_version": "1.0",
        "case_id": plan.get("case_id"),
        "deck": {"path": str(deck), "sha256": sha256_file(deck)},
        "paper": paper.get("source"),
        "method": {
            "matching": "exact normalized lexical match within the slide's cited evidence; whole-PDF matches are diagnostic only",
            "scope": "all visible PPTX text and plan-authored speaker notes; footer/date/slide-number placeholders excluded",
            "figures": "original pixels use source binding; redraw literals validated by extract_figures.py; no bitmap OCR",
            "normalization": "Unicode NFKC, Unicode minus, surrounding whitespace, thousands separators",
        },
        "summary": {
            "numeric_occurrences": len(occurrences), "matched": len(occurrences) - len(unmatched) - len(unanchored),
            "unmatched": len(unmatched), "unanchored": len(unanchored), "symbols": len(symbol_occurrences),
            "unmatched_symbols": len(unmatched_symbols), "figure_references": len(refs),
            "invalid_figure_references": len(bad_figures),
        },
        "occurrences": occurrences,
        "symbol_occurrences": symbol_occurrences,
        "figure_reference_checks": refs,
        "uncertainty": uncertainty,
        "status": "passed" if not uncertainty else "failed",
    }
    write_json(args.out, report)
    print(json.dumps({"status": report["status"], "summary": report["summary"], "out": str(Path(args.out).resolve())}, ensure_ascii=False))
    return 1 if uncertainty else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"audit_numbers.py: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(2)
