#!/usr/bin/env python3
"""mask.py -- Step 3: placeholder masking / unmasking (the load-bearing step).

The model never sees protected tokens; it CANNOT silently change them.

Protected patterns (single ordered pass):
  numbers with units / % / ranges / scientific notation (87.3%, 10-20 mg/kg,
  3.2e-4, 0.847 ± 0.012), citation marks ([12], [3–5], (Smith et al., 2024)),
  figure/table references (Fig. 2a, Figures 2,4,6, Table 3, Equation (1)),
  equation numbers ((7) at end of a formula block), super/subscript runs
  (CO2 via unicode ₂, or k_B), unit words (mg/kg, °C, kWh).

Usage:
  python3 mask.py mask   --structure structure.json --out segments.jsonl
  python3 mask.py unmask --segments segments.jsonl --trans trans_masked.jsonl \
                         --out trans.jsonl        (placeholder_dropped -> error)

Unmask rule: every ⟦Tn⟧ must appear verbatim in the masked translation; a
missing token is an error for that seg_id -- re-translate, never hand-patch
numbers into the final file.
"""
import argparse
import json
import os
import re
import sys

NUMUNIT = re.compile(
    r"\b\d+(?:\.\d+)?(?:\s*±\s*\d+(?:\.\d+)?)?\s*"
    r"(?:%|percent|ppm|ms|min|Hz|kHz|MHz|GHz|KB|MB|GB|TB|tokens?|params?|points?|"
    r"mM|mol|kg|mg|µg|mL|µL|nm|µm|mm|cm|km|°C|eV|kWh|mg/kg|s\b|"
    r"×\s*10[⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+|×10\^?-?\d+|e[+-]\d+)|"
    r"\b\d+(?:\.\d+)?")
RANGE = re.compile(r"\b\d+\s*[–-]\s*\d+\b")
CIT_NUM = re.compile(r"\[\d+(?:\s*[,–-]\s*\d+)*\]")
CIT_AUTHY = re.compile(r"\([A-Z][A-Za-z\-]+(?:\s+et\s+al\.?)?,?\s*\d{4}[a-z]?\)")
FIGTAB = re.compile(r"\b(Figs?\.?|Figures?|Tables?|Eqs?\.?|Equations?)\s*"
                    r"\d+(?:\s*[,–-]\s*\d+[a-z]?)*", re.I)
EQ_NUM = re.compile(r"\((?:\d{1,3}[a-z]?)\)(?=\s*$)")
SUBSUP = re.compile(r"\b[A-Za-z][₀₁₂₃₄₅₆₇₈₉⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻ⁿ²³]+")
UND_VAR = re.compile(r"\b[a-zA-Z]_{?\\?[A-Za-z0-9\\]+}?")
COMBINED = re.compile("|".join(f"(?:{p.pattern})" for p in
                               (CIT_NUM, CIT_AUTHY, FIGTAB, NUMUNIT, SUBSUP, UND_VAR)))

LAYOUT_HINT = {
    "title": "这是论文标题（最大字号），译成短语，不加句号",
    "author": "作者行，按不翻译清单保留原名",
    "affiliation": "单位行，按不翻译清单保留原名",
    "heading": "这是{lvl}级章节标题{num}，译成名词短语，不加句号",
    "abstract": "摘要标题，保持一段",
    "body": "正文段落，保持段落结构",
    "figure_caption": "这是图题注，格式「编号 + 名词短语标题」，不加句号，不译成陈述句",
    "table_caption": "这是表题注，格式「编号 + 名词短语」，不加句号",
    "equation": "公式：数学本体与编号原样保留，只译符号说明",
    "reference": "参考文献条目：作者名、刊名、卷页不译",
    "footnote": "脚注：短句，不扩写",
    "page_number": "页码，按不翻译清单保留",
}


def hint_for(seg):
    bt = seg["block_type"]
    h = LAYOUT_HINT.get(bt, LAYOUT_HINT["body"])
    if bt == "heading":
        lvl = seg.get("level") or 1
        m = re.match(r"^(\d+(?:\.\d+)*)\.?\s", seg["text"])
        num = f"，编号 {m.group(1)}" if m else ""
        return h.format(lvl=lvl, num=num)
    return h


def mask_text(text, counter):
    tokens = {}

    def repl(m):
        counter[0] += 1
        tid = f"T{counter[0]}"
        tokens[f"⟦{tid}⟧"] = m.group(0)
        return f"⟦{tid}⟧"

    masked = COMBINED.sub(repl, text)
    masked = RANGE.sub(repl, masked)
    return masked, tokens


def cmd_mask(a):
    st = json.load(open(a.structure))
    segs = [p for p in st["paragraphs"]
            if p["block_type"] not in ("page_number", "noise")]
    done = set()
    mode = "a" if a.resume and os.path.exists(a.out) else "w"
    if a.resume and mode == "a":
        for ln in open(a.out):
            try:
                done.add(json.loads(ln)["seg_id"])
            except json.JSONDecodeError:
                pass
    counter = [0]
    n = 0
    with open(a.out, mode) as f:
        for seg in segs:
            if seg["seg_id"] in done:
                continue
            masked, tokens = mask_text(seg["text"], counter)
            rec = {"seg_id": seg["seg_id"], "block_type": seg["block_type"],
                   "level": seg.get("level"), "section": seg.get("section"),
                   "page": seg["page"],
                   "layout_hint": hint_for(seg), "masked_text": masked,
                   "tokens": tokens}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n += 1
    print(f"masked {n} segments ({len(done)} already present) -> {a.out}")


def cmd_unmask(a):
    segs = {}
    for ln in open(a.segments):
        r = json.loads(ln)
        segs[r["seg_id"]] = r
    missing_all, out_recs = [], []
    fout = open(a.out, "w")
    for ln in open(a.trans):
        r = json.loads(ln)
        seg = segs.get(r["seg_id"])
        zh = r.get("translation_zh", "")
        missing = [k for k in (seg or {}).get("tokens", {})
                   if k not in zh] if seg else []
        if missing:
            missing_all.append({"seg_id": r["seg_id"], "missing_tokens": missing})
            for k in missing:
                r.setdefault("placeholder_dropped", []).append(k)
        else:
            for k, v in (seg or {}).get("tokens", {}).items():
                zh = zh.replace(k, v)
            leftover = re.findall(r"⟦T\d+⟧", zh)
            if leftover:
                r.setdefault("placeholder_dropped", []).extend(leftover)
                missing_all.append({"seg_id": r["seg_id"], "missing_tokens": leftover})
        r["translation_zh"] = zh
        fout.write(json.dumps(r, ensure_ascii=False) + "\n")
    fout.close()
    with open(a.out + ".placeholder_dropped.json", "w") as f:
        json.dump(missing_all, f, ensure_ascii=False, indent=1)
    print(f"unmasked -> {a.out}; placeholder_dropped on {len(missing_all)} segments")
    return 2 if missing_all else 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mask")
    m.add_argument("--structure", required=True)
    m.add_argument("--out", required=True)
    m.add_argument("--resume", action="store_true")
    u = sub.add_parser("unmask")
    u.add_argument("--segments", required=True)
    u.add_argument("--trans", required=True)
    u.add_argument("--out", required=True)
    a = ap.parse_args()
    if a.cmd == "mask":
        cmd_mask(a)
    else:
        return cmd_unmask(a)


if __name__ == "__main__":
    sys.exit(main())
