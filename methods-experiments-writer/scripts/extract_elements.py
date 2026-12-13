#!/usr/bin/env python3
"""S2: extract six method/experiment element classes with exact source locators."""
from __future__ import annotations

import argparse
import configparser
import csv
import json
from pathlib import Path
import re
import sys

CATEGORIES = ("steps", "setup", "parameters", "datasets", "baselines", "reproducibility")
STRUCTURED = {".json", ".jsonl", ".yaml", ".yml", ".toml", ".csv", ".tsv", ".ini", ".cfg", ".conf"}
NUMBER_RE = re.compile(
    r"(?<![\w.])(?:\d+(?:\.\d+)?\s*/\s*\d+(?:\.\d+)?(?:\s*/\s*\d+(?:\.\d+)?)+|"
    r"[-+]?(?:\d+\.\d+|\d+)(?:[eE][-+]?\d+)?\s*(?:%|ms|s|min|h|Hz|kHz|MHz|GHz|KB|MB|GB|TB|K|M|B)?)(?![\w]|\.\d)"
)
VERSION_RE = re.compile(r"(?<![\w.])v?\d+\.\d+(?:\.\d+)*(?:[-+][\w.-]+)?(?![\w]|\.\d)")
KEY_VALUE_RE = re.compile(r"^\s*(?:[-*]\s*)?([\w .()/\-\u4e00-\u9fff]{1,100}?)\s*(?:=|:|：)\s*(.+?)\s*$")
COMMAND_RE = re.compile(r"^\s*(?:\$\s*)?(?:python\d*|bash|sh|torchrun|srun|mpirun|CUDA_VISIBLE_DEVICES=|docker\s+run)\b")
STEP_RE = re.compile(r"^\s*(?:(?:step|stage|phase)\s+\d+|\d+[.)]|第\s*[一二三四五六七八九十\d]+\s*步)\s*[:：.-]?\s*(.+)", re.I)

CATEGORY_TERMS = {
    "datasets": ("dataset", "corpus", "split", "train_set", "val_set", "validation_set", "test_set", "sample", "preprocess", "数据集", "划分", "样本", "预处理"),
    "baselines": ("baseline", "ablation", "comparison", "control", "metric", "对照", "基线", "消融", "指标"),
    "reproducibility": ("seed", "random", "commit", "command", "repository", "code_version", "deterministic", "repeat", "repetition", "limitation", "license", "url", "data_access", "download", "access", "复现", "随机种子", "代码版本", "命令", "限制"),
    "setup": ("hardware", "device", "gpu", "cpu", "memory", "software", "environment", "python", "framework", "library", "os", "platform", "worker", "epoch", "硬件", "设备", "环境", "软件", "版本", "轮次"),
}


def read_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def category_for(context: str) -> str:
    lowered = context.lower()
    for category, terms in CATEGORY_TERMS.items():
        if any(term in lowered for term in terms):
            return category
    if any(term in lowered for term in ("step", "procedure", "pipeline", "stage", "phase", "步骤", "流程", "阶段")):
        return "steps"
    return "parameters"


def clean_scalar(value: object) -> object:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)


def flatten(value: object, prefix: str = ""):
    if isinstance(value, dict):
        for key in sorted(value, key=str):
            child = f"{prefix}.{key}" if prefix else str(key)
            yield from flatten(value[key], child)
    elif isinstance(value, list):
        if all(not isinstance(item, (dict, list)) for item in value):
            yield prefix, [clean_scalar(item) for item in value]
        else:
            for index, item in enumerate(value):
                yield from flatten(item, f"{prefix}[{index}]")
    elif prefix:
        yield prefix, clean_scalar(value)


def simple_yaml(text: str) -> list[tuple[str, str]]:
    """Fallback for flat/nested scalar YAML; unsupported constructs become warnings."""
    rows = []
    parents: list[tuple[int, str]] = []
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#") or raw.lstrip().startswith("-"):
            continue
        match = re.match(r"^(\s*)([^:#]+):\s*(.*?)\s*$", raw)
        if not match:
            continue
        indent = len(match.group(1).expandtabs(2))
        key = match.group(2).strip()
        value = match.group(3).strip()
        while parents and parents[-1][0] >= indent:
            parents.pop()
        path = ".".join([item[1] for item in parents] + [key])
        if value:
            rows.append((path, value.strip("'\"")))
        else:
            parents.append((indent, key))
    return rows


