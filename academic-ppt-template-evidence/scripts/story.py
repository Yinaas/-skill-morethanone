#!/usr/bin/env python3
"""S2: create a reviewable mainline/page-plan draft with page-local evidence anchors."""
from __future__ import annotations

import argparse
from pathlib import Path
import re

from common import (NUMBER_RE, clean_text, file_record, load_rules, read_json, record,
                    sentence_clip, setup_logging, skill_root, update_manifest, write_json)

SENTENCE = re.compile(r"(?<=[.!?。！？])\s+")
LOCATOR = re.compile(r"\b(?:Figure|Fig\.?|Table)\s*[A-Za-z]?\d+(?:[.-]\d+)?", re.I)
CITATION = re.compile(r"\[[0-9,\s\-–]+\]")


def sentences(paper: dict, keywords: tuple[str, ...], numeric: bool = False) -> list[dict]:
    paper_title = clean_text(paper.get("title", "")).lower()
    sections = [s for s in paper.get("sections", []) if clean_text(s["title"]).lower() != paper_title]
    pages = {s["page"] for s in sections if any(k in s["title"].lower() for k in keywords)}
    if not pages:
        pages = set(range(1, min(3, len(paper["pages"])) + 1)) if any(k in keywords for k in ("introduction", "background")) else set()
    found = []
    registered_headings = {clean_text(s["title"]).lower() for s in sections}
    for page in sorted(pages):
        blocks = paper["pages"][page - 1].get("paragraphs", [])
        start = None
        for keyword in keywords:
            start = next((i for i, block in enumerate(blocks) if keyword in clean_text(block.get("text", "")).lower() and
                          (clean_text(block.get("text", "")).lower() in registered_headings or re.match(r"^\d+(?:\.\d+)*[.)]?\s+", clean_text(block.get("text", ""))))), None)
            if start is not None:
                break
        if start is not None:
            end = len(blocks)
            for i in range(start + 1, len(blocks)):
                text = clean_text(blocks[i]["text"])
                if text.lower() in registered_headings or re.match(r"^(References|Acknowledgements?)", text, re.I):
                    end = i; break
            blocks = blocks[start + 1:end]
        for block in blocks:
            block_text = clean_text(block.get("text", ""))
            if re.match(r"^(figure|fig\.?|table|references|acknowledg|\[\d+\])", block_text, re.I) or "proper attribution" in block_text.lower():
                continue
            for value in SENTENCE.split(block_text):
                value = clean_text(value)
                if not 35 <= len(value) <= 900 or "@" in value or len(list(NUMBER_RE.finditer(value))) > 8:
                    continue
                if re.match(r"^(?:\(\d{4}\)|\d+(?:\.\d+)*\s+[A-Z])", value):
                    continue
                if numeric and not NUMBER_RE.search(value): continue
                found.append({"text": value, "page": page, "paragraph_id": block.get("paragraph_id")})
    return found


def classify(paper: dict, registry: dict) -> tuple[str, str, list[str]]:
    corpus = clean_text(" ".join(p["text"] for p in paper["pages"])).lower()
    scored = []
    for name, rule in registry["types"].items():
        score = sum(1 for keyword in rule["keywords"] if keyword.lower() in corpus)
        if score:
            scored.append((score, name))
    if not scored:
        return "unknown", "unsupported", ["Paper type could not be established from source text; use the generic contribution-led strategy."]
    scored.sort(key=lambda item: (-item[0], item[1]))
    uncertainty = []
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        uncertainty.append(f"Paper-type keywords are ambiguous among {scored[0][1]} and {scored[1][1]}; Agent review is required.")
    return scored[0][1], "inferred", uncertainty


def numeric_claims(text: str, evidence_ids: list[str], outcome: str) -> list[dict]:
    claims = []
    for match in NUMBER_RE.finditer(text):
        if any(locator.start() <= match.start() < locator.end() for locator in list(LOCATOR.finditer(text)) + list(CITATION.finditer(text))): continue
        token = match.group(0).strip()
        number = re.match(r"[-+−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:\s*[eE][-+]?\d+)?", token)
        value = number.group(0) if number else token
        claims.append({
            "text": token, "value": value, "unit": token[len(value):].strip() or None,
            "variable": "", "group": None, "statistic": "unspecified", "effect_measure": None,
            "adjusted": None, "outcome_level": outcome,
            "evidence_id": evidence_ids[0] if evidence_ids else "E999", "verification_status": "unverified",
        })
    return claims


