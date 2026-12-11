#!/usr/bin/env python3
"""Retrieve public term/metadata records into a provenance-preserving ledger.

Network access is optional.  Timeouts, denied access, transport failures, and
empty result sets produce explicit ledger states rather than substitute IDs or
locally invented definitions.
"""

import argparse
import datetime as dt
import json
import re
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ESEARCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
ESUMMARY_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
CROSSREF_URL = "https://api.crossref.org/works"
USER_AGENT = "ResearchPDFTermLedger/1.0 (urllib; public metadata lookup)"
DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$", re.I)


def utc_now():
    return dt.datetime.now(dt.timezone.utc)


def fetch_json(base_url, parameters, timeout):
    url = base_url + "?" + urllib.parse.urlencode(parameters)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = response.read()
        charset = response.headers.get_content_charset("utf-8")
        return json.loads(payload.decode(charset, errors="strict"))


def network_error(exc):
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in (401, 403):
            return "no_access", "公开接口拒绝访问（HTTP %d）；未添加任何认证信息。" % exc.code
        if exc.code == 404:
            return "not_found", "公开接口返回 HTTP 404。"
        return "error", "公开接口返回 HTTP %d。" % exc.code
    if isinstance(exc, (urllib.error.URLError, socket.timeout, TimeoutError)):
        return "error", "网络不可用或请求超时；本次未获得外部释义。"
    if isinstance(exc, (json.JSONDecodeError, UnicodeError, ValueError)):
        return "error", "公开接口响应不是可解析的 JSON；未猜测其字段。"
    return "error", "检索发生错误：%s" % str(exc)


def external_field(value):
    if isinstance(value, list):
        cleaned = [str(item) for item in value if isinstance(item, (str, int, float)) and str(item).strip()]
        value = " ".join(cleaned) if cleaned else None
    if isinstance(value, (str, int, float)) and str(value).strip():
        return {"value": str(value).strip(), "status": "external"}
    return {"value": None, "status": "missing"}


def empty_record(database, query):
    return {
        "database": database,
        "query": query,
        "retrieval_date_utc": utc_now().date().isoformat(),
        "access_status": "error",
        "hit_ids": [],
        "items": [],
        "uncertainty": "尚未发起检索。",
    }


def ncbi_identifier(value):
    text = str(value)
    return text if re.fullmatch(r"\d+", text) else None


def ncbi_item(record, database, hit_id):
    if not isinstance(record, dict):
        record = {}
    mesh_terms = record.get("ds_meshterms") if database == "mesh" else None
    if not isinstance(mesh_terms, list):
        mesh_terms = []
    label = mesh_terms[0] if mesh_terms and isinstance(mesh_terms[0], str) else None
    if label is None and database == "mesh":
        label = record.get("name")
    if label is None:
        label = record.get("title")
    title = label if database == "mesh" else record.get("title")
    scope_note = record.get("ds_scopenote") if database == "mesh" else None
    if scope_note is None:
        scope_note = record.get("scope_note", record.get("scopeNote"))
    return {
        "hit_id": hit_id,
        "id_type": "MeSH UID" if database == "mesh" else "PMID",
        "vocabulary_id": external_field(record.get("ds_meshui") if database == "mesh" else None),
        "title": external_field(title),
        "label": external_field(label),
        "synonyms": external_field(mesh_terms[1:] if database == "mesh" and len(mesh_terms) > 1 else None),
        "abstract": external_field(record.get("abstract")),
        "scope_note": external_field(scope_note),
        "source": "NCBI E-utilities esummary.fcgi",
    }


def search_ncbi(query, database, timeout):
    result = empty_record(database, query)
    try:
        search = fetch_json(ESEARCH_URL, {
            "db": database, "term": query, "retmode": "json", "retmax": 3,
        }, timeout)
        if not isinstance(search, dict) or not isinstance(search.get("esearchresult"), dict):
            raise ValueError("NCBI esearch JSON 缺少 esearchresult 对象")
        id_list = search["esearchresult"].get("idlist", [])
        if not isinstance(id_list, list):
            raise ValueError("NCBI esearch JSON 的 idlist 不是数组")
        hit_ids = [ncbi_identifier(value) for value in id_list]
        result["hit_ids"] = [value for value in hit_ids if value is not None][:3]
        if not result["hit_ids"]:
            result["access_status"] = "not_found"
            result["uncertainty"] = "检索成功但没有命中；items 为空，未生成标识或释义。"
            return result
    except Exception as exc:  # normalized at the optional network boundary
        status, message = network_error(exc)
        result["access_status"] = status
        result["uncertainty"] = message
        return result

    try:
        summary = fetch_json(ESUMMARY_URL, {
            "db": database, "id": ",".join(result["hit_ids"]), "retmode": "json",
        }, timeout)
        records = summary.get("result", {})
        for hit_id in result["hit_ids"]:
            record = records.get(hit_id, {}) if isinstance(records, dict) else {}
            result["items"].append(ncbi_item(record, database, hit_id))
        result["access_status"] = "visited"
        missing_notes = sum(
            item[field]["status"] == "missing"
            for item in result["items"] for field in ("title", "label", "abstract", "scope_note")
        )
        result["uncertainty"] = (
            "题名/标签来自实际 esummary 响应；接口未返回的摘要和 scope note 标为 missing，共 %d 个缺失字段。检索元数据不能覆盖 PDF 值。"
            % missing_notes
        )
    except Exception as exc:
        status, message = network_error(exc)
        result["access_status"] = status
        result["uncertainty"] = "esearch 已返回命中，但 esummary 未完成：" + message
        result["items"] = [ncbi_item({}, database, hit_id) for hit_id in result["hit_ids"]]
    return result


