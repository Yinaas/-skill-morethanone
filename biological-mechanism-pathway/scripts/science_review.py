#!/usr/bin/env python3
"""Validate an independent scientific-review artifact without judging truth.

The checks bind a review to the exact input bytes, require complete subject
coverage, and resolve declared evidence against the spec's evidence ledger.
They do not establish that the underlying scientific claims are true.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from typing import Any

VERSION = "3.0.0"
SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema" / "science_review.schema.json"
VERDICTS = {"verified", "partially_verified", "uncertain", "unsupported", "contradicted"}
SHA256_HEX = re.compile(r"^[0-9a-fA-F]{64}$")
LIMITATION = (
    "This validator verifies subject coverage, evidence-reference provenance, "
    "exact-byte hash binding, and internal verdict consistency only. It does "
    "not establish scientific truth, source quality, or correctness of the review."
)


def load_json(path: Path) -> Any:
    """Load strict UTF-8 JSON, rejecting non-standard NaN/Infinity constants."""
    def reject_constant(value: str) -> None:
        raise ValueError(f"Non-standard JSON numeric constant: {value}")

    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle, parse_constant=reject_constant)


def atomic_json(path: Path, value: Any) -> None:
    """Atomically write deterministic JSON and verify its serialization."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    text = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
    json.loads(text)
    try:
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


def nonempty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def hash_equal(declared: Any, actual: str) -> bool:
    return isinstance(declared, str) and SHA256_HEX.fullmatch(declared) is not None and declared.lower() == actual


class Report:
    def __init__(self) -> None:
        self.checks: list[dict[str, Any]] = []
        self.errors: list[dict[str, Any]] = []

    def check(self, name: str, condition: bool, detail: str) -> bool:
        self.checks.append({"name": name, "status": "passed" if condition else "failed", "detail": detail})
        if not condition:
            self.errors.append({"check": name, "message": detail})
        return condition

    def note(self, name: str, status: str, detail: str) -> None:
        self.checks.append({"name": name, "status": status, "detail": detail})

    def error(self, name: str, detail: str) -> None:
        self.check(name, False, detail)


def _entries(container: dict[str, Any], key: str) -> list[Any]:
    value = container.get(key, [])
    if not isinstance(value, list):
        raise ValueError(f"spec.{key} must be a list")
    return value


def expected_subjects(spec: dict[str, Any], operations: list[Any] | None = None) -> list[dict[str, str]]:
    """Derive the exact review subjects; indexed IDs are zero-based."""
    if not isinstance(spec, dict):
        raise ValueError("Spec root must be a JSON object")
    expected: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(subject_id: str, subject_type: str) -> None:
        if subject_id in seen:
            raise ValueError(f"Duplicate expected subject ID derived from spec: {subject_id}")
        seen.add(subject_id)
        expected.append({"subject_id": subject_id, "subject_type": subject_type})

    if spec.get("branch") == "chart" or "chart" in spec:
        chart = spec.get("chart")
        if not isinstance(chart, dict):
            raise ValueError("Chart spec must contain a chart object")
        add("chart", "chart")
        for field, prefix, subject_type in (
            ("encodings", "encoding", "encoding"),
            ("significance", "significance", "significance"),
            ("filters", "filter", "filter"),
        ):
            values = chart.get(field, [])
            if not isinstance(values, list):
                raise ValueError(f"spec.chart.{field} must be a list")
            for index, item in enumerate(values):
                if not isinstance(item, dict):
                    raise ValueError(f"spec.chart.{field}[{index}] must be an object")
                add(f"{prefix}:{index}", subject_type)
        # Aggregation has a documented default, so it is reviewed even if omitted.
        add("aggregation", "aggregation")
    else:
        for field, prefix, subject_type in (
            ("entities", "entity", "entity"),
            ("edges", "edge", "relation"),
            ("data_mappings", "data_mapping", "data_mapping"),
        ):
            for index, item in enumerate(_entries(spec, field)):
                if not isinstance(item, dict) or not nonempty_string(item.get("id")):
                    raise ValueError(f"spec.{field}[{index}] requires a nonempty string id")
                identifier = item["id"]
                add(f"{prefix}:{identifier}", subject_type)
                if field == "entities":
                    add(f"location:{identifier}", "localization")

    if operations is not None:
        for index, operation in enumerate(operations):
            if not isinstance(operation, dict):
                raise ValueError(f"operations[{index}] must be an object")
            add(f"operation:{index}", "edit_operation")
    return expected


