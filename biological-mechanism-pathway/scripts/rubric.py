#!/usr/bin/env python3
"""Evaluate actual case rubrics against reports and explicit scientific review.

A rubric item can pass only through a supported machine check or an explicit,
evidence-citing review.  Missing reviews remain pending; failed checks fail.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
from typing import Any, Iterator

VERSION = "3.0.0"
RUBRIC_KEYS = ("own16rubric", "rubric16", "rubric", "evaluation_rubric", "rubric_candidates")
PASS_WORDS = {"pass", "passed", "success"}
FAIL_WORDS = {"fail", "failed", "error"}
PENDING_WORDS = {"pending", "unknown", "not_reviewed", "not-established"}


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        text = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def walk(value: Any, pointer: str = "") -> Iterator[tuple[str, Any]]:
    yield pointer, value
    if isinstance(value, dict):
        for key, child in value.items():
            escaped = str(key).replace("~", "~0").replace("/", "~1")
            yield from walk(child, pointer + "/" + escaped)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from walk(child, pointer + "/" + str(index))


def items_from(value: Any) -> list[Any] | None:
    if isinstance(value, list) and value:
        return copy.deepcopy(value)
    if not isinstance(value, dict):
        return None
    for key in ("items", "criteria", "rubric_items", "checks"):
        candidate = value.get(key)
        if isinstance(candidate, list) and candidate:
            return copy.deepcopy(candidate)
        if isinstance(candidate, dict) and candidate:
            found = items_from(candidate)
            if found:
                return found
    for key in RUBRIC_KEYS:
        if key in value:
            found = items_from(value[key])
            if found:
                return found
    # A mapping of criterion IDs to criterion text/objects is also an actual rubric.
    if value and all(isinstance(key, (str, int)) for key in value) and len(value) >= 2:
        reserved = {"schema_version", "kind", "note", "metadata", "version", "title", "status", "prompt_injection_note"}
        pairs = [(key, child) for key, child in value.items() if key not in reserved]
        if len(pairs) >= 2 and all(isinstance(child, (str, dict)) for _, child in pairs):
            return [{"id": str(key), "item": copy.deepcopy(child)} if not isinstance(child, dict) else {"id": str(key), **copy.deepcopy(child)} for key, child in pairs]
    return None


def actual_candidates(case: dict[str, Any], workorder: Any, workorder_path: Path) -> list[tuple[str, list[Any]]]:
    candidates: list[tuple[str, list[Any]]] = []
    # Explicit own16rubric/rubric attachments are considered before any generic template.
    for source_name, root in (("case.json", case), ("workorder-register.json", workorder)):
        for key in RUBRIC_KEYS:
            for pointer, value in walk(root):
                if pointer.rsplit("/", 1)[-1].lower() == key:
                    found = items_from(value)
                    if found:
                        candidates.append((f"{source_name}#{pointer}", found))
    sibling = workorder_path.parent / "rubric.json"
    if sibling.is_file():
        try:
            loaded = load_json(sibling)
            for key in RUBRIC_KEYS:
                for pointer, value in walk(loaded):
                    if pointer.rsplit("/", 1)[-1].lower() == key:
                        found = items_from(value)
                        if found:
                            candidates.append((f"rubric.json#{pointer}", found))
            copied = loaded.get("candidates") if isinstance(loaded, dict) else None
            if isinstance(copied, list):
                for index, candidate in enumerate(copied):
                    if isinstance(candidate, dict) and "value" in candidate:
                        found = items_from(candidate["value"])
                        if found:
                            locator = candidate.get("locator", {})
                            candidates.append((f"rubric.json#/candidates/{index} ({locator})", found))
        except Exception:
            # The main workorder/case candidates remain usable; malformed metadata is not evidence.
            pass
    # Deduplicate discoveries copied from case into work/rubric.json.
    unique: list[tuple[str, list[Any]]] = []
    seen: set[str] = set()
    for source, items in candidates:
        key = json.dumps(items, ensure_ascii=False, sort_keys=True)
        if key not in seen:
            seen.add(key)
            unique.append((source, items))
    return unique


def item_id(item: Any, index: int) -> str:
    if isinstance(item, dict):
        for key in ("id", "item_id", "criterion_id", "key", "number", "name"):
            if key in item and isinstance(item[key], (str, int)) and str(item[key]).strip():
                return str(item[key])
        for key in ("item", "criterion", "description", "title"):
            if isinstance(item.get(key), str) and item[key].strip():
                return item[key]
    if isinstance(item, (str, int)):
        return str(item)
    return str(index + 1)


def review_entries(review: Any) -> list[dict[str, Any]]:
    if isinstance(review, list):
        return [entry for entry in review if isinstance(entry, dict)]
    if isinstance(review, dict):
        for key in ("items", "reviews", "results", "criteria"):
            if isinstance(review.get(key), list):
                return [entry for entry in review[key] if isinstance(entry, dict)]
        # Mapping form: {"R01": {"verdict": "pass", ...}, ...}
        entries = []
        for key, value in review.items():
            if isinstance(value, dict) and any(name in value for name in ("verdict", "status", "judgement")):
                entries.append({"item": key, **value})
        if entries:
            return entries
        if any(key in review for key in ("item", "item_id", "id", "criterion_id")):
            return [review]
    return []


def entry_identifiers(entry: dict[str, Any]) -> set[str]:
    result: set[str] = set()
    for key in ("item", "item_id", "id", "criterion_id", "key", "number", "name"):
        value = entry.get(key)
        if isinstance(value, dict):
            nested = item_id(value, 0)
            result.add(nested)
        elif isinstance(value, (str, int)):
            result.add(str(value))
    return {value for value in result if value}


def resolve_evidence_file(reference: Any, bases: list[Path]) -> tuple[Path | None, str | None, Any]:
    """Return an existing evidence file, display path, and optional structured locator."""
    locator = None
    raw = None
    if isinstance(reference, str):
        raw = reference.split("#", 1)[0]
        if "#" in reference:
            locator = "#" + reference.split("#", 1)[1]
    elif isinstance(reference, dict):
        locator = reference.get("locator", reference.get("json_pointer", reference.get("fragment")))
        for key in ("path", "file", "evidence_file", "report", "input_file"):
            if isinstance(reference.get(key), str):
                raw = reference[key]
                break
        if raw is None and isinstance(locator, dict) and isinstance(locator.get("file"), str):
            raw = locator["file"]
    if not raw:
        return None, None, locator
    candidate = Path(raw).expanduser()
    attempts = [candidate] if candidate.is_absolute() else [base / candidate for base in bases]
    for attempt in attempts:
        try:
            resolved = attempt.resolve()
        except OSError:
            continue
        if resolved.is_file():
            return resolved, raw, locator
    return None, raw, locator


def normalized_verdict(entry: dict[str, Any]) -> str:
    value = entry.get("verdict", entry.get("status", entry.get("judgement", "pending")))
    if isinstance(value, dict):
        value = value.get("verdict", value.get("status", "pending"))
    normalized = str(value).strip().lower()
    if normalized in PASS_WORDS:
        return "pass"
    if normalized in FAIL_WORDS:
        return "fail"
    if normalized in PENDING_WORDS:
        return "pending"
    return "pending"


def report_state(path: Path | None, kind: str) -> dict[str, Any]:
    label = {"validation": "validation", "export": "export", "readback": "readback", "byte_proof": "byte_proof"}[kind]
    if path is None:
        return {"status": "pending", "observed": None, "evidence": [], "reason": f"No {label} report was supplied."}
    if not path.is_file():
        return {"status": "fail", "observed": "missing", "evidence": [], "reason": f"Declared {label} report does not exist: {path}"}
    evidence = [{"path": str(path), "locator": "$", "sha256": sha256(path)}]
    try:
        report = load_json(path)
    except Exception as exc:
        return {"status": "fail", "observed": "unreadable", "evidence": evidence, "reason": f"Cannot parse {label} report: {exc}"}
    if not isinstance(report, dict):
        return {"status": "fail", "observed": type(report).__name__, "evidence": evidence, "reason": f"{label} report root must be an object."}
    if kind == "validation":
        passed = report.get("status") == "passed" and isinstance(report.get("errors"), list) and not report["errors"]
    elif kind == "export":
        exports = report.get("exports")
        passed = report.get("status") == "success" and isinstance(exports, list) and bool(exports) and not report.get("errors")
        if passed:
            for entry in exports:
                if not isinstance(entry, dict) or entry.get("status") != "success":
                    passed = False
                    break
                outputs = entry.get("outputs")
                if not isinstance(outputs, dict) or not outputs:
                    passed = False
                    break
                for output in outputs.values():
                    output_path = Path(output.get("path", "")) if isinstance(output, dict) else Path("")
                    if not output_path.is_file():
                        passed = False
    else:
        status = str(report.get("status", "")).lower()
        if kind == "readback":
            passed = status in {"pass", "passed", "success"} or report.get("passed") is True
        else:
            passed = not report.get("errors") and (status in {"pass", "passed", "success"} or report.get("passed") is True or report.get("preserved") is True or report.get("all_preserved") is True)
            if kind == "byte_proof" and "unchanged_outside_spans" in report:
                passed = passed and report.get("unchanged_outside_spans") is True
    return {
        "status": "pass" if passed else "fail",
        "observed": {"status": report.get("status"), "summary": report.get("summary"), "errors": report.get("errors", [])},
        "evidence": evidence,
        "reason": None if passed else f"{label} report does not establish a passing check.",
    }


def workorder_state(workorder: Any, path: Path) -> dict[str, Any]:
    if not path.is_file() or not isinstance(workorder, dict):
        return {"status": "pending", "observed": None, "evidence": [], "reason": "Workorder registration is absent or unreadable."}
    return {
        "status": "pass",
        "observed": {"status": workorder.get("status"), "requirement_categories": sorted((workorder.get("requirements") or {}).keys()) if isinstance(workorder.get("requirements"), dict) else []},
        "evidence": [{"path": str(path), "locator": "/requirements", "sha256": sha256(path)}],
        "reason": None,
        "limitation": "Registration alone does not establish semantic completion; reviewed requirement coverage is still required.",
    }


def ledger_summary(workorder_path: Path) -> dict[str, Any] | None:
    path = workorder_path.parent / "request-ledger.json"
    if not path.is_file():
        return None
    try:
        ledger = load_json(path)
        if not isinstance(ledger, dict):
            raise ValueError("request ledger root is not an object")
        script = ledger.get("script") if isinstance(ledger.get("script"), dict) else {}
        agent = ledger.get("agent", ledger.get("agents", []))
        return {
            "path": str(path),
            "sha256": sha256(path),
            "script_model_requests": script.get("model_requests", ledger.get("model_requests")),
            "agent_entries": len(agent) if isinstance(agent, list) else None,
            "agent_model_requests": sum(int(item.get("model_requests", 0)) for item in agent if isinstance(item, dict) and isinstance(item.get("model_requests", 0), int)) if isinstance(agent, list) else None,
        }
    except Exception as exc:
        return {"path": str(path), "error": f"Cannot read request ledger: {exc}"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate actual case-attached rubric items, with generic 16-item fallback only when no actual rubric exists.")
    parser.add_argument("--case", required=True)
    parser.add_argument("--workorder", required=True)
    parser.add_argument("--validation", required=True)
    parser.add_argument("--export-record", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--readback")
    parser.add_argument("--byte-proof")
    parser.add_argument("--review")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output_path = Path(args.output).expanduser().resolve()
    case_path = Path(args.case).expanduser().resolve()
    workorder_path = Path(args.workorder).expanduser().resolve()
    try:
        case = load_json(case_path)
        if not isinstance(case, dict):
            raise ValueError("case root must be an object")
        workorder = load_json(workorder_path) if workorder_path.is_file() else {}
        candidates = actual_candidates(case, workorder, workorder_path)
        if candidates:
            rubric_source = "; ".join(source for source, _items in candidates)
            items = [item for _source, candidate_items in candidates for item in candidate_items]
            actual = True
        else:
            template = Path(__file__).resolve().parent.parent / "templates" / "rubric16.json"
            loaded_template = load_json(template)
            items = items_from(loaded_template) or []
            rubric_source = "templates/rubric16.json"
            actual = False
        if not items:
            raise ValueError("No rubric items could be loaded")

        validation_path = Path(args.validation).expanduser().resolve() if args.validation else None
        export_path = Path(args.export_record).expanduser().resolve() if args.export_record else None
        readback_path = Path(args.readback).expanduser().resolve() if args.readback else None
        byte_path = Path(args.byte_proof).expanduser().resolve() if args.byte_proof else None
        machine = {
            "validation": report_state(validation_path, "validation"),
            "export": report_state(export_path, "export"),
            "readback": report_state(readback_path, "readback"),
            "byte_proof": report_state(byte_path, "byte_proof"),
            "workorder": workorder_state(workorder, workorder_path),
        }
        review_path = Path(args.review).expanduser().resolve() if args.review else None
        review = None
        review_errors: list[str] = []
        entries: list[dict[str, Any]] = []
        if review_path is not None:
            if not review_path.is_file():
                review_errors.append(f"Declared rubric review does not exist: {review_path}")
            else:
                try:
                    review = load_json(review_path)
                    entries = review_entries(review)
                    if not entries:
                        review_errors.append("Rubric review contains no addressable item judgements.")
                except Exception as exc:
                    review_errors.append(f"Cannot read rubric review: {type(exc).__name__}: {exc}")
        elif actual:
            review_errors.append("Actual case rubric requires an item-complete scientific review; absent reviews remain pending.")
        else:
            review_errors.append("No rubric review supplied; review-required generic items remain pending.")

        assigned: dict[int, dict[str, Any]] = {}
        used_entries: set[int] = set()
        for index, item in enumerate(items):
            iid = item_id(item, index)
            aliases = {iid, str(index + 1)}
            if isinstance(item, dict):
                aliases |= entry_identifiers(item)
            matches = [(position, entry) for position, entry in enumerate(entries) if aliases & entry_identifiers(entry)]
            if len(matches) > 1:
                review_errors.append(f"Rubric item {iid!r} has multiple review entries.")
            if matches:
                assigned[index] = matches[0][1]
                used_entries.add(matches[0][0])
        for position, entry in enumerate(entries):
            if position not in used_entries:
                review_errors.append(f"Review entry does not match a rubric item: {sorted(entry_identifiers(entry))}")

        output_dir = output_path.parent
        bases = [output_dir, review_path.parent if review_path else output_dir, case_path.parent, workorder_path.parent, Path.cwd()]
        results: list[dict[str, Any]] = []
        for index, original in enumerate(items):
            iid = item_id(original, index)
            metadata = original if isinstance(original, dict) else {}
            machine_name = metadata.get("machine_check", metadata.get("machine"))
            machine_result = machine.get(str(machine_name)) if machine_name else None
            review_required = metadata.get("review_required", metadata.get("scientific", not bool(metadata.get("machine_only"))))
            # Actual scientific criteria are never inferred from an export/validation pass.
            if actual and not metadata.get("machine_only"):
                review_required = True
            entry = assigned.get(index)
            incomplete_review = review_path is not None and entry is None
            evidence: list[Any] = []
            observed: Any = {"machine": None, "review": None}
            pending_reason: str | None = None
            review_verdict = "pending"
            if machine_result:
                evidence.extend(machine_result["evidence"])
                observed["machine"] = machine_result["observed"]
            if entry is not None:
                review_verdict = normalized_verdict(entry)
                references = entry.get("evidence", entry.get("evidence_refs", entry.get("sources")))
                if isinstance(references, (str, dict)):
                    references = [references]
                valid_references = []
                if not isinstance(references, list) or not references:
                    review_errors.append(f"Review for {iid!r} cites no evidence file/locator.")
                else:
                    for reference in references:
                        resolved, display, locator = resolve_evidence_file(reference, bases)
                        if resolved is None:
                            review_errors.append(f"Review for {iid!r} cites missing evidence: {display!r}")
                        else:
                            record = {"path": display, "resolved_path": str(resolved), "locator": locator, "sha256": sha256(resolved)}
                            evidence.append(record)
                            valid_references.append(record)
                observed["review"] = {
                    "verdict": review_verdict,
                    "judgement": entry.get("judgement", entry.get("rationale", entry.get("observed"))),
                    "evidence_count": len(valid_references),
                }
                if review_verdict == "pass" and not valid_references:
                    review_verdict = "fail"
                    pending_reason = "A passing review requires at least one real evidence file/locator."
                if review_verdict == "pass" and review_required:
                    non_export = [record for record in valid_references if Path(record["resolved_path"]).name != "export-record.json"]
                    if not non_export:
                        review_verdict = "fail"
                        pending_reason = "Scientific judgement cannot pass solely because export passed; cite case/source/validation evidence."
            else:
                observed["review"] = None
                if review_required:
                    pending_reason = "No matching evidence-citing scientific review for this item."
                if incomplete_review:
                    review_errors.append(f"Supplied review does not cover rubric item {iid!r}.")
                    pending_reason = "The supplied review must cover every rubric item."

            if machine_result and machine_result["status"] == "fail":
                verdict = "fail"
                pending_reason = machine_result["reason"]
            elif review_verdict == "fail":
                verdict = "fail"
            elif incomplete_review:
                verdict = "pending"
            elif review_required:
                if entry is None or review_verdict == "pending":
                    verdict = "pending"
                elif machine_result and machine_result["status"] == "pending":
                    verdict = "pending"
                    pending_reason = machine_result["reason"]
                else:
                    verdict = "pass"
                    pending_reason = None
            elif machine_result:
                verdict = "pass" if machine_result["status"] == "pass" else "pending"
                pending_reason = machine_result["reason"] if verdict != "pass" else None
            elif entry is not None and review_verdict == "pass":
                verdict = "pass"
            else:
                verdict = "pending"
                pending_reason = pending_reason or "No machine check or passing review is available."
            results.append({
                "item": copy.deepcopy(original),
                "item_id": iid,
                "item_index": index + 1,
                "verdict": verdict,
                "evidence": evidence,
                "observed": observed,
                "pending": pending_reason,
            })
        counts = {state: sum(item["verdict"] == state for item in results) for state in ("pass", "fail", "pending")}
        if counts["fail"] or review_errors and any("missing evidence" in error or "cites no evidence" in error or "multiple" in error or "does not match" in error for error in review_errors):
            status = "failed"
        elif counts["pending"] or review_errors:
            status = "pending"
        else:
            status = "passed"
        verification = {
            "schema_version": "1",
            "generator_version": VERSION,
            "case_id": case.get("case_id", case.get("id", "unknown")),
            "status": status,
            "rubric_source": rubric_source,
            "actual_case_rubric": actual,
            "items": results,
            "summary": {"total": len(results), **counts, "review_supplied": review is not None, "review_valid": not review_errors},
            "machine_checks": machine,
            "review": {"path": str(review_path) if review_path else None, "errors": review_errors, "coverage": len(assigned), "required": len(items)},
            "request_ledger": ledger_summary(workorder_path),
            "limitation": "Machine validation/export checks do not prove scientific correctness; scientific pass verdicts come only from explicit evidence-citing review.",
        }
        atomic_json(output_path, verification)
        print(f"Rubric verification: status={status}; pass={counts['pass']} fail={counts['fail']} pending={counts['pending']}; output={output_path}")
        return 1 if status == "failed" else (2 if status == "pending" else 0)
    except Exception as exc:
        failure = {
            "schema_version": "1", "generator_version": VERSION, "status": "failed", "items": [],
            "summary": {"total": 0, "pass": 0, "fail": 0, "pending": 0},
            "errors": [f"{type(exc).__name__}: {exc}"],
            "limitation": "Rubric evaluation did not complete; no item is passed.",
        }
        try:
            atomic_json(output_path, failure)
        except Exception as secondary:
            print(f"ERROR: could not write verification failure: {secondary}", file=sys.stderr)
        print(f"ERROR: rubric evaluation failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
