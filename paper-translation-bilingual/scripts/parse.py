#!/usr/bin/env python3
"""parse.py -- Step 1: deterministic parsing & segmentation WITH layout attributes.

Text and structure come from pdftotext -tsv (word-level, complete -- the
pdftohtml -xml path demonstrably drops characters on some embedded fonts, so
it is used ONLY to recover font sizes by position matching; words without a
font match inherit their line's dominant size).

Every block stores two property sets (extracted once, cannot be recovered later):
  content : seg_id, page, bbox, block_type, section, text, continued_from
  layout  : level, indent_chars, align, line_count, col, font_size_rank,
            list_marker, table_shape

Font-size clustering decides hierarchy: biggest size = rank 1, the
char-weighted mode = body_rank. Two-column pages are detected by an empirical
gutter search and extracted header -> left column -> right column. Noise
(page numbers, arXiv stamps, copyright lines) is stripped. Glyph garbage
(non-ASCII noise OR Caesar-shifted all-caps) is flagged, never translated.
Cross-page/column continuations merge per v5 rules. Cached by file hash.

Requires poppler (pdftotext, pdftohtml, pdfinfo). Python >= 3.8 stdlib only.

Usage: python3 parse.py PAPER.pdf --out /app/work [--cache-dir /app/work/cache]
"""
import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

SENT_END = re.compile(r'[.!?;]["\'”\)\]]?\s*$')
CONJ_END = re.compile(r"(and|or|that|which|,|—|–)\s*$", re.I)
LIST_MARK = re.compile(r"^(\(\d+\)|\d+\.|[A-Z]\d?\.|\([a-z]\)|[•·▪–])\s+")
CAPTION_FIG = re.compile(r"^(Figure|Fig\.?)\s*(\d+)", re.I)
CAPTION_TAB = re.compile(r"^(Table|TABLE)\s*(\d+)")
HEAD_NUM = re.compile(r"^(\d+(?:\.\d+)*)\.?\s+\S")
REF_HEAD = re.compile(r"^(R\s*EFERENCES|References|B\s*IBLIOGRAPHY|Bibliography)\b")
ARXIV_MARK = re.compile(r"arXiv:\d{4}\.\d{4,5}(v\d+)?\s*(\[[^\]]*\])?\s*(\d{1,2}\s+\w+\s+\d{4})?")
NOISE = re.compile(r"^(©|Copyright|Permission to make)", re.I)
AFFIL = re.compile(r"university|institute|college|deepmind|laborator|academy|@|school of", re.I)
HEAD_WORDS = {"abstract", "keywords", "key words", "introduction", "background",
              "related work", "methods", "methodology", "experiments", "results",
              "discussion", "conclusion", "conclusions", "acknowledgments",
              "appendix", "supplementary material"}


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_garbage(text):
    if not text:
        return False
    ok = sum(1 for c in text if ord(c) < 128)
    if 1.0 - ok / len(text) > 0.35:
        return True
    alpha = [c for c in text if c.isalpha()]
    words = text.split()
    return len(alpha) >= 10 \
        and sum(c.islower() for c in alpha) / len(alpha) < 0.15 \
        and max((len(w) for w in words), default=0) >= 8


def tsv_rows(pdf, page, x=None, w=None):
    cmd = ["pdftotext", "-f", str(page), "-l", str(page), "-tsv"]
    if x is not None:
        cmd += ["-x", str(int(x)), "-y", "0", "-W", str(int(w)), "-H", "100000"]
    r = run(cmd + [pdf, "-"])
    rows = []
    for ln in r.stdout.splitlines()[1:]:
        f = ln.split("\t")
        if len(f) >= 12 and f[0] == "5" and f[11].strip():
            rows.append({"block": int(f[2]), "par": int(f[3]), "line": int(f[4]),
                         "left": float(f[6]), "top": float(f[7]),
                         "width": float(f[8]), "height": float(f[9]), "text": f[11]})
    return rows


