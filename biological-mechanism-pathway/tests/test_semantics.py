#!/usr/bin/env python3
"""Synthetic semantic/adversarial tests; these are not biological Benchmark cases."""
from __future__ import annotations

import copy
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

from ontology import ENCODINGS, LEGACY_RELATIONS, RELATIONS, semantic_errors  # noqa: E402


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ref(statement: str) -> dict:
    return {"source_id": "NARRATIVE", "locator": {"file": "source.txt", "line": 1}, "quote": statement}


STATEMENT = "Synthetic entities and relations are declared solely for software testing."


def make_case(directory: Path) -> dict:
    columns = ["entity_id", "intensity", "outline", "weight", "alpha", "dimension", "form", "text", "head", "dash", "units"]
    rows = []
    for target, intensity, outline, weight, alpha, dimension, form, text, head, dash in [
        ("A", "0.25", "low", "2", "0.4", "80", "rect", "bound", "arrow", "dashed"),
        ("B", "0.75", "high", "6", "0.8", "140", "ellipse", "free", "bar", "dotted"),
        ("C", "", "low", "2", "0.4", "80", "rect", "bound", "arrow", "dashed"),
        ("D", "", "low", "2", "0.4", "80", "rect", "bound", "arrow", "dashed"),
        ("E", "", "low", "2", "0.4", "80", "rect", "bound", "arrow", "dashed"),
        ("e1", "0.5", "low", "3", "0.5", "80", "rect", "bound", "arrow", "dashed"),
        ("e2", "", "low", "3", "0.5", "80", "rect", "free", "bar", "dotted"),
    ]:
        rows.append(dict(zip(columns, [target, intensity, outline, weight, alpha, dimension, form, text, head, dash, "u"])))
    csv_path = directory / "values.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    text_path = directory / "source.txt"
    text_path.write_text(STATEMENT + "\n", encoding="utf-8")
    entities = []
    for eid in ["A", "B", "C", "D", "E"]:
        row = next(item for item in rows if item["entity_id"] == eid)
        data = {key: (float(value) if key in {"intensity", "weight", "alpha", "dimension"} and value else value if value else None) for key, value in row.items() if key not in {"entity_id", "units"}}
        entities.append({"id": eid, "label": eid, "canonical_name": eid, "original_label": eid, "kind": "protein", "entity_type": "protein", "compartment": "cytoplasm", "species": "human", "identity_status": "unverified", "source_ref": ref(STATEMENT), "evidence_refs": ["EV0"], "confidence": "high", "data": data})
    edges = [
        {"id": "e1", "source": "A", "target": "B", "relation": "binding", "directness": "direct", "evidence": "direct", "condition": "synthetic condition", "scope": "software test", "source_ref": ref(STATEMENT), "evidence_refs": ["EV0"], "confidence": "high", "data": {"weight": 3.0, "text": "bound", "head": "arrow"}},
        {"id": "e2", "source": "B", "target": "A", "relation": "activation", "directness": "indirect", "evidence": "indirect", "negated": True, "scope": "synthetic cell state", "source_ref": ref(STATEMENT), "evidence_refs": ["EV0"], "confidence": "medium", "data": {"dash": "dotted", "intensity": None}},
    ]
    specs = [
        ("m_fill", "A", "fill", "intensity", "linear", [0, 1], ["#0000ff", "#ff0000"], "unknown"),
        ("m_opacity", "A", "opacity", "alpha", "linear", [0, 1], [0.2, 1], "unknown"),
        ("m_stroke", "B", "stroke", "outline", "categorical", ["low", "high"], ["#111111", "#eeeeee"], "unknown"),
        ("m_size", "B", "size", "dimension", "linear", [0, 200], [60, 160], "unknown"),
        ("m_shape", "B", "shape", "form", "categorical", ["rect", "ellipse"], ["rect", "ellipse"], "unknown"),
        ("m_stroke_width", "e1", "stroke_width", "weight", "linear", [0, 10], [1, 5], "unknown"),
        ("m_label", "e1", "label", "text", "categorical", ["bound", "free"], ["bound label", "free label"], "unknown"),
        ("m_marker", "e1", "marker", "head", "categorical", ["arrow", "bar"], ["arrow", "bar"], "unknown"),
        ("m_line_style", "e2", "line_style", "dash", "categorical", ["dashed", "dotted"], ["dashed", "dotted"], "unknown"),
        ("m_gray", "C", "fill", "intensity", "linear", [0, 1], ["#0000ff", "#ff0000"], "gray"),
        ("m_hatch", "D", "fill", "intensity", "linear", [0, 1], ["#0000ff", "#ff0000"], "hatch"),
        ("m_omit", "E", "fill", "intensity", "linear", [0, 1], ["#0000ff", "#ff0000"], "omit"),
    ]
    mappings, ledger = [], [{"key": "EV0", "source": "NARRATIVE", "locator": {"file": "source.txt", "line": 1}, "statement": STATEMENT, "version": "synthetic-v1", "sha256": digest(text_path)}]
    lines = csv_path.read_text(encoding="utf-8").splitlines()
    for index, (mid, target, encoding, column, scale, domain, values, missing) in enumerate(specs, 1):
        mappings.append({"id": mid, "entity_id" if target in {"A", "B", "C", "D", "E"} else "edge_id": target, "encoding": encoding, "column": column, "scale": scale, "domain": domain, "range": values, "units": "u", "missing_value": missing, "source_ref": ref(STATEMENT), "evidence_refs": ["EV0", f"EV{index}"]})
        row_index = next(i for i, row in enumerate(rows) if row["entity_id"] == target)
        ledger.append({"key": f"EV{index}", "source": "CSV", "locator": {"file": "values.csv", "line": row_index + 2}, "statement": lines[row_index + 1], "version": "synthetic-v1", "sha256": digest(csv_path)})
    return {"ir_version": "3.0", "case_id": "synthetic-v3-nine", "title": "SYNTHETIC SOFTWARE TEST — NOT A BIOLOGICAL CLAIM", "species": ["human"], "constraints": [], "uncertainty": [], "change_records": [], "compartments": [{"id": "cytoplasm", "kind": "cytoplasm", "label": "Cytoplasm", "order": 0, "source_ref": ref(STATEMENT)}], "entities": entities, "edges": edges, "data_mappings": mappings, "sources": [{"source_id": "NARRATIVE", "title": "Synthetic narrative", "kind": "text", "locator": {"file": "source.txt", "line": 1}, "quote": STATEMENT, "version": "synthetic-v1"}, {"source_id": "CSV", "title": "Synthetic data table", "kind": "table", "locator": {"file": "values.csv"}, "quote": lines[0], "version": "synthetic-v1"}], "evidence_ledger": ledger}