def ledger_index(spec: dict[str, Any], report: Report) -> dict[str, dict[str, Any]]:
    """Validate and index the actual evidence ledger embedded in the spec."""
    raw_ledger = spec.get("evidence_ledger", [])
    if not isinstance(raw_ledger, list):
        report.error("spec.evidence_ledger", "spec.evidence_ledger must be a list")
        return {}
    raw_sources = spec.get("sources", [])
    sources = {
        item.get("source_id")
        for item in raw_sources
        if isinstance(item, dict) and nonempty_string(item.get("source_id"))
    } if isinstance(raw_sources, list) else set()
    ledger: dict[str, dict[str, Any]] = {}
    for index, entry in enumerate(raw_ledger):
        owner = f"spec.evidence_ledger[{index}]"
        if not isinstance(entry, dict):
            report.error(owner, f"{owner} must be an object")
            continue
        key = entry.get("key")
        valid_key = nonempty_string(key) and key not in ledger
        report.check(f"{owner}.key", valid_key, f"Ledger key must be nonempty and unique: {key!r}")
        if valid_key:
            ledger[key] = entry
        report.check(f"{owner}.source", nonempty_string(entry.get("source")) and entry.get("source") in sources,
                     f"Ledger entry {key!r} source must resolve to spec.sources")
        locator = entry.get("locator")
        report.check(f"{owner}.locator", isinstance(locator, dict) and bool(locator),
                     f"Ledger entry {key!r} requires a nonempty locator object")
        report.check(f"{owner}.statement", nonempty_string(entry.get("statement")),
                     f"Ledger entry {key!r} requires a nonempty statement")
        report.check(f"{owner}.version", nonempty_string(entry.get("version")),
                     f"Ledger entry {key!r} requires a nonempty version")
        digest = entry.get("sha256")
        report.check(f"{owner}.sha256", isinstance(digest, str) and SHA256_HEX.fullmatch(digest) is not None,
                     f"Ledger entry {key!r} sha256 must contain exactly 64 hexadecimal characters")
    return ledger


def resolve_refs(owner: str, refs: Any, ledger: dict[str, dict[str, Any]], report: Report) -> None:
    if not isinstance(refs, list):
        return
    for index, ref in enumerate(refs):
        if nonempty_string(ref):
            report.check(f"{owner}.evidence_refs[{index}].resolves", ref in ledger,
                         f"{owner} evidence reference does not resolve to spec.evidence_ledger: {ref!r}")


def check_spec_provenance(spec: dict[str, Any], ledger: dict[str, dict[str, Any]], report: Report) -> None:
    """Require source-bound provenance on mechanism objects and chart operations."""
    if spec.get("branch") == "chart" or "chart" in spec:
        chart = spec.get("chart")
        if not isinstance(chart, dict):
            return
        for field in ("encodings", "significance", "filters"):
            values = chart.get(field, [])
            if not isinstance(values, list):
                continue
            for index, item in enumerate(values):
                if not isinstance(item, dict):
                    continue
                owner = f"spec.chart.{field}[{index}]"
                refs = item.get("evidence_refs")
                valid = isinstance(refs, list) and bool(refs) and all(nonempty_string(ref) for ref in refs)
                report.check(f"{owner}.evidence_refs", valid, f"{owner} requires a nonempty evidence_refs string list")
                resolve_refs(owner, refs, ledger, report)
        aggregation = chart.get("aggregation")
        if isinstance(aggregation, dict):
            refs = aggregation.get("evidence_refs", [])
            required = aggregation.get("method") == "sum"
            valid = isinstance(refs, list) and all(nonempty_string(ref) for ref in refs) and (bool(refs) or not required)
            report.check("spec.chart.aggregation.evidence_refs", valid,
                         "Aggregation evidence_refs must be strings and must be nonempty when method=sum")
            resolve_refs("spec.chart.aggregation", refs, ledger, report)
        return

    for field in ("entities", "edges", "data_mappings"):
        values = spec.get(field, [])
        if not isinstance(values, list):
            continue
        for index, item in enumerate(values):
            if not isinstance(item, dict):
                continue
            identifier = item.get("id", index)
            owner = f"spec.{field}[{identifier}]"
            refs = item.get("evidence_refs")
            valid = isinstance(refs, list) and bool(refs) and all(nonempty_string(ref) for ref in refs)
            report.check(f"{owner}.evidence_refs", valid,
                         f"{owner} requires a nonempty evidence_refs string list")
            resolve_refs(owner, refs, ledger, report)
            # The legacy singular reference remains checked when supplied, but
            # never substitutes for the required evidence_refs list.
            singular = item.get("evidence_ref")
            if singular is not None and nonempty_string(singular):
                report.check(f"{owner}.evidence_ref.resolves", singular in ledger,
                             f"{owner} evidence_ref does not resolve to spec.evidence_ledger: {singular!r}")


