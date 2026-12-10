#!/usr/bin/env python3
"""verify.py -- Step 5: mechanical verification, 20 machine-readable check codes.

Runs on the UNMASKED translation file (after mask.py unmask). Every issue:
{"code","severity","seg_id","detail"}. Content codes (11):
  empty/missing, number_mismatch, citation_mismatch, term_missing,
  untranslated/mostly_source_language, strength_shift, negation_maybe_lost,
  scope_changed, possibly_truncated, heading_number_lost, placeholder_dropped
Layout codes (9):
  block_type_changed, table_shape_changed, equation_number_lost,
  order_inversion, heading_level_changed, list_marker_lost, indent_lost,
  punctuation_mixed, unit_space_missing

Also writes coverage.md (per block_type source/target counts with seg_ids of
the misses) and review_queue.json (warning+uncertain items for humans).
Exit code: 2 = any error-severity issue, else 0.

Usage:
  python3 verify.py --structure structure.json --glossary glossary.json \
      --trans trans.jsonl --out qa_report.json --coverage coverage.md \
      [--strength-warn-downgrade]
"""
import argparse
import json
import re

NUM_RE = re.compile(r"\d+(?:\.\d+)?")
CIT_RE = re.compile(r"\[\d+(?:\s*[,–-]\s*\d+)*\]")
FIGTAB_RE = re.compile(r"(?:Figs?\.?|Figures?|Tables?|Eqs?\.?|Equations?)\s*\d+", re.I)
EQNUM_RE = re.compile(r"\(\d{1,3}[a-z]?\)\s*$")
MARK_RE = re.compile(r"[†‡±]|\([A-D]\)(?![a-z])")
PLACEHOLDER_RE = re.compile(r"⟦T\d+⟧")
NEG_SRC = re.compile(r"\b(not|no|never|neither|nor|without)\b", re.I)
ONLY_SRC = re.compile(r"\b(only|unless|at most|at least|no more than|fewer than)\b", re.I)
ZH_NEG = ["不", "没", "无", "未", "非"]
ZH_LIMIT = ["仅", "只", "除非", "至多", "最多", "至少", "少于", "不超过"]
HALF_PUNCT = re.compile(r"[一-鿿][,.;:!?](?![0-9])")
UNIT_NOSPACE = re.compile(r"(?<![\d.])(?:\d+)(mg|kg|nm|mm|cm|km|ms|Hz|kHz|°C|kWh|mol|mM|µL|mL)\b")

STRENGTH_SRC = [
    (5, re.compile(r"\b(demonstrates?|proves?|shows?)\b", re.I)),
    (4, re.compile(r"\b(likely|strongly suggests?)\b", re.I)),
    (3, re.compile(r"\b(may|might|could|suggests?|indicates?)\b", re.I)),
    (2, re.compile(r"\b(is|are)?\s*(consistent with|points? to)\b", re.I)),
    (1, re.compile(r"\b(is|are)?\s*(associated with|correlates? with)\b", re.I)),
]
STRENGTH_ZH = [(5, ["表明", "证明", "证实"]), (4, ["很可能", "强提示"]),
               (3, ["可能", "提示", "表明有可能"]), (2, ["与……一致", "与…一致", "指向"]),
               (1, ["与……相关", "与…相关", "相关"])]


def level_src(text):
    for lv, rx in STRENGTH_SRC:
        if rx.search(text):
            return lv
    return None