def structured_pairs(path: Path, text: str) -> tuple[list[tuple[str, object]], list[str]]:
    suffix = path.suffix.lower()
    warnings = []
    try:
        if suffix == ".json":
            return list(flatten(json.loads(text))), warnings
        if suffix == ".jsonl":
            values = [json.loads(line) for line in text.splitlines() if line.strip()]
            return list(flatten(values)), warnings
        if suffix == ".toml":
            import tomllib
            return list(flatten(tomllib.loads(text))), warnings
        if suffix in {".yaml", ".yml"}:
            try:
                import yaml  # type: ignore
            except ImportError:
                warnings.append(f"{path.name}: PyYAML unavailable; used scalar-only YAML fallback")
                return [(key, value) for key, value in simple_yaml(text)], warnings
            return list(flatten(yaml.safe_load(text))), warnings
        if suffix in {".csv", ".tsv"}:
            delimiter = "\t" if suffix == ".tsv" else ","
            rows = list(csv.reader(text.splitlines(), delimiter=delimiter))
            if not rows:
                return [], warnings
            pairs = []
            for index, row in enumerate(rows[1:] if rows else [], start=2):
                for column, value in zip(rows[0], row):
                    pairs.append((f"row[{index}].{column.strip()}", value.strip()))
            return pairs, warnings
        if suffix in {".ini", ".cfg", ".conf"}:
            parser = configparser.ConfigParser()
            parser.read_string(text)
            return [(f"{section}.{key}", value) for section in parser.sections() for key, value in parser.items(section)], warnings
    except Exception as exc:
        warnings.append(f"{path.name}: structured parse failed; used explicit text extraction only: {exc}")
    return [], warnings


def split_number(token: str) -> tuple[str, str | None]:
    compact = re.sub(r"\s+", "", token)
    match = re.match(r"^([-+]?(?:\d+\.\d+|\d+)(?:[eE][-+]?\d+)?)(%|ms|s|min|h|Hz|kHz|MHz|GHz|KB|MB|GB|TB|K|M|B)?$", compact)
    if match:
        return match.group(1), match.group(2)
    return token.strip(), None


