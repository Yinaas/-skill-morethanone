#!/usr/bin/env python3
"""Shared deterministic models and helpers. Standard library only."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import unicodedata
from pathlib import Path
from typing import Any, Iterable

DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$", re.I)
SPACE_RE = re.compile(r"\s+")
PUNCT_RE = re.compile(r"[^\w\u3400-\u9fff]+", re.UNICODE)
ENTRY_FIELDS = [
    "raw_id", "entry_id", "citekey", "type", "title", "title_zh", "title_en",
    "authors", "year", "date", "container_title", "journal", "conference",
    "volume", "issue", "pages", "publisher", "place", "edition", "institution",
    "degree", "doi", "url", "arxiv_id", "isbn", "abstract", "keywords",
    "language", "access_date", "related_dois", "preprint_doi", "published_doi",
    "source_format", "source_path", "source_record", "raw_fields", "field_sources",
    "member_ids", "merge_conflicts", "notes",
]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def json_dump(path: str | Path, value: Any) -> None:
    """Atomically write stable UTF-8 JSON; never embed wall-clock time."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    fd, temporary = tempfile.mkstemp(prefix=target.name + ".", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
        os.replace(temporary, target)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def text_dump(path: str | Path, text: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    fd, temporary = tempfile.mkstemp(prefix=target.name + ".", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(normalized)
        os.replace(temporary, target)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def json_load(path: str | Path, default: Any = None) -> Any:
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return default


def normalize_doi(value: Any) -> str:
    if value is None:
        return ""
    doi = unicodedata.normalize("NFKC", str(value)).strip()
    doi = re.sub(r"^(?:doi\s*:\s*)", "", doi, flags=re.I)
    doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi, flags=re.I)
    doi = doi.strip().strip("<>[]{}().,;，。；")
    return doi.lower()


def valid_doi(value: Any) -> bool:
    doi = normalize_doi(value)
    return bool(DOI_RE.match(doi)) and not re.search(r"\s", doi)


def normalize_title(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    text = re.sub(r"\b(?:the|a|an)\b", " ", text)
    return PUNCT_RE.sub("", text)


def normalize_person(value: Any) -> str:
    return PUNCT_RE.sub("", unicodedata.normalize("NFKC", str(value or "")).casefold())


def detect_language(text: str) -> str:
    if re.search(r"[\u3400-\u9fff]", text or ""):
        return "zh"
    return "en"


def parse_authors(value: Any) -> list[dict[str, str]]:
    """Normalize BibTeX/RIS/EndNote author forms without guessing name order."""
    if value is None:
        return []
    raw_values: list[str]
    if isinstance(value, list):
        result: list[dict[str, str]] = []
        for item in value:
            if isinstance(item, dict):
                family = str(item.get("family", item.get("last", "")) or "").strip()
                given = str(item.get("given", item.get("first", "")) or "").strip()
                literal = str(item.get("literal", item.get("name", "")) or "").strip()
                if family or given or literal:
                    result.append({"family": family, "given": given, "literal": literal})
            else:
                result.extend(parse_authors(item))
        return result
    text = str(value).strip()
    if not text:
        return []
    if " and " in text.casefold():
        raw_values = re.split(r"\s+and\s+", text, flags=re.I)
    elif ";" in text:
        raw_values = text.split(";")
    elif re.search(r"[\u3400-\u9fff]", text) and re.search(r"[,，、]", text):
        raw_values = [part for part in re.split(r"[,，、]", text) if part.strip()]
    else:
        raw_values = [text]
    result = []
    for raw in raw_values:
        raw = SPACE_RE.sub(" ", raw.strip())
        if not raw:
            continue
        if "," in raw and not re.search(r"[\u3400-\u9fff]", raw):
            family, given = raw.split(",", 1)
            result.append({"family": family.strip(), "given": given.strip(), "literal": ""})
        elif re.search(r"[\u3400-\u9fff]", raw):
            result.append({"family": raw, "given": "", "literal": raw})
        else:
            parts = raw.split(" ")
            if len(parts) == 1:
                result.append({"family": parts[0], "given": "", "literal": ""})
            else:
                result.append({"family": parts[-1], "given": " ".join(parts[:-1]), "literal": ""})
    return result


def author_key(entry: dict[str, Any]) -> str:
    authors = entry.get("authors") or []
    if not authors:
        return ""
    first = authors[0]
    return normalize_person(first.get("family") or first.get("literal") or first.get("given"))


def make_raw_id(source_path: str, record_index: int, raw_fields: Any) -> str:
    basis = json.dumps([source_path, record_index, raw_fields], ensure_ascii=False, sort_keys=True, default=str)
    return "src_" + sha256_text(basis)[:16]


def blank_entry(source_path: str, record_index: int, source_format: str, raw_fields: Any) -> dict[str, Any]:
    entry = {field: "" for field in ENTRY_FIELDS}
    entry.update({
        "authors": [], "keywords": [], "related_dois": [], "raw_fields": raw_fields,
        "field_sources": {}, "member_ids": [], "merge_conflicts": [], "notes": [],
        "source_path": source_path, "source_record": record_index,
        "source_format": source_format,
    })
    entry["raw_id"] = make_raw_id(source_path, record_index, raw_fields)
    entry["entry_id"] = entry["raw_id"]
    return entry


def compact_entry(entry: dict[str, Any], include_abstract: bool = True) -> dict[str, Any]:
    keys = ["entry_id", "citekey", "type", "title", "title_zh", "title_en", "authors",
            "year", "container_title", "volume", "issue", "pages", "doi", "arxiv_id",
            "related_dois", "language", "source_path", "source_record", "member_ids"]
    value = {key: entry.get(key, [] if key in {"authors", "related_dois", "member_ids"} else "") for key in keys}
    if include_abstract:
        value["abstract"] = (entry.get("abstract") or "")[:4000]
        value["keywords"] = entry.get("keywords") or []
    return value


def lexical_tokens(text: str) -> set[str]:
    normalized = unicodedata.normalize("NFKC", text or "").casefold()
    tokens = set(re.findall(r"[a-z0-9]{2,}", normalized))
    for sequence in re.findall(r"[\u3400-\u9fff]+", normalized):
        tokens.add(sequence)
        tokens.update(sequence[index:index + 2] for index in range(max(0, len(sequence) - 1)))
    return tokens


def similarity(left: str, right: str) -> float:
    a, b = lexical_tokens(left), lexical_tokens(right)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def unique_preserving_order(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))


def error_record(code: str, message: str, path: str = "", action: str = "continue") -> dict[str, str]:
    return {"code": code, "message": message, "path": path, "action": action}
