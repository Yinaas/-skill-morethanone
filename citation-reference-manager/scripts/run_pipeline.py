#!/usr/bin/env python3
"""Two-phase Skill engine: deterministic baseline/prepare, validated batch/finalize."""
from __future__ import annotations

import argparse
import copy
import json
import re
import sys
import traceback
from collections import Counter
from pathlib import Path
from typing import Any

from common import (compact_entry, error_record, json_dump, json_load, sha256_text,
                    similarity, text_dump, unique_preserving_order)
from dedup import deduplicate, merge_canonical_groups
from evidence import build_changes, build_claim_ledger, change, source_registry
from ingest import discover, match_fulltexts
from manuscript import (extract_claims, insert_tokens, match_reference_items, paragraph,
                        parse_reference_items, replace_author_year_citations,
                        replace_existing_citations, split_reference_section)
from renumber import renumber_document
from verify import verify_entries

ENGINE_VERSION = "1.0.0"
SUPPORT_VALUES = {"supported", "partial", "unsupported", "unknown"}


def read_task(input_dir: Path) -> tuple[str, list[dict[str, str]]]:
    try:
        return (input_dir / "task.md").read_text(encoding="utf-8-sig"), []
    except (OSError, UnicodeDecodeError) as exc:
        return "", [error_record("TASK_READ_ERROR", str(exc), "task.md", "use_defaults_and_record")]


def load_case(input_dir: Path) -> tuple[dict[str, Any], list[dict[str, str]]]:
    try:
        value = json.loads((input_dir / "case.json").read_text(encoding="utf-8-sig"))
        if not isinstance(value, dict):
            return {}, [error_record("CASE_SCHEMA_ERROR", "case.json root must be an object", "case.json", "partial_result")]
        return value, []
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {}, [error_record("CASE_READ_ERROR", str(exc), "case.json", "failed_result")]


def effective_config(task: str, rules_path: Path, offline: bool = False, override: str | None = None) -> dict[str, Any]:
    config = json.loads(rules_path.read_text(encoding="utf-8"))
    if re.search(r"APA\s*[-—]?\s*6", task, re.I):
        config.update({"reference_style": "apa", "apa_version": "6", "citation_mode": "author-date"})
    elif re.search(r"APA\s*[-—]?\s*7|著者.?出版年|author.?date|author.?year", task, re.I):
        if re.search(r"APA", task, re.I):
            config["reference_style"] = "apa"
            config["apa_version"] = "7"
        config["citation_mode"] = "author-date"
    if re.search(r"顺序编码|顺序编码制|numeric|numbered", task, re.I):
        config["citation_mode"] = "numeric"
    if re.search(r"脚注|footnote", task, re.I):
        config["citation_mode"] = "footnote"
    if re.search(r"上标|superscript", task, re.I):
        config["numeric_style"] = "superscript"
    if re.search(r"方括号|bracket", task, re.I):
        config["numeric_style"] = "bracket"
    if override:
        config.update(json.loads(Path(override).read_text(encoding="utf-8")))
    if offline:
        config["network"] = "offline"
    return config


def extract_footnotes(paragraphs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[int, str]]:
    kept, definitions, key_by_index = [], [], {}
    pattern = re.compile(r"^\s*\[\^([^\]]+)\]:\s*(.*)$")
    for para in paragraphs:
        match = pattern.match(para["text"])
        if match:
            old_index = len(definitions) + 1
            key_by_index[old_index] = match.group(1)
            definitions.append(paragraph(para["paragraph_id"] + "_FN", f"[{old_index}] {match.group(2)}", para["locator"]))
        else:
            kept.append(para)
    return kept, definitions, key_by_index


