#!/usr/bin/env python3
"""S0/S6: checkpoint and assemble result.json against the case's original contract."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys

CATEGORIES = ("steps", "setup", "parameters", "datasets", "baselines", "reproducibility")
META_FIELDS = ("status", "status_detail", "artifacts", "fact_source_map", "uncertainties",
               "change_records", "human_confirmation_needed", "errors")


def read_json(path: Path, default: object = None) -> object:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def contract_fields(case: dict) -> tuple[list[str], dict]:
    """Accept common list/schema/dict contract notations without renaming keys."""
    contract = case.get("output_contract", {})
    specs = {}
    if isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                specs[item] = {}
            elif isinstance(item, dict):
                name = item.get("name", item.get("key", item.get("field")))
                if isinstance(name, str):
                    specs[name] = item
    elif isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict):
            specs.update(contract["properties"])
            required = contract.get("required", [])
            for name in required if isinstance(required, list) else []:
                specs.setdefault(name, {})
        elif "fields" in contract:
            fields = contract["fields"]
            if isinstance(fields, dict):
                specs.update(fields)
            elif isinstance(fields, list):
                for item in fields:
                    if isinstance(item, str):
                        specs[item] = {}
                    elif isinstance(item, dict):
                        name = item.get("name", item.get("key", item.get("field")))
                        if isinstance(name, str):
                            specs[name] = item
        elif "required" in contract and isinstance(contract["required"], list):
            for name in contract["required"]:
                if isinstance(name, str):
                    specs[name] = {}
        else:
            specs.update(contract)
    elif isinstance(contract, str) and contract.strip():
        specs[contract.strip()] = {}
    return list(specs), specs


def default_for(spec: dict) -> object:
    """Empty schema containers are structural defaults, never invented scientific values."""
    kind = spec.get("type") if isinstance(spec, dict) else None
    if kind == "array":
        return []
    if kind == "object":
        return {}
    return None


def flatten_facts(elements: dict, gaps: dict, alignment: dict) -> list[dict]:
    facts = []
    for category in CATEGORIES:
        for record in elements.get(category, []):
            facts.append({
                "fact_id": record.get("fact_id"), "category": category,
                "name": record.get("name"), "value": record.get("value"), "unit": record.get("unit"),
                "applies_to": record.get("applies_to"), "source_file": record.get("source", {}).get("file"),
                "source_locator": record.get("source", {}).get("locator"),
                "confidence": record.get("confidence", "inferred"), "status": record.get("status", "inferred"),
                "evidence": record.get("evidence"),
            })
    by_id = {fact["fact_id"]: fact for fact in facts}
    for assertion in alignment.get("assertions", []):
        if assertion.get("status") not in {"conflict", "unsourced"}:
            continue
        matched = [by_id[fact_id] for fact_id in assertion.get("matched_fact_ids", []) if fact_id in by_id]
        category = matched[0]["category"] if matched else "parameters"
        facts.append({
            "fact_id": f"DRAFT-{assertion.get('assertion_id')}", "category": category,
            "name": "draft_assertion", "value": assertion.get("token"), "unit": None,
            "applies_to": None, "source_file": assertion.get("draft_file"),
            "source_locator": assertion.get("locator"), "confidence": "inferred",
            "status": "conflict" if assertion.get("status") == "conflict" else "missing",
            "evidence": assertion.get("text"),
        })
    existing_missing = set()
    for gap in gaps.get("gaps", []):
        if gap.get("kind") not in {"missing_element", "missing_detail"} or gap.get("category") not in CATEGORIES:
            continue
        identity = (gap.get("category"), gap.get("description"))
        if identity in existing_missing:
            continue
        existing_missing.add(identity)
        facts.append({
            "fact_id": f"MISSING-{gap.get('gap_id')}", "category": gap.get("category"),
            "name": gap.get("kind"), "value": None, "unit": None, "applies_to": None,
            "source_file": gap.get("source_file"), "source_locator": None,
            "confidence": "inferred", "status": "missing", "evidence": gap.get("description"),
        })
    return facts


def artifact_kind(path: Path) -> str:
    if path.suffix == ".jsonl":
        return "fact_source_map"
    if path.suffix in {".md", ".docx", ".tex", ".html"}:
        return "editable_text" if "preview" not in path.stem else "html_preview"
    if path.suffix in {".pdf", ".png"}:
        return "rendered_preview"
    if path.suffix in {".pptx", ".odp"}:
        return "editable_slides"
    return "artifact"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", default="/input/case.json")
    parser.add_argument("--work-dir", default="/app/work")
    parser.add_argument("--output-dir", default="/app/output")
    parser.add_argument("--manuscript", help="Actual editable main artifact; optional for an early failed checkpoint")
    parser.add_argument("--contract-values", help="JSON object whose keys exactly match output_contract")
    parser.add_argument("--run-summary", help="Optional JSON with uncertainties/errors/status_detail")
    parser.add_argument("--changes", help="Optional JSON array or {change_records:[...]} from the writing stage")
    parser.add_argument("--status", choices=("success", "partial", "failed"), default="partial")
    parser.add_argument("--status-detail", default="")
    args = parser.parse_args()
    case_path = Path(args.case).resolve()
    work = Path(args.work_dir).resolve()
    output = Path(args.output_dir).resolve()
    try:
        case = read_json(case_path)
        if not isinstance(case, dict):
            raise ValueError("case.json must contain an object")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"assemble_output: cannot read case.json: {exc}", file=sys.stderr)
        return 2
    output.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    elements = read_json(work / "elements.json", {category: [] for category in CATEGORIES})
    gaps = read_json(work / "gaps.json", {"gaps": []})
    alignment = read_json(work / "alignment_report.json", {"assertions": []})
    inventory = read_json(work / "inventory.json", {"issues": []})
    preview = read_json(work / "preview_report.json", {})
    try:
        values_path = Path(args.contract_values).resolve() if args.contract_values else work / "contract_values.json"
        contract_values = read_json(values_path, {}) or {}
        if not isinstance(contract_values, dict):
            raise ValueError("contract values must be a JSON object")
        summary_path = Path(args.run_summary).resolve() if args.run_summary else work / "run_summary.json"
        run_summary = read_json(summary_path, {}) or {}
        changes_path = Path(args.changes).resolve() if args.changes else work / "change_records.json"
        changes_data = read_json(changes_path, []) or []
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"assemble_output: invalid auxiliary JSON: {exc}", file=sys.stderr)
        return 2
    changes = changes_data.get("change_records", []) if isinstance(changes_data, dict) else changes_data
    if not isinstance(changes, list):
        print("assemble_output: change records must be a list", file=sys.stderr)
        return 2

    fields, specs = contract_fields(case)
    case_id = case.get("case_id", case.get("id"))
    missing_contract = []
    result = {}
    for name in fields:
        if name in contract_values:
            result[name] = contract_values[name]
        elif name == "case_id":
            result[name] = case_id
        else:
            result[name] = default_for(specs.get(name, {}))
            missing_contract.append(name)
    result["case_id"] = case_id

    facts = flatten_facts(elements, gaps, alignment)
    map_path = output / "fact_source_map.jsonl"
    map_path.write_text("".join(json.dumps(fact, ensure_ascii=False, sort_keys=True) + "\n" for fact in facts), encoding="utf-8")

    questions_source = work / "questions_for_author.md"
    questions_target = output / "gaps_and_questions.md"
    if questions_source.is_file():
        shutil.copyfile(questions_source, questions_target)
    else:
        questions_target.write_text("# 作者追问清单\n\nS4 尚未完成；当前结果仅为检查点，缺口检查未执行。\n", encoding="utf-8")

    change_lines = ["# 修改记录", "", f"case_id: {case_id}", ""]
    if changes:
        for index, change in enumerate(changes, start=1):
            if isinstance(change, dict):
                change_lines.extend([
                    f"## C{index:04d}", "",
                    f"- 位置：{change.get('location', '未指定')}",
                    f"- 原文：{change.get('before', '新增')}",
                    f"- 修改后：{change.get('after', '')}",
                    f"- 理由：{change.get('reason', '')}",
                    f"- 来源：{change.get('source', '见 fact_source_map')}", "",
                ])
            else:
                change_lines.append(f"- {change}")
    else:
        change_lines.extend([
            "未提供独立修改记录。S3 不会自动改动材料或草稿；所有冲突和无来源断言均保留在缺口清单中。",
            "若成稿由 Agent 修改，应在最终检查点前补充 change_records.json。", "",
        ])
    (output / "change_records.md").write_text("\n".join(change_lines), encoding="utf-8")

    gap_list = gaps.get("gaps", [])
    uncertainties = list(run_summary.get("uncertainties", [])) if isinstance(run_summary, dict) else []
    uncertainties.extend(gap.get("description") for gap in gap_list)
    uncertainties.extend(missing_contract and [f"output_contract 字段尚无取值：{', '.join(missing_contract)}"] or [])
    errors = list(run_summary.get("errors", [])) if isinstance(run_summary, dict) else []
    errors.extend(inventory.get("issues", []))
    if preview.get("errors"):
        errors.extend({"kind": "preview", "error": error} for error in preview["errors"])

    manuscript = Path(args.manuscript).resolve() if args.manuscript else None
    status = args.status
    degradation = []
    if missing_contract:
        degradation.append("contract fields are unpopulated")
    if status == "success" and (not manuscript or not manuscript.is_file()):
        degradation.append("main manuscript is unavailable")
    if status == "success" and gap_list:
        degradation.append("open material/draft gaps require confirmation")
    if degradation and status == "success":
        status = "partial"
    status_detail = args.status_detail or (run_summary.get("status_detail", "") if isinstance(run_summary, dict) else "")
    if degradation:
        status_detail = (status_detail + "; " if status_detail else "") + "; ".join(degradation)
    if not status_detail:
        status_detail = {"success": "全部契约字段已填充，自动检查未发现开放缺口。",
                         "partial": "已保存可用部分结果；开放缺口与限制见 uncertainties 和 gaps_and_questions.md。",
                         "failed": "主任务未完成；已保留可核验的错误和中间产物。"}[status]

    if "status" in fields:
        result["status"] = status
    if "status_detail" in fields:
        result["status_detail"] = status_detail
    if "artifacts" not in fields:
        result["artifacts"] = []
    if "fact_source_map" not in fields:
        result["fact_source_map"] = facts
    if "uncertainties" not in fields:
        result["uncertainties"] = uncertainties
    if "change_records" not in fields:
        result["change_records"] = changes
    if "human_confirmation_needed" not in fields:
        result["human_confirmation_needed"] = [
            {"gap_id": gap.get("gap_id"), "question": gap.get("question"), "impact": gap.get("impact")}
            for gap in gap_list
        ]
    if "errors" not in fields:
        result["errors"] = errors
    if "status" not in fields:
        result["status"] = status
    if "status_detail" not in fields:
        result["status_detail"] = status_detail
    result["input_identifier"] = {"case_id": case_id, "case_path": str(case_path)}
    result["output_contract_fields"] = fields

    # Re-scan after all standard artifacts are written. Only real files are listed.
    artifacts = []
    for path in sorted(output.iterdir(), key=lambda item: item.name):
        if not path.is_file() or path.name == "result.json":
            continue
        artifacts.append({"path": str(path), "kind": artifact_kind(path),
                          "description": f"Actual runtime artifact: {path.name}"})
    if "artifacts" in fields and "artifacts" not in contract_values:
        result["artifacts"] = artifacts
    elif "artifacts" not in fields:
        result["artifacts"] = artifacts
    result_path = output / "result.json"
    write_json(result_path, result)
    print(json.dumps({
        "result": str(result_path), "case_id": case_id, "status": status,
        "contract_fields": len(fields), "missing_contract_fields": missing_contract,
        "facts": len(facts), "gaps": len(gap_list), "artifacts": len(artifacts),
    }, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
