#!/usr/bin/env python3
"""S3: align draft numeric/version assertions to extracted evidence; never edit sources."""
from __future__ import annotations

import argparse
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
import sys

CATEGORIES = ("steps", "setup", "parameters", "datasets", "baselines", "reproducibility")
NUMBER_RE = re.compile(
    r"(?<![\w.])(?:\d+(?:\.\d+)?\s*/\s*\d+(?:\.\d+)?(?:\s*/\s*\d+(?:\.\d+)?)+|"
    r"[-+]?(?:\d+\.\d+|\d+)(?:[eE][-+]?\d+)?\s*(?:%|ms|s|min|h|Hz|kHz|MHz|GHz|KB|MB|GB|TB|K|M|B)?)(?![\w]|\.\d)"
)
VERSION_RE = re.compile(r"(?<![\w.])v?\d+\.\d+(?:\.\d+)*(?:[-+][\w.-]+)?(?![\w]|\.\d)")
GENERIC_NAMES = {"numeric_assertion", "version", "value", "name", "ordered_step", "command"}
CONTEXT_DEPENDENT_NAMES = {"size", "name", "version", "split", "seed", "metric", "command", "repetitions", "repeats"}


def read_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def normalize(token: object) -> str | None:
    if token is None or isinstance(token, bool):
        return None
    if isinstance(token, list):
        return "/".join(filter(None, (normalize(item) for item in token)))
    text = str(token).strip().replace(" ", "")
    if re.fullmatch(r"v\d+\.\d+(?:\.\d+)*(?:[-+][\w.-]+)?", text, re.I):
        text = text[1:]
    if "/" in text:
        parts = text.split("/")
        normalized = [normalize(part) for part in parts]
        return "/".join(part for part in normalized if part is not None)
    unit_match = re.match(r"^([-+]?(?:\d+\.\d+|\d+)(?:[eE][-+]?\d+)?)(%|[A-Za-z]+)?$", text)
    if not unit_match:
        return None
    number, unit = unit_match.groups()
    try:
        value = Decimal(number)
        if unit == "%":
            value /= Decimal(100)
        canonical = format(value.normalize(), "f")
        if "." in canonical:
            canonical = canonical.rstrip("0").rstrip(".")
        return canonical + (unit or "") if unit and unit != "%" else canonical
    except InvalidOperation:
        return None


def name_tokens(record: dict) -> set[str]:
    name = str(record.get("name", ""))
    if name in GENERIC_NAMES:
        return set()
    applies = str(record.get("applies_to") or "")
    text = (name + " " + applies).lower().replace("_", " ").replace("-", " ")
    return {token for token in re.findall(r"[a-z][a-z0-9]+|[\u4e00-\u9fff]{2,}", text) if len(token) > 2}