def check_coverage(review: dict[str, Any], expected: list[dict[str, str]], report: Report) -> bool:
    subjects = review.get("subjects", [])
    if not isinstance(subjects, list):
        report.error("review.subjects", "review.subjects must be a list")
        return False
    expected_by_id = {item["subject_id"]: item for item in expected}
    actual_by_id: dict[str, dict[str, Any]] = {}
    duplicates: list[str] = []
    for subject in subjects:
        if not isinstance(subject, dict) or not nonempty_string(subject.get("subject_id")):
            continue
        subject_id = subject["subject_id"]
        if subject_id in actual_by_id:
            duplicates.append(subject_id)
        else:
            actual_by_id[subject_id] = subject
    report.check("review.subjects.unique_ids", not duplicates,
                 f"Duplicate review subject_id values: {sorted(set(duplicates))}" if duplicates else "All review subject IDs are unique")
    actual_ids = set(actual_by_id)
    expected_ids = set(expected_by_id)
    missing = sorted(expected_ids - actual_ids)
    unexpected = sorted(actual_ids - expected_ids)
    exact = not missing and not unexpected and not duplicates and len(subjects) == len(expected)
    detail = (
        f"Exact coverage requires {len(expected)} subjects; missing={missing}, unexpected={unexpected}, "
        f"duplicates={sorted(set(duplicates))}, actual_count={len(subjects)}"
    )
    report.check("review.subjects.exact_coverage", exact, detail)
    for subject_id in sorted(expected_ids & actual_ids):
        expected_type = expected_by_id[subject_id]["subject_type"]
        actual_type = actual_by_id[subject_id].get("subject_type")
        report.check(f"review.subject[{subject_id}].subject_type", actual_type == expected_type,
                     f"Subject {subject_id!r} requires subject_type={expected_type!r}, observed {actual_type!r}")
    return exact


def check_review_evidence(review: dict[str, Any], ledger: dict[str, dict[str, Any]], report: Report) -> None:
    subjects = review.get("subjects", [])
    if not isinstance(subjects, list):
        return
    for index, subject in enumerate(subjects):
        if not isinstance(subject, dict):
            continue
        owner = f"review.subjects[{index}]"
        refs = subject.get("evidence_refs")
        valid = isinstance(refs, list) and bool(refs) and all(nonempty_string(ref) for ref in refs)
        report.check(f"{owner}.evidence_refs", valid, f"{owner} requires a nonempty evidence_refs string list")
        resolve_refs(owner, refs, ledger, report)
        locator_checks = subject.get("locator_checks", [])
        report.check(f"{owner}.locator_checks.nonempty", isinstance(locator_checks, list) and bool(locator_checks), f"{owner} requires at least one actual locator check")
        if not isinstance(locator_checks, list):
            continue
        checked_refs: set[str] = set()
        locator_verdicts: list[str] = []
        for locator_index, locator_check in enumerate(locator_checks):
            if not isinstance(locator_check, dict):
                continue
            ref = locator_check.get("evidence_ref")
            resolved = nonempty_string(ref) and ref in ledger
            report.check(f"{owner}.locator_checks[{locator_index}].evidence_ref.resolves", resolved, f"{owner} locator-check evidence reference does not resolve to spec.evidence_ledger: {ref!r}")
            report.check(f"{owner}.locator_checks[{locator_index}].subject_ref", resolved and isinstance(refs, list) and ref in refs, f"{owner} locator check must use one of the subject's declared evidence_refs")
            if resolved:
                checked_refs.add(ref)
                report.check(f"{owner}.locator_checks[{locator_index}].locator_exact", locator_check.get("locator") == ledger[ref].get("locator"), f"{owner} locator must exactly match the cited evidence-ledger locator")
            observed = locator_check.get("observed")
            report.check(f"{owner}.locator_checks[{locator_index}].observed", observed is not None and (not isinstance(observed, str) or bool(observed.strip())), f"{owner} locator check requires an actual observation")
            verdict = locator_check.get("verdict")
            if verdict in VERDICTS:
                locator_verdicts.append(verdict)
        if isinstance(refs, list):
            report.check(f"{owner}.locator_checks.evidence_coverage", all(isinstance(ref, str) and ref in checked_refs for ref in refs), f"{owner} requires at least one locator check for every subject evidence_ref")
        subject_verdict = subject.get("verdict")
        if subject_verdict == "verified":
            report.check(f"{owner}.locator_verdicts.consistent", bool(locator_verdicts) and all(verdict == "verified" for verdict in locator_verdicts), f"{owner} verified subject requires every locator verdict to be verified")
        elif subject_verdict == "contradicted":
            report.check(f"{owner}.locator_verdicts.consistent", "contradicted" in locator_verdicts, f"{owner} contradicted subject requires a contradicted locator observation")
        elif subject_verdict == "unsupported":
            report.check(f"{owner}.locator_verdicts.consistent", any(verdict in {"unsupported", "contradicted"} for verdict in locator_verdicts), f"{owner} unsupported subject requires an unsupported/contradicted locator observation")


