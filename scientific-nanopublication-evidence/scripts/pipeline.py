#!/usr/bin/env python3
"""Deterministic non-LLM stages for the Nanopublication Skill pipeline.

Stage 3 assertion drafting and Stage 4 evidence selection are deliberately not
implemented here: the Skill Agent must write those JSONL artifacts after real
model calls. This program initializes, chunks, merges, preflights, and exports.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from pipeline_common import (
    CONFIDENCE_VALUES, FIXED_RESULT_KEYS, QUALIFIER_KEYS, SKILL_VERSION, STATUS_VALUES,
    assertion_id, contract_field_specs, derive_run_id, ensure_assertion, ensure_evidence,
    extract_output_contract, make_nanopublication, metadata_provenance, normalize_text,
    parse_pdf_path, placeholder_for, read_json, read_jsonl, sha256_bytes, sha256_file,
    utc_now, write_json, write_jsonl,
)


def load_context(work: Path) -> dict[str, Any]:
    path = work / "run_context.json"
    if not path.is_file():
        raise ValueError(f"Missing {path}; run init first")
    return read_json(path)


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def elapsed(run_status: dict[str, Any], finished: str | None = None) -> float:
    start = parse_time(run_status.get("started_at"))
    end = parse_time(finished or run_status.get("finished_at")) or datetime.now().astimezone()
    if not start:
        return 0.0
    return max(0.0, round((end - start).total_seconds(), 3))


def uncertainty(code: str, message: str, fields: list[str] | None = None,
                assertion_ids: list[str] | None = None) -> dict[str, Any]:
    # Keep the task's public vocabulary and the more explicit internal aliases;
    # both describe the same unresolved item without duplicating list entries.
    return {
        "item": code, "description": message,
        "affected_assertion_ids": assertion_ids or [],
        "code": code, "message": message, "fields": fields or [],
        "assertion_ids": assertion_ids or [],
    }


def initial_result(case_id: str, contract: Any, run_id: str, started: str) -> dict[str, Any]:
    dynamic = {name: placeholder_for(spec) for name, spec in contract_field_specs(contract).items()
               if name not in FIXED_RESULT_KEYS}
    result: dict[str, Any] = {
        "case_id": case_id,
        "nanopublications": [],
        "run_status": {
            "status": "partial", "reason": "PIPELINE_STARTED",
            "stages_completed": [0], "started_at": started, "finished_at": None,
            "model_calls_used": 0, "elapsed_seconds": 0.0,
        },
        "sources": [], "uncertainty": [],
        "change_records": [{
            "stage": 0, "name": "contract", "at": started, "pipeline_run_id": run_id,
            "action": "parse_contract_and_initialize_result",
            "artifact_path": "plan.json",
            "detail": "Parsed output contract; initialized safe placeholders.",
        }],
        "metrics": {
            "assertion_count": 0, "verified_quote_ratio": 0.0,
            "direct_evidence_ratio": 0.0, "qc_flags": [], "model_calls_used": 0,
        },
    }
    for key, value in dynamic.items():
        result[key] = value
    return result


def update_live_result(work: Path, output: Path, *, stage: int | None = None,
                       stage_name: str | None = None, status: str | None = None,
                       reason: str | None = None, model_calls: int | None = None) -> dict[str, Any]:
    result = read_json(output)
    now = utc_now()
    run_status = result.setdefault("run_status", {})
    if status in STATUS_VALUES:
        run_status["status"] = status
    if reason is not None or status == "success":
        run_status["reason"] = reason
    if status == "cannot_determine" and reason:
        uncertainty_rows = result.setdefault("uncertainty", [])
        if not any(row.get("code") == reason for row in uncertainty_rows):
            uncertainty_rows.append(uncertainty(reason, f"Run cannot determine the main result: {reason}."))
    if model_calls is not None:
        run_status["model_calls_used"] = model_calls
        result.setdefault("metrics", {})["model_calls_used"] = model_calls
    if stage is not None:
        stages = set(run_status.get("stages_completed", []))
        stages.add(stage)
        run_status["stages_completed"] = sorted(stages)
        artifacts = {
            0: "plan.json", 1: "extracted_text.md", 2: "chunks.jsonl",
            3: "assertions.jsonl", 4: "verification_report.json",
            5: "qc_report.json", 6: str(output),
        }
        record = {
            "stage": stage, "name": stage_name or f"stage_{stage}", "at": now,
            "pipeline_run_id": run_status.get("pipeline_run_id"),
            "action": f"complete_{stage_name or f'stage_{stage}'}",
            "artifact_path": artifacts.get(stage),
            "detail": reason or "Stage completed by deterministic script.",
        }
        # Stage 4 can be preflighted and verified; retain one completion record.
        records = result.setdefault("change_records", [])
        if not any(r.get("stage") == stage for r in records):
            records.append(record)
    run_status["elapsed_seconds"] = elapsed(run_status)
    write_json(output, result)
    return result


def command_init(args: argparse.Namespace) -> int:
    case_path, task_path = Path(args.case), Path(args.task)
    case_raw = case_path.read_bytes()
    task_raw = task_path.read_bytes()
    case = json.loads(case_raw.decode("utf-8-sig"))
    if not isinstance(case, dict):
        raise ValueError("case.json must contain a JSON object")
    case_id = str(case.get("case_id") or "").strip()
    if not case_id:
        raise ValueError("case.json requires non-empty case_id")
    task_text = task_raw.decode("utf-8-sig")
    contract, contract_source = extract_output_contract(case, task_text)
    work, output = Path(args.work), Path(args.output)
    work.mkdir(parents=True, exist_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    pdf_path = parse_pdf_path(case, args.pdf)
    if pdf_path and not Path(pdf_path).is_absolute():
        beside_case = case_path.resolve().parent / pdf_path
        pdf_path = str(beside_case if beside_case.is_file() else Path.cwd() / pdf_path)
    hashes = {
        "case.json": sha256_bytes(case_raw), "task.md": sha256_bytes(task_raw),
        "pdf": sha256_file(pdf_path) if pdf_path else None,
    }
    run_id = derive_run_id(case_id, args.skill_version, hashes)
    started = utc_now()
    context = {
        "case_id": case_id, "skill_version": args.skill_version,
        "run_id": run_id, "pipeline_run_id": run_id,
        "input_sha256": hashes, "case_path": str(case_path.resolve()),
        "task_path": str(task_path.resolve()), "pdf_path": pdf_path,
        "work": str(work.resolve()), "output": str(output.resolve()),
        "contract_path": str((work / "output_contract.json").resolve()),
        "started_at": started,
    }
    write_json(work / "run_context.json", context)
    write_json(work / "output_contract.json", {
        "contract": contract, "source": contract_source,
        "fields": contract_field_specs(contract),
    })
    contract_fields = sorted(contract_field_specs(contract))
    write_json(work / "plan.json", {
        "case_id": case_id,
        "pipeline_run_id": run_id,
        "pdf_path": pdf_path,
        "contract_fields": contract_fields,
        "field_stage_mapping": {field: 6 for field in contract_fields},
        "stages": [
            {"stage": 0, "artifact": "plan.json"},
            {"stage": 1, "artifact": "extraction.json"},
            {"stage": 2, "artifact": "chunks.jsonl"},
            {"stage": 3, "artifact": "assertions.jsonl"},
            {"stage": 4, "artifact": "verification_report.json"},
            {"stage": 5, "artifact": "qc_report.json"},
            {"stage": 6, "artifact": str(output)},
        ],
        "model_call_budget": {
            "total_max": 64, "pipeline_soft_max": 32,
            "assertion_drafting_max": 12, "evidence_binding_max": 10,
            "qc_adjudication_max": 4, "retry_reserve_max": 6,
        },
    })
    result = initial_result(case_id, contract, run_id, started)
    result["run_status"]["pipeline_run_id"] = run_id
    if contract_source == "not_found":
        result["run_status"]["reason"] = "OUTPUT_CONTRACT_NOT_FOUND"
        result["uncertainty"].append(uncertainty(
            "OUTPUT_CONTRACT_NOT_FOUND", "No parseable output_contract was found in case.json or task.md."))
    if pdf_path:
        available = Path(pdf_path).is_file()
        result["sources"].append({
            "path": pdf_path, "sha256": hashes["pdf"],
            "status": "pending_extraction" if available else "PDF_UNAVAILABLE",
        })
        if not available:
            result["uncertainty"].append(uncertainty(
                "PDF_UNAVAILABLE", "The declared PDF path is not a readable local file.", [pdf_path]))
    write_json(output, result)
    (work / "assertion_drafts").mkdir(parents=True, exist_ok=True)
    print(json.dumps({"run_id": run_id, "contract_fields": sorted(contract_field_specs(contract)),
                      "result": str(output)}, sort_keys=True))
    return 0


def chunk_paragraphs(paragraphs: list[dict[str, Any]], max_chars: int) -> list[dict[str, Any]]:
    units: list[dict[str, Any]] = []
    def section_priority(para: dict[str, Any]) -> int:
        section = str(para.get("section") or "").casefold()
        if "abstract" in section:
            return 0
        if "result" in section:
            return 1
        if "discussion" in section:
            return 2
        if "conclusion" in section:
            return 3
        if "reference" in section or "bibliograph" in section:
            return 6
        if "method" in section or "material" in section:
            return 5
        return 4
    ordered_paragraphs = [para for _, para in sorted(
        enumerate(paragraphs), key=lambda item: (section_priority(item[1]), item[0]))]
    for para in ordered_paragraphs:
        text = para["text"]
        if len(text) <= max_chars:
            units.append({"text": text, "paragraph_ids": [para["paragraph_id"]],
                          "page_start": para["page"], "page_end": para["page"],
                          "char_start": para["char_start"], "char_end": para["char_end"]})
            continue
        sentences = para.get("sentences") or []
        current: list[dict[str, Any]] = []
        current_len = 0

        def flush_long() -> None:
            nonlocal current, current_len
            if not current:
                return
            joined = " ".join(s["text"] for s in current)
            units.append({"text": joined, "paragraph_ids": [para["paragraph_id"]],
                          "page_start": para["page"], "page_end": para["page"],
                          "char_start": current[0]["char_start"], "char_end": current[-1]["char_end"]})
            current, current_len = [], 0

        for sentence in sentences:
            if current and current_len + len(sentence["text"]) + 1 > max_chars:
                flush_long()
            current.append(sentence)
            current_len += len(sentence["text"]) + (1 if current_len else 0)
        flush_long()
    chunks: list[dict[str, Any]] = []
    current_units: list[dict[str, Any]] = []
    length = 0
    for unit in units:
        extra = len(unit["text"]) + (2 if current_units else 0)
        if current_units and length + extra > max_chars:
            chunks.append(make_chunk(current_units, len(chunks) + 1))
            current_units, length = [], 0
            extra = len(unit["text"])
        current_units.append(unit)
        length += extra
    if current_units:
        chunks.append(make_chunk(current_units, len(chunks) + 1))
    return chunks


def make_chunk(units: list[dict[str, Any]], number: int) -> dict[str, Any]:
    return {
        "chunk_id": f"c{number:06d}", "text": "\n\n".join(u["text"] for u in units),
        "paragraph_ids": sorted({p for u in units for p in u["paragraph_ids"]}),
        "page_start": min(u["page_start"] for u in units),
        "page_end": max(u["page_end"] for u in units),
        "char_start": units[0]["char_start"], "char_end": units[-1]["char_end"],
    }


def command_prepare(args: argparse.Namespace) -> int:
    work = Path(args.work)
    context = load_context(work)
    extraction_path = work / "extraction.json"
    if not extraction_path.is_file():
        raise ValueError("Missing extraction.json; run extract first")
    extraction = read_json(extraction_path)
    paragraphs = read_jsonl(work / "paragraphs.jsonl")
    chunks = chunk_paragraphs(paragraphs, args.max_chars)
    write_jsonl(work / "chunks.jsonl", chunks)
    draft_dir = work / "assertion_drafts"
    draft_dir.mkdir(parents=True, exist_ok=True)
    instructions = """Stage 3 is performed by the Skill Agent, not by these scripts.