def context_score(record: dict, draft_line: str) -> float:
    lowered = draft_line.lower().replace("_", " ").replace("-", " ")
    name = str(record.get("name", "")).lower().replace("_", " ").replace("-", " ")
    if name not in GENERIC_NAMES and len(name) >= 4 and name in lowered:
        if name in CONTEXT_DEPENDENT_NAMES:
            applies = str(record.get("applies_to") or "").lower().replace("_", " ").replace("-", " ")
            applies_tokens = set(re.findall(r"[a-z][a-z0-9]+|[\u4e00-\u9fff]{2,}", applies))
            return 1.0 if any(token in lowered for token in applies_tokens) else 0.25
        return 1.0
    tokens = name_tokens(record)
    if not tokens:
        return 0.0
    return len([token for token in tokens if token in lowered]) / len(tokens)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--elements", default="/app/work/elements.json")
    parser.add_argument("--inventory", default="/app/work/inventory.json")
    parser.add_argument("--draft", action="append", help="Explicit draft path; may be repeated; overrides auto-detection")
    parser.add_argument("--work-dir", default="/app/work")
    args = parser.parse_args()
    work = Path(args.work_dir).resolve()
    try:
        elements = read_json(Path(args.elements).resolve())
        inventory = read_json(Path(args.inventory).resolve())
    except (OSError, json.JSONDecodeError) as exc:
        print(f"align_draft: cannot read inputs: {exc}", file=sys.stderr)
        return 2

    records = [record for category in CATEGORIES for record in elements.get(category, [])]
    drafts = [Path(path).resolve() for path in args.draft] if args.draft else [
        Path(item["path"]).resolve() for item in inventory.get("files", [])
        if item.get("role") == "draft" and item.get("parse_status") == "parsed"
    ]
    root = Path(inventory.get("input_root", "/input")).resolve()
    assertions = []
    missing_drafts = []
    for draft in sorted(set(drafts), key=str):
        if not draft.is_file():
            missing_drafts.append(str(draft))
            continue
        try:
            relative = draft.relative_to(root).as_posix()
        except ValueError:
            relative = draft.name
        text = draft.read_text(encoding="utf-8")
        page = 1
        for line_number, raw in enumerate(text.split("\n"), start=1):
            page += raw.count("\f")
            line = raw.replace("\f", "").strip()
            if not line or re.match(r"^```|^---$", line):
                continue
            tokens = [(match.group(0), "version") for match in VERSION_RE.finditer(line)]
            masked = VERSION_RE.sub(lambda match: " " * len(match.group(0)), line)
            tokens.extend((match.group(0), "number") for match in NUMBER_RE.finditer(masked))
            for token, kind in tokens:
                normalized = normalize(token)
                if normalized is None:
                    continue
                exact = []
                for record in records:
                    record_norm = normalize(record.get("value"))
                    if record_norm == normalized:
                        exact.append(record)
                contextual = [record for record in records if context_score(record, line) >= 0.5]
                strong_context = [record for record in contextual if context_score(record, line) == 1.0]
                if kind == "version":
                    strong_context = [record for record in strong_context if any(term in str(record.get("name", "")).lower() for term in ("version", "revision", "release", "版本"))]
                if exact and kind == "version":
                    status = "consistent"
                    matched = [record["fact_id"] for record in exact]
                    message = "exact version match; Agent must verify the versioned object"
                elif exact and any(record in contextual for record in exact):
                    status = "consistent"
                    matched = [record["fact_id"] for record in exact if record in contextual]
                    message = "value and named context match extracted evidence"
                elif strong_context and any(normalize(record.get("value")) is not None for record in strong_context):
                    status = "conflict"
                    matched = [record["fact_id"] for record in strong_context]
                    message = "the same named parameter has a different value in the material; do not silently resolve"
                elif exact:
                    status = "consistent"
                    matched = [record["fact_id"] for record in exact]
                    message = "exact value match; Agent must still verify semantic context"
                else:
                    status = "unsourced"
                    matched = []
                    message = "no extracted evidence has this value"
                assertions.append({
                    "assertion_id": f"A{len(assertions) + 1:04d}", "draft_file": relative,
                    "locator": f"page {page}, line {line_number}" if draft.suffix.lower() in {".pdf", ".docx", ".pptx"} else f"line {line_number}",
                    "text": line[:1000], "token": token, "kind": kind, "normalized_value": normalized,
                    "status": status, "matched_fact_ids": sorted(set(matched)), "message": message,
                })
    counts = {status: sum(item["status"] == status for item in assertions) for status in ("consistent", "conflict", "unsourced")}
    report = {
        "schema_version": "1.0", "case_id": elements.get("case_id"),
        "drafts": [str(path) for path in drafts], "missing_drafts": missing_drafts,
        "summary": {"assertions": len(assertions), **counts, "drafts": len(drafts), "missing_drafts": len(missing_drafts)},
        "assertions": assertions,
        "semantic_review": "Numeric equality alone does not establish semantic equivalence; review all matches before writing.",
    }
    write_json(work / "alignment_report.json", report)
    print(json.dumps({"alignment_report": str(work / "alignment_report.json"), **report["summary"]}, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
