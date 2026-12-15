#!/usr/bin/env python3
"""Create a conservative baseline plan or validate a model-authored plan.

The model writes plan_draft.json; this script owns hard constraints and evidence.
No scientific statement is generated from labels or domain priors.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from common import (
    WORK, compact, exact_excerpt, issue, read_json, sentence_excerpt,
    sha256_file, slide_count_policy, write_json,
)

ROLES = ("overview", "problem", "method", "result", "limitations", "conclusion")


def section_map(paper: dict[str, Any]) -> dict[str, str]:
    return {str(s.get("id")): compact(s.get("heading")) for s in paper.get("sections", [])}


def enrich_evidence(ref: dict[str, Any], paper: dict[str, Any]) -> dict[str, Any]:
    source = paper.get("source", {})
    ref["source_id"] = ref.get("source_id") or "paper"
    ref["source_path"] = source.get("path")
    ref["source_sha256"] = source.get("sha256")
    ref["physical_page"] = ref.get("page")
    return ref


def evidence_for(paragraph: dict[str, Any], sections: dict[str, str]) -> dict[str, Any]:
    return {
        "page": paragraph.get("page"),
        "section": sections.get(str(paragraph.get("section")), paragraph.get("section")),
        "paragraph_id": paragraph.get("id"),
        "quote": exact_excerpt(paragraph.get("text"), 420),
    }


def useful_paragraphs(paper: dict[str, Any]) -> list[dict[str, Any]]:
    result = []
    for paragraph in paper.get("paragraphs", []):
        text = compact(paragraph.get("text"))
        if len(text) < 35:
            continue
        if re.match(r"^(?:Figure|Fig\.?|Table|图|表)\s*[A-Za-z]?\d+", text, re.I):
            continue
        result.append(paragraph)
    return result


def by_section(paragraphs: list[dict[str, Any]], paper: dict[str, Any], pattern: str) -> list[dict[str, Any]]:
    sections = section_map(paper)
    rx = re.compile(pattern, re.I)
    selected = [p for p in paragraphs if rx.search(sections.get(str(p.get("section")), ""))]
    return selected


def unique_paragraphs(groups: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    seen = set()
    result = []
    for group in groups:
        for paragraph in group:
            key = paragraph.get("id")
            if key not in seen:
                seen.add(key)
                result.append(paragraph)
    return result


def make_slide(role: str, title: str, paragraphs: list[dict[str, Any]], paper: dict[str, Any],
               max_bullets: int = 3) -> dict[str, Any]:
    sections = section_map(paper)
    bullets = []
    evidence = []
    for paragraph in paragraphs[:max_bullets]:
        ref = evidence_for(paragraph, sections)
        bullets.append({"text": sentence_excerpt(paragraph.get("text"), 170), "statement_type": "direct_result", "evidence": [ref]})
        evidence.append(ref)
    return {
        "id": role,
        "role": role,
        "title": title,
        "assertion": title,
        "assertion_type": "direct_result",
        "page_class": "core",
        "bullets": bullets,
        "figures": [],
        "notes": ["本页为保底原文摘录版；增强时应压缩文案，保留证据定位。"],
        "evidence": evidence,
        "symbols": [],
    }


def baseline_plan(task: dict[str, Any], paper: dict[str, Any]) -> dict[str, Any]:
    limit = int(task.get("constraints", {}).get("slide_limit", 12))
    max_bullets = int(task.get("defaults", {}).get("max_bullets", 5))
    paragraphs = useful_paragraphs(paper)
    if not paragraphs:
        raise ValueError("No usable source paragraphs were extracted; a content-bearing baseline cannot be planned.")
    abstract = by_section(paragraphs, paper, r"abstract|摘要")
    methods = by_section(paragraphs, paper, r"method|methodology|approach|model|方法|模型")
    results = by_section(paragraphs, paper, r"result|evaluation|experiment|analysis|结果|实验|分析")
    limits = by_section(paragraphs, paper, r"limitation|discussion|限制|讨论")
    conclusions = by_section(paragraphs, paper, r"conclusion|结论")
    background = by_section(paragraphs, paper, r"introduction|background|引言|绪论|背景")
    first = paragraphs[0]
    metadata_title = compact(paper.get("metadata", {}).get("title"))
    paper_title = metadata_title if metadata_title and metadata_title in source_corpus(paper) else sentence_excerpt(first.get("text"), 150)
    slides: list[dict[str, Any]] = []
    overview = make_slide("overview", "研究材料与汇报主线", [first], paper, 1)
    overview["bullets"].insert(0, {"text": paper_title, "statement_type": "direct_result", "evidence": [evidence_for(first, section_map(paper))]})
    overview["evidence"].insert(0, evidence_for(first, section_map(paper)))
    slides.append(overview)
    candidates: list[dict[str, Any]] = []
    if limit >= 3:
        candidates.append(make_slide("problem", "研究背景与问题（原文摘录）", unique_paragraphs([abstract, background, paragraphs]), paper))
    if limit >= 4:
        candidates.append(make_slide("method", "方法与分析路径（原文摘录）", unique_paragraphs([methods, abstract, paragraphs]), paper))
    figures = paper.get("figures", [])
    for index, figure in enumerate(figures):
        if len(slides) + len(candidates) >= max(1, limit - 1):
            break
        refs = figure.get("body_references") or []
        ref_paragraphs = [p for p in results if p.get("id") in {r.get("paragraph_id") for r in refs}]
        if not ref_paragraphs:
            ref_paragraphs = [p for p in paragraphs if p.get("page") == figure.get("caption_page")]
        slide = make_slide("result", f"{figure.get('id')}：结果证据（原文摘录）", ref_paragraphs or paragraphs, paper, 2)
        slide["id"] = f"result-{index + 1}"
        slide["figures"] = [{
            "id": figure.get("id"), "mode": "original", "source_page": figure.get("caption_page"),
            "caption": figure.get("caption"), "bbox": None,
            "evidence": [{"page": figure.get("caption_page"), "figure": figure.get("id"), "quote": figure.get("caption")}],
        }]
        candidates.append(slide)
    if not any(s["role"] == "result" for s in candidates) and limit >= 5:
        candidates.append(make_slide("result", "主要结果（原文摘录）", unique_paragraphs([results, abstract, paragraphs]), paper))
    if limit >= 6:
        candidates.append(make_slide("limitations", "讨论与限制（原文摘录）", unique_paragraphs([limits, conclusions, paragraphs]), paper, 2))
    if limit >= 2:
        candidates.append(make_slide("conclusion", "结论与后续讲解（原文摘录）", unique_paragraphs([conclusions, abstract, paragraphs]), paper, 2))
    for slide in candidates:
        if len(slides) >= limit:
            break
        slides.append(slide)
    slides = slides[:limit]
    for index, slide in enumerate(slides, 1):
        slide["id"] = f"s{index:02d}-{slide['role']}"
        slide["slide"] = index
        slide["bullets"] = slide["bullets"][:max_bullets]
        for ref in slide.get("evidence", []):
            enrich_evidence(ref, paper)
        for bullet in slide.get("bullets", []):
            for ref in bullet.get("evidence", []):
                enrich_evidence(ref, paper)
        for figure in slide.get("figures", []):
            for ref in figure.get("evidence", []):
                enrich_evidence(ref, paper)
    warnings = [issue("baseline_plan", "This is a verbatim-excerpt baseline; model planning should replace generic role titles with source-grounded assertions.")]
    warnings.extend(paper.get("warnings", []))
    return {
        "schema_version": "1.0",
        "case_id": task.get("case_id"),
        "status": "baseline",
        "paper": paper.get("source"),
        "constraints": task.get("constraints"),
        "slides": slides,
        "uncertainty": warnings,
        "planning": {"mode": "deterministic_baseline", "seed": 0, "scientific_content": "source excerpts only"},
    }


def normalized_quote(text: Any) -> str:
    return compact(text)


def source_corpus(paper: dict[str, Any]) -> str:
    return compact(" ".join(page.get("text", "") for page in paper.get("pages", [])))


def validate_evidence(ref: Any, paper: dict[str, Any], page_text: dict[int, str], errors: list[dict[str, Any]], page: int, location: str) -> None:
    if not isinstance(ref, dict):
        errors.append(issue("evidence_invalid", "Evidence must be an object.", page=page, location=location))
        return
    source_page = ref.get("page")
    if source_page in (None, ""):
        errors.append(issue("evidence_page_missing", "Evidence lacks a 1-based physical PDF page.", page=page, location=location))
    elif not isinstance(source_page, int) or isinstance(source_page, bool) or source_page not in page_text:
        errors.append(issue("evidence_page_invalid", "Evidence page is not a valid physical page in the source PDF.", page=page, location=location, source_page=source_page))
    quote = normalized_quote(ref.get("quote"))
    if not quote:
        errors.append(issue("evidence_quote_missing", "Evidence lacks a verbatim source quote.", page=page, location=location))
    elif isinstance(source_page, int) and source_page in page_text and quote not in page_text[source_page]:
        errors.append(issue("evidence_page_quote_mismatch", "Evidence quote is not a whitespace-normalized substring of its declared physical PDF page.", page=page, location=location, source_page=source_page, quote=quote))
    enrich_evidence(ref, paper)


def validate_plan(plan: dict[str, Any], task: dict[str, Any], paper: dict[str, Any]) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    warnings = list(plan.get("uncertainty") or [])
    defaults = task.get("defaults", {})
    limit = int(task.get("constraints", {}).get("slide_limit", 12))
    max_bullets = int(defaults.get("max_bullets", 5))
    max_bullet = int(defaults.get("max_bullet_chars", 180))
    max_title = int(defaults.get("max_title_chars", 110))
    slides = plan.get("slides")
    if not isinstance(slides, list) or not slides:
        errors.append(issue("plan_empty", "Plan must contain at least one slide."))
        slides = []
    count_policy = slide_count_policy(task.get("constraints", {}), slides)
    errors.extend(count_policy["errors"])
    page_text = {p.get("page"): compact(p.get("text")) for p in paper.get("pages", []) if isinstance(p.get("page"), int)}
    figure_map = {compact(f.get("id")).lower().replace("figure", "fig"): f for f in paper.get("figures", [])}
    seen_roles = set()
    for page, slide in enumerate(slides, 1):
        if not isinstance(slide, dict):
            errors.append(issue("slide_invalid", "Slide must be an object.", page=page))
            continue
        slide["slide"] = page
        slide["id"] = str(slide.get("id") or f"s{page:02d}")
        role = compact(slide.get("role") or "result")
        slide["role"] = role
        slide["page_class"] = "backup" if role == "backup" or slide.get("page_class") == "backup" else "core"
        seen_roles.add(role)
        assertion_type = compact(slide.get("assertion_type"))
        if assertion_type not in {"direct_result", "author_interpretation", "presenter_interpretation", "undetermined"}:
            errors.append(issue("assertion_type_missing", "Assertion type must distinguish direct results, author/presenter interpretation, and undetermined content.", page=page))
        elif assertion_type == "undetermined":
            warnings.append(issue("assertion_undetermined", "The page assertion is explicitly undetermined and requires disclosure.", page=page))
        slide["assertion_type"] = assertion_type
        assertion = compact(slide.get("assertion") or slide.get("title"))
        slide["assertion"] = assertion
        slide["title"] = assertion
        if not assertion:
            errors.append(issue("assertion_missing", "Every slide requires a conclusion-style assertion.", page=page))
        if len(assertion) > max_title:
            errors.append(issue("title_length", "Assertion exceeds the character budget.", page=page, characters=len(assertion), limit=max_title))
        bullets = slide.get("bullets") or []
        if len(bullets) > max_bullets:
            errors.append(issue("bullet_limit", "Slide exceeds the bullet budget; move detail to notes or merge pages.", page=page, count=len(bullets), limit=max_bullets))
        if not bullets and role not in {"overview", "title"}:
            warnings.append(issue("slide_sparse", "Slide has no bullets; confirm that its figure/title carries the narrative.", page=page))
        for index, bullet in enumerate(bullets, 1):
            if isinstance(bullet, str):
                bullet = {"text": bullet, "evidence": []}
                bullets[index - 1] = bullet
            if not isinstance(bullet, dict):
                errors.append(issue("bullet_invalid", "Bullet must be text plus evidence.", page=page, bullet=index))
                continue
            text = compact(bullet.get("text"))
            bullet["text"] = text
            if not text or len(text) > max_bullet:
                errors.append(issue("bullet_length", "Bullet is empty or exceeds the character budget.", page=page, bullet=index, characters=len(text), limit=max_bullet))
            statement_type = compact(bullet.get("statement_type"))
            if statement_type not in {"direct_result", "author_interpretation", "presenter_interpretation", "undetermined"}:
                errors.append(issue("statement_type_missing", "Every key bullet requires an explicit statement type.", page=page, bullet=index))
            bullet["statement_type"] = statement_type
            refs = bullet.get("evidence") or []
            if not refs:
                errors.append(issue("bullet_evidence_missing", "Every scientific bullet requires evidence.", page=page, bullet=index))
            for ref in refs:
                validate_evidence(ref, paper, page_text, errors, page, f"bullet {index}")
        slide_refs = slide.get("evidence") or []
        if not slide_refs:
            errors.append(issue("assertion_evidence_missing", "Every page-level assertion requires slide-level evidence.", page=page))
        for ref in slide_refs:
            validate_evidence(ref, paper, page_text, errors, page, "slide")
        figures = slide.get("figures") or []
        if len(figures) > 2:
            warnings.append(issue("figure_density", "More than two figures on one slide require visual review.", page=page, count=len(figures)))
        for index, figure in enumerate(figures, 1):
            if not isinstance(figure, dict):
                errors.append(issue("figure_invalid", "Figure reference must be an object.", page=page, figure=index))
                continue
            fid = compact(figure.get("id") or figure.get("ref"))
            key = fid.lower().replace("figure", "fig")
            source = figure_map.get(key)
            if source is None:
                errors.append(issue("figure_not_found", "Planned figure does not match a parsed paper caption.", page=page, figure=fid))
                continue
            figure["id"] = source.get("id")
            figure["source_page"] = source.get("caption_page")
            figure["source_path"] = paper.get("source", {}).get("path")
            figure["source_sha256"] = paper.get("source", {}).get("sha256")
            for ref in figure.get("evidence", []):
                validate_evidence(ref, paper, page_text, errors, page, f"figure {fid}")
            expected_caption = compact(source.get("caption"))
            supplied_caption = compact(figure.get("caption"))
            if not supplied_caption:
                figure["caption"] = expected_caption
            elif supplied_caption not in expected_caption:
                errors.append(issue("caption_mismatch", "Caption must be a verbatim excerpt of the parsed paper caption.", page=page, figure=fid))
            mode = compact(figure.get("mode") or "original").lower()
            figure["mode"] = mode
            if mode not in {"original", "redraw", "missing"}:
                errors.append(issue("figure_mode", "Figure mode must be original, redraw, or missing.", page=page, figure=fid))
            if mode == "redraw" and not figure.get("chart_spec") and not figure.get("chart_spec_path"):
                errors.append(issue("redraw_source_missing", "Redraw requires a traceable chart_spec with table/JSON data locators.", page=page, figure=fid))
            if mode == "missing":
                warnings.append(issue("figure_missing", "Figure is explicitly marked as missing; no substitute graphic is allowed.", page=page, figure=fid))
        notes = slide.get("notes") or []
        slide["notes"] = [compact(n) for n in notes if compact(n)] if isinstance(notes, list) else []
        if not slide["notes"]:
            errors.append(issue("notes_missing", "Every slide requires speaker-note talking points.", page=page))
        object_edit = slide.get("object_edit")
        if object_edit is not None:
            if not isinstance(object_edit, dict) or not compact(object_edit.get("shape")) or not compact(object_edit.get("text")):
                errors.append(issue("object_edit_invalid", "Object edit requires an existing shape name and replacement text.", page=page))
                continue
            if object_edit.get("statement_type") not in {"direct_result", "author_interpretation", "presenter_interpretation", "undetermined"}:
                errors.append(issue("statement_type_missing", "Object edit requires an explicit statement type.", page=page, shape=object_edit.get("shape")))
            refs = object_edit.get("evidence") or []
            if not refs:
                errors.append(issue("object_edit_evidence_missing", "Object replacement text requires evidence.", page=page, shape=object_edit.get("shape")))
            for ref in refs:
                validate_evidence(ref, paper, page_text, errors, page, "object_edit")
            slide["evidence"] = list(slide.get("evidence") or []) + refs
    if "method" not in seen_roles or not any(r.startswith("result") for r in seen_roles):
        warnings.append(issue("narrative_review", "Method/result roles are not both explicit; verify coverage for this paper type."))
    plan["case_id"] = task.get("case_id")
    plan["paper"] = paper.get("source")
    plan["constraints"] = task.get("constraints")
    plan["status"] = "invalid" if errors else "planned"
    plan["uncertainty"] = warnings
    plan["validation_errors"] = errors
    plan["slide_count_policy"] = count_policy
    plan["planning"] = {**(plan.get("planning") or {}), "hard_constraint_validation": "plan_deck.py", "slide_limit": limit}
    return plan


def enrich_figures(plan: dict[str, Any], report: dict[str, Any] | None) -> None:
    if not isinstance(report, dict):
        return
    records = report.get("figures") or []
    by_key = {}
    for record in records:
        for key in (record.get("ref"), record.get("id")):
            if key:
                by_key[compact(key).lower().replace("figure", "fig")] = record
    for slide in plan.get("slides", []):
        for figure in slide.get("figures", []):
            key = compact(figure.get("id")).lower().replace("figure", "fig")
            record = by_key.get(key)
            if not record:
                continue
            figure["extraction_status"] = record.get("status")
            figure["deck_safe"] = record.get("deck_safe", False)
            if record.get("deck_safe") and record.get("file"):
                figure["file"] = record.get("file")
                figure["asset_sha256"] = sha256_file(record["file"])
                figure["bbox"] = record.get("bbox")
            figure["extraction_uncertainty"] = record.get("uncertainty", [])


def make_evidence_map(plan: dict[str, Any], figure_report: dict[str, Any] | None) -> dict[str, Any]:
    slides = []
    for slide in plan.get("slides", []):
        slides.append({
            "slide": slide.get("slide"),
            "id": slide.get("id"),
            "role": slide.get("role"),
            "page_class": slide.get("page_class", "core"),
            "assertion": slide.get("assertion"),
            "assertion_type": slide.get("assertion_type"),
            "slide_evidence": slide.get("evidence", []),
            "bullets": [{"text": b.get("text"), "statement_type": b.get("statement_type"), "evidence": b.get("evidence", [])} for b in slide.get("bullets", []) if isinstance(b, dict)],
            "figures": slide.get("figures", []),
            "object_edit": slide.get("object_edit"),
            "notes": slide.get("notes", []),
        })
    return {
        "schema_version": "1.0",
        "case_id": plan.get("case_id"),
        "paper": plan.get("paper"),
        "slides": slides,
        "figure_extraction": figure_report or {"status": "not_run"},
        "policy": "Page/paragraph/figure/table locators and verbatim quotes are required; unverified content is not silently accepted.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-spec", default=str(WORK / "task_spec.json"))
    parser.add_argument("--paper", default=str(WORK / "paper.json"))
    parser.add_argument("--draft", help="Optional model-authored plan_draft.json; omitted for deterministic baseline.")
    parser.add_argument("--figure-report", help="Optional extraction report used to bind deck-safe files.")
    parser.add_argument("--out", default=str(WORK / "plan.json"))
    parser.add_argument("--evidence-out", default="/app/output/evidence_map.json")
    args = parser.parse_args()
    task, paper = read_json(args.task_spec), read_json(args.paper)
    if not isinstance(task, dict) or not isinstance(paper, dict):
        raise ValueError("task_spec.json and paper.json are required objects.")
    draft = read_json(args.draft) if args.draft else None
    plan = baseline_plan(task, paper) if draft is None else validate_plan(draft, task, paper)
    figure_report = read_json(args.figure_report) if args.figure_report else None
    enrich_figures(plan, figure_report)
    write_json(args.out, plan)
    evidence = make_evidence_map(plan, figure_report)
    write_json(args.evidence_out, evidence)
    errors = plan.get("validation_errors", [])
    print(json.dumps({"status": plan.get("status"), "slides": len(plan.get("slides", [])), "errors": len(errors), "out": str(Path(args.out).resolve()), "evidence_out": str(Path(args.evidence_out).resolve())}, ensure_ascii=False))
    return 1 if errors else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"plan_deck.py: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(2)