Read ../chunks.jsonl. After each real model request, run run_pipeline.sh record-call --stage 3.
Write one or more *.jsonl files here. Each line must be an object with an `assertion` object:
subject{text,normalized,entity_type}, relation, relation_raw,
object{text,normalized,entity_type,value,unit},
qualifiers{population,condition,dose,time,magnitude,direction},
negation, statement_text, linked_from.
Use only text-supported atomic assertions. Explicitly provide linked_from when a causal
chain assertion is derived from another assertion. Missing safe fields will be filled.
Do not put evidence bindings here; Stage 4 uses ../evidence_bindings.jsonl.
"""
    (draft_dir / "README.txt").write_text(instructions, encoding="utf-8")
    write_json(work / "stage3_request.json", {
        "case_id": context["case_id"], "pipeline_run_id": context["pipeline_run_id"],
        "input": str(work / "chunks.jsonl"), "output_directory": str(draft_dir),
        "format": "one JSON object per line with assertion",
        "requires_real_model_stage": True, "automatic_llm_calls": False,
    })
    print(json.dumps({"chunks": len(chunks), "draft_directory": str(draft_dir),
                      "extraction_status": extraction.get("status")}, sort_keys=True))
    return 4 if extraction.get("status") == "cannot_determine" else 0


def assertion_draft_paths(work: Path) -> list[Path]:
    return [Path(p) for p in sorted(glob.glob(str(work / "assertion_drafts" / "*.jsonl")))]


def command_merge(args: argparse.Namespace) -> int:
    work = Path(args.work)
    context = load_context(work)
    paths = assertion_draft_paths(work)
    if not paths:
        raise FileNotFoundError(
            f"Stage 3 agent output missing: {work / 'assertion_drafts' / '*.jsonl'}. "
            "Run prepare, have the Skill Agent draft assertions, then merge.")
    case = read_json(context["case_path"])
    extraction = read_json(work / "extraction.json")
    metadata_override_path = work / "source_metadata.json"
    if metadata_override_path.is_file():
        overrides = read_json(metadata_override_path)
        if not isinstance(overrides, dict):
            raise ValueError("source_metadata.json must contain an object of material-derived metadata")
        extraction = dict(extraction)
        metadata = dict(extraction.get("metadata") or {})
        field_aliases = {"paper_title": "title", "authors": "author", "year": "year",
                         "journal": "journal", "doi": "doi", "version": "version"}
        for output_key, metadata_key in field_aliases.items():
            value = overrides.get(output_key, overrides.get(metadata_key))
            if value not in (None, "", []):
                metadata[metadata_key] = value
        extraction["metadata"] = metadata
    provenance = metadata_provenance(case, extraction, context["skill_version"], context["pipeline_run_id"])
    merged: dict[str, dict[str, Any]] = {}
    draft_sources: dict[str, set[str]] = {}
    for path in paths:
        for row in read_jsonl(path):
            raw = row.get("assertion")
            assertion = ensure_assertion(raw, context["case_id"])
            aid = assertion_id(context["case_id"], assertion)
            if aid not in merged:
                nanopub = make_nanopublication(assertion, context["case_id"])
                nanopub["id"] = aid
                merged[aid] = nanopub
                draft_sources[aid] = set()
            else:
                existing = merged[aid]["assertion"]
                existing["linked_from"] = sorted(set(existing["linked_from"]) | set(assertion["linked_from"]))
                if not existing["statement_text"] and assertion["statement_text"]:
                    existing["statement_text"] = assertion["statement_text"]
            merged[aid]["provenance"] = dict(provenance)
            draft_sources[aid].add(f"{path.name}:{row.get('_line_number', '?')}")
    rows = []
    for aid in sorted(merged):
        row = merged[aid]
        row["draft_sources"] = sorted(draft_sources[aid])
        rows.append(row)
    write_jsonl(work / "assertions.jsonl", rows)
    write_json(work / "stage4_request.json", {
        "case_id": context["case_id"], "pipeline_run_id": context["pipeline_run_id"],
        "assertions": str(work / "assertions.jsonl"),
        "verification_corpus": str(work / "verification_corpus.txt"),
        "output": str(work / "evidence_bindings.jsonl"),
        "line_format": {"assertion_id": "a-...", "evidence": [{
            "quote": "EXACT source substring; do not rewrite",
            "evidence_type": "direct|indirect_inference|figure|table|supplementary",
            "locator": {}, "sufficiency": "minimal_sufficient|partial|scattered"}],
            "confidence": "high|medium|low", "status": "success|partial|cannot_determine|refused",
            "status_reason": None},
        "requires_real_model_stage": True, "automatic_llm_calls": False,
    })
    print(json.dumps({"assertions": len(rows), "draft_files": [str(p) for p in paths],
                      "next": str(work / 'evidence_bindings.jsonl')}, sort_keys=True))
    return 0


def command_bind(args: argparse.Namespace) -> int:
    work = Path(args.work)
    load_context(work)
    assertions = read_jsonl(work / "assertions.jsonl")
    if not assertions:
        raise ValueError("Missing or empty assertions.jsonl; run merge after Stage 3")
    binding_path = work / "evidence_bindings.jsonl"
    if not binding_path.is_file():
        raise FileNotFoundError(
            f"Stage 4 agent output missing: {binding_path}. Select exact evidence, record real model "
            "calls with record-call --stage 4, then rerun bind.")
    by_id = {row["id"]: row for row in assertions}
    grouped: dict[str, dict[str, Any]] = {}
    for row in read_jsonl(binding_path):
        aid = row.get("assertion_id")
        if aid not in by_id:
            raise ValueError(f"Unknown assertion_id in evidence_bindings.jsonl: {aid}")
        target = grouped.setdefault(aid, {"evidence": [], "confidence": "low", "confidence_rationale": "",
                                          "status": "partial", "status_reason": "EVIDENCE_NOT_FOUND"})
        evidence = row.get("evidence", [])
        if isinstance(evidence, dict):
            evidence = [evidence]
        if not isinstance(evidence, list):
            raise ValueError(f"evidence must be an array for {aid}")
        target["evidence"].extend(ensure_evidence(item) for item in evidence)
        confidence = row.get("confidence")
        if isinstance(confidence, dict):
            target["confidence_rationale"] = str(confidence.get("rationale") or "")
            confidence = confidence.get("level")
        if confidence is not None:
            if confidence not in CONFIDENCE_VALUES:
                raise ValueError(f"Invalid confidence for {aid}: {confidence}")
            target["confidence"] = confidence
        if row.get("status") is not None:
            if row["status"] not in STATUS_VALUES:
                raise ValueError(f"Invalid status for {aid}: {row['status']}")
            target["status"] = row["status"]
        if row.get("status_reason") is not None:
            target["status_reason"] = str(row["status_reason"])
        if row.get("confidence_rationale"):
            target["confidence_rationale"] = str(row["confidence_rationale"])
    bound = []
    for aid in sorted(by_id):
        nanopub = by_id[aid]
        binding = grouped.get(aid, {"evidence": [], "confidence": "low", "confidence_rationale": "",
                                    "status": "partial", "status_reason": "EVIDENCE_NOT_FOUND"})
        nanopub["evidence"] = binding["evidence"]
        nanopub["confidence"] = {"level": binding["confidence"],
                                 "rationale": binding["confidence_rationale"]}
        nanopub["status"] = binding["status"] if binding["evidence"] else "partial"
        nanopub["status_reason"] = binding["status_reason"] if binding["evidence"] else "EVIDENCE_NOT_FOUND"
        bound.append(nanopub)
    write_jsonl(work / "bound_assertions.jsonl", bound)
    write_json(work / "binding_preflight.json", {
        "assertions": len(bound), "bound_assertions": len(grouped),
        "unbound_assertions": sorted(set(by_id) - set(grouped)),
        "quotes_unchanged": True, "verification_required": True,
    })
    print(json.dumps({"assertions": len(bound), "bindings": len(grouped),
                      "next": "verify_evidence.py performs literal checks"}, sort_keys=True))
    return 0


def model_call_count(work: Path) -> int:
    path = work / "model_calls.jsonl"
    if not path.is_file():
        return 0
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


def command_record_call(args: argparse.Namespace) -> int:
    if args.stage not in (3, 4, 5):
        raise ValueError("record-call --stage must be 3, 4, or 5")
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    path = work / "model_calls.jsonl"
    event = {"stage": args.stage, "recorded_at": utc_now(), "actor": "skill_agent",
             "request_id": args.request_id}
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
    count = model_call_count(work)
    context = load_context(work)
    output = Path(context["output"])
    if output.is_file():
        update_live_result(work, output, model_calls=count)
    print(json.dumps({"model_calls_used": count, "stage": args.stage}, sort_keys=True))
    return 0


def command_stage(args: argparse.Namespace) -> int:
    work = Path(args.work)
    context = load_context(work)
    output = Path(context["output"])
    result = update_live_result(work, output, stage=args.stage,
                                stage_name=args.name, status=args.status, reason=args.reason)
    # Keep a usable partial deliverable after every deterministic handoff. This
    # also makes repeated per-chunk merge/verify cycles visible before finalize.
    incremental = {3: "assertions.jsonl", 4: "verified_assertions.jsonl", 5: "qc_assertions.jsonl"}
    filename = incremental.get(args.stage)
    if filename and (work / filename).is_file():
        rows = read_jsonl(work / filename)
        result["nanopublications"] = rows
        evidence = [e for row in rows for e in row.get("evidence", [])]
        result["metrics"]["assertion_count"] = len(rows)
        result["metrics"]["verified_quote_ratio"] = (
            round(sum(bool(e.get("verified")) for e in evidence) / len(evidence), 6)
            if evidence else 0.0)
        result["metrics"]["direct_evidence_ratio"] = (
            round(sum(e.get("evidence_type") == "direct" for e in evidence) / len(evidence), 6)
            if evidence else 0.0)
        if args.stage == 5 and (work / "qc_report.json").is_file():
            result["metrics"]["qc_flags"] = read_json(work / "qc_report.json").get("flags", [])
        write_json(output, result)
    if args.stage == 1 and (work / "extraction.json").is_file():
        extraction = read_json(work / "extraction.json")
        result["sources"] = [{
            "path": extraction.get("pdf_path", context.get("pdf_path")),
            "sha256": extraction.get("pdf_sha256"), "extractor": extraction.get("extractor"),
            "status": extraction.get("status"), "reason": extraction.get("reason"),
            "page_count": extraction.get("page_count"), "metadata": extraction.get("metadata"),
        }]
        write_json(output, result)
    print(json.dumps({"stages_completed": result["run_status"]["stages_completed"],
                      "status": result["run_status"]["status"]}, sort_keys=True))
    return 0


def command_status(args: argparse.Namespace) -> int:
    """Update orchestration status without falsely completing an agent stage."""
    work = Path(args.work)
    context = load_context(work)
    result = update_live_result(work, Path(context["output"]), status=args.status, reason=args.reason)
    print(json.dumps({"stages_completed": result["run_status"]["stages_completed"],
                      "status": result["run_status"]["status"],
                      "reason": result["run_status"].get("reason")}, sort_keys=True))
    return 0


def final_status_reason(nanopubs: list[dict[str, Any]], extraction: dict[str, Any],
                        missing: list[str], qc_flags: list[str]) -> tuple[str, str | None]:
    if extraction.get("status") == "cannot_determine":
        return "cannot_determine", str(extraction.get("reason") or "NO_TEXT_LAYER")
    if not nanopubs:
        return "cannot_determine", "NO_ASSERTIONS"
    if missing:
        return "partial", "FIELD_MISSING"
    if qc_flags:
        return "partial", "QC_FLAGS_PRESENT"
    bad = [n["id"] for n in nanopubs if n.get("status") != "success"]
    if bad:
        reasons = sorted({str(n.get("status_reason") or "ASSERTION_INCOMPLETE") for n in nanopubs
                          if n.get("status") != "success"})
        return "partial", ";".join(reasons)
    return "success", None


def clean_final_nanopub(row: dict[str, Any], case_id: str) -> dict[str, Any]:
    base = make_nanopublication(row.get("assertion", {}), case_id)
    base["id"] = row.get("id") or assertion_id(case_id, base["assertion"])
    base["evidence"] = [ensure_evidence(v) for v in row.get("evidence", [])]
    provenance = base["provenance"]
    if isinstance(row.get("provenance"), dict):
        provenance.update(row["provenance"])
    base["provenance"] = provenance
    confidence = row.get("confidence") if isinstance(row.get("confidence"), dict) else {}
    level = confidence.get("level") if confidence.get("level") in CONFIDENCE_VALUES else "low"
    base["confidence"] = {"level": level, "rationale": str(confidence.get("rationale") or "")}
    base["status"] = row.get("status") if row.get("status") in STATUS_VALUES else "partial"
    base["status_reason"] = row.get("status_reason")
    base["merged_from"] = sorted(set(row.get("merged_from", []) or [base["id"]]))
    if row.get("qc_flags"):
        base["qc_flags"] = row["qc_flags"]
    base["evidence"].sort(key=lambda e: (
        e["locator"].get("page") if e["locator"].get("page") is not None else 10**9,
        str(e["locator"].get("paragraph_id") or ""), 
        e["locator"].get("char_start") if e["locator"].get("char_start") is not None else 10**18,
        e["quote"], e["evidence_type"],
    ))
    return base


def command_finalize(args: argparse.Namespace) -> int:
    work = Path(args.work)
    context = load_context(work)
    output = Path(context["output"])
    current = read_json(output)
    case = read_json(context["case_path"])
    extraction = read_json(work / "extraction.json") if (work / "extraction.json").is_file() else {
        "status": "cannot_determine", "reason": "NO_TEXT_LAYER"}
    qc_path = work / "qc_assertions.jsonl"
    raw_nanopubs = read_jsonl(qc_path) if qc_path.is_file() else []
    nanopubs = [clean_final_nanopub(row, context["case_id"]) for row in raw_nanopubs]
    nanopubs.sort(key=lambda row: row["id"])
    contract_doc = read_json(work / "output_contract.json")
    specs = contract_field_specs(contract_doc.get("contract"))
    values_path = work / "contract_values.json"
    values: dict[str, Any] = {}
    missing: list[str] = []
    if values_path.is_file():
        loaded_values = read_json(values_path)
        if isinstance(loaded_values, dict) and isinstance(loaded_values.get("values"), dict):
            loaded_values = loaded_values["values"]
        if not isinstance(loaded_values, dict):
            raise ValueError("contract_values.json must be an object or {values: object}")
        values = loaded_values
    else:
        missing = sorted(field for field in specs if field not in FIXED_RESULT_KEYS)
    for field, spec in specs.items():
        if field in FIXED_RESULT_KEYS:
            continue
        if field not in values:
            if field not in missing:
                missing.append(field)
            current[field] = placeholder_for(spec)
        else:
            current[field] = values[field]
    # Permit explicitly provided dynamic extension values without letting them
    # override the protected run/nanopublication fields.
    for field, value in values.items():
        if field not in FIXED_RESULT_KEYS:
            current[field] = value
    current["case_id"] = context["case_id"]
    current["nanopublications"] = nanopubs
    evidence = [e for n in nanopubs for e in n["evidence"]]
    # Stage 4 reports the pre-dedup ratio; exported metrics must describe the
    # actual final evidence array after duplicate consolidation.
    verified_ratio = (sum(bool(e["verified"]) for e in evidence) / len(evidence)) if evidence else 0.0
    direct_ratio = (sum(e["evidence_type"] == "direct" for e in evidence) / len(evidence)) if evidence else 0.0
    qc_report = read_json(work / "qc_report.json") if (work / "qc_report.json").is_file() else {}
    qc_flags = sorted({str(v) for v in qc_report.get("flags", [])})
    calls = model_call_count(work)
    current["metrics"] = {
        "assertion_count": len(nanopubs), "verified_quote_ratio": round(verified_ratio, 6),
        "direct_evidence_ratio": round(direct_ratio, 6), "qc_flags": qc_flags,
        "model_calls_used": calls,
    }
    current["sources"] = [{
        "path": extraction.get("pdf_path", context.get("pdf_path")),
        "sha256": extraction.get("pdf_sha256"), "extractor": extraction.get("extractor"),
        "status": extraction.get("status"), "reason": extraction.get("reason"),
        "page_count": extraction.get("page_count"), "metadata": extraction.get("metadata"),
    }]
    old_uncertainty = [u for u in current.get("uncertainty", [])
                       if u.get("code") not in {"FIELD_MISSING", "NO_TEXT_LAYER", "VALIDATION_FAILED"}]
    for field in sorted(missing):
        old_uncertainty.append(uncertainty("FIELD_MISSING", "No value was provided; safe placeholder retained.", [field]))
    if extraction.get("status") == "cannot_determine":
        old_uncertainty.append(uncertainty(str(extraction.get("reason") or "NO_TEXT_LAYER"),
                                           "PDF text extraction could not support assertions."))
    extra_uncertainty_path = work / "uncertainty.json"
    if extra_uncertainty_path.is_file():
        extra = read_json(extra_uncertainty_path)
        if isinstance(extra, dict):
            extra = extra.get("uncertainty", [])
        if not isinstance(extra, list):
            raise ValueError("uncertainty.json must be an array or {uncertainty: array}")
        for item in extra:
            if not isinstance(item, dict):
                raise ValueError("Each uncertainty entry must be an object")
            code = str(item.get("code") or item.get("item") or "UNRESOLVED")
            message = str(item.get("message") or item.get("description") or "Agent-reported unresolved item.")
            ids = item.get("affected_assertion_ids", item.get("assertion_ids", []))
            old_uncertainty.append(uncertainty(code, message, item.get("fields", []), ids))
    # Deduplicate aliases of the same unresolved item while preserving details.
    unique_uncertainty = {}
    for item in old_uncertainty:
        marker = (item.get("code"), item.get("message"),
                  tuple(item.get("affected_assertion_ids", [])), tuple(item.get("fields", [])))
        unique_uncertainty[marker] = item
    current["uncertainty"] = sorted(unique_uncertainty.values(), key=lambda u: (u.get("code", ""), json.dumps(u, sort_keys=True)))
    status, reason = final_status_reason(nanopubs, extraction, missing, qc_flags)
    if status == "success" and current["uncertainty"]:
        status = "partial"
        reason = str(current["uncertainty"][0].get("code") or "UNRESOLVED_UNCERTAINTY")
    run_status = current["run_status"]
    run_status.update({"status": status, "reason": reason, "model_calls_used": calls})
    run_status["stages_completed"] = sorted(set(run_status.get("stages_completed", [])) | {6})
    run_status["pipeline_run_id"] = context["pipeline_run_id"]
    finished = utc_now()
    run_status["finished_at"] = finished
    run_status["elapsed_seconds"] = elapsed(run_status, finished)
    records = current.setdefault("change_records", [])
    if not any(r.get("stage") == 6 for r in records):
        records.append({"stage": 6, "name": "export", "at": finished,
                        "pipeline_run_id": context["pipeline_run_id"],
                        "action": "export_contract_result_and_self_check",
                        "artifact_path": str(output),
                        "detail": reason or "Deterministic export and self-check passed."})
    records.sort(key=lambda r: (r.get("stage", -1), r.get("at", "")))
    write_json(output, current)

    # Independent validation is part of export. Invalid candidates are kept partial.
    validator = Path(__file__).with_name("validate_result.py")
    cmd = [sys.executable, str(validator), "--result", str(output), "--case", context["case_path"],
           "--contract", str(work / "output_contract.json"), "--work", str(work), "--quiet"]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
    if proc.returncode != 0:
        current = read_json(output)
        current["run_status"]["status"] = "partial"
        current["run_status"]["reason"] = "VALIDATION_FAILED"
        current["uncertainty"].append(uncertainty("VALIDATION_FAILED", proc.stdout.strip()[-4000:]))
        current["run_status"]["finished_at"] = utc_now()
        write_json(output, current)
        # A second independent run distinguishes invalid result structure from a
        # candidate that merely had an over-optimistic success status.
        check = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
        if check.returncode != 0:
            print(check.stdout, file=sys.stderr)
            return 1

    final = read_json(output)
    evidence_map = [{
        "assertion_id": n["id"], "status": n["status"], "status_reason": n["status_reason"],
        "evidence": [{"quote": e["quote"], "verified": e["verified"], "locator": e["locator"],
                      "evidence_type": e["evidence_type"], "sufficiency": e["sufficiency"]}
                     for e in n["evidence"]],
    } for n in final["nanopublications"]]
    evidence_document = {
        "case_id": context["case_id"], "method_version": context["skill_version"],
        "pipeline_run_id": context["pipeline_run_id"],
        "claims": evidence_map, "assertions": evidence_map,
    }
    write_json(work / "evidence_map.json", evidence_document)
    write_json(output.parent / "evidence_map.json", evidence_document)
    report_lines = [
        "# Nanopublication run report", "",
        f"- case_id: `{final['case_id']}`", f"- pipeline_run_id: `{context['pipeline_run_id']}`",
        f"- status: **{final['run_status']['status']}**",
        f"- reason: `{final['run_status'].get('reason')}`",
        f"- assertions: {final['metrics']['assertion_count']}",
        f"- verified quote ratio: {final['metrics']['verified_quote_ratio']:.6f}",
        f"- direct evidence ratio: {final['metrics']['direct_evidence_ratio']:.6f}",
        f"- model calls recorded by agent: {final['metrics']['model_calls_used']}",
        "", "Offsets are zero-based `[start,end)` in the normalized verification corpus.",
        "The pipeline itself makes no LLM calls; model_calls_used only counts explicit record-call events.", "",
        "## Assertions",
    ]
    if not final["nanopublications"]:
        report_lines.append("No exportable assertions.")
    for n in final["nanopublications"]:
        report_lines.extend(["", f"### {n['id']}", n["assertion"].get("statement_text") or
                             f"{n['assertion']['subject']['text']} — {n['assertion']['relation']} — {n['assertion']['object']['text']}",
                             f"Status: {n['status']} / {n.get('status_reason')}; confidence: {n['confidence']['level']}"])
        for e in n["evidence"]:
            report_lines.append(f"- verified={e['verified']}; {e['locator']}; quote: {e['quote']}")
    report_text = "\n".join(report_lines).rstrip() + "\n"
    (work / "report.md").write_text(report_text, encoding="utf-8")
    (output.parent / "report.md").write_text(report_text, encoding="utf-8")
    artifact_names = ["extraction.json", "chunks.jsonl", "assertions.jsonl", "evidence_bindings.jsonl",
                      "verification_report.json", "qc_report.json", "evidence_map.json", "report.md"]
    artifacts = {name: sha256_file(work / name) for name in artifact_names if (work / name).is_file()}
    artifacts["result.json"] = sha256_file(output)
    manifest = {
        "case_id": context["case_id"], "skill_version": context["skill_version"],
        "run_id": context["run_id"], "pipeline_run_id": context["pipeline_run_id"],
        "input_sha256": context["input_sha256"], "artifacts_sha256": artifacts,
        "status": final["run_status"]["status"], "reason": final["run_status"].get("reason"),
        "stages_completed": final["run_status"]["stages_completed"],
        "model_calls_used": final["metrics"]["model_calls_used"],
        "network_used": False, "automatic_llm_calls": False,
    }
    write_json(work / "run_manifest.json", manifest)
    write_json(output.parent / "run_manifest.json", manifest)
    qa_document = {
        "case_id": context["case_id"],
        "status": "passed" if proc.returncode == 0 else "passed_after_status_downgrade",
        "validator": "validate_result.py",
        "initial_returncode": proc.returncode,
        "final_status": final["run_status"]["status"],
        "errors": [] if final["run_status"]["reason"] != "VALIDATION_FAILED" else ["VALIDATION_FAILED"],
    }
    write_json(work / "qa_report.json", qa_document)
    write_json(output.parent / "qa_report.json", qa_document)
    change_log_text = (
        "# Change log\n\n"
        "The authoritative staged audit trail is `result.json.change_records`. "
        "No case-specific manual revision is recorded by the deterministic exporter.\n"
    )
    (work / "change_log.md").write_text(change_log_text, encoding="utf-8")
    (output.parent / "change_log.md").write_text(change_log_text, encoding="utf-8")
    print(json.dumps({"result": str(output), "status": final["run_status"]["status"],
                      "reason": final["run_status"].get("reason"),
                      "assertions": len(final["nanopublications"])}, sort_keys=True))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=SKILL_VERSION)
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="Stage 0: parse contract and immediately create result skeleton")
    init.add_argument("--case", default="/input/case.json")
    init.add_argument("--task", default="/input/task.md")
    init.add_argument("--work", default="/app/work")
    init.add_argument("--output", default="/app/output/result.json")
    init.add_argument("--pdf", default=None)
    init.add_argument("--skill-version", default=SKILL_VERSION)
    init.set_defaults(func=command_init)

    prepare = sub.add_parser("prepare", help="Stage 2: create deterministic chunks and Stage 3 instructions")
    prepare.add_argument("--work", default="/app/work")
    prepare.add_argument("--max-chars", type=int, default=3000)
    prepare.set_defaults(func=command_prepare)

    for name, help_text, function in (("merge", "Stage 3 postprocessing: assign deterministic IDs and provenance", command_merge),
                                     ("bind", "Stage 4 preflight: combine agent evidence bindings without verification", command_bind),
                                     ("finalize", "Stage 6: apply contract values, export, and independently self-check", command_finalize)):
        child = sub.add_parser(name, help=help_text)
        child.add_argument("--work", default="/app/work")
        child.set_defaults(func=function)

    record = sub.add_parser("record-call", help="Agent records one completed real model request")
    record.add_argument("--work", default="/app/work")
    record.add_argument("--stage", type=int, required=True, choices=(3, 4, 5))
    record.add_argument("--request-id", default=None)
    record.set_defaults(func=command_record_call)

    stage = sub.add_parser("stage", help="Update live result skeleton after a deterministic stage")
    stage.add_argument("--work", default="/app/work")
    stage.add_argument("--stage", type=int, required=True, choices=range(0, 7))
    stage.add_argument("--name", required=True)
    stage.add_argument("--status", choices=sorted(STATUS_VALUES), default=None)
    stage.add_argument("--reason", default=None)
    stage.set_defaults(func=command_stage)

    status = sub.add_parser("status", help="Set waiting/error status without completing a stage")
    status.add_argument("--work", default="/app/work")
    status.add_argument("--status", choices=sorted(STATUS_VALUES), required=True)
    status.add_argument("--reason", required=True)
    status.set_defaults(func=command_status)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "prepare" and args.max_chars < 200:
            raise ValueError("--max-chars must be at least 200")
        return int(args.func(args))
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
