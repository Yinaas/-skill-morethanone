#!/usr/bin/env python3
"""metrics.py -- Step 10: one ruler for any run, including a plain LLM translation.

Inputs are whatever a run produced; missing artifacts degrade to null with a
note instead of failing, so the SAME script can score a baseline ("direct
translation") and a Skill run.

Metrics (definitions also in README):
  术语一致率 = 1 - term violations / term occurrences (needs glossary; else null)
  段落完整率 = translated / source segments
  数字保真率 = 1 - mismatched number tokens / number tokens
  引用完整率 = 1 - lost-or-altered citations / citations
  标记保有率 = kept markers / source markers († ‡ ± (A)(B))
  版式保真率 = passed layout checks / layout checks (needs layout_check.json)
  格式规范率 = 1 - style findings / checkable char groups (needs style_report.json)
  平均长度比 = target chars / source chars
  模型请求数 / 耗时秒 = from --stats-json (requests, seconds) if provided

Usage:
  python3 metrics.py --structure structure.json --trans trans.jsonl \
      [--glossary glossary.json] [--layout layout_check.json] \
      [--style style_report.json] [--stats-json stats.json] --out metrics.json
"""
import argparse
import json
import re

NUM_RE = re.compile(r"\d+(?:\.\d+)?")
CIT_RE = re.compile(r"\[\d+(?:\s*[,–-]\s*\d+)*\]")
FIGTAB_RE = re.compile(r"(?:Figs?\.?|Figures?|Tables?|Eqs?\.?|Equations?)\s*\d+", re.I)
MARK_RE = re.compile(r"[†‡±]|\([A-D]\)(?![a-z])")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--structure", required=True)
    ap.add_argument("--trans", required=True)
    ap.add_argument("--glossary")
    ap.add_argument("--layout")
    ap.add_argument("--style")
    ap.add_argument("--stats-json")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    st = json.load(open(a.structure))
    segs = [p for p in st["paragraphs"] if p["block_type"] not in ("page_number", "noise")]
    trans = {}
    for ln in open(a.trans):
        r = json.loads(ln)
        trans[r["seg_id"]] = r
    notes = []

    done = sum(1 for s in segs if trans.get(s["seg_id"], {}).get("translation_zh"))
    m_completeness = done / max(1, len(segs))

    n_src = n_src_lost = c_src = c_lost = mk_src = mk_lost = 0
    t_occ = t_viol = 0
    glossary = None
    if a.glossary:
        glossary = json.load(open(a.glossary))
    for s in segs:
        zh = trans.get(s["seg_id"], {}).get("translation_zh", "")
        if not zh:
            continue
        for n in NUM_RE.findall(s["text"]):
            n_src += 1
            if n not in NUM_RE.findall(zh):
                n_src_lost += 1
        for c in CIT_RE.findall(s["text"]):
            c_src += 1
            if c not in zh:
                c_lost += 1
        for mk in MARK_RE.findall(s["text"]):
            mk_src += 1
            if mk not in zh:
                mk_lost += 1
        if glossary:
            for e in glossary.get("entries", []):
                if not e.get("locked_zh"):
                    continue
                if e["source"].lower() in s["text"].lower():
                    t_occ += 1
                    if e["locked_zh"] not in zh:
                        t_viol += 1

    metrics = {
        "术语一致率": (round(1 - t_viol / t_occ, 4) if (glossary and t_occ) else None),
        "段落完整率": round(m_completeness, 4),
        "数字保真率": round(1 - n_src_lost / n_src, 4) if n_src else None,
        "引用完整率": round(1 - c_lost / c_src, 4) if c_src else None,
        "标记保有率": round(1 - mk_lost / mk_src, 4) if mk_src else None,
        "版式保真率": None, "格式规范率": None,
        "平均长度比": round(
            sum(len(trans.get(s["seg_id"], {}).get("translation_zh", "")) for s in segs)
            / max(1, sum(len(s["text"]) for s in segs)), 4),
    }
    if not (glossary and t_occ):
        notes.append("术语一致率: 无锁定术语表或零出现，N/A（基线直译无法核账即为此状）")
    if a.layout:
        lj = json.load(open(a.layout))
        metrics["版式保真率"] = lj.get("layout_fidelity")
    else:
        notes.append("版式保真率: 未提供 layout_check.json，N/A")
    if a.style:
        sj = json.load(open(a.style))
        metrics["格式规范率"] = sj.get("格式规范率")
    else:
        notes.append("格式规范率: 未提供 style_report.json，N/A")
    if a.stats_json:
        stj = json.load(open(a.stats_json))
        metrics["模型请求数"] = stj.get("requests")
        metrics["耗时秒"] = stj.get("seconds")
    else:
        notes.append("模型请求数/耗时: 未提供 stats.json，N/A")

    out = {"metrics": metrics, "notes": notes,
           "counts": {"segments": len(segs), "translated": done,
                      "number_tokens": n_src, "citations": c_src,
                      "markers": mk_src, "term_occurrences": t_occ}}
    with open(a.out, "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps(metrics, ensure_ascii=False))


if __name__ == "__main__":
    main()
