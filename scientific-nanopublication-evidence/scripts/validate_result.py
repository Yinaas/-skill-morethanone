#!/usr/bin/env python3
"""Independently validate result structure, dynamic contract, IDs, and evidence offsets.

Uses only the standard library for required checks. If jsonschema is installed,
also validates against result.schema.json (draft 2020-12). Any error exits nonzero.
This script performs no network or model calls and is safe to run separately.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

from pipeline_common import (
    CONFIDENCE_VALUES, EVIDENCE_TYPES, QUALIFIER_KEYS, STATUS_VALUES, SUFFICIENCY_VALUES,
    assertion_id, contract_field_specs, derive_run_id, normalize_text, read_json,
)


def is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def require_keys(value: Any, keys: set[str], label: str, errors: list[str]) -> bool:
    if not isinstance(value, dict):
        errors.append(f"{label}: expected object")
        return False
    for key in sorted(keys - set(value)):
        errors.append(f"{label}.{key}: required field missing")
    return True


def check_string(value: Any, label: str, errors: list[str], allow_null: bool = False,
                 nonempty: bool = False) -> None:
    if value is None and allow_null:
        return
    if not isinstance(value, str):
        errors.append(f"{label}: expected string" + (" or null" if allow_null else ""))
    elif nonempty and not value:
        errors.append(f"{label}: must not be empty")


def check_number(value: Any, label: str, errors: list[str], minimum: float | None = None,
                 maximum: float | None = None, allow_null: bool = False) -> None:
    if value is None and allow_null:
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        errors.append(f"{label}: expected finite number")
        return
    if minimum is not None and value < minimum:
        errors.append(f"{label}: must be >= {minimum}")
    if maximum is not None and value > maximum:
        errors.append(f"{label}: must be <= {maximum}")


def validate_entity(value: Any, label: str, errors: list[str], is_object: bool = False) -> None:
    keys = {"text", "normalized", "entity_type"} | ({"value", "unit"} if is_object else set())
    if not require_keys(value, keys, label, errors):
        return
    check_string(value.get("text"), f"{label}.text", errors)
    check_string(value.get("normalized"), f"{label}.normalized", errors)
    check_string(value.get("entity_type"), f"{label}.entity_type", errors, allow_null=True)
    if is_object:
        check_string(value.get("unit"), f"{label}.unit", errors, allow_null=True)


def validate_structure(result: Any) -> list[str]:
    errors: list[str] = []
    fixed = {"case_id", "nanopublications", "run_status", "sources", "uncertainty",
             "change_records", "metrics"}
    if not require_keys(result, fixed, "result", errors):
        return errors
    check_string(result.get("case_id"), "case_id", errors, nonempty=True)
    nanopubs = result.get("nanopublications")
    if not isinstance(nanopubs, list):
        errors.append("nanopublications: expected array")
        nanopubs = []
    seen_ids = set()
    evidence_all = []
    for index, np in enumerate(nanopubs):
        label = f"nanopublications[{index}]"
        required = {"id", "assertion", "evidence", "provenance", "confidence", "status", "status_reason"}
        if not require_keys(np, required, label, errors):
            continue
        aid = np.get("id")
        check_string(aid, f"{label}.id", errors, nonempty=True)
        if isinstance(aid, str) and not re.fullmatch(r"a-[0-9a-f]{8}", aid):
            errors.append(f"{label}.id: expected a- followed by 8 lowercase hex characters")
        if aid in seen_ids:
            errors.append(f"{label}.id: duplicate assertion ID {aid}")
        seen_ids.add(aid)
        assertion = np.get("assertion")
        assertion_keys = {"subject", "relation", "relation_raw", "object", "qualifiers", "negation",
                          "statement_text", "linked_from"}
        if require_keys(assertion, assertion_keys, f"{label}.assertion", errors):
            validate_entity(assertion.get("subject"), f"{label}.assertion.subject", errors)
            validate_entity(assertion.get("object"), f"{label}.assertion.object", errors, is_object=True)
            check_string(assertion.get("relation"), f"{label}.assertion.relation", errors, nonempty=True)
            check_string(assertion.get("relation_raw"), f"{label}.assertion.relation_raw", errors)
            check_string(assertion.get("statement_text"), f"{label}.assertion.statement_text", errors)
            if not isinstance(assertion.get("negation"), bool):
                errors.append(f"{label}.assertion.negation: expected boolean")
            qualifiers = assertion.get("qualifiers")
            if require_keys(qualifiers, set(QUALIFIER_KEYS), f"{label}.assertion.qualifiers", errors):
                for key in QUALIFIER_KEYS:
                    check_string(qualifiers.get(key), f"{label}.assertion.qualifiers.{key}", errors, allow_null=True)
            if not isinstance(assertion.get("linked_from"), list) or not all(
                    isinstance(v, str) for v in assertion.get("linked_from", [])):
                errors.append(f"{label}.assertion.linked_from: expected array of strings")
            if isinstance(aid, str) and isinstance(result.get("case_id"), str):
                try:
                    expected = assertion_id(result["case_id"], assertion)
                    if aid != expected:
                        errors.append(f"{label}.id: semantic-ID mismatch; expected {expected}")
                except Exception as exc:
                    errors.append(f"{label}.id: cannot recompute semantic ID: {exc}")
        evidence = np.get("evidence")
        if not isinstance(evidence, list):
            errors.append(f"{label}.evidence: expected array")
            evidence = []
        for ei, item in enumerate(evidence):
            elabel = f"{label}.evidence[{ei}]"
            if not require_keys(item, {"quote", "evidence_type", "locator", "verified", "sufficiency"}, elabel, errors):
                continue
            check_string(item.get("quote"), f"{elabel}.quote", errors, nonempty=bool(item.get("verified")))
            if item.get("evidence_type") not in EVIDENCE_TYPES:
                errors.append(f"{elabel}.evidence_type: invalid enum value {item.get('evidence_type')!r}")
            if item.get("sufficiency") not in SUFFICIENCY_VALUES:
                errors.append(f"{elabel}.sufficiency: invalid enum value {item.get('sufficiency')!r}")
            if not isinstance(item.get("verified"), bool):
                errors.append(f"{elabel}.verified: expected boolean")
            loc = item.get("locator")
            locator_keys = {"page", "section", "paragraph_id", "sentence_id", "char_start", "char_end",
                            "figure_id", "table_id"}
            if require_keys(loc, locator_keys, f"{elabel}.locator", errors):
                if loc.get("page") is not None and (not is_int(loc["page"]) or loc["page"] < 1):
                    errors.append(f"{elabel}.locator.page: expected positive integer or null")
                for key in ("char_start", "char_end"):
                    if loc.get(key) is not None and (not is_int(loc[key]) or loc[key] < 0):
                        errors.append(f"{elabel}.locator.{key}: expected nonnegative integer or null")
                for key in ("section", "paragraph_id", "sentence_id", "figure_id", "table_id"):
                    check_string(loc.get(key), f"{elabel}.locator.{key}", errors, allow_null=True)
            evidence_all.append(item)
        provenance = np.get("provenance")
        pkeys = {"paper_title", "authors", "year", "journal", "doi", "version", "extracted_at",
                 "skill_version", "pipeline_run_id"}
        if require_keys(provenance, pkeys, f"{label}.provenance", errors):
            for key in ("paper_title", "journal", "doi", "version", "extracted_at", "skill_version", "pipeline_run_id"):
                check_string(provenance.get(key), f"{label}.provenance.{key}", errors, allow_null=True)
            if provenance.get("authors") is not None and (
                    not isinstance(provenance["authors"], list) or
                    not all(isinstance(v, str) for v in provenance["authors"])):
                errors.append(f"{label}.provenance.authors: expected array of strings or null")
            if provenance.get("year") is not None and not is_int(provenance["year"]):
                errors.append(f"{label}.provenance.year: expected integer or null")
        confidence = np.get("confidence")
        if require_keys(confidence, {"level", "rationale"}, f"{label}.confidence", errors):
            if confidence.get("level") not in CONFIDENCE_VALUES:
                errors.append(f"{label}.confidence.level: invalid enum value")
            check_string(confidence.get("rationale"), f"{label}.confidence.rationale", errors)
        if np.get("status") not in STATUS_VALUES:
            errors.append(f"{label}.status: invalid enum value {np.get('status')!r}")
        check_string(np.get("status_reason"), f"{label}.status_reason", errors, allow_null=True)

    run_status = result.get("run_status")
    rkeys = {"status", "reason", "stages_completed", "started_at", "finished_at",
             "model_calls_used", "elapsed_seconds"}
    if require_keys(run_status, rkeys, "run_status", errors):
        if run_status.get("status") not in STATUS_VALUES:
            errors.append("run_status.status: invalid enum value")
        check_string(run_status.get("reason"), "run_status.reason", errors, allow_null=True)
        stages = run_status.get("stages_completed")
        if not isinstance(stages, list) or not all(is_int(v) and 0 <= v <= 6 for v in stages):
            errors.append("run_status.stages_completed: expected array of integers 0..6")
        elif len(set(stages)) != len(stages) or stages != sorted(stages):
            errors.append("run_status.stages_completed: must be unique and sorted")
        check_string(run_status.get("started_at"), "run_status.started_at", errors)
        check_string(run_status.get("finished_at"), "run_status.finished_at", errors, allow_null=True)
        if not is_int(run_status.get("model_calls_used")) or run_status["model_calls_used"] < 0:
            errors.append("run_status.model_calls_used: expected nonnegative integer")
        check_number(run_status.get("elapsed_seconds"), "run_status.elapsed_seconds", errors, minimum=0)
    for key in ("sources", "uncertainty", "change_records"):
        if not isinstance(result.get(key), list):
            errors.append(f"{key}: expected array")
    metrics = result.get("metrics")
    mkeys = {"assertion_count", "verified_quote_ratio", "direct_evidence_ratio", "qc_flags", "model_calls_used"}
    if require_keys(metrics, mkeys, "metrics", errors):
        if metrics.get("assertion_count") != len(nanopubs):
            errors.append("metrics.assertion_count: does not equal nanopublications length")
        if not is_int(metrics.get("model_calls_used")) or metrics["model_calls_used"] < 0:
            errors.append("metrics.model_calls_used: expected nonnegative integer")
        run_status_object = run_status if isinstance(run_status, dict) else {}
        if metrics.get("model_calls_used") != run_status_object.get("model_calls_used"):
            errors.append("metrics.model_calls_used: differs from run_status.model_calls_used")
        if not isinstance(metrics.get("qc_flags"), list) or not all(isinstance(v, str) for v in metrics["qc_flags"]):
            errors.append("metrics.qc_flags: expected array of strings")
        verified_ratio = (sum(e.get("verified") is True for e in evidence_all) / len(evidence_all)) if evidence_all else 0.0
        direct_ratio = (sum(e.get("evidence_type") == "direct" for e in evidence_all) / len(evidence_all)) if evidence_all else 0.0
        check_number(metrics.get("verified_quote_ratio"), "metrics.verified_quote_ratio", errors, 0, 1)
        check_number(metrics.get("direct_evidence_ratio"), "metrics.direct_evidence_ratio", errors, 0, 1)
        if isinstance(metrics.get("verified_quote_ratio"), (int, float)) and abs(metrics["verified_quote_ratio"] - verified_ratio) > 1e-5:
            errors.append(f"metrics.verified_quote_ratio: expected {verified_ratio:.6f}")
        if isinstance(metrics.get("direct_evidence_ratio"), (int, float)) and abs(metrics["direct_evidence_ratio"] - direct_ratio) > 1e-5:
            errors.append(f"metrics.direct_evidence_ratio: expected {direct_ratio:.6f}")
    return errors


def validate_external_references(result: dict[str, Any], work: Path | None,
                                 explicit_corpus: str | None, explicit_paragraphs: str | None) -> list[str]:
    errors: list[str] = []
    corpus_path = Path(explicit_corpus) if explicit_corpus else (work / "verification_corpus.txt" if work else None)
    paragraphs_path = Path(explicit_paragraphs) if explicit_paragraphs else (work / "paragraphs.jsonl" if work else None)
    if not corpus_path or not corpus_path.is_file() or not paragraphs_path or not paragraphs_path.is_file():
        return errors
    corpus = normalize_text(corpus_path.read_text(encoding="utf-8"))
    paragraphs = []
    with paragraphs_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                row = json.loads(line)
                paragraphs.append(row)
    # The verifier collapses paragraph separators along with all other whitespace.
    # Recompute source-row offsets against that same normalized corpus before
    # comparing evidence spans; original PDF-paragraph offsets use blank lines.
    from verify_evidence import normalized_paragraphs
    paragraphs = normalized_paragraphs(corpus, paragraphs)
    for ni, np in enumerate(result.get("nanopublications", [])):
        for ei, evidence in enumerate(np.get("evidence", [])):
            if not evidence.get("verified"):
                continue
            label = f"nanopublications[{ni}].evidence[{ei}]"
            quote = normalize_text(evidence.get("quote"))
            loc = evidence.get("locator") or {}
            start, end = loc.get("char_start"), loc.get("char_end")
            if not is_int(start) or not is_int(end) or start < 0 or end < start or end > len(corpus):
                errors.append(f"{label}: invalid or out-of-range evidence offsets")
                continue
            if corpus[start:end] != quote:
                errors.append(f"{label}: normalized quote does not equal corpus[char_start:char_end]")
            candidates = [p for p in paragraphs if p.get("paragraph_id") == loc.get("paragraph_id")]
            if len(candidates) != 1:
                errors.append(f"{label}: paragraph_id does not uniquely identify a source paragraph")
                continue
            para = candidates[0]
            ptext = normalize_text(para.get("text"))
            if loc.get("page") != para.get("page"):
                errors.append(f"{label}: page differs from paragraph source page")
            if loc.get("section") != para.get("section"):
                errors.append(f"{label}: section differs from paragraph source section")
            if quote not in ptext:
                errors.append(f"{label}: quote is not contained in the identified paragraph")
            if not (is_int(para.get("char_start")) and para["char_start"] <= start and end <= para.get("char_end", -1)):
                errors.append(f"{label}: offsets fall outside the identified paragraph")
            sentence_id = loc.get("sentence_id")
            if sentence_id:
                sentences = [s for s in para.get("sentences", []) if s.get("sentence_id") == sentence_id]
                if not sentences:
                    errors.append(f"{label}: sentence_id not found in source paragraph")
    return errors


def validate_dynamic_value(value: Any, spec: Any, label: str, errors: list[str]) -> None:
    """Validate the common JSON-Schema subset without requiring jsonschema."""
    if isinstance(spec, str) and spec in {"string", "object", "array", "number", "integer", "boolean", "null"}:
        spec = {"type": spec}
    if not isinstance(spec, dict):
        return
    if "const" in spec and value != spec["const"]:
        errors.append(f"{label}: does not equal contract const")
    if "enum" in spec and isinstance(spec["enum"], list) and value not in spec["enum"]:
        errors.append(f"{label}: value is outside contract enum")
    typ = spec.get("type")
    types = typ if isinstance(typ, list) else ([typ] if isinstance(typ, str) else [])
    if types:
        matches = False
        for name in types:
            matches = matches or (
                (name == "null" and value is None) or
                (name == "object" and isinstance(value, dict)) or
                (name == "array" and isinstance(value, list)) or
                (name == "string" and isinstance(value, str)) or
                (name == "boolean" and isinstance(value, bool)) or
                (name == "integer" and is_int(value)) or
                (name == "number" and not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value))
            )
        if not matches:
            errors.append(f"{label}: expected contract type {types}")
            return
    if isinstance(value, str):
        if is_int(spec.get("minLength")) and len(value) < spec["minLength"]:
            errors.append(f"{label}: shorter than contract minLength")
        if is_int(spec.get("maxLength")) and len(value) > spec["maxLength"]:
            errors.append(f"{label}: longer than contract maxLength")
        if isinstance(spec.get("pattern"), str):
            try:
                if not re.search(spec["pattern"], value):
                    errors.append(f"{label}: does not match contract pattern")
            except re.error as exc:
                errors.append(f"{label}: invalid contract pattern: {exc}")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(spec.get("minimum"), (int, float)) and value < spec["minimum"]:
            errors.append(f"{label}: below contract minimum")
        if isinstance(spec.get("maximum"), (int, float)) and value > spec["maximum"]:
            errors.append(f"{label}: above contract maximum")
    if isinstance(value, list):
        if is_int(spec.get("minItems")) and len(value) < spec["minItems"]:
            errors.append(f"{label}: fewer items than contract minItems")
        if is_int(spec.get("maxItems")) and len(value) > spec["maxItems"]:
            errors.append(f"{label}: more items than contract maxItems")
        if spec.get("uniqueItems") is True:
            encoded = [json.dumps(v, sort_keys=True, ensure_ascii=False) for v in value]
            if len(encoded) != len(set(encoded)):
                errors.append(f"{label}: contract requires uniqueItems")
        if "items" in spec:
            for index, item in enumerate(value):
                validate_dynamic_value(item, spec["items"], f"{label}[{index}]", errors)
    if isinstance(value, dict):
        if isinstance(spec.get("required"), list):
            for key in spec["required"]:
                if isinstance(key, str) and key not in value:
                    errors.append(f"{label}.{key}: required by dynamic contract")
        if isinstance(spec.get("properties"), dict):
            for key, child_spec in spec["properties"].items():
                if key in value:
                    validate_dynamic_value(value[key], child_spec, f"{label}.{key}", errors)


def schema_validate(result: dict[str, Any], schema_path: Path) -> list[str]:
    errors: list[str] = []
    try:
        import jsonschema  # type: ignore
    except ImportError:
        return errors
    try:
        schema = read_json(schema_path)
        jsonschema.Draft202012Validator.check_schema(schema)
        validator = jsonschema.Draft202012Validator(schema)
        for error in sorted(validator.iter_errors(result), key=lambda e: list(e.absolute_path)):
            path = ".".join(str(v) for v in error.absolute_path) or "result"
            errors.append(f"schema:{path}: {error.message}")
    except Exception as exc:
        errors.append(f"schema: unable to validate {schema_path}: {type(exc).__name__}: {exc}")
    return errors


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--result", default="/app/output/result.json")
    parser.add_argument("--schema", default=str(Path(__file__).resolve().parent.parent / "resources" / "result.schema.json"))
    parser.add_argument("--case", default=None, help="Optional case.json for case_id cross-check")
    parser.add_argument("--contract", default=None, help="Optional output_contract.json snapshot")
    parser.add_argument("--work", default="/app/work", help="Work directory for corpus/run/call checks (default: /app/work)")
    parser.add_argument("--corpus", default=None, help="Optional verification_corpus.txt")
    parser.add_argument("--paragraphs", default=None, help="Optional paragraphs.jsonl")
    parser.add_argument("--require-success", action="store_true", help="Also require run_status.status=success")
    parser.add_argument("--quiet", action="store_true", help="Print errors only")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    errors: list[str] = []
    try:
        result = read_json(args.result)
        errors.extend(validate_structure(result))
        if isinstance(result, dict):
            schema_path = Path(args.schema)
            if schema_path.is_file():
                errors.extend(schema_validate(result, schema_path))
            else:
                errors.append(f"schema not found: {schema_path}")
            if args.case:
                case = read_json(args.case)
                if result.get("case_id") != case.get("case_id"):
                    errors.append("case_id: differs from case.json")
            work = Path(args.work) if args.work else None
            contract_path = Path(args.contract) if args.contract else (work / "output_contract.json" if work else None)
            if contract_path and contract_path.is_file():
                contract_doc = read_json(contract_path)
                specs = contract_field_specs(contract_doc.get("contract"))
                for field in sorted(specs):
                    if field not in result:
                        errors.append(f"output_contract: required dynamic field missing: {field}")
                    else:
                        validate_dynamic_value(result[field], specs[field], f"output_contract.{field}", errors)
            errors.extend(validate_external_references(result, work, args.corpus, args.paragraphs))
            run_status_object = result.get("run_status") if isinstance(result.get("run_status"), dict) else {}
            metrics_object = result.get("metrics") if isinstance(result.get("metrics"), dict) else {}
            if work and (work / "run_context.json").is_file():
                context = read_json(work / "run_context.json")
                expected_run = derive_run_id(context["case_id"], context["skill_version"], context["input_sha256"])
                if run_status_object.get("pipeline_run_id") != expected_run:
                    errors.append(f"run_status.pipeline_run_id: expected deterministic {expected_run}")
                calls_path = work / "model_calls.jsonl"
                if calls_path.is_file():
                    count = sum(1 for line in calls_path.read_text(encoding="utf-8").splitlines() if line.strip())
                    if metrics_object.get("model_calls_used") != count:
                        errors.append(f"metrics.model_calls_used: expected {count} recorded calls")
            if args.require_success and run_status_object.get("status") != "success":
                errors.append("run_status.status: --require-success was requested")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        errors.append(f"unable to validate: {type(exc).__name__}: {exc}")
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        if not args.quiet:
            print(f"Validation failed with {len(errors)} error(s).", file=sys.stderr)
        return 1
    if not args.quiet:
        print("OK: structure, contract, metrics, IDs, and available evidence references are valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
