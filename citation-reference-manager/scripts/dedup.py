#!/usr/bin/env python3
"""Blocked multi-signal deduplication with deterministic, explainable decisions."""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any

from common import (author_key, compact_entry, json_dump, lexical_tokens, normalize_doi, normalize_title,
                    sha256_text, similarity, valid_doi)

RULES = json.loads((Path(__file__).resolve().parents[1] / "rules" / "dedup.json").read_text(encoding="utf-8"))


class UnionFind:
    def __init__(self, values: list[str]):
        self.parent = {value: value for value in values}

    def find(self, value: str) -> str:
        parent = self.parent[value]
        if parent != value:
            self.parent[value] = self.find(parent)
        return self.parent[value]

    def union(self, left: str, right: str) -> None:
        a, b = self.find(left), self.find(right)
        if a == b:
            return
        if b < a:
            a, b = b, a
        self.parent[b] = a


def pair_id(left: str, right: str) -> str:
    return "D" + sha256_text("|".join(sorted([left, right])))[:14]


def creators_compatible(left: dict[str, Any], right: dict[str, Any]) -> bool:
    a, b = author_key(left), author_key(right)
    return bool(a and b and a == b)


def year_compatible(left: dict[str, Any], right: dict[str, Any]) -> bool:
    return not left.get("year") or not right.get("year") or left["year"] == right["year"]


def related_records(left: dict[str, Any], right: dict[str, Any]) -> bool:
    left_doi, right_doi = normalize_doi(left.get("doi")), normalize_doi(right.get("doi"))
    left_related = {normalize_doi(value) for value in (left.get("related_dois") or []) + [left.get("preprint_doi", ""), left.get("published_doi", "")]}
    right_related = {normalize_doi(value) for value in (right.get("related_dois") or []) + [right.get("preprint_doi", ""), right.get("published_doi", "")]}
    left_related.discard("")
    right_related.discard("")
    return bool((left_doi and left_doi in right_related) or (right_doi and right_doi in left_related) or (left_related & right_related))