def font_map(pdf, tmpdir, scale=1.5):
    """pdftohtml XML -> per-page [(top,left,size)] in PDF points (approx)."""
    base = os.path.join(tmpdir, "doc")
    run(["pdftohtml", "-xml", "-i", "-hidden", "-nodrm", pdf, base])
    path = base + ".xml"
    if not os.path.exists(path):
        return {}
    out = {}
    root = ET.parse(path).getroot()
    for pg in root.findall("page"):
        pnum = int(pg.get("number"))
        specs = {fs.get("id"): int(fs.get("size")) for fs in pg.findall("fontspec")}
        pts = []
        for te in pg.findall("text"):
            t = (te.text or "").strip()
            if t:
                pts.append((float(te.get("top")) / scale, float(te.get("left")) / scale,
                            specs.get(te.get("font"))))
        out[pnum] = pts
    return out


def size_for(words, fmap_page):
    sizes = []
    for wd in words:
        best, bd = None, 4.0
        for (t, l, s) in fmap_page:
            d = abs(t - wd["top"]) + abs(l - wd["left"])
            if d < bd:
                best, bd = s, d
        if best:
            sizes.append(best)
    return max(set(sizes), key=sizes.count) if sizes else None


def gutter_of(rows, W):
    if len(rows) < 60:
        return None
    best = None
    g = 0.42 * W
    while g <= 0.58 * W:
        lo, hi = g - 6, g + 6
        n = sum(1 for r in rows if r["left"] < hi and r["left"] + r["width"] > lo)
        if best is None or n < best[0]:
            best = (n, g)
        g += 2.0
    n, g = best
    left_n = sum(1 for r in rows if r["left"] + r["width"] <= g - 6)
    right_n = sum(1 for r in rows if r["left"] >= g + 6)
    if n <= 0.03 * len(rows) and left_n >= 0.2 * len(rows) and right_n >= 0.2 * len(rows):
        return g
    return None


def page_size(pdf, page):
    r = run(["pdfinfo", "-f", str(page), "-l", str(page), pdf])
    m = re.search(r"Page\s+\d+\s+size:\s+([\d.]+)\s*x\s*([\d.]+)", r.stdout)
    return (float(m.group(1)), float(m.group(2))) if m else (612.0, 792.0)


def page_count(pdf):
    r = run(["pdfinfo", pdf])
    return int(re.search(r"^Pages:\s+(\d+)", r.stdout, re.M).group(1))


def par_groups(rows):
    groups = {}
    for r in rows:
        groups.setdefault((r["block"], r["par"]), []).append(r)
    out = []
    for key in sorted(groups):
        ws = groups[key]
        lines = {}
        for w in ws:
            lines.setdefault(w["line"], []).append(w)
        line_list = []
        for lk in sorted(lines):
            lws = sorted(lines[lk], key=lambda w: w["left"])
            line_list.append({
                "text": " ".join(w["text"] for w in lws),
                "x0": min(w["left"] for w in lws),
                "x1": max(w["left"] + w["width"] for w in lws),
                "top": min(w["top"] for w in lws),
                "bottom": max(w["top"] + w["height"] for w in lws),
            })
        out.append({"lines": line_list,
                    "words": ws,
                    "x0": min(l["x0"] for l in line_list),
                    "x1": max(l["x1"] for l in line_list),
                    "top": min(l["top"] for l in line_list),
                    "bottom": max(l["bottom"] for l in line_list)})
    return sorted(out, key=lambda g: (g["top"], g["x0"]))


def classify(text, size, body_size, page, in_refs, seen_title, is_bottom):
    t = text.strip()
    if t.isdigit() and len(t) <= 4:
        return "page_number"
    if NOISE.match(t) or ARXIV_MARK.search(t):
        return "noise"
    if is_garbage(t):
        return "body"
    if not seen_title and page == 1:
        return "title"
    low = t.lower().strip()
    if REF_HEAD.match(t.replace("  ", " ")) or low.replace(" ", "") in ("references", "bibliography"):
        return "heading"
    if in_refs:
        return "reference"
    if CAPTION_FIG.match(t):
        return "figure_caption"
    if CAPTION_TAB.match(t):
        return "table_caption"
    m = HEAD_NUM.match(t)
    if m and len(t) < 100 and not re.search(r"[.!?]$", t):
        return "heading"
    if low in HEAD_WORDS or low.replace(" ", "") in {w.replace(" ", "") for w in HEAD_WORDS}:
        return "heading"
    if is_bottom and size < 0.85 * body_size and len(t) < 300:
        return "footnote"
    if size >= 1.3 * body_size and len(t) < 130 and not t.endswith("."):
        return "heading"
    if re.search(r"\(\d+[a-z]?\)\s*$", t) and len(t) < 200 and ("=" in t or "_" in t):
        return "equation"
    return "body"


