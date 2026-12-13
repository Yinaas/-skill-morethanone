#!/usr/bin/env python3
"""Runtime input discovery based on actual content, with bounded path resolution."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from common import json_dump, normalize_doi, normalize_title, sha256_file, sha256_text
from manuscript import load_manuscript, paragraphs_from_text, read_pdf
from parse_library import detect_format, json_records, parse_library_file, parse_library_text

MANUSCRIPT_SUFFIXES = {".md", ".markdown", ".txt", ".tex", ".html", ".docx", ".pdf"}
LIBRARY_SUFFIXES = {".bib", ".bibtex", ".ris", ".enw", ".endnote", ".xml", ".json"}
MANUSCRIPT_KEYS = ("manuscript", "document", "draft", "article", "paper", "稿件", "正文")
LIBRARY_KEYS = ("library", "bibliography", "references", "citations", "bibtex", "endnote", "文献库")


def within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def collect_references(value: Any, prefix: str = "") -> list[tuple[str, str, Any]]:
    found = []
    if isinstance(value, dict):
        for key, item in value.items():
            found.extend(collect_references(item, f"{prefix}.{key}" if prefix else key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found.extend(collect_references(item, f"{prefix}[{index}]"))
    elif isinstance(value, str):
        found.append((prefix, "string", value))
    return found


def resolve_input_file(value: str, input_dir: Path) -> Path | None:
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = input_dir / candidate
    try:
        resolved = candidate.resolve()
    except OSError:
        return None
    return resolved if resolved.is_file() and within(resolved, input_dir) else None


def looks_like_library(text: str, suffix: str) -> bool:
    stripped = text.lstrip("\ufeff \t\r\n")
    if suffix.lower() == ".json" or stripped.startswith(("{", "[")):
        try:
            return bool(json_records(json.loads(stripped)))
        except (ValueError, json.JSONDecodeError):
            return False
    if suffix.lower() == ".xml" and not re.search(r"<(?:\w+:)?records?(?:\s|>)", stripped, re.I):
        return False
    try:
        return True
    except ValueError:
        return False


def structured_libraries(value: Any, prefix: str = "") -> list[tuple[str, Any]]:
    """Find actual in-case record arrays/objects, not merely library-like labels."""
    found = []
    if isinstance(value, dict):
        for key, item in value.items():
            path = f"{prefix}.{key}" if prefix else key
            if any(token.casefold() in key.casefold() for token in LIBRARY_KEYS) and isinstance(item, (list, dict)):
                try:
                    if json_records(item):
                        found.append((path, item))
                        continue
                except ValueError:
                    pass
            found.extend(structured_libraries(item, path))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found.extend(structured_libraries(item, f"{prefix}[{index}]"))
    return found


def discover(input_dir: str | Path, work_dir: str | Path, case: dict[str, Any]) -> dict[str, Any]:
    root, work = Path(input_dir).resolve(), Path(work_dir)
    errors, uncertainty = [], []
    all_files = sorted(path for path in root.rglob("*") if path.is_file() and not path.is_symlink())
    input_files = [{"path": str(path.relative_to(root)), "sha256": sha256_file(path), "role": "pending"}
                    for path in all_files]
    file_roles = {item["path"]: item for item in input_files}
    explicit_manuscripts: list[Path] = []
    explicit_libraries: list[Path] = []
    embedded_manuscripts: list[tuple[str, str]] = []
    embedded_libraries: list[tuple[str, str]] = []
    for key, _, value in collect_references(case):
        lower = key.casefold()
        is_manuscript = any(token.casefold() in lower for token in MANUSCRIPT_KEYS)
        is_library = any(token.casefold() in lower for token in LIBRARY_KEYS)
        if not (is_manuscript or is_library):
            continue
        resolved = resolve_input_file(value, root)
        if resolved:
            if is_manuscript:
                explicit_manuscripts.append(resolved)
            if is_library:
                explicit_libraries.append(resolved)
        elif "\n" in value and len(value.strip()) > 20:
            if is_library:
                embedded_libraries.append((key, value))
            elif is_manuscript:
                embedded_manuscripts.append((key, value))
    for index, (key, text) in enumerate(embedded_manuscripts, 1):
        target = work / "embedded" / f"manuscript_{index}.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        explicit_manuscripts.append(target)
        input_files.append({"path": f"case.json#{key}", "sha256": sha256_text(text), "role": "manuscript_embedded"})
    raw_entries = []
    for key, value in structured_libraries(case):
        entries, problems = parse_library_text(json.dumps(value, ensure_ascii=False), f"case.json#{key}", ".json")
        raw_entries.extend(entries)
        errors.extend(problems)
    for index, (key, text) in enumerate(embedded_libraries, 1):
        entries, problems = parse_library_text(text, f"case.json#{key}", ".json" if text.lstrip().startswith(("{", "[")) else "")
        raw_entries.extend(entries)
        errors.extend(problems)
    for path in explicit_libraries:
        if path in explicit_manuscripts:
            continue
        entries, problems = parse_library_file(path, str(path.relative_to(root)))
        raw_entries.extend(entries)
        errors.extend(problems)
        file_roles.get(str(path.relative_to(root)), {}).update({"role": "library"})
    library_paths = {path.resolve() for path in explicit_libraries}
    for path in all_files:
        if path.name in {"case.json", "task.md"} or path in explicit_manuscripts or path in library_paths:
            continue
        if path.suffix.lower() in LIBRARY_SUFFIXES:
            try:
                text = path.read_text(encoding="utf-8-sig")
            except (UnicodeDecodeError, OSError) as exc:
                errors.append({"code": "FILE_UNREADABLE", "message": str(exc), "path": str(path.relative_to(root)), "action": "skip_file"})
                continue
            if looks_like_library(text, path.suffix):
                entries, problems = parse_library_text(text, str(path.relative_to(root)), path.suffix)
                raw_entries.extend(entries)
                errors.extend(problems)
                library_paths.add(path.resolve())
                file_roles.get(str(path.relative_to(root)), {}).update({"role": "library"})
    manuscript_path: Path | None = None
    unique_explicit = list(dict.fromkeys(path.resolve() for path in explicit_manuscripts))
    if len(unique_explicit) == 1:
        manuscript_path = unique_explicit[0]
    elif len(unique_explicit) > 1:
        errors.append({"code": "MANUSCRIPT_AMBIGUOUS", "message": "multiple case fields identify manuscripts", "path": "", "action": "select_none"})
        uncertainty.append({"code": "MANUSCRIPT_AMBIGUOUS", "message": "multiple explicit manuscripts require task-level selection", "candidates": [str(path) for path in unique_explicit]})
    else:
        candidates = []
        for path in all_files:
            if path.name in {"case.json", "task.md"} or path.resolve() in library_paths or path.suffix.lower() not in MANUSCRIPT_SUFFIXES:
                continue
            if path.suffix.lower() in {".txt", ".md", ".markdown", ".tex", ".html"}:
                try:
                    text = path.read_text(encoding="utf-8-sig")
                except (UnicodeDecodeError, OSError):
                    continue
                if looks_like_library(text, path.suffix):
                    continue
                score = len(re.findall(r"[。！？.!?](?:\s|$)", text)) + len(re.findall(r"\n\s*\n", text))
                candidates.append((score, str(path), path))
            else:
                candidates.append((1, str(path), path))
        candidates.sort(key=lambda item: (-item[0], item[1]))
        if len(candidates) == 1:
            manuscript_path = candidates[0][2]
        elif candidates and candidates[0][2].suffix.lower() != ".pdf" and candidates[0][0] > candidates[1][0]:
            manuscript_path = candidates[0][2]
            uncertainty.append({"code": "MANUSCRIPT_INFERRED_FROM_CONTENT", "message": "selected the candidate with the strongest prose structure; verify role", "path": str(manuscript_path.relative_to(root))})
        elif candidates:
            errors.append({"code": "MANUSCRIPT_AMBIGUOUS", "message": "multiple plausible manuscripts and no explicit case role", "path": "", "action": "select_none"})
    manuscript, manuscript_source = {}, ""
    if manuscript_path:
        manuscript_source = str(manuscript_path.relative_to(root)) if within(manuscript_path, root) else f"case.json#embedded_manuscript"
        manuscript, problems = load_manuscript(manuscript_path, manuscript_source)
        errors.extend(problems)
        file_roles.get(manuscript_source, {}).update({"role": "manuscript"})
    elif not any(error["code"] == "MANUSCRIPT_AMBIGUOUS" for error in errors):
        errors.append({"code": "MANUSCRIPT_MISSING", "message": "no readable manuscript found", "path": "", "action": "partial_result"})
    if not raw_entries:
        errors.append({"code": "LIBRARY_EMPTY", "message": "no parseable library records found", "path": "", "action": "partial_result"})
    reference_pdfs = []
    for path in all_files:
        if path.suffix.lower() == ".pdf" and (not manuscript_path or path.resolve() != manuscript_path.resolve()):
            try:
                paragraphs = read_pdf(path, str(path.relative_to(root)))
                reference_pdfs.append({"source_path": str(path.relative_to(root)), "sha256": sha256_file(path), "paragraphs": paragraphs})
                file_roles.get(str(path.relative_to(root)), {}).update({"role": "reference_fulltext"})
            except (ValueError, OSError, UnicodeDecodeError, subprocess.TimeoutExpired) as exc:
                errors.append({"code": "REFERENCE_PDF_READ_ERROR", "message": str(exc), "path": str(path.relative_to(root)), "action": "metadata_only"})
    for item in input_files:
        if item["role"] == "pending":
            item["role"] = "supplementary_material"
    return {"manuscript": manuscript, "entries": raw_entries, "input_files": input_files,
            "reference_pdfs": reference_pdfs, "errors": errors, "uncertainty": uncertainty}


def match_fulltexts(reference_pdfs: list[dict[str, Any]], entries: list[dict[str, Any]]) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    matched: dict[str, list[dict[str, Any]]] = {}
    audits = []
    for pdf in reference_pdfs:
        initial = "\n".join(item["text"] for item in pdf["paragraphs"][:8])
        normalized_initial = normalize_title(initial)
        candidates = []
        for entry in entries:
            signals = []
            if entry.get("doi") and normalize_doi(entry["doi"]) in normalize_doi(initial):
                signals.append("doi_in_pdf")
            title = entry.get("title", "")
            if title and normalize_title(title) and normalize_title(title) in normalized_initial:
                signals.append("title_in_pdf")
            if signals:
                candidates.append((entry["entry_id"], signals))
        if len(candidates) == 1:
            entry_id, signals = candidates[0]
            matched.setdefault(entry_id, []).append(pdf)
            audits.append({"source_path": pdf["source_path"], "entry_id": entry_id, "signals": signals, "status": "matched"})
        else:
            audits.append({"source_path": pdf["source_path"], "candidate_entry_ids": [value[0] for value in candidates],
                           "status": "ambiguous" if candidates else "unmatched"})
    return matched, audits