def prepare_manuscript(manuscript: dict[str, Any], raw_entries: list[dict[str, Any]], deduped: dict[str, Any]) -> dict[str, Any]:
    if not manuscript:
        return {"body": [], "trailing": [], "claims": [], "old_numeric_mapping": {}, "reference_match_audit": [],
                "unresolved_existing": [], "source_path": "", "format": ""}
    paragraphs, footnote_paragraphs, footnote_keys = extract_footnotes(manuscript["paragraphs"])
    body, reference_paragraphs, trailing = split_reference_section(paragraphs)
    original_claims = extract_claims(body + trailing)
    reference_items = parse_reference_items(reference_paragraphs)
    footnote_items = parse_reference_items(footnote_paragraphs)
    numeric_mapping, numeric_audit = match_reference_items(reference_items, deduped["entries"])
    footnote_old_mapping, footnote_audit = match_reference_items(footnote_items, deduped["entries"])
    footnote_mapping = {footnote_keys[old]: entry_id for old, entry_id in footnote_old_mapping.items() if old in footnote_keys}
    citekey_map = {entry["citekey"]: deduped["raw_to_entry"][entry["raw_id"]] for entry in raw_entries
                   if entry.get("citekey") and entry["raw_id"] in deduped["raw_to_entry"]}
    unresolved = []
    new_body = []
    for para in body:
        text, missing = replace_existing_citations(para["text"], numeric_mapping, citekey_map, footnote_mapping)
        text, more_missing = replace_author_year_citations(text, deduped["entries"])
        item = dict(para)
        item["text"] = text
        new_body.append(item)
        unresolved.extend(missing + more_missing)
    new_trailing = []
    for para in trailing:
        text, missing = replace_existing_citations(para["text"], numeric_mapping, citekey_map, footnote_mapping)
        text, more_missing = replace_author_year_citations(text, deduped["entries"])
        item = dict(para)
        item["text"] = text
        new_trailing.append(item)
        unresolved.extend(missing + more_missing)
    claims = extract_claims(new_body + new_trailing)
    original_by_paragraph: dict[str, list[dict[str, Any]]] = {}
    for original in original_claims:
        original_by_paragraph.setdefault(original["paragraph_id"], []).append(original)
    original_offsets: Counter[str] = Counter()
    for claim in claims:
        paragraph_id = claim["paragraph_id"]
        index = original_offsets[paragraph_id]
        originals = original_by_paragraph.get(paragraph_id, [])
        converted_locator = claim["locator"]
        claim["text"] = re.sub(r"⟦cite:[^⟧]+⟧", "", claim["text"])
        if index < len(originals):
            original = originals[index]
            claim["claim_id"] = original["claim_id"]
            claim["original_text"] = original["text"]
            claim["source_text_locator"] = original["locator"]
            claim["locator"] = original["locator"]
        else:
            claim["original_text"] = claim["text"]
            claim["source_text_locator"] = converted_locator
        claim["converted_locator"] = converted_locator
        original_offsets[paragraph_id] += 1
    return {"body": new_body, "trailing": new_trailing, "claims": claims,
            "old_numeric_mapping": numeric_mapping, "reference_match_audit": numeric_audit + footnote_audit,
            "unresolved_existing": sorted(set(unresolved)), "source_path": manuscript.get("source_path", ""),
            "format": manuscript.get("format", ""), "sha256": manuscript.get("sha256", "")}


def evidence_for_claim(claim: dict[str, Any], entries: list[dict[str, Any]], fulltexts: dict[str, list[dict[str, Any]]],
                       limit: int) -> tuple[list[str], list[dict[str, Any]]]:
    ranked = sorted(((similarity(claim["text"], " ".join([entry.get("title", ""), entry.get("abstract", ""),
                                                           " ".join(entry.get("keywords") or [])])), entry["entry_id"], entry)
                     for entry in entries), key=lambda item: (-item[0], item[1]))
    candidate_ids = unique_preserving_order(claim.get("existing_entry_ids", []) + [item[1] for item in ranked[:limit]])
    by_id = {entry["entry_id"]: entry for entry in entries}
    records = []
    for entry_id in candidate_ids:
        entry = by_id[entry_id]
        record = compact_entry(entry, True)
        record["retrieval_score"] = round(next((item[0] for item in ranked if item[1] == entry_id), 0.0), 5)
        record["evidence"] = []
        if entry.get("abstract"):
            record["evidence"].append({"kind": "library_abstract", "locator": f"{entry.get('source_path')}#record={entry.get('source_record')};field=abstract",
                                       "text": entry["abstract"][:4000]})
        excerpts = []
        for pdf in fulltexts.get(entry_id, []):
            for para in pdf["paragraphs"]:
                score = similarity(claim["text"], para["text"])
                if score > 0:
                    excerpts.append((score, para["locator"], para["text"]))
        for score, locator, text in sorted(excerpts, key=lambda item: (-item[0], item[1]))[:2]:
            record["evidence"].append({"kind": "local_fulltext_excerpt", "locator": locator, "retrieval_score": round(score, 5),
                                       "text": text[:1800]})
        records.append(record)
    return candidate_ids, records