def caption_split(grp):
    lns = grp["lines"]
    first = lns[0]["text"] if lns else ""
    if not (CAPTION_FIG.match(first) or CAPTION_TAB.match(first)):
        return [grp]
    for i in range(len(lns) - 1):
        cur, nxt = lns[i]["text"], lns[i + 1]["text"]
        if nxt[:1].islower() and (SENT_END.search(cur)
                                  or re.search(r"(Figures?|Tables?|\d)\s*$", cur)):
            a = dict(grp, lines=lns[:i + 1])
            b = dict(grp, lines=lns[i + 1:])
            return [a, b]
    return [grp]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--out", required=True)
    ap.add_argument("--cache-dir")
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    fhash = sha256(a.pdf)
    if a.cache_dir:
        os.makedirs(a.cache_dir, exist_ok=True)
        cached = os.path.join(a.cache_dir, f"structure_{fhash[:16]}.json")
        if os.path.exists(cached):
            import shutil
            shutil.copy(cached, os.path.join(a.out, "structure.json"))
            print(f"cache hit {fhash[:16]}")
            return

    n_pages = page_count(a.pdf)
    with tempfile.TemporaryDirectory() as tmp:
        fmap = font_map(a.pdf, tmp)

    # pass 1: font-size histogram
    char_by_size = {}
    page_rows = {}
    for p in range(1, n_pages + 1):
        rows = tsv_rows(a.pdf, p)
        page_rows[p] = rows
        fm = fmap.get(p, [])
        for r in rows:
            s = size_for([r], fm)
            if s:
                char_by_size[s] = char_by_size.get(s, 0) + len(r["text"])
    if char_by_size:
        size_desc = sorted(char_by_size, reverse=True)
        rank_of = {s: i + 1 for i, s in enumerate(size_desc)}
        body_size = max(char_by_size, key=char_by_size.get)
    else:
        size_desc, rank_of, body_size = [10], {10: 1}, 10
    body_rank = rank_of[body_size]
    char_w = body_size * 0.55

    blocks_all, in_refs, seen_title, seq = [], False, False, 0
    ocr_pages = []
    for p in range(1, n_pages + 1):
        W, H = page_size(a.pdf, p)
        rows = page_rows[p]
        if len("".join(r["text"] for r in rows)) < 80:
            ocr_pages.append(p)
        g = gutter_of(rows, W)
        regions = []
        if g:
            max_top = max(r["top"] for r in rows)
            cross = [r for r in rows if r["left"] < g + 6 and r["left"] + r["width"] > g - 6
                     and r["top"] < 0.35 * max_top]
            hb = max((r["top"] + r["height"] for r in cross), default=0.0) + 4
            if hb:
                regions.append((0, tsv_rows(a.pdf, p)))
                regions[-1] = (0, [r for r in rows if r["top"] < hb])
            regions.append((1, [r for r in rows if r["top"] >= hb and r["left"] < g]))
            regions.append((2, [r for r in rows if r["top"] >= hb and r["left"] >= g]))
        else:
            regions.append((0, rows))

        for col, rws in regions:
            if not rws:
                continue
            col_left = min(r["left"] for r in rws)
            col_right = max(r["left"] + r["width"] for r in rws)
            for grp in par_groups(rws):
                for blk in caption_split(grp):
                    lns = blk["lines"]
                    text = " ".join(l["text"] for l in lns)
                    text = ARXIV_MARK.sub("", text).strip()
                    if not text:
                        continue
                    ws = blk.get("words", [])
                    size = size_for(ws[:12], fmap.get(p, [])) or body_size
                    s_rank = rank_of.get(size, body_rank)
                    x0 = min(l["x0"] for l in lns)
                    x1 = max(l["x1"] for l in lns)
                    y0 = min(l["top"] for l in lns)
                    y1 = max(l["bottom"] for l in lns)
                    lm = LIST_MARK.match(lns[0]["text"])
                    ml, mr = x0 - col_left, col_right - x1
                    align = "center" if abs(ml - mr) < 0.05 * W and ml > 0.03 * W else "left"
                    seq += 1
                    rec = {
                        "seg_id": f"S{seq:04d}", "page": p,
                        "bbox": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
                        "block_type": None, "section": None, "text": text,
                        "continued_from": None,
                        "level": None,
                        "indent_chars": max(0, round((lns[0]["x0"] - col_left) / char_w)),
                        "align": align,
                        "line_count": len(lns),
                        "col": col,
                        "font_size_rank": s_rank,
                        "list_marker": lm.group(1) if lm else None,
                        "table_shape": None,
                    }
                    rec["block_type"] = classify(text, size, body_size, p,
                                                 in_refs, seen_title, y0 > 0.8 * H)
                    if rec["block_type"] == "body" and is_garbage(text):
                        rec["extraction_warning"] = "unreadable_glyph_text"
                    if rec["block_type"] == "title":
                        seen_title = True
                        rec["level"] = 1
                    if rec["block_type"] == "heading":
                        if REF_HEAD.match(text.replace("  ", " ")) or \
                                text.lower().replace(" ", "") in ("references", "bibliography"):
                            in_refs = True
                            rec["level"] = 1
                        else:
                            m = HEAD_NUM.match(text)
                            rec["level"] = (m.group(1).count(".") + 1) if m else 1
                    blocks_all.append(rec)

    # section path + author/affiliation refinement + continuation merge
    section_stack, merged = [], []
    i = 0
    while i < len(blocks_all):
        rec = blocks_all[i]
        if rec.get("empty") or rec["block_type"] == "noise":
            i += 1
            continue
        # poppler sometimes splits "1" and "Introduction": re-attach the number
        if rec["block_type"] == "page_number" and i + 1 < len(blocks_all) \
                and blocks_all[i + 1]["block_type"] == "heading" \
                and blocks_all[i + 1]["page"] == rec["page"] \
                and abs(blocks_all[i + 1]["bbox"][1] - rec["bbox"][1]) < 8:
            nxt = blocks_all[i + 1]
            nxt["text"] = rec["text"] + " " + nxt["text"]
            m = HEAD_NUM.match(nxt["text"])
            if m:
                nxt["level"] = m.group(1).count(".") + 1
            i += 1
            continue
        if rec["block_type"] == "body" and rec["page"] == 1 and not in_refs \
                and any(b["block_type"] == "title" for b in merged) \
                and not any(b["block_type"] in ("heading",) and "abstract" in (b["text"].lower())
                            for b in merged) \
                and len(rec["text"]) < 400 \
                and not any(b["block_type"] == "body" for b in merged):
            rec["block_type"] = "affiliation" if AFFIL.search(rec["text"]) else "author"
        if rec["block_type"] == "heading":
            lvl = rec["level"] or 1
            while len(section_stack) >= lvl:
                section_stack.pop()
            section_stack.append(rec["text"][:60])
        rec["section"] = "/".join(section_stack) if section_stack else None
        if merged and rec["block_type"] in ("body", "footnote") \
                and merged[-1]["block_type"] in ("body", "footnote") \
                and not merged[-1].get("extraction_warning") \
                and (not SENT_END.search(merged[-1]["text"])
                     or CONJ_END.search(merged[-1]["text"])
                     or merged[-1]["text"].count("(") > merged[-1]["text"].count(")")
                     or merged[-1]["text"].count("“") > merged[-1]["text"].count("”")) \
                and rec["text"][:1].islower() and rec["indent_chars"] <= 1:
            prev = merged[-1]
            prev["text"] += " " + rec["text"]
            prev["line_count"] += rec["line_count"]
            prev["page_end"] = rec["page"]
            prev["continued_from"] = [prev["seg_id"]]
            i += 1
            continue
        rec.setdefault("page_end", rec["page"])
        merged.append(rec)
        i += 1

    doc = {"source_pdf": os.path.basename(a.pdf), "file_hash": "sha256:" + fhash,
           "font_size_ranks": {str(s): r for s, r in rank_of.items()},
           "body_size": body_size, "body_rank": body_rank,
           "ocr_pages": ocr_pages, "paragraphs": merged}
    with open(os.path.join(a.out, "structure.json"), "w") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    if a.cache_dir:
        import shutil
        shutil.copy(os.path.join(a.out, "structure.json"),
                    os.path.join(a.cache_dir, f"structure_{fhash[:16]}.json"))
    kinds = {}
    for p in merged:
        kinds[p["block_type"]] = kinds.get(p["block_type"], 0) + 1
    print(json.dumps({"blocks": len(merged), "body_rank": body_rank, "types": kinds,
                      "ocr_pages": ocr_pages}, ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
