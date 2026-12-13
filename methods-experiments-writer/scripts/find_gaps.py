#!/usr/bin/env python3
"""S4: derive reproducibility gaps, conflicts, and concrete author questions."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

CATEGORIES = ("steps", "setup", "parameters", "datasets", "baselines", "reproducibility")
CATEGORY_ZH = {
    "steps": "方法步骤", "setup": "实验设置", "parameters": "参数与来源",
    "datasets": "数据集与划分", "baselines": "对照实验", "reproducibility": "可复现性与限制条件",
    "materials": "材料可读性", "draft": "草稿对齐",
}
REQUIREMENTS = {
    "setup": {
        "hardware": ("hardware", "device", "gpu", "cpu", "memory", "硬件", "设备", "显卡", "内存"),
        "software_environment": ("software", "environment", "python", "framework", "library", "platform", "os", "软件", "环境", "框架"),
    },
    "datasets": {
        "name": ("dataset", "corpus", "数据集", "语料"),
        "version": ("version", "release", "revision", "版本", "发布"),
        "size": ("size", "samples", "sample_count", "instances", "records", "规模", "样本数", "条数"),
        "preprocessing": ("preprocess", "clean", "normalize", "tokeniz", "预处理", "清洗", "归一化"),
        "split": ("split", "train_set", "val_set", "validation_set", "test_set", "划分", "训练集", "验证集", "测试集"),
        "randomization": ("random", "seed", "shuffle", "随机", "打乱"),
        "subset_purpose": ("purpose", "train", "validation", "test", "用途", "训练", "验证", "测试"),
    },
    "baselines": {
        "identity": ("baseline", "control", "comparison", "基线", "对照"),
        "version": ("version", "release", "commit", "版本", "提交"),
        "budget_equivalence": ("same_budget", "equal_budget", "budget", "compute", "同预算", "等预算", "算力"),
        "metrics": ("metric", "accuracy", "score", "error", "指标", "准确率", "误差"),
        "statistics": ("mean", "std", "variance", "confidence_interval", "significance", "平均", "标准差", "置信区间", "显著性"),
        "repetitions": ("repeat", "repetition", "runs", "trials", "重复", "次数"),
    },
    "reproducibility": {
        "code_version": ("code_version", "commit", "revision", "repository", "代码版本", "提交"),
        "environment": ("environment", "python", "framework", "docker", "requirements", "环境", "依赖"),
        "command": ("command", "python ", "bash ", "torchrun", "命令"),
        "data_access": ("data_url", "download", "repository", "license", "access", "数据获取", "下载", "许可"),
        "seed": ("seed", "random_seed", "随机种子"),
        "limitations": ("limitation", "constraint", "fails", "not_applicable", "限制", "失效", "不适用"),
    },
}
QUESTION_LABELS = {
    "hardware": "实际使用的硬件/设备与资源规格是什么？",
    "software_environment": "请提供可复现的软件环境、框架和关键依赖版本。",
    "name": "请确认数据集的正式名称及材料内对应位置。",
    "version": "请确认使用的数据集/基线/代码版本或修订标识。",
    "size": "请提供各数据子集的样本规模及统计口径。",
    "preprocessing": "请提供预处理操作、顺序及关键参数。",
    "split": "请提供训练/验证/测试划分比例或各子集名单。",
    "randomization": "数据划分是否随机？若是，请提供随机方式和种子。",
    "subset_purpose": "请确认每个数据子集分别用于训练、验证还是测试。",
    "identity": "请列出对照/基线对象及其准确实现来源。",
    "budget_equivalence": "对照是否使用相同训练与计算预算？请给出核对依据。",
    "metrics": "请确认评价指标、计算方式与汇总层级。",
    "statistics": "请提供多次运行的统计汇总与离散度/显著性计算方式。",
    "repetitions": "请确认独立重复次数及每次运行是否更换随机种子。",
    "code_version": "请提供代码仓库、提交哈希或归档版本。",
    "environment": "请提供依赖锁定文件或可复现环境标识。",
    "command": "请提供从预处理到训练、评测的完整执行命令。",
    "data_access": "请提供数据获取方式、版本校验和访问限制。",
    "seed": "请提供全局及各阶段随机种子。",
    "limitations": "请确认方法在哪些数据、规模或运行条件下会失效或不适用。",
}


def read_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--elements", default="/app/work/elements.json")
    parser.add_argument("--alignment", default="/app/work/alignment_report.json")
    parser.add_argument("--inventory", default="/app/work/inventory.json")
    parser.add_argument("--work-dir", default="/app/work")
    args = parser.parse_args()
    work = Path(args.work_dir).resolve()
    try:
        elements = read_json(Path(args.elements).resolve())
        inventory = read_json(Path(args.inventory).resolve())
    except (OSError, json.JSONDecodeError) as exc:
        print(f"find_gaps: cannot read elements/inventory: {exc}", file=sys.stderr)
        return 2
    alignment_path = Path(args.alignment).resolve()
    try:
        alignment = read_json(alignment_path) if alignment_path.is_file() else {"assertions": []}
    except (OSError, json.JSONDecodeError) as exc:
        print(f"find_gaps: cannot read alignment report: {exc}", file=sys.stderr)
        return 2

    gaps = []

    def add(kind: str, category: str, description: str, impact: str, question: str,
            evidence: list | None = None, source_file: str | None = None) -> None:
        gaps.append({
            "gap_id": f"G{len(gaps) + 1:04d}", "kind": kind, "category": category,
            "description": description, "impact": impact, "question": question,
            "evidence": evidence or [], "source_file": source_file, "status": "open",
        })

    for issue in inventory.get("issues", []):
        if issue.get("kind") in {"parse_failure", "symlink"}:
            add("parse_failure", "materials", f"材料未能解析：{issue.get('path')}；{issue.get('error')}",
                "该文件中的步骤、参数或版本无法核验，成稿不得推断其内容。",
                f"请提供可解析文本或重新导出文件 {issue.get('path')}，并确认其中与实验相关的字段。",
                source_file=issue.get("path"))
        elif issue.get("kind") == "missing_material":
            add("missing_material", "materials", f"case.json 声明的必需材料缺失：{issue.get('path')}",
                "该配置/材料中的实际步骤和参数无法读取，相关正文只能保留为待确认。",
                f"请恢复或提供 {issue.get('path')}；若不再适用，请更新材料清单并说明替代来源。",
                source_file=issue.get("path"))
        elif issue.get("kind") == "invalid_material_path":
            add("invalid_material_path", "materials", f"材料路径越出输入目录：{issue.get('path')}",
                "无法安全读取声明材料。", "请提供输入目录内的相对路径并恢复该文件。", source_file=issue.get("path"))
        elif issue.get("kind") == "missing_task":
            add("missing_task", "materials", issue.get("error", "task.md missing"),
                "体裁、受众和格式要求无法完整核验。", "请补充 task.md 或书面确认体裁、受众与格式要求。")

    for category in CATEGORIES:
        records = elements.get(category, [])
        if not records:
            add("missing_element", category, f"{CATEGORY_ZH[category]}：材料未提供可抽取条目。",
                "对应要素无法写入成稿，读者不能据此复现或核验该部分。",
                f"请补充{CATEGORY_ZH[category]}的实际记录；若本研究不涉及，请明确确认不适用及理由。")
            continue
        for requirement, terms in REQUIREMENTS.get(category, {}).items():
            haystack = "\n".join(json.dumps(record, ensure_ascii=False) for record in records).lower()
            if requirement == "environment":
                haystack += "\n" + "\n".join(json.dumps(record, ensure_ascii=False) for record in elements.get("setup", [])).lower()
            if not any(term.lower() in haystack for term in terms):
                add("missing_detail", category, f"{CATEGORY_ZH[category]}缺少可定位的 {requirement} 信息。",
                    "该细节缺失会阻碍条件一致性检查或独立复现。",
                    QUESTION_LABELS.get(requirement, f"请补充 {requirement} 及其材料来源。"))

    for assertion in alignment.get("assertions", []):
        if assertion.get("status") not in {"conflict", "unsourced"}:
            continue
        status = assertion["status"]
        description = (
            f"草稿数值与材料冲突：{assertion.get('token')}（{assertion.get('draft_file')}，{assertion.get('locator')}）。"
            if status == "conflict" else
            f"草稿数值无材料来源：{assertion.get('token')}（{assertion.get('draft_file')}，{assertion.get('locator')}）。"
        )
        question = (
            "请确认权威来源及正确取值；确认前成稿不选择任一冲突值。"
            if status == "conflict" else
            "请提供该数值的原始记录；确认前从成稿删除或标为〔待确认〕。"
        )
        add(status, "draft", description, "直接保留会造成正文与实际实验条件不一致。", question,
            evidence=assertion.get("matched_fact_ids", []), source_file=assertion.get("draft_file"))

    for missing in alignment.get("missing_drafts", []):
        add("missing_draft", "draft", f"指定草稿不存在：{missing}", "无法完成逐条对齐和修改记录。",
            "请确认草稿路径或提供最新版本。", source_file=missing)

    output = {"schema_version": "1.0", "case_id": elements.get("case_id"), "gaps": gaps,
              "summary": {"total": len(gaps), "open": len(gaps)}}
    write_json(work / "gaps.json", output)
    lines = [
        "# 作者追问清单", "",
        f"case_id: {elements.get('case_id')}", "",
        "以下问题由材料清点、要素覆盖和草稿对齐自动生成；未确认内容不得补造。", "",
    ]
    if not gaps:
        lines.append("当前自动检查未发现缺口；语义等价性和写作完整性仍需 Agent 复核。")
    for gap in gaps:
        lines.extend([
            f"## {gap['gap_id']} · {CATEGORY_ZH.get(gap['category'], gap['category'])} · {gap['kind']}", "",
            f"- 缺口：{gap['description']}", f"- 影响：{gap['impact']}",
            f"- 向作者确认：{gap['question']}", f"- 关联证据：{', '.join(gap['evidence']) if gap['evidence'] else '无'}",
            f"- 来源文件：{gap['source_file'] or '无'}", "",
        ])
    (work / "questions_for_author.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"gaps": str(work / "gaps.json"), "questions": str(work / "questions_for_author.md"), **output["summary"]}, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