def crossref_item(item):
    if not isinstance(item, dict):
        item = {}
    doi = item.get("DOI")
    valid_doi = str(doi) if isinstance(doi, str) and DOI_RE.fullmatch(doi.strip()) else None
    titles = item.get("title")
    title = titles if isinstance(titles, list) else ([titles] if isinstance(titles, str) else [])
    return {
        "hit_id": valid_doi,
        "id_type": "DOI" if valid_doi else "missing",
        "DOI": external_field(valid_doi),
        "title": external_field(title),
        "label": external_field(None),
        "abstract": external_field(item.get("abstract")),
        "scope_note": external_field(None),
        "URL": external_field(item.get("URL")),
        "publisher": external_field(item.get("publisher")),
        "source": "Crossref works API",
    }


def search_crossref(query, timeout):
    result = empty_record("crossref", query)
    try:
        response = fetch_json(CROSSREF_URL, {"query": query, "rows": 3}, timeout)
        if not isinstance(response, dict) or not isinstance(response.get("message"), dict):
            raise ValueError("Crossref JSON 缺少 message 对象")
        items = response["message"].get("items", [])
        if not isinstance(items, list):
            raise ValueError("Crossref JSON 的 items 不是数组")
        result["items"] = [crossref_item(item) for item in items[:3]]
        result["hit_ids"] = [item["hit_id"] for item in result["items"] if item["hit_id"]]
        if not result["items"]:
            result["access_status"] = "not_found"
            result["uncertainty"] = "Crossref 实际响应没有 works 命中；未生成 DOI 或释义。"
        else:
            result["access_status"] = "visited"
            result["uncertainty"] = (
                "items 仅含 Crossref 实际返回的记录；无效或缺失 DOI 不会进入 hit_ids。"
                "题名、摘要等缺失字段标为 missing，检索元数据不能覆盖 PDF 值。"
            )
    except Exception as exc:
        status, message = network_error(exc)
        result["access_status"] = status
        result["uncertainty"] = message
    return result


def retrieve(queries, database, timeout=15):
    records = []
    for query in queries:
        if database == "crossref":
            records.append(search_crossref(query, timeout))
        else:
            records.append(search_ncbi(query, database, timeout))
    if any(record["access_status"] in {"error", "no_access"} for record in records):
        run_status = "partial"
    else:
        run_status = "success"
    return {
        "run_status": run_status,
        "generated_at_utc": utc_now().isoformat(),
        "queries": records,
        "query_count": len(records),
        "policy": "离线或失败时保留错误状态；只记录接口真实返回字段，不覆盖 PDF 值。",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Retrieve public MeSH, PubMed, or Crossref records")
    parser.add_argument("--query", required=True, action="append", help="Exact search string; repeat for multiple searches")
    parser.add_argument("--database", required=True, choices=("mesh", "pubmed", "crossref"))
    parser.add_argument("--out", required=True)
    parser.add_argument("--timeout", type=float, default=15.0, help="Per-request timeout in seconds (default: 15)")
    args = parser.parse_args(argv)
    timeout = args.timeout if args.timeout > 0 else 15.0
    try:
        ledger = retrieve(args.query, args.database, timeout)
        with Path(args.out).open("w", encoding="utf-8") as handle:
            json.dump(ledger, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    except (OSError, ValueError, TypeError) as exc:
        # Usually limited to an unwritable destination or invalid local argument.
        print("external_terms.py: %s" % exc, file=sys.stderr)
        return 1
    # An unavailable network is a usable, explicit degraded ledger, not a CLI crash.
    return 0


if __name__ == "__main__":
    sys.exit(main())
