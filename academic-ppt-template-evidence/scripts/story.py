#!/usr/bin/env python3
"""S2: build a source-bounded outline; every scientific sentence has an anchor."""
from __future__ import annotations

import argparse
from pathlib import Path
import re

from common import (clean_text, load_rules, numbers, read_json, record, sentence_clip,
                    setup_logging, update_manifest, write_json)

SENTENCE = re.compile(r"(?<=[.!?。！？])\s+")


def paper_title(pages: list[dict]) -> tuple[str, str]:
    lines = [clean_text(x) for x in pages[0]["text"].splitlines() if clean_text(x)]
    ignored = ("arxiv", "http", "proceedings", "conference", "copyright", "permission", "attribution")
    candidates = []
    for order, line in enumerate(lines[:24]):
        words = line.split()
        if not 2 <= len(words) <= 14 or not 8 <= len(line) <= 180: continue
        if any(k in line.lower() for k in ignored) or "@" in line or any(mark in line for mark in ("∗", "†", "‡")): continue
        title_like = sum(w[0].isupper() for w in words if w and w[0].isalpha()) / max(1, len(words))
        common = sum(w.strip("-–—").lower() in {"a", "an", "the", "is", "all", "you", "and", "of", "for", "with", "on", "in", "to"} for w in words)
        score = title_like * 8 + min(len(words), 8) * 0.15 + common * 0.05 - order * 0.01
        candidates.append((score, line))
    title = max(candidates, default=(0, "Research presentation"), key=lambda row: row[0])[1]
    return title, title


def nearest_section(paper: dict, page: int, quote: str = "") -> str:
    page_text = paper["pages"][page - 1]["text"] if 0 < page <= len(paper["pages"]) else ""
    normalized_page = clean_text(page_text)
    quote_offset = normalized_page.find(clean_text(quote)[:60]) if quote else -1
    choices = []
    for section in paper["sections"]:
        if section["page"] < page: choices.append(section)
        elif section["page"] == page:
            section_offset = normalized_page.find(section["title"])
            if quote_offset < 0 or (0 <= section_offset <= quote_offset) or (section_offset < 0 and section.get("offset", 0) == 0):
                choices.append(section)
    return choices[-1]["title"] if choices else "source page"


def anchor(paper: dict, page: int, quote: str, kind: str = "text", label: str | None = None) -> dict:
    data = {"source": Path(paper["path"]).name, "page": page,
            "section": nearest_section(paper, page, quote), "quote": clean_text(quote)[:500]}
    if label: data[kind] = label
    return data


def select_page(paper: dict, keywords: tuple[str, ...], fallback: int) -> int:
    for section in paper["sections"]:
        if any(k in section["title"].lower() for k in keywords):
            return section["page"]
    return min(max(1, fallback), max(1, len(paper["pages"])))


def sentences_for(paper: dict, page: int, limit: int, require_numbers: bool = False,
                  extra_pages: int = 0, start_keywords: tuple[str, ...] = ()) -> list[str]:
    raw = "\n".join(paper["pages"][p - 1]["text"] for p in range(page, min(len(paper["pages"]), page + extra_pages) + 1))
    lines = raw.splitlines()
    if start_keywords:
        for i, line in enumerate(lines):
            stripped = clean_text(line)
            heading_line = bool(re.match(r"^\d+(?:\.\d+)*\s+[A-Za-z]", stripped)) or stripped.lower() in start_keywords
            if len(stripped) <= 100 and heading_line and any(k in line.lower() for k in start_keywords):
                lines = lines[i:]; break
    lines = [line for line in lines if not (len(clean_text(line)) <= 100 and
             re.match(r"^\s*\d+(?:\.\d+)*\s+[A-Za-z]", line))]
    text = clean_text("\n".join(lines))
    candidates = []
    for sentence in SENTENCE.split(text):
        sentence = clean_text(sentence)
        if not 45 <= len(sentence) <= 700: continue
        lower = sentence.lower()
        if lower.startswith(("references", "acknowledg")) or "@" in sentence: continue
        if re.match(r"^(?:Figure|Fig\.?|Table)\s*\d+", sentence, re.I): continue
        if re.match(r"^\(\d{4}\)", sentence): continue  # trailing bibliography/table row, not a result claim
        if len(numbers(sentence)) > 6: continue  # dense table rows are not presentation prose
        if require_numbers and not numbers(sentence): continue
        if require_numbers and not any(k in lower for k in ("achiev", "result", "accuracy", "bleu", "improv",
                                                               "outperform", "score", "error", "table", "figure",
                                                               "increase", "decrease", "%")): continue
        candidates.append(sentence)
    if require_numbers:
        outcome_words = ("outperform", "achiev", "score", "better", "worse", "improv", "state of the art",
                         "drops", "performs", "yield")
        candidates.sort(key=lambda s: -sum(word in s.lower() for word in outcome_words))
    return candidates[:limit]