def build(paper: dict, constraints: dict, template: dict) -> tuple[dict, dict, list[dict]]:
    source = {"source_id": "S001", "source_filename": Path(paper["path"]).name,
              "source_sha256": paper["file"]["sha256"], "source_path": paper["path"], "role": "primary_paper"}
    evidence: list[dict] = []
    caption_ids = {}
    for caption in paper.get("captions", []):
        prefix = "F" if caption["kind"] == "figure" else "T"
        caption_ids[caption["id"]] = f"{prefix}{len(caption_ids) + 1:03d}"

    def add_evidence(item: dict | None, caption: dict | None = None) -> str | None:
        if not item:
            return None
        page = item["page"]
        quote = clean_text(item["text"])
        if not quote or quote not in clean_text(paper["pages"][page - 1]["text"]):
            return None
        for existing in evidence:
            if existing["physical_page"] == page and existing["source_excerpt"] == quote and existing["figure_id"] == (caption_ids.get(caption["id"]) if caption else None):
                return existing["evidence_id"]
        section = next((s["title"] for s in reversed(paper.get("sections", [])) if s["page"] <= page), None)
        eid = f"E{len(evidence) + 1:03d}"
        paragraph = next((p for p in paper["pages"][page - 1].get("paragraphs", []) if quote[:80] in clean_text(p.get("text", "")) or clean_text(p.get("text", ""))[:80] in quote), None)
        evidence.append({
            "evidence_id": eid, "source_id": "S001", "physical_page": page,
            "printed_page": paper["pages"][page - 1].get("printed_page"), "section": section,
            "paragraph_id": item.get("paragraph_id") or (paragraph or {}).get("paragraph_id"), "figure_id": caption_ids.get(caption["id"]) if caption else None,
            "table_id": caption_ids.get(caption["id"]) if caption and caption["kind"] == "table" else None,
            "panel_id": caption.get("panel_id") if caption else None,
            "caption": caption.get("caption", "") if caption else "", "source_excerpt": quote,
            "evidence_type": "schematic" if caption and caption["kind"] == "figure" else "statistical_result" if NUMBER_RE.search(quote) else "background",
            "verification_status": "machine_verified",
        })
        return eid

    type_name, type_status, uncertainty = classify(paper, read_json(skill_root() / "rules" / "research_types.json"))
    pools = {
        "research_background": sentences(paper, ("introduction", "background")),
        "knowledge_gap": sentences(paper, ("introduction", "background")),
        "research_question": sentences(paper, ("introduction", "objective", "aim")),
        "objectives": sentences(paper, ("objective", "aim", "introduction")),
        "study_design": sentences(paper, ("method", "design", "approach", "materials", "model", "training")),
        "main_results": sentences(paper, ("result", "experiment", "evaluation", "finding"), numeric=True),
        "supporting_results": sentences(paper, ("result", "experiment", "evaluation", "analysis")),
        "limitations": sentences(paper, ("limitation", "discussion", "conclusion")),
        "conclusion": sentences(paper, ("conclusion", "discussion")),
    }
    selected: dict[str, dict] = {}
    for field in ["research_background", "knowledge_gap", "research_question", "objectives", "study_design", "limitations", "conclusion"]:
        candidates = pools[field]
        if field == "limitations":
            candidates = [item for item in candidates if any(k in item["text"].lower() for k in ("limit", "however", "not significant", "cannot", "remain", "generaliz"))]
        if field in {"knowledge_gap", "research_question"}:
            candidates = [item for item in candidates if any(k in item["text"].lower() for k in ("however", "unknown", "unclear", "gap", "aim", "question", "whether", "we propose", "we evaluate"))] or candidates
        item = candidates[0] if candidates else None
        eid = add_evidence(item)
        selected[field] = {"value": item["text"] if item and eid else None, "status": "reported" if item and eid else "unsupported", "evidence_refs": [eid] if eid else []}
        if not item:
            selected[field]["uncertainty"] = "No sufficiently anchored source statement was extracted; Agent must inspect the full paper or leave unsupported."
    result_capacity = max(1, n - 7) if (n := constraints["slide_count"]) >= 8 else 1
    for field, pool in [("main_results", pools["main_results"]), ("supporting_results", pools["supporting_results"])]:
        values, refs = [], []
        limit = result_capacity if field == "main_results" else 6
        chosen = pool[:limit]
        if field == "main_results" and chosen:
            negative = next((item for item in pool[:6] if item not in chosen and re.search(r"not (?:statistically )?significant|did not differ|no significant|null result|negative result", item["text"], re.I)), None)
            if negative:
                chosen[-1] = negative
        for item in chosen:
            eid = add_evidence(item)
            if eid:
                values.append(item["text"]); refs.append(eid)
        selected[field] = {"value": values, "status": "reported" if values else "unsupported", "evidence_refs": refs}
    for field in ["hypothesis", "population", "exposure_or_intervention", "comparison", "outcomes"]:
        selected[field] = {"value": None, "status": "unsupported", "evidence_refs": [], "uncertainty": "Not automatically inferred; require explicit source or Agent-authored inferred status with evidence."}
    selected["contribution"] = dict(selected["conclusion"])
    selected["contribution"]["status"] = "inferred" if selected["conclusion"]["status"] == "reported" else "unsupported"
    mainline = {"case_id": constraints["case_id"], "paper_type": type_name, "paper_type_status": type_status, **selected, "uncertainty": uncertainty}

    n = constraints["slide_count"]
    if n >= 8:
        slots = [("title", ["structural"])] + [("background", ["background"]), ("research_question", ["research_question"]), ("study_design", ["study_design"])]
        slots += [("main_results" if i < 2 else "secondary_results", ["main_results"] if i == 0 else ["supporting_results"]) for i in range(n - 7)]
        slots += [("limitations", ["limitations"]), ("conclusion", ["conclusion", "contribution"]), ("qa", ["qa"])]
    elif n == 7:
        slots = [("title", ["structural"]), ("research_question", ["research_question"]), ("study_design", ["study_design"]), ("main_results", ["main_results"]), ("limitations", ["limitations"]), ("conclusion", ["conclusion"]), ("qa", ["qa"])]
    elif n == 6:
        slots = [("title", ["structural"]), ("research_question", ["research_question"]), ("study_design", ["study_design"]), ("main_results", ["main_results"]), ("limitations", ["limitations"]), ("conclusion", ["conclusion"])]
    elif n == 5:
        slots = [("research_question", ["research_question"]), ("study_design", ["study_design"]), ("main_results", ["main_results"]), ("limitations", ["limitations"]), ("conclusion", ["conclusion"])]
    elif n == 4:
        slots = [("research_question", ["research_question", "study_design"]), ("main_results", ["main_results"]), ("limitations", ["limitations"]), ("conclusion", ["conclusion"])]
    elif n == 3:
        slots = [("study_design", ["research_question", "study_design"]), ("main_results", ["main_results"]), ("conclusion", ["limitations", "conclusion"])]
    elif n == 2:
        slots = [("study_design", ["research_question", "study_design"]), ("main_results", ["main_results", "limitations", "conclusion"])]
    else:
        slots = [("main_results", ["research_question", "study_design", "main_results", "limitations", "conclusion"])]

    slides, used_refs = [], set()
    combined_results = []
    for value, ref in zip((selected["main_results"]["value"] or []) + (selected["supporting_results"]["value"] or []), (selected["main_results"]["evidence_refs"] or []) + (selected["supporting_results"]["evidence_refs"] or [])):
        if ref not in {item[1] for item in combined_results}: combined_results.append((value, ref))
    result_values = [item[0] for item in combined_results]
    result_refs = [item[1] for item in combined_results]
    for index, (page_type, roles) in enumerate(slots, 1):
        claim, refs, bullets = "", [], []
        if page_type == "title":
            claim = paper.get("title") or Path(paper["path"]).stem
            refs = [add_evidence({"text": claim, "page": 1})]
        elif page_type == "qa":
            claim = "Questions and discussion"
        elif "main_results" in page_type or page_type == "secondary_results" or "main_results" in roles:
            result_index = min(len(result_values) - 1, sum(1 for s in slides if "results" in s["page_type"]))
            if result_values and result_index >= 0:
                claim = result_values[result_index]; refs = [result_refs[result_index]]
        else:
            role_aliases = {"background": "research_background"}
            field = next((role_aliases.get(role, role) for role in roles if role_aliases.get(role, role) in selected), "conclusion")
            value = selected[field]["value"]
            claim = value[0] if isinstance(value, list) and value else value if isinstance(value, str) else ""
            refs = selected[field]["evidence_refs"][:1]
        refs = [ref for ref in refs if ref]
        extraction_finding = page_type == "limitations" and not refs
        if extraction_finding:
            claim = "No explicit source limitation was extracted; this is an extraction limitation, not proof that none exists."
            roles = roles + ["extraction_limit"]
        used_refs.update(refs)
        if page_type not in {"title", "qa"} and not refs:
            uncertainty.append(f"{page_type} slide lacks direct evidence and requires Agent repair before delivery.")
        outcome = "primary" if page_type == "main_results" else "supporting"
        # Do not duplicate the claim as a truncated bullet. Agent may add distinct, separately anchored supporting bullets.
        bullets = []
        slide = {
            "slide_id": f"SL{index:03d}", "page_type": page_type, "narrative_roles": roles,
            "claim_id": f"C{index:03d}", "title": sentence_clip(claim or page_type.replace("_", " ").title(), 100),
            "claim": claim, "claim_strength": "structural" if page_type in {"title", "qa"} or extraction_finding else "not_significant" if "not significant" in claim.lower() else "reported",
            "claim_evidence_ids": refs, "claim_numeric_claims": numeric_claims(claim, refs, outcome), "bullets": bullets,
            "figure_ids": [], "layout": {}, "time_seconds": 60,
            "notes": {"opening": "Connect this slide to the preceding research logic.", "core_point": "Explain the evidence condition rather than reading the title.", "figure_explanation": "No figure is assigned unless explicitly bound in the plan.", "key_data": "Preserve every displayed value, unit and statistical qualifier.", "limitations": "State the applicable source scope and unresolved uncertainty.", "transition": "The next slide continues the research argument.", "qa": []},
            "transition_check": {"from_slide_id": f"SL{index - 1:03d}" if index > 1 else None, "relation": "Draft dependency; Agent must confirm question→design→evidence→scope logic.", "status": "needs_repair"},
        }
        claim_page = next((e["physical_page"] for e in evidence if e["evidence_id"] in refs), None)
        caption = next((c for c in paper.get("captions", []) if c["kind"] == "figure" and claim_page is not None and (c["page"] == claim_page or (page_type == "study_design" and claim_page < c["page"] <= claim_page + 2))), None)
        if caption and page_type in {"main_results", "secondary_results", "study_design", "mechanism"}:
            figure_id = caption_ids[caption["id"]]
            slide["figure_ids"] = [figure_id]
            caption_ref = add_evidence({"text": caption["caption"], "page": caption["page"]}, caption)
            if caption_ref:
                slide["claim_evidence_ids"] = list(dict.fromkeys(slide["claim_evidence_ids"] + [caption_ref]))
                refs = slide["claim_evidence_ids"]
        slides.append(slide)
    records = assign_layouts(slides, template, load_rules())
    total = round(constraints["duration_minutes"] * 60)
    if total < len(slides):
        raise ValueError("Requested duration is infeasible: each slide requires at least one second.")
    weights = [0.5 if s["page_type"] in {"title", "qa"} else 1.8 if s["page_type"] == "main_results" else 1.0 for s in slides]
    raw = [total * weight / sum(weights) for weight in weights]
    allocations = [max(1, int(value)) for value in raw]
    while sum(allocations) < total:
        index = max(range(len(slides)), key=lambda i: raw[i] - allocations[i]); allocations[index] += 1
    while sum(allocations) > total:
        candidates = [i for i, value in enumerate(allocations) if value > 1]
        if not candidates: raise ValueError("Cannot allocate a positive duration to every slide.")
        index = max(candidates, key=lambda i: allocations[i] - raw[i]); allocations[index] -= 1
    for slide, seconds in zip(slides, allocations): slide["time_seconds"] = seconds
    plan = {"case_id": constraints["case_id"], "sources": [source], "evidence": evidence, "slides": slides, "slide_count": len(slides), "uncertainty": uncertainty}
    return mainline, plan, records


