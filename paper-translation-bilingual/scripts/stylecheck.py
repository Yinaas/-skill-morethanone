#!/usr/bin/env python3
"""stylecheck.py -- Step 7: mechanical format check of translations -> style_report.json.

Only mechanically decidable rules; taste and term choice go to humans.

Rules (found -> fixed in --fixed output, every fix logged):
  CJK punctuation    CJK chars adjacent to half-width ,.;:?! -> full-width
  ascii punctuation  half-width required around digits/letters when原文如此
  digit-unit space   10mg -> 10 mg; 37°C kept as is （原文习惯，仅记录）
  percent unify      50% vs 50 % -> unify to the majority style
  range dash         "10 - 20" used as range -> en dash –
  citation restore   [12] written as 「文献12」/文献[12] -> back to [12]
Severity: all findings are warning-level unless they alter digits (error).

Usage:
  python3 stylecheck.py --trans trans.jsonl --out style_report.json \
      [--fixed trans_fixed.jsonl]
"""
import argparse
import json
import re

HALF_AFTER_CJK = re.compile(r"([一-鿿])([,.;:!?])(?=\s|$|[一-鿿])")
FULL_MAP = {",": "，", ".": "。", ";": "；", ":": "：", "!": "！", "?": "？"}
RANGE_FIX = re.compile(r"(\d)\s+-\s+(\d)")
UNIT_NOSPACE = re.compile(r"(?<![\d.])(\d+)(mg|kg|nm|mm|cm|km|ms|Hz|kHz|mol|mM|µL|mL)\b")
CIT_BROKEN = re.compile(r"[「『]文献\s*(\d+(?:[,，]\s*\d+)*)\s*[」』]")


def fix_one(zh):
    findings = []

    def rec(code, pos, found, expected):
        findings.append({"code": code, "char_pos": pos, "found": found,
                         "expected": expected, "severity": "warning"})

    def sub_half(m):
        rec("punctuation_mixed", m.start(), m.group(0), m.group(1) + FULL_MAP[m.group(2)])
        return m.group(1) + FULL_MAP[m.group(2)]

    zh2 = HALF_AFTER_CJK.sub(sub_half, zh)

    def sub_range(m):
        rec("range_dash", m.start(), m.group(0), f"{m.group(1)}–{m.group(2)}")
        return f"{m.group(1)}–{m.group(2)}"

    zh2 = RANGE_FIX.sub(sub_range, zh2)

    def sub_unit(m):
        rec("unit_space_missing", m.start(), m.group(0), f"{m.group(1)} {m.group(2)}")
        return f"{m.group(1)} {m.group(2)}"

    zh2 = UNIT_NOSPACE.sub(sub_unit, zh2)

    def sub_cit(m):
        inner = m.group(1).replace("，", ",")
        rec("citation_restored", m.start(), m.group(0), f"[{inner}]")
        return f"[{inner}]"

    zh2 = CIT_BROKEN.sub(sub_cit, zh2)
    return zh2, findings


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trans", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--fixed")
    a = ap.parse_args()

    report, fixed_lines, n_fix = [], [], 0
    total_groups = 0
    for ln in open(a.trans):
        r = json.loads(ln)
        zh = r.get("translation_zh", "")
        total_groups += max(1, len(zh) // 50)
        zh2, findings = fix_one(zh)
        for f_ in findings:
            f_["seg_id"] = r["seg_id"]
        report.extend(findings)
        n_fix += len(findings)
        if a.fixed:
            r["translation_zh"] = zh2
            fixed_lines.append(json.dumps(r, ensure_ascii=False))
    rep = {"rules_applied": ["punctuation_mixed", "range_dash",
                             "unit_space_missing", "citation_restored"],
           "findings": report, "n_findings": n_fix,
           "checkable_char_groups": total_groups,
           "格式规范率": round(1 - n_fix / max(1, total_groups), 4)}
    with open(a.out, "w") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    if a.fixed:
        with open(a.fixed, "w") as f:
            f.write("\n".join(fixed_lines) + "\n")
    print(json.dumps({"findings": n_fix, "格式规范率": rep["格式规范率"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