def check_reviewed_at(review: dict[str, Any], report: Report) -> None:
    value = review.get("reviewed_at")
    valid = isinstance(value, str) and value.endswith("Z")
    if valid:
        try:
            parsed = datetime.fromisoformat(value[:-1] + "+00:00")
            valid = parsed.tzinfo is not None and parsed.utcoffset() == timezone.utc.utcoffset(parsed)
        except ValueError:
            valid = False
    report.check("review.reviewed_at.utc", valid, "reviewed_at must be a valid ISO 8601 UTC timestamp ending in Z")


def load_operations(path: Path | None) -> list[Any] | None:
    if path is None:
        return None
    loaded = load_json(path)
    operations = loaded.get("operations") if isinstance(loaded, dict) else loaded
    if not isinstance(operations, list):
        raise ValueError("Operations JSON must be a list or an object containing an operations list")
    return operations


def schema_errors(review: Any, schema_path: Path, report: Report) -> bool:
    """Actually execute Draft 2020-12 validation; absence is never a pass."""
    try:
        import jsonschema  # type: ignore
    except ImportError as exc:
        detail = f"jsonschema is required to execute Draft 2020-12 validation but is not installed: {exc}"
        report.note("review.jsonschema", "pending", detail)
        report.errors.append({"check": "review.jsonschema", "message": detail})
        return False
    validator_class = getattr(jsonschema, "Draft202012Validator", None)
    if validator_class is None:
        detail = "Installed jsonschema does not provide Draft202012Validator; schema validation remains pending"
        report.note("review.jsonschema", "pending", detail)
        report.errors.append({"check": "review.jsonschema", "message": detail})
        return False
    try:
        schema = load_json(schema_path)
        validator_class.check_schema(schema)
        checker = getattr(jsonschema, "FormatChecker", None)
        validator = validator_class(schema, format_checker=checker() if checker is not None else None)
        failures = sorted(validator.iter_errors(review), key=lambda error: list(error.absolute_path))
    except Exception as exc:
        report.error("review.jsonschema", f"Draft 2020-12 schema execution failed: {type(exc).__name__}: {exc}")
        return False
    for failure in failures:
        location = "$" + "".join(f"[{part}]" if isinstance(part, int) else f".{part}" for part in failure.absolute_path)
        report.error("review.jsonschema", f"{location}: {failure.message}")
    report.check("review.jsonschema", not failures,
                 f"Draft 2020-12 validation executed with jsonschema {getattr(jsonschema, '__version__', 'unknown')}; errors={len(failures)}")
    return not failures


def base_report(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "status": "failed",
        "generator_version": VERSION,
        "review": str(Path(args.review).expanduser().resolve()),
        "spec": str(Path(args.spec).expanduser().resolve()),
        "manifest": str(Path(args.manifest).expanduser().resolve()),
        "operations": str(Path(args.operations).expanduser().resolve()) if args.operations else None,
        "expected_subject_count": 0,
        "actual_subject_count": 0,
        "checks": [],
        "errors": [],
        "limitation": LIMITATION,
    }


def finish(output: Path, result: dict[str, Any], report: Report, review: dict[str, Any] | None) -> int:
    result["checks"] = report.checks
    result["errors"] = report.errors
    overall = review.get("overall_status") if isinstance(review, dict) else None
    if report.errors:
        result["status"] = "failed"
        code = 1
    elif overall == "verified":
        result["status"] = "passed"
        code = 0
    else:
        result["status"] = "partial"
        code = 2
    atomic_json(output, result)
    # Reopen the actual report bytes rather than assuming the atomic write worked.
    if load_json(output) != result:
        raise IOError("Atomic validation report read-back mismatch")
    return code