def make_batches(claims: list[dict[str, Any]], entries: list[dict[str, Any]], review_pairs: list[dict[str, Any]],
                 fulltexts: dict[str, list[dict[str, Any]]], config: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    claim_chunks = [claims[index:index + int(config["claim_batch_size"])] for index in range(0, len(claims), int(config["claim_batch_size"]))]
    pair_size = int(config["dedup_pairs_per_batch"])
    pair_chunks = [review_pairs[index:index + pair_size] for index in range(0, len(review_pairs), pair_size)]
    total = max(len(claim_chunks), len(pair_chunks))
    maximum = int(config["max_model_batches"])
    batches = []
    for index in range(min(total, maximum)):
        chunk = claim_chunks[index] if index < len(claim_chunks) else []
        claim_items = []
        for claim in chunk:
            candidate_ids, records = evidence_for_claim(claim, entries, fulltexts, int(config["candidate_entries_per_claim"]))
            claim_items.append({**claim, "candidate_entry_ids": candidate_ids, "candidate_records": records})
        batch_id = f"batch_{index + 1:03d}"
        batches.append({"batch_id": batch_id, "protocol": "Judge every claim and pair in this batch together; use only supplied material and library catalog.",
                        "requirements": {"claim_decisions": "One per claim. citation_ids must be canonical entry_id values. Assess every selected and pre-existing citation. supported requires supplied abstract/fulltext evidence; title-only topical similarity is at most unknown. List verbatim fact_spans for key terms/numbers when relevant.",
                         "dedup_decisions": "One per pair. Merge only when records identify the same intellectual work; same creator surname alone is insufficient.",
                         "output": "Write only JSON conforming to rules/llm_response.schema.json; no markdown fence."},
                        "claims": claim_items, "dedup_pairs": pair_chunks[index] if index < len(pair_chunks) else []})
    processed_claims = sum(len(batch["claims"]) for batch in batches)
    processed_pairs = sum(len(batch["dedup_pairs"]) for batch in batches)
    accounting = {"batches": len(batches), "claims_total": len(claims), "claims_batched": processed_claims,
                  "claims_unbatched": len(claims) - processed_claims, "dedup_pairs_total": len(review_pairs),
                  "dedup_pairs_batched": processed_pairs, "dedup_pairs_unbatched": len(review_pairs) - processed_pairs,
                  "max_model_batches": maximum, "reserved_model_requests": config["reserved_model_requests"]}
    return batches, accounting


def contract_names(contract: Any) -> list[str]:
    names: list[str] = []
    if isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                names.append(item)
            elif isinstance(item, dict) and isinstance(item.get("name", item.get("field")), str):
                names.append(item.get("name", item.get("field")))
    elif isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict):
            names.extend(str(key) for key in contract["properties"])
        for key, value in contract.items():
            if key in {"description", "properties", "$schema", "type"}:
                continue
            if key == "required" and isinstance(value, list):
                names.extend(contract_names(value))
                continue
            if key in {"fields", "result_fields", "required_outputs", "outputs"} and isinstance(value, (list, dict)):
                names.extend(contract_names(value))
            else:
                names.append(str(key))
    return list(dict.fromkeys(names))


def infer_contract_value(name: str, result: dict[str, Any]) -> tuple[Any, str]:
    lower = name.casefold()
    if name == "case_id" or lower in {"caseid", "case-id"}:
        return result["case_id"], "populated"
    if "status" in lower:
        return result["status"], "populated"
    if any(token in lower for token in ["manuscript", "document", "draft", "稿件", "正文"]):
        return "manuscript.md", "artifact_path"
    if any(token in lower for token in ["reference", "bibliograph", "文献表"]):
        return "references.md", "artifact_path"
    if any(token in lower for token in ["source", "evidence", "fact", "来源", "证据"]):
        return "fact_source_map.json", "artifact_path"
    if any(token in lower for token in ["change", "diff", "修改", "差异"]):
        return result["change_records"], "populated"
    if any(token in lower for token in ["uncertain", "limitation", "gap", "不确定", "边界"]):
        return result["uncertainty"], "populated"
    if "main" in lower or "result" in lower:
        return result["main_result"], "populated"
    return None, "unpopulated_unknown_contract_field"


