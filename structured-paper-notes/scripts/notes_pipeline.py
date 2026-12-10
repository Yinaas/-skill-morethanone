#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
notes_pipeline.py -- deterministic pipeline for the "Paper Summaries and
Structured Notes" skill (Playground challenge product-arena-06-6d8cf72b).

Three modes:
  --mode prepare   : discover input -> extract text (layered, degrading) ->
                     segment sections/paragraphs -> score field candidates ->
                     write worksheet batches + placeholder result.json
  --mode finalize  : validate generated notes (coverage, conservation,
                     anchor re-sourcing, number/citation fidelity, hedge
                     fidelity) -> fill uncovered sections with an extractive
                     baseline -> reflect the case output_contract ->
                     write result.json / evidence.json / run_report.json
  --mode all       : prepare; if no generated content exists, degrade to a
                     deterministic extractive baseline; then finalize.

Hard rules honored here:
  * standard library only; optional third-party parsers are imported
    opportunistically and skipped when absent;
  * zero model calls, zero network access;
  * deterministic output: repeated runs on identical input produce
    byte-identical result.json (wall-clock only appears in run_report.json);
  * a placeholder result.json is written before any heavy work, so a
    timeout kill still leaves a valid, honest partial result;
  * ASCII-only progress logs (stdout may be a cp936 console).
