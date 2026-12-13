#!/usr/bin/env python3
"""Finalize bidirectional source mapping, reproducibility metadata and change records."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import platform
import sys
from pathlib import Path
from typing import Any, Dict, List

from common import SCHEMA_VERSION, atomic_write_json, load_json, sha256_file


def read_changes(work: Path) -> List[Dict[str, Any]]:
    changes: List[Dict[str, Any]] = []
    structured = work / "change_records.json"
    if structured.exists():
        value = load_json(structured)
        changes.extend(value if isinstance(value, list) else [value])
    jsonl = work / "change_records.jsonl"
    if jsonl.exists():
        for line_number, line in enumerate(jsonl.read_text(encoding="utf-8").splitlines(), 1):
            if line.strip():
                try:
                    changes.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    changes.append({"operation": "unparsed_change_record", "line": line_number, "error": str(exc)})
    if not changes:
        changes.append({"sequence": 1, "operation": "initial_deterministic_generation",
                        "reason": "First complete source-bound version saved before optional refinements"})
    for index, change in enumerate(changes, 1):
        change.setdefault("sequence", index)
    return changes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True)
    parser.add_argument("--mapping", default="/app/output/mapping.json")
    parser.add_argument("--spec")
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--basename", default="figure")
    args = parser.parse_args()
    output, work = Path(args.output), Path(args.work)
    data, mapping = load_json(args.data), load_json(args.mapping)
    changes = read_changes(work)
    atomic_write_json(output / "change_records.json", changes)
    artifacts = []
    for path in sorted(output.iterdir()):
        if path.is_file() and path.name not in {"provenance.json", "result.json"}:
            artifacts.append({"path": path.name, "bytes": path.stat().st_size, "sha256": sha256_file(path)})
    try:
        import matplotlib
        matplotlib_version = matplotlib.__version__
    except ImportError:
        matplotlib_version = None
    reproduction = {
        "python": platform.python_version(), "matplotlib": matplotlib_version,
        "commands": [f"python3 /skills/weekly-skill/scripts/ingest.py --input /input --work /app/work"],
        "deterministic_parameters": {"svg_fonttype": "none", "pdf_fonttype": 42, "preview_dpi_minimum": 300},
    }
    if args.spec:
        reproduction["commands"].append(
            f"python3 /skills/weekly-skill/scripts/chart_factory.py --data /app/work/data.json --spec /app/output/{Path(args.spec).name} --output /app/output --work /app/work --basename {args.basename}")
    elif mapping.get("kind") == "source_bound_diagram":
        reproduction["commands"].append(
            f"python3 /skills/weekly-skill/scripts/diagram_factory.py --spec /app/output/diagram_spec.json --output /app/output --work /app/work --basename {args.basename}")
    elif mapping.get("kind") == "source_preserving_edit":
        original = mapping.get("original_svg", {}).get("path", "/input/original.svg")
        reproduction["commands"].append(
            f"python3 /skills/weekly-skill/scripts/svg_edit.py --svg {original} --operations /app/output/edit_operations.json --output /app/output --work /app/work --basename {args.basename}")
    reproduction["commands"].extend([
        f"python3 /skills/weekly-skill/scripts/export.py --svg /app/output/{args.basename}.svg --pdf /app/output/{args.basename}.pdf --png /app/output/{args.basename}.png --report /app/work/export_report.json --dpi 300",
        "python3 /skills/weekly-skill/scripts/make_result.py --case /input/case.json --data /app/work/data.json --output /app/output --work /app/work",
    ])
    provenance = {
        "schema_version": SCHEMA_VERSION, "case_id": data.get("case_id"),
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "source_registry": data.get("source_files", []),
        "source_mapping": {"path": "mapping.json", "elements": len(mapping.get("elements", [])),
                           "element_index_entries": len(mapping.get("by_element", {})),
                           "source_index_entries": len(mapping.get("by_source", {}))},
        "change_records_path": "change_records.json", "artifacts": artifacts,
        "reproduction": reproduction,
        "manual_confirmation": {"status": "not_performed_unless_recorded",
                                "note": "Automated checks are not represented as human scientific review"},
    }
    atomic_write_json(output / "provenance.json", provenance)
    atomic_write_json(output / "mapping.json", mapping)
    print(json.dumps({"provenance": str(output / "provenance.json"), "artifacts": len(artifacts), "changes": len(changes)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