def save_outputs(output: Path, result: dict[str, Any], artifacts: dict[str, Any]) -> None:
    output.mkdir(parents=True, exist_ok=True)
    for filename, value in artifacts.items():
        if filename.endswith(".json"):
            json_dump(output / filename, value)
        else:
            text_dump(output / filename, value)
    json_dump(output / "result.json", result)


def finalize(input_dir: str | Path, work: str | Path, output: str | Path) -> dict[str, Any]:
    input_dir, work, output = Path(input_dir), Path(work), Path(output)
    stage = work / "stage"
    case = json_load(stage / "case.json", {})
    task = json_load(stage / "task.json", {"text": ""})["text"]
    config = json_load(stage / "config.json", {})
    discovery = json_load(stage / "discovery.json", {"input_files": [], "errors": [], "uncertainty": [], "reference_pdfs": []})
    manuscript = json_load(stage / "manuscript.json", {})
    deduped = json_load(stage / "dedup.json", {"entries": [], "decisions": [], "review_pairs": []})
    raw_entries = json_load(stage / "raw_library.json", {"entries": []})["entries"]
    fulltexts = json_load(stage / "fulltext_index.json", {})
    fulltext_audit = json_load(stage / "fulltext_audit.json", [])
    batches = [json_load(path, {}) for path in sorted((work / "llm" / "batches").glob("batch_*.json"))]
    entries = deduped["entries"]
    errors = list(discovery.get("errors", []))
    uncertainty = list(discovery.get("uncertainty", []))
    decisions: dict[str, dict[str, Any]] = {}
    reviewed_pairs: dict[str, bool] = {}
    response_files = sorted((work / "llm" / "responses").glob("*.json"))
    expected_batches = {batch.get("batch_id"): batch for batch in batches}
    seen_batches = set()
    for path in response_files:
        response = json_load(path)
        if not isinstance(response, dict):
            errors.append(error_record("LLM_RESPONSE_INVALID", "response is not a JSON object", path.name, "ignore_response"))
            continue
        batch_id = response.get("batch_id")
        if batch_id not in expected_batches or batch_id in seen_batches:
            errors.append(error_record("LLM_BATCH_MISMATCH", "unknown or duplicate batch_id", path.name, "ignore_response"))
            continue
        seen_batches.add(batch_id)
        batch = expected_batches[batch_id]
        requested_claims = {item["claim_id"] for item in batch["claims"]}
        supplied_claims = set()
        for item in response.get("claim_decisions", []):
            if not isinstance(item, dict) or item.get("claim_id") not in requested_claims or item.get("claim_id") in supplied_claims:
                errors.append(error_record("LLM_CLAIM_ID_INVALID", "unknown or duplicate claim decision", path.name, "ignore_item"))
                continue
            supplied_claims.add(item["claim_id"])
            ids = item.get("citation_ids", [])
            reason = item.get("reason", "")
            if not isinstance(ids, list) or any(value not in {entry["entry_id"] for entry in entries} for value in ids) or not isinstance(reason, str) or not reason.strip():
                errors.append(error_record("LLM_CITATION_INVALID", f"invalid citation IDs or missing reason for {item.get('claim_id')}", path.name, "ignore_item"))
                continue
            valid_assessments = []
            for assessment in item.get("assessments", []):
                if assessment.get("entry_id") in ids and assessment.get("support") in SUPPORT_VALUES and assessment.get("reason", "").strip():
                    valid_assessments.append(assessment)
                else:
                    errors.append(error_record("LLM_ASSESSMENT_INVALID", f"invalid assessment for {item.get('claim_id')}", path.name, "ignore_assessment"))
            confidence = item.get("confidence", 0.0)
            if not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
                confidence = 0.0
                uncertainty.append({"code": "LLM_CONFIDENCE_INVALID", "message": "confidence reset to 0", "locator": item["claim_id"]})
            decisions[item["claim_id"]] = {"needs_citation": bool(item.get("needs_citation")), "citation_ids": list(dict.fromkeys(ids)),
                                            "assessments": valid_assessments, "reason": reason, "confidence": confidence,
                                            "fact_spans": item.get("fact_spans", []) if isinstance(item.get("fact_spans", []), list) else [],
                                            "citation_form": config.get("citation_mode", "numeric")}
        for missing in requested_claims - supplied_claims:
            uncertainty.append({"code": "CLAIM_RESPONSE_MISSING", "message": "batch omitted claim; left unchanged and unassessed", "locator": missing})
        requested_pairs = {item["pair_id"] for item in batch["dedup_pairs"]}
        for item in response.get("dedup_decisions", []):
            if item.get("pair_id") not in requested_pairs or not isinstance(item.get("merge"), bool) or not item.get("reason", "").strip():
                errors.append(error_record("LLM_DEDUP_INVALID", "unknown pair, non-boolean merge, or missing reason", path.name, "ignore_item"))
                continue
            reviewed_pairs[item["pair_id"]] = item["merge"]
    accepted = {pair_id for pair_id, merge in reviewed_pairs.items() if merge}
    entries, aliases = merge_canonical_groups(entries, accepted, deduped["review_pairs"])
    for item in deduped["decisions"]:
        if item["pair_id"] in reviewed_pairs:
            item["decision"] = "review_merged" if reviewed_pairs[item["pair_id"]] else "review_kept_separate"
            review_response = next((pair for response in [json_load(path, {}) for path in response_files]
                                    for pair in response.get("dedup_decisions", []) if pair.get("pair_id") == item["pair_id"]), None)
            if review_response:
                item["reason"] += "; reviewer: " + review_response["reason"]
    claims = manuscript.get("claims", [])
    for claim in claims:
        claim["existing_entry_ids"] = [aliases.get(value, value) for value in claim.get("existing_entry_ids", [])]
    for decision in decisions.values():
        decision["citation_ids"] = [aliases.get(value, value) for value in decision["citation_ids"]]
        for assessment in decision["assessments"]:
            assessment["entry_id"] = aliases.get(assessment["entry_id"], assessment["entry_id"])
    ledger, fact_map, gaps = build_claim_ledger(claims, decisions, entries, aliases)
    for row in ledger:
        row["gap_marker_inserted"] = bool(config.get("mark_evidence_gaps", True) and row["evidence_gap"])
        if row["claim_id"] in decisions:
            decisions[row["claim_id"]]["evidence_gap"] = row["evidence_gap"]
    modified_body = insert_tokens(manuscript.get("body", []), claims, decisions,
                                  config.get("citation_mode") == "footnote", config.get("mark_evidence_gaps", True))
    rendered = renumber_document(modified_body, manuscript.get("trailing", []), entries, config, aliases)
    verification = verify_entries(entries, work / "verification_cache", config.get("network", "auto"),
                                  int(config.get("doi_timeout_seconds", 4)), int(config.get("network_budget_seconds", 24)))
    old_mapping = {old: aliases.get(entry_id, entry_id) for old, entry_id in manuscript.get("old_numeric_mapping", {}).items()}
    old_mapping = {int(old): entry_id for old, entry_id in old_mapping.items()}
    changes = build_changes(ledger, deduped["decisions"], rendered["numbers"], old_mapping, rendered["references"])
    changes.append(change("reference_list_sync", rendered.get("source_path", "manuscript"), "original reference section",
                          rendered["coverage"], "regenerated from stable citation IDs and first-appearance order"))
    if manuscript.get("unresolved_existing") or rendered["unresolved_entry_ids"]:
        uncertainty.append({"code": "UNRESOLVED_CITATION", "message": "one or more existing citations could not be mapped to real library records",
                            "items": unique_preserving_order(manuscript.get("unresolved_existing", []) + rendered["unresolved_entry_ids"])})
    for audit in manuscript.get("reference_match_audit", []):
        if audit.get("status") != "matched":
            uncertainty.append({"code": "REFERENCE_ITEM_" + audit["status"].upper(), "message": "original bibliography item not unambiguously matched",
                                "locator": audit.get("locator"), "text": audit.get("text", "")[:500]})
    for audit in fulltext_audit:
        if audit.get("status") != "matched":
            uncertainty.append({"code": "FULLTEXT_" + audit["status"].upper(), "message": "PDF not assigned to a unique library entry", "source": audit})
    for claim in claims:
        if claim["claim_id"] not in decisions:
            uncertainty.append({"code": "CLAIM_UNASSESSED", "message": "semantic judgment not supplied", "locator": claim["claim_id"]})
    for pair in deduped["review_pairs"]:
        if pair["pair_id"] not in reviewed_pairs:
            uncertainty.append({"code": "DEDUP_REVIEW_MISSING", "message": "ambiguous pair kept separate pending review", "locator": pair["pair_id"]})
    for report in verification["reports"]:
        if report["status"] in {"unverified", "invalid_doi", "metadata_mismatch"}:
            uncertainty.append({"code": "SOURCE_" + report["status"].upper(), "message": report["reason"], "locator": report["entry_id"]})
        elif report["status"] == "not_checked":
            uncertainty.append({"code": "SOURCE_NO_DOI", "message": report["reason"], "locator": report["entry_id"]})
        for difference in report.get("checks", {}).get("secondary_field_differences", []):
            uncertainty.append({"code": "METADATA_FIELD_DIFFERENCE", "message": "resolver and local record differ; no automatic overwrite applied",
                                "locator": report["entry_id"], "difference": difference})
    for entry in entries:
        for conflict in entry.get("merge_conflicts", []):
            uncertainty.append({"code": "MERGED_FIELD_CONFLICT", "message": "preferred record retained; alternate preserved in conflict log",
                                "locator": entry["entry_id"], "conflict": conflict})
    case_id = case.get("case_id", case.get("id", "unknown_case"))
    if case_id == "unknown_case":
        uncertainty.append({"code": "CASE_ID_MISSING", "message": "case.json has neither case_id nor id"})
    batch_accounting = json_load(stage / "batch_accounting.json", {})
    sources = source_registry(discovery.get("input_files", []), entries, verification)
    coverage = {**rendered["coverage"], "claims_total": len(claims), "claims_assessed": len(decisions),
                "claims_with_evidence_gaps": len(gaps), "library_input_records": len(raw_entries),
                "library_canonical_records": len(entries), "dedup_decisions": len(deduped["decisions"]),
                "reference_match_items": len(manuscript.get("reference_match_audit", []))}
    unknown_contract = []
    result: dict[str, Any] = {"case_id": case_id, "status": "partial", "engine_version": ENGINE_VERSION,
        "main_result": {"manuscript": "manuscript.md", "references": "references.md", "canonical_library": "canonical_library.json"},
        "artifacts": {"manuscript": "manuscript.md", "references": "references.md", "uncited_references": "uncited_references.md",
                      "evidence_ledger": "evidence_ledger.json", "fact_source_map": "fact_source_map.json",
                      "dedup_decisions": "dedup_decisions.json", "verification": "verification_report.json",
                      "changes": "change_records.json", "coverage": "coverage.json"},
        "sources": sources, "uncertainty": uncertainty, "change_records": changes, "changes": changes,
        "coverage": coverage, "verification": verification, "deduplication": {"counts": deduped.get("counts", {}),
                      "reviewed_pairs": len(reviewed_pairs), "accepted_review_merges": len(accepted)},
        "consistency": ledger, "evidence_gaps": gaps, "exceptions": errors,
        "manual_confirmation_required": gaps + [item for item in uncertainty if item["code"] in {"METADATA_FIELD_DIFFERENCE", "MERGED_FIELD_CONFLICT", "UNRESOLVED_CITATION"}],
        "batch_accounting": {**batch_accounting, "response_files": len(response_files), "valid_batches": len(seen_batches)},
        "output_contract": case.get("output_contract", {}), "contract_field_status": {}}
    contract = case.get("output_contract", {})
    for name in contract_names(contract):
        if name not in result:
            value, state = infer_contract_value(name, result)
            result[name] = value
            result["contract_field_status"][name] = state
            if state.startswith("unpopulated"):
                unknown_contract.append(name)
        else:
            result["contract_field_status"][name] = "populated"
    if unknown_contract:
        uncertainty.append({"code": "OUTPUT_CONTRACT_UNPOPULATED", "message": "contract fields lack a safe generic mapping", "items": unknown_contract})
    critical_errors = [error for error in errors if error.get("code") in {"CASE_READ_ERROR", "MANUSCRIPT_READ_ERROR", "MANUSCRIPT_MISSING"}]
    incomplete = bool(errors or unknown_contract or critical_errors or len(decisions) < len(claims) or
                      len(reviewed_pairs) < len(deduped["review_pairs"]) or rendered["unresolved_entry_ids"] or
                      manuscript.get("unresolved_existing") or any(report["status"] in {"unverified", "invalid_doi", "metadata_mismatch"} for report in verification["reports"]))
    result["status"] = "failed" if not manuscript.get("body") and not entries else "partial" if incomplete else "success"
    result["status_reason"] = "all deterministic checks and supplied semantic batches completed; uncertainties remain explicitly listed" if result["status"] == "success" else "one or more inputs, judgments, citations, contract fields, or DOI checks remain incomplete"
    references_md = "## 同步参考文献表\n\n" + "\n".join(rendered["references"]) + ("\n" if rendered["references"] else "\n（正文暂无已解析引用。）\n")
    uncited_md = "## 未被正文引用的规范条目\n\n这些条目保留以免丢失文献库记录，不计入正文顺序编码。\n\n" + "\n".join(rendered["uncited_references"]) + "\n"
    consistency_md = ["# 正文—参考文献一致性报告", "", "| 论断 ID | 定位 | 引用 | 结论 | 理由 |", "|---|---|---|---|---|"]
    for row in ledger:
        conclusions = "; ".join(f"{item['entry_id']}: {item['support_zh']}（{item['reason']}）" for item in row["assessments"]) or row["selection_reason"]
        consistency_md.append("| " + " | ".join([row["claim_id"], row["source_text_locator"].replace("|", "\\|"),
                                                ", ".join(row["citation_ids"]), "；".join(item["support_zh"] for item in row["assessments"]) or "未评估",
                                                conclusions.replace("|", "\\|").replace("\n", " ")]) + " |")
    change_counts = Counter(item["kind"] for item in changes)
    change_md = ["# 修改与版本边界", "", "## 修改计数", ""] + [f"- {key}: {value}" for key, value in sorted(change_counts.items())]
    change_md += ["", "## 人工确认与材料缺口", ""] + [f"- `{item['code']}`：{item['message']}" for item in uncertainty]
    artifacts = {"manuscript.md": rendered["manuscript"], "references.md": references_md,
        "uncited_references.md": uncited_md, "canonical_library.json": {"entries": entries, "aliases": aliases},
        "evidence_ledger.json": ledger, "fact_source_map.json": fact_map, "consistency_report.json": ledger,
        "consistency_report.md": "\n".join(consistency_md) + "\n", "dedup_decisions.json": deduped["decisions"],
        "verification_report.json": verification, "change_records.json": changes, "sources.json": sources,
        "uncertainty.json": uncertainty, "exceptions.json": errors, "coverage.json": coverage,
        "change_summary.md": "\n".join(change_md) + "\n",
        "run_metadata.json": {"engine_version": ENGINE_VERSION, "config": config, "input_files": discovery.get("input_files", []),
                              "batch_accounting": result["batch_accounting"], "note": "No timestamps or benchmark scores are fabricated."}}
    save_outputs(output, result, artifacts)
    json_dump(stage / "final_result_snapshot.json", result)
    return result


