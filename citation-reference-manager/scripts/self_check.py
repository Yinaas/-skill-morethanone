#!/usr/bin/env python3
"""Independent package/output audit for the contest runtime contract."""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Any

from common import json_dump, normalize_doi, valid_doi
from manuscript import expand_numeric_group, paragraphs_from_text, split_reference_section
from renumber import COMBINED_RE, citation_order
from run_pipeline import contract_names

REQUIRED_FILES = ["SKILL.md", "scripts/parse_library.py", "scripts/format_refs.py", "scripts/renumber.py",
                  "scripts/dedup.py", "scripts/verify.py", "scripts/evidence.py", "scripts/run_pipeline.py",
                  "rules/field_map.json", "rules/type_map.json", "rules/dedup.json", "rules/default_config.json",
                  "rules/llm_response.schema.json", "examples/case.json", "examples/library_endnote.txt",
                  "examples/llm_response.example.json"]
UNSUPPORTED_SKILL_RESOURCE_SUFFIXES = {".enw"}


def check_package(root: Path) -> list[str]:
    problems = []
    files = []
    for path in root.rglob("*"):
        if path.is_symlink():
            problems.append(f"symlink forbidden: {path.relative_to(root)}")
        elif path.is_file():
            files.append(path)
    if len(files) > 50:
        problems.append(f"file count {len(files)} > 50")
    total = sum(path.stat().st_size for path in files)
    if total > 2 * 1024 * 1024:
        problems.append(f"total bytes {total} > 2 MiB")
    for path in files:
        relative = str(path.relative_to(root))
        if path.stat().st_size > 500 * 1024:
            problems.append(f"file too large: {relative}")
        if path.suffix.lower() in UNSUPPORTED_SKILL_RESOURCE_SUFFIXES:
            problems.append(f"unsupported Skill resource extension: {relative}")
        if "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
            problems.append(f"cache/binary forbidden: {relative}")
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            problems.append(f"not UTF-8 text: {relative}")
            continue
        if path.suffix == ".py":
            try:
                ast.parse(text, filename=relative)
            except SyntaxError as exc:
                problems.append(f"Python syntax error {relative}: {exc}")
        if path.suffix == ".json":
            try:
                json.loads(text)
            except json.JSONDecodeError as exc:
                problems.append(f"invalid JSON {relative}: {exc}")
    for filename in REQUIRED_FILES:
        if not (root / filename).is_file():
            problems.append(f"required file missing: {filename}")
    skill = root / "SKILL.md"
    if skill.is_file():
        text = skill.read_text(encoding="utf-8")
        match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
        if not match:
            problems.append("SKILL.md has no valid frontmatter block")
        else:
            fields = {}
            for line in match.group(1).splitlines():
                if ":" in line:
                    key, value = line.split(":", 1)
                    fields[key.strip()] = value.strip().strip("\"'")
            if fields.get("name") != "citation-reference-manager":
                problems.append("frontmatter name mismatch")
            description = fields.get("description", "")
            for term in ["引用插入", "编号更新", "去重", "格式转换", "核验", "一致性", "GB/T 7714", "APA", "BibTeX", "RIS", "EndNote", "CNKI"]:
                if term not in description:
                    problems.append(f"description lacks trigger/capability term: {term}")
            if set(fields) != {"name", "description"}:
                problems.append("frontmatter must contain only name and description")
    return problems


