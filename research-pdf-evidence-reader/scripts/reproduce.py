#!/usr/bin/env python3
"""Reproduce the standard-library/Poppler PDF evidence pipeline.

The result is initialized from the real case contract before any PDF tool is
run.  Every stage records its observed status; derived structure is never
presented as an automated scientific interpretation.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time
from typing import Any

from pdf_common import clean_message, poppler_versions, sha256_file, write_json, write_jsonl

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
RUN_STATES = {"success", "partial", "failed"}
EVIDENCE_STATES = {
    "reported": "Directly present in an identified source layer.",
    "derived": "Mechanically transformed or combined from retained source evidence.",
    "inferred": "A heuristic interpretation requiring contextual or human review.",
    "external": "Present in a separately identified external record.",
    "missing": "Not established; no substitute value was invented.",
    "conflicting": "Retained source values disagree and were not silently reconciled.",
    "unreadable": "The available source or relation could not be read faithfully.",
}
SCHEMA_META_KEYS = {
    "type", "title", "description", "$schema", "$id", "additionalProperties",
    "required", "properties", "fields", "items", "oneOf", "anyOf", "allOf", "$ref",
}


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    records = []
    if not path.is_file():
        return records
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"{path}:{line_number} is not a JSON object")
            records.append(value)
    return records


def contract_field_names(contract: Any) -> tuple[list[str], list[str]]:
    """Conservatively expand only explicit top-level fields, like audit.py."""
    fields: list[str] = []
    warnings: list[str] = []

    def visit(value: Any, path: str, nested: bool = False) -> None:
        if isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, str):
                    if item not in fields:
                        fields.append(item)
                elif isinstance(item, dict):
                    names = [item[k] for k in ("name", "key", "field") if isinstance(item.get(k), str)]
                    if len(names) == 1:
                        if names[0] not in fields:
                            fields.append(names[0])
                        if any(k in item for k in ("properties", "fields", "items", "oneOf", "anyOf", "allOf")):
                            warnings.append(f"{path}[{index}] has nested structure; only its top-level name was initialized")
                    else:
                        warnings.append(f"{path}[{index}] is not a simple field name; no nested field was guessed")
                else:
                    warnings.append(f"{path}[{index}] is not a recognizable field name")
            return
        if not isinstance(value, dict):
            warnings.append(f"{path} is not a directly expandable contract")
            return
        if isinstance(value.get("properties"), dict):
            for name in value["properties"]:
                if isinstance(name, str) and name not in fields:
                    fields.append(name)
            if any(k in value for k in ("allOf", "oneOf", "anyOf", "$ref")):
                warnings.append(f"{path} uses composition or references; only top-level properties were initialized")
            return
        if "fields" in value:
            visit(value["fields"], path + ".fields", True)
            return
        if isinstance(value.get("required"), list) and value.get("type") == "object":
            warnings.append(f"{path} has only a required list; hidden schema fields were not guessed")
            visit(value["required"], path + ".required", True)
            return
        direct = [key for key in value if key not in SCHEMA_META_KEYS]
        if direct and not nested:
            for key in direct:
                if key not in fields:
                    fields.append(key)
            if any(isinstance(value[key], (dict, list)) for key in direct):
                warnings.append(f"{path} has nested definitions; only direct keys were initialized")
            return
        warnings.append(f"{path} is complex or empty; no additional fields were guessed")

    visit(contract, "case.output_contract")
    return fields, warnings


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", help="case JSON; uses /input/case.json if present, otherwise ./case.json")
    parser.add_argument("--pdf", action="append", help="input PDF; repeat for multiple documents")
    parser.add_argument("--output", default="output", help="result directory (default: ./output)")
    parser.add_argument("--work", default="work", help="intermediate directory (default: ./work)")
    parser.add_argument("--timeout", type=float, default=1800.0, help="per-stage limit in seconds")
    parser.add_argument("--audit-sample-size", type=int, default=12, help="equidistant blocks for mechanical audit")
    parser.add_argument("--external-ledger", help="optional previously verified JSON ledger for terminology explanations")
    return parser.parse_args()


def case_pdf_paths(case: dict[str, Any], explicit: list[str] | None, case_dir: Path | None = None) -> list[str]:
    if explicit:
        return explicit
    for key in ("pdfs", "pdf_paths"):
        value = case.get(key)
        if isinstance(value, list) and all(isinstance(item, str) for item in value):
            return list(value)
    for key in ("pdf", "pdf_path"):
        value = case.get(key)
        if isinstance(value, str):
            return [value]
    references: list[str] = []

    def visit(value: Any, key: str = "") -> None:
        if isinstance(value, dict):
            for child_key, item in value.items():
                visit(item, child_key.lower())
        elif isinstance(value, list):
            for item in value:
                visit(item, key)
        elif isinstance(value, str) and value.lower().split("?", 1)[0].endswith(".pdf"):
            if key in {"path", "file", "filepath", "file_path", "pdf", "pdf_path", "source", "material", "document", "uri", "url"}:
                references.append(value)

    visit(case)
    roots = [case_dir or Path.cwd(), Path("/input"), Path.cwd()]
    discovered: list[Path] = []
    for reference in references:
        candidate = Path(reference).expanduser()
        if candidate.is_absolute():
            options = [candidate]
        else:
            options = [root / candidate for root in roots]
        match = next((path.resolve() for path in options if path.is_file()), None)
        if match is not None:
            discovered.append(match)
    if not discovered and Path("/input").is_dir():
        discovered.extend(sorted(path.resolve() for path in Path("/input").rglob("*")
                                 if path.is_file() and path.suffix.lower() == ".pdf"))
    return [str(path) for path in dict.fromkeys(discovered)]


def namespace_anchor_ids(value: Any, prefix: str, key: str | None = None) -> Any:
    """Namespace parser block IDs for a multi-document mechanical audit."""
    id_keys = {"block_id", "matched_block_id", "parent_block_id"}
    if isinstance(value, dict):
        return {k: namespace_anchor_ids(v, prefix, k) for k, v in value.items()}
    if isinstance(value, list):
        if key == "associated_block_ids":
            return [prefix + str(item) if isinstance(item, str) else item for item in value]
        return [namespace_anchor_ids(item, prefix, key) for item in value]
    if key in id_keys and isinstance(value, str) and value:
        return prefix + value
    return value


def assertion(check_id: str, passed: bool, observed: Any, expected: Any = None) -> dict[str, Any]:
    return {
        "check_id": check_id,
        "status": "derived",
        "outcome": "pass" if passed else "fail",
        "observed": observed,
        "expected": expected,
        "scope": "mechanical layout assertion only; not a scientific conclusion",
    }


class Reproduction:
    def __init__(self, args: argparse.Namespace, case: dict[str, Any], case_path: Path,
                 output: Path, work: Path, logger: logging.Logger):
        self.args = args
        self.case = case
        self.case_path = case_path
        self.output = output
        self.work = work
        self.logger = logger
        self.started = utc_now()
        self.started_monotonic = time.monotonic()
        fields, contract_warnings = contract_field_names(case.get("output_contract"))
        self.contract_fields = fields
        self.result: dict[str, Any] = {field: None for field in fields}
        question = case.get("question", case.get("query", case.get("prompt")))
        self.result.update({
            "schema_version": "1.0",
            "case_id": case.get("case_id"),
            "case": {
                "case_id": case.get("case_id"),
                "synthetic": case.get("synthetic") is True,
                "question": question,
                "source_case_file": str(case_path),
            },
            "status": "failed",
            "output_contract": case.get("output_contract"),
            "contract_fields_initialized": fields,
            "evidence_states": EVIDENCE_STATES,
            "sources": [],
            "uncertainty": [
                "Reading order, table relations, headings and formula conversion are mechanical candidates, not complete semantic understanding.",
                *contract_warnings,
            ],
            "change_record": [],
            "preflight": {"documents": []},
            "reading_cards": [],
            "documents": [],
            "layout_assertions": [],
            "artifacts": [],
            "audit": {
                "run_status": "missing",
                "mechanical_check": {"performed": False, "visual_review_performed": False},
                "uncertainty": "Audit has not run; no verification claim is available.",
            },
            "execution": {
                "run_log": "execution/run.log",
                "started_at_utc": self.started,
                "finished_at_utc": None,
                "duration_seconds": None,
                "python": sys.version.split()[0],
                # Versions are collected only after this initialized result is saved.
                "tools": {"poppler": {}, "tesseract": {"available": shutil.which("tesseract") is not None}},
                "steps": [],
                "errors": [],
            },
        })
        if case.get("synthetic") is True and "commercial_scientific_conclusion" in fields:
            self.result["commercial_scientific_conclusion"] = {
                "value": None,
                "status": "missing",
                "uncertainty": "The synthetic fixture contains layout tokens, not a commercial or scientific claim.",
            }
        self.change("initialize_result", {"contract_fields": fields})
        self.save()

    def save(self) -> None:
        write_json(self.output / "result.json", self.result)

    def relative(self, path: Path) -> str:
        return path.resolve().relative_to(self.output.resolve()).as_posix()

    def change(self, action: str, detail: Any) -> None:
        record = {"time_utc": utc_now(), "action": action, "detail": detail}
        self.result.setdefault("change_record", []).append(record)
        self.logger.info("change %s %s", action, json.dumps(detail, ensure_ascii=False, default=str))

    def add_uncertainty(self, message: str) -> None:
        if message and message not in self.result["uncertainty"]:
            self.result["uncertainty"].append(message)

    def finish_step(self, name: str, document_id: str, started: str, monotonic: float,
                    status: str, command: list[str], exit_code: int | None,
                    artifacts: list[Path], error: str | None = None,
                    uncertainty: str | None = None) -> dict[str, Any]:
        if status not in RUN_STATES:
            status = "failed"
        step = {
            "name": name,
            "document_id": document_id,
            "status": status,
            "started_at_utc": started,
            "finished_at_utc": utc_now(),
            "duration_seconds": round(time.monotonic() - monotonic, 6),
            "command": command,
            "exit_code": exit_code,
            "artifacts": [self.relative(path) for path in artifacts],
            "error": error,
            "uncertainty": uncertainty,
        }
        self.result["execution"]["steps"].append(step)
        if error:
            self.result["execution"]["errors"].append({"step": name, "document_id": document_id, "message": error})
        if uncertainty:
            self.add_uncertainty(f"{document_id}/{name}: {uncertainty}")
        self.change("finish_step", {"name": name, "document_id": document_id, "status": status})
        self.save()
        self.logger.info("step %s %s status=%s exit=%s error=%s", document_id, name, status, exit_code, error)
        return step

    def invoke(self, name: str, document_id: str, command: list[str], artifacts: list[Path],
               status_file: Path | None = None, status_key: str = "status") -> dict[str, Any]:
        started = utc_now()
        monotonic = time.monotonic()
        printable = shlex.join(command)
        self.logger.info("step %s %s command=%s", document_id, name, printable)
        try:
            completed = subprocess.run(command, cwd=str(ROOT), stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       timeout=self.args.timeout, check=False)
        except subprocess.TimeoutExpired:
            error = f"stage exceeded {self.args.timeout:g} seconds"
            return self.finish_step(name, document_id, started, monotonic, "failed", command,
                                    None, artifacts, error=error)
        except OSError as exc:
            error = clean_message(exc)
            return self.finish_step(name, document_id, started, monotonic, "failed", command,
                                    None, artifacts, error=error)
        stdout = completed.stdout.decode("utf-8", "replace").strip()
        stderr = completed.stderr.decode("utf-8", "replace").strip()
        if stdout:
            self.logger.info("step %s %s stdout=%s", document_id, name, clean_message(stdout, 4000))
        if stderr:
            self.logger.warning("step %s %s stderr=%s", document_id, name, clean_message(stderr, 4000))
        if completed.returncode != 0:
            error = clean_message(stderr or stdout or f"process exit code {completed.returncode}")
            return self.finish_step(name, document_id, started, monotonic, "failed", command,
                                    completed.returncode, artifacts, error=error)
        status = "success"
        uncertainty = None
        if status_file and status_file.is_file():
            try:
                value = read_json(status_file)
                observed = value.get(status_key) if isinstance(value, dict) else None
                if observed in RUN_STATES:
                    status = observed
                if status == "partial":
                    uncertainty = "The module completed with partial status; inspect its warnings and review markers."
            except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
                status = "partial"
                uncertainty = "Module status could not be read: " + clean_message(exc)
        return self.finish_step(name, document_id, started, monotonic, status, command,
                                completed.returncode, artifacts, uncertainty=uncertainty)

    def skipped_step(self, name: str, document_id: str, status: str, reason: str,
                     artifacts: list[Path]) -> dict[str, Any]:
        started = utc_now()
        self.logger.info("step %s %s not invoked: %s", document_id, name, reason)
        return self.finish_step(name, document_id, started, time.monotonic(), status, [], None,
                                artifacts, error=reason if status == "failed" else None,
                                uncertainty=reason)

    def process_document(self, pdf_path: str, number: int) -> dict[str, Any]:
        document_id = f"document-{number:04d}"
        source = Path(pdf_path).expanduser().resolve()
        doc_out = self.output / "documents" / document_id
        doc_work = self.work / document_id
        preflight_path = doc_out / "preflight.json"
        parse_dir = doc_out / "parse"
        ocr_dir = doc_out / "ocr"
        tables_dir = doc_out / "tables"
        cards_path = doc_out / "reading-cards.json"
        doc_out.mkdir(parents=True, exist_ok=True)
        ocr_dir.mkdir(parents=True, exist_ok=True)
        tables_dir.mkdir(parents=True, exist_ok=True)
        doc_work.mkdir(parents=True, exist_ok=True)
        sha256 = sha256_file(source) if source.is_file() else None
        document = {
            "document_id": document_id,
            "source_file": str(source),
            "sha256": sha256,
            "preflight": self.relative(preflight_path),
            "parse_manifest": self.relative(parse_dir / "manifest.json"),
            "tables": self.relative(tables_dir / "tables.jsonl"),
            "reading_cards": self.relative(cards_path),
        }
        self.result["sources"].append({
            "document_id": document_id, "source_file": str(source),
            "sha256": sha256, "status": "reported" if sha256 else "unreadable",
        })
        python = sys.executable
        preflight = self.invoke("preflight", document_id, [
            python, str(SCRIPTS / "preflight.py"), str(source), "--out", str(preflight_path),
        ], [preflight_path], preflight_path)
        if preflight_path.is_file():
            try:
                report = read_json(preflight_path)
                self.result["preflight"]["documents"].append({
                    "document_id": document_id, "source_file": str(source),
                    "sha256": report.get("sha256"), "status": report.get("status"),
                    "page_count": report.get("page_count"),
                    "needs_ocr": report.get("needs_ocr", []),
                    "needs_manual_review": report.get("needs_manual_review", []),
                    "warnings": report.get("warnings", []), "artifact": self.relative(preflight_path),
                })
                document["sha256"] = report.get("sha256") or sha256
            except (ValueError, OSError, json.JSONDecodeError) as exc:
                self.add_uncertainty(f"{document_id}/preflight: {clean_message(exc)}")
            self.save()
        if preflight["status"] == "failed":
            for stage in ("parse", "ocr_fallback", "tables", "reading_cards"):
                self.skipped_step(stage, document_id, "failed", "Dependency preflight failed; stage was not run.", [])
            return document

        parse_artifacts = [parse_dir / name for name in (
            "manifest.json", "quality.json", "blocks.jsonl", "outline.json", "captions.jsonl",
            "formulas.jsonl", "extras.jsonl", "pages.json",
        )]
        parse_step = self.invoke("parse", document_id, [
            python, str(SCRIPTS / "parse.py"), str(source), "--preflight", str(preflight_path),
            "--outdir", str(parse_dir), "--work", str(doc_work),
        ], parse_artifacts, parse_dir / "manifest.json")
        if parse_step["status"] == "failed":
            for stage in ("ocr_fallback", "tables", "reading_cards"):
                self.skipped_step(stage, document_id, "failed", "Dependency parse failed; stage was not run.", [])
            return document

        report = read_json(preflight_path)
        selected = sorted({int(page) for page in report.get("needs_ocr", [])})
        ocr_jsonl = ocr_dir / "ocr.jsonl"
        ocr_status = ocr_dir / "run.json"
        if not selected:
            write_json(ocr_status, {
                "record_type": "run", "status": "success", "selected_pages": [],
                "ocr_performed": False, "pages": [], "uncertainty": [],
                "message": "No page met the preflight OCR selection rule; OCR was not invoked.",
            })
            self.skipped_step("ocr_fallback", document_id, "success",
                              "No OCR was needed or performed; native text was retained.", [ocr_status])
        elif not shutil.which("tesseract"):
            write_json(ocr_status, {
                "record_type": "run", "status": "partial", "selected_pages": selected,
                "ocr_performed": False, "pages": [], "unreadable_pages": selected,
                "uncertainty": ["Tesseract is unavailable; no OCR text, coordinates, or confidence values were produced."],
            })
            self.skipped_step("ocr_fallback", document_id, "partial",
                              "OCR was indicated but Tesseract is unavailable; no OCR was performed.", [ocr_status])
        else:
            ocr_step = self.invoke("ocr_fallback", document_id, [
                python, str(SCRIPTS / "ocr_fallback.py"), str(source), "--preflight", str(preflight_path),
                "--out", str(ocr_jsonl), "--work", str(doc_work / "ocr"),
            ], [ocr_jsonl])
            records = read_jsonl(ocr_jsonl) if ocr_jsonl.is_file() else []
            if records and records[0].get("status") == "partial" and ocr_step["status"] == "success":
                ocr_step["status"] = "partial"
                ocr_step["uncertainty"] = "OCR fallback reported partial or unreadable pages."
                self.add_uncertainty(f"{document_id}/ocr_fallback: {ocr_step['uncertainty']}")
                self.save()

        table_path = tables_dir / "tables.jsonl"
        table_index = tables_dir / "table-index.json"
        self.invoke("tables", document_id, [
            python, str(SCRIPTS / "tables.py"), "--blocks", str(parse_dir / "blocks.jsonl"),
            "--captions", str(parse_dir / "captions.jsonl"), "--pages", str(parse_dir / "pages.json"),
            "--out", str(table_path), "--index", str(table_index),
        ], [table_path, table_index], table_index, "run_status")
        card_command = [
            python, str(SCRIPTS / "reading_cards.py"), "--case", str(self.case_path),
            "--blocks", str(parse_dir / "blocks.jsonl"), "--out", str(cards_path),
        ]
        if self.args.external_ledger:
            card_command.extend(["--external-ledger", str(Path(self.args.external_ledger).expanduser().resolve())])
        self.invoke("reading_cards", document_id, card_command, [cards_path])
        return document

    def collect_cards_and_audit_blocks(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        cards: list[dict[str, Any]] = []
        audit_blocks: list[dict[str, Any]] = []
        for document in self.result["documents"]:
            document_id = document["document_id"]
            doc_out = self.output / "documents" / document_id
            prefix = document_id + ":"
            for block in read_jsonl(doc_out / "parse" / "blocks.jsonl"):
                audit_blocks.append(namespace_anchor_ids(block, prefix))
            card_path = doc_out / "reading-cards.json"
            if card_path.is_file():
                values = read_json(card_path)
                if isinstance(values, list):
                    for value in values:
                        card = namespace_anchor_ids(value, prefix)
                        card["document_id"] = document_id
                        cards.append(card)
        return cards, audit_blocks

    def synthetic_assertions(self) -> list[dict[str, Any]]:
        checks: list[dict[str, Any]] = []
        if self.case.get("synthetic") is not True:
            return checks
        documents = self.result["documents"]
        expectations = self.case.get("synthetic_layout", {})
        blocks_by_document = {}
        tables_by_document = {}
        formulas_by_document = {}
        captions_by_document = {}
        for document in documents:
            document_id = document["document_id"]
            base = self.output / "documents" / document_id / "parse"
            blocks_by_document[document_id] = read_jsonl(base / "blocks.jsonl")
            formulas_by_document[document_id] = read_jsonl(base / "formulas.jsonl")
            captions_by_document[document_id] = read_jsonl(base / "captions.jsonl")
            tables_by_document[document_id] = read_jsonl(
                self.output / "documents" / document_id / "tables" / "tables.jsonl")
        nonempty = {
            "blocks": any(blocks_by_document.values()),
            "captions": any(captions_by_document.values()),
            "formulas": any(formulas_by_document.values()),
            "tables": any(tables_by_document.values()),
            "reading_cards": bool(self.result.get("reading_cards")),
        }
        checks.append(assertion("module_outputs_nonempty", all(nonempty.values()), nonempty,
                                {name: True for name in nonempty}))
        checks.append(assertion("case_id_preserved",
                                self.result.get("case_id") == self.case.get("case_id"),
                                self.result.get("case_id"), self.case.get("case_id")))

        expected_page_count = expectations.get("page_count")
        observed_page_counts = [item.get("page_count") for item in self.result["preflight"]["documents"]]
        checks.append(assertion("physical_page_count", observed_page_counts == [expected_page_count],
                                observed_page_counts, [expected_page_count]))

        reading_results = []
        for document in documents:
            document_id = document["document_id"]
            blocks = blocks_by_document[document_id]
            for page_text, columns in expectations.get("reading_order", {}).items():
                page = int(page_text)
                expected = list(columns.get("left", [])) + list(columns.get("right", []))
                found = []
                for block in blocks:
                    if block.get("page") != page:
                        continue
                    for marker in expected:
                        if marker in str(block.get("text", "")):
                            found.append((block.get("order_index"), marker))
                found.sort(key=lambda item: item[0] if item[0] is not None else 10**12)
                observed = [marker for _, marker in found]
                reading_results.append({"document_id": document_id, "page": page,
                                        "observed_marker_sequence": observed, "expected": expected,
                                        "pass": observed == expected})
        checks.append(assertion("two_columns_left_then_right_without_marker_interleaving",
                                bool(reading_results) and all(item["pass"] for item in reading_results),
                                reading_results, "Each configured page has all left markers before all right markers"))

        continuation_results = []
        expected_number = str(expectations.get("table_number", ""))
        expected_pages = expectations.get("table_pages", [])
        for document in documents:
            document_id = document["document_id"]
            candidates = [table for table in tables_by_document[document_id]
                          if str(table.get("table_number")) == expected_number]
            for table in candidates:
                restorations = table.get("header_restorations", [])
                derived = [item for item in restorations if item.get("status") == "derived"]
                passed = (table.get("pages") == expected_pages and len(table.get("fragment_table_ids", [])) == 2
                          and len(table.get("continuation_caption_ids", [])) == 1 and bool(derived)
                          and all(item.get("header_origin_page") == expected_pages[0] for item in derived))
                continuation_results.append({
                    "document_id": document_id, "table_id": table.get("table_id"),
                    "pages": table.get("pages"), "fragment_table_ids": table.get("fragment_table_ids"),
                    "continuation_caption_ids": table.get("continuation_caption_ids"),
                    "derived_header_pages": [item.get("page") for item in derived],
                    "row_count": table.get("row_count"), "pass": passed,
                })
        checks.append(assertion("same_number_continued_table_and_derived_header",
                                len(continuation_results) == 1 and continuation_results[0]["pass"],
                                continuation_results,
                                {"table_number": expected_number, "pages": expected_pages,
                                 "second_page_header_status": "derived"}))

        expected_formula = expectations.get("formula_text")
        formula_results = []
        for document in documents:
            for formula in formulas_by_document[document["document_id"]]:
                if expected_formula not in str(formula.get("original_text", "")):
                    continue
                original = str(formula.get("original_text", ""))
                latex = formula.get("latex")
                required_latex = ["\\alpha", "\\beta", "_{0}", "^{2}", "_{1}"]
                passed = (all(ch in original for ch in "₀²αβ₁") and formula.get("latex_status") == "derived"
                          and isinstance(latex, str) and all(piece in latex for piece in required_latex))
                formula_results.append({
                    "document_id": document["document_id"], "formula_id": formula.get("formula_id"),
                    "original_text": original, "latex": latex, "latex_status": formula.get("latex_status"),
                    "latex_note": formula.get("latex_note"), "pass": passed,
                })
        checks.append(assertion("formula_original_and_restricted_latex_conversion",
                                len(formula_results) == 1 and formula_results[0]["pass"], formula_results,
                                {"original_text": expected_formula,
                                 "required_latex_tokens": ["\\alpha", "\\beta", "_{0}", "^{2}", "_{1}"]}))
        ocr_steps = [step for step in self.result["execution"]["steps"] if step["name"] == "ocr_fallback"]
        no_ocr_needed = all(not item.get("needs_ocr") for item in self.result["preflight"]["documents"])
        checks.append(assertion("ocr_not_invoked_for_native_text_fixture",
                                no_ocr_needed and all(step["command"] == [] for step in ocr_steps),
                                [{"status": step["status"], "command": step["command"],
                                  "uncertainty": step["uncertainty"]} for step in ocr_steps],
                                "No preflight-selected OCR pages and no OCR command"))
        return checks

    def run(self, pdfs: list[str]) -> int:
        self.result["status"] = "partial"
        self.result["execution"]["tools"]["poppler"] = poppler_versions()
        self.save()
        if not self.result.get("case_id"):
            error = "case.case_id is required"
            self.result["execution"]["errors"].append({"step": "input", "message": error})
            self.add_uncertainty(error)
            return self.finalize(failed=True)
        if not pdfs:
            error = "No input PDF was supplied by --pdf or the case"
            self.result["execution"]["errors"].append({"step": "input", "message": error})
            self.add_uncertainty(error)
            return self.finalize(failed=True)
        for number, pdf in enumerate(pdfs, 1):
            try:
                document = self.process_document(pdf, number)
            except Exception as exc:
                message = clean_message(exc)
                self.logger.exception("document processing failed")
                self.result["execution"]["errors"].append({"step": "document", "message": message})
                document = {"document_id": f"document-{number:04d}", "source_file": str(Path(pdf).resolve()),
                            "sha256": None, "error": message}
                self.add_uncertainty(message)
            self.result["documents"].append(document)
            self.change("document_processed", {"document_id": document["document_id"]})

        cards, audit_blocks = self.collect_cards_and_audit_blocks()
        self.result["reading_cards"] = cards
        audit_blocks_path = self.output / "execution" / "audit-blocks.jsonl"
        write_jsonl(audit_blocks_path, audit_blocks)
        self.result["layout_assertions"] = self.synthetic_assertions()
        self.change("assembled_result", {"documents": len(self.result["documents"]),
                                        "reading_cards": len(cards), "audit_blocks": len(audit_blocks)})
        self.save()

        audit_path = self.output / "audit.json"
        audit_step = self.invoke("audit", "all-documents", [
            sys.executable, str(SCRIPTS / "audit.py"), "--result", str(self.output / "result.json"),
            "--case", str(self.case_path), "--blocks", str(audit_blocks_path),
            "--out", str(audit_path), "--sample-size", str(max(1, self.args.audit_sample_size)),
        ], [audit_path], audit_path, "run_status")
        audit_quality = read_json(audit_path) if audit_path.is_file() else {}
        self.result["audit"] = {
            "run_status": audit_quality.get("run_status", "failed"),
            "artifact": self.relative(audit_path),
            "mechanical_check": audit_quality.get("mechanical_check", {"performed": False}),
            "human_visual_review_required": audit_quality.get("human_visual_review_required", True),
            "overall_verification_complete": audit_quality.get("overall_verification_complete", False),
            "counts": audit_quality.get("counts", {}),
            "scientific_correctness_assessment": audit_quality.get("scientific_correctness_assessment", {
                "status": "missing", "reason": "No scientific assessment was performed."}),
            "uncertainty": "Mechanical checks do not constitute visual review or scientific validation.",
        }
        if self.case.get("synthetic") is True:
            mechanical = self.result["audit"]["mechanical_check"]
            audit_difference = bool(
                mechanical.get("performed") is True and mechanical.get("visual_review_performed") is False
                and mechanical.get("scientific_correctness_assessed") is False
                and self.result["audit"].get("human_visual_review_required") is True
            )
            self.result["layout_assertions"].append(assertion(
                "audit_separates_mechanical_checks_from_visual_review", audit_difference,
                self.result["audit"]["mechanical_check"],
                {"performed": True, "visual_review_performed": False, "scientific_correctness_assessed": False}))
            self.result["layout_assertions"].append(assertion(
                "audit_produced_mechanical_events", audit_quality.get("counts", {}).get("evidence_events_total", 0) > 0,
                audit_quality.get("counts", {}).get("evidence_events_total"), "> 0"))
        failed = audit_step["status"] == "failed" or self.result["audit"]["run_status"] == "failed"
        return self.finalize(failed=failed)

    def finalize(self, failed: bool = False) -> int:
        failed = failed or any(step["status"] == "failed" for step in self.result["execution"]["steps"])
        self.result["status"] = "failed" if failed else "partial"
        self.result["execution"]["finished_at_utc"] = utc_now()
        self.result["execution"]["duration_seconds"] = round(time.monotonic() - self.started_monotonic, 6)
        artifacts = []
        for path in sorted(self.output.rglob("*")):
            if not path.is_file() or path.name == "result.json":
                continue
            relative = self.relative(path)
            is_live_log = path.name == "run.log"
            record = {"path": relative, "bytes": None if is_live_log else path.stat().st_size,
                      "sha256": None}
            if not is_live_log:
                record["sha256"] = sha256_file(path)
            artifacts.append(record)
        self.result["artifacts"] = artifacts
        self.change("finalize", {"status": self.result["status"], "artifact_count": len(artifacts)})
        self.save()
        self.logger.info("run finished status=%s result=%s", self.result["status"], self.output / "result.json")
        return 1 if failed else 0


def make_logger(output: Path) -> logging.Logger:
    execution = output / "execution"
    execution.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("reproduce")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    formatter = logging.Formatter("%(asctime)sZ %(levelname)s %(message)s")
    formatter.converter = time.gmtime
    file_handler = logging.FileHandler(execution / "run.log", mode="w", encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    console = logging.StreamHandler()
    console.setFormatter(formatter)
    logger.addHandler(console)
    return logger


def main() -> int:
    args = arguments()
    output = Path(args.output).expanduser().resolve()
    work = Path(args.work).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    logger = make_logger(output)
    case_path = (Path(args.case).expanduser().resolve() if args.case else
                 (Path("/input/case.json") if Path("/input/case.json").is_file() else Path.cwd() / "case.json").resolve())
    try:
        case = read_json(case_path)
        if not isinstance(case, dict):
            raise ValueError("case JSON must be an object")
    except Exception as exc:
        message = clean_message(exc)
        logger.error("case initialization failed: %s", message)
        write_json(output / "result.json", {
            "schema_version": "1.0", "case_id": None, "status": "failed", "output_contract": None,
            "sources": [], "uncertainty": [message], "change_record": [],
            "preflight": {"documents": []}, "reading_cards": [], "artifacts": [],
            "audit": {"run_status": "missing"}, "evidence_states": EVIDENCE_STATES,
            "execution": {"run_log": "execution/run.log", "steps": [], "errors": [{"step": "input", "message": message}]},
        })
        return 1
    reproduction = Reproduction(args, case, case_path, output, work, logger)
    try:
        return reproduction.run(case_pdf_paths(case, args.pdf, case_path.parent))
    except Exception as exc:
        message = clean_message(exc)
        logger.exception("unhandled orchestration failure")
        reproduction.result["execution"]["errors"].append({"step": "orchestration", "message": message})
        reproduction.add_uncertainty(message)
        return reproduction.finalize(failed=True)


if __name__ == "__main__":
    raise SystemExit(main())