def prepare(input_dir: str | Path, work: str | Path, output: str | Path, offline: bool = False,
            override: str | None = None) -> dict[str, Any]:
    input_dir, work, output = Path(input_dir), Path(work), Path(output)
    stage = work / "stage"
    stage.mkdir(parents=True, exist_ok=True)
    (work / "llm" / "batches").mkdir(parents=True, exist_ok=True)
    (work / "llm" / "responses").mkdir(parents=True, exist_ok=True)
    case, case_errors = load_case(input_dir)
    task, task_errors = read_task(input_dir)
    config = effective_config(task, Path(__file__).resolve().parents[1] / "rules" / "default_config.json", offline, override)
    discovery = discover(input_dir, work, case)
    discovery["errors"] = case_errors + task_errors + discovery["errors"]
    raw_entries = discovery["entries"]
    deduped = deduplicate(raw_entries)
    manuscript = prepare_manuscript(discovery["manuscript"], raw_entries, deduped)
    fulltexts, fulltext_audit = match_fulltexts(discovery["reference_pdfs"], deduped["entries"])
    batches, accounting = make_batches(manuscript["claims"], deduped["entries"], deduped["review_pairs"], fulltexts, config)
    for batch in batches:
        json_dump(work / "llm" / "batches" / (batch["batch_id"] + ".json"), batch)
    json_dump(stage / "case.json", case)
    json_dump(stage / "task.json", {"text": task})
    json_dump(stage / "config.json", config)
    json_dump(stage / "discovery.json", discovery)
    json_dump(stage / "raw_library.json", {"entries": raw_entries, "count": len(raw_entries)})
    json_dump(stage / "dedup.json", deduped)
    json_dump(stage / "manuscript.json", manuscript)
    json_dump(stage / "fulltext_index.json", fulltexts)
    json_dump(stage / "fulltext_audit.json", fulltext_audit)
    json_dump(stage / "library_catalog.json", {"entries": [compact_entry(entry, False) for entry in deduped["entries"]]})
    json_dump(stage / "batch_accounting.json", accounting)
    json_dump(work / "llm" / "batch_manifest.json", {"batches": [{"batch_id": batch["batch_id"], "path": "batches/" + batch["batch_id"] + ".json",
                                                                   "claims": len(batch["claims"]), "dedup_pairs": len(batch["dedup_pairs"])} for batch in batches],
                                                       "response_directory": "responses", "accounting": accounting})
    verification = verify_entries(deduped["entries"], work / "verification_cache", config.get("network", "auto"),
                                  int(config.get("doi_timeout_seconds", 4)), int(config.get("network_budget_seconds", 24)))
    json_dump(stage / "verification_baseline.json", verification)
    result = finalize(input_dir, work, output)
    json_dump(stage / "prepare_status.json", {"status": result["status"], "baseline_saved": True,
                                               "next": "Supply every batch response, then run finalize."})
    return result


