#!/usr/bin/env python3
"""Audit final-object numeric tokens with occurrence-specific evidence and semantic annotations."""
from __future__ import annotations

import argparse
from pathlib import Path
import re

from lxml import etree
from pptx import Presentation

from build_deck import notes_text
from common import NUMBER_RE, normalize_number, read_json, setup_logging, sha256, update_manifest, write_json

LOCATOR = re.compile(r"\b(?:Figure|Fig\.?|Table)\s*[A-Za-z]?\d+(?:[.-]\d+)?", re.I)
CITATION = re.compile(r"\[[0-9,\s\-–]+\]")


def scientific_tokens(text: str) -> list[dict]:
    masked = CITATION.sub(lambda match: " " * len(match.group(0)), text or "")
    masked = LOCATOR.sub(lambda match: " " * len(match.group(0)), masked)
    return [{"raw": match.group(0).strip(), "normalized": normalize_number(match.group(0))} for match in NUMBER_RE.finditer(masked) if match.group(0).strip()]


def chart_text(shape) -> str:
    root = etree.fromstring(shape.chart.part.blob)
    return " ".join(node.text or "" for node in root.iter() if etree.QName(node).localname == "v")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", default="/app/work"); parser.add_argument("--output", default="/app/output")
    args = parser.parse_args()
    work, output = Path(args.work), Path(args.output)
    plan, build = read_json(work / "page_plan.json"), read_json(work / "build_log.json")
    prs = Presentation(str(output / "deck.pptx")); deck_hash = sha256(output / "deck.pptx")
    evidence = {row["evidence_id"]: row for row in plan["evidence"]}
    errors, warnings, rows = [], [], []; total = matched = 0
    for actual, spec, log in zip(prs.slides, plan["slides"], build["slide_specs"]):
        claim_semantics = list(spec.get("claim_numeric_claims", []))
        bullet_semantics = {bullet["bullet_id"]: bullet.get("numeric_claims", []) for bullet in spec.get("bullets", [])}
        all_semantics = claim_semantics + [claim for values in bullet_semantics.values() for claim in values] + [claim for qa in spec["notes"].get("qa", []) for claim in qa.get("numeric_claims", [])]
        linked = set(spec.get("claim_evidence_ids", []))
        for bullet in spec.get("bullets", []): linked.update(bullet.get("evidence_ids", []))
        for qa in spec["notes"].get("qa", []): linked.update(qa.get("evidence_ids", []))
        for claim in all_semantics:
            claim_errors = []
            if claim.get("verification_status") != "agent_verified": claim_errors.append("semantic review not confirmed")
            if not claim.get("variable"): claim_errors.append("variable missing")
            if claim.get("statistic") in {None, "", "unspecified"}: claim_errors.append("statistic missing")
            if claim.get("evidence_id") not in linked or claim.get("evidence_id") not in evidence: claim_errors.append("evidence not linked to this slide")
            excerpt = evidence.get(claim.get("evidence_id"), {}).get("source_excerpt", "")
            if normalize_number(claim["text"]) not in {item["normalized"] for item in scientific_tokens(excerpt)}: claim_errors.append("token absent from its own source excerpt")
            descriptor = f"{claim.get('statistic', '')} {claim.get('effect_measure') or ''}".lower()
            if "adjusted" in descriptor and claim.get("adjusted") is not True: claim_errors.append("adjusted estimate lacks adjusted=true")
            for message in claim_errors: errors.append({"code": "NUMERIC_SEMANTICS", "slide_id": spec["slide_id"], "token": claim["text"], "detail": message})

        def check_item(object_id: str, text: str, semantic_rows: list[dict], evidence_ids: set[str], kind: str = "scientific") -> list[dict]:
            nonlocal total, matched
            checks = []; used = set()
            for token in scientific_tokens(text):
                entry = {"object_id": object_id, "kind": kind, **token}
                if kind == "structural_metadata":
                    entry["status"] = "excluded_structural_metadata"; checks.append(entry); continue
                total += 1
                candidates = [(idx, claim) for idx, claim in enumerate(semantic_rows) if idx not in used and normalize_number(claim["text"]) == token["normalized"]]
                valid = [(idx, claim) for idx, claim in candidates if claim.get("verification_status") == "agent_verified" and claim.get("variable") and claim.get("statistic") not in {None, "", "unspecified"} and claim.get("evidence_id") in evidence_ids]
                source_match = any(token["normalized"] in {item["normalized"] for item in scientific_tokens(evidence[eid]["source_excerpt"])} for eid in evidence_ids if eid in evidence)
                semantic_match = bool(valid)
                if valid: used.add(valid[0][0])
                entry.update({"lexical_match": source_match, "semantic_match": semantic_match, "status": "passed" if source_match and semantic_match else "failed"})
                matched += int(source_match and semantic_match)
                if not source_match: errors.append({"code": "UNMATCHED_FINAL_NUMBER", "slide_id": spec["slide_id"], "object_id": object_id, "token": token})
                if not semantic_match: errors.append({"code": "UNMAPPED_FINAL_NUMBER", "slide_id": spec["slide_id"], "object_id": object_id, "token": token})
                checks.append(entry)
            return checks

        page_rows = []; shapes = {shape.shape_id: shape for shape in actual.shapes}
        structural_ids = {log["shape_map"].get("footer"), log["shape_map"].get("slide_number")}
        for shape in actual.shapes:
            if getattr(shape, "has_table", False) and shape.has_table:
                for row_index, row in enumerate(shape.table.rows):
                    for column_index, cell in enumerate(row.cells):
                        page_rows += check_item(f"table:{shape.shape_id}:{row_index}:{column_index}", cell.text, [], set())
            if getattr(shape, "has_chart", False) and shape.has_chart:
                try: value = chart_text(shape)
                except Exception as exc:
                    errors.append({"code": "CHART_XML_UNREADABLE", "slide_id": spec["slide_id"], "detail": str(exc)}); value = ""
                page_rows += check_item(f"chart:{shape.shape_id}", value, [], set())
            if not getattr(shape, "has_text_frame", False): continue
            structural = shape.shape_id in structural_ids or (shape.is_placeholder and any(word in str(shape.placeholder_format.type) for word in ("FOOTER", "DATE", "SLIDE_NUMBER", "HEADER")))
            if structural:
                page_rows += check_item(f"text:{shape.shape_id}", shape.text, [], set(), "structural_metadata")
            elif shape.shape_id == log["shape_map"]["title"]:
                page_rows += check_item(f"title:{shape.shape_id}", shape.text, claim_semantics, set(spec.get("claim_evidence_ids", [])))
            elif shape.shape_id == log["shape_map"].get("body"):
                for paragraph_index, paragraph in enumerate(shape.text_frame.paragraphs):
                    if paragraph_index == 0 and spec.get("claim"):
                        page_rows += check_item(f"claim:{shape.shape_id}", paragraph.text, claim_semantics, set(spec.get("claim_evidence_ids", [])))
                    else:
                        bullet_id = next((key for key, value in log["shape_map"].get("bullet_paragraphs", {}).items() if value == paragraph_index), None)
                        bullet = next((item for item in spec.get("bullets", []) if item["bullet_id"] == bullet_id), None)
                        page_rows += check_item(f"bullet:{bullet_id or paragraph_index}", paragraph.text, bullet.get("numeric_claims", []) if bullet else [], set(bullet.get("evidence_ids", [])) if bullet else set())
            else:
                page_rows += check_item(f"text:{shape.shape_id}", shape.text, claim_semantics, set(spec.get("claim_evidence_ids", [])))
        expected_notes = notes_text(spec); actual_notes = actual.notes_slide.notes_text_frame.text if actual.has_notes_slide else ""
        if actual_notes != expected_notes: errors.append({"code": "NOTES_MISMATCH", "slide_id": spec["slide_id"]})
        sections = expected_notes.split("\n\n") if expected_notes else []
        for section_index, section in enumerate(sections):
            if section_index < 6:
                page_rows += check_item(f"notes:{section_index}", section, claim_semantics, set(spec.get("claim_evidence_ids", [])))
            else:
                qa = spec["notes"].get("qa", [])[section_index - 6]
                page_rows += check_item(f"notes:qa:{section_index - 5}", section, qa.get("numeric_claims", []), set(qa.get("evidence_ids", [])))
        rows.append({"slide_id": spec["slide_id"], "checks": page_rows})
    report = {"case_id": plan["case_id"], "deck_sha256": deck_hash, "page_plan_sha256": sha256(work / "page_plan.json"), "status": "failed" if errors else "passed",
              "numeric_total": total, "numeric_matched": matched, "numeric_consistency_rate": round(matched / total, 6) if total else 1.0,
              "slides": rows, "errors": errors, "warnings": warnings,
              "scope": "Final text/title/paragraph/table/chart-cache/notes occurrences; figure and page locators are labelled separately. Each occurrence consumes a matching reviewed semantic annotation within its own object."}
    write_json(output / "numeric_audit.json", report)
    update_manifest(work / "manifest.json", "numeric", {"numeric_status": report["status"], "deck_sha256": deck_hash})
    setup_logging(work, "numeric").info("numeric %s %d/%d errors=%d", report["status"], matched, total, len(errors))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
