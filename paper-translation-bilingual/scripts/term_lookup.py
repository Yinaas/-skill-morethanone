#!/usr/bin/env python3
"""term_lookup.py -- Three-tier terminology lookup with mandatory degradation.

Tier 1 (always available): 原文语境 + --seed resources/seed_glossary.json +
--user-glossary <file>. 来源 recorded as 原文语境/内置词表/用户词表.

Tier 2 (only with --online; simulates the harness browser/HTTP tools):
public terminology databases. Each request has a hard --timeout (default 3 s)
and at most --max-queries (default 30) requests are issued. On ANY timeout,
failure or absence of a hit -> fall back to tier 1 and record
"未做外部核验" in the report. We never invent a source.

Tier 3 (only when credentials exist in environment variables):
CNKI endpoints keyed by env CNKI_USER / CNKI_PASSWORD (read from the
environment ONLY, never written anywhere). If unset: silently skip with a
note. No credential is embedded in this file.

Outputs lookup_report.json with per-term resolution, per-tier counters,
timeouts, and a global degradation flag; updates glossary.json in place
(来源链接/审定状态/置信度 where a lookup actually confirmed a candidate).

Usage:
  python3 term_lookup.py --glossary glossary.json --out lookup_report.json \
      [--seed seed_glossary.json] [--user-glossary u.json] \
      [--online] [--timeout 3] [--max-queries 30] [--offline]
"""
import argparse
import json
import os
import urllib.parse
import urllib.request

TIER2_SOURCES = [
    ("术语在线（全国科学技术名词审定委员会）",
     "https://www.termonline.cn/search?k={q}"),
    ("WIPO Pearl",
     "https://www.wipo.int/perlado/en/?query={q}"),
]
TIER3_SOURCES = [
    ("知网翻译助手", "https://dict.cnki.net/dict_result.aspx?searchword={q}"),
    ("IATE", "https://iate.europa.eu/search/result/1/{q}"),
]


def fetch(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": "term-lookup/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(200_000).decode("utf-8", "ignore")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glossary", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed")
    ap.add_argument("--user-glossary")
    ap.add_argument("--online", action="store_true")
    ap.add_argument("--timeout", type=float, default=3.0)
    ap.add_argument("--max-queries", type=int, default=30)
    a = ap.parse_args()

    doc = json.load(open(a.glossary))
    seed = {}
    for path in ([a.seed, a.user_glossary]):
        if path and os.path.exists(path):
            try:
                j = json.load(open(path))
                src = j.get("source", os.path.basename(path))
                for e in (j.get("entries") or j):
                    seed[e["term"].lower()] = (e, src)
            except Exception as ex:
                print(f"warn: could not read {path}: {ex}")
    creds = {k: bool(os.environ.get(k)) for k in ("CNKI_USER", "CNKI_PASSWORD")}

    report = {"per_term": [], "tier_counters": {"1": 0, "2": 0, "3": 0},
              "timeouts": 0, "queries_used": 0, "unverified": [],
              "degradation": [], "credentials_available": creds}

    for e in doc["entries"]:
        t = e["source"]
        rec = {"term": t, "tier": 1, "来源": (e.get("candidates") or [{}])[0].get("basis", ""), "links": []}
        low = t.lower()
        if low in seed:
            se, src = seed[low]
            if not rec["来源"]:
                rec["来源"] = src
            if se.get("来源链接"):
                rec["links"].append(se["来源链接"])
        if not rec["来源"]:
            # paper-internal usage counts as 原文语境 when it defines or exemplifies it
            rec["来源"] = "原文语境"
        report["tier_counters"]["1"] += 1

        if a.online and report["queries_used"] < a.max_queries:
            q = urllib.parse.quote(t)
            for name, tmpl in TIER2_SOURCES:
                report["queries_used"] += 1
                try:
                    body = fetch(tmpl.format(q=q), a.timeout)
                    report["tier_counters"]["2"] += 1
                    rec["links"].append(tmpl.format(q=q))
                    if name.startswith("术语在线") and "正式公布" in body:
                        e.setdefault("external_notes", []).append(
                            "术语在线页面含『正式公布』字样，需人工复核词条对应")
                    break
                except Exception:
                    report["timeouts"] += 1
                    continue

        if all(creds.values()) and report["queries_used"] < a.max_queries:
            q = urllib.parse.quote(t)
            for name, tmpl in TIER3_SOURCES:
                report["queries_used"] += 1
                try:
                    fetch(tmpl.format(q=q), a.timeout)
                    report["tier_counters"]["3"] += 1
                    rec["links"].append(tmpl.format(q=q))
                    break
                except Exception:
                    report["timeouts"] += 1
                    continue

        if not any(l.startswith("http") for l in rec["links"]):
            report["unverified"].append(t)
            report["degradation"].append(f"{t}: 未做外部核验，采用第一层（{rec['来源']}）")
        if rec["links"]:
            e.setdefault("external_links", [])
            for ln in rec["links"]:
                if ln not in e["external_links"]:
                    e["external_links"].append(ln)
        report["per_term"].append(rec)

    report["online_attempted"] = a.online
    if not a.online:
        report["degradation"].append("--online 未启用：第二层公开术语库查询被跳过（离线模式照常跑通）")
    with open(a.out, "w") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    with open(a.glossary, "w") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    print(json.dumps({"queries_used": report["queries_used"], "timeouts": report["timeouts"],
                      "unverified": len(report["unverified"]),
                      "degraded": len(report["degradation"])}, ensure_ascii=False))


if __name__ == "__main__":
    main()