def run(args: argparse.Namespace) -> int:
    output = Path(args.output).expanduser().resolve()
    review_path = Path(args.review).expanduser().resolve()
    spec_path = Path(args.spec).expanduser().resolve()
    manifest_path = Path(args.manifest).expanduser().resolve()
    operations_path = Path(args.operations).expanduser().resolve() if args.operations else None
    result = base_report(args)
    report = Report()
    review: dict[str, Any] | None = None

    if output in {review_path, spec_path, manifest_path, operations_path}:
        raise ValueError("--output must not overwrite the review, spec, manifest, or operations input")

    review_value = load_json(review_path)
    spec = load_json(spec_path)
    manifest = load_json(manifest_path)
    if not isinstance(review_value, dict):
        raise ValueError("Review root must be a JSON object")
    if not isinstance(spec, dict):
        raise ValueError("Spec root must be a JSON object")
    if not isinstance(manifest, dict):
        raise ValueError("Input manifest root must be a JSON object")
    review = review_value
    operations = load_operations(operations_path)
    result["actual_subject_count"] = len(review.get("subjects", [])) if isinstance(review.get("subjects"), list) else 0

    # Derive this even when schema execution is unavailable, so a pending schema
    # check still produces an honest, useful failed report.
    expected = expected_subjects(spec, operations)
    result["expected_subject_count"] = len(expected)

    if not schema_errors(review, SCHEMA_PATH, report):
        return finish(output, result, report, review)

    reviewer = review.get("reviewer", {})
    independent = isinstance(reviewer, dict) and reviewer.get("independent_of_renderer") is True
    report.check("review.reviewer.independent_of_renderer", independent,
                 "reviewer.independent_of_renderer must be true")
    check_reviewed_at(review, report)

    actual_spec_hash = sha256(spec_path)
    actual_manifest_hash = sha256(manifest_path)
    report.check("review.spec_sha256.matches", hash_equal(review.get("spec_sha256"), actual_spec_hash),
                 f"spec_sha256 must match the exact spec bytes; actual sha256={actual_spec_hash}")
    report.check("review.input_manifest_sha256.matches", hash_equal(review.get("input_manifest_sha256"), actual_manifest_hash),
                 f"input_manifest_sha256 must match the exact manifest bytes; actual sha256={actual_manifest_hash}")
    if operations_path is not None:
        actual_operations_hash = sha256(operations_path)
        report.check("review.operations_sha256.matches", hash_equal(review.get("operations_sha256"), actual_operations_hash),
                     f"operations_sha256 must match supplied operations bytes; actual sha256={actual_operations_hash}")
    else:
        report.check("review.operations_sha256.absent", review.get("operations_sha256") is None,
                     "operations_sha256 must be null when --operations is not supplied")

    ledger = ledger_index(spec, report)
    check_spec_provenance(spec, ledger, report)
    exact = check_coverage(review, expected, report)
    check_review_evidence(review, ledger, report)

    subjects = review.get("subjects", [])
    every_subject_verified = isinstance(subjects, list) and all(
        isinstance(subject, dict) and subject.get("verdict") == "verified" for subject in subjects
    )
    overall = review.get("overall_status")
    consistent = overall != "verified" or (exact and every_subject_verified)
    report.check("review.overall_status.consistency", consistent,
                 "overall_status=verified requires exact coverage and verdict=verified for every subject; "
                 "missing, partially_verified, uncertain, unsupported, or contradicted subjects block verified")
    if overall != "verified":
        report.note("review.overall_status.fully_verified", "partial",
                    f"Review is structurally valid but not fully verified; overall_status={overall!r}")

    return finish(output, result, report, review)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Validate V3 independent scientific-review coverage, provenance, hashes, and consistency; not scientific truth."
    )
    parser.add_argument("--review", required=True, help="Independent review JSON artifact")
    parser.add_argument("--spec", required=True, help="Mechanism or chart spec JSON")
    parser.add_argument("--manifest", required=True, help="Input manifest JSON")
    parser.add_argument("--operations", help="Optional edit operations JSON (list or {operations: [...]})")
    parser.add_argument("--output", required=True, help="Atomic validation report JSON path")
    parser.epilog = "Exit codes: 0=verified and all checks passed; 2=valid but not fully verified; 1=invalid or error."
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    output = Path(args.output).expanduser().resolve()
    result = base_report(args)
    try:
        return run(args)
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}"
        result["errors"] = [{"check": "validator.runtime", "message": detail}]
        result["checks"] = [{"name": "validator.runtime", "status": "failed", "detail": detail}]
        try:
            atomic_json(output, result)
        except Exception as write_exc:
            print(f"ERROR: {detail}; additionally cannot write report: {write_exc}", file=sys.stderr)
            return 1
        print(f"ERROR: scientific review validation failed: {detail}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
