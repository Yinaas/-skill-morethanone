#!/usr/bin/env python3
"""Run deterministic nanopublication QC and semantic-key deduplication.

No language model is called. Flags cover atomicity, vocabulary, subject support,
provenance, evidence completeness, and high-confidence eligibility. Deduplication
uses (subject_norm, relation, object_norm, qualifiers), retains every distinct
verified/unverified evidence locator, records merged_from, and sorts stably.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from pipeline_common import (
    CONFIDENCE_VALUES, EVIDENCE_TYPES, QUALIFIER_KEYS, SUFFICIENCY_VALUES,
    ensure_evidence, normalize_text, normalized_semantic, read_jsonl, utc_now,
    write_json, write_jsonl,
)

CONTROLLED_RELATIONS = {
    "reports", "causes", "increases", "decreases", "correlates_with",
    "no_association", "outperforms", "equivalent_to", "inhibits", "activates",
    "binds", "expresses", "located_in", "part_of", "has_property",
    "measured_as", "treats", "predicts", "contradicts", "inferred_from",
}
CONFIDENCE_ORDER = {"low": 0, "medium": 1, "high": 2}


def dedup_key(np: dict[str, Any]) -> tuple[Any, ...]:
    assertion = np.get("assertion") or {}
    qualifiers = assertion.get("qualifiers") or {}
    return (
        normalized_semantic((assertion.get("subject") or {}).get("normalized")
                            or (assertion.get("subject") or {}).get("text")),
        normalized_semantic(assertion.get("relation")),
        normalized_semantic((assertion.get("object") or {}).get("normalized")
                            or (assertion.get("object") or {}).get("text")),
        tuple((key, normalized_semantic(qualifiers.get(key))) for key in QUALIFIER_KEYS),
    )


def evidence_key(evidence: dict[str, Any]) -> str:
    clean = {k: v for k, v in evidence.items() if k not in {"_line_number"}}
    return json.dumps(clean, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def merge_duplicates(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for row in sorted(rows, key=lambda n: str(n.get("id") or "")):
        groups.setdefault(dedup_key(row), []).append(row)
    output = []
    for key in sorted(groups, key=lambda item: json.dumps(item, ensure_ascii=False)):
        group = groups[key]
        merged = dict(group[0])
        merged["assertion"] = dict(group[0]["assertion"])
        merged["assertion"]["linked_from"] = sorted({
            str(link) for row in group for link in (row.get("assertion", {}).get("linked_from") or []) if link
        })
        seen_evidence = set()
        evidence = []
        for row in group:
            for original in row.get("evidence", []):
                item = ensure_evidence(original)
                marker = evidence_key(item)
                if marker not in seen_evidence:
                    seen_evidence.add(marker)
                    evidence.append(item)
        evidence.sort(key=lambda e: (
            e["locator"].get("page") is None, e["locator"].get("page") or 0,
            str(e["locator"].get("paragraph_id") or ""),
            e["locator"].get("char_start") is None, e["locator"].get("char_start") or 0,
            e["quote"], e["evidence_type"],
        ))
        merged["evidence"] = evidence
        merged["merged_from"] = sorted({str(v) for row in group
                                        for v in (row.get("merged_from") or [row.get("id")]) if v})
        negations = {bool(row.get("assertion", {}).get("negation")) for row in group}
        inherited_flags = sorted({str(flag) for row in group for flag in row.get("qc_flags", [])})
        # A routine duplicate merge is recorded in merged_from, not treated as
        # an unresolved QC failure. Only semantic conflicts remain blocking flags.
        if len(negations) > 1:
            inherited_flags = sorted(set(inherited_flags + ["DEDUP_NEGATION_CONFLICT"]))
        merged["qc_flags"] = inherited_flags
        # Confidence can only decrease when records are consolidated.
        merged["confidence"] = min((row.get("confidence") or {"level": "low"} for row in group),
                                   key=lambda c: CONFIDENCE_ORDER.get(c.get("level"), 0))
        if any(row.get("status") != "success" for row in group):
            merged["status"] = "partial"
            merged["status_reason"] = ";".join(sorted({str(row.get("status_reason") or "QC_MERGED_PARTIAL")
                                                        for row in group if row.get("status") != "success"}))
        output.append(merged)
    output.sort(key=lambda row: str(row.get("id") or ""))
    return output


def atomicity_flags(np: dict[str, Any]) -> list[str]:
    assertion = np.get("assertion") or {}
    relation_raw = str(assertion.get("relation_raw") or assertion.get("relation") or "")
    relation = str(assertion.get("relation") or "")
    statement = normalize_text(assertion.get("statement_text"))
    flags = []
    # Commas also occur in numbers and parenthetical raw phrases; they are not
    # by themselves evidence of multiple predicates.
    if re.search(r"\s*(?:;|/|\band\b|\bor\b|\bplus\b)\s*", relation_raw, re.I) or \
            re.search(r"\s*(?:;|/|\band\b|\bor\b)\s*", relation, re.I):
        flags.append("MULTI_PREDICATE")
    cues = re.findall(r"\b(?:caus(?:e|es|ed|ing)|increas(?:e|es|ed)|decreas(?:e|es|ed)|"
                      r"inhibit(?:s|ed)?|activat(?:e|es|ed)|improv(?:e|es|ed)|prevent(?:s|ed)?|"
                      r"promot(?:e|es|ed)|reduc(?:e|es|ed)|associat(?:e|es|ed))\b", statement, re.I)
    if len(cues) >= 2 or (";" in statement and len(statement) > 160):
        flags.append("OVERWIDE_ASSERTION")
    if re.search(r"\b(?:and|also|moreover|furthermore|in addition|respectively)\b", statement, re.I) and \
            (len(cues) >= 1 or ";" in statement):
        flags.append("PARALLEL_CONCLUSION_REVIEW")
    return sorted(set(flags))


def evaluate(np: dict[str, Any], dismissed: set[str] | None = None) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    dismissed = dismissed or set()
    aid = str(np.get("id") or "")

    def flag(code: str, message: str) -> None:
        findings.append({"assertion_id": aid, "code": code, "message": message})

    for code in np.get("qc_flags", []):
        flag(str(code), "Inherited from deterministic duplicate consolidation.")
    flags = atomicity_flags(np)
    for code in flags:
        flag(code, "Review atomicity: multiple predicates or parallel conclusions were detected.")
    assertion = np.get("assertion") or {}
    relation = str(assertion.get("relation") or "")
    if relation not in CONTROLLED_RELATIONS:
        flag("RELATION_OUTSIDE_VOCABULARY", f"Relation is not in the controlled vocabulary: {relation}")

    subject_text = normalized_semantic((assertion.get("subject") or {}).get("text"))
    evidence = [ensure_evidence(e) for e in np.get("evidence", [])]
    supporting = [e for e in evidence if e.get("verified") and
                  subject_text and subject_text in normalized_semantic(e.get("quote"))]
    if not subject_text or not supporting:
        flag("SUBJECT_NOT_IN_SUPPORTING_QUOTE", "subject.text must occur in at least one verified supporting quote.")

    provenance = np.get("provenance")
    required = {"paper_title", "authors", "year", "journal", "doi", "version", "extracted_at",
                "skill_version", "pipeline_run_id"}
    missing_keys = sorted(required - set(provenance or {})) if isinstance(provenance, dict) else sorted(required)
    missing_essential = []
    if isinstance(provenance, dict):
        missing_essential = [key for key in (
            "paper_title", "authors", "year", "journal", "doi",
            "extracted_at", "skill_version", "pipeline_run_id")
            if provenance.get(key) is None or provenance.get(key) == "" or provenance.get(key) == []]
    if missing_keys or missing_essential:
        flag("PROVENANCE_MISSING", f"Missing keys or essential values: {sorted(set(missing_keys + missing_essential))}")

    if not evidence:
        flag("EVIDENCE_NOT_FOUND", "No evidence was bound.")
    for index, item in enumerate(evidence):
        if not normalize_text(item.get("quote")):
            flag("EVIDENCE_INCOMPLETE", f"Evidence {index} has an empty quote.")
        if item.get("evidence_type") not in EVIDENCE_TYPES or item.get("sufficiency") not in SUFFICIENCY_VALUES:
            flag("EVIDENCE_INCOMPLETE", f"Evidence {index} has invalid type/sufficiency.")
        locator = item.get("locator") or {}
        if item.get("verified"):
            for key in ("page", "paragraph_id", "char_start", "char_end"):
                if locator.get(key) is None:
                    flag("EVIDENCE_INCOMPLETE", f"Verified evidence {index} lacks locator.{key}.")
        else:
            flag("EVIDENCE_NOT_VERIFIED", f"Evidence {index} did not pass literal verification.")

    # Only source-audited atomicity false positives may reach this dismissal
    # set. All literal evidence, provenance, relation and locator failures remain.
    if dismissed:
        findings = [f for f in findings if f["code"] not in dismissed]
    confidence = np.get("confidence") or {}
    level = confidence.get("level")
    if level not in CONFIDENCE_VALUES:
        flag("CONFIDENCE_INVALID", "Confidence level is outside the controlled vocabulary.")
    high_eligible = (
        np.get("status") == "success" and bool(evidence) and
        all(item.get("verified") for item in evidence) and
        any(item.get("evidence_type") == "direct" and item.get("sufficiency") == "minimal_sufficient"
            for item in evidence) and bool(normalize_text(confidence.get("rationale"))) and
        not any(f["code"] in {"EVIDENCE_NOT_FOUND", "EVIDENCE_NOT_VERIFIED", "EVIDENCE_INCOMPLETE",
                              "SUBJECT_NOT_IN_SUPPORTING_QUOTE", "PROVENANCE_MISSING", "OVERWIDE_ASSERTION",
                              "MULTI_PREDICATE", "PARALLEL_CONCLUSION_REVIEW", "DEDUP_NEGATION_CONFLICT"}
                for f in findings)
    )
    if level == "high" and not high_eligible:
        flag("HIGH_CONFIDENCE_NOT_ELIGIBLE",
             "High confidence requires success, complete verified direct minimal-sufficient evidence, rationale, and no critical QC flags.")
    if np.get("status") != "success" and np.get("status_reason") and not evidence:
        # The concrete EVIDENCE_NOT_FOUND flag above is sufficient; avoid a redundant flag.
        pass
    # Stable order and deterministic de-duplication by code+message.
    unique = {(f["code"], f["message"]): f for f in findings}
    return [unique[key] for key in sorted(unique)]


def run(rows: list[dict[str, Any]], adjudications: list[dict[str, Any]] | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    merged = merge_duplicates(rows)
    all_findings = []
    output = []
    allowed_review_codes = {"PARALLEL_CONCLUSION_REVIEW", "OVERWIDE_ASSERTION", "MULTI_PREDICATE"}
    dismissed_by_id: dict[str, set[str]] = {}
    applied_adjudications = []
    rejected_adjudications = []
    for item in adjudications or []:
        aid = str(item.get("assertion_id") or "")
        code = str(item.get("code") or "")
        valid = (
            item.get("decision") == "false_positive"
            and code in allowed_review_codes
            and bool(normalize_text(item.get("rationale")))
            and bool(normalize_text(item.get("source_quote")))
        )
        if valid:
            dismissed_by_id.setdefault(aid, set()).add(code)
            applied_adjudications.append(item)
        else:
            rejected_adjudications.append(item)
    critical = {
        "OVERWIDE_ASSERTION", "MULTI_PREDICATE", "RELATION_OUTSIDE_VOCABULARY",
        "SUBJECT_NOT_IN_SUPPORTING_QUOTE", "PROVENANCE_MISSING", "EVIDENCE_NOT_FOUND",
        "EVIDENCE_NOT_VERIFIED", "EVIDENCE_INCOMPLETE", "HIGH_CONFIDENCE_NOT_ELIGIBLE",
        "DEDUP_NEGATION_CONFLICT",
    }
    for np in merged:
        findings = evaluate(np, dismissed_by_id.get(str(np.get("id") or ""), set()))
        codes = sorted({f["code"] for f in findings})
        np["qc_flags"] = codes
        if any(code in critical for code in codes):
            np["status"] = "partial"
            # Preserve the precise verification failure (notably
            # EVIDENCE_NOT_VERBATIM) while adding deterministic QC reasons.
            prior = str(np.get("status_reason") or "").split(";")
            np["status_reason"] = ";".join(sorted({v for v in prior + codes if v}))
        all_findings.extend(findings)
        output.append(np)
    report = {
        "status": "success" if not all_findings else "partial",
        "assertion_count": len(output), "input_assertion_count": len(rows),
        "duplicates_removed": len(rows) - len(output),
        "flags": sorted({f["code"] for f in all_findings}),
        "flag_count": len(all_findings), "findings": all_findings,
        "dedup_key": ["subject_norm", "relation", "object_norm", "qualifiers"],
        "controlled_relations": sorted(CONTROLLED_RELATIONS), "checked_at": utc_now(),
        "adjudications_applied": applied_adjudications,
        "adjudications_rejected": rejected_adjudications,
        "adjudication_rule": "Only documented false_positive atomicity cues with rationale and source_quote may be dismissed; hard evidence errors cannot be dismissed.",
    }
    return output, report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--assertions", default="/app/work/verified_assertions.jsonl")
    parser.add_argument("--output", default="/app/work/qc_assertions.jsonl")
    parser.add_argument("--report", default="/app/work/qc_report.json")
    parser.add_argument("--adjudications", default="/app/work/qc_adjudications.json",
                        help="Optional array of audited false_positive decisions for atomicity cues only")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        rows = read_jsonl(args.assertions)
        adjudications = []
        adjudication_path = Path(args.adjudications)
        if adjudication_path.is_file():
            loaded = json.loads(adjudication_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                loaded = loaded.get("adjudications", [])
            if not isinstance(loaded, list) or not all(isinstance(item, dict) for item in loaded):
                raise ValueError("qc_adjudications.json must be an array of decision objects")
            adjudications = loaded
        output, report = run(rows, adjudications)
        write_jsonl(args.output, output)
        write_jsonl(Path(args.output).with_name("retry_queue_qc.jsonl"), [
            {"assertion_id": f["assertion_id"], "reason": f["code"],
             "message": f["message"], "suggested_action": "AGENT_REVIEW_STAGE3_OR_STAGE4"}
            for f in report["findings"]
        ])
        write_json(args.report, report)
        print(json.dumps({k: report[k] for k in ("status", "assertion_count", "duplicates_removed",
                                                   "flag_count", "flags")}, sort_keys=True))
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