def check_output(output: Path, work: Path | None = None) -> list[str]:
    problems = []
    try:
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"result.json unreadable: {exc}"]
    for key in ["case_id", "status", "sources", "uncertainty", "change_records", "artifacts"]:
        if key not in result:
            problems.append(f"result lacks {key}")
    if result.get("status") not in {"success", "partial", "failed"}:
        problems.append("invalid status")
    for name, path_value in result.get("artifacts", {}).items():
        if not isinstance(path_value, str):
            problems.append(f"artifact {name} is not a path")
        elif Path(path_value).is_absolute() or ".." in Path(path_value).parts:
            problems.append(f"artifact path not relative/safe: {path_value}")
        elif not (output / path_value).is_file():
            problems.append(f"artifact missing: {path_value}")
    verification = result.get("verification", {})
    for report in verification.get("reports", []):
        if report.get("status") in {"verified", "verified_with_warnings"}:
            if not report.get("remote_metadata") or not report.get("checks", {}).get("resolver"):
                problems.append(f"verified without resolver evidence: {report.get('entry_id')}")
            if not (report.get("network_attempted") or report.get("cache_used")):
                problems.append(f"verified without network/cache provenance: {report.get('entry_id')}")
    library_path = output / "canonical_library.json"
    entries = []
    if library_path.is_file():
        entries = json.loads(library_path.read_text(encoding="utf-8")).get("entries", [])
        by_doi: dict[str, list[str]] = {}
        for entry in entries:
            doi = normalize_doi(entry.get("doi"))
            if valid_doi(doi):
                by_doi.setdefault(doi, []).append(entry["entry_id"])
        for doi, ids in by_doi.items():
            if len(ids) > 1:
                problems.append(f"duplicate canonical DOI {doi}: {ids}")
    manuscript_path = output / "manuscript.md"
    if manuscript_path.is_file() and entries and result.get("status") != "failed":
        text = manuscript_path.read_text(encoding="utf-8")
        if "⟦cite:" in text:
            problems.append("unrendered stable citation token in manuscript")
        config = json.loads((work / "stage" / "config.json").read_text(encoding="utf-8")) if work and (work / "stage" / "config.json").is_file() else {}
        paragraphs = paragraphs_from_text(text, "manuscript.md")
        body, _, trailing = split_reference_section(paragraphs)
        order, unresolved = citation_order(body, trailing, {}, {entry["entry_id"] for entry in entries})
        if result.get("status") == "success" and unresolved:
            problems.append("success with unresolved citations")
        expected = {entry_id: index for index, entry_id in enumerate(order, 1)}
        if config.get("citation_mode", "numeric") == "numeric":
            for para in body + trailing:
                for match in COMBINED_RE.finditer(para["text"]):
                    ids = [item for item in (match.group(1) or match.group(3) or "").split("|") if item]
                    visible = re.search(r"\[([0-9,\-]+)\]", match.group(2) or "")
                    if not visible:
                        problems.append("numeric citation comment lacks visible marker")
                        continue
                    actual = expand_numeric_group(visible.group(1))
                    wanted = sorted(expected[entry_id] for entry_id in ids if entry_id in expected)
                    if actual != wanted:
                        problems.append(f"citation number/list mismatch at {para['paragraph_id']}")
            reference_numbers = [int(value) for value in re.findall(r"(?m)^\[(\d+)\]\s+", text)]
            if reference_numbers != list(range(1, len(reference_numbers) + 1)):
                problems.append("reference list is not continuous from 1")
            if len(reference_numbers) != len(order):
                problems.append("reference item count differs from cited entries")
        coverage = result.get("coverage", {})
        if coverage.get("reference_items") != len(order):
            problems.append("coverage reference_items mismatch")
    if work and (work / "stage" / "case.json").is_file():
        case = json.loads((work / "stage" / "case.json").read_text(encoding="utf-8"))
        for name in contract_names(case.get("output_contract", {})):
            if name not in result:
                problems.append(f"original output_contract field missing: {name}")
        expected_case = case.get("case_id", case.get("id", "unknown_case"))
        if result.get("case_id") != expected_case:
            problems.append("case_id differs from case.json")
        if (work / "stage" / "manuscript.json").is_file():
            stage = json.loads((work / "stage" / "manuscript.json").read_text(encoding="utf-8"))
            claim_ids = {item["claim_id"] for item in stage.get("claims", [])}
            ledger_ids = {item.get("claim_id") for item in result.get("consistency", [])}
            if claim_ids != ledger_ids:
                problems.append("claim coverage mismatch between input and consistency ledger")
    if result.get("status") == "success":
        if result.get("coverage", {}).get("unresolved_citations"):
            problems.append("success with unresolved citation coverage")
        if any(item.get("status") in {"unverified", "invalid_doi", "metadata_mismatch"} for item in verification.get("reports", [])):
            problems.append("success despite incomplete/failed DOI verification")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skill", default="/app/submission")
    parser.add_argument("--output")
    parser.add_argument("--work")
    parser.add_argument("--report")
    args = parser.parse_args()
    package_problems = check_package(Path(args.skill))
    output_problems = check_output(Path(args.output), Path(args.work) if args.work else None) if args.output else []
    report = {"status": "PASS" if not package_problems + output_problems else "FAIL",
              "package_problems": package_problems, "output_problems": output_problems}
    if args.report:
        json_dump(args.report, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
