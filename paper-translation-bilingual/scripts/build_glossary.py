#!/usr/bin/env python3
"""build_glossary.py -- Step 2: terminology decision ledger (v5 schema).

Entry schema:
  {term_id, source, category, locked_zh, first_at, alias,
   candidates:[{zh,basis,score}], decision, confidence, needs_human, locked}

Candidates are scored by frequency x n-gram length x document distribution
(number of distinct top-level sections covered). Take the top --max-entries.
The model (or term_lookup.py) then fills candidates/decision and locks.

Conflict rules enforced at lock time:
  * one-source-many-translations: a term may carry ONE locked_zh; anything
    else is rejected (must be reconciled before lock);
  * many-sources-one-translation: two different source terms may NOT share a
    locked_zh -- that conflates concepts (rejected with an error);
  * undecidable: locked_zh stays EMPTY and needs_human=true. Empty beats
    invented.

Sub-commands:
  extract STRUCTURE --out glossary.json [--max-entries 100]
  lock    glossary.json
"""
import argparse
import hashlib
import json
import re
import sys

ABBR_DEF = re.compile(r"([A-Z][A-Za-z][\w\- ]{2,60}?)\s*\(\s*([A-Za-z0-9][A-Za-z0-9\-]{1,9})\s*\)")
CAP_NGRAM = re.compile(r"\b([A-Z][a-zA-Z0-9]*(?:[ \-][A-Za-z0-9][a-zA-Z0-9]*){1,3})\b")
HYPHEN = re.compile(r"\b([a-z]+(?:-[a-z]+){1,3})\b")
QUOTED = re.compile(r"[“\"]([^“”\"]{3,50})[”\"]")
STOP_HEAD = {"The", "This", "These", "That", "Those", "We", "Our", "In", "On",
             "For", "With", "However", "Moreover", "Figure", "Table", "Section",
             "First", "Second", "Third", "Finally", "Given", "Since", "When",
             "While", "Although", "Because", "If", "It", "Its", "A", "An", "As"}


def trim_expansion(s):
    words = s.split()
    cut = 0
    for i, w in enumerate(words):
        if w.lower() in ("the", "a", "an") and i + 1 < len(words):
            cut = i + 1
    return " ".join(words[cut:]) or s


def extract(a):
    st = json.load(open(a.structure))
    paras = [p for p in st["paragraphs"]
             if p["block_type"] not in ("reference", "page_number", "noise")
             and not p.get("extraction_warning")]
    counts, first_seen, occ, sections = {}, {}, {}, {}

    def add(term, abbr, pid, sec, boost=0):
        key = term.lower()
        counts.setdefault(key, {"term": term, "abbr": None, "n": 0})
        if abbr and not counts[key]["abbr"]:
            counts[key]["abbr"] = abbr
        counts[key]["n"] += 1 + boost
        first_seen.setdefault(key, pid)
        occ.setdefault(key, []).append(pid)
        sections.setdefault(key, set()).add(sec or "")

    for p in paras:
        pid, text = p["seg_id"], p["text"]
        sec = (p.get("section") or "").split("/")[0]
        for m in ABBR_DEF.finditer(text):
            if any(c.isupper() for c in m.group(2)):
                add(trim_expansion(m.group(1).strip()), m.group(2), pid, sec, boost=2)
        for m in QUOTED.finditer(text):
            q = m.group(1).strip()
            if len(q.split()) <= 6 and not q.startswith(("Fig", "Tab")):
                add(q, None, pid, sec, boost=2)
        for m in CAP_NGRAM.finditer(text):
            t = m.group(1).strip()
            if t.split()[0] in STOP_HEAD or len(t) < 6:
                continue
            if not any(c.isupper() for c in t[1:]):
                continue
            add(t, None, pid, sec)
        for m in HYPHEN.finditer(text):
            add(m.group(1), None, pid, sec)

    scored = []
    for key, rec in counts.items():
        if rec["n"] < 2 and not rec["abbr"]:
            continue
        n_words = len(rec["term"].split())
        dist = len(sections[key])
        score = rec["n"] * (1 + 0.35 * (n_words - 1)) * (1 + 0.5 * dist)
        scored.append((score, key, rec))
    scored.sort(key=lambda x: -x[0])

    entries = []
    for i, (score, key, rec) in enumerate(scored[:a.max_entries], 1):
        pid = first_seen[key]
        first = next((p for p in paras if p["seg_id"] == pid), None)
        entries.append({
            "term_id": f"T{i:03d}", "source": rec["term"],
            "category": "quantity" if rec["abbr"] else "term",
            "locked_zh": "", "first_at": f"{(first or {}).get('section') or '?'}/{pid}",
            "alias": [rec["abbr"]] if rec["abbr"] else [],
            "candidates": [], "decision": "", "confidence": 0.0,
            "needs_human": False, "locked": False,
            "score": round(score, 2),
            "occurrences": sorted(set(occ[key])),
            "occurrence_count": rec["n"],
            "external_links": [],
        })
    doc = {"version": 5, "locked": False, "lock_hash": None,
           "note": "Fill candidates[{zh,basis,score}] + decision per entry; undecidable -> "
                   "locked_zh='' and needs_human=true (never invent). Two source terms "
                   "may not share one locked_zh.",
           "entries": entries}
    with open(a.out, "w") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    print(f"wrote {len(entries)} candidate entries -> {a.out}")


def lock(a):
    doc = json.load(open(a.glossary))
    missing, unresolved, shared = [], [], {}
    for e in doc["entries"]:
        zh = e.get("locked_zh", "")
        if not zh and not e.get("needs_human"):
            missing.append(e["source"])
        if not zh and e.get("needs_human"):
            unresolved.append(e["source"])
        if zh:
            shared.setdefault(zh, []).append(e["source"])
    dup = {z: terms for z, terms in shared.items() if len(terms) > 1}
    if missing:
        print(f"BLOCKED: no locked_zh and no needs_human flag: {missing[:8]}")
        return 2
    if dup:
        print(f"BLOCKED: many-sources-one-translation conflict: {dup}")
        return 2
    payload = json.dumps([[e["source"].lower(), e["locked_zh"]] for e in doc["entries"]],
                         ensure_ascii=False, sort_keys=True)
    doc["locked"] = True
    doc["lock_hash"] = hashlib.sha256(payload.encode()).hexdigest()[:16]
    doc["untranslated_terms"] = unresolved
    for e in doc["entries"]:
        e["locked"] = bool(e["locked_zh"])
    with open(a.glossary, "w") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    print(f"locked {sum(e['locked'] for e in doc['entries'])} terms, "
          f"{len(unresolved)} left empty for human review, hash {doc['lock_hash']}")
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract")
    e.add_argument("structure")
    e.add_argument("--out", required=True)
    e.add_argument("--max-entries", type=int, default=100)
    l = sub.add_parser("lock")
    l.add_argument("glossary")
    a = ap.parse_args()
    return extract(a) if a.cmd == "extract" else lock(a)


if __name__ == "__main__":
    sys.exit(main())
