#!/usr/bin/env python3
"""Claim-level evidence, fact anchors, source registry and auditable change records."""
from __future__ import annotations

import re
from typing import Any

from common import compact_entry, sha256_text

SUPPORT_LABELS = {
    "supported": "支撑", "partial": "部分支撑", "unsupported": "不支撑", "unknown": "无法判断",
    "unassessed": "未评估",
}
NUMBER_RE = re.compile(
    r"(?<![\w.])[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][+-]?\d+)?"
    r"(?:\s*(?:[×x]|[-–—~～])\s*[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][+-]?\d+)?)?"
    r"(?:\s*(?:%|ppm|ppb|rpm|dpi|GHz|MHz|kHz|Hz|GPa|MPa|kPa|Pa|bar|atm|"
    r"mmol|μmol|umol|mol/L|mol|mM|μM|nM|min|ms|μs|us|ns|mL|μL|"
    r"cm|mm|μm|nm|km|mg|kg|μg|ng|mV|mA|kW|kJ|keV|MeV|GeV|eV|"
    r"m|s|h|g|L|K|°C|°F|V|A|Ω|μΩ|W|J|M))?(?![\w]|\.\d)"
)


def change_id(kind: str, locator: str, before: str, after: str) -> str:
    return "M" + sha256_text("|".join([kind, locator, before, after]))[:14]


def change(kind: str, locator: str, before: Any, after: Any, reason: str, actor: str = "deterministic") -> dict[str, Any]:
    return {"change_id": change_id(kind, locator, str(before), str(after)), "kind": kind, "locator": locator,
            "before": before, "after": after, "reason": reason, "actor": actor}


def numeric_anchors(claim: dict[str, Any], citation_ids: list[str]) -> list[dict[str, Any]]:
    anchors = []
    for match in NUMBER_RE.finditer(claim["text"]):
        value = match.group(0)
        anchors.append({"fact_id": "F" + sha256_text(claim["claim_id"] + value + str(match.start()))[:12],
                        "claim_id": claim["claim_id"], "kind": "numeric", "text": value,
                        "source_text_locator": claim["locator"] + f";fact_chars={match.start()}-{match.end()}",
                        "citation_ids": citation_ids, "note": "numeric expression is grounded only through the parent claim's assessed sources"})
    return anchors


