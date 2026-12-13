#!/usr/bin/env python3
"""DOI resolution and metadata comparison with explicit offline degradation."""
from __future__ import annotations

import argparse
import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from common import (author_key, json_dump, json_load, normalize_doi, normalize_person,
                    normalize_title, sha256_text, similarity, valid_doi)

USER_AGENT = "citation-reference-manager/1.0 (metadata verification; no fabricated results)"


def request_json(url: str, timeout: int) -> dict[str, Any]:
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.citationstyles.csl+json, application/json", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return json.loads(response.read().decode(charset))


def resolve_doi(doi: str, timeout: int) -> dict[str, Any]:
    encoded = urllib.parse.quote(doi, safe="/")
    url = "https://doi.org/" + encoded
    try:
        metadata = request_json(url, timeout)
        if isinstance(metadata, dict):
            return {"ok": True, "metadata": metadata, "resolver": url}
    except urllib.error.HTTPError as exc:
        if exc.code in {404, 410}:
            return {"ok": False, "kind": "doi_not_found", "message": f"HTTP {exc.code}", "resolver": url}
        if exc.code not in {400, 406, 415}:
            return {"ok": False, "kind": "network_or_service", "message": f"HTTP {exc.code}", "resolver": url}
    except (urllib.error.URLError, TimeoutError, socket.timeout, json.JSONDecodeError, UnicodeDecodeError) as exc:
        # A DOI resolver can return non-JSON even for valid records; try Crossref for 404-independent failures.
        if isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, (socket.timeout, TimeoutError)):
            return {"ok": False, "kind": "network_or_service", "message": str(exc), "resolver": url}
    crossref = "https://api.crossref.org/works/" + encoded
    try:
        payload = request_json(crossref, timeout)
        metadata = payload.get("message", payload)
        if isinstance(metadata, dict):
            return {"ok": True, "metadata": metadata, "resolver": crossref}
        return {"ok": False, "kind": "invalid_response", "message": "Crossref response has no metadata object", "resolver": crossref}
    except urllib.error.HTTPError as exc:
        kind = "doi_not_found" if exc.code in {404, 410} else "network_or_service"
        return {"ok": False, "kind": kind, "message": f"HTTP {exc.code}", "resolver": crossref}
    except (urllib.error.URLError, TimeoutError, socket.timeout, json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
        return {"ok": False, "kind": "network_or_service", "message": str(exc), "resolver": crossref}


def remote_title(metadata: dict[str, Any]) -> str:
    for key in ("title", "container-title"):
        value = metadata.get(key)
        if isinstance(value, list) and value:
            return str(value[0])
        if isinstance(value, str):
            return value
    return ""


def remote_year(metadata: dict[str, Any]) -> str:
    for key in ("issued", "published-print", "published-online", "published"):
        value = metadata.get(key)
        if isinstance(value, dict):
            if isinstance(value.get("date-parts"), list) and value["date-parts"] and value["date-parts"][0]:
                return str(value["date-parts"][0][0])
            if value.get("raw"):
                return str(value["raw"])[:4]
    return str(metadata.get("year", "") or "")[:4]


def remote_authors(metadata: dict[str, Any]) -> list[dict[str, str]]:
    authors = metadata.get("author") or []
    if not isinstance(authors, list):
        return []
    return [{"family": str(item.get("family", "")), "given": str(item.get("given", "")), "literal": str(item.get("literal", ""))}
            for item in authors if isinstance(item, dict)]


def compare_metadata(entry: dict[str, Any], metadata: dict[str, Any], resolver: str) -> dict[str, Any]:
    title = remote_title(metadata)
    year = remote_year(metadata)
    authors = remote_authors(metadata)
    title_score = similarity(entry.get("title", ""), title) if title else 0.0
    title_exact = bool(normalize_title(entry.get("title")) and normalize_title(entry.get("title")) == normalize_title(title))
    local_author = author_key(entry)
    remote_author = normalize_person((authors[0].get("family") or authors[0].get("literal")) if authors else "")
    checks = {"title_exact": title_exact, "title_similarity": round(title_score, 4),
              "local_year": entry.get("year", ""), "remote_year": year,
              "year_match": not entry.get("year") or not year or str(entry["year"]) == year,
              "first_author_match": not local_author or not remote_author or local_author == remote_author,
              "remote_title": title, "remote_authors": authors, "resolver": resolver}
    if not title:
        status = "unverified"
        reason = "resolver returned no title; cannot compare identity"
    elif (title_exact or title_score >= 0.82) and checks["first_author_match"]:
        status = "verified" if checks["year_match"] else "verified_with_warnings"
        reason = "DOI resolved and title/first creator match" if checks["year_match"] else "DOI/title/creator match; year differs (possible online/print version)"
    else:
        status = "metadata_mismatch"
        reason = "resolved DOI metadata conflicts with local title or first creator"
    differences = []
    remote_values = {"container_title": metadata.get("container-title"), "volume": metadata.get("volume"),
                     "issue": metadata.get("issue"), "pages": metadata.get("page")}
    for field, remote in remote_values.items():
        if isinstance(remote, list):
            remote = remote[0] if remote else ""
        local = entry.get(field, "")
        if local and remote and str(local).casefold() != str(remote).casefold():
            differences.append({"field": field, "local": local, "remote": remote})
    checks["secondary_field_differences"] = differences
    return {"status": status, "reason": reason, "checks": checks, "remote_metadata": metadata}


def verify_entries(entries: list[dict[str, Any]], cache_dir: str | Path, mode: str = "auto", timeout: int = 4,
                   budget_seconds: int = 24) -> dict[str, Any]:
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    reports, started = [], time.monotonic()
    for entry in sorted(entries, key=lambda item: item["entry_id"]):
        doi = normalize_doi(entry.get("doi"))
        base = {"entry_id": entry["entry_id"], "doi": doi, "network_attempted": False, "cache_used": False}
        if not doi:
            reports.append({**base, "status": "not_checked", "reason": "no DOI supplied; no external verification claimed"})
            continue
        if not valid_doi(doi):
            reports.append({**base, "status": "invalid_doi", "reason": "DOI syntax is invalid; record requires manual/source-database review"})
            continue
        cache_path = cache / (sha256_text(doi) + ".json")
        cached = json_load(cache_path)
        if cached is not None:
            resolution = cached
            base["cache_used"] = True
        elif mode == "offline":
            reports.append({**base, "status": "unverified", "reason": "offline mode: DOI resolution not attempted", "error_category": "DOI_OFFLINE"})
            continue
        elif time.monotonic() - started >= budget_seconds:
            reports.append({**base, "status": "unverified", "reason": "network time budget exhausted", "error_category": "DOI_BUDGET_EXHAUSTED"})
            continue
        else:
            base["network_attempted"] = True
            resolution = resolve_doi(doi, timeout)
            json_dump(cache_path, resolution)
        if resolution.get("ok"):
            report = compare_metadata(entry, resolution["metadata"], resolution.get("resolver", ""))
            reports.append({**base, **report})
        else:
            kind = resolution.get("kind", "network_or_service")
            status = "invalid_doi" if kind == "doi_not_found" else "unverified"
            reports.append({**base, "status": status, "reason": resolution.get("message", kind),
                            "resolver": resolution.get("resolver", ""),
                            "error_category": "DOI_NOT_FOUND" if kind == "doi_not_found" else "DOI_NETWORK_UNAVAILABLE"})
    counts = {status: sum(report["status"] == status for report in reports)
              for status in ["verified", "verified_with_warnings", "metadata_mismatch", "invalid_doi", "unverified", "not_checked"]}
    suspects = [{"entry_id": report["entry_id"], "doi": report["doi"], "status": report["status"], "reason": report["reason"]}
                for report in reports if report["status"] in {"metadata_mismatch", "invalid_doi"}]
    return {"reports": reports, "counts": counts, "suspect_records": suspects,
            "network_mode": mode, "policy": "Only resolver-confirmed metadata can be marked verified; syntax checks are not verification."}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--cache", required=True)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--timeout", type=int, default=4)
    parser.add_argument("--budget", type=int, default=24)
    args = parser.parse_args()
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    entries = payload if isinstance(payload, list) else payload.get("entries", [])
    result = verify_entries(entries, args.cache, "offline" if args.offline else "auto", args.timeout, args.budget)
    json_dump(args.output, result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