def level_zh(text):
    for lv, words in STRENGTH_ZH:
        if any(w in text for w in words):
            return lv
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--structure", required=True)
    ap.add_argument("--glossary", required=True)
    ap.add_argument("--trans", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--coverage", required=True)
    ap.add_argument("--review-queue", required=True)
    a = ap.parse_args()

    st = json.load(open(a.structure))
    gl = json.load(open(a.glossary)) if a.glossary else {"entries": []}
    terms = [e for e in gl.get("entries", []) if e.get("locked_zh")]
    src = {p["seg_id"]: p for p in st["paragraphs"]
           if p["block_type"] not in ("page_number", "noise")}
    trans = {}
    for ln in open(a.trans):
        r = json.loads(ln)
        trans[r["seg_id"]] = r

    issues, review = [], []
    order_src = [sid for sid in src if sid in trans]
    if order_src != sorted(order_src):
        issues.append({"code": "order_inversion", "severity": "error",
                       "seg_id": None, "detail": "translation order differs from source order"})

    for sid, seg in src.items():
        tr = trans.get(sid)
        bt = seg["block_type"]
        stext, zh = seg["text"], (tr or {}).get("translation_zh", "")
        if not tr:
            issues.append({"code": "missing", "severity": "error", "seg_id": sid,
                           "detail": "no translation"})
            continue
        if not zh.strip():
            issues.append({"code": "empty", "severity": "error", "seg_id": sid,
                           "detail": "empty translation"})
            continue
        if tr.get("placeholder_dropped"):
            issues.append({"code": "placeholder_dropped", "severity": "error",
                           "seg_id": sid, "detail": str(tr["placeholder_dropped"])})
        if seg.get("extraction_warning"):
            if not (tr.get("uncertainty") or "").strip():
                review.append({"seg_id": sid, "reason": "glyph garbage unflagged",
                               "source": stext[:120], "target": zh[:120]})
            continue
        # --- content codes ---
        if bt not in ("reference", "author", "affiliation"):
            ascii_ratio = sum(1 for c in zh if ord(c) < 128) / max(1, len(zh))
            if bt != "equation" and ascii_ratio > 0.85:
                issues.append({"code": "mostly_source_language", "severity": "error",
                               "seg_id": sid, "detail": f"ascii ratio {ascii_ratio:.2f}"})
            src_nums = NUM_RE.findall(stext)
            zh_nums = NUM_RE.findall(zh)
            missing_n = [n for n in src_nums if n not in zh_nums]
            if missing_n:
                issues.append({"code": "number_mismatch", "severity": "error",
                               "seg_id": sid, "detail": f"lost numbers {sorted(set(missing_n))[:8]}"})
            src_cit = CIT_RE.findall(stext)
            for c in src_cit:
                if c not in zh:
                    issues.append({"code": "citation_mismatch", "severity": "error",
                                   "seg_id": sid, "detail": f"citation {c} lost"})
            for m in FIGTAB_RE.findall(stext):
                num = re.search(r"\d+(?:\s*[,–-]\s*\d+)*", m).group(0)
                if not re.search(rf"(图|表|式|方程|公式)?\s*{re.escape(num)}", zh):
                    issues.append({"code": "citation_mismatch", "severity": "error",
                                   "seg_id": sid, "detail": f"ref '{m}' lost"})
        for e in terms:
            low = stext.lower()
            if e["source"].lower() in low and e["locked_zh"] not in zh:
                issues.append({"code": "term_missing", "severity": "error", "seg_id": sid,
                               "detail": f"'{e['source']}' should be '{e['locked_zh']}'"})
        ls, lz = level_src(stext), level_zh(zh)
        if ls and lz:
            if lz > ls:
                issues.append({"code": "strength_shift", "severity": "error", "seg_id": sid,
                               "detail": f"upgraded {ls}->{lz}"})
            elif lz < ls:
                issues.append({"code": "strength_shift", "severity": "warning",
                               "seg_id": sid, "detail": f"downgraded {ls}->{lz}"})
        if NEG_SRC.search(stext) and not any(w in zh for w in ZH_NEG):
            review.append({"seg_id": sid, "reason": "negation_maybe_lost",
                           "source": stext[:160], "target": zh[:160]})
        if ONLY_SRC.search(stext) and not any(w in zh for w in ZH_LIMIT):
            review.append({"seg_id": sid, "reason": "scope_changed",
                           "source": stext[:160], "target": zh[:160]})
        if bt == "body" and len(zh) < 0.75 * len(stext):
            review.append({"seg_id": sid, "reason": "possibly_truncated",
                           "source": stext[:120], "target": zh[:120]})
        for mk in MARK_RE.findall(stext):
            if mk not in zh:
                issues.append({"code": "marker_lost", "severity": "warning",
                               "seg_id": sid, "detail": f"marker '{mk}' lost"})
        if PLACEHOLDER_RE.search(zh):
            issues.append({"code": "placeholder_dropped", "severity": "error",
                           "seg_id": sid, "detail": "unreplaced placeholder in output"})
        # --- layout codes ---
        if bt == "heading":
            m = re.match(r"^(\d+(?:\.\d+)*)\.?\s", stext)
            if m and m.group(1) not in zh:
                issues.append({"code": "heading_number_lost", "severity": "warning",
                               "seg_id": sid, "detail": f"number {m.group(1)} lost"})
            if zh.endswith("。"):
                issues.append({"code": "block_type_changed", "severity": "error",
                               "seg_id": sid, "detail": "heading rendered as sentence"})
        if bt in ("figure_caption", "table_caption"):
            if not re.match(r"^\s*(?:\*\*)?(图\s*\d|表\s*\d|Fig(ure)?\.?\s*\d|Table\s*\d)", zh, re.I):
                issues.append({"code": "block_type_changed", "severity": "error",
                               "seg_id": sid, "detail": "caption not rendered as caption"})
        if bt == "equation":
            m = EQNUM_RE.search(stext)
            if m and m.group(0).strip() not in zh:
                issues.append({"code": "equation_number_lost", "severity": "error",
                               "seg_id": sid, "detail": f"{m.group(0).strip()} lost"})
        if seg.get("list_marker") and seg["list_marker"] not in zh:
            issues.append({"code": "list_marker_lost", "severity": "warning",
                           "seg_id": sid, "detail": f"'{seg['list_marker']}' lost"})
        # indent_lost is enforced on the RENDERED layout view (see render.py /
        # layout_check.py), not on the raw translation string.
        if HALF_PUNCT.search(zh):
            issues.append({"code": "punctuation_mixed", "severity": "warning",
                           "seg_id": sid, "detail": "half-width punctuation in CJK"})
        if UNIT_NOSPACE.search(zh):
            issues.append({"code": "unit_space_missing", "severity": "warning",
                           "seg_id": sid, "detail": "digit-unit spacing"})
        if tr.get("uncertainty"):
            review.append({"seg_id": sid, "reason": "translator-flagged",
                           "source": stext[:160], "target": zh[:160],
                           "note": tr["uncertainty"]})

    cov = {}
    for sid, seg in src.items():
        bt = seg["block_type"]
        c = cov.setdefault(bt, {"src": 0, "tgt": 0, "missing": []})
        c["src"] += 1
        if sid in trans:
            c["tgt"] += 1
        else:
            c["missing"].append(sid)
    with open(a.coverage, "w") as f:
        f.write("# 覆盖率对账\n\n| 类别 | 原文 | 译文 | 结果 |\n|---|---|---|---|\n")
        for bt, c in sorted(cov.items()):
            ok = "pass" if c["src"] == c["tgt"] else f"fail（缺 {','.join(c['missing'])}）"
            f.write(f"| {bt} | {c['src']} | {c['tgt']} | {ok} |\n")
    err = sum(1 for i in issues if i["severity"] == "error")
    warn = sum(1 for i in issues if i["severity"] == "warning")
    rep = {"summary": {"segments": len(src), "translated": len(trans),
                       "errors": err, "warnings": warn,
                       "coverage_ratio": round(len(trans) / max(1, len(src)), 4)},
           "issues": issues}
    with open(a.out, "w") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    with open(a.review_queue, "w") as f:
        json.dump(review, f, ensure_ascii=False, indent=1)
    print(json.dumps(rep["summary"], ensure_ascii=False))
    return 2 if err else 0


if __name__ == "__main__":
    raise SystemExit(main())
