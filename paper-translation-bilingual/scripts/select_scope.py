#!/usr/bin/env python3
"""select_scope.py -- Usage 2 (--mode span): locate exactly the requested slice.

Selectors (any one):
  --span "p3:s2"        2nd translatable block on page 3
  --span "2.1:s1-s3"    blocks 1..3 of section whose number starts 2.1
  --span "S0012"        explicit seg_id(s), comma separated
  --text "The yield was"  fuzzy text match (substring, case-insensitive)

Emits scope.json: targets, one block of context each side, locked glossary
terms occurring inside the scope, and the nearest preceding definition of
symbols used (paragraphs containing denote/define/let). The GLOBAL glossary
is never modified; terms new to the scope go to local_term_candidates and
can be promoted only with --promote T018.

Usage:
  python3 select_scope.py --structure structure.json --glossary glossary.json \
      --out scope.json [--span ... | --text ...] [--promote T018]
"""
import argparse
import json
import re

DEFINE_RE = re.compile(r"(denote[ds]?|defined as|let .{0,20} be|refer to as)", re.I)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--structure", required=True)
    ap.add_argument("--glossary", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--span")
    ap.add_argument("--text")
    ap.add_argument("--promote")
    a = ap.parse_args()

    st = json.load(open(a.structure))
    gl = json.load(open(a.glossary))
    paras = [p for p in st["paragraphs"]
             if p["block_type"] not in ("page_number", "noise")]

    idxs = []
    if a.span:
        s = a.span.strip()
        if s.startswith("S"):
            want = {x.strip() for x in s.split(",")}
            idxs = [i for i, p in enumerate(paras) if p["seg_id"] in want]
        elif s.startswith("p"):
            m = re.match(r"p(\d+):s(\d+)(?:-s?(\d+))?$", s)
            if not m:
                raise SystemExit(f"bad span syntax: {s}")
            pg, s1, s2 = int(m.group(1)), int(m.group(2)), int(m.group(3) or m.group(2))
            on_page = [i for i, p in enumerate(paras) if p["page"] == pg]
            idxs = on_page[s1 - 1:s2]
        else:
            m = re.match(r"(\d+(?:\.\d+)*):s(\d+)(?:-s?(\d+))?$", s)
            if not m:
                raise SystemExit(f"bad span syntax: {s}")
            sec, s1, s2 = m.group(1), int(m.group(2)), int(m.group(3) or m.group(2))
            in_sec = [i for i, p in enumerate(paras)
                      if (p.get("section") or "").split("/")[0].startswith(sec)]
            idxs = in_sec[s1 - 1:s2]
    elif a.text:
        t = a.text.lower()
        idxs = [i for i, p in enumerate(paras) if t in p["text"].lower()]
        if len(idxs) > 1:
            idxs = idxs[:1]
    if not idxs:
        raise SystemExit("selector matched nothing")

    lo, hi = min(idxs), max(idxs)
    targets = [paras[i] for i in range(lo, hi + 1)]
    scope_text = " ".join(p["text"] for p in targets)
    locked = [e for e in gl["entries"]
              if e.get("locked_zh") and (e["source"].lower() in scope_text.lower())]

    defs = {}
    for m in re.finditer(r"\b[A-Za-zθλμα-ω]{1,3}\b", scope_text):
        sym = m.group(0)
        if sym in defs:
            continue
        for j in range(lo - 1, -1, -1):
            t = paras[j]["text"]
            if re.search(rf"\b{re.escape(sym)}\b", t) and DEFINE_RE.search(t):
                defs[sym] = {"seg_id": paras[j]["seg_id"], "page": paras[j]["page"],
                             "text": t[:240]}
                break

    known = {e["source"].lower() for e in gl["entries"]}
    local_cands = sorted({m.group(0) for m in
                          re.finditer(r"\b[A-Z][a-zA-Z]+(?: [A-Z][a-zA-Z]+){1,2}\b",
                                      scope_text)} - known)

    doc = {
        "scope": {"seg_ids": [p["seg_id"] for p in targets],
                  "pages": [targets[0]["page"], targets[-1]["page"]],
                  "section": targets[0].get("section")},
        "context_before": paras[lo - 1]["text"][-300:] if lo else "",
        "context_after": paras[hi + 1]["text"][:200] if hi + 1 < len(paras) else "",
        "targets": targets,
        "locked_terms_used": [{"source": e["source"], "locked_zh": e["locked_zh"]}
                              for e in locked],
        "nearest_symbol_definitions": defs,
        "local_term_candidates": local_cands[:15],
        "promote": a.promote,
        "rule": "局部翻译默认不改动全局术语表；--promote T018 手动提升新术语。",
    }
    with open(a.out, "w") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    print(json.dumps({"scope": doc["scope"], "locked_terms": len(locked)},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
