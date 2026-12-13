#!/usr/bin/env python3
"""GB/T 7714-2015 and APA 6/7 renderers plus three in-text citation modes."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from common import json_dump, normalize_person

TYPE_MAP = json.loads((Path(__file__).resolve().parents[1] / "rules" / "type_map.json").read_text(encoding="utf-8"))["gbt"]


def initials(given: str, dots: bool = False) -> str:
    parts = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ]+", given or "")
    if dots:
        return " ".join((part[0].upper() + ".") for part in parts if part)
    return "".join(part[0].upper() for part in parts if part)


def display_name(author: dict[str, str], style: str = "gbt") -> str:
    literal = author.get("literal", "")
    family, given = author.get("family", ""), author.get("given", "")
    if re.search(r"[\u3400-\u9fff]", literal or family):
        return literal or (family + given)
    if style == "apa":
        return ", ".join(part for part in [family, initials(given, True)] if part) or literal
    return " ".join(part for part in [family.upper(), initials(given, False)] if part) or literal


def author_label(entry: dict[str, Any]) -> str:
    authors = entry.get("authors") or []
    if not authors:
        return "佚名" if entry.get("language") == "zh" else "Anonymous"
    if len(authors) == 1:
        return display_name(authors[0], "apa").split(",")[0]
    if len(authors) == 2:
        names = [display_name(author, "apa").split(",")[0] for author in authors]
        return "，".join(names) if entry.get("language") == "zh" else " & ".join(names)
    first = display_name(authors[0], "apa").split(",")[0]
    return first + (" 等" if entry.get("language") == "zh" else " et al.")


def gbt_authors(entry: dict[str, Any], maximum: int = 3) -> str:
    authors = entry.get("authors") or []
    chinese = entry.get("language") == "zh"
    separator = "，" if chinese else ", "
    names = [display_name(author, "gbt") for author in authors[:maximum]]
    result = separator.join(name for name in names if name)
    if len(authors) > maximum:
        result += separator + ("等" if chinese else "et al.")
    return result


def apa_authors(entry: dict[str, Any], version: str = "7") -> str:
    authors = entry.get("authors") or []
    if not authors:
        return ""
    names = [display_name(author, "apa") for author in authors]
    if version == "6" and len(names) > 7:
        return ", ".join(names[:6]) + ", … " + names[-1]
    if version == "7" and len(names) > 20:
        return ", ".join(names[:19]) + ", … " + names[-1]
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return names[0] + ", & " + names[1]
    return ", ".join(names[:-1]) + ", & " + names[-1]


def gbt_type(entry: dict[str, Any]) -> str:
    raw_type = str(entry.get("type", "misc") or "misc")
    return TYPE_MAP.get(raw_type, TYPE_MAP.get(raw_type.lower(), "EB/OL" if entry.get("url") else "Z"))


def join_parts(parts: list[str], chinese: bool) -> str:
    separator = "，" if chinese else ", "
    return separator.join(part.strip(" ,，。.") for part in parts if part and part.strip(" ,，."))


def format_gbt(entry: dict[str, Any], maximum_authors: int = 3) -> str:
    chinese = entry.get("language") == "zh"
    comma, period, colon = ("，", "。", "：") if chinese else (", ", ". ", ": ")
    authors = gbt_authors(entry, maximum_authors)
    title = entry.get("title") or entry.get("title_zh") or entry.get("title_en") or "[题名缺失]"
    kind, raw_type = gbt_type(entry), entry.get("type")
    author_suffix = (" " if authors.endswith(".") and not chinese else period) if authors else ""
    prefix = (authors + author_suffix if authors else "") + title + f"[{kind}]"
    year = str(entry.get("year") or "")
    volume, issue, pages = str(entry.get("volume") or ""), str(entry.get("issue") or ""), str(entry.get("pages") or "")
    container = entry.get("container_title") or entry.get("journal") or entry.get("conference") or ""
    body = ""
    if raw_type in {"article", "journal", "journal article"} or kind == "J":
        body = container
        publication = year
        if volume:
            publication += comma + volume + (f"({issue})" if issue else "")
        elif issue:
            publication += comma + f"({issue})"
        if pages:
            publication += colon + pages
        body = join_parts([body, publication], chinese)
    elif raw_type in {"inproceedings", "proceedings", "conference"} or kind == "C":
        body = ("//" + container if container else "")
        publication = join_parts([entry.get("place", ""), entry.get("publisher", ""), year], chinese)
        if pages:
            publication += colon + pages
        body = join_parts([body, publication], chinese)
    elif raw_type in {"phdthesis", "mastersthesis", "thesis"} or kind == "D":
        institution = entry.get("institution") or entry.get("publisher") or ""
        body = join_parts([entry.get("place", ""), institution, year], chinese)
    elif kind == "M" or raw_type == "inbook":
        body = join_parts([entry.get("place", ""), entry.get("publisher", ""), year], chinese)
        if pages:
            body += colon + pages
    else:
        body = join_parts([container, entry.get("place", ""), entry.get("publisher", ""), entry.get("date") or year], chinese)
    result = prefix + (period + body if body else "")
    if entry.get("access_date") and (entry.get("url") or kind == "EB/OL"):
        result += ("[" if not chinese else "［") + str(entry["access_date"]) + ("]" if not chinese else "］")
    if entry.get("url") and (kind == "EB/OL" or not entry.get("doi")):
        result += period + str(entry["url"])
    if entry.get("doi"):
        result += period + "DOI" + colon + str(entry["doi"])
    return result.strip() + ("" if result.endswith(("。", ".")) else period.strip() if not chinese else "。")


def sentence_case_hint(title: str) -> str:
    """Do not rewrite supplied capitalization: proper nouns and acronyms cannot be inferred safely."""
    return title.strip()


def format_apa(entry: dict[str, Any], version: str = "7") -> str:
    authors = apa_authors(entry, version)
    year = str(entry.get("year") or entry.get("date") or "n.d.")
    title = sentence_case_hint(entry.get("title") or entry.get("title_en") or entry.get("title_zh") or "[Title missing]")
    container = entry.get("container_title") or entry.get("journal") or ""
    volume, issue, pages = str(entry.get("volume") or ""), str(entry.get("issue") or ""), str(entry.get("pages") or "")
    prefix = (authors + " " if authors else "") + f"({year}). " + title
    raw_type = entry.get("type")
    if raw_type in {"article", "journal", "journal article", "article-journal", "article-magazine", "article-newspaper", "preprint"}:
        publication = ""
        if container:
            publication = f"*{container}*"
            if volume:
                publication += f", *{volume}*"
        elif volume:
            publication = f"*{volume}*"
        if issue:
            publication += f"({issue})"
        if pages:
            publication += (", " if publication else "") + pages
        result = prefix + (". " + publication if publication else "")
    elif raw_type in {"inproceedings", "proceedings", "conference", "paper-conference"}:
        result = prefix + f". In *{container}*" if container else prefix
        if pages:
            result += f" (pp. {pages})"
        if entry.get("publisher"):
            result += ". " + str(entry["publisher"])
    elif raw_type in {"phdthesis", "mastersthesis", "thesis"}:
        qualification = "Doctoral dissertation" if raw_type == "phdthesis" else "Master's thesis" if raw_type == "mastersthesis" else "Thesis"
        result = prefix + f" [{qualification}, {entry.get('institution', '')}]".replace(", ]", "]")
    else:
        result = prefix
        if entry.get("edition"):
            result += f" ({entry['edition']} ed.)"
        if version == "6" and entry.get("place"):
            result += ". " + str(entry["place"]) + (": " + str(entry["publisher"]) if entry.get("publisher") else "")
        elif entry.get("publisher"):
            result += ". " + str(entry["publisher"])
    if entry.get("doi"):
        result += ". " + ("https://doi.org/" if version == "7" else "https://doi.org/") + str(entry["doi"])
    elif entry.get("url"):
        result += ". " + str(entry["url"])
    return result.rstrip() + ("" if result.rstrip().endswith((".", "?", "!")) else ".")


def format_reference(entry: dict[str, Any], style: str = "gbt7714-2015", apa_version: str = "7",
                     maximum_authors: int = 3) -> str:
    if style.lower() in {"apa", "apa6", "apa7", "apa-6", "apa-7"}:
        version = apa_version or re.sub(r"\D", "", style) or "7"
        return format_apa(entry, version)
    return format_gbt(entry, maximum_authors)


def compress_numbers(numbers: list[int]) -> str:
    ordered = sorted(set(numbers))
    if not ordered:
        return ""
    groups, start, previous = [], ordered[0], ordered[0]
    for number in ordered[1:] + [None]:
        if number is not None and number == previous + 1:
            previous = number
            continue
        if previous - start >= 2:
            groups.append(f"{start}-{previous}")
        elif previous == start + 1:
            groups.extend([str(start), str(previous)])
        else:
            groups.append(str(start))
        if number is not None:
            start = previous = number
    return ",".join(groups)


def render_citation(entry_ids: list[str], numbers: dict[str, int], entries: dict[str, dict[str, Any]], config: dict[str, Any]) -> str:
    mode = config.get("citation_mode", "numeric")
    if mode == "numeric":
        marker = "[" + compress_numbers([numbers[entry_id] for entry_id in entry_ids]) + "]"
        return f"<sup>{marker}</sup>" if config.get("numeric_style") == "superscript" else marker
    if mode == "footnote":
        return "".join(f"[^{numbers[entry_id]}]" for entry_id in entry_ids)
    labels = []
    for entry_id in entry_ids:
        entry = entries[entry_id]
        labels.append(f"{author_label(entry)}, {entry.get('year') or 'n.d.'}")
    separator = "； " if any(entries[entry_id].get("language") == "zh" for entry_id in entry_ids) else "; "
    content = separator.join(labels)
    return f"（{content}）" if any(entries[entry_id].get("language") == "zh" for entry_id in entry_ids) else f"({content})"


def author_date_key(entry: dict[str, Any]) -> tuple[str, str, str]:
    authors = entry.get("authors") or []
    author = normalize_person((authors[0].get("family") or authors[0].get("literal")) if authors else "")
    return author, str(entry.get("year") or "9999"), str(entry.get("title") or "")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--style", default="gbt7714-2015")
    parser.add_argument("--apa-version", default="7")
    args = parser.parse_args()
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    entries = payload if isinstance(payload, list) else payload.get("entries", [])
    lines = [f"[{index}] {format_reference(entry, args.style, args.apa_version)}" for index, entry in enumerate(entries, 1)]
    Path(args.output).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
