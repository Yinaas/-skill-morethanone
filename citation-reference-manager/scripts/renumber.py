#!/usr/bin/env python3
"""First-appearance renumbering and bidirectional body/list synchronization.

Rendered citations carry an HTML audit comment with stable entry IDs. Consequently,
running this module on its own editable Markdown output is also idempotent.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from common import json_dump
from format_refs import author_date_key, format_reference, render_citation
from manuscript import (TOKEN_RE, paragraphs_from_text, paragraphs_to_markdown,
                        split_reference_section, token_ids)

RENDERED_RE = re.compile(
    r"(?:<sup>\[[0-9,\-]+\]</sup>|\[[0-9,\-]+\]|\([^()\n]*?\)|（[^（）\n]*?）|(?:\[\^\d+\])+)"
    r"<!--cite:([A-Za-z0-9_|:.-]+)-->"
)
COMBINED_RE = re.compile(
    r"⟦cite:([^⟧]+)⟧|((?:<sup>\[[0-9,\-]+\]</sup>|\[[0-9,\-]+\]|\([^()\n]*?\)|（[^（）\n]*?）|(?:\[\^\d+\])+)<!--cite:([A-Za-z0-9_|:.-]+)-->)"
)


def groups_in_text(text: str) -> list[list[str]]:
    groups = []
    for match in COMBINED_RE.finditer(text):
        value = match.group(1) or match.group(3) or ""
        ids = [item.strip() for item in value.split("|") if item.strip()]
        if ids:
            groups.append(ids)
    return groups


def citation_order(paragraphs: list[dict[str, Any]], trailing: list[dict[str, Any]], aliases: dict[str, str],
                   valid_ids: set[str]) -> tuple[list[str], list[str]]:
    order, unresolved = [], []
    for para in paragraphs + trailing:
        for group in groups_in_text(para["text"]):
            for original_id in group:
                entry_id = aliases.get(original_id, original_id)
                if entry_id not in valid_ids:
                    unresolved.append(original_id)
                elif entry_id not in order:
                    order.append(entry_id)
    return order, list(dict.fromkeys(unresolved))


def replace_citations(text: str, numbers: dict[str, int], entries: dict[str, dict[str, Any]],
                      aliases: dict[str, str], config: dict[str, Any]) -> tuple[str, list[str], int, int]:
    unresolved, points, links = [], 0, 0

    def replacement(match: re.Match[str]) -> str:
        nonlocal points, links
        original = match.group(1) or match.group(3) or ""
        original_ids = [item.strip() for item in original.split("|") if item.strip()]
        ids = []
        for original_id in original_ids:
            entry_id = aliases.get(original_id, original_id)
            if entry_id not in entries:
                unresolved.append(original_id)
            elif entry_id not in ids:
                ids.append(entry_id)
        if not ids:
            return "⟦UNRESOLVED_CITATION:" + "|".join(original_ids) + "⟧"
        points += 1
        links += len(ids)
        visible = render_citation(ids, numbers, entries, config)
        return visible + "<!--cite:" + "|".join(ids) + "-->"

    result = COMBINED_RE.sub(replacement, text)
    return result, unresolved, points, links


def render_references(order: list[str], entries: dict[str, dict[str, Any]], config: dict[str, Any],
                      numbers: dict[str, int]) -> list[str]:
    style = config.get("reference_style", "gbt7714-2015")
    mode = config.get("citation_mode", "numeric")
    if mode == "author-date":
        ordered = sorted(order, key=lambda entry_id: author_date_key(entries[entry_id]))
    else:
        ordered = order
    lines = []
    for entry_id in ordered:
        formatted = format_reference(entries[entry_id], style, str(config.get("apa_version", "7")),
                                     int(config.get("max_authors_gbt", 3)))
        if mode == "numeric":
            lines.append(f"[{numbers[entry_id]}] {formatted}")
        elif mode == "footnote":
            lines.append(f"[^{numbers[entry_id]}]: {formatted}")
        else:
            lines.append(formatted + " <!--cite:" + entry_id + "-->")
    return lines


def renumber_document(body: list[dict[str, Any]], trailing: list[dict[str, Any]], entry_list: list[dict[str, Any]],
                      config: dict[str, Any], aliases: dict[str, str] | None = None) -> dict[str, Any]:
    aliases = aliases or {}
    entries = {entry["entry_id"]: entry for entry in entry_list}
    order, unresolved = citation_order(body, trailing, aliases, set(entries))
    numbers = {entry_id: index for index, entry_id in enumerate(order, 1)}
    new_body, total_points, total_links = [], 0, 0
    for source in body:
        text, missing, points, links = replace_citations(source["text"], numbers, entries, aliases, config)
        para = dict(source)
        para["text"] = text
        new_body.append(para)
        unresolved.extend(missing)
        total_points += points
        total_links += links
    new_trailing = []
    for source in trailing:
        text, missing, points, links = replace_citations(source["text"], numbers, entries, aliases, config)
        para = dict(source)
        para["text"] = text
        new_trailing.append(para)
        unresolved.extend(missing)
        total_points += points
        total_links += links
    references = render_references(order, entries, config, numbers)
    uncited = sorted(set(entries) - set(order))
    uncited_lines = [format_reference(entries[entry_id], config.get("reference_style", "gbt7714-2015"),
                                      str(config.get("apa_version", "7")), int(config.get("max_authors_gbt", 3)))
                     for entry_id in sorted(uncited, key=lambda value: author_date_key(entries[value]))]
    markdown = paragraphs_to_markdown(new_body, references, new_trailing)
    if config.get("mark_evidence_gaps", True):
        marker = config.get("evidence_marker", "〔证据待核：{claim_id}〕")
        markdown = re.sub(r"⟦gap:([^⟧]+)⟧", lambda match: marker.format(claim_id=match.group(1)), markdown)
    return {"manuscript": markdown, "references": references, "uncited_references": uncited_lines,
            "order": order, "numbers": numbers, "uncited_entry_ids": uncited,
            "unresolved_entry_ids": sorted(set(unresolved)),
            "coverage": {"citation_points": total_points, "citation_links": total_links,
                         "cited_entries": len(order), "uncited_entries": len(uncited),
                         "reference_items": len(references), "unresolved_citations": len(set(unresolved))}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manuscript", required=True, help="Editable Markdown with stable tokens or audited rendered citations")
    parser.add_argument("--library", required=True, help="JSON with entries")
    parser.add_argument("--output", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--config", required=True)
    args = parser.parse_args()
    text = Path(args.manuscript).read_text(encoding="utf-8")
    paragraphs = paragraphs_from_text(text, Path(args.manuscript).name)
    body, _, trailing = split_reference_section(paragraphs)
    payload = json.loads(Path(args.library).read_text(encoding="utf-8"))
    entries = payload if isinstance(payload, list) else payload.get("entries", [])
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    result = renumber_document(body, trailing, entries, config)
    Path(args.output).write_text(result["manuscript"], encoding="utf-8")
    json_dump(args.report, {key: value for key, value in result.items() if key != "manuscript"})
    return 0 if not result["unresolved_entry_ids"] else 2


if __name__ == "__main__":
    sys.exit(main())