def locate_quote(paper: dict, quote: str, preferred_page: int) -> int | None:
    needle = clean_text(quote)
    if not needle: return None
    order = [preferred_page] + [p for p in range(1, len(paper["pages"]) + 1) if p != preferred_page]
    for page in order:
        if needle in clean_text(paper["pages"][page - 1]["text"]): return page
    return None


def make_slide(paper: dict, page_type: str, title: str, claim: str, sentences: list[str],
               page: int, figure_ids: list[str] | None = None) -> dict:
    claim_page = locate_quote(paper, claim, page)
    ev = [anchor(paper, claim_page, claim)] if claim_page else []
    bullets = []
    bullet_limit = 2 if page_type.startswith("results") else 3 if page_type in ("method", "background") else 4
    for sentence in sentences[:bullet_limit]:
        source_page = locate_quote(paper, sentence, page)
        bullets.append({"text": sentence_clip(sentence, 180),
                        "evidence": [anchor(paper, source_page, sentence)] if source_page else []})
    return {"page_type": page_type, "title": title, "claim": sentence_clip(claim, 150),
            "claim_type": "source_quote" if claim_page else "synthetic_fallback",
            "bullets": bullets, "figure_ids": figure_ids or [], "evidence": ev,
            "notes": "", "time_seconds": 0}


def assign_layouts(slides: list[dict], template: dict, rules: dict) -> list[dict]:
    records = []
    layouts = template["layouts"]
    for slide in slides:
        keys = rules["layout_mapping"].get(slide["page_type"], ["content"])
        need_picture = slide["page_type"] == "results_figure"
        scored = []
        for layout in layouts:
            name = layout["name"].lower()
            score = sum(8 for key in keys if key.lower() in name)
            types = " ".join(p["type"].lower() for p in layout["placeholders"])
            if "title" in types: score += 2
            if any(k in types for k in ("body", "object")): score += 2
            if slide["page_type"] == "cover" and "title slide" in name: score += 12
            if slide["page_type"] == "cover" and not any(k in types for k in ("body", "object")): score += 2
            if need_picture and "picture" in types: score += 7
            if slide["page_type"] == "qa" and not layout["placeholders"]: score += 4
            scored.append((score, -layout["index"], layout))
        best = max(scored, key=lambda row: (row[0], row[1]))[2]
        slide["layout_index"] = best["index"]
        slide["layout_name"] = best["name"]
        slide["layout_reason"] = "keyword/placeholder score"
        if best["name"] and not any(k.lower() in best["name"].lower() for k in keys):
            records.append(record("S2", "layout-substitution", "preferred layout unavailable",
                                  slide["title"], after={"layout": best["name"], "index": best["index"]}, severity="WARN"))
    return records


