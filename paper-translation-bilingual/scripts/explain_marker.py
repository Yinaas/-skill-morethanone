#!/usr/bin/env python3
"""explain_marker.py -- Usage 3: explain a marker/symbol, never translate it.

Given a marker (e.g. "±", "†", "[12]", "p < 0.05", "et al.", "Fig. 2a"),
collects every occurrence with para_id/page/column, the enclosing sentence,
and any methods-section paragraph that defines it (e.g. "standard deviation",
"significant", "denote"), then writes explanation_evidence.json. The model
explains from THAT evidence only; if nothing defines the marker in the paper,
the explanation must say "原文未定义，需人工确认" — no guessing.

Also emits the three indexes required by the workflow when run with
--indexes: symbol_index.json (symbol -> meaning -> first definition ->
all occurrences), abbreviation_index.json (abbr -> full term -> first seen),
no_translate_list.json (formulas, variables, numeric cells, names, venues,
citations, reference items).

Usage:
  python3 explain_marker.py --structure S --symbol "±" --out evidence.json
  python3 explain_marker.py --structure S --glossary G --indexes --out-dir DIR
"""
import argparse
import json
import os
import re

DEFINE_RE = re.compile(r"(standard deviation|standard error|SD|SEM|significant"
                       r"|denote[ds]?|defined as|refers? to|indicate[ds]?)", re.I)
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")


def sentences_around(text, needle):
    out = []
    for s in SENT_SPLIT.split(text):
        if needle in s:
            out.append(s.strip())
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--structure", required=True)
    ap.add_argument("--glossary")
    ap.add_argument("--symbol")
    ap.add_argument("--indexes", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--out-dir")
    a = ap.parse_args()

    st = json.load(open(a.structure))
    paras = [p for p in st["paragraphs"] if p["block_type"] != "page_number"]

    if a.symbol:
        occ, defining = [], []
        for p in paras:
            if a.symbol in p["text"]:
                rec = {"seg_id": p["seg_id"], "page": p["page"],
                       "col": p.get("col"), "block_type": p["block_type"],
                       "sentences": sentences_around(p["text"], a.symbol)}
                if DEFINE_RE.search(p["text"]):
                    defining.append(rec)
                else:
                    occ.append(rec)
        doc = {"symbol": a.symbol, "occurrences": occ, "defining_contexts": defining,
               "note": "仅用以上原文证据解释；原文未定义时回答『原文未定义，需人工确认』。"}
        with open(a.out, "w") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
        print(f"{a.symbol}: {len(occ)} occurrences, {len(defining)} defining contexts")
        return

    if a.indexes:
        gl = json.load(open(a.glossary)) if a.glossary else {"entries": []}
        os.makedirs(a.out_dir, exist_ok=True)
        symbols = {}
        for p in paras:
            for m in re.finditer(r"[†‡*±×]|\b[A-Za-z]_[A-Za-z0-9]|\bpθ\b", p["text"]):
                s = m.group(0)
                rec = symbols.setdefault(s, {"symbol": s, "occurrences": [], "first_definition": None})
                rec["occurrences"].append(p["seg_id"])
                if rec["first_definition"] is None and DEFINE_RE.search(p["text"]):
                    rec["first_definition"] = p["seg_id"]
        abbrs = [{"abbr": (e.get("alias") or [None])[0], "full": e["source"], "first_seen": e.get("first_at"),
                  "locked_zh": e.get("locked_zh", "")}
                 for e in gl["entries"] if e.get("abbr")]
        no_tr = {
            "规则": "以下内容一律不翻译：公式本体与变量名、表格数值单元格、作者名、"
                    "期刊名、卷号页码、引用标记 [n] 与 (Author, Year)、参考文献条目。",
            "equation_paras": [p["seg_id"] for p in paras if p["block_type"] == "equation"],
            "reference_items": [p["seg_id"] for p in paras if p["block_type"] == "reference_item"],
            "citation_markers": sorted({m.group(0) for p in paras
                                        for m in re.finditer(r"\[\d+(?:\s*[,–-]\s*\d+)*\]", p["text"])}),
        }
        for name, obj in [("symbol_index.json", list(symbols.values())),
                          ("abbreviation_index.json", abbrs),
                          ("no_translate_list.json", no_tr)]:
            with open(os.path.join(a.out_dir, name), "w") as f:
                json.dump(obj, f, ensure_ascii=False, indent=1)
        print(f"indexes: {len(symbols)} symbols, {len(abbrs)} abbreviations -> {a.out_dir}")


if __name__ == "__main__":
    main()