class SemanticsTest(unittest.TestCase):
    def test_registry_and_legacy_relations(self) -> None:
        self.assertEqual(len(RELATIONS), 31)
        self.assertTrue(set(LEGACY_RELATIONS).issubset(RELATIONS))
        self.assertEqual(set(ENCODINGS), {"fill", "stroke", "stroke_width", "opacity", "size", "shape", "label", "marker", "line_style"})

    def test_complex_sentence_qualifiers(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            spec = make_case(Path(temporary))
            self.assertEqual(semantic_errors(spec), [])
            edge = next(item for item in spec["edges"] if item["id"] == "e2")
            self.assertTrue(edge["negated"])
            self.assertEqual(edge["directness"], "indirect")
            self.assertIn("scope", edge)

    def test_nine_channels_and_missing_policies_readback(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            spec = make_case(root)
            spec["data_mappings"].append({"id": "m_hatch_opacity", "entity_id": "C", "encoding": "opacity", "column": "intensity", "scale": "linear", "domain": [0, 1], "range": [0.2, 1], "units": "u", "missing_value": "hatch", "source_ref": ref(STATEMENT), "evidence_refs": ["EV0", "EV10"]})
            spec["data_mappings"].append({"id": "m_edge_gray", "edge_id": "e2", "encoding": "stroke", "column": "intensity", "scale": "linear", "domain": [0, 1], "range": ["#111111", "#eeeeee"], "units": "u", "missing_value": "gray", "source_ref": ref(STATEMENT), "evidence_refs": ["EV0", "EV9"]})
            spec_path = root / "spec.json"
            spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            render = root / "rendered"
            subprocess.run([sys.executable, str(SCRIPTS / "render.py"), "--ir", str(spec_path), "--style", str(ROOT / "config/style.json"), "--input", str(root), "--output", str(render)], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            for tool, extra, report in [
                ("validate.py", ["--input", str(root)], root / "validation.json"),
                ("validate_legend.py", [], root / "legend.json"),
            ]:
                command = [sys.executable, str(SCRIPTS / tool), "--ir", str(spec_path), "--style", str(ROOT / "config/style.json"), *extra, "--svg", str(render / "mechanism.svg"), "--output", str(report)]
                completed = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr + report.read_text(encoding="utf-8"))
                self.assertEqual(json.loads(report.read_text(encoding="utf-8"))["status"], "passed")
            svg = (render / "mechanism.svg").read_text(encoding="utf-8")
            self.assertIn('data-negated="true"', svg)
            self.assertIn("synthetic condition", svg)
            self.assertNotIn('data-entity-id="E"', svg)
            self.assertIn('data-channels="[&quot;opacity&quot;]"', svg)
            self.assertIn('stroke="#BDBDBD"', svg)
            tampered = root / "tampered.svg"
            tree = ET.parse(render / "mechanism.svg")
            for node in tree.getroot().iter():
                if node.get("class") == "missing-value" and "opacity" in node.get("data-channels", ""):
                    node.set("display", "none")
                    node.text = ""
            tree.write(tampered, encoding="utf-8", xml_declaration=True)
            invisible_report = root / "invisible-legend.json"
            invisible = subprocess.run([sys.executable, str(SCRIPTS / "validate_legend.py"), "--ir", str(spec_path), "--style", str(ROOT / "config/style.json"), "--svg", str(tampered), "--output", str(invisible_report)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.assertNotEqual(invisible.returncode, 0)

    def test_channel_target_and_missing_policy_applicability(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            spec = make_case(Path(temporary))
            edge_fill = copy.deepcopy(spec["data_mappings"][0])
            edge_fill.pop("entity_id")
            edge_fill.update({"id": "bad_edge_fill", "edge_id": "e1"})
            spec["data_mappings"].append(edge_fill)
            self.assertTrue(any("does not apply to edge" in error for error in semantic_errors(spec)))
            spec = make_case(Path(temporary))
            spec["data_mappings"][1]["missing_value"] = "gray"
            self.assertTrue(any("gray is only meaningful" in error for error in semantic_errors(spec)))

    def test_multipanel_topology_and_cross_panel_readback(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            spec = make_case(root)
            template = copy.deepcopy(spec["entities"][0])
            for index in range(8):
                entity = copy.deepcopy(template)
                entity.update({"id": f"N{index}", "label": f"N{index}", "canonical_name": f"N{index}", "original_label": f"N{index}", "data": {}})
                spec["entities"].append(entity)
                if index:
                    spec["edges"].append({"id": f"chain{index}", "source": f"N{index-1}", "target": f"N{index}", "relation": "binding", "directness": "direct", "evidence": "direct", "source_ref": ref(STATEMENT), "evidence_refs": ["EV0"], "confidence": "high"})
            spec_path = root / "multi.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            style = json.loads((ROOT / "config/style.json").read_text(encoding="utf-8"))
            style["canvas"]["max_entities_per_panel"] = 6
            style_path = root / "style.json"
            style_path.write_text(json.dumps(style), encoding="utf-8")
            rendered = root / "multi-rendered"
            subprocess.run([sys.executable, str(SCRIPTS / "render.py"), "--ir", str(spec_path), "--style", str(style_path), "--input", str(root), "--output", str(rendered)], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            svg_paths = sorted(rendered.glob("panel-*.svg"))
            self.assertGreater(len(svg_paths), 1)
            validation = root / "multi-validation.json"
            completed = subprocess.run([sys.executable, str(SCRIPTS / "validate.py"), "--ir", str(spec_path), "--style", str(style_path), "--input", str(root), "--svg", str(rendered), "--output", str(validation)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr + validation.read_text(encoding="utf-8"))
            legend = root / "multi-legend.json"
            completed = subprocess.run([sys.executable, str(SCRIPTS / "validate_legend.py"), "--ir", str(spec_path), "--style", str(style_path), "--svg", *[str(path) for path in svg_paths], "--output", str(legend)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr + legend.read_text(encoding="utf-8"))
            svg_text = "\n".join(path.read_text(encoding="utf-8") for path in svg_paths)
            self.assertIn("other panel", svg_text)

    def test_missing_error_and_source_tampering_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            spec = make_case(root)
            spec["data_mappings"][0]["entity_id"] = "C"
            spec["data_mappings"][0]["evidence_refs"] = ["EV0", "EV10"]
            spec["data_mappings"][0]["missing_value"] = "error"
            spec_path = root / "bad.json"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")
            failed = subprocess.run([sys.executable, str(SCRIPTS / "render.py"), "--ir", str(spec_path), "--style", str(ROOT / "config/style.json"), "--input", str(root), "--output", str(root / "bad-render")], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("missing_value=error", failed.stderr)
            valid = make_case(root)
            valid["evidence_ledger"][0]["statement"] = "not present in the source row"
            errors = semantic_errors(valid)
            self.assertEqual(errors, [])
            from ontology import source_bound_errors
            self.assertTrue(any("substring" in error or "line locator" in error for error in source_bound_errors(valid, root)))
            wrong_row = make_case(root)
            csv_lines = (root / "values.csv").read_text(encoding="utf-8").splitlines()
            wrong_row["evidence_ledger"][1]["locator"]["line"] = 3
            wrong_row["evidence_ledger"][1]["statement"] = csv_lines[2]
            self.assertTrue(any("cited locator row" in error for error in source_bound_errors(wrong_row, root)))
            duplicate = make_case(root)
            csv_path = root / "values.csv"
            csv_path.write_text(csv_path.read_text(encoding="utf-8").replace("intensity,outline", "intensity,intensity", 1), encoding="utf-8")
            for entry in duplicate["evidence_ledger"]:
                if entry["source"] == "CSV":
                    entry["sha256"] = digest(csv_path)
            self.assertTrue(any("duplicate source table headers" in error for error in source_bound_errors(duplicate, root)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