def build_claim_ledger(claims: list[dict[str, Any]], decisions: dict[str, dict[str, Any]],
                       entries: list[dict[str, Any]], aliases: dict[str, str] | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    aliases = aliases or {}
    by_id = {entry["entry_id"]: entry for entry in entries}
    ledger, fact_map, gaps = [], [], []
    for claim in claims:
        decision = decisions.get(claim["claim_id"], {})
        existing = [aliases.get(value, value) for value in claim.get("existing_entry_ids", [])]
        selected = [aliases.get(value, value) for value in decision.get("citation_ids", existing)]
        selected = list(dict.fromkeys(value for value in selected if value in by_id))
        assessments = []
        for item in decision.get("assessments", []):
            entry_id = aliases.get(item.get("entry_id", ""), item.get("entry_id", ""))
            if entry_id not in selected:
                continue
            support = item.get("support", "unknown")
            assessments.append({"entry_id": entry_id, "support": support, "support_zh": SUPPORT_LABELS.get(support, "无法判断"),
                                "reason": item.get("reason", ""), "evidence_locator": item.get("evidence_locator", "")})
        assessed_ids = {item["entry_id"] for item in assessments}
        for entry_id in selected:
            if entry_id not in assessed_ids:
                assessments.append({"entry_id": entry_id, "support": "unassessed", "support_zh": "未评估",
                                    "reason": "no batch judgment supplied for this citation", "evidence_locator": ""})
        evidence_gap = bool(decision.get("needs_citation", bool(selected)) and not selected)
        evidence_gap = evidence_gap or any(item["support"] in {"partial", "unsupported", "unknown", "unassessed"} for item in assessments)
        if not decision:
            evidence_gap = True
        row = {"claim_id": claim["claim_id"], "claim_text": claim["text"], "source_text_locator": claim["locator"],
               "paragraph_id": claim["paragraph_id"], "needs_citation": decision.get("needs_citation", bool(selected)),
               "insertion_point": {"paragraph_id": claim["paragraph_id"], "sentence_end": claim["end"], "placement": "before terminal punctuation except footnote mode"},
               "selection_reason": decision.get("reason", "no semantic decision supplied"),
               "confidence": decision.get("confidence", 0.0), "existing_entry_ids": existing,
               "citation_ids": selected, "citation_form": decision.get("citation_form", "configured_after_batch"),
               "assessments": assessments, "evidence_gap": evidence_gap,
               "sources": [compact_entry(by_id[entry_id]) for entry_id in selected]}
        ledger.append(row)
        fact_map.extend(numeric_anchors(claim, selected))
        for fact in decision.get("fact_spans", []):
            text = fact.get("text", "")
            if text and text in claim["text"]:
                fact_map.append({"fact_id": "F" + sha256_text(claim["claim_id"] + text + fact.get("kind", "term"))[:12],
                                 "claim_id": claim["claim_id"], "kind": fact.get("kind", "term"), "text": text,
                                 "source_text_locator": claim["locator"], "citation_ids": selected,
                                 "note": fact.get("note", "LLM-identified verbatim span; grounded through listed sources")})
        fact_map.append({"fact_id": "F" + sha256_text(claim["claim_id"] + "claim")[:12], "claim_id": claim["claim_id"],
                         "kind": "claim", "text": claim["text"], "source_text_locator": claim["locator"],
                         "citation_ids": selected, "note": "claim-level source mapping"})
        if evidence_gap:
            gaps.append({"claim_id": claim["claim_id"], "claim_text": claim["text"], "locator": claim["locator"],
                         "citation_ids": selected, "reason": "missing citation" if not selected and row["needs_citation"] else "one or more citations lack full supporting evidence",
                         "assessments": assessments})
    return ledger, fact_map, gaps


def build_changes(ledger: list[dict[str, Any]], dedup_decisions: list[dict[str, Any]],
                  final_numbers: dict[str, int], old_numeric_mapping: dict[int, str],
                  reference_lines: list[str]) -> list[dict[str, Any]]:
    records = []
    for row in ledger:
        before, after = row["existing_entry_ids"], row["citation_ids"]
        if before != after:
            records.append(change("citation_set", row["source_text_locator"], before, after, row["selection_reason"], "batch_llm_validated"))
        if row.get("gap_marker_inserted", row["evidence_gap"]):
            records.append(change("evidence_gap_marker", row["source_text_locator"], "", row["claim_id"],
                                  "evidence insufficient or not assessable", "deterministic"))
    for item in dedup_decisions:
        if item["decision"] in {"auto_merged", "review_merged", "kept_separate", "review_kept_separate"}:
            records.append(change("dedup_decision", item["pair_id"], [item.get("left_raw_id"), item.get("right_raw_id")],
                                  item["decision"], "; ".join(item.get("signals", [])) + "; " + item.get("reason", ""),
                                  "batch_llm_validated" if item["decision"].startswith("review_") else "deterministic"))
    old_by_entry = {entry_id: old for old, entry_id in old_numeric_mapping.items()}
    for entry_id, new in final_numbers.items():
        old = old_by_entry.get(entry_id)
        if old != new:
            records.append(change("renumber", entry_id, old, new, "first-appearance order synchronized across body and reference list"))
    for index, line in enumerate(reference_lines, 1):
        records.append(change("reference_format", f"reference_item={index}", "see original source_records", line,
                              "target style renderer; no unsupported field invented"))
    return records


def source_registry(input_files: list[dict[str, Any]], entries: list[dict[str, Any]], verification: dict[str, Any]) -> list[dict[str, Any]]:
    sources = []
    for item in input_files:
        sources.append({"source_id": "input_" + sha256_text(item["path"])[:12], "kind": "input_file",
                        "path": item["path"], "sha256": item.get("sha256", ""), "role": item.get("role", "material")})
    for entry in entries:
        sources.append({"source_id": entry["entry_id"], "kind": "library_record", "title": entry.get("title", ""),
                        "doi": entry.get("doi", ""), "source_records": entry.get("source_records", []),
                        "field_sources": entry.get("field_sources", {})})
    for report in verification.get("reports", []):
        if report.get("resolver"):
            sources.append({"source_id": "verification_" + report["entry_id"], "kind": "doi_resolution",
                            "entry_id": report["entry_id"], "url": report["resolver"], "status": report["status"],
                            "network_attempted": report.get("network_attempted", False), "cache_used": report.get("cache_used", False)})
    return sources
