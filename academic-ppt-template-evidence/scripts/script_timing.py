#!/usr/bin/env python3
"""Audit six-part notes, evidence-bound Q&A and language-specific speaking-time budgets."""
from __future__ import annotations

import argparse
from pathlib import Path
import re

from common import read_json, setup_logging, sha256, update_manifest, write_json

FIELDS = ["opening", "core_point", "figure_explanation", "key_data", "limitations", "transition"]
QA_TOPICS = {
    "design": ["design", "random", "control", "blinding", "设计", "随机", "对照", "盲法"],
    "confounding": ["confound", "adjust", "bias", "混杂", "调整", "偏倚"],
    "sample_size": ["sample size", "power", "participants", "样本量", "检验效能", "样本"],
    "statistics": ["p-value", "confidence interval", "statistic", "model assumption", "统计", "置信区间", "P 值", "p 值"],
    "reproducibility": ["reproduc", "code", "data availab", "repeat", "复现", "重复", "代码", "数据可用"],
    "external_validity": ["external", "generaliz", "transport", "applicab", "外部效度", "外推", "泛化", "适用"],
    "practical_significance": ["clinical", "practical", "effect size", "meaningful", "临床", "实践意义", "效应量", "实际意义"],
    "limitations": ["limitation", "negative", "null", "future", "局限", "阴性", "不显著", "未来"],
}


def units(text: str) -> tuple[int, int]:
    cjk = len(re.findall(r"[\u3400-\u4dbf\u4e00-\u9fff]", text or ""))
    without_cjk = re.sub(r"[\u3400-\u4dbf\u4e00-\u9fff]", " ", text or "")
    english = len(re.findall(r"\b[A-Za-z0-9]+(?:[.'%+\-][A-Za-z0-9]+)*\b", without_cjk))
    return cjk, english


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", default="/app/work"); parser.add_argument("--output", default="/app/output")
    parser.add_argument("--cjk-rate", type=float, default=240); parser.add_argument("--english-rate", type=float, default=130)
    args = parser.parse_args()
    if not 220 <= args.cjk_rate <= 260 or not 110 <= args.english_rate <= 150:
        raise ValueError("General rates must remain within Chinese 220–260 chars/min and English 110–150 words/min.")
    work, output = Path(args.work), Path(args.output)
    plan = read_json(work / "page_plan.json"); constraints = read_json(work / "manifest.json")["constraints"]
    errors, warnings, rows = [], [], []
    topics = set()
    for slide in plan["slides"]:
        notes = slide["notes"]
        for field in FIELDS:
            if not notes.get(field, "").strip(): errors.append({"code": "MISSING_NOTE_SECTION", "slide_id": slide["slide_id"], "detail": field})
        normalized = {field: re.sub(r"\W+", "", notes.get(field, "")).casefold() for field in FIELDS}
        for index, field in enumerate(FIELDS):
            if normalized[field] and any(normalized[field] == normalized[other] for other in FIELDS[index + 1:]):
                errors.append({"code": "REPEATED_NOTE_SECTION", "slide_id": slide["slide_id"], "detail": field})
        if slide.get("figure_ids") and "no figure" in notes["figure_explanation"].lower():
            errors.append({"code": "MISSING_FIGURE_EXPLANATION", "slide_id": slide["slide_id"]})
        for qa in notes.get("qa", []):
            question = qa["question"].lower()
            for topic, keywords in QA_TOPICS.items():
                if any(keyword in question for keyword in keywords): topics.add(topic)
            if qa["answer_status"] in {"reported", "inferred"} and not qa.get("evidence_ids"):
                errors.append({"code": "QA_WITHOUT_EVIDENCE", "slide_id": slide["slide_id"], "detail": qa["question"]})
            if qa["answer_status"] == "unsupported" and not any(word in qa["answer"].lower() for word in ["insufficient", "unknown", "cannot determine", "不足", "未知", "无法判断"]):
                errors.append({"code": "FABRICATED_QA_RISK", "slide_id": slide["slide_id"], "detail": "Unsupported answer must explicitly state insufficient evidence."})
        spoken = "\n".join(notes[field] for field in FIELDS)
        cjk, english = units(spoken)
        key = slide["page_type"] in {"main_results", "secondary_results", "subgroup_analysis", "sensitivity_analysis", "mechanism"}
        cjk_rate, english_rate = (150, 100) if key else (args.cjk_rate, args.english_rate)
        estimated = 60 * (cjk / cjk_rate + english / english_rate)
        allocated = slide["time_seconds"]
        if allocated + 0.5 < estimated:
            errors.append({"code": "INSUFFICIENT_TIME", "slide_id": slide["slide_id"], "allocated_seconds": allocated, "estimated_seconds": round(estimated, 1)})
        elif allocated > max(30, estimated * 1.8):
            warnings.append({"code": "EXCESSIVE_TIME", "slide_id": slide["slide_id"], "allocated_seconds": allocated, "estimated_seconds": round(estimated, 1)})
        rows.append({"slide_id": slide["slide_id"], "page_type": slide["page_type"], "allocated_seconds": allocated,
                     "estimated_seconds": round(estimated, 1), "cjk_characters": cjk, "english_words": english,
                     "cjk_rate_per_minute": cjk_rate, "english_words_per_minute": english_rate,
                     "difference_seconds": round(allocated - estimated, 1), "key_slide": key})
    target = round(constraints["duration_minutes"] * 60); allocated_total = sum(row["allocated_seconds"] for row in rows)
    if allocated_total != target:
        errors.append({"code": "TOTAL_TIME", "detail": f"Allocated {allocated_total}s; requested {target}s."})
    missing_topics = sorted(set(QA_TOPICS) - topics)
    if missing_topics:
        errors.append({"code": "QA_COVERAGE", "detail": missing_topics})
    report = {"case_id": plan["case_id"], "page_plan_sha256": sha256(work / "page_plan.json"), "status": "failed" if errors else "passed_with_warnings" if warnings else "passed",
              "target_seconds": target, "allocated_seconds": allocated_total, "estimated_seconds": round(sum(row["estimated_seconds"] for row in rows), 1),
              "slides": rows, "qa_topics_covered": sorted(topics), "qa_topics_missing": missing_topics,
              "errors": errors, "warnings": warnings, "method": "Q&A is not counted as presentation speech. Mixed-language seconds are CJK/rate + English/rate; key-result rates are 150 chars/min and 100 words/min."}
    write_json(output / "slide_time_budget.json", report)
    update_manifest(work / "manifest.json", "script_timing", {"timing_status": report["status"], "speaker_rates": {"cjk": args.cjk_rate, "english": args.english_rate}})
    setup_logging(work, "timing").info("timing %s allocated=%ds estimated=%.1fs", report["status"], allocated_total, report["estimated_seconds"])
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
