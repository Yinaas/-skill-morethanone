#!/usr/bin/env python3
"""End-to-end public toy test plus intentional numeric/legend fault injection."""
from __future__ import annotations

import argparse
import copy
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List

from common import atomic_write_json, load_json


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", help="Test directory; a temporary directory is used when omitted")
    parser.add_argument("--extended", action="store_true", help="Also test diagram generation and source-preserving SVG editing")
    args = parser.parse_args()
    root = Path(args.output) if args.output else Path(tempfile.mkdtemp(prefix="source-bound-figure-test-"))
    root.mkdir(parents=True, exist_ok=True)
    scripts = Path(__file__).resolve().parent
    examples = scripts.parents[0] / "assets" / "examples"
    input_dir, work, output = root / "input", root / "work", root / "output"
    for directory in (input_dir, work, output):
        directory.mkdir(parents=True, exist_ok=True)
    for name in ("toy.csv", "case.json", "task.md"):
        shutil.copy2(examples / name, input_dir / name)
    checks: List[Dict[str, Any]] = []
    def record(name: str, passed: bool, evidence: str) -> None:
        checks.append({"check": name, "status": "PASS" if passed else "FAIL", "evidence": evidence})
    def run(command: List[str], expected: int = 0) -> subprocess.CompletedProcess:
        process = subprocess.run(command, capture_output=True, text=True, timeout=240)
        if process.returncode != expected:
            raise RuntimeError(f"Command returned {process.returncode}, expected {expected}: {' '.join(command)}\n{process.stdout}\n{process.stderr}")
        return process
    try:
        run([sys.executable, str(scripts / "ingest.py"), "--input", str(input_dir), "--work", str(work)])
        data = load_json(work / "data.json")
        record("ingest", data["datasets"][0]["rows"][0]["mean"] == 1.2 and data["datasets"][0]["rows"][0]["__row__"] == 2,
               "Synthetic toy cell mean@physical row 2 was parsed as 1.2")
        run([sys.executable, str(scripts / "chart_factory.py"), "--data", str(work / "data.json"),
             "--spec", str(examples / "chart_spec.json"), "--output", str(output), "--work", str(work)])
        run([sys.executable, str(scripts / "export.py"), "--svg", str(output / "figure.svg"),
             "--pdf", str(output / "figure.pdf"), "--png", str(output / "figure.png"),
             "--report", str(work / "export_report.json"), "--dpi", "300"])
        run([sys.executable, str(scripts / "make_result.py"), "--case", str(input_dir / "case.json"),
             "--data", str(work / "data.json"), "--output", str(output), "--work", str(work)])
        initial = load_json(output / "result.json")
        record("early_partial", initial["status"] == "partial", "Result was saved before validation and honestly marked partial")
        validate_command = [sys.executable, str(scripts / "validate.py"), "--data", str(output / "source_data.json"),
                            "--spec", str(output / "figure_spec.json"), "--mapping", str(output / "mapping.json"),
                            "--render-state", str(output / "render_state.json"), "--export-report", str(work / "export_report.json"),
                            "--svg", str(output / "figure.svg"), "--report", str(work / "validation_report.json")]
        run(validate_command)
        valid_state = load_json(output / "render_state.json")
        report = load_json(work / "validation_report.json")
        record("valid_chart", report["status"] == "pass" and report["checkpoints"]["data_encoding"]["details"]["numeric_comparisons"] >= 6,
               f"Six checkpoints passed with {report['checkpoints']['data_encoding']['details']['numeric_comparisons']} numeric readback comparisons")
        corrupted = copy.deepcopy(valid_state)
        corrupted["panels"]["a"]["elements"][0]["observed_values"][0] += 0.5
        atomic_write_json(output / "render_state.json", corrupted)
        numeric_command = validate_command[:-1] + [str(work / "injected_numeric.json")]
        run(numeric_command, expected=1)
        numeric_report = load_json(work / "injected_numeric.json")
        numeric_caught = any("rendered" in error and "source-derived" in error for error in numeric_report["checkpoints"]["data_encoding"]["errors"])
        record("injected_numeric_mismatch", numeric_caught, "Adding 0.5 to the first rendered bar readback was detected against source mean@2")
        corrupted = copy.deepcopy(valid_state)
        corrupted["panels"]["a"]["legend"][0]["text"] = "Wrong series"
        atomic_write_json(output / "render_state.json", corrupted)
        legend_command = validate_command[:-1] + [str(work / "injected_legend.json")]
        run(legend_command, expected=1)
        legend_report = load_json(work / "injected_legend.json")
        record("injected_legend_mismatch", bool(legend_report["checkpoints"]["legend_annotation"]["errors"]),
               "Changing the actual legend text to 'Wrong series' triggered legend/order validation")
        atomic_write_json(output / "render_state.json", valid_state)
        run(validate_command)
        run([sys.executable, str(scripts / "provenance.py"), "--data", str(work / "data.json"),
             "--mapping", str(output / "mapping.json"), "--spec", str(output / "figure_spec.json"),
             "--output", str(output), "--work", str(work)])
        run([sys.executable, str(scripts / "make_result.py"), "--case", str(input_dir / "case.json"),
             "--data", str(work / "data.json"), "--output", str(output), "--work", str(work)])
        result = load_json(output / "result.json")
        required = {"case_id", "status", "sources", "uncertainty", "change_records", "svg", "pdf", "png", "mapping", "validation_report", "changes", "caption"}
        record("result_contract", result["status"] == "ok" and required.issubset(result),
               "Final toy result is ok and contains case_id, standard records, and every declared contract field")
        from PIL import Image
        svg_text = (output / "figure.svg").read_text(encoding="utf-8")
        with Image.open(output / "figure.png") as image:
            dpi = image.info.get("dpi", (0, 0))
        record("editable_and_previews", "<text" in svg_text and min(dpi) >= 299 and (output / "figure.pdf").read_bytes()[:4] == b"%PDF",
               f"SVG retains live text; PDF header is valid; PNG dpi is {dpi}")
        empty_output = root / "empty-output"
        empty_output.mkdir(exist_ok=True)
        run([sys.executable, str(scripts / "make_result.py"), "--case", str(input_dir / "case.json"),
             "--data", str(work / "data.json"), "--output", str(empty_output), "--work", str(root / "empty-work")])
        failed = load_json(empty_output / "result.json")
        record("failed_branch", failed["status"] == "failed" and "editable SVG" in failed["status_reason"],
               "No-figure branch returned failed with an explicit missing-SVG reason")
        run([sys.executable, str(scripts / "style.py"), "fonts", "--language", "auto", "--text-file", str(examples / "task.md"),
             "--output", str(work / "font_discovery_test.json")])
        font_report = load_json(work / "font_discovery_test.json")
        record("font_discovery", bool(font_report["selected"]) and not font_report["uncovered_characters"],
               f"Actual installed font fallback selected {font_report['families']}")
        chinese_spec = load_json(examples / "chart_spec.json")
        chinese_spec["figure"]["language"] = "zh"
        chinese_spec["figure"]["title"] = "合成示例响应"
        chinese_spec["figure"]["caption"] = "合成接口示例；误差线为均值标准误；每组 n = 3。"
        chinese_spec["panels"][0]["xlabel"] = "组别"
        chinese_spec["panels"][0]["ylabel"] = "响应（任意单位）"
        chinese_spec["panels"][0]["y_unit"] = "任意单位"
        chinese_spec["panels"][0]["series"][0]["label"] = "平均响应"
        chinese_work, chinese_output = root / "chinese-work", root / "chinese-output"
        chinese_work.mkdir(exist_ok=True)
        chinese_output.mkdir(exist_ok=True)
        atomic_write_json(chinese_work / "chart_spec.json", chinese_spec)
        run([sys.executable, str(scripts / "chart_factory.py"), "--data", str(work / "data.json"),
             "--spec", str(chinese_work / "chart_spec.json"), "--output", str(chinese_output), "--work", str(chinese_work)])
        run([sys.executable, str(scripts / "export.py"), "--svg", str(chinese_output / "figure.svg"),
             "--pdf", str(chinese_output / "figure.pdf"), "--png", str(chinese_output / "figure.png"),
             "--report", str(chinese_work / "export_report.json"), "--dpi", "300"])
        run([sys.executable, str(scripts / "validate.py"), "--data", str(chinese_output / "source_data.json"),
             "--spec", str(chinese_output / "figure_spec.json"), "--mapping", str(chinese_output / "mapping.json"),
             "--render-state", str(chinese_output / "render_state.json"), "--export-report", str(chinese_work / "export_report.json"),
             "--svg", str(chinese_output / "figure.svg"), "--report", str(chinese_work / "validation_report.json")])
        chinese_font = load_json(chinese_output / "mapping.json")["font"]
        chinese_svg = (chinese_output / "figure.svg").read_text(encoding="utf-8")
        record("chinese_font_fallback", not chinese_font["uncovered_characters"] and "平均响应" in chinese_svg,
               f"Chinese chart passed six checkpoints with live CJK text and font chain {chinese_font['families']}")
        if args.extended:
            diagram_spec = {
                "case_id": "public-interface-example", "canvas": {"width": 500, "height": 240, "title": "Toy relation"},
                "nodes": [
                    {"id": "control", "label": "Control", "x": 120, "y": 120, "width": 130, "height": 60,
                     "source": {"path": "toy.csv", "table": "toy", "row": 2, "column": "group"}},
                    {"id": "treatment", "label": "Treatment", "x": 380, "y": 120, "width": 140, "height": 60,
                     "source": {"path": "toy.csv", "table": "toy", "row": 3, "column": "group"}}
                ],
                "edges": [{"id": "comparison", "from": "control", "to": "treatment", "kind": "arrow", "label": "compare",
                           "source": {"path": "task.md", "region": "public interface example workorder"}}]
            }
            atomic_write_json(work / "diagram_spec.json", diagram_spec)
            diagram_output = root / "diagram-output"
            diagram_output.mkdir(exist_ok=True)
            run([sys.executable, str(scripts / "diagram_factory.py"), "--spec", str(work / "diagram_spec.json"),
                 "--output", str(diagram_output), "--work", str(work)])
            run([sys.executable, str(scripts / "export.py"), "--svg", str(diagram_output / "figure.svg"),
                 "--pdf", str(diagram_output / "figure.pdf"), "--png", str(diagram_output / "figure.png"),
                 "--report", str(work / "diagram_export.json"), "--dpi", "300"])
            diagram_validation = [sys.executable, str(scripts / "validate.py"), "--data", str(work / "data.json"),
                                  "--mapping", str(diagram_output / "mapping.json"), "--render-state", str(diagram_output / "render_state.json"),
                                  "--export-report", str(work / "diagram_export.json"), "--svg", str(diagram_output / "figure.svg"),
                                  "--report", str(work / "diagram_validation.json")]
            run(diagram_validation)
            record("diagram_path", load_json(work / "diagram_validation.json")["status"] == "pass",
                   "Two sourced nodes and one sourced relation rendered to editable SVG/PDF/PNG and passed validation")
            edit_ops = [{"op": "set_text", "target_id": "legend:a:mean_response", "text": "Mean response (edited)",
                         "reason": "Public interface example label edit", "source": {"path": "task.md", "region": "edit-path self-test"}}]
            atomic_write_json(work / "edit_operations.json", edit_ops)
            edit_output = root / "edit-output"
            edit_output.mkdir(exist_ok=True)
            run([sys.executable, str(scripts / "svg_edit.py"), "--svg", str(output / "figure.svg"),
                 "--operations", str(work / "edit_operations.json"), "--mapping", str(output / "mapping.json"),
                 "--output", str(edit_output), "--work", str(work)])
            run([sys.executable, str(scripts / "export.py"), "--svg", str(edit_output / "figure.svg"),
                 "--pdf", str(edit_output / "figure.pdf"), "--png", str(edit_output / "figure.png"),
                 "--report", str(work / "edit_export.json"), "--dpi", "300"])
            run([sys.executable, str(scripts / "validate.py"), "--data", str(work / "data.json"),
                 "--mapping", str(edit_output / "mapping.json"), "--render-state", str(edit_output / "render_state.json"),
                 "--export-report", str(work / "edit_export.json"), "--svg", str(edit_output / "figure.svg"),
                 "--report", str(work / "edit_validation.json")])
            edit_state = load_json(edit_output / "render_state.json")
            record("source_preserving_edit", not edit_state["removed_ids"] and load_json(work / "edit_validation.json")["status"] == "pass",
                   "One text edit retained every original SVG ID and produced freshly rendered previews")
    except Exception as exc:
        record("execution_exception", False, str(exc))
    summary = {"status": "PASS" if checks and all(item["status"] == "PASS" for item in checks) else "FAIL",
               "test_root": str(root), "checks": checks,
               "note": "All data are synthetic public interface examples; no formal evaluation case was used."}
    atomic_write_json(root / "self_test_report.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