"""

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
import unicodedata

VERSION = "1.0.0"
SKILL_NAME = "structured-paper-notes"

# --------------------------------------------------------------------------
# Resources (JSON files under ../resources; built-in defaults mirror them so
# the script still runs if only this file was copied).
# --------------------------------------------------------------------------

DEFAULT_NOTE_FIELDS = {
    "fields": [
        {"name": "research_question",
         "keywords": ["aim", "aims to", "objective", "hypothesis", "research question",
                      "we ask", "we propose", "we investigate", "we address",
                      "to what extent", "whether", "seeks to", "goal of this",
                      "purpose of this", "we study"],
         "sections": ["abstract", "introduction"],
         "sentinel": "not reported"},
        {"name": "data",
         "keywords": ["dataset", "data set", "corpus", "benchmark", "sample", "samples",
                      "cohort", "participants", "subjects", "we collected", "we use data",
                      "training set", "test set", "database", "survey of", "records",
                      "observations", "experimental data", "we gathered"],
         "sections": ["abstract", "methods", "methodology", "materials", "experiments",
                      "experimental setup", "data"],
         "sentinel": "not reported"},
        {"name": "methods",
         "keywords": ["we use", "we used", "we develop", "we present", "method",
                      "approach", "procedure", "protocol", "algorithm", "model",
                      "framework", "we combine", "we train", "we implement",
                      "pipeline", "technique", "we perform"],
         "sections": ["methods", "methodology", "materials", "approach", "model",
                      "experimental setup", "abstract"],
         "sentinel": "not reported"},
        {"name": "findings",
         "keywords": ["we find", "we found", "results show", "we observe", "observed",
                      "significantly", "outperform", "achieves", "achieved", "improves",
                      "improvement", "accuracy", "increase", "decrease", "reduction",
                      "we demonstrate", "our results", "we report"],
         "sections": ["results", "experiments", "evaluation", "abstract", "discussion"],
         "sentinel": "not reported"},
        {"name": "conclusions",
         "keywords": ["we conclude", "conclusion", "in summary", "in conclusion",
                      "overall", "taken together", "our work shows", "this work shows",
                      "demonstrates that", "suggests that", "implications"],
         "sections": ["conclusion", "conclusions", "discussion", "abstract",
                      "conclusion and future work"],
         "sentinel": "not reported"},
        {"name": "limitations",
         "keywords": ["limitation", "limitations", "limited to", "caveat", "future work",
                      "does not", "do not", "cannot", "fails to", "however", "drawback",
                      "shortcoming", "remains unclear", "beyond the scope", "we leave",
                      "threat to validity", "generaliz"],
         "sections": ["limitations", "discussion", "conclusion", "threats to validity",
                      "conclusion and future work"],
         "sentinel": "not reported"}
    ],
    "candidates_per_field": 6
}

DEFAULT_POINT_TYPES = {
    "types": ["RQ", "DATA", "METHOD", "RESULT", "CONCLUSION", "LIMITATION",
              "DEFINITION", "RELATION", "GAP", "NOTE"],
    "reserved_script_type": "BASELINE",
    "fallback_type": "NOTE"
}

DEFAULT_CONTRACT_ALIASES = {
    "structured_card": "paper_card",
    "paper_structured_card": "paper_card",
    "card": "paper_card",
    "chapter_notes": "section_notes",
    "chapter_summaries": "section_notes",
    "section_summaries": "section_notes",
    "notes": "section_notes",
    "knowledge_points": "key_points",
    "knowledge_items": "key_points",
    "keypoints": "key_points",
    "caveats": "limitations",
    "limitation_notes": "limitations",
    "coverage_report": "coverage",
    "evidence_anchors": "evidence",
    "anchors": "evidence",
    "note_markdown": "notes_markdown",
    "markdown_notes": "notes_markdown",
    "markdown": "notes_markdown",
    "terminology": "glossary",
    "terms": "glossary",
    "search_index": "index",
    "index": "index",
    "status": "status",
    "sources": "sources",
    "uncertainty": "uncertainty"
}

DEFAULT_HEDGE_WORDS = {
    "words": ["may", "might", "could", "suggests", "suggest", "suggesting",
              "indicates", "indicate", "appears", "appear", "likely", "possibly",
              "perhaps", "potentially", "approximately", "about", "around",
              "roughly", "nearly", "tends to", "tend to", "seems", "seem",
              "up to", "at most", "at least", "on average"]
}

DEFAULT_SECTION_KEYWORDS = {
    "known_headings": ["abstract", "introduction", "background", "related work",
                       "methods", "methodology", "materials and methods", "materials",
                       "approach", "model", "experiments", "experimental setup",
                       "experimental design", "evaluation", "results",
                       "results and discussion", "discussion", "conclusion",
                       "conclusions", "conclusion and future work", "limitations",
                       "threats to validity", "data", "datasets", "analysis",
                       "preliminaries", "overview", "implementation"],
    "navigation_headings": ["references", "bibliography", "acknowledgments",
                            "acknowledgements", "acknowledgment", "appendix",
                            "appendices", "supplementary material",
                            "supplementary materials", "author contributions",
                            "funding", "conflicts of interest", "conflict of interest",
                            "ethical statement", "data availability",
                            "code availability", "footnotes"],
    "max_heading_chars": 90
}

# --------------------------------------------------------------------------
# Small utilities
# --------------------------------------------------------------------------

def log(msg):
    try:
        sys.stdout.write("[pipeline] %s\n" % msg)
        sys.stdout.flush()
    except Exception:
        pass  # never let logging kill the run

def norm_text(s):
    if s is None:
        return ""
    s = unicodedata.normalize("NFKC", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()

def norm_key(s):
    return norm_text(s).lower()

def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return default

def write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)

def write_text(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)

def ensure_dir(path):
    os.makedirs(path, exist_ok=True)
    return path

def dir_writable(path):
    try:
        ensure_dir(path)
        probe = os.path.join(path, ".write_probe")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
        return True
    except Exception:
        return False

def sha1_of(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

def sentence_split(text):
    text = norm_text(text)
    if not text:
        return []
    parts = re.split(r"(?<=[.!?。！？])\s+(?=[A-Z0-9\"'(\[])", text)
    out = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        # merge very short fragments with previous sentence
        if out and len(p) < 25 and not re.search(r"[.!?。！？]$", out[-1]):
            out[-1] = out[-1] + " " + p
        else:
            out.append(p)
    return out

NUMBER_RE = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?%?")
CIT_BRACKET_RE = re.compile(r"\[(\d+(?:\s*[-,]\s*\d+)*)\]")
CIT_AUTHORYEAR_RE = re.compile(r"\(([A-Z][A-Za-z\-]+(?:\s+et\s+al\.?)?(?:\s+and\s+[A-Z][A-Za-z\-]+)?,?\s+(\d{4})[a-z]?)\)")

def extract_numbers(text):
    return [m.group(0) for m in NUMBER_RE.finditer(text or "")]

# --------------------------------------------------------------------------
# Layered PDF extraction
# --------------------------------------------------------------------------
# Page record: {"page": int(1-based), "width": float, "height": float,
#               "blocks": [{"block_id": "p<P>-b<N>", "bbox": [x0,y0,x1,y1],
#                           "text": str, "sizes": [float]}]}
# bbox convention: PDF user space, origin bottom-left, y up, unit = pt.

def extract_with_pdfminer(path):
    from pdfminer.high_level import extract_pages  # noqa
    from pdfminer.layout import LTTextContainer, LTTextLine, LTChar  # noqa
    pages = []
    for pno, layout in enumerate(extract_pages(path), start=1):
        blocks = []
        bidx = 0
        for el in layout:
            if not isinstance(el, LTTextContainer):
                continue
            txt = el.get_text()
            if not norm_text(txt):
                continue
            sizes = []
            line_sizes = []
            try:
                for line in el:
                    if isinstance(line, LTTextLine):
                        lsizes = [round(ch.size, 2) for ch in line
                                  if isinstance(ch, LTChar)]
                        line_sizes.append(max(lsizes) if lsizes else 0.0)
                        sizes.extend(lsizes)
            except Exception:
                pass
            bidx += 1
            blocks.append({"block_id": "p%d-b%d" % (pno, bidx),
                           "bbox": [round(el.x0, 1), round(el.y0, 1),
                                    round(el.x1, 1), round(el.y1, 1)],
                           "text": txt.strip(), "sizes": sizes,
                           "line_sizes": line_sizes})
        pages.append({"page": pno, "width": float(layout.width),
                      "height": float(layout.height), "blocks": blocks})
    return pages, "pdfminer"

def order_lines_columns(line_objs, width):
    """Column-aware reading order. If a page shows a two-column layout (>=3
    lines clearly left and >=3 clearly right of the central gap), lines are
    emitted band by band: full-width lines (title, abstracts, tables) stay in
    vertical position and act as band separators; within a band the left
    column comes before the right column. Single-column pages are returned
    unchanged."""
    if len(line_objs) < 6:
        return line_objs
    mid = 0.5 * width
    eps = 0.06 * width
    left, right, full = [], [], []
    for l in line_objs:
        # "full-width" requires the line to actually cover the central gap AND
        # be wide; a body line whose formula spills across the gap must not
        # become a band separator
        if l["x0"] < mid - eps and l["x1"] > mid + eps and \
                (l["x1"] - l["x0"]) >= 0.55 * width:
            full.append(l)
        elif l["x1"] <= mid + eps:
            left.append(l)
        else:
            right.append(l)
    if len(left) < 3 or len(right) < 3:
        return line_objs
    full_ids = {id(l) for l in full}
    out = []
    band = []

    def flush():
        lcol = sorted((l for l in band if id(l) not in full_ids
                       and l["x1"] <= mid + eps), key=lambda l: -l["y"])
        rcol = sorted((l for l in band if id(l) not in full_ids
                       and l["x1"] > mid + eps), key=lambda l: -l["y"])
        out.extend(lcol)
        out.extend(rcol)
        del band[:]

    for l in line_objs:  # already sorted top-to-bottom
        if id(l) in full_ids:
            flush()
            out.append(l)
        else:
            band.append(l)
    flush()
    return out

def extract_with_pypdf(path):
    import pypdf  # noqa
    reader = pypdf.PdfReader(path)
    if getattr(reader, "is_encrypted", False):
        try:
            reader.decrypt("")
        except Exception:
            raise RuntimeError("pdf_encrypted")
    outline_titles = []
    try:
        def walk(items):
            for it in items:
                if isinstance(it, list):
                    walk(it)
                else:
                    try:
                        pg = reader.get_destination_page_number(it)
                        outline_titles.append((norm_text(str(it.title)), pg + 1))
                    except Exception:
                        pass
        walk(reader.outline)
    except Exception:
        pass
    pages = []
    for pno, page in enumerate(reader.pages, start=1):
        mb = page.mediabox
        width = float(mb.width)
        height = float(mb.height)
        chunks = []

        def visitor(txt, cm, tm, font_dict, font_size):
            t = txt or ""
            if not t.strip():
                return
            x = tm[4]
            y = tm[5]
            fs = font_size or 0
            chunks.append({"x": float(x), "y": float(y),
                           "fs": float(fs) if fs else 0.0, "text": t})
        try:
            page.extract_text(visitor_text=visitor)
        except TypeError:
            # very old pypdf: no visitor support
            txt = page.extract_text() or ""
            blocks = [{"block_id": "p%d-b1" % pno, "bbox": [0, 0, width, height],
                       "text": txt.strip(), "sizes": []}]
            pages.append({"page": pno, "width": width, "height": height,
                          "blocks": blocks, "outline_titles": outline_titles})
            continue
        # group chunks into lines by y proximity AND x adjacency; chunks on
        # the same baseline but separated by a column gap must never merge
        def chunk_xend(c):
            return c["x"] + 0.6 * max(c["fs"], 1.0) * max(len(c["text"]), 1)
        chunks.sort(key=lambda c: (-round(c["y"], 1), c["x"]))
        lines = []
        for c in chunks:
            placed = False
            for ln in lines[-4:]:
                if abs(ln["y"] - c["y"]) > max(2.0, 0.6 * max(c["fs"], ln["fs"], 1.0)):
                    continue
                gap = c["x"] - ln["x_end"]
                if gap >= -1.0 and gap <= max(2.5 * max(c["fs"], 1.0), 3.0):
                    ln["chunks"].append(c)
                    ln["x_end"] = max(ln["x_end"], chunk_xend(c))
                    ln["y"] = (ln["y"] * ln["n"] + c["y"]) / (ln["n"] + 1)
                    ln["n"] += 1
                    placed = True
                    break
            if not placed:
                lines.append({"y": c["y"], "n": 1, "fs": c["fs"],
                              "x_end": chunk_xend(c), "chunks": [c]})
        lines.sort(key=lambda l: -l["y"])
        # merge line chunks left to right
        line_objs = []
        for ln in lines:
            ln["chunks"].sort(key=lambda c: c["x"])
            txt = "".join(c["text"] for c in ln["chunks"])
            x0 = min(c["x"] for c in ln["chunks"])
            x1 = max(c["x"] + 0.6 * max(c["fs"], 1.0) * max(len(c["text"]), 1)
                     for c in ln["chunks"])
            sizes = [c["fs"] for c in ln["chunks"] if c["fs"]]
            line_objs.append({"y": ln["y"], "text": txt, "x0": x0, "x1": x1,
                              "fs": max(sizes) if sizes else 0.0, "sizes": sizes})
        line_objs = order_lines_columns(line_objs, width)
        # group lines into blocks by vertical gap
        gaps = []
        for a, b in zip(line_objs, line_objs[1:]):
            gaps.append(abs(a["y"] - b["y"]))
        med_gap = sorted(gaps)[len(gaps) // 2] if gaps else 12.0
        blocks = []
        cur = None
        bidx = 0
        for ln in line_objs:
            fs_jump = False
            if cur is not None:
                prev_fs = cur["last_fs"]
                if prev_fs and ln["fs"] and \
                        (ln["fs"] >= 1.25 * prev_fs or prev_fs >= 1.25 * ln["fs"]):
                    fs_jump = True  # heading/body boundary: never merge
            if cur is None or fs_jump or \
                    abs(cur["last_y"] - ln["y"]) > 1.8 * max(med_gap, 1.0):
                bidx += 1
                cur = {"block_id": "p%d-b%d" % (pno, bidx), "lines": [ln],
                       "last_y": ln["y"], "last_fs": ln["fs"]}
                blocks.append(cur)
            else:
                cur["lines"].append(ln)
                cur["last_y"] = ln["y"]
                cur["last_fs"] = ln["fs"]
        out_blocks = []
        for b in blocks:
            xs0 = [l["x0"] for l in b["lines"]]
            xs1 = [l["x1"] for l in b["lines"]]
            ys = [l["y"] for l in b["lines"]]
            fss = [s for l in b["lines"] for s in l["sizes"]]
            txt = "\n".join(l["text"] for l in b["lines"]).strip()
            if not norm_text(txt):
                continue
            y1 = max(ys) + (max(fss) if fss else 10.0)
            y0 = min(ys) - 2.0
            out_blocks.append({"block_id": b["block_id"],
                               "bbox": [round(min(xs0), 1), round(max(y0, 0.0), 1),
                                        round(min(max(xs1), width), 1),
                                        round(min(y1, height), 1)],
                               "text": txt, "sizes": fss,
                               "line_sizes": [l["fs"] for l in b["lines"]]})
        pages.append({"page": pno, "width": width, "height": height,
                      "blocks": out_blocks, "outline_titles": outline_titles})
    return pages, "pypdf"

def extract_with_pdftotext(path):
    tmp_prefix = None
    try:
        import tempfile
        fd, tmp_prefix = tempfile.mkstemp(suffix="-pdftotext")
        os.close(fd)
        subprocess.run(["pdftotext", "-enc", "UTF-8", path, tmp_prefix],
                       check=True, capture_output=True, timeout=300)
        with open(tmp_prefix, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    finally:
        if tmp_prefix and os.path.exists(tmp_prefix):
            try:
                os.remove(tmp_prefix)
            except OSError:
                pass
    raw_pages = content.split("\f")
    pages = []
    for pno, raw in enumerate(raw_pages, start=1):
        paras = [p.strip() for p in re.split(r"\n\s*\n", raw) if norm_text(p)]
        blocks = []
        for bidx, p in enumerate(paras, start=1):
            blocks.append({"block_id": "p%d-b%d" % (pno, bidx),
                           "bbox": None, "text": p, "sizes": []})
        if blocks or pno < len(raw_pages):
            pages.append({"page": pno, "width": 612.0, "height": 792.0,
                          "blocks": blocks})
    while pages and not pages[-1]["blocks"]:
        pages.pop()
    return pages, "pdftotext"

def extract_with_ocr(path, issues):
    """OCR fallback for scanned PDFs: pdftoppm + tesseract, only if both exist.
    No network; honest failure when tools are missing."""
    if not (shutil.which("pdftoppm") and shutil.which("tesseract")):
        issues.append("scanned_no_text_layer_and_no_ocr_tools")
        return None
    import tempfile
    tmpdir = tempfile.mkdtemp(prefix="ocr-")
    try:
        prefix = os.path.join(tmpdir, "pg")
        subprocess.run(["pdftoppm", "-r", "200", "-gray", "-png", path, prefix],
                       check=True, capture_output=True, timeout=600)
        imgs = sorted(f for f in os.listdir(tmpdir) if f.endswith(".png"))
        pages = []
        for pno, img in enumerate(imgs, start=1):
            out = subprocess.run(["tesseract", os.path.join(tmpdir, img), "stdout",
                                  "-l", "eng"], capture_output=True, timeout=300)
            txt = out.stdout.decode("utf-8", errors="replace")
            paras = [p.strip() for p in re.split(r"\n\s*\n", txt) if norm_text(p)]
            blocks = [{"block_id": "p%d-b%d" % (pno, i),
                       "bbox": None, "text": p, "sizes": []}
                      for i, p in enumerate(paras, start=1)]
            pages.append({"page": pno, "width": 612.0, "height": 792.0,
                          "blocks": blocks})
        if pages:
            issues.append("ocr_used_text_layer_absent")
            return pages, "ocr"
        return None
    except Exception as exc:
        issues.append("ocr_failed:%s" % type(exc).__name__)
        return None
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

def extract_text_file(path):
    with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
        content = f.read()
    paras = [p.strip() for p in re.split(r"\n\s*\n", content) if norm_text(p)]
    blocks = [{"block_id": "p1-b%d" % i, "bbox": None, "text": p, "sizes": []}
              for i, p in enumerate(paras, start=1)]
    return [{"page": 1, "width": 612.0, "height": 792.0, "blocks": blocks}], "plain_text"

def extract_material(path, issues):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".txt", ".md"):
        return extract_text_file(path)
    errors = []
    for fn in (extract_with_pdfminer, extract_with_pypdf, extract_with_pdftotext):
        try:
            pages, name = fn(path)
            total_chars = sum(len(b["text"]) for p in pages for b in p["blocks"])
            if total_chars >= 20:
                return pages, name
            errors.append("%s:no_text" % name)
        except ImportError:
            errors.append("%s:absent" % fn.__name__)
        except Exception as exc:
            errors.append("%s:%s" % (fn.__name__, type(exc).__name__))
            if "encrypt" in str(exc).lower():
                issues.append("pdf_encrypted_or_restricted")
                return None, "failed"
    # scanned or image-only: try OCR
    res = extract_with_ocr(path, issues)
    if res:
        return res
    issues.append("extraction_failed:" + ";".join(errors))
    return None, "failed"

# --------------------------------------------------------------------------
# Section segmentation
# --------------------------------------------------------------------------

def looks_numbered_heading(line):
    m = re.match(r"^\s*(\d+(?:\.\d+)*)\s+([A-Z][^\n]{1,80})$", line)
    if m:
        return m.group(2).strip()
    m = re.match(r"^\s*([IVX]+)\.?\s+([A-Z][^\n]{1,80})$", line)
    if m:
        return m.group(2).strip()
    return None

def remove_boilerplate_lines(pages):
    """Drop running headers/footers: identical normalised lines recurring on
    many pages (journal footers, page headers, license lines). A line is
    boilerplate when it appears on >= 3 pages and >= 30% of all pages."""
    if not pages:
        return 0
    npages = len(pages)
    line_pages = {}
    for p in pages:
        seen = set()
        for b in p["blocks"]:
            for line in b["text"].split("\n"):
                t = norm_key(line)
                if t and t not in seen:
                    seen.add(t)
                    line_pages.setdefault(t, set()).add(p["page"])
    threshold = max(3, int(math.ceil(0.3 * npages)))
    boiler = {t for t, pgs in line_pages.items() if len(pgs) >= threshold}
    if not boiler:
        return 0
    removed = 0
    for p in pages:
        new_blocks = []
        for b in p["blocks"]:
            lines = b["text"].split("\n")
            sizes = b.get("line_sizes") or []
            keep = [(i, ln) for i, ln in enumerate(lines)
                    if norm_key(ln) not in boiler]
            removed += len(lines) - len(keep)
            if not keep:
                continue
            b["text"] = "\n".join(ln for _, ln in keep)
            if sizes:
                b["line_sizes"] = [sizes[i] for i, _ in keep if i < len(sizes)]
            new_blocks.append(b)
        p["blocks"] = new_blocks
    return removed

def classify_headings(pages, res):
    """Detect section headings using three signals and cross-validation:
    (a) numbered-heading pattern, (b) known section names, (c) font-size
    outliers (short lines larger than the median body size), plus PDF
    outline titles when pypdf supplied them. A heading is accepted on one
    strong signal (a/b/outline) or on the font signal combined with a
    title-case shape."""
    known = set(res["section_keywords"]["known_headings"]) | \
            set(res["section_keywords"]["navigation_headings"])
    nav = set(res["section_keywords"]["navigation_headings"])
    max_len = res["section_keywords"]["max_heading_chars"]

    outline_titles = []
    for p in pages:
        for t, pg in p.get("outline_titles", []) or []:
            if t:
                outline_titles.append((norm_key(t), pg))

    # median body font size
    all_sizes = sorted(s for p in pages for b in p["blocks"] for s in b.get("sizes", []))
    med_size = all_sizes[len(all_sizes) // 2] if all_sizes else 0.0

    headings = []  # (page, block_id, line_index, title, signals)
    for p in pages:
        for b in p["blocks"]:
            lines = b["text"].split("\n")
            line_sizes = b.get("line_sizes") or []
            for li, line in enumerate(lines):
                t = norm_text(line)
                if not t or len(t) > max_len:
                    continue
                signals = []
                numbered = looks_numbered_heading(t)
                if numbered:
                    signals.append("numbered")
                    cand = numbered
                else:
                    cand = t
                key = norm_key(re.sub(r"^\d+(?:\.\d+)*\s*", "", cand).strip(" .:"))
                if key in known:
                    signals.append("known")
                line_fs = line_sizes[li] if li < len(line_sizes) else \
                    (max(b["sizes"]) if b.get("sizes") else 0.0)
                if med_size and line_fs:
                    words = t.split()
                    if line_fs >= 1.15 * med_size and 1 <= len(words) <= 12:
                        signals.append("font")
                if (key, p["page"]) in outline_titles or \
                   any(ot == key for ot, _ in outline_titles):
                    signals.append("outline")
                strong = ("numbered" in signals) or ("known" in signals) or \
                         ("outline" in signals)
                if strong:
                    accepted = True
                elif "font" in signals:
                    # font-only headings must look like titles, not sentences:
                    # no terminal sentence punctuation, enough letters, and a
                    # title-case majority among alphabetic words
                    words = t.split()
                    alpha = [w for w in words if re.search(r"[A-Za-z]", w)]
                    tcase = sum(1 for w in alpha if w[:1].isupper())
                    accepted = bool(alpha) and not re.search(r"[.!?;:,]$", t) \
                        and len(re.sub(r"[^A-Za-z]", "", t)) >= 3 \
                        and (tcase / len(alpha)) >= 0.6 \
                        and len(re.findall(r"[()\[\]{};:/]", t)) <= 1
                else:
                    accepted = False
                if accepted:
                    headings.append({"page": p["page"], "block_id": b["block_id"],
                                     "line_index": li, "title": cand.strip(" .:"),
                                     "signals": signals,
                                     "navigation": key in nav})
    # de-duplicate consecutive identical titles (keep first occurrence)
    seen = set()
    uniq = []
    for h in headings:
        k = norm_key(h["title"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(h)
    return uniq

def split_sections(pages, res):
    """Split the block stream into sections in document order. Blocks before
    the first heading form a 'front' section (title page, abstract lead)."""
    headings = classify_headings(pages, res)
    hpos = {(h["page"], h["block_id"], h["line_index"]): h for h in headings}
    sections = []
    cur = {"section_id": "sec-0", "title": "front", "order": 0,
           "navigation": False, "blocks": []}
    sections.append(cur)
    sidx = 0

    def flush_chunk(chunk_lines, p, b):
        if not chunk_lines:
            return
        txt = "\n".join(chunk_lines)
        if norm_text(txt):
            cur["blocks"].append({"page": p["page"], "block_id": b["block_id"],
                                  "bbox": b.get("bbox"), "text": txt})

    for p in pages:
        for b in p["blocks"]:
            lines = b["text"].split("\n")
            chunk = []
            for li, line in enumerate(lines):
                h = hpos.get((p["page"], b["block_id"], li))
                if h:
                    flush_chunk(chunk, p, b)
                    chunk = []
                    sidx += 1
                    cur = {"section_id": "sec-%d" % sidx,
                           "title": h["title"], "order": sidx,
                           "navigation": h["navigation"],
                           "page_start": p["page"], "blocks": [],
                           "signals": h["signals"]}
                    sections.append(cur)
                    continue
                if norm_text(line):
                    chunk.append(line)
            flush_chunk(chunk, p, b)
    for s in sections:
        if s["blocks"]:
            s["page_start"] = s.get("page_start") or s["blocks"][0]["page"]
            s["page_end"] = s["blocks"][-1]["page"]
        else:
            s.setdefault("page_start", 0)
            s["page_end"] = s.get("page_start", 0)
    return sections

# --------------------------------------------------------------------------
# Segments, candidates, worksheet batches
# --------------------------------------------------------------------------

def build_segments(sections, max_seg_chars=1400):
    segments = []
    sidx = 0
    for sec in sections:
        buf = []
        buf_len = 0
        buf_blocks = []
        for blk in sec["blocks"]:
            t = blk["text"]
            if buf and buf_len + len(t) > max_seg_chars:
                sidx += 1
                segments.append(_make_seg(sidx, sec, buf, buf_blocks))
                buf, buf_len, buf_blocks = [], 0, []
            buf.append(t)
            buf_len += len(t)
            buf_blocks.append({"page": blk["page"], "block_id": blk["block_id"],
                               "bbox": blk.get("bbox"), "text": blk["text"]})
        if buf:
            sidx += 1
            segments.append(_make_seg(sidx, sec, buf, buf_blocks))
    return segments

def _make_seg(sidx, sec, texts, blocks):
    txt = norm_text(" ".join(texts))
    pages = sorted({b["page"] for b in blocks})
    return {"seg_id": "s%d" % sidx, "section_id": sec["section_id"],
            "section_title": sec["title"], "navigation": sec["navigation"],
            "pages": pages, "blocks": blocks, "text": txt}

def score_field_candidates(segments, res):
    fields = res["note_fields"]["fields"]
    per_field = res["note_fields"]["candidates_per_field"]
    out = {}
    for f in fields:
        cands = []
        for seg in segments:
            if seg["navigation"] or seg["section_id"] == "sec-0":
                continue  # navigation and front matter (venue, authors) hold
                          # no field content and pollute candidates
            for sent in sentence_split(seg["text"]):
                low = sent.lower()
                hits = 0
                for kw in f["keywords"]:
                    if kw in low:
                        hits += 1
                if hits == 0:
                    continue  # a field candidate must carry at least one
                              # field-specific keyword; section affinity and
                              # numbers/citations only re-rank real candidates
                score = 2 * min(hits, 3)
                st = norm_key(re.sub(r"^\d+(?:\.\d+)*\s*", "",
                                     seg["section_title"]).strip(" .:"))
                if st in f["sections"]:
                    score += 2
                if extract_numbers(sent):
                    score += 1
                if CIT_BRACKET_RE.search(sent) or CIT_AUTHORYEAR_RE.search(sent):
                    score += 1
                if score >= 3:
                    cands.append({"seg_id": seg["seg_id"],
                                  "section_id": seg["section_id"],
                                  "page": seg["pages"][0] if seg["pages"] else 0,
                                  "sentence": sent, "score": score})
        cands.sort(key=lambda c: (-c["score"], c["page"], c["seg_id"]))
        out[f["name"]] = cands[:per_field]
    return out

def build_batches(segments, max_batch_chars=5000, max_batches=24):
    """Group content segments into worksheet batches in document order.
    For very long papers the batch budget is raised adaptively so that all
    sections stay covered (no silent truncation)."""
    content = [s for s in segments if not s["navigation"]]
    batch_chars = max_batch_chars
    while True:
        batches = []
        cur = {"batch_id": None, "segments": [], "chars": 0}
        for seg in content:
            if cur["segments"] and cur["chars"] + len(seg["text"]) > batch_chars:
                batches.append(cur)
                cur = {"batch_id": None, "segments": [], "chars": 0}
            cur["segments"].append(seg)
            cur["chars"] += len(seg["text"])
        if cur["segments"]:
            batches.append(cur)
        if len(batches) <= max_batches or batch_chars >= 40000:
            break
        batch_chars = int(batch_chars * 1.5)
    for i, b in enumerate(batches, start=1):
        b["batch_id"] = "batch-%02d" % i
        b["sections"] = sorted({s["section_id"] for s in b["segments"]},
                               key=lambda x: int(x.split("-")[1]))
    return batches, batch_chars

# --------------------------------------------------------------------------
# Contract reflection
# --------------------------------------------------------------------------

def parse_output_contract(case):
    oc = case.get("output_contract") or case.get("outputContract") or {}
    fields = []
    if isinstance(oc, list):
        for it in oc:
            if isinstance(it, str):
                fields.append({"name": it, "type": "any", "description": ""})
            elif isinstance(it, dict):
                nm = it.get("name") or it.get("field") or it.get("key")
                if nm:
                    fields.append({"name": nm,
                                   "type": str(it.get("type", "any")),
                                   "description": str(it.get("description", ""))})
    elif isinstance(oc, dict):
        inner = oc.get("fields")
        if isinstance(inner, list):
            for it in inner:
                if isinstance(it, str):
                    fields.append({"name": it, "type": "any", "description": ""})
                elif isinstance(it, dict):
                    nm = it.get("name") or it.get("field") or it.get("key")
                    if nm:
                        fields.append({"name": nm,
                                       "type": str(it.get("type", "any")),
                                       "description": str(it.get("description", ""))})
        else:
            for k, v in oc.items():
                if k in ("fields", "version", "description"):
                    continue
                if isinstance(v, dict):
                    fields.append({"name": k, "type": str(v.get("type", "any")),
                                   "description": str(v.get("description", ""))})
                elif isinstance(v, str):
                    fields.append({"name": k, "type": v, "description": ""})
                else:
                    fields.append({"name": k, "type": "any", "description": ""})
    return fields

def placeholder_for(type_str):
    t = (type_str or "").lower()
    if "array" in t or "list" in t:
        return []
    if "object" in t or "dict" in t or "map" in t:
        return {}
    if "bool" in t:
        return False
    if "num" in t or "int" in t or "float" in t:
        return None
    if "str" in t or "text" in t or "markdown" in t:
        return ""
    return None

def resolve_contract_name(declared, produced, aliases):
    if declared in produced:
        return declared
    low = declared.lower()
    if low in aliases and aliases[low] in produced:
        return aliases[low]
    dnorm = re.sub(r"[^a-z0-9]", "", low)
    for canon in produced:
        cnorm = re.sub(r"[^a-z0-9]", "", canon.lower())
        if dnorm and cnorm and (dnorm in cnorm or cnorm in dnorm):
            return canon
    return None

# --------------------------------------------------------------------------
# Anchor re-sourcing and fidelity checks
# --------------------------------------------------------------------------

def locate_quote(quote, blocks):
    """Re-source a verbatim quote to its block. Levels: exact (verbatim in one
    block) -> normalised (NFKC/whitespace/case-normalised match in one block,
    or across block boundaries within the segment; anchored at the block where
    the match starts) -> missing. Only exact/normalised count as located."""
    if not quote:
        return "missing", None
    for b in blocks:
        if quote in b.get("text", ""):
            return "exact", b
    nq = norm_key(quote)
    if not nq:
        return "missing", None
    for b in blocks:
        if nq in norm_key(b.get("text", "")):
            return "normalised", b
    # cross-block fallback: quote spans a line/block boundary of the segment
    joined_parts = []
    starts = []
    pos = 0
    for i, b in enumerate(blocks):
        nb = norm_key(b.get("text", ""))
        starts.append((pos, i))
        joined_parts.append(nb)
        pos += len(nb) + 1
    joined = " ".join(joined_parts)
    k = joined.find(nq)
    if k >= 0:
        bi = 0
        for pos_i, i in starts:
            if pos_i <= k:
                bi = i
            else:
                break
        return "normalised", blocks[bi]
    return "missing", None

def token_overlap(a, b):
    ta = set(re.findall(r"[a-z0-9]{3,}", (a or "").lower()))
    tb = set(re.findall(r"[a-z0-9]{3,}", (b or "").lower()))
    if not ta:
        return 0.0
    return len(ta & tb) / float(len(ta))

def check_note_fidelity(note, seg, corpus_low, corpus_numbers, hedge_words):
    flags = []
    nums = extract_numbers(note["text"])
    fabricated_numbers = [n for n in nums if n.lstrip("-") not in corpus_numbers
                          and n not in corpus_numbers]
    if fabricated_numbers:
        flags.append({"type": "fabricated_number", "values": fabricated_numbers})
    fabricated_cits = []
    for m in CIT_BRACKET_RE.finditer(note["text"]):
        for part in re.split(r"[-,]", m.group(1)):
            n = part.strip()
            if n and ("[%s]" % n) not in corpus_low:
                fabricated_cits.append("[%s]" % n)
    for m in CIT_AUTHORYEAR_RE.finditer(note["text"]):
        surname = m.group(1).split()[0].lower().replace("(", "")
        year = m.group(2)
        if surname not in corpus_low or year not in corpus_low:
            fabricated_cits.append("(%s, %s)" % (m.group(1), year))
    if fabricated_cits:
        flags.append({"type": "fabricated_citation", "values": fabricated_cits})
    # hedge fidelity: hedges present in the verbatim quote must survive in the note
    dropped = []
    qlow = (note.get("quote") or "").lower()
    nlow = note["text"].lower()
    for w in hedge_words:
        if re.search(r"(?<![a-z])%s(?![a-z])" % re.escape(w), qlow) and \
           not re.search(r"(?<![a-z])%s(?![a-z])" % re.escape(w), nlow):
            dropped.append(w)
    if dropped:
        flags.append({"type": "hedge_dropped", "values": dropped})
    return flags, fabricated_numbers, fabricated_cits, dropped

# --------------------------------------------------------------------------
# Pipeline: prepare
# --------------------------------------------------------------------------

class Ctx:
    def __init__(self, args):
        self.args = args
        self.skill_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.res = load_resources(self.skill_root)
        self.input_dir = self._resolve_input()
        self.work_dir = self._resolve_work()
        self.output_dir = self._resolve_output()
        self.prepared_dir = ensure_dir(os.path.join(self.work_dir, "prepared"))
        self.worksheet_dir = ensure_dir(os.path.join(self.work_dir, "worksheet"))
        self.generated_dir = ensure_dir(os.path.join(self.work_dir, "generated"))
        self.issues = []
        self.change_records = []
        self.uncertainty = []
        self.sources = []
        self.case = {}
        self.case_id = "unknown-case"
        self.contract_fields = []

    def _resolve_input(self):
        cands = [self.args.input] if self.args.input else []
        cands += ["/input", "/app/input", os.path.join(os.getcwd(), "input"),
                  os.getcwd()]
        for c in cands:
            if c and os.path.isdir(c):
                return os.path.abspath(c)
        return os.path.abspath(cands[0] if cands else os.getcwd())

    def _resolve_work(self):
        cands = [self.args.work] if self.args.work else []
        cands += ["/app/work", os.path.join(os.getcwd(), "work")]
        for c in cands:
            if c and dir_writable(c):
                return os.path.abspath(c)
        return os.path.abspath(os.path.join(os.getcwd(), "work"))

    def _resolve_output(self):
        cands = [self.args.output] if self.args.output else []
        cands += ["/app/output", os.path.join(os.getcwd(), "output")]
        for c in cands:
            if c and dir_writable(c):
                return os.path.abspath(c)
        # fallback: under work dir
        c = os.path.join(self.work_dir, "output")
        ensure_dir(c)
        return os.path.abspath(c)

def load_resources(root):
    def load(name, default):
        p = os.path.join(root, "resources", name)
        data = read_json(p)
        return data if isinstance(data, dict) and data else default
    return {"note_fields": load("note_fields.json", DEFAULT_NOTE_FIELDS),
            "point_types": load("point_types.json", DEFAULT_POINT_TYPES),
            "contract_aliases": load("contract_aliases.json", DEFAULT_CONTRACT_ALIASES),
            "hedge_words": load("hedge_words.json", DEFAULT_HEDGE_WORDS),
            "section_keywords": load("section_keywords.json", DEFAULT_SECTION_KEYWORDS)}

def load_case(ctx):
    cj = os.path.join(ctx.input_dir, "case.json")
    case = read_json(cj, default={}) or {}
    ctx.case = case
    ctx.case_id = str(case.get("case_id") or case.get("id") or "unknown-case")
    ctx.contract_fields = parse_output_contract(case)
    return case

def find_materials(ctx):
    """Discover material files. Honour case.json-declared materials first,
    then any PDF/TXT/MD under the input root, in a fixed order."""
    declared = []
    for key in ("materials", "files", "documents", "attachments"):
        v = ctx.case.get(key)
        if isinstance(v, list):
            for it in v:
                p = it.get("path") if isinstance(it, dict) else it
                if isinstance(p, str):
                    declared.append(p)
    found = []
    for p in declared:
        ap = p if os.path.isabs(p) else os.path.join(ctx.input_dir, p)
        if os.path.isfile(ap):
            found.append(os.path.abspath(ap))
    if not found:
        for root, dirs, files in os.walk(ctx.input_dir):
            dirs.sort()
            for fn in sorted(files):
                if fn.lower() in ("task.md", "case.json", "readme.md"):
                    continue  # task instructions / case metadata, not material
                if os.path.splitext(fn)[1].lower() in (".pdf", ".txt", ".md"):
                    found.append(os.path.join(root, fn))
    found = sorted(set(found))
    # main document: largest file; others recorded as supplementary
    def size_of(p):
        try:
            return os.path.getsize(p)
        except OSError:
            return 0
    ordered = sorted(found, key=lambda p: (-size_of(p), p))
    return ordered

def write_placeholder_result(ctx, phase):
    fields = ctx.contract_fields or []
    body = {"case_id": ctx.case_id}
    placeholders = []
    for f in fields:
        body[f["name"]] = placeholder_for(f["type"])
        placeholders.append(f["name"])
    body["meta"] = {
        "skill": {"name": SKILL_NAME, "version": VERSION},
        "status": "partial",
        "status_reasons": ["pipeline_%s_incomplete" % phase],
        "phase": phase,
        "sources": ctx.sources,
        "uncertainty": ctx.uncertainty,
        "change_records": ctx.change_records + [
            {"record": "placeholder_result_written", "phase": phase}],
        "evidence": {"grounding": {"grounding_rate": 0.0, "located": 0,
                                   "supported": 0, "grounded": 0, "total": 0}},
        "contract_fields_not_reported": [f["name"] for f in fields],
        "placeholders": placeholders,
        "additional_outputs": {}
    }
    write_json(os.path.join(ctx.output_dir, "result.json"), body)

def run_prepare(ctx):
    load_case(ctx)
    # placeholder first: a timeout kill must not mean zero output
    write_placeholder_result(ctx, "prepare")
    mats = find_materials(ctx)
    if not mats:
        ctx.issues.append("no_material_files_found")
        finalize_failed(ctx, "no_material_files_found")
        return False
    main = mats[0]
    for i, m in enumerate(mats):
        rec = {"path": m, "role": "main" if i == 0 else "supplementary"}
        try:
            rec["sha1"] = sha1_of(m)
            rec["bytes"] = os.path.getsize(m)
        except OSError:
            pass
        ctx.sources.append(rec)
    if len(mats) > 1:
        ctx.change_records.append({
            "record": "multiple_materials_detected",
            "main": main,
            "supplementary": mats[1:],
            "policy": "notes are built from the main document; supplementary "
                      "files are listed in sources for manual use"})
    pages, extractor = extract_material(main, ctx.issues)
    if not pages:
        finalize_failed(ctx, "no_usable_text_layer")
        return False
    for s in ctx.sources:
        if s["role"] == "main":
            s["extractor"] = extractor
            s["pages"] = len(pages)
    # column check on bbox-bearing pages (two-column misorder detection)
    col_note = detect_columns(pages)
    if col_note:
        ctx.issues.append(col_note)
    n_boiler = remove_boilerplate_lines(pages)
    if n_boiler:
        ctx.issues.append("boilerplate_lines_removed:%d" % n_boiler)
        ctx.change_records.append({
            "record": "boilerplate_removed", "lines": n_boiler,
            "policy": "identical normalised lines on >=3 pages and >=30% of "
                      "pages are treated as running headers/footers"})
    sections = split_sections(pages, ctx.res)
    segments = build_segments(sections)
    if not segments:
        finalize_failed(ctx, "no_usable_text_layer")
        return False
    candidates = score_field_candidates(segments, ctx.res)
    batches, batch_chars = build_batches(segments,
                                         max_batch_chars=ctx.args.max_batch_chars)
    # body length per section (sparse fragments, e.g. figure text, are kept
    # but excluded from the coverage denominator and the baseline fill)
    sec_chars = {}
    for s in segments:
        sec_chars[s["section_id"]] = sec_chars.get(s["section_id"], 0) + \
            len(s["text"])
    # persist prepared artifacts
    write_json(os.path.join(ctx.prepared_dir, "sections.json"),
               {"sections": [dict({k: v for k, v in s.items() if k != "blocks"},
                                  body_chars=sec_chars.get(s["section_id"], 0))
                             for s in sections]})
    write_json(os.path.join(ctx.prepared_dir, "segments.json"),
               {"segments": segments})
    write_json(os.path.join(ctx.prepared_dir, "facts.json"),
               {"field_candidates": candidates})
    corpus = norm_text(" ".join(s["text"] for s in segments))
    write_text(os.path.join(ctx.prepared_dir, "corpus.txt"), corpus)
    for b in batches:
        write_json(os.path.join(ctx.worksheet_dir, "%s.json" % b["batch_id"]),
                   {"batch_id": b["batch_id"],
                    "instruction": "For each segment write 0-3 notes. Each note: "
                                   "{seg_id, point_type, text, quote}. quote must be "
                                   "copied verbatim from the segment text; keep every "
                                   "number, unit and hedge (may/might/about/...) "
                                   "exactly as printed. point_type from the "
                                   "controlled vocabulary in _README.json.",
                    "sections": b["sections"],
                    "segments": [{"seg_id": s["seg_id"],
                                  "section_id": s["section_id"],
                                  "section_title": s["section_title"],
                                  "pages": s["pages"],
                                  "text": s["text"]} for s in b["segments"]]})
    write_json(os.path.join(ctx.generated_dir, "_README.json"),
               {"description": "Files starting with _ are documentation and are "
                               "ignored by finalize. The agent writes card.json and "
                               "one batch-XX.json per worksheet batch here.",
                "card.json": {f["name"]: "string or list of strings; copy wording "
                                         "verbatim from candidates where possible; "
                                         "write 'not reported' when absent"
                              for f in ctx.res["note_fields"]["fields"]},
                "batch-XX.json": {"batch_id": "must equal the worksheet batch id",
                                  "notes": [{"seg_id": "segment id from worksheet",
                                             "point_type": "/".join(
                                                 ctx.res["point_types"]["types"]),
                                             "text": "the note sentence(s)",
                                             "quote": "verbatim substring of the "
                                                      "segment text"}]},
                "rules": ["one note object per distinct point; do not merge segs",
                          "no ellipses (...) inside quote",
                          "keep numbers, units, citation markers and hedges verbatim",
                          "do not invent numbers, citations or section names"]})
    write_json(os.path.join(ctx.prepared_dir, "extraction_report.json"),
               {"extractor": extractor, "pages": len(pages),
                "sections": len(sections),
                "content_sections": sum(1 for s in sections if not s["navigation"]),
                "segments": len(segments), "batches": len(batches),
                "batch_char_budget": batch_chars,
                "issues": ctx.issues})
    ctx.change_records.append({"record": "prepare_completed",
                               "batches": len(batches), "segments": len(segments)})
    write_placeholder_result(ctx, "prepared")
    log("prepare done: extractor=%s pages=%d sections=%d segments=%d batches=%d"
        % (extractor, len(pages), len(sections), len(segments), len(batches)))
    return True

def detect_columns(pages):
    """Detect a likely two-column layout from block x-positions; the pypdf
    extractor already orders blocks by (y, x), so flag pages where a central
    gap exists so reviewers know reading order was reconstructed."""
    flagged = 0
    for p in pages:
        xs = [b["bbox"][0] for b in p["blocks"] if b.get("bbox")]
        if len(xs) < 6:
            continue
        w = p.get("width") or 612.0
        left = sum(1 for x in xs if x < 0.35 * w)
        right = sum(1 for x in xs if x > 0.45 * w)
        if left >= 3 and right >= 3:
            flagged += 1
    if flagged:
        return "two_column_layout_detected_on_%d_pages_reading_order_reconstructed" % flagged
    return None

def finalize_failed(ctx, reason):
    load_case_if_needed(ctx)
    body = {"case_id": ctx.case_id}
    placeholders = []
    for f in ctx.contract_fields:
        body[f["name"]] = placeholder_for(f["type"])
        placeholders.append(f["name"])
    body["meta"] = {
        "skill": {"name": SKILL_NAME, "version": VERSION},
        "status": "failed",
        "status_reasons": [reason],
        "sources": ctx.sources,
        "uncertainty": ctx.uncertainty + [{"item": reason,
                                           "handling": "reported as failed; no "
                                                       "content fabricated"}],
        "change_records": ctx.change_records + [{"record": "failed", "reason": reason}],
        "evidence": {"grounding": {"grounding_rate": 0.0, "located": 0,
                                   "supported": 0, "grounded": 0, "total": 0}},
        "contract_fields_not_reported": [f["name"] for f in ctx.contract_fields],
        "placeholders": placeholders,
        "additional_outputs": {},
        "issues": ctx.issues
    }
    write_json(os.path.join(ctx.output_dir, "result.json"), body)
    write_json(os.path.join(ctx.output_dir, "evidence.json"),
               {"case_id": ctx.case_id, "claims": []})
    write_json(os.path.join(ctx.output_dir, "run_report.json"),
               {"case_id": ctx.case_id, "status": "failed", "reason": reason,
                "issues": ctx.issues,
                "change_records": ctx.change_records})

def load_case_if_needed(ctx):
    if not ctx.case:
        load_case(ctx)

# --------------------------------------------------------------------------
# Extractive baseline (deterministic; used by --all and for gap filling)
# --------------------------------------------------------------------------

def baseline_card(candidates, res):
    card = {}
    for f in res["note_fields"]["fields"]:
        cands = candidates.get(f["name"]) or []
        if cands:
            card[f["name"]] = cands[0]["sentence"]
        else:
            card[f["name"]] = f["sentinel"]
    return card

def sentence_score(sent):
    s = 0
    if extract_numbers(sent):
        s += 2
    if CIT_BRACKET_RE.search(sent) or CIT_AUTHORYEAR_RE.search(sent):
        s += 1
    low = sent.lower()
    for kw in ("we ", "our ", "show", "find", "found", "propose", "result",
               "conclud", "limit", "however"):
        if kw in low:
            s += 1
    if 40 <= len(sent) <= 400:
        s += 1
    return s

def baseline_notes_for_section(sec, segments):
    """Verbatim extractive notes: sentences are copied unchanged, so anchors
    are exact by construction."""
    segs = [s for s in segments if s["section_id"] == sec["section_id"]]
    scored = []
    for seg in segs:
        for sent in sentence_split(seg["text"]):
            scored.append((sentence_score(sent), seg, sent))
    scored.sort(key=lambda t: (-t[0], t[1]["seg_id"]))
    notes = []
    seen = set()
    for score, seg, sent in scored[:3]:
        k = norm_key(sent)[:120]
        if k in seen:
            continue
        seen.add(k)
        notes.append({"seg_id": seg["seg_id"], "point_type": "BASELINE",
                      "text": sent, "quote": sent, "baseline": True})
    return notes

def generate_baseline_generated(ctx):
    """Write work/generated/*.json deterministically from prepared artifacts."""
    seg_doc = read_json(os.path.join(ctx.prepared_dir, "segments.json"), {}) or {}
    segments = seg_doc.get("segments", [])
    sec_doc = read_json(os.path.join(ctx.prepared_dir, "sections.json"), {}) or {}
    sections = sec_doc.get("sections", [])
    facts = read_json(os.path.join(ctx.prepared_dir, "facts.json"), {}) or {}
    candidates = facts.get("field_candidates", {})
    write_json(os.path.join(ctx.generated_dir, "card.json"),
               baseline_card(candidates, ctx.res))
    batch_files = sorted(f for f in os.listdir(ctx.worksheet_dir)
                         if re.match(r"batch-\d+\.json$", f))
    for bf in batch_files:
        bdoc = read_json(os.path.join(ctx.worksheet_dir, bf), {}) or {}
        notes = []
        for sec_id in bdoc.get("sections", []):
            sec = next((s for s in sections if s["section_id"] == sec_id), None)
            if sec:
                notes.extend(baseline_notes_for_section(sec, segments))
        write_json(os.path.join(ctx.generated_dir, bf),
                   {"batch_id": bdoc.get("batch_id", bf[:-5]),
                    "generator": "deterministic_extractive_baseline",
                    "notes": notes})
    ctx.change_records.append({
        "record": "baseline_generated",
        "reason": "no model-generated notes present; degraded to deterministic "
                  "extractive baseline and marked accordingly"})

# --------------------------------------------------------------------------
# Pipeline: finalize
# --------------------------------------------------------------------------

def run_finalize(ctx):
    load_case(ctx)
    seg_doc = read_json(os.path.join(ctx.prepared_dir, "segments.json"))
    sec_doc = read_json(os.path.join(ctx.prepared_dir, "sections.json"))
    facts = read_json(os.path.join(ctx.prepared_dir, "facts.json"), {}) or {}
    if not seg_doc or not sec_doc:
        finalize_failed(ctx, "prepared_artifacts_missing_run_prepare_first")
        return False
    segments = seg_doc["segments"]
    sections = sec_doc["sections"]
    seg_by_id = {s["seg_id"]: s for s in segments}
    candidates = facts.get("field_candidates", {})
    corpus = read_corpus(ctx)
    corpus_low = corpus.lower()
    corpus_numbers = set(n.lstrip("-") for n in extract_numbers(corpus))
    hedge_words = ctx.res["hedge_words"]["words"]
    vocab = set(ctx.res["point_types"]["types"])
    fallback_type = ctx.res["point_types"]["fallback_type"]

    # ---- load generated content
    card = read_json(os.path.join(ctx.generated_dir, "card.json"))
    batch_answers = {}
    gen_files = sorted(f for f in os.listdir(ctx.generated_dir)
                       if re.match(r"batch-\d+\.json$", f) and not f.startswith("_"))
    for gf in gen_files:
        doc = read_json(os.path.join(ctx.generated_dir, gf), {}) or {}
        batch_answers[doc.get("batch_id", gf[:-5])] = doc
    worksheet_batches = sorted(f[:-5] for f in os.listdir(ctx.worksheet_dir)
                               if re.match(r"batch-\d+\.json$", f))
    unanswered = [b for b in worksheet_batches if b not in batch_answers]
    if unanswered:
        ctx.uncertainty.append({
            "item": "batches_not_answered",
            "batches": unanswered,
            "handling": "sections in unanswered batches were filled with the "
                        "deterministic extractive baseline (point_type=BASELINE)"})
    used_baseline_generation = False
    if not batch_answers and not card:
        generate_baseline_generated(ctx)
        used_baseline_generation = True
        card = read_json(os.path.join(ctx.generated_dir, "card.json"))
        gen_files = sorted(f for f in os.listdir(ctx.generated_dir)
                           if re.match(r"batch-\d+\.json$", f))
        for gf in gen_files:
            doc = read_json(os.path.join(ctx.generated_dir, gf), {}) or {}
            batch_answers[doc.get("batch_id", gf[:-5])] = doc
        unanswered = []

    # ---- card normalisation: six fields always present, verbatim fallback
    card_out = {}
    card = card if isinstance(card, dict) else {}
    for f in ctx.res["note_fields"]["fields"]:
        name = f["name"]
        val = card.get(name)
        if isinstance(val, list):
            val = " ".join(str(v) for v in val if v)
        if isinstance(val, dict):
            val = norm_text(str(val.get("text", "")))
        val = norm_text(val) if isinstance(val, str) else ""
        if not val:
            cands = candidates.get(name) or []
            if cands:
                val = cands[0]["sentence"]
                ctx.change_records.append({
                    "record": "card_field_filled_from_verbatim_candidate",
                    "field": name, "source_seg": cands[0]["seg_id"]})
            else:
                val = f["sentinel"]
                ctx.uncertainty.append({
                    "item": "card_field_not_reported", "field": name,
                    "handling": "left as the sentinel 'not reported'; nothing "
                                "was fabricated"})
        card_out[name] = val

    # ---- collect, validate and ground notes
    claims = []
    notes = []
    seen_pairs = set()
    nidx = 0
    fabricated_total = 0
    for bid in sorted(batch_answers):
        doc = batch_answers[bid]
        for raw in doc.get("notes", []) or []:
            if not isinstance(raw, dict):
                continue
            seg_id = str(raw.get("seg_id", ""))
            text = norm_text(str(raw.get("text", "")))
            quote = str(raw.get("quote", "") or "")
            ptype = str(raw.get("point_type", "")).upper().strip()
            if not text:
                continue
            if ptype not in vocab and ptype != "BASELINE":
                ctx.uncertainty.append({
                    "item": "unknown_point_type", "value": ptype,
                    "handling": "relabelled as %s" % fallback_type})
                ptype = fallback_type
            seg = seg_by_id.get(seg_id)
            pair = (seg_id, norm_key(text)[:120])
            if pair in seen_pairs:
                ctx.change_records.append({"record": "duplicate_note_dropped",
                                           "seg_id": seg_id})
                continue
            seen_pairs.add(pair)
            nidx += 1
            note_id = "n%d" % nidx
            # anchor resolution
            if seg is None:
                level, anchor = "missing", None
                page = None
            else:
                level, anchor = locate_quote(quote, seg["blocks"])
                page = seg["pages"][0] if seg["pages"] else None
                if level == "missing":
                    level = "block_only"
            anchor_obj = None
            if anchor is not None:
                anchor_obj = {"page": anchor["page"], "block_id": anchor["block_id"],
                              "bbox": anchor.get("bbox"),
                              "quote": norm_text(quote)}
            elif seg is not None:
                fb = seg["blocks"][0] if seg["blocks"] else None
                anchor_obj = {"page": page,
                              "block_id": fb["block_id"] if fb else None,
                              "bbox": fb.get("bbox") if fb else None,
                              "quote": norm_text(quote)}
            else:
                anchor_obj = {"page": None, "block_id": None, "bbox": None,
                              "quote": norm_text(quote)}
            located = level in ("exact", "normalised")
            supported = located and seg is not None and \
                token_overlap(text, seg["text"]) >= 0.35
            is_baseline = ptype == "BASELINE" or bool(raw.get("baseline"))
            if is_baseline:
                supported = located  # verbatim extraction is self-supporting
            flags, fab_nums, fab_cits, hedges = check_note_fidelity(
                {"text": text, "quote": quote}, seg, corpus_low,
                corpus_numbers, hedge_words)
            fabricated_total += len(fab_nums) + len(fab_cits)
            if hedges:
                ctx.uncertainty.append({
                    "item": "hedge_dropped", "note_id": note_id,
                    "values": hedges,
                    "handling": "quote carries a hedge (e.g. may/about) that the "
                                "note text lost; conclusion strength may be "
                                "overstated"})
            grounded = located and supported and not fab_nums and not fab_cits
            note = {"note_id": note_id, "seg_id": seg_id,
                    "section_id": seg["section_id"] if seg else None,
                    "section_title": seg["section_title"] if seg else None,
                    "point_type": ptype, "text": text, "anchor": anchor_obj,
                    "anchor_level": level, "baseline": is_baseline,
                    "grounded": grounded}
            notes.append(note)
            claims.append({"claim_id": "c%d" % nidx, "note_id": note_id,
                           "text": text, "anchor": anchor_obj,
                           "anchor_level": level, "located": located,
                           "supported": supported, "grounded": grounded,
                           "flags": flags})

    # ---- fill uncovered content sections with the baseline
    covered = {n["section_id"] for n in notes if n["section_id"]}
    for sec in sections:
        if sec["navigation"] or sec["section_id"] in covered:
            continue
        if sec["section_id"] == "sec-0":
            continue  # front matter (title/authors) is not a content section
        if sec.get("body_chars", 0) < 25:
            continue  # sparse fragment (figure text etc.): nothing to fill
        added = baseline_notes_for_section(sec, segments)
        for raw in added:
            seg = seg_by_id.get(raw["seg_id"])
            if not seg:
                continue
            nidx += 1
            level, anchor = locate_quote(raw["quote"], seg["blocks"])
            fb = seg["blocks"][0] if seg["blocks"] else {}
            anchor_obj = {"page": (anchor or fb).get("page", seg["pages"][0]
                                                    if seg["pages"] else None),
                          "block_id": (anchor or fb).get("block_id"),
                          "bbox": (anchor or fb).get("bbox"),
                          "quote": norm_text(raw["quote"])}
            located = level in ("exact", "normalised")
            note = {"note_id": "n%d" % nidx, "seg_id": raw["seg_id"],
                    "section_id": sec["section_id"], "section_title": sec["title"],
                    "point_type": "BASELINE", "text": raw["text"],
                    "anchor": anchor_obj, "anchor_level": level,
                    "baseline": True, "grounded": located}
            notes.append(note)
            claims.append({"claim_id": "c%d" % nidx, "note_id": note["note_id"],
                           "text": raw["text"], "anchor": anchor_obj,
                           "anchor_level": level, "located": located,
                           "supported": located, "grounded": located,
                           "flags": []})
        if added:
            ctx.change_records.append({
                "record": "uncovered_section_filled_with_baseline",
                "section_id": sec["section_id"], "title": sec["title"],
                "notes_added": len(added)})

    sec_order = {s["section_id"]: s["order"] for s in sections}
    notes.sort(key=lambda n: (sec_order.get(n["section_id"], 9999),
                              int(n["note_id"][1:])))
    # keep claim order aligned with notes order
    claim_by_note = {c["note_id"]: c for c in claims}
    claims = [claim_by_note[n["note_id"]] for n in notes if n["note_id"] in claim_by_note]

    # ---- metrics
    total = len(claims)
    located_n = sum(1 for c in claims if c["located"])
    supported_n = sum(1 for c in claims if c["supported"])
    grounded_n = sum(1 for c in claims if c["grounded"])
    grounding_rate = grounded_n / total if total else 0.0
    content_sections = [s for s in sections if not s["navigation"]
                        and s["section_id"] != "sec-0"
                        and s.get("body_chars", 0) >= 25]
    covered_content = [s for s in content_sections
                       if any(n["section_id"] == s["section_id"] for n in notes)]
    coverage_rate = (len(covered_content) / len(content_sections)
                     if content_sections else 0.0)
    all_numbers = sum(len(extract_numbers(c["text"])) for c in claims)
    fab_nums_total = sum(len(f["values"]) for c in claims
                         for f in c["flags"] if f["type"] == "fabricated_number")
    number_fidelity = (1.0 - fab_nums_total / all_numbers) if all_numbers else 1.0
    metrics = {"grounding": {"grounding_rate": round(grounding_rate, 4),
                             "located": located_n, "supported": supported_n,
                             "grounded": grounded_n, "total": total},
               "coverage": {"content_sections": len(content_sections),
                            "covered_sections": len(covered_content),
                            "section_coverage_rate": round(coverage_rate, 4)},
               "number_fidelity": round(number_fidelity, 4),
               "fabricated_items": fabricated_total}

    # ---- status decision (documented rule)
    reasons = []
    gen_notes = [n for n in notes if not n["baseline"]]
    if not gen_notes and not used_baseline_generation and total == 0:
        reasons.append("no_notes_produced")
    if used_baseline_generation:
        reasons.append("model_output_absent_used_extractive_baseline")
    for f in ctx.res["note_fields"]["fields"]:
        if f["name"] not in card_out:
            reasons.append("card_field_missing:%s" % f["name"])
    if total and grounding_rate < 0.85:
        reasons.append("grounding_rate_below_0.85")
    if coverage_rate < 0.6:
        reasons.append("section_coverage_below_0.6")
    if unanswered:
        reasons.append("batches_unanswered:%s" % ",".join(unanswered))
    if fabricated_total:
        reasons.append("fabricated_numbers_or_citations_detected:%d"
                       % fabricated_total)
    if total == 0:
        status = "failed"
        reasons = reasons or ["no_usable_notes"]
    elif reasons:
        status = "partial"
    else:
        status = "success"

    # ---- derived outputs
    key_points = build_key_points(notes)
    glossary = build_glossary(notes)
    index = build_index(notes)
    limitations_list = [n["text"] for n in notes
                        if n["point_type"] in ("LIMITATION", "GAP")]
    section_notes = build_section_notes(sections, notes)
    notes_md = render_markdown(ctx, card_out, section_notes, key_points, metrics)
    coverage_report = {"content_sections": len(content_sections),
                       "covered_sections": len(covered_content),
                       "section_coverage_rate": round(coverage_rate, 4),
                       "uncovered_sections": [
                           {"section_id": s["section_id"], "title": s["title"]}
                           for s in content_sections
                           if s not in [c["section_id"] for c in covered_content]],
                       "navigation_sections_excluded":
                           [s["title"] for s in sections if s["navigation"]]}
    evidence_out = [{"note_id": c["note_id"], "anchor": c["anchor"],
                     "anchor_level": c["anchor_level"], "grounded": c["grounded"]}
                    for c in claims]

    produced = {"paper_card": card_out, "section_notes": section_notes,
                "key_points": key_points, "limitations": limitations_list,
                "glossary": glossary, "index": index,
                "notes_markdown": notes_md, "coverage": coverage_report,
                "evidence": evidence_out, "status": status,
                "sources": ctx.sources, "uncertainty": ctx.uncertainty}

    # ---- reflect the output contract
    aliases = {k.lower(): v for k, v in ctx.res["contract_aliases"].items()}
    body = {"case_id": ctx.case_id}
    used_canon = set()
    not_reported = []
    placeholders = []
    for f in ctx.contract_fields:
        canon = resolve_contract_name(f["name"], produced, aliases)
        if canon:
            body[f["name"]] = produced[canon]
            used_canon.add(canon)
        else:
            body[f["name"]] = placeholder_for(f["type"])
            not_reported.append(f["name"])
            placeholders.append(f["name"])
    additional = {k: v for k, v in produced.items() if k not in used_canon
                  and k not in ("status", "sources", "uncertainty")}
    body["meta"] = {
        "skill": {"name": SKILL_NAME, "version": VERSION},
        "status": status,
        "status_reasons": reasons,
        "sources": ctx.sources,
        "uncertainty": ctx.uncertainty,
        "change_records": ctx.change_records + [
            {"record": "finalize_completed", "notes": total,
             "grounding_rate": round(grounding_rate, 4)}],
        "evidence": {"grounding": metrics["grounding"],
                     "number_fidelity": metrics["number_fidelity"],
                     "coverage": metrics["coverage"],
                     "file": "evidence.json"},
        "metrics": metrics,
        "contract_fields_not_reported": not_reported,
        "placeholders": placeholders,
        "additional_outputs": additional,
        "issues": ctx.issues
    }
    write_json(os.path.join(ctx.output_dir, "result.json"), body)
    write_json(os.path.join(ctx.output_dir, "evidence.json"),
               {"case_id": ctx.case_id, "claims": claims})
    write_json(os.path.join(ctx.output_dir, "run_report.json"),
               {"case_id": ctx.case_id, "skill": {"name": SKILL_NAME,
                                                  "version": VERSION},
                "status": status, "status_reasons": reasons,
                "sources": ctx.sources, "issues": ctx.issues,
                "uncertainty": ctx.uncertainty,
                "change_records": ctx.change_records,
                "metrics": metrics,
                "batches": {"total": len(worksheet_batches),
                            "answered": sorted(batch_answers),
                            "unanswered": unanswered},
                "used_baseline_generation": used_baseline_generation,
                "elapsed_seconds": None})
    write_text(os.path.join(ctx.output_dir, "notes.md"), notes_md)
    log("finalize done: status=%s notes=%d grounding=%.3f coverage=%.3f"
        % (status, total, grounding_rate, coverage_rate))
    return True

def read_corpus(ctx):
    p = os.path.join(ctx.prepared_dir, "corpus.txt")
    try:
        with open(p, "r", encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""

def build_key_points(notes):
    pts = []
    seen = set()
    for n in notes:
        k = norm_key(n["text"])[:120]
        if k in seen:
            continue
        seen.add(k)
        pts.append({"note_id": n["note_id"], "point_type": n["point_type"],
                    "section": n["section_title"], "text": n["text"],
                    "anchor": n["anchor"], "grounded": n["grounded"]})
    return pts

def build_glossary(notes):
    out = []
    for n in notes:
        if n["point_type"] != "DEFINITION":
            continue
        m = re.match(r"^\s*([A-Za-z][A-Za-z0-9\- ]{1,40}?)\s+(?:is|are|refers to|"
                     r"denotes|means)\b", n["text"])
        term = m.group(1).strip() if m else n["text"][:40]
        out.append({"term": term, "definition": n["text"],
                    "anchor": n["anchor"]})
    return out

def build_index(notes):
    idx = {}
    for n in notes:
        for tok in set(re.findall(r"[a-zA-Z][a-zA-Z0-9\-]{3,}", n["text"].lower())):
            idx.setdefault(tok, [])
            if n["note_id"] not in idx[tok]:
                idx[tok].append(n["note_id"])
    return {k: sorted(v, key=lambda x: int(x[1:]))
            for k, v in sorted(idx.items())}

def build_section_notes(sections, notes):
    out = []
    for s in sections:
        sns = [n for n in notes if n["section_id"] == s["section_id"]]
        out.append({"section_id": s["section_id"], "title": s["title"],
                    "order": s["order"], "navigation": s["navigation"],
                    "page_start": s.get("page_start"), "page_end": s.get("page_end"),
                    "notes": [{"note_id": n["note_id"],
                               "point_type": n["point_type"], "text": n["text"],
                               "anchor": n["anchor"], "baseline": n["baseline"],
                               "grounded": n["grounded"]} for n in sns]})
    return out

def render_markdown(ctx, card, section_notes, key_points, metrics):
    lines = []
    lines.append("# Structured paper notes")
    lines.append("")
    lines.append("- case_id: %s" % ctx.case_id)
    for s in ctx.sources:
        lines.append("- source (%s): %s" % (s.get("role", "?"), s.get("path", "?")))
    g = metrics["grounding"]
    lines.append("- grounding_rate: %.3f (%d/%d claims)"
                 % (g["grounding_rate"], g["grounded"], g["total"]))
    lines.append("")
    lines.append("## Paper card")
    lines.append("")
    for f in ctx.res["note_fields"]["fields"]:
        lines.append("### %s" % f["name"])
        lines.append("")
        lines.append(card.get(f["name"], f["sentinel"]))
        lines.append("")
    lines.append("## Section notes (document order)")
    lines.append("")
    for sn in section_notes:
        tag = " _(navigation section)_" if sn["navigation"] else ""
        lines.append("### %s%s" % (sn["title"], tag))
        lines.append("")
        if not sn["notes"]:
            lines.append("_No notes._")
        for n in sn["notes"]:
            a = n["anchor"] or {}
            loc = "p.%s %s" % (a.get("page"), a.get("block_id"))
            mark = "" if n["grounded"] else " [UNGROUNDED]"
            base = " _(baseline)_" if n["baseline"] else ""
            lines.append("- **[%s]%s%s** %s — _%s_" % (
                n["point_type"], mark, base, n["text"], loc))
        lines.append("")
    lines.append("## Key points (deduplicated)")
    lines.append("")
    for kp in key_points:
        lines.append("- (%s) %s" % (kp["point_type"], kp["text"]))
    lines.append("")
    return "\n".join(lines) + "\n"

# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="Structured paper notes pipeline "
                                             "(deterministic; no model calls, "
                                             "no network).")
    ap.add_argument("--mode", choices=["prepare", "finalize", "all"],
                    default="all")
    ap.add_argument("--input", default=None)
    ap.add_argument("--work", default=None)
    ap.add_argument("--output", default=None)
    ap.add_argument("--max-batch-chars", type=int, default=5000)
    args = ap.parse_args()

    ctx = None
    t0 = time.time()
    try:
        ctx = Ctx(args)
        if args.mode == "prepare":
            ok = run_prepare(ctx)
        elif args.mode == "finalize":
            ok = run_finalize(ctx)
        else:
            ok = run_prepare(ctx)
            if ok:
                ok = run_finalize(ctx)
        # stamp elapsed into run_report (never into result.json)
        rp = os.path.join(ctx.output_dir, "run_report.json")
        rep = read_json(rp)
        if isinstance(rep, dict):
            rep["elapsed_seconds"] = round(time.time() - t0, 3)
            write_json(rp, rep)
        return 0 if ok else 2
    except BaseException as exc:  # absolute last resort: honest failed result
        log("fatal: %s" % type(exc).__name__)
        traceback.print_exc()
        try:
            if ctx is None:
                ctx = Ctx(args)
            load_case_if_needed(ctx)
            finalize_failed(ctx, "unhandled_exception:%s" % type(exc).__name__)
        except Exception:
            pass
        return 3

if __name__ == "__main__":
    sys.exit(main())
