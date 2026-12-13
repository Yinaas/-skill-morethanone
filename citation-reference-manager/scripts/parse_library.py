#!/usr/bin/env python3
"""Content-sniffing BibTeX/RIS/EndNote/CNKI/JSON parser with provenance."""
from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from common import (blank_entry, detect_language, json_dump, normalize_doi, parse_authors,
                    sha256_text, unique_preserving_order)

RULES = Path(__file__).resolve().parents[1] / "rules"
FIELD_MAP = json.loads((RULES / "field_map.json").read_text(encoding="utf-8"))
TYPE_MAP = json.loads((RULES / "type_map.json").read_text(encoding="utf-8"))


def clean_tex(value: Any) -> str:
    text = str(value or "").strip()
    text = re.sub(r"\\(?:text)?(?:bf|it|emph|rm|sc|tt)\s*\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"\\[&_#$%]", lambda m: m.group(0)[1:], text)
    text = text.replace("{", "").replace("}", "").replace("~", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def split_top_level(text: str, delimiter: str = ",") -> list[str]:
    parts, start, depth, quoted = [], 0, 0, False
    escaped = False
    for index, char in enumerate(text):
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
        elif char == '"' and depth == 0:
            quoted = not quoted
        elif not quoted and char == "{":
            depth += 1
        elif not quoted and char == "}":
            depth = max(0, depth - 1)
        elif not quoted and depth == 0 and char == delimiter:
            parts.append(text[start:index])
            start = index + 1
    parts.append(text[start:])
    return parts


def parse_bibtex(text: str) -> list[tuple[str, dict[str, Any]]]:
    records, cursor = [], 0
    while True:
        match = re.search(r"@(\w+)\s*[{(]", text[cursor:], flags=re.I)
        if not match:
            break
        kind = match.group(1).lower()
        opening = cursor + match.end() - 1
        close_char = "}" if text[opening] == "{" else ")"
        open_char = text[opening]
        depth, quoted, escaped, end = 0, False, False, -1
        for index in range(opening, len(text)):
            char = text[index]
            if escaped:
                escaped = False
                continue
            if char == "\\":
                escaped = True
            elif char == '"' and depth == 1:
                quoted = not quoted
            elif not quoted and char == open_char:
                depth += 1
            elif not quoted and char == close_char:
                depth -= 1
                if depth == 0:
                    end = index
                    break
        if end < 0:
            raise ValueError(f"unclosed BibTeX entry at character {cursor + match.start()}")
        body = text[opening + 1:end]
        cursor = end + 1
        if kind in {"comment", "preamble", "string"}:
            continue
        chunks = split_top_level(body)
        citekey = chunks[0].strip()
        raw: dict[str, Any] = {"@type": kind, "citekey": citekey}
        for chunk in chunks[1:]:
            if "=" not in chunk:
                continue
            key, value = chunk.split("=", 1)
            raw[key.strip().lower()] = clean_tex(value.strip().strip(","))
        records.append((kind, raw))
    return records


def parse_tagged(text: str, flavor: str) -> list[tuple[str, dict[str, Any]]]:
    if flavor == "ris":
        start_re = re.compile(r"^TY\s+-\s*(.*)$")
        line_re = re.compile(r"^([A-Z][A-Z0-9])\s+-\s?(.*)$")
        end_tag = "ER"
        default_type = "misc"
    elif flavor == "endnote":
        start_re = re.compile(r"^%0\s+(.*)$")
        line_re = re.compile(r"^(%[0-9A-Z@])\s+(.*)$")
        end_tag = ""
        default_type = "misc"
    else:
        start_re = re.compile(r"^RT\s+(.*)$", re.I)
        line_re = re.compile(r"^([A-Z][A-Z0-9])\s+(.*)$")
        end_tag = "ER"
        default_type = "misc"
    records: list[tuple[str, dict[str, Any]]] = []
    raw: dict[str, Any] | None = None
    current: str | None = None
    record_type = default_type
    for original in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = original.rstrip()
        start = start_re.match(line)
        if start:
            if raw is not None:
                records.append((record_type, raw))
            record_type = start.group(1).strip() or default_type
            raw = {"@type": record_type}
            current = None
            continue
        if raw is None:
            continue
        if flavor == "cnki" and line.strip().upper() == "ER":
            records.append((record_type, raw))
            raw, current = None, None
            continue
        field = line_re.match(line)
        if field:
            tag, value = field.group(1).upper(), field.group(2).strip()
            if tag == end_tag:
                records.append((record_type, raw))
                raw, current = None, None
                continue
            current = tag
            if tag in raw:
                if not isinstance(raw[tag], list):
                    raw[tag] = [raw[tag]]
                raw[tag].append(value)
            else:
                raw[tag] = value
        elif current and line.strip():
            addition = line.strip()
            if isinstance(raw[current], list):
                raw[current][-1] += " " + addition
            else:
                raw[current] += " " + addition
        elif not line.strip() and flavor == "endnote":
            records.append((record_type, raw))
            raw, current = None, None
    if raw is not None:
        records.append((record_type, raw))
    return records


def xml_text(node: ET.Element | None) -> str:
    if node is None:
        return ""
    return " ".join("".join(node.itertext()).split())


def parse_endnote_xml(text: str) -> list[tuple[str, dict[str, Any]]]:
    root = ET.fromstring(text)
    for element in root.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]
    nodes = [node for node in root.iter() if node.tag == "record"]
    records = []
    for node in nodes:
        def find(path: str) -> str:
            return xml_text(node.find(path))
        raw: dict[str, Any] = {}
        ref_type = node.find("ref-type")
        raw["@type"] = ref_type.attrib.get("name", "Generic") if ref_type is not None else "Generic"
        values = {
            "%T": find("titles/title"), "%J": find("titles/secondary-title") or find("periodical/full-title"),
            "%D": find("dates/year"), "%V": find("volume"), "%N": find("number"),
            "%P": find("pages"), "%I": find("publisher"), "%R": find("electronic-resource-num"),
            "%U": find("urls/related-urls/url"), "%@": find("isbn"), "%X": find("abstract"),
            "%G": find("language"),
        }
        authors = [xml_text(author) for author in node.findall("contributors/authors/author")]
        keywords = [xml_text(keyword) for keyword in node.findall("keywords/keyword")]
        if authors:
            raw["%A"] = authors
        if keywords:
            raw["%K"] = keywords
        raw.update({key: value for key, value in values.items() if value})
        records.append((raw["@type"], raw))
    return records


def json_records(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if not isinstance(value, dict):
        raise ValueError("JSON library must be an object or array")
    for key in ("references", "entries", "items", "bibliography", "records"):
        if isinstance(value.get(key), list):
            return [item for item in value[key] if isinstance(item, dict)]
    if "title" in value or "DOI" in value or "doi" in value:
        return [value]
    raise ValueError("no reference records found in JSON object")


def detect_format(text: str, suffix: str = "") -> str:
    stripped = text.lstrip("\ufeff\x00 \t\r\n")
    if stripped.startswith("{") or stripped.startswith("["):
        return "json"
    if re.search(r"<(?:\w+:)?xml(?:\s|>)", stripped[:500], re.I) and re.search(r"<(?:\w+:)?records(?:\s|>)", stripped, re.I):
        return "endnote_xml"
    if re.search(r"@\w+\s*[{(]", stripped):
        return "bibtex"
    if re.search(r"(?m)^TY\s+-", stripped):
        return "ris"
    if re.search(r"(?m)^%0\s+", stripped):
        return "endnote"
    if re.search(r"(?m)^RT\s+", stripped) and re.search(r"(?m)^(?:T1|A1)\s+", stripped):
        return "cnki"
    suffix = suffix.lower()
    if suffix in {".bib", ".bibtex"}:
        return "bibtex"
    if suffix == ".ris":
        return "ris"
    if suffix in {".enw", ".endnote"}:
        return "endnote"
    if suffix == ".xml":
        return "endnote_xml"
    if suffix == ".json":
        return "json"
    raise ValueError("unrecognized library content; supported: BibTeX, RIS, EndNote tagged/XML, CNKI tagged, JSON")


def assign_field(entry: dict[str, Any], field: str, value: Any, source: str) -> None:
    if value is None or value == "" or value == []:
        return
    if field in {"authors", "editors"}:
        authors = parse_authors(value)
        if field == "authors":
            entry["authors"].extend(authors)
        else:
            entry.setdefault("editors", []).extend(authors)
    elif field in {"keywords", "related_dois", "notes"}:
        values = value if isinstance(value, list) else re.split(r"[,;，；]", str(value))
        cleaned = []
        for item in values:
            item = clean_tex(item)
            if field == "related_dois":
                item = normalize_doi(item)
            if item:
                cleaned.append(item)
        entry[field] = unique_preserving_order((entry.get(field) or []) + cleaned)
    elif field in {"start_page", "end_page"}:
        entry[field] = clean_tex(value)
    elif field in {"title", "title_zh", "title_en"}:
        cleaned = clean_tex(value)
        if not cleaned:
            return
        if field == "title" and entry.get("title") and clean_tex(entry["title"]) != cleaned:
            old_lang, new_lang = detect_language(entry["title"]), detect_language(cleaned)
            if old_lang != new_lang:
                entry["title_zh" if new_lang == "zh" else "title_en"] = cleaned
            else:
                entry.setdefault("notes", []).append("alternate title: " + cleaned)
        else:
            entry[field] = cleaned
            if field == "title":
                entry["title_zh" if detect_language(cleaned) == "zh" else "title_en"] = cleaned
    else:
        cleaned = clean_tex(value) if not isinstance(value, (dict, list)) else value
        if field == "doi":
            cleaned = normalize_doi(cleaned)
        if field == "arxiv_id":
            cleaned = re.sub(r"^(?:arxiv:)", "", str(cleaned), flags=re.I).strip()
        entry[field] = cleaned
    entry.setdefault("field_sources", {}).setdefault(field, []).append(source)


def normalize_record(raw: dict[str, Any], source_path: str, index: int, source_format: str) -> dict[str, Any]:
    entry = blank_entry(source_path, index, source_format, raw)
    mapping_key = "endnote" if source_format == "endnote_xml" else source_format
    mapping = FIELD_MAP[mapping_key]
    raw_type = str(raw.get("@type", raw.get("type", "misc")) or "misc")
    if source_format == "json":
        issued = raw.get("issued")
        if isinstance(issued, dict) and issued.get("date-parts"):
            try:
                raw["date"] = "-".join(str(part) for part in issued["date-parts"][0])
            except (TypeError, IndexError):
                pass
    for original_key, value in raw.items():
        if original_key in {"@type", "type", "citekey"}:
            continue
        key = original_key if source_format == "json" else original_key.lower() if source_format == "bibtex" else original_key.upper()
        field = mapping.get(key)
        if field:
            assign_field(entry, field, value, f"{source_path}#record={index};field={original_key}")
    entry["citekey"] = clean_tex(raw.get("citekey", raw.get("id", "")))
    if source_format == "ris":
        entry["type"] = TYPE_MAP["ris"].get(raw_type.upper(), "misc")
    elif source_format in {"endnote", "endnote_xml"}:
        entry["type"] = TYPE_MAP["endnote"].get(raw_type, TYPE_MAP["endnote"].get(raw_type.title(), "misc"))
    elif source_format == "cnki":
        entry["type"] = TYPE_MAP["ris"].get(raw_type.upper(), "article" if raw_type.lower() == "journal article" else "misc")
    else:
        entry["type"] = raw_type.lower().replace(" ", "") if raw_type.lower() in {"phdthesis", "mastersthesis"} else raw_type.lower()
    if entry.get("start_page") or entry.get("end_page"):
        entry["pages"] = "-".join(filter(None, [entry.get("start_page", ""), entry.get("end_page", "")]))
    entry["pages"] = str(entry.get("pages", "")).replace("--", "-")
    if not entry.get("year"):
        match = re.search(r"(?:19|20|21)\d{2}", str(entry.get("date", "")))
        entry["year"] = match.group(0) if match else ""
    if not entry.get("journal"):
        entry["journal"] = entry.get("container_title", "")
    if entry["type"] in {"inproceedings", "proceedings"}:
        entry["conference"] = entry.get("container_title", "")
    if entry["type"] in {"phdthesis", "mastersthesis", "thesis"}:
        entry["degree"] = "PhD" if entry["type"] == "phdthesis" else "Master" if entry["type"] == "mastersthesis" else ""
    if not entry.get("language"):
        entry["language"] = detect_language(entry.get("title", ""))
    if entry.get("doi"):
        entry["doi"] = normalize_doi(entry["doi"])
    entry["member_ids"] = [entry["raw_id"]]
    return entry


def parse_library_text(text: str, source_path: str, suffix: str = "") -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    errors: list[dict[str, str]] = []
    try:
        source_format = detect_format(text, suffix)
        if source_format == "bibtex":
            records = parse_bibtex(text)
        elif source_format in {"ris", "endnote", "cnki"}:
            records = parse_tagged(text, source_format)
        elif source_format == "endnote_xml":
            records = parse_endnote_xml(text)
        else:
            records = [(str(item.get("type", "misc")), item) for item in json_records(json.loads(text))]
        if not records:
            return [], [{"code": "EMPTY_LIBRARY", "message": "no records detected", "path": source_path, "action": "skip"}]
        entries = [normalize_record(raw, source_path, index, source_format) for index, (_, raw) in enumerate(records, 1)]
        return entries, errors
    except (ValueError, ET.ParseError, json.JSONDecodeError) as exc:
        return [], [{"code": "LIBRARY_PARSE_ERROR", "message": str(exc), "path": source_path, "action": "skip_file"}]


def parse_library_file(path: str | Path, source_path: str | None = None) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    target = Path(path)
    label = source_path or target.name
    try:
        text = target.read_text(encoding="utf-8-sig")
    except (UnicodeDecodeError, OSError) as exc:
        return [], [{"code": "FILE_UNREADABLE", "message": str(exc), "path": label, "action": "skip_file"}]
    return parse_library_text(text, label, target.suffix)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    entries, errors = [], []
    for item in args.inputs:
        parsed, problems = parse_library_file(item)
        entries.extend(parsed)
        errors.extend(problems)
    json_dump(args.output, {"entries": entries, "errors": errors, "count": len(entries)})
    return 0 if entries else 2


if __name__ == "__main__":
    sys.exit(main())