def emergency(input_dir: Path, work: Path, output: Path, exc: Exception) -> None:
    case = json_load(work / "stage" / "case.json", None)
    if case is None:
        case = json_load(input_dir / "case.json", {})
    case_id = case.get("case_id", case.get("id", "unknown_case")) if isinstance(case, dict) else "unknown_case"
    problem = {"code": "PIPELINE_FATAL", "message": str(exc), "action": "honest_failed_result"}
    result = {"case_id": case_id, "status": "failed", "sources": [], "uncertainty": [problem],
              "change_records": [], "changes": [], "artifacts": {}, "exceptions": [problem],
              "output_contract": case.get("output_contract", {}) if isinstance(case, dict) else {}}
    for name in contract_names(result["output_contract"]):
        if name not in result:
            result[name] = None
    save_outputs(output, result, {"uncertainty.json": [problem], "change_records.json": []})
    json_dump(work / "fatal_error.json", {"error": str(exc), "traceback": traceback.format_exc()})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["prepare", "finalize"])
    parser.add_argument("--input", default="/input")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--offline", action="store_true", help="Do not attempt network verification")
    parser.add_argument("--config", help="Optional JSON overrides for documented configuration")
    args = parser.parse_args()
    try:
        result = prepare(args.input, args.work, args.output, args.offline, args.config) if args.command == "prepare" else finalize(args.input, args.work, args.output)
        print(json.dumps({"status": result["status"], "case_id": result["case_id"], "result": str(Path(args.output) / "result.json"),
                          "uncertainty": len(result.get("uncertainty", []))}, ensure_ascii=False))
        return 0
    except Exception as exc:
        emergency(Path(args.input), Path(args.work), Path(args.output), exc)
        print(json.dumps({"status": "failed", "error": str(exc), "result": str(Path(args.output) / "result.json")}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    sys.exit(main())
