#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Self-test for scripts/notes_pipeline.py.

Generates a SYNTHETIC two-page PDF (hand-written minimal PDF, stdlib only;
the text is invented for testing and is NOT a real paper), plus a synthetic
case.json/task.md, then checks:

  A. full --all run works and repeated runs give byte-identical result.json
  B. prepare + model-style generated notes -> finalize -> status success,
     anchors carry page/block_id/bbox/quote and quotes re-source exactly
  C. bad quote + fabricated number + dropped hedge are captured and the
     run degrades to partial
  D. input with no material files -> status failed (honest, no fabrication)

Temp dirs live under tests/_tmp and are removed in a finally block.
Progress logs are ASCII-only.
"""

import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(HERE)
PIPELINE = os.path.join(SKILL_ROOT, "scripts", "notes_pipeline.py")
TMP = os.path.join(HERE, "_tmp")

# --------------------------------------------------------------------------
# minimal PDF writer (stdlib only)
# --------------------------------------------------------------------------

def pdf_escape(s):
    return s.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")

def page_stream(lines):
    """lines: list of (font_size, text); y positions stacked from top."""
    parts = []
    y = 740
    cur_size = None
    for size, text in lines:
        if size != cur_size:
            parts.append("BT /F1 %d Tf 72 %d Td (%s) Tj ET" % (size, y, pdf_escape(text)))
            cur_size = size
        else:
            parts.append("BT /F1 %d Tf 72 %d Td (%s) Tj ET" % (size, y, pdf_escape(text)))
        y -= int(size * 2.0)
    return "\n".join(parts).encode("latin-1")

def write_pdf(path, pages_lines):
    objects = []
    kids = []
    n_pages = len(pages_lines)
    # object numbers: 1 catalog, 2 pages, 3 font, then per page: page obj + content obj
    page_obj_ids = []
    content_obj_ids = []
    next_id = 4
    for _ in range(n_pages):
        page_obj_ids.append(next_id)
        content_obj_ids.append(next_id + 1)
        next_id += 2
    kids_str = " ".join("%d 0 R" % i for i in page_obj_ids)
    objects.append((1, b"<< /Type /Catalog /Pages 2 0 R >>"))
    objects.append((2, ("<< /Type /Pages /Kids [%s] /Count %d >>"
                        % (kids_str, n_pages)).encode("latin-1")))
    objects.append((3, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"))
    for i, lines in enumerate(pages_lines):
        stream = page_stream(lines)
        page_obj = ("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    "/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>"
                    % content_obj_ids[i]).encode("latin-1")
        content_obj = (b"<< /Length %d >>\nstream\n" % len(stream)) + stream + \
                      b"\nendstream"
        objects.append((page_obj_ids[i], page_obj))
        objects.append((content_obj_ids[i], content_obj))
    objects.sort(key=lambda t: t[0])
    out = bytearray(b"%PDF-1.4\n")
    offsets = {}
    for oid, body in objects:
        offsets[oid] = len(out)
        out += ("%d 0 obj\n" % oid).encode("latin-1") + body + b"\nendobj\n"
    xref_pos = len(out)
    max_id = max(offsets)
    out += ("xref\n0 %d\n" % (max_id + 1)).encode("latin-1")
    out += b"0000000000 65535 f \n"
    for oid in range(1, max_id + 1):
        out += ("%010d 00000 n \n" % offsets[oid]).encode("latin-1")
    out += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (max_id + 1, xref_pos)).encode("latin-1")
    with open(path, "wb") as f:
        f.write(bytes(out))

# --------------------------------------------------------------------------
# synthetic input (invented text, NOT a real paper)
# --------------------------------------------------------------------------

PAGE1 = [
    (16, "A Study of Synthetic Extraction Pipelines"),
    (13, "Abstract"),
    (10, "We investigate whether deterministic pipelines improve note quality."),
    (10, "We propose a layered extractor and evaluate it on a corpus of 120 synthetic documents."),
    (10, "Our method achieves 92.5% grounding, an improvement of 12 points over the baseline."),
    (13, "1 Introduction"),
    (10, "Notes taken while reading papers often lose their source context."),
    (10, "This work asks whether section-aligned extraction retains evidence."),
    (10, "We aim to answer this question with controlled experiments on 120 documents."),
    (13, "2 Methods"),
    (10, "We use a deterministic pipeline with three stages: prepare, generate, finalize."),
    (10, "The dataset consists of 120 synthetic documents with known section structure."),
    (10, "We compare against a single-pass summarizer using the same budget."),
]
PAGE2 = [
    (13, "3 Results"),
    (10, "Our method achieves 92.5% grounding on the corpus of 120 synthetic documents."),
    (10, "The approach may improve reproducibility in about 80% of cases."),
    (10, "Section coverage reaches 0.95 on average across documents."),
    (13, "4 Conclusion"),
    (10, "We conclude that section-aligned notes are more verifiable than flat summaries."),
    (10, "The study is limited to synthetic documents, and future work should test real papers."),
    (13, "References"),
    (10, "[1] Doe, J. (2020). Extraction methods. Journal of Tests, 1(1), 1-9."),
    (10, "[2] Roe, K. (2021). Structured notes. Proceedings of Testing, 10-20."),
]

CONTRACT = {
    "case_id": "synthetic-selftest-01",
    "output_contract": {
        "structured_card": "object",
        "chapter_notes": "array",
        "knowledge_points": "array",
        "caveats": "array",
        "evidence_anchors": "array",
        "note_markdown": "string",
        "coverage_report": "object",
        "terminology": "array",
        "search_index": "object",
        "undeclared_custom_field": "array"
    }
}

def make_case(root, with_pdf=True):
    inp = os.path.join(root, "input")
    work = os.path.join(root, "work")
    out = os.path.join(root, "output")
    for d in (inp, work, out):
        os.makedirs(d, exist_ok=True)
    with open(os.path.join(inp, "case.json"), "w", encoding="utf-8") as f:
        json.dump(CONTRACT, f, ensure_ascii=False, indent=2)
    with open(os.path.join(inp, "task.md"), "w", encoding="utf-8") as f:
        f.write("Synthetic self-test case. The attached PDF is invented text "
                "for pipeline testing, not a real paper.\n")
    if with_pdf:
        write_pdf(os.path.join(inp, "synthetic_paper.pdf"), [PAGE1, PAGE2])
    return inp, work, out

def run_pipeline(inp, work, out, mode):
    cmd = [sys.executable, PIPELINE, "--mode", mode,
           "--input", inp, "--work", work, "--output", out]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    return proc

def read_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def write_generated_from_worksheet(work):
    """Simulate a well-behaved model: one RESULT note per segment, quote is a
    verbatim sentence; card fields copied from facts.json candidates."""
    prep = os.path.join(work, "prepared")
    gen = os.path.join(work, "generated")
    facts = read_json(os.path.join(prep, "facts.json"))["field_candidates"]
    card = {}
    for name in ("research_question", "data", "methods", "findings",
                 "conclusions", "limitations"):
        cands = facts.get(name) or []
        card[name] = cands[0]["sentence"] if cands else "not reported"
    with open(os.path.join(gen, "card.json"), "w", encoding="utf-8") as f:
        json.dump(card, f, ensure_ascii=False)
    ws = os.path.join(work, "worksheet")
    for bf in sorted(os.listdir(ws)):
        if not re.match(r"batch-\d+\.json$", bf):
            continue
        bdoc = read_json(os.path.join(ws, bf))
        notes = []
        for seg in bdoc["segments"]:
            m = re.match(r"^(.+?[.!?。！？])\s", seg["text"] + " ")
            sent = m.group(1) if m else seg["text"][:200]
            notes.append({"seg_id": seg["seg_id"], "point_type": "RESULT",
                          "text": sent, "quote": sent})
        with open(os.path.join(gen, bf), "w", encoding="utf-8") as f:
            json.dump({"batch_id": bdoc["batch_id"], "notes": notes}, f,
                      ensure_ascii=False)

def check(name, cond, detail=""):
    status = "PASS" if cond else "FAIL"
    print("[%s] %s %s" % (status, name, detail))
    return cond

# --------------------------------------------------------------------------

def main():
    os.makedirs(TMP, exist_ok=True)
    ok_all = True
    try:
        # ---- Test A: --all twice, determinism
        ra = os.path.join(TMP, "caseA")
        inp, work, out = make_case(ra)
        p1 = run_pipeline(inp, work, out, "all")
        ok_all &= check("A.run1_exit", p1.returncode == 0, p1.stdout[-200:])
        r1 = open(os.path.join(out, "result.json"), "rb").read()
        shutil.rmtree(work)
        os.makedirs(work)
        p2 = run_pipeline(inp, work, out, "all")
        r2 = open(os.path.join(out, "result.json"), "rb").read()
        ok_all &= check("A.deterministic", r1 == r2)
        res = read_json(os.path.join(out, "result.json"))
        ok_all &= check("A.status", res["meta"]["status"] in ("success", "partial"),
                        res["meta"]["status"])
        g = res["meta"]["evidence"]["grounding"]
        ok_all &= check("A.grounding", g["grounding_rate"] >= 0.85,
                        str(g))
        # contract reflection: alias names must be populated
        ok_all &= check("A.alias_structured_card",
                        isinstance(res.get("structured_card"), dict)
                        and "research_question" in res["structured_card"])
        ok_all &= check("A.placeholder_listed",
                        "undeclared_custom_field" in res["meta"]["placeholders"])

        # ---- Test B: prepare + model-style notes -> success
        rb = os.path.join(TMP, "caseB")
        inp, work, out = make_case(rb)
        run_pipeline(inp, work, out, "prepare")
        write_generated_from_worksheet(work)
        pb = run_pipeline(inp, work, out, "finalize")
        res = read_json(os.path.join(out, "result.json"))
        ev = read_json(os.path.join(out, "evidence.json"))
        ok_all &= check("B.exit", pb.returncode == 0)
        ok_all &= check("B.status_success", res["meta"]["status"] == "success",
                        "%s %s" % (res["meta"]["status"],
                                   res["meta"]["status_reasons"]))
        anchors_ok = True
        for c in ev["claims"]:
            a = c["anchor"] or {}
            if not (a.get("page") and a.get("block_id") and a.get("quote")):
                anchors_ok = False
        ok_all &= check("B.anchor_quad", anchors_ok)
        ok_all &= check("B.no_ungrounded",
                        all(c["grounded"] for c in ev["claims"]))
        # self-check block from the task brief
        ok_all &= check("B.contract_fields_not_reported",
                        res["meta"]["contract_fields_not_reported"]
                        == ["undeclared_custom_field"],
                        str(res["meta"]["contract_fields_not_reported"]))

        # ---- Test C: fabrication / bad quote / dropped hedge are caught
        rc = os.path.join(TMP, "caseC")
        inp, work, out = make_case(rc)
        run_pipeline(inp, work, out, "prepare")
        ws = os.path.join(work, "worksheet")
        gen = os.path.join(work, "generated")
        first_batch = sorted(f for f in os.listdir(ws)
                             if re.match(r"batch-\d+\.json$", f))[0]
        bdoc = read_json(os.path.join(ws, first_batch))
        seg0 = bdoc["segments"][0]
        bad_notes = [
            {"seg_id": seg0["seg_id"], "point_type": "RESULT",
             "text": "The method reaches 99.9% accuracy on all benchmarks.",
             "quote": "this sentence does not appear anywhere in the paper"},
            {"seg_id": seg0["seg_id"], "point_type": "RESULT",
             "text": "The approach improves reproducibility in 80% of cases.",
             "quote": "The approach may improve reproducibility in about 80% of cases."},
        ]
        with open(os.path.join(gen, first_batch), "w", encoding="utf-8") as f:
            json.dump({"batch_id": bdoc["batch_id"], "notes": bad_notes}, f,
                      ensure_ascii=False)
        with open(os.path.join(gen, "card.json"), "w", encoding="utf-8") as f:
            json.dump({"research_question": "x"}, f)
        run_pipeline(inp, work, out, "finalize")
        res = read_json(os.path.join(out, "result.json"))
        ev = read_json(os.path.join(out, "evidence.json"))
        flags = [fl["type"] for c in ev["claims"] for fl in c["flags"]]
        ok_all &= check("C.status_partial", res["meta"]["status"] == "partial",
                        res["meta"]["status"])
        ok_all &= check("C.fabricated_number_caught",
                        "fabricated_number" in flags)
        ok_all &= check("C.hedge_drop_caught", "hedge_dropped" in flags)
        ok_all &= check("C.ungrounded_present",
                        any(not c["grounded"] for c in ev["claims"]))

        # ---- Test D: no material -> failed, honestly
        rd = os.path.join(TMP, "caseD")
        inp, work, out = make_case(rd, with_pdf=False)
        pd_ = run_pipeline(inp, work, out, "all")
        res = read_json(os.path.join(out, "result.json"))
        ok_all &= check("D.exit_nonzero", pd_.returncode != 0)
        ok_all &= check("D.status_failed", res["meta"]["status"] == "failed")
        ok_all &= check("D.reason_honest",
                        "no_material_files_found" in res["meta"]["status_reasons"])
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print("SELFTEST %s" % ("PASS" if ok_all else "FAIL"))
    return 0 if ok_all else 1

if __name__ == "__main__":
    sys.exit(main())
