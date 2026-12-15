#!/usr/bin/env python3
"""Regression, recovery, guarded-edit, and fresh-directory repeatability tests."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(ROOT / "tests"))

from science_review import expected_subjects  # noqa: E402
from test_semantics import STATEMENT, digest, make_case, ref  # noqa: E402


def run(command: list[str], expected: int | None = 0) -> subprocess.CompletedProcess:
    completed = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=180)
    if expected is not None:
        if completed.returncode != expected:
            raise AssertionError(f"Expected return {expected}, got {completed.returncode}\nSTDOUT:\n{completed.stdout}\nSTDERR:\n{completed.stderr}")
    return completed


def science_review(spec_path: Path, manifest_path: Path, operations_path: Path | None = None) -> dict:
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    ledger = {item["key"]: item for item in spec["evidence_ledger"]}
    if "chart" in spec:
        chart = spec["chart"]
        objects = {"chart": chart}
        for field, prefix in (("encodings", "encoding"), ("significance", "significance"), ("filters", "filter")):
            objects.update({f"{prefix}:{index}": item for index, item in enumerate(chart.get(field, []))})
        objects["aggregation"] = chart.get("aggregation") or {"evidence_refs": chart["encodings"][0]["evidence_refs"]}
        if not objects["aggregation"].get("evidence_refs"):
            objects["aggregation"]["evidence_refs"] = chart["encodings"][0]["evidence_refs"]
        objects["chart"] = {"evidence_refs": chart["encodings"][0]["evidence_refs"]}
    else:
        objects = {f"entity:{item['id']}": item for item in spec["entities"]}
        objects.update({f"edge:{item['id']}": item for item in spec["edges"]})
        objects.update({f"data_mapping:{item['id']}": item for item in spec["data_mappings"]})
        objects.update({f"location:{item['id']}": item for item in spec["entities"]})
    subjects = []
    operations = json.loads(operations_path.read_text(encoding="utf-8"))["operations"] if operations_path else None
    if operations is not None:
        objects.update({f"operation:{index}": operation for index, operation in enumerate(operations)})
    for expected in expected_subjects(spec, operations):
        subject_id = expected["subject_id"]
        target = objects[subject_id]
        refs = target["evidence_refs"]
        subjects.append({"subject_id": subject_id, "subject_type": expected["subject_type"], "target_id": subject_id.split(":", 1)[-1], "verdict": "verified", "evidence_refs": refs, "locator_checks": [{"evidence_ref": ref, "locator": ledger[ref]["locator"], "observed": ledger[ref]["statement"], "verdict": "verified"} for ref in refs], "rationale": "Synthetic review fixture: exact source text and declared software-test semantics were compared; no real biological claim is made.", "uncertainty": None})
    return {"schema_version": "1.0", "spec_sha256": digest(spec_path), "input_manifest_sha256": digest(manifest_path), "operations_sha256": digest(operations_path) if operations_path else None, "reviewer": {"id": "synthetic-independent-reviewer", "type": "agent", "independent_of_renderer": True}, "reviewed_at": "2026-01-01T00:00:00Z", "overall_status": "verified", "subjects": subjects}


class RegressionTest(unittest.TestCase):
    def test_legacy_fresh_directory_repeatability(self) -> None:
        original_hashes = []
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            for index in range(3):
                copied = base / f"copy-{index}"
                shutil.copytree(ROOT, copied)
                output = base / f"out-{index}"
                run([sys.executable, str(copied / "scripts/render.py"), "--ir", str(copied / "examples/synthetic-mechanism.json"), "--style", str(copied / "config/style.json"), "--input", str(copied), "--output", str(output)])
                validation = output / "validation.json"
                run([sys.executable, str(copied / "scripts/validate.py"), "--ir", str(copied / "examples/synthetic-mechanism.json"), "--style", str(copied / "config/style.json"), "--input", str(copied), "--svg", str(output / "mechanism.svg"), "--output", str(validation)])
                self.assertEqual(json.loads(validation.read_text(encoding="utf-8"))["status"], "passed")
                original_hashes.append(digest(output / "mechanism.svg"))
            self.assertEqual(len(set(original_hashes)), 1)

    def test_orchestration_review_gate_and_hash_checked_resume(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            input_dir, work, output = base / "input", base / "work", base / "output"
            input_dir.mkdir()
            work.mkdir()
            spec = make_case(input_dir)
            spec_path = work / "spec.json"
            spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            (input_dir / "case.json").write_text(json.dumps({"case_id": spec["case_id"], "own16rubric": [{"id": "r1", "item": "Synthetic source-bound mechanism semantics", "machine_check": "validation"}]}) + "\n", encoding="utf-8")
            (input_dir / "task.md").write_text("Synthetic software regression only.\n", encoding="utf-8")
            common = [sys.executable, str(SCRIPTS / "run_case.py"), "execute", "--input", str(input_dir), "--work", str(work), "--output", str(output), "--spec", str(spec_path)]
            run(common, expected=1)
            result = json.loads((output / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(result["status"], "partial")
            self.assertEqual(result["checks"]["scientific_correctness"], "pending")
            review_path = work / "science-review.json"
            review_path.write_text(json.dumps(science_review(spec_path, work / "input-manifest.json"), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            rubric_review = work / "rubric-review.json"
            rubric_review.write_text(json.dumps({"items": [{"item": "r1", "verdict": "pass", "evidence": [{"path": "source.txt", "locator": {"line": 1}}], "observed": STATEMENT, "pending": None}]}) + "\n", encoding="utf-8")
            complete_command = [*common, "--science-review", str(review_path), "--rubric-review", str(rubric_review)]
            run(complete_command)
            result = json.loads((output / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(result["status"], "success")
            self.assertEqual(json.loads((output / "science-validation.json").read_text(encoding="utf-8"))["status"], "passed")
            self.assertEqual(json.loads((work / "workflow-state.json").read_text(encoding="utf-8"))["state"], "completed")
            run([*complete_command, "--resume"])
            checkpoints = json.loads((work / "checkpoints.json").read_text(encoding="utf-8"))["checkpoints"]
            render_checkpoint = next(item for item in checkpoints if item["name"] == "render")
            self.assertIsInstance(render_checkpoint.get("detail"), dict, json.dumps(render_checkpoint, ensure_ascii=False))
            self.assertTrue(render_checkpoint["detail"]["resumed"])
            original_rubric_review = rubric_review.read_bytes()
            changed_review = json.loads(original_rubric_review)
            changed_review["items"][0]["verdict"] = "fail"
            rubric_review.write_text(json.dumps(changed_review), encoding="utf-8")
            run([*complete_command, "--resume"], expected=1)
            checkpoints = json.loads((work / "checkpoints.json").read_text(encoding="utf-8"))["checkpoints"]
            rubric_checkpoint = next(item for item in checkpoints if item["name"] == "rubric")
            self.assertNotIsInstance(rubric_checkpoint.get("detail"), dict)
            rubric_review.write_bytes(original_rubric_review)
            run([*complete_command, "--resume"])
            (output / "rendered/mechanism.svg").write_text((output / "rendered/mechanism.svg").read_text(encoding="utf-8") + "<!-- tamper -->\n", encoding="utf-8")
            run([*complete_command, "--resume"])
            checkpoints = json.loads((work / "checkpoints.json").read_text(encoding="utf-8"))["checkpoints"]
            render_checkpoint = next(item for item in checkpoints if item["name"] == "render")
            self.assertNotIsInstance(render_checkpoint.get("detail"), dict)
            self.assertEqual(json.loads((output / "result.json").read_text(encoding="utf-8"))["status"], "success")

    def test_science_review_requires_concrete_consistent_locators(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            input_dir, work, output = base / "input", base / "work", base / "output"
            input_dir.mkdir()
            spec = make_case(input_dir)
            spec_path = base / "spec.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            (input_dir / "case.json").write_text(json.dumps({"case_id": spec["case_id"]}) + "\n", encoding="utf-8")
            (input_dir / "task.md").write_text("Synthetic science review negative tests.\n", encoding="utf-8")
            run([sys.executable, str(SCRIPTS / "run_case.py"), "prepare", "--input", str(input_dir), "--work", str(work), "--output", str(output)])
            review = science_review(spec_path, work / "input-manifest.json")
            for name, mutate, expected in [
                ("valid", lambda value: value, 0),
                ("empty", lambda value: [subject.update({"locator_checks": []}) for subject in value["subjects"]], 1),
                ("contradicted", lambda value: [locator.update({"verdict": "contradicted"}) for subject in value["subjects"] for locator in subject["locator_checks"]], 1),
            ]:
                candidate = json.loads(json.dumps(review))
                mutate(candidate)
                review_path = base / f"{name}.json"
                report_path = base / f"{name}-report.json"
                review_path.write_text(json.dumps(candidate), encoding="utf-8")
                run([sys.executable, str(SCRIPTS / "science_review.py"), "--review", str(review_path), "--spec", str(spec_path), "--manifest", str(work / "input-manifest.json"), "--output", str(report_path)], expected=expected)
                self.assertEqual(json.loads(report_path.read_text(encoding="utf-8"))["status"], "passed" if expected == 0 else "failed")

    def test_chart_end_to_end_science_review_and_content_map(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            input_dir, work, output = base / "input", base / "work", base / "output"
            input_dir.mkdir()
            work.mkdir()
            for name in ("synthetic-chart.json", "synthetic-chart-data.csv"):
                shutil.copyfile(ROOT / "examples" / name, input_dir / name)
            spec_path = work / "chart.spec.json"
            shutil.copyfile(input_dir / "synthetic-chart.json", spec_path)
            spec = json.loads(spec_path.read_text(encoding="utf-8"))
            (input_dir / "case.json").write_text(json.dumps({"case_id": spec["case_id"], "own16rubric": [{"id": "r1", "item": "Synthetic source-data chart fidelity", "machine_check": "validation"}]}) + "\n", encoding="utf-8")
            (input_dir / "task.md").write_text("Synthetic chart software regression only.\n", encoding="utf-8")
            common = [sys.executable, str(SCRIPTS / "run_case.py"), "execute", "--input", str(input_dir), "--work", str(work), "--output", str(output), "--spec", str(spec_path)]
            run(common, expected=1)
            review_path = work / "science-review.json"
            review_path.write_text(json.dumps(science_review(spec_path, work / "input-manifest.json"), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            rubric_review = work / "rubric-review.json"
            rubric_review.write_text(json.dumps({"items": [{"item": "r1", "verdict": "pass", "evidence": [{"path": "synthetic-chart-data.csv", "locator": {"rows": "all referenced data rows"}}], "observed": "Synthetic chart values and source labels match the declared data rows; no statistical inference is made.", "pending": None}]}) + "\n", encoding="utf-8")
            run([*common, "--science-review", str(review_path), "--rubric-review", str(rubric_review)])
            self.assertEqual(json.loads((output / "result.json").read_text(encoding="utf-8"))["status"], "success")
            content_map = json.loads((output / "content_map.json").read_text(encoding="utf-8"))
            self.assertTrue(content_map["items"])
            self.assertEqual(content_map["svg_sha256"], digest(output / "rendered/chart.svg"))
            self.assertEqual(json.loads((output / "science-validation.json").read_text(encoding="utf-8"))["status"], "passed")
            bad_spec = json.loads(spec_path.read_text(encoding="utf-8"))
            bad_spec["chart"]["missing_values"] = ["NA", "NA"]
            bad_path = work / "duplicate-missing.json"
            bad_path.write_text(json.dumps(bad_spec), encoding="utf-8")
            run([sys.executable, str(SCRIPTS / "chart.py"), "--spec", str(bad_path), "--input", str(input_dir), "--output-dir", str(base / "bad-chart")], expected=1)
            bad_report = base / "bad-chart-validation.json"
            run([sys.executable, str(SCRIPTS / "validate_chart.py"), "--spec", str(bad_path), "--input", str(input_dir), "--svg", str(output / "rendered/chart.svg"), "--output", str(bad_report)], expected=1)
            self.assertTrue(any(error["check"] == "chart_schema" for error in json.loads(bad_report.read_text(encoding="utf-8"))["errors"]))

    def test_edit_orchestration_baseline_byte_proof_and_review_binding(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            input_dir, work, output = base / "input", base / "work", base / "output"
            input_dir.mkdir()
            work.mkdir()
            spec = make_case(input_dir)
            spec_path = work / "mechanism.spec.json"
            spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            generated = base / "generated"
            run([sys.executable, str(SCRIPTS / "render.py"), "--ir", str(spec_path), "--style", str(ROOT / "config/style.json"), "--input", str(input_dir), "--output", str(generated)])
            source_svg = input_dir / "mechanism.svg"
            shutil.copyfile(generated / "mechanism.svg", source_svg)
            root = ET.parse(source_svg).getroot()
            entity = next(node for node in root.iter() if node.get("data-entity-id") == "A")
            mapping = json.loads(entity.get("data-mappings"))[0]
            operations_path = work / "operations.json"
            operations_path.write_text(json.dumps({"operations": [{"type": "set_data", "target_id": "A", "mapping_id": mapping["id"], "encoding": "fill", "old_value": mapping["value"], "value": 0.5, "old_visual_value": mapping["visual_value"], "visual_value": "#123456", "reason": "Synthetic full edit orchestration regression", "source_ref": ref(STATEMENT), "evidence_refs": ["EV0"]}]}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            (input_dir / "case.json").write_text(json.dumps({"case_id": spec["case_id"], "own16rubric": [{"id": "r1", "item": "Synthetic guarded source edit", "machine_check": "validation"}]}) + "\n", encoding="utf-8")
            (input_dir / "task.md").write_text("Synthetic edit software regression only.\n", encoding="utf-8")
            common = [sys.executable, str(SCRIPTS / "run_case.py"), "execute", "--input", str(input_dir), "--work", str(work), "--output", str(output), "--spec", str(spec_path), "--source-svg", str(source_svg), "--operations", str(operations_path)]
            run(common, expected=1)
            review_path = work / "science-review.json"
            review_path.write_text(json.dumps(science_review(spec_path, work / "input-manifest.json", operations_path), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            rubric_review = work / "rubric-review.json"
            rubric_review.write_text(json.dumps({"items": [{"item": "r1", "verdict": "pass", "evidence": [{"path": "source.txt", "locator": {"line": 1}}], "observed": "Synthetic guarded edit and its declared source semantics were reviewed; byte locality is separately machine checked.", "pending": None}]}) + "\n", encoding="utf-8")
            run([*common, "--science-review", str(review_path), "--rubric-review", str(rubric_review)])
            self.assertEqual(json.loads((output / "result.json").read_text(encoding="utf-8"))["status"], "success")
            self.assertTrue((output / "rendered/source.original.svg").is_file())
            self.assertTrue((output / "rendered/byte-preservation.json").is_file())
            self.assertIn(json.loads((output / "rendered/byte-preservation.json").read_text(encoding="utf-8"))["status"], {"passed", "success"})
            self.assertTrue((output / "baseline/baseline/export-record.json").is_file() or (output / "baseline/export-record.json").is_file())
            self.assertEqual(json.loads((output / "science-validation.json").read_text(encoding="utf-8"))["status"], "passed")
            changed_operations = json.loads(operations_path.read_text(encoding="utf-8"))
            changed_operations["operations"][0]["reason"] = "Changed operations must invalidate the prior science review"
            operations_path.write_text(json.dumps(changed_operations), encoding="utf-8")
            run([*common, "--science-review", str(review_path), "--rubric-review", str(rubric_review), "--resume"], expected=1)
            checkpoints = json.loads((work / "checkpoints.json").read_text(encoding="utf-8"))["checkpoints"]
            science_checkpoint = next(item for item in checkpoints if item["name"] == "science_review")
            self.assertNotIsInstance(science_checkpoint.get("detail"), dict)
            self.assertEqual(json.loads((output / "science-validation.json").read_text(encoding="utf-8"))["status"], "failed")

    def test_guarded_edit_and_quoted_angle_bracket(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            input_dir = base / "input"
            input_dir.mkdir()
            spec = make_case(input_dir)
            spec_path = base / "spec.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            rendered = base / "rendered"
            run([sys.executable, str(SCRIPTS / "render.py"), "--ir", str(spec_path), "--style", str(ROOT / "config/style.json"), "--input", str(input_dir), "--output", str(rendered)])
            source = rendered / "mechanism.svg"
            root = ET.parse(source).getroot()
            entity = next(node for node in root.iter() if node.get("data-entity-id") == "A")
            mapping = json.loads(entity.get("data-mappings"))[0]
            text = source.read_text(encoding="utf-8").replace(f'id="{entity.get("id")}"', f'id="{entity.get("id")}" data-note="legal > character"', 1)
            source.write_text(text, encoding="utf-8")
            bad = base / "bad.json"
            bad.write_text(json.dumps({"operations": [{"type": "set_data", "reason": "synthetic guarded-edit regression", "target_id": "A", "mapping_id": mapping["id"], "encoding": "fill", "old_value": mapping["value"], "value": 0.5, "old_visual_value": "wrong", "visual_value": "#123456", "source_ref": entity.get("data-source-ref")}]}), encoding="utf-8")
            failed = run([sys.executable, str(SCRIPTS / "edit_svg.py"), "apply", "--source", str(source), "--operations", str(bad), "--style", str(ROOT / "config/style.json"), "--output", str(base / "bad-output")], expected=None)
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("Old visual value mismatch", failed.stderr)
            operations = base / "operations.json"
            operations.write_text(json.dumps({"operations": [{"type": "set_data", "reason": "synthetic guarded-edit regression", "target_id": "A", "mapping_id": mapping["id"], "encoding": "fill", "old_value": mapping["value"], "value": 0.5, "old_visual_value": mapping["visual_value"], "visual_value": "#123456", "source_ref": json.loads(entity.get("data-source-ref"))}]}), encoding="utf-8")
            edited = base / "edited"
            run([sys.executable, str(SCRIPTS / "edit_svg.py"), "apply", "--source", str(source), "--operations", str(operations), "--style", str(ROOT / "config/style.json"), "--output", str(edited)])
            edited_text = (edited / "mechanism.svg").read_text(encoding="utf-8")
            self.assertIn("legal > character", edited_text)
            self.assertIn('fill="#123456"', edited_text)
            self.assertTrue((edited / "byte-preservation.json").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