def compare_pair(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    left_title = left.get("title") or left.get("title_zh") or left.get("title_en") or ""
    right_title = right.get("title") or right.get("title_zh") or right.get("title_en") or ""
    title_score = similarity(left_title, right_title)
    exact_title = bool(normalize_title(left_title) and normalize_title(left_title) == normalize_title(right_title))
    same_creator = creators_compatible(left, right)
    compatible_year = year_compatible(left, right)
    left_doi, right_doi = normalize_doi(left.get("doi")), normalize_doi(right.get("doi"))
    both_dois = valid_doi(left_doi) and valid_doi(right_doi)
    explicit_relation = related_records(left, right)
    signals = [f"title_similarity={title_score:.3f}"]
    if same_creator:
        signals.append("first_creator_match")
    if left.get("year") or right.get("year"):
        signals.append("year_compatible" if compatible_year else "year_conflict")
    decision, reason = "kept_separate", "insufficient identity evidence"
    auto = False

    if both_dois and left_doi == right_doi:
        signals.append("doi_exact")
        decision, reason, auto = "auto_merged", "identical valid DOI", True
    elif left.get("arxiv_id") and right.get("arxiv_id") and str(left["arxiv_id"]).lower() == str(right["arxiv_id"]).lower():
        signals.append("arxiv_exact")
        decision, reason, auto = "auto_merged", "identical arXiv identifier", True
    elif both_dois and left_doi != right_doi and not explicit_relation:
        signals.append("doi_conflict")
        decision, reason = "kept_separate", "different valid DOIs and no explicit version relation"
    elif explicit_relation and same_creator and (title_score >= 0.55 or exact_title):
        signals.append("explicit_version_relation")
        decision, reason, auto = "auto_merged", "explicit preprint/publication relation, matching first creator and compatible title", True
    elif exact_title and same_creator and compatible_year:
        signals.extend(["normalized_title_exact", "year_match_or_missing"])
        if {left.get("type"), right.get("type")} == {"inproceedings", "article"} and not explicit_relation:
            decision, reason = "needs_review", "conference/journal versions require evidence that they are the same work"
        else:
            decision, reason, auto = "auto_merged", "normalized title, first creator and year agree", True
    elif title_score >= RULES["title_similarity_auto"] and same_creator and compatible_year and not (both_dois and left_doi != right_doi):
        decision, reason, auto = "auto_merged", "very high title similarity with creator/year agreement", True
    elif explicit_relation:
        signals.append("explicit_version_relation")
        decision, reason = "needs_review", "version relation exists but creator/title compatibility is inconclusive"
    elif left.get("language") != right.get("language") and same_creator and compatible_year:
        signals.append("cross_language_candidate")
        decision, reason = "needs_review", "cross-language titles require semantic identity adjudication"
    elif title_score >= RULES["title_similarity_review"] and (same_creator or compatible_year):
        decision, reason = "needs_review", "similar title but identity signals are incomplete or conflicting"
    elif same_creator and title_score < RULES["different_title_veto"]:
        signals.append("title_veto")
        decision, reason = "kept_separate", "same creator surname does not override different titles"
    elif not compatible_year and title_score < RULES["title_similarity_auto"]:
        signals.append("year_veto")
        decision, reason = "kept_separate", "year and title differences veto merging"
    return {"pair_id": pair_id(left["raw_id"], right["raw_id"]), "left_raw_id": left["raw_id"],
            "right_raw_id": right["raw_id"], "left": compact_entry(left, False), "right": compact_entry(right, False),
            "signals": signals, "decision": decision, "reason": reason, "auto": auto}


def candidate_pairs(entries: list[dict[str, Any]]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    blocks: dict[str, set[str]] = {}
    by_id = {entry["raw_id"]: entry for entry in entries}
    for entry in entries:
        title = entry.get("title") or ""
        keys = set()
        if entry.get("doi"):
            keys.add("doi:" + normalize_doi(entry["doi"]))
        if entry.get("arxiv_id"):
            keys.add("arxiv:" + str(entry["arxiv_id"]).lower())
        for related in entry.get("related_dois") or []:
            if normalize_doi(related):
                keys.add("doi:" + normalize_doi(related))
        if entry.get("year") and entry.get("container_title"):
            keys.add("year-container:" + str(entry["year"]) + ":" + normalize_title(entry["container_title"]))
        for token in lexical_tokens(title):
            if len(token) >= 4:
                keys.add("title-token:" + token)
        if normalize_title(title):
            keys.add("title:" + normalize_title(title))
        if author_key(entry):
            keys.add("creator:" + author_key(entry))
            if entry.get("year"):
                keys.add("creator-year:" + author_key(entry) + ":" + str(entry["year"]))
        for key in keys:
            blocks.setdefault(key, set()).add(entry["raw_id"])
    pairs: set[tuple[str, str]] = set()
    for members in blocks.values():
        ordered = sorted(members)
        if len(ordered) > 250:
            continue
        for index, left in enumerate(ordered):
            for right in ordered[index + 1:]:
                pairs.add((left, right))
    return [(by_id[left], by_id[right]) for left, right in sorted(pairs)[:RULES["candidate_limit"]]]


def completeness(entry: dict[str, Any]) -> tuple[int, int, str]:
    fields = ["title", "authors", "year", "container_title", "volume", "issue", "pages", "doi", "url", "abstract"]
    formal = 1 if entry.get("type") not in {"preprint", "misc"} else 0
    return formal, sum(bool(entry.get(field)) for field in fields), entry["raw_id"]


def merge_group(members: list[dict[str, Any]]) -> dict[str, Any]:
    ordered = sorted(members, key=lambda entry: (-completeness(entry)[0], -completeness(entry)[1], entry["raw_id"]))
    primary = copy.deepcopy(ordered[0])
    all_ids = sorted(entry["raw_id"] for entry in ordered)
    primary["entry_id"] = "ref_" + sha256_text("|".join(all_ids))[:16]
    primary["member_ids"] = all_ids
    primary["merge_conflicts"] = []
    primary["source_records"] = [{"raw_id": entry["raw_id"], "source_path": entry["source_path"],
                                  "source_record": entry["source_record"], "source_format": entry["source_format"]}
                                 for entry in ordered]
    for other in ordered[1:]:
        for field, value in other.items():
            if field in {"raw_id", "entry_id", "member_ids", "merge_conflicts", "raw_fields", "source_records"}:
                continue
            if field in {"related_dois", "notes", "keywords"}:
                primary[field] = list(dict.fromkeys((primary.get(field) or []) + (value or []))) if isinstance(value, list) else primary.get(field, [])
            elif field == "field_sources":
                combined = primary.get(field) or {}
                for name, locators in (value or {}).items():
                    combined.setdefault(name, []).extend(locators)
                primary[field] = combined
            elif not primary.get(field) and value:
                primary[field] = copy.deepcopy(value)
            elif field in {"title", "year", "container_title", "volume", "issue", "pages", "doi"} and value and primary.get(field) != value:
                primary["merge_conflicts"].append({"field": field, "kept": primary.get(field), "alternate": value,
                                                   "alternate_raw_id": other["raw_id"]})
        if other.get("title") and other["title"] != primary.get("title"):
            language = other.get("language", "en")
            alternate_field = "title_zh" if language == "zh" else "title_en"
            if not primary.get(alternate_field):
                primary[alternate_field] = other["title"]
    return primary


def deduplicate(entries: list[dict[str, Any]]) -> dict[str, Any]:
    ordered = sorted(entries, key=lambda entry: entry["raw_id"])
    decisions = [compare_pair(left, right) for left, right in candidate_pairs(ordered)]
    union = UnionFind([entry["raw_id"] for entry in ordered])
    for decision in decisions:
        if decision["decision"] == "auto_merged":
            union.union(decision["left_raw_id"], decision["right_raw_id"])
    groups: dict[str, list[dict[str, Any]]] = {}
    for entry in ordered:
        groups.setdefault(union.find(entry["raw_id"]), []).append(entry)
    canonical = [merge_group(groups[key]) for key in sorted(groups)]
    canonical.sort(key=lambda entry: entry["entry_id"])
    raw_to_entry = {raw_id: entry["entry_id"] for entry in canonical for raw_id in entry["member_ids"]}
    for decision in decisions:
        decision["left_entry_id"] = raw_to_entry[decision["left_raw_id"]]
        decision["right_entry_id"] = raw_to_entry[decision["right_raw_id"]]
        decision.pop("auto", None)
    review = [decision for decision in decisions if decision["decision"] == "needs_review"]
    return {"entries": canonical, "raw_to_entry": raw_to_entry, "decisions": decisions,
            "review_pairs": review, "counts": {"input": len(entries), "canonical": len(canonical),
            "auto_merge_pairs": sum(item["decision"] == "auto_merged" for item in decisions),
            "review_pairs": len(review), "kept_separate_pairs": sum(item["decision"] == "kept_separate" for item in decisions)}}


def merge_canonical_groups(entries: list[dict[str, Any]], accepted_pair_ids: set[str], review_pairs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Apply reviewed merges while deterministically remapping every old entry_id."""
    by_entry = {entry["entry_id"]: entry for entry in entries}
    union = UnionFind(sorted(by_entry))
    for pair in review_pairs:
        if pair["pair_id"] not in accepted_pair_ids:
            continue
        left, right = pair.get("left_entry_id"), pair.get("right_entry_id")
        if left in by_entry and right in by_entry and left != right:
            union.union(left, right)
    groups: dict[str, list[dict[str, Any]]] = {}
    for entry_id, entry in by_entry.items():
        groups.setdefault(union.find(entry_id), []).append(entry)
    output, aliases = [], {}
    for group_id in sorted(groups):
        members = groups[group_id]
        survivor = min(entry["entry_id"] for entry in members)
        if len(members) == 1:
            merged = members[0]
        else:
            # Rebuild from raw members to retain complete field provenance.
            raw_members = []
            for entry in members:
                raw = copy.deepcopy(entry)
                raw["raw_id"] = entry["member_ids"][0]
                raw_members.append(raw)
            merged = merge_group(raw_members)
            merged["entry_id"] = survivor
            merged["member_ids"] = sorted(set(value for entry in members for value in entry.get("member_ids", [])))
            merged["source_records"] = [record for entry in members for record in entry.get("source_records", [])]
        output.append(merged)
        for entry in members:
            aliases[entry["entry_id"]] = survivor
    output.sort(key=lambda entry: entry["entry_id"])
    return output, aliases


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    entries = payload if isinstance(payload, list) else payload.get("entries", [])
    result = deduplicate(entries)
    json_dump(args.output, result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