def assign_layouts(slides: list[dict], template: dict, rules: dict) -> list[dict]:
    records = []
    layouts = template.get("layouts", [])
    for slide in slides:
        keys = rules["layout_mapping"].get(slide["page_type"], ["content"])
        scored = []
        for layout in layouts:
            name = layout.get("name", "").lower()
            types = " ".join(p["type"].lower() for p in layout.get("placeholders", []))
            score = sum(8 for key in keys if key.lower() in name) + (2 if "title" in types else 0)
            if any(k in types for k in ("body", "object")): score += 2
            if slide["figure_ids"] and "picture" in types: score += 8
            scored.append((score, -layout.get("index", 0), layout))
        if not scored:
            continue
        best = max(scored, key=lambda row: (row[0], row[1]))[2]
        slide["layout"] = {"layout_id": best.get("layout_id", f"L{best.get('index', 0):03d}"), "layout_name": best.get("name", "")}
        if keys and not any(key.lower() in best.get("name", "").lower() for key in keys):
            slide["layout"]["substitution_reason"] = "Preferred layout absent; selected actual layout by placeholder score."
            records.append(record("S2", "layout-substitution", "preferred layout unavailable", slide["slide_id"], after=slide["layout"], severity="WARN"))
    return records


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", default="/app/work")
    args = parser.parse_args()
    work = Path(args.work); logger = setup_logging(work, "S2-story")
    manifest = read_json(work / "manifest.json")
    mainline, plan, records = build(read_json(work / "paper.json"), manifest["constraints"], manifest["template"])
    import jsonschema
    for name, value in [("mainline", mainline), ("page_plan", plan)]:
        schema = read_json(skill_root() / "schemas" / f"{name}.schema.json")
        jsonschema.Draft202012Validator(schema).validate(value)
    write_json(work / "mainline.json", mainline); write_json(work / "page_plan.json", plan)
    update_manifest(work / "manifest.json", "story", {"mainline": "mainline.json", "page_plan": "page_plan.json", "uncertainty": plan["uncertainty"]}, records)
    logger.info("mainline/page_plan draft written: paper_type=%s slides=%d evidence=%d", mainline["paper_type"], len(plan["slides"]), len(plan["evidence"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