def build_outline(paper: dict, constraints: dict, template: dict) -> tuple[list[dict], list[dict], list[str]]:
    n = constraints["slide_count"]
    title, title_quote = (paper.get("title") or paper_title(paper["pages"])[0],
                          paper.get("title") or paper_title(paper["pages"])[0])
    slides = [make_slide(paper, "cover", title, title, [], 1)]
    slides[0]["subtitle"] = f"Evidence-grounded briefing · {constraints['audience']}"
    slides[0]["evidence"] = [anchor(paper, 1, title_quote)]
    background_page = select_page(paper, ("introduction", "background"), 1)
    method_page = select_page(paper, ("method", "model architecture", "approach"), max(2, len(paper["pages"]) // 3))
    result_page = select_page(paper, ("result", "experiment", "evaluation"), max(2, 2 * len(paper["pages"]) // 3))
    conclusion_page = select_page(paper, ("conclusion",), len(paper["pages"]))
    fixed_tail = 4  # outline, limitations, conclusion, Q&A; background/method/results fill the middle.
    middle = max(1, n - fixed_tail - 1)
    background_count = 1 if middle >= 3 else 0
    method_count = 1 if middle >= 2 else 0
    result_count = max(1, middle - background_count - method_count)
    if background_count:
        ss = sentences_for(paper, background_page, 4, extra_pages=1, start_keywords=("introduction", "background"))
        slides.append(make_slide(paper, "background", "Research problem and context",
                                 ss[0] if ss else "The source describes the research problem in this section.",
                                 ss[1:] or ss, background_page))
    if method_count:
        ss = sentences_for(paper, method_page, 5, extra_pages=1,
                           start_keywords=("model architecture", "method", "approach"))
        method_slide = make_slide(paper, "method", "Method and study design",
                                 ss[0] if ss else "The method is summarized from the anchored source section.",
                                 ss[1:] or ss, method_page)
        method_figures = [c for c in paper["captions"] if c["kind"] == "figure" and c["page"] >= method_page]
        if method_figures:
            cap = method_figures[0]
            method_slide["figure_ids"] = [cap["id"]]
            method_slide["evidence"].append(anchor(paper, cap["page"], cap["caption"], "figure", cap["label"]))
        slides.append(method_slide)
    captions = sorted(paper["captions"], key=lambda c: (c["page"] < result_page, c["page"],
                                                       0 if c["kind"] == "table" else 1, c["id"]))
    for i in range(result_count):
        cap = captions[i] if i < len(captions) else None
        page = cap["page"] if cap else min(len(paper["pages"]), result_page + i - (0 if captions else 0))
        ss = sentences_for(paper, page, 5, require_numbers=True)
        if not ss: ss = sentences_for(paper, page, 4)
        page_type = "results_table" if cap and cap["kind"] == "table" else "results_figure"
        slide = make_slide(paper, page_type, cap["label"] if cap else f"Results {i + 1}",
                           ss[0] if ss else (cap["caption"] if cap else "Results are anchored to the source page."),
                           ss[1:] or ss, page, [cap["id"]] if cap else [])
        if cap: slide["evidence"].append(anchor(paper, page, cap["caption"], cap["kind"], cap["label"]))
        slides.append(slide)
    limitation_page = conclusion_page
    conclusion_pool = sentences_for(paper, conclusion_page, 12, extra_pages=0, start_keywords=("conclusion",))
    limitation_sentences = [s for s in conclusion_pool
                            if any(k in s.lower() for k in ("limitation", "however", "remain", "constraint", "fails"))]
    future_sentences = [s for s in conclusion_pool if any(k in s.lower() for k in ("future", "could", "may"))]
    uncertainty = []
    conclusion_sentences = sentences_for(paper, conclusion_page, 5, start_keywords=("conclusion",))
    if limitation_sentences:
        claim = limitation_sentences[0]
        limitation_slide = make_slide(paper, "limitations", "Limitations and interpretation", claim,
                                      limitation_sentences[1:4], limitation_page)
    elif future_sentences:
        claim = future_sentences[0]
        limitation_slide = make_slide(paper, "limitations", "Future directions and limitations", claim,
                                      future_sentences[1:4], limitation_page)
        uncertainty.append("No explicit limitation statement was located in the extracted conclusion; the slide presents source-stated future directions, not limitations.")
    else:
        claim = "No explicit limitations statement was located in the extracted conclusion section."
        uncertainty.append("Limitations slide reports extraction absence, not proof that the paper has no limitations.")
        limitation_slide = make_slide(paper, "limitations", "Limitations and interpretation", claim, [], limitation_page)
        if conclusion_sentences:
            limitation_slide["evidence"] = [anchor(paper, limitation_page, conclusion_sentences[0])]
            limitation_slide["claim_type"] = "extraction_finding"
        else:
            limitation_slide["evidence"] = []
    slides.append(limitation_slide)
    ss = conclusion_sentences
    slides.append(make_slide(paper, "conclusion", "Conclusions", ss[0] if ss else "Conclusion anchored to source text.",
                             ss[1:] or ss, conclusion_page))
    qa = make_slide(paper, "qa", "Questions & discussion", "Discussion", [], conclusion_page)
    qa["evidence"] = []
    slides.append(qa)
    # Insert agenda after cover and enforce exact count without dropping scientific evidence silently.
    agenda = {"page_type": "outline", "title": "Presentation roadmap",
              "claim": f"{n}-slide evidence-grounded narrative", "bullets": [], "figure_ids": [],
              "evidence": [], "notes": "Roadmap and timing.", "time_seconds": 0}
    slides.insert(1, agenda)
    slides = slides[:n]
    while len(slides) < n:
        insert_at = max(2, len(slides) - 2)
        source = slides[insert_at - 1]
        extra = dict(source)
        extra["title"] = source["title"] + " (continued)"
        extra["page_type"] = "method" if source["page_type"] == "method" else "background"
        slides.insert(insert_at, extra)
    agenda["bullets"] = [{"text": s["title"], "evidence": []} for s in slides if s["page_type"] not in ("cover", "outline")]
    total_seconds = max(60, int(constraints["duration_minutes"] * 60))
    weights = [0.6 if s["page_type"] in ("cover", "outline", "qa") else 1.5 if s["page_type"].startswith("results") else 1.0 for s in slides]
    unit = total_seconds / sum(weights)
    for i, slide in enumerate(slides, 1):
        slide["slide"] = i
        slide["time_seconds"] = round(unit * weights[i - 1])
        refs = "; ".join(f"p.{a['page']} {a.get('figure', a.get('table', ''))}".strip() for a in slide["evidence"])
        slide["notes"] = f"Time: {slide['time_seconds']}s. Claim: {slide['claim']} Sources: {refs or 'structural slide; no scientific claim'}."
    records = assign_layouts(slides, template, load_rules())
    return slides, records, uncertainty


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    args = ap.parse_args()
    work = Path(args.work); logger = setup_logging(work, "S2-story")
    manifest = read_json(work / "manifest.json")
    paper = read_json(work / "paper.json")
    slides, records, uncertainty = build_outline(paper, manifest["constraints"], manifest["template"])
    starting = manifest.get("starting_deck")
    if starting:
        for spec in slides:
            original = starting["slides"][min(spec["slide"], len(starting["slides"])) - 1] if starting.get("slides") else None
            if original:
                spec["adapted_from_start_slide"] = original["slide"]
                spec["notes"] += " Starting-deck source text: " + sentence_clip(" | ".join(original.get("text", [])), 240)
        records.append(record("S2", "starting-deck-adaptation", "existing deck supplied alongside target template",
                              Path(starting["path"]).name, after="page text retained in notes; factual claims remain PDF-anchored"))
    expected = manifest["constraints"]["slide_count"]
    def valid_anchor(item):
        page = item.get("page")
        return bool(page and item.get("quote") and clean_text(item["quote"]) in
                    clean_text(paper["pages"][page - 1]["text"]))
    bad = []
    for slide in slides:
        if slide["page_type"] in ("outline", "qa"): continue
        if slide.get("claim_type") == "synthetic_fallback":
            bad.append(slide["slide"]); continue
        if slide.get("claim_type") != "extraction_finding" and not any(valid_anchor(a) for a in slide.get("evidence", [])):
            bad.append(slide["slide"]); continue
        if any(not b.get("evidence") or not all(valid_anchor(a) for a in b["evidence"]) for b in slide.get("bullets", [])):
            bad.append(slide["slide"])
    gate = "PASS" if len(slides) == expected and not bad else "FAIL"
    write_json(work / "outline.json", {"slides": slides, "gate2": gate})
    manifest["change_records"] = [r for r in manifest.get("change_records", []) if r.get("stage") != "S2"]
    write_json(work / "manifest.json", manifest)
    update_manifest(work / "manifest.json", "story", {"outline": str(work / "outline.json"),
                    "gate2": gate, "uncertainty": uncertainty}, records)
    logger.info("Gate2 %s slides=%d invalid_anchor_slides=%s", gate, len(slides), bad)
    return 0 if gate == "PASS" else 3


if __name__ == "__main__":
    raise SystemExit(main())
