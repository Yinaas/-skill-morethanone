#!/usr/bin/env python3
"""layout_check.py -- Step 9: layout fingerprint -> layout_check.json.

Compares the source block sequence with the translation block sequence and
emits recomputing-friendly numbers. layout_fidelity = passed checks / total
checks. This is the sixth metric: it turns "looks tidy" into a 0-1 number.

Checks: block_count, type_sequence (heuristic re-inference of target block
type from the translation text), heading_levels, list_markers, indent_match,
equation_numbers, order_inversions.

Usage:
  python3 layout_check.py --structure structure.json --trans trans.jsonl \
      --out layout_check.json
"""
import argparse
import json
import os
import re

EQNUM = re.compile(r"\(\d{1,3}[a-z]?\)\s*$")


def infer_type(zh, seg):
    bt = seg["block_type"]
    if bt == "heading":
        return "heading" if len(zh) < 120 and not zh.rstrip().endswith("。") else "body"
    if bt == "figure_caption":
        return "figure_caption" if re.match(r"^\s*(\*\*)?(图\s*\d|Fig(ure)?\.?\s*\d)", zh, re.I) else "body"
    if bt == "table_caption":
        return "table_caption" if re.match(r"^\s*(\*\*)?(表\s*\d|Table\s*\d)", zh, re.I) else "body"
    return bt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--structure", required=True)
    ap.add_argument("--trans", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    st = json.load(open(a.structure))
    segs = [p for p in st["paragraphs"] if p["block_type"] not in ("page_number", "noise")]
    trans = {}
    for ln in open(a.trans):
        r = json.loads(ln)
        trans[r["seg_id"]] = r

    checks, mismatches, lvl_viol, order_inv = [], [], [], []
    src_ids = [s["seg_id"] for s in segs]
    got_ids = [sid for sid in src_ids if sid in trans]
    checks.append(("block_count", len(segs) == len(got_ids)))
    if got_ids != sorted(got_ids):
        order_inv.append("order differs from source")
    checks.append(("order_inversions", not order_inv))

    # indent match is verified on the RENDERED layout view, where indentation
    # actually lives. Lines carry a trailing "Lnnn Sxxxx" anchor.
    layout_txt = None
    lt_path = os.path.join(os.path.dirname(os.path.abspath(a.trans)), "bilingual.layout.txt")
    if os.path.exists(lt_path):
        layout_txt = {m.group(2): m.group(1)
                      for m in re.finditer(r"^(.*)\s*L\d+\s+(S\d+)\s*$",
                                           open(lt_path).read(), re.M)}
    src_marks = tgt_marks = src_ind2 = tgt_ind2 = 0
    eq_src, eq_tgt = [], []
    for s in segs:
        sid = s["seg_id"]
        zh = trans.get(sid, {}).get("translation_zh", "")
        if s["block_type"] in ("heading", "figure_caption", "table_caption") and zh:
            inferred = infer_type(zh, s)
            ok = inferred == s["block_type"]
            checks.append(("type_sequence", ok))
            if not ok:
                mismatches.append({"seg_id": sid, "expected": s["block_type"],
                                   "got": inferred})
            if s["block_type"] == "heading":
                m = re.match(r"^(\d+(?:\.\d+)*)\.?\s", s["text"])
                if m and m.group(1) not in zh:
                    lvl_viol.append(sid)
                    checks.append(("heading_levels", False))
                else:
                    checks.append(("heading_levels", True))
        if s.get("list_marker"):
            src_marks += 1
            if s["list_marker"] in zh:
                tgt_marks += 1
        if s.get("indent_chars", 0) >= 2 and s["block_type"] == "body" \
                and s.get("align") == "left":
            src_ind2 += 1
            rendered = (layout_txt or {}).get(sid, "")
            exp = "　" * min(s["indent_chars"], 2)
            if rendered.startswith(exp):
                tgt_ind2 += 1
        if s["block_type"] == "equation":
            m = EQNUM.search(s["text"])
            if m:
                eq_src.append(m.group(0).strip())
                if m.group(0).strip() in zh:
                    eq_tgt.append(m.group(0).strip())
    checks.append(("list_markers", src_marks == tgt_marks))
    checks.append(("indent_match", src_ind2 == tgt_ind2))
    checks.append(("equation_numbers", eq_src == eq_tgt))

    passed = sum(1 for _, ok in checks if ok)
    fidelity = round(passed / max(1, len(checks)), 4)
    rep = {
        "block_count": {"source": len(segs), "target": len(got_ids),
                        "ok": len(segs) == len(got_ids)},
        "type_sequence": {"mismatch_at": mismatches, "ok": not mismatches},
        "heading_levels": {"violations": lvl_viol, "ok": not lvl_viol},
        "list_markers": {"source": src_marks, "target": tgt_marks,
                         "ok": src_marks == tgt_marks},
        "indent_match": {"source_2": src_ind2, "target_2": tgt_ind2,
                         "ok": src_ind2 == tgt_ind2},
        "equation_numbers": {"source": eq_src, "target": eq_tgt, "ok": eq_src == eq_tgt},
        "order_inversions": order_inv,
        "n_checks": len(checks), "n_passed": passed,
        "layout_fidelity": fidelity,
    }
    with open(a.out, "w") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    print(json.dumps({"layout_fidelity": fidelity, "checks": len(checks),
                      "passed": passed}, ensure_ascii=False))


if __name__ == "__main__":
    main()
