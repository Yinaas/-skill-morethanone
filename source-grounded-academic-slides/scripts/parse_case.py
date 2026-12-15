#!/usr/bin/env python3
"""Normalize /input/case.json and task.md without inferring scientific content."""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

from common import INPUT, WORK, compact, deep_items, file_record, first_value, issue, write_json


def integer(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        match = re.search(r"\d+", value)
        if match:
            return int(match.group())
    return None


def task_constraints(text: str) -> dict:
    result = {}
    patterns = {
        "slide_limit": [
            r"(?i)(?:maximum|max(?:imum)?\s+of|up\s+to|no\s+more\s+than|at\s+most|limit(?:ed)?\s+to)\s+(\d{1,3})\s+(?:slides?|pages?)",
            r"(?i)(\d{1,3})\s+(?:slides?|pages?)\s+(?:maximum|max|limit|or\s+fewer)",
            r"(?:页数|幻灯片|页面|PPT|演示稿)[^\n。；]{0,20}?(?:不超过|至多|最多|上限为|限制为|以内)\s*(\d{1,3})\s*页",
            r"(?:不超过|至多|最多|上限为|限制为)\s*(\d{1,3})\s*页",
        ],
        "duration_minutes": [
            r"(?i)(?:duration|presentation|talk|report)[^\n.]{0,35}?(\d{1,3})\s*(?:minutes?|mins?)",
            r"(?i)(\d{1,3})\s*(?:minutes?|mins?)[^\n.]{0,25}(?:presentation|talk|report)",
            r"(?:汇报|报告|演讲|答辩|时长)[^\n。；]{0,25}?(\d{1,3})\s*分钟",
        ],
    }
    for field, candidates in patterns.items():
        for pattern in candidates:
            match = re.search(pattern, text)
            if match:
                result[field] = int(match.group(1))
                result[field + "_evidence"] = compact(match.group(0))
                break
    exact_patterns = [
        r"(?i)(?:exactly|fixed\s+at|a\s+fixed\s+total\s+of)\s+(\d{1,3})\s+(?:slides?|pages?)",
        r"(?:共|恰好|固定为|必须为|需要)\s*(\d{1,3})\s*页",
    ]
    for pattern in exact_patterns:
        match = re.search(pattern, text)
        if match:
            result["exact_slide_count"] = int(match.group(1))
            result["exact_slide_count_evidence"] = compact(match.group(0))
            break
    backup_patterns = [
        r"(?i)(?:backup|appendix)\s+(?:slides?|pages?)\s*[:=]?\s*(\d{1,2})",
        r"(?i)(\d{1,2})\s+(?:backup|appendix)\s+(?:slides?|pages?)",
        r"(?:备用页|附录页)[^\n。；]{0,12}?(\d{1,2})\s*页",
    ]
    for pattern in backup_patterns:
        match = re.search(pattern, text)
        if match:
            result["backup_slide_count"] = int(match.group(1))
            result["backup_slide_count_evidence"] = compact(match.group(0))
            break
    if re.search(r"(?i)(?:backup|appendix)[^\n.]{0,50}(?:do\s+not|donot|excluded|not\s+count)|(?:备用页|附录页)[^\n。；]{0,20}(?:不计入|另计|不算)", text):
        result["backup_slides_count_toward_limit"] = False
    elif re.search(r"(?i)(?:backup|appendix)[^\n.]{0,50}(?:included|count\s+toward)|(?:备用页|附录页)[^\n。；]{0,20}(?:计入|包含)", text):
        result["backup_slides_count_toward_limit"] = True
    language_patterns = [
        r"(?i)(?:output|presentation|slide)?\s*language\s*[:：]\s*([^\n.]{2,60})",
        r"(?:输出语言|汇报语言|页面语言)\s*[:：]?\s*([^\n。；]{2,40})",
    ]
    for pattern in language_patterns:
        match = re.search(pattern, text)
        if match:
            result["language"] = compact(match.group(1))
            result["language_evidence"] = compact(match.group(0))
            break
    audience_patterns = [
        r"(?i)(?:audience|target\s+audience)\s*[:：]\s*([^\n.]{2,160})",
        r"(?:受众|汇报对象|目标听众)\s*[:：]?\s*([^\n。；]{2,100})",
    ]
    for pattern in audience_patterns:
        match = re.search(pattern, text)
        if match:
            result["audience"] = compact(match.group(1))
            result["audience_evidence"] = compact(match.group(0))
            break
    return result


def explicit_paths(case: dict, names: set[str]) -> list[str]:
    """Collect declared material paths while excluding the output schema itself."""
    values = []
    for path, value in deep_items(case):
        if path.startswith("output_contract"):
            continue
        key = re.sub(r".*\.", "", path)
        key = re.sub(r"\[\d+\]$", "", key).lower()
        if key not in names:
            continue
        if isinstance(value, str):
            values.append(value)
        elif isinstance(value, list):
            values.extend(v for v in value if isinstance(v, str))
    return list(dict.fromkeys(values))


def resolve_candidate(value: str, input_dir: Path) -> Path | None:
    p = Path(value)
    candidates = [p] if p.is_absolute() else [input_dir / p, Path("/app") / p]
    for candidate in candidates:
        if candidate.exists() and candidate.is_file():
            return candidate.resolve()
    return None


def probe_environment() -> dict:
    modules = ["fitz", "pptx", "matplotlib", "PIL", "yaml"]
    commands = ["libreoffice", "soffice", "pdftotext", "pdftoppm", "fc-match", "fc-list"]
    resource_file = Path("/app/environment/resources.yaml")
    if not resource_file.exists():
        resource_file = Path("environment/resources.yaml")
    return {
        "resources_file": str(resource_file) if resource_file.exists() else None,
        "python_modules": {name: importlib.util.find_spec(name) is not None for name in modules},
        "commands": {name: shutil.which(name) for name in commands},
        "note": "Observed local availability only; not a claim about unavailable tools.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default=str(INPUT))
    parser.add_argument("--out", default=str(WORK / "task_spec.json"))
    args = parser.parse_args()
    input_dir = Path(args.input).resolve()
    case_path = input_dir / "case.json"
    task_path = input_dir / "task.md"
    uncertainties = []
    if not case_path.exists():
        uncertainties.append(issue("input_missing", "case.json is missing; using conservative defaults."))
        case = {}
    else:
        try:
            case = json.loads(case_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            uncertainties.append(issue("input_invalid", f"case.json could not be parsed: {exc}"))
            case = {}
    task_text = task_path.read_text(encoding="utf-8") if task_path.exists() else ""
    if not task_path.exists():
        uncertainties.append(issue("input_missing", "task.md is missing; constraints require manual confirmation."))

    parsed = task_constraints(task_text)
    # Exact counts and maxima are separate contract predicates. Never reinterpret
    # slide_count as a maximum or silently change backup-page accounting.
    slide_raw = first_value(case, {"slide_limit", "max_slides", "page_limit", "max_pages"})
    exact_raw = first_value(case, {"exact_slide_count", "slide_count", "required_slides", "required_slide_count"})
    duration_raw = first_value(case, {"duration_minutes", "presentation_minutes", "talk_minutes", "duration"})
    slide_limit = integer(slide_raw) or parsed.get("slide_limit")
    exact_count = integer(exact_raw) or parsed.get("exact_slide_count")
    if slide_limit is None and exact_count is not None:
        slide_limit = exact_count
    duration = integer(duration_raw) or parsed.get("duration_minutes")
    if slide_limit is None:
        slide_limit = 12
        uncertainties.append(issue("constraint_default", "No slide limit was found; conservative default is 12.", field="slide_limit"))
    if slide_limit < 1:
        uncertainties.append(issue("constraint_invalid", "Slide limit is not positive; using 1.", observed=slide_limit))
        slide_limit = 1
    if exact_count is not None and exact_count < 1:
        uncertainties.append(issue("constraint_invalid", "Exact slide count is not positive.", observed=exact_count))
    if exact_count and slide_limit and exact_count > slide_limit:
        uncertainties.append(issue("constraint_conflict", "Exact slide count exceeds the independently supplied maximum.", exact=exact_count, maximum=slide_limit))
    backup_count = integer(first_value(case, {"backup_slide_count", "backup_slides", "appendix_slide_count"}))
    if backup_count is None:
        backup_count = parsed.get("backup_slide_count")
    backup_policy = first_value(case, {"backup_slides_count_toward_limit", "backup_in_slide_limit", "appendix_counts_toward_limit"})
    if backup_policy is None:
        backup_policy = parsed.get("backup_slides_count_toward_limit")
    if isinstance(backup_policy, str):
        backup_policy = backup_policy.strip().lower() in {"true", "yes", "included", "count", "计入"} if backup_policy.strip().lower() in {"true", "yes", "included", "count", "计入", "false", "no", "excluded", "not_count", "不计入"} else None
    if backup_policy is not None and not isinstance(backup_policy, bool):
        backup_policy = None
    if backup_count and backup_policy is None:
        uncertainties.append(issue("backup_policy_unknown", "Backup pages are requested but their contribution to the slide limit is unspecified; total pages are conservatively capped and the result remains partial.", backup_count=backup_count))
    if duration is None:
        duration = 15
        uncertainties.append(issue("constraint_default", "No duration was found; conservative default is 15 minutes.", field="duration_minutes"))
    audience = first_value(case, {"audience", "target_audience"}) or parsed.get("audience") or "research peers"
    if audience == "research peers" and not parsed.get("audience"):
        uncertainties.append(issue("constraint_default", "No audience was found; using research peers without adding domain claims.", field="audience"))
    language = first_value(case, {"output_language", "presentation_language", "slide_language", "language"}) or parsed.get("language")

    all_files = sorted(p for p in input_dir.rglob("*") if p.is_file())
    declared_sources = explicit_paths(case, {"source_files", "material_files", "paper", "paper_path", "primary_pdf", "pdf_path"})
    material_paths = []
    missing_sources = []
    if declared_sources:
        # Explicit scope fails closed: missing declarations never trigger a
        # fallback harvest of unrelated files from the input directory.
        for value in declared_sources:
            resolved = resolve_candidate(value, input_dir)
            if resolved is None:
                missing_sources.append(value)
            elif resolved not in material_paths:
                material_paths.append(resolved)
        if missing_sources:
            uncertainties.append(issue("source_missing", "One or more explicitly declared source files could not be resolved; unrelated inputs were not substituted.", paths=missing_sources))
    else:
        material_paths = [p for p in all_files if p.suffix.lower() in {".pdf", ".txt", ".md", ".docx", ".html"}]
    pdfs = [p for p in material_paths if p.suffix.lower() == ".pdf"]
    decks = [p for p in all_files if p.suffix.lower() == ".pptx"]
    template = None
    starting = None
    for key in ("template", "template_path", "template_file", "pptx_template"):
        if isinstance(case.get(key), str):
            template = resolve_candidate(case[key], input_dir)
            if template:
                break
    for key in ("starting_deck", "start_deck", "starting_deck_path", "deck_path"):
        if isinstance(case.get(key), str):
            starting = resolve_candidate(case[key], input_dir)
            if starting:
                break
    unused = [p for p in decks if p not in {template, starting}]
    if template is None and unused:
        exact = [p for p in unused if re.search(r"(?i)template|模板|master|母版", p.name)]
        if exact:
            template = exact[0]
            unused.remove(template)
    if starting is None and unused:
        exact = [p for p in unused if re.search(r"(?i)start|begin|initial|起始|原始", p.name)]
        if exact:
            starting = exact[0]
            unused.remove(starting)
    if template is None and unused:
        template = unused.pop(0)
    if starting is None and unused:
        starting = unused.pop(0)
    if unused:
        uncertainties.append(issue("input_ambiguous", "Additional PPTX files were not assigned a role.", files=[str(p) for p in unused]))
    if not template and not starting:
        uncertainties.append(issue("template_missing", "No template or starting deck was found; a default deck may be produced and marked partial."))
    if not pdfs:
        uncertainties.append(issue("paper_missing", "No readable PDF remains in the declared evidence scope." if declared_sources else "No PDF was found under the input directory."))

    case_id = str(case.get("case_id") or case.get("id") or "unknown-case")
    if case_id == "unknown-case":
        uncertainties.append(issue("input_missing", "case_id is absent; unknown-case is used as an identifier only."))
    records = []
    for path, role in [(case_path, "case"), (task_path, "task"), (template, "template"), (starting, "starting_deck")]:
        if path and path.exists():
            records.append(file_record(path, role))
    records.extend(file_record(p, "paper") for p in pdfs)
    records.extend(file_record(p, "declared_material") for p in material_paths if p.suffix.lower() != ".pdf")
    unreferenced = [p for p in all_files if declared_sources and p not in material_paths and p not in {case_path, task_path, template, starting}]
    spec = {
        "schema_version": "1.0",
        "case_id": case_id,
        "input_dir": str(input_dir),
        "task_markdown": task_text,
        "constraints": {
            "slide_limit": slide_limit,
            "exact_slide_count": exact_count,
            "backup_slide_count": backup_count,
            "backup_slides_count_toward_limit": backup_policy,
            "duration_minutes": duration,
            "audience": str(audience),
            "language": str(language) if language else None,
            "evidence_scope": first_value(case, {"evidence_scope", "source_scope"}) or ("explicit declared sources only" if declared_sources else "provided inputs only"),
            "task_constraint_evidence": parsed,
        },
        "papers": [str(p.resolve()) for p in pdfs],
        "declared_materials": [str(p) for p in material_paths],
        "unreferenced_inputs": [str(p) for p in unreferenced],
        "template": str(template) if template else None,
        "starting_deck": str(starting) if starting else None,
        "output_contract": case.get("output_contract", {}),
        "case": case,
        "sources": records,
        "environment": probe_environment(),
        "uncertainty": uncertainties,
        "defaults": {"max_bullets": 5, "max_bullet_chars": 180, "max_title_chars": 110, "repair_rounds": 3},
    }
    write_json(args.out, spec)
    print(json.dumps({"status": "ok", "out": str(Path(args.out).resolve()), "case_id": case_id, "papers": len(pdfs), "slide_limit": slide_limit, "uncertainty_count": len(uncertainties)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"parse_case.py: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(2)