def make_record(category: str, name: str, value: object, source_file: str, locator: str,
                evidence: str, confidence: str = "confirmed", applies_to: str | None = None,
                unit: str | None = None) -> dict:
    return {
        "category": category, "name": name.strip() or "unnamed", "value": value, "unit": unit,
        "applies_to": applies_to, "source": {"file": source_file, "locator": locator},
        "confidence": confidence, "status": confidence, "evidence": evidence.strip()[:1000],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", default="/app/work/inventory.json")
    parser.add_argument("--work-dir", default="/app/work")
    parser.add_argument("--supplement", help="Optional Agent-authored JSON facts; every item requires a real source locator")
    parser.add_argument("--max-records", type=int, default=5000, help="Safety cap; truncation is reported explicitly")
    args = parser.parse_args()
    inventory_path = Path(args.inventory).resolve()
    work = Path(args.work_dir).resolve()
    try:
        inventory = read_json(inventory_path)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"extract_elements: cannot read inventory: {exc}", file=sys.stderr)
        return 2

    records = []
    warnings = list(inventory.get("issues", []))
    seen = set()
    truncated = False

    def add(record: dict) -> None:
        nonlocal truncated
        if len(records) >= args.max_records:
            truncated = True
            return
        identity = json.dumps([
            record["category"], record["name"], record["value"], record["unit"],
            record["source"]["file"], record["source"]["locator"],
        ], ensure_ascii=False, sort_keys=True, default=str)
        if identity not in seen:
            seen.add(identity)
            records.append(record)

    for item in sorted(inventory.get("files", []), key=lambda row: row["relative_path"]):
        if item.get("parse_status") != "parsed" or item.get("role") in {"draft", "unknown"}:
            continue
        source_path = Path(item["path"])
        text = Path(item["text_path"]).read_text(encoding="utf-8")
        relative = item["relative_path"]
        suffix = source_path.suffix.lower()
        if suffix in STRUCTURED:
            pairs, parse_warnings = structured_pairs(source_path, text)
            warnings.extend(parse_warnings)
            for key_path, value in pairs:
                category = category_for(key_path)
                name = re.sub(r"\[\d+\]", "", key_path).split(".")[-1]
                parent = key_path.rsplit(".", 1)[0] if "." in key_path else None
                unit = None
                if isinstance(value, str) and NUMBER_RE.fullmatch(value.strip()):
                    value, unit = split_number(value)
                add(make_record(category, name, value, relative, f"key: {key_path}", str(value), applies_to=parent, unit=unit))

        page = 1
        for line_number, raw in enumerate(text.split("\n"), start=1):
            page += raw.count("\f")
            line = raw.replace("\f", "").strip()
            if not line:
                continue
            locator = f"page {page}, line {line_number}" if suffix in {".pdf", ".docx", ".pptx"} else f"line {line_number}"
            step = STEP_RE.match(line)
            if step:
                add(make_record("steps", "ordered_step", step.group(1), relative, locator, line))
            if COMMAND_RE.match(line):
                add(make_record("reproducibility", "command", line.lstrip("$ "), relative, locator, line))
            match = KEY_VALUE_RE.match(line)
            if match and suffix not in STRUCTURED:
                key, value = match.group(1).strip(), match.group(2).strip()
                if len(value) <= 1000:
                    category = category_for(key + " " + line)
                    add(make_record(category, key, value, relative, locator, line, applies_to=key))
            search_line = VERSION_RE.sub(lambda m: " " * len(m.group(0)), line)
            for version in VERSION_RE.finditer(line):
                context = line[max(0, version.start() - 80):version.end() + 40]
                add(make_record(category_for(context), "version", version.group(0), relative, locator, line))
            for number in NUMBER_RE.finditer(search_line):
                token = number.group(0).strip()
                before = search_line[max(0, number.start() - 80):number.start()]
                key_match = re.search(r"([A-Za-z_][\w .()/-]{0,70}|[\u4e00-\u9fff]{2,30})\s*(?:=|:|：|为|是)?\s*$", before)
                name = key_match.group(1).strip() if key_match else "numeric_assertion"
                value, unit = split_number(token)
                add(make_record(category_for(before + " " + name), name, value, relative, locator, line, unit=unit))

    supplement_path = Path(args.supplement).resolve() if args.supplement else work / "agent_elements.json"
    if supplement_path.is_file():
        try:
            supplement = read_json(supplement_path)
            additions = supplement.get("records", []) if isinstance(supplement, dict) else supplement
            if not isinstance(additions, list):
                raise ValueError("supplement must be a list or an object with records")
            known_files = {item.get("relative_path") for item in inventory.get("files", [])}
            for index, item in enumerate(additions, start=1):
                if not isinstance(item, dict) or item.get("category") not in CATEGORIES or "value" not in item:
                    raise ValueError(f"supplement record {index} lacks category/value")
                source = item.get("source", {})
                if source.get("file") not in known_files or not source.get("locator"):
                    raise ValueError(f"supplement record {index} has no verifiable source file/locator")
                confidence = str(item.get("confidence", "inferred"))
                if confidence not in {"confirmed", "inferred"}:
                    raise ValueError(f"supplement record {index} has invalid confidence: {confidence}")
                add(make_record(
                    item["category"], str(item.get("name", "semantic_element")), item["value"],
                    source["file"], str(source["locator"]), str(item.get("evidence", "")),
                    confidence=confidence, applies_to=item.get("applies_to"),
                    unit=item.get("unit"),
                ))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            print(f"extract_elements: invalid supplement: {exc}", file=sys.stderr)
            return 2

    if truncated:
        warnings.append({"kind": "record_cap", "error": f"extraction stopped at {args.max_records} records"})
    for index, record in enumerate(records, start=1):
        record["fact_id"] = f"F{index:04d}"
    output = {"schema_version": "1.0", "case_id": inventory.get("case_id"), "warnings": warnings}
    for category in CATEGORIES:
        output[category] = [record for record in records if record["category"] == category]
    write_json(work / "elements.json", output)
    print(json.dumps({
        "elements": str(work / "elements.json"), "total": len(records),
        "counts": {category: len(output[category]) for category in CATEGORIES},
        "warnings": len(warnings), "truncated": truncated,
    }, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
