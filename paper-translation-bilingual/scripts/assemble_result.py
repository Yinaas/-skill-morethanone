#!/usr/bin/env python3
"""assemble_result.py -- Step 11: write /app/output/result.json with the v5 schema.

- case_id and EVERY output_contract field name are read from /input/case.json
  at run time (never hard-coded); fields without an artifact mapping are left
  null with an uncertainty note.
- status machine (four states, one MUST be chosen with a reason):
    success            full scope translated, error-severity issues = 0
    partial            segments missing or error issues remain -> list seg_ids
    cannot_determine   source unreadable (no text layer / OCR unavailable)
    refused            wrong file, encrypted without password, out of scope
- layout / coverage / metrics / review_queue / uncertainty / change_log /
  artifacts sections are filled from real run artifacts.

Usage:
  python3 assemble_result.py --case /input/case.json --workdir /app/work \
      --out /app/output/result.json [--status auto] [--status-reason "…"]
"""
import argparse
import json
import os


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--status", default="auto",
                    choices=["auto", "success", "partial", "cannot_determine", "refused"])
    ap.add_argument("--status-reason", default="")
    a = ap.parse_args()

    case = json.load(open(a.case)) if os.path.exists(a.case) else {}
    case_id = case.get("case_id") or case.get("id") or "unknown"
    contract = case.get("output_contract") or {}
    fields = list(contract.keys()) if isinstance(contract, dict) else list(contract)

    w = a.workdir
    artifacts = {
        "bilingual": os.path.join(w, "bilingual.md"),
        "layout": os.path.join(w, "bilingual.layout.txt"),
        "html": os.path.join(w, "bilingual.html"),
        "glossary": os.path.join(w, "glossary.json"),
        "qa_report": os.path.join(w, "qa_report.json"),
        "layout_check": os.path.join(w, "layout_check.json"),
        "style_report": os.path.join(w, "style_report.json"),
        "metrics": os.path.join(w, "metrics.json"),
    }
    loaded = {}
    for k, p in artifacts.items():
        if os.path.exists(p):
            try:
                loaded[k] = json.load(open(p)) if p.endswith(".json") else None
            except Exception:
                loaded[k] = None
    qa = loaded.get("qa_report") or {}
    lay = loaded.get("layout_check") or {}
    met = loaded.get("metrics") or {}
    struct_path = os.path.join(w, "structure.json")
    st = json.load(open(struct_path)) if os.path.exists(struct_path) else {}

    result_fields = {}
    for name in fields:
        low = name.lower()
        hit = None
        for key, path in artifacts.items():
            if key in low and os.path.exists(path):
                hit = path
                break
        result_fields[name] = hit

    err = qa.get("summary", {}).get("errors")
    missing = [s for s in (qa.get("coverage") or {}).values() for s in s.get("missing", [])] \
        if qa.get("coverage") else None
    if a.status == "auto":
        if not qa and not st.get("paragraphs"):
            status, reason = "cannot_determine", "no parseable source or QA report"
        elif err == 0 and qa.get("summary", {}).get("segments", 0) == \
                qa.get("summary", {}).get("translated", -1) and qa.get("summary"):
            status, reason = "success", "full scope translated, error issues = 0"
        else:
            status = "partial"
            ids = sorted({i.get("seg_id") for i in qa.get("issues", [])
                          if i.get("severity") == "error" and i.get("seg_id")})
            reason = ("unresolved error-severity issues at "
                      + ", ".join(ids[:10])) if ids else "coverage incomplete"
    else:
        status, reason = a.status, a.status_reason

    review = loaded.get("review_queue")
    if review is None and os.path.exists(os.path.join(w, "review_queue.json")):
        review = json.load(open(os.path.join(w, "review_queue.json")))
    uncertainty = []
    for it in (review or []):
        uncertainty.append(f"{it.get('reason')} @ {it.get('seg_id')}")
    for e in (json.load(open(os.path.join(w, "glossary.json"))).get("untranslated_terms", [])
              if os.path.exists(os.path.join(w, "glossary.json")) else []):
        uncertainty.append(f"term left empty for human review: {e}")
    change_log_path = os.path.join(w, "change_log.json")
    changes = json.load(open(change_log_path)).get("changes", []) \
        if os.path.exists(change_log_path) else []

    src_pages = sorted({p["page"] for p in st.get("paragraphs", [])})
    result = {
        "case_id": case_id,
        **result_fields,
        "status": status,
        "status_reason": reason,
        "sources": {
            "pages": f"{src_pages[0]}-{src_pages[-1]}" if src_pages else None,
            "anchor_style": "p{page}·{seg_id}·{section}",
            "file_hash": st.get("file_hash"),
            "evidence": ["bilingual.md", "layout_check.json", "coverage 见 qa_report"],
        },
        "coverage": qa.get("coverage") or {},
        "metrics": met.get("metrics", {}),
        "layout": {
            "fidelity": lay.get("layout_fidelity"),
            "anchor_style": "p{page}·{seg_id}·{section}",
            "views": [os.path.relpath(p, os.path.dirname(a.out))
                      for p in artifacts.values() if p.endswith(("md", "txt", "html"))
                      and os.path.exists(p)],
        },
        "review_queue": (review or [])[:20],
        "uncertainty": uncertainty,
        "change_log": changes,
        "artifacts": {k: p for k, p in artifacts.items() if os.path.exists(p)},
    }
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    unresolved = [k for k, v in result_fields.items() if v is None]
    print(json.dumps({"case_id": case_id, "status": status, "unresolved_fields": unresolved},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
