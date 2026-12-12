#!/usr/bin/env python3
"""Verify evidence by normalized literal substring matching and recompute locators.

Quotes are never rewritten to force a match. Matching uses Unicode NFC and runs
of whitespace collapsed to one space; offsets are zero-based [start,end) in the
normalized verification corpus. Failures are queued for agent reselection.
"""
from __future__ import annotations

import argparse
import bisect
import json
import sys
from pathlib import Path
from typing import Any

from pipeline_common import (
    ensure_evidence, normalize_text, read_jsonl, utc_now, write_json, write_jsonl,
)


def normalized_paragraphs(corpus: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Recompute paragraph offsets rather than trusting evidence-provided offsets."""
    result = []
    cursor = 0
    for source in rows:
        row = dict(source)
        text = normalize_text(row.get("text"))
        if not text:
            continue
        index = corpus.find(text, max(0, cursor - 2))
        if index < 0:
            index = corpus.find(text)
        if index < 0:
            # Keep an unlocatable row explicit; no invented offset is assigned.
            row["char_start"] = None
            row["char_end"] = None
        else:
            row["char_start"] = index
            row["char_end"] = index + len(text)
            cursor = index + len(text)
        row["text"] = text
        source_sentence_ids = [s.get("sentence_id") for s in source.get("sentences", [])]
        row["sentences"] = []
        # Recompute sentence offsets on the normalized paragraph itself while
        # preserving the case/page-based IDs assigned during PDF extraction.
        import re
        number = 0
        for match in re.finditer(r".*?(?:[.!?。！？]+(?:\s+|$)|$)", text):
            piece = match.group(0)
            if not piece.strip():
                continue
            lead = len(piece) - len(piece.lstrip())
            trail = len(piece) - len(piece.rstrip())
            start, end = match.start() + lead, match.end() - trail
            if end <= start:
                continue
            number += 1
            row["sentences"].append({
                "sentence_id": (source_sentence_ids[number - 1]
                                if number <= len(source_sentence_ids) and source_sentence_ids[number - 1]
                                else f"{row['paragraph_id']}-s{number:02d}"),
                "text": text[start:end],
                "char_start": (row["char_start"] + start) if row["char_start"] is not None else None,
                "char_end": (row["char_start"] + end) if row["char_start"] is not None else None,
            })
        result.append(row)
    return result


def all_occurrences(haystack: str, needle: str) -> list[int]:
    starts = []
    position = haystack.find(needle)
    while position >= 0:
        starts.append(position)
        position = haystack.find(needle, position + 1)
    return starts


def paragraph_at(paragraphs: list[dict[str, Any]], start: int, end: int) -> dict[str, Any] | None:
    for para in paragraphs:
        if para.get("char_start") is not None and para["char_start"] <= start and end <= para["char_end"]:
            return para
    return None


def recompute_locator(quote: str, original: dict[str, Any], corpus: str,
                      paragraphs: list[dict[str, Any]]) -> tuple[dict[str, Any], bool, str | None, int]:
    normalized_quote = normalize_text(quote)
    locator = dict(original)
    if not normalized_quote:
        return locator, False, "EVIDENCE_NOT_VERBATIM", 0
    occurrences = all_occurrences(corpus, normalized_quote)
    candidates = []
    for start in occurrences:
        para = paragraph_at(paragraphs, start, start + len(normalized_quote))
        if para is not None:
            candidates.append((start, para))
    if not candidates:
        return locator, False, "EVIDENCE_NOT_VERBATIM", 0

    # Original hints only disambiguate repeated exact quotes; returned locations
    # are always recomputed from actual source text, never copied from the agent.
    hint_para = original.get("paragraph_id")
    hint_page = original.get("page")
    candidates.sort(key=lambda item: (
        0 if hint_para and item[1].get("paragraph_id") == hint_para else 1,
        0 if hint_page is not None and item[1].get("page") == hint_page else 1,
        item[0], str(item[1].get("paragraph_id")),
    ))
    start, para = candidates[0]
    end = start + len(normalized_quote)
    sentence_id = None
    for sentence in para.get("sentences", []):
        if sentence.get("char_start") is not None and sentence["char_start"] <= start and end <= sentence["char_end"]:
            sentence_id = sentence["sentence_id"]
            break
        if sentence.get("char_start") is not None and sentence["char_start"] < end and start < sentence["char_end"]:
            # Quote spans sentences; identify the first overlapping sentence.
            sentence_id = sentence["sentence_id"]
            break
    locator.update({
        "page": para.get("page"), "section": para.get("section"),
        "paragraph_id": para.get("paragraph_id"), "sentence_id": sentence_id,
        "char_start": start, "char_end": end,
        # figure/table IDs are IDs of detected caption/image artifacts, not offsets.
        "figure_id": original.get("figure_id"), "table_id": original.get("table_id"),
    })
    return locator, True, None, len(candidates)


def verify(assertions: list[dict[str, Any]], corpus_raw: str,
           paragraph_rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    corpus = normalize_text(corpus_raw)
    paragraphs = normalized_paragraphs(corpus, paragraph_rows)
    output = []
    retry: list[dict[str, Any]] = []
    report_rows = []
    total = verified_count = 0

    for original_np in assertions:
        np = dict(original_np)
        evidence_rows = [ensure_evidence(e) for e in original_np.get("evidence", [])]
        new_evidence = []
        failed = 0
        this_verified = 0
        for index, evidence in enumerate(evidence_rows):
            total += 1
            locator, ok, reason, occurrence_count = recompute_locator(
                evidence["quote"], evidence["locator"], corpus, paragraphs)
            evidence["locator"] = locator
            evidence["verified"] = ok
            evidence["verification_status"] = "success" if ok else "partial"
            evidence["status_reason"] = None if ok else reason
            if ok:
                verified_count += 1
                this_verified += 1
            else:
                failed += 1
                retry.append({
                    "assertion_id": original_np.get("id"), "evidence_index": index,
                    "reason": reason, "original_quote": evidence["quote"],
                    "suggested_action": "AGENT_RESELECT_EXACT_QUOTE",
                })
            new_evidence.append(evidence)
            report_rows.append({
                "assertion_id": original_np.get("id"), "evidence_index": index,
                "verified": ok, "reason": reason, "candidate_count": occurrence_count,
                "locator": locator, "quote_sha256": __import__("hashlib").sha256(
                    normalize_text(evidence["quote"]).encode("utf-8")).hexdigest(),
            })
        np["evidence"] = new_evidence
        if not evidence_rows:
            np["status"] = "partial"
            np["status_reason"] = "EVIDENCE_NOT_FOUND"
            retry.append({"assertion_id": original_np.get("id"), "evidence_index": None,
                          "reason": "EVIDENCE_NOT_FOUND", "original_quote": None,
                          "suggested_action": "AGENT_PROVIDE_EXACT_QUOTE"})
        elif failed:
            np["status"] = "partial"
            np["status_reason"] = "EVIDENCE_NOT_VERBATIM"
        elif original_np.get("status") in ("refused", "cannot_determine"):
            # Evidence verification cannot override an explicit epistemic refusal.
            pass
        elif original_np.get("status") == "partial" and original_np.get("status_reason") not in (
                None, "", "EVIDENCE_NOT_FOUND"):
            pass
        else:
            np["status"] = "success"
            np["status_reason"] = None
        output.append(np)

    ratio = verified_count / total if total else 0.0
    report = {
        "status": "success" if total and verified_count == total else ("cannot_determine" if total == 0 else "partial"),
        "verified_quote_ratio": ratio, "total_quotes": total, "verified_quotes": verified_count,
        "failed_quotes": total - verified_count, "retry_count": len(retry),
        "normalization": "Unicode NFC + whitespace runs collapsed to one space",
        "offset_convention": "zero-based [char_start,char_end) in normalized verification_corpus.txt",
        "quotes_rewritten": False, "verified_at": utc_now(), "rows": report_rows,
    }
    return output, retry, report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--assertions", default="/app/work/bound_assertions.jsonl")
    parser.add_argument("--corpus", default="/app/work/verification_corpus.txt")
    parser.add_argument("--paragraphs", default="/app/work/paragraphs.jsonl")
    parser.add_argument("--output", default="/app/work/verified_assertions.jsonl")
    parser.add_argument("--report", default="/app/work/verification_report.json")
    parser.add_argument("--retry-queue", default="/app/work/retry_queue.jsonl")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        assertions = read_jsonl(args.assertions)
        if not assertions:
            raise ValueError(f"No assertions found in {args.assertions}")
        corpus = Path(args.corpus).read_text(encoding="utf-8")
        paragraphs = read_jsonl(args.paragraphs)
        output, retry, report = verify(assertions, corpus, paragraphs)
        write_jsonl(args.output, output)
        write_jsonl(args.retry_queue, retry)
        write_json(args.report, report)
        print(json.dumps({k: report[k] for k in ("status", "verified_quote_ratio", "total_quotes",
                                                   "verified_quotes", "retry_count")}, sort_keys=True))
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
