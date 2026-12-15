"""Synthetic internal regression tests; these are not official competition cases.

Inputs: generated minimal pathway, XLSX, editable SVG, malformed semantics and DOCX.
Outputs: unittest results; failed-case work directories are retained for diagnosis.
Dependencies: Python stdlib, runtime pipeline dependencies, openpyxl for XLSX test.
Degradation: missing optional tools must produce honest pipeline limits, never skipped passes.
"""
from __future__ import annotations

import copy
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
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

CONTRACT = {
    "svg": "svg", "png": "png", "pdf": "pdf", "mapping": "json",
    "export_report": "json", "change_log": "markdown", "figure_manifest": "markdown",
    "extraction": "json", "run_log": "log", "provenance": "json", "figure_spec": "json",
    "status": "string", "artifacts": "array", "sources": "array",
    "uncertainties": "array", "limits": "array", "checks": "object"
}


def sourced(file, quote, identifier="src"):
    return {"id": identifier, "file": file, "page": 1, "quote": quote}


class PipelineCase(unittest.TestCase):
    def setUp(self):
        self.temp = Path(tempfile.mkdtemp(prefix="schematic-regression-"))
        self.input = self.temp / "input"
        self.work = self.temp / "work"
        self.output = self.temp / "output"
        self.input.mkdir(); self.work.mkdir()

    def tearDown(self):
        if not getattr(self, "keep", False):
            shutil.rmtree(self.temp)
        else:
            print("RETAINED", self.temp)

    def command(self, script, expected=0):
        env = dict(os.environ, SKILL_INPUT=str(self.input), SKILL_WORK=str(self.work),
                   SKILL_OUTPUT=str(self.output), SKILL_RESUME="0", PYTHONPATH=str(SCRIPTS))
        result = subprocess.run([sys.executable, str(SCRIPTS / script)], cwd=ROOT, env=env,
                                text=True, capture_output=True, timeout=240)
        if result.returncode != expected:
            self.keep = True
            self.fail(f"{script}: expected {expected}, got {result.returncode}\n{result.stdout[-2000:]}\n{result.stderr[-3000:]}")
        return result

    def prepare(self, case_id, task, files, extraction, extra_contract=None):
        contract = dict(CONTRACT)
        contract.update(extra_contract or {})
        (self.input / "case.json").write_text(json.dumps({"case_id": case_id, "output_contract": contract}), encoding="utf-8")
        (self.input / "task.md").write_text(task, encoding="utf-8")
        for name, content in files.items():
            path = self.input / name
            if isinstance(content, bytes):
                path.write_bytes(content)
            else:
                path.write_text(content, encoding="utf-8")
        (self.work / "extraction.json").write_text(json.dumps(extraction), encoding="utf-8")
        self.command("init_run.py")

    def run_pipeline(self):
        env = dict(os.environ, SKILL_INPUT=str(self.input), SKILL_WORK=str(self.work),
                   SKILL_OUTPUT=str(self.output), SKILL_RESUME="0", PYTHONPATH=str(SCRIPTS))
        pipeline = subprocess.run(["bash", str(SCRIPTS / "run_pipeline.sh")], cwd=ROOT, env=env,
                                  text=True, capture_output=True, timeout=300)
        finalize = subprocess.run([sys.executable, str(SCRIPTS / "finalize.py")], cwd=ROOT, env=env,
                                  text=True, capture_output=True, timeout=180)
        result_path = self.output / "result.json"
        if not result_path.is_file():
            self.keep = True
            self.fail(f"No result\n{pipeline.stdout}\n{pipeline.stderr}\n{finalize.stdout}\n{finalize.stderr}")
        result = json.loads(result_path.read_text())
        if pipeline.returncode != 0 or finalize.returncode != 0 or result["status"] != "success" or not all(result["checks"].values()):
            self.keep = True
            self.fail(f"Pipeline={pipeline.returncode}, finalize={finalize.returncode}, result={result['status']}, checks={result['checks']}, limits={result['limits']}\n{pipeline.stderr[-3000:]}")
        return result

    def baseline(self):
        files = {path.name: path.read_text(encoding="utf-8") for path in (ROOT / "examples" / "input").glob("*") if path.is_file()}
        extraction = json.loads((ROOT / "examples" / "extraction.json").read_text())
        return files, extraction

    def test_a_default_exports_and_provenance(self):
        files, extraction = self.baseline()
        task = files.pop("task.md")
        self.prepare("demo_signal", task, files, extraction)
        result = self.run_pipeline()
        figures = self.output / "figures"
        self.assertTrue((figures / "demo_signal_figure03.editable.svg").is_file())
        self.assertFalse(list(figures.glob("*.tiff")))
        self.assertFalse(list(figures.glob("*.eps")))
        provenance = json.loads((self.output / "evidence" / "provenance.json").read_text())
        self.assertEqual(provenance["case_id"], "demo_signal")
        self.assertTrue(provenance["scripts"] and provenance["input_files"] and provenance["figure_artifacts"])
        self.assertTrue((self.output / "evidence" / "figure_spec.json").is_file())
        self.assertTrue(result["checks"]["evidence_package"])
        before = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in figures.glob("*") if path.is_file()}
        self.run_pipeline()
        after = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in figures.glob("*") if path.is_file()}
        self.assertEqual(before, after)

    def test_b_xlsx_chart_and_redraw(self):
        from openpyxl import Workbook
        workbook = Workbook(); sheet = workbook.active; sheet.title = "Sheet1"
        sheet.append(["condition", "group", "value"])
        for row in ([0, "A", 1.0], [0, "B", 1.5], [1, "A", 2.0], [1, "B", 2.5]):
            sheet.append(row)
        workbook.save(self.input / "data.xlsx")
        extraction = {"figure": {"id": "chart01",
            "title": {"text": "Synthetic XLSX", "source": sourced("task.md", "Synthetic XLSX")},
            "x_label": {"text": "condition", "source": sourced("task.md", "condition")},
            "y_label": {"text": "value (dimensionless)", "source": sourced("task.md", "value (dimensionless)")}},
            "records": [{"id": "series1", "type": "data_series", "name": "value",
                         "attributes": {"data_file": "data.xlsx", "x": "condition", "y": "value", "series": "group", "unit": "dimensionless", "chart_type": "bar"},
                         "evidence": {**sourced("data.xlsx", "value"), "cell": "Sheet1!C1"}, "confidence": 1.0}]}
        # prepare writes files after the workbook was created, so retain it explicitly.
        self.prepare("demo_xlsx", "Draw chart01 titled Synthetic XLSX using condition and value (dimensionless) with group legend.", {}, extraction)
        # prepare does not remove existing files; data.xlsx remains in input.
        result = self.run_pipeline()
        snapshots = list((self.output / "figures").glob("*data_snapshot.csv"))
        if not snapshots:
            self.keep = True
        self.assertTrue(snapshots, f"snapshot missing; figures={[p.name for p in (self.output / 'figures').glob('*')]}")
        verification = json.loads((self.output / "evidence" / "verification.json").read_text())
        self.assertTrue(verification["redraw_pass"] and verification["legend_consistent"])
        self.assertEqual(result["case_id"], "demo_xlsx")

    def test_c_text_style_and_relation_edits(self):
        task = "Edit edited_figure. Rename Ligand L to Ligand L2 while preserving Ligand L source IDs."
        material = "Ligand L2 replaces Ligand L in this synthetic edit.\nChange activation to inhibition and set shape fill to #FFEECC.\n"
        svg = """<svg xmlns="http://www.w3.org/2000/svg" id="original" width="178mm" height="115.7mm" viewBox="0 0 1068 694"><defs><marker id="arrow" viewBox="0 0 10 10"><path d="M0 0L10 5L0 10z"/></marker><marker id="tee" viewBox="-12 -12 12 24"><path d="M0 -9L0 9"/></marker></defs><g id="layer:nodes"><g id="entity_old"><rect id="shape_old" x="100" y="100" width="240" height="80" fill="#F4F7F9" stroke="#4A5560" stroke-width="2"/><text id="text_old" x="220" y="145" font-size="14">Ligand L</text></g></g><g id="layer:edges"><path id="edge_old" d="M400 140L600 140" class="edge activation" stroke="#4A5560" stroke-width="2" fill="none" marker-end="url(#arrow)" data-relation-id="r1" data-relation-type="activation"/></g><g id="layer:labels"/><g id="layer:legend"/><g id="layer:annotations"/></svg>"""
        evidence = sourced("material.txt", "Change activation to inhibition and set shape fill to #FFEECC.")
        extraction = {"figure": {"id": "edited_figure", "base_svg": "base.svg"}, "records": [],
            "edits": [{"target_id": "text_old", "old_text": "Ligand L", "new_text": "Ligand L2", "evidence": sourced("material.txt", "Ligand L2 replaces Ligand L in this synthetic edit.")},
                      {"target_id": "shape_old", "old_style": {"fill": "#F4F7F9"}, "new_style": {"fill": "#FFEECC"}, "evidence": evidence},
                      {"target_id": "edge_old", "old_type": "activation", "new_polarity": "inhibits", "evidence": evidence}],
            "base_mapping": [{"element_id": item, "figure_id": "edited_figure", "source": sourced("task.md", "Ligand L"), "confidence": 1, "verified": True} for item in ("entity_old", "shape_old", "text_old")]}
        self.prepare("demo_edit", task, {"base.svg": svg, "material.txt": material}, extraction)
        self.run_pipeline()
        root = ET.parse(self.output / "figures" / "demo_edit_edited_figure.editable.svg").getroot()
        elements = {e.attrib.get("id"): e for e in root.iter()}
        self.assertEqual(elements["text_old"].attrib["x"], "220")
        self.assertEqual("".join(elements["text_old"].itertext()), "Ligand L2")
        self.assertEqual(elements["shape_old"].attrib["fill"], "#FFEECC")
        self.assertEqual(elements["edge_old"].attrib["marker-end"], "url(#tee)")
        self.assertEqual(elements["edge_old"].attrib["d"], "M400 140L600 140")
        log = (self.output / "evidence" / "change_log.md").read_text()
        self.assertEqual(log.count("- Edit `"), 3)

    def test_extended_relations_with_tiff_and_eps(self):
        statements = ["A promotes B.", "B transports C.", "C regulates D.", "D causes E.",
                      "E precedes F.", "F correlates with G.", "G transforms H.", "H depends on I."]
        specs = [("r1", "promotes", "A", "B", "source_to_target"), ("r2", "transports", "B", "C", "source_to_target"),
                 ("r3", "regulates", "C", "D", "source_to_target"), ("r4", "causes", "D", "E", "source_to_target"),
                 ("r5", "precedes", "E", "F", "source_to_target"), ("r6", "correlates", "F", "G", "undirected"),
                 ("r7", "transforms_to", "G", "H", "source_to_target"), ("r8", "depends_on", "H", "I", "source_to_target")]
        evidence_for = {entity: statements[index] for index, entity in enumerate("ABCDEFGH")}
        evidence_for["I"] = statements[-1]
        records = [{"id": entity, "type": "entity", "name": entity, "attributes": {"kind": "entity"},
                    "evidence": sourced("material.txt", evidence_for[entity]), "confidence": 1.0} for entity in "ABCDEFGHI"]
        for identifier, polarity, source, target, direction in specs:
            quote = statements[int(identifier[1:]) - 1]
            records.append({"id": identifier, "type": "relation", "name": polarity, "attributes": {},
                            "relation": {"source": source, "target": target, "polarity": polarity, "direction": direction},
                            "evidence": sourced("material.txt", quote), "evidence_kind": "direct", "confidence": 1.0})
        extraction = {"figure": {"id": "relations"}, "records": records, "width_mm": 355, "height_mm": 200,
                      "formats": ["tiff", "eps"]}
        self.prepare("demo_relations", "Draw a mechanism figure from the synthetic relation statements.", {"material.txt": "\n".join(statements) + "\n"}, extraction,
                     {"tiff": "tiff", "eps": "eps"})
        self.run_pipeline()
        root = ET.parse(self.output / "figures" / "demo_relations_relations.editable.svg").getroot()
        edges = {e.attrib.get("data-relation-id"): e for e in root.iter() if e.attrib.get("data-relation-id")}
        self.assertEqual(edges["r6"].attrib.get("marker-end"), None)
        self.assertTrue(edges["r6"].attrib.get("stroke-dasharray"))
        self.assertEqual(edges["r2"].attrib["marker-end"], "url(#arrow)")
        self.assertTrue(edges["r2"].attrib.get("stroke-dasharray"))
        self.assertTrue((self.output / "figures" / "demo_relations_relations.tiff").is_file())
        self.assertTrue((self.output / "figures" / "demo_relations_relations.eps").is_file())

    def test_semantic_rejections(self):
        files, extraction = self.baseline(); task = files.pop("task.md")
        self.prepare("demo_signal", task, files, extraction)
        original = copy.deepcopy(extraction)
        mutations = []
        bad = copy.deepcopy(original); bad["records"][4]["evidence"]["quote"] = "absent quote"; mutations.append((bad, "evidence_not_found"))
        bad = copy.deepcopy(original); bad["records"][4]["relation"]["direction"] = "undirected"; mutations.append((bad, "direction_semantics_mismatch"))
        bad = copy.deepcopy(original); bad["records"][4]["evidence_kind"] = "inferred"; mutations.append((bad, "unconfirmed_inference"))
        bad = copy.deepcopy(original); bad["records"][4]["relation"]["polarity"] = "correlates"; mutations.append((bad, "polarity_quote_mismatch"))
        for candidate, code in mutations:
            (self.work / "extraction.json").write_text(json.dumps(candidate))
            self.command("validate_spec.py", expected=2)
            report = json.loads((self.work / "spec_validation.json").read_text())
            self.assertIn(code, {item["code"] for item in report["issues"]})

    def test_geometry_and_docx_image_boundaries(self):
        import verify
        layout = {"id": "g", "labels": [{"text": "Long label", "x": 50, "y": 50, "role": "title", "anchor": "middle"}],
                  "nodes": [{"entity_id": "N", "kind": "protein", "x": 40, "y": 80, "width": 30, "height": 20}],
                  "edges": [{"relation_id": "r", "source": "A", "target": "B", "points": [[0, 45], [100, 45]]},
                            {"relation_id": "s", "source": "A", "target": "B", "points": [[0, 90], [100, 90]]}]}
        issues, metrics = verify.geometry_issues(layout)
        self.assertIn("edge_crosses_text", {item["code"] for item in issues})
        self.assertIn("edge_crosses_unrelated_node", {item["code"] for item in issues})
        self.assertTrue(metrics["edge_text_intersections"])
        document_xml = "<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\"><w:body><w:p><w:r><w:t>A activates B.</w:t></w:r></w:p></w:body></w:document>"
        with zipfile.ZipFile(self.input / "material.docx", "w") as archive:
            archive.writestr("word/document.xml", document_xml)
        (self.input / "case.json").write_text(json.dumps({"case_id": "docx", "output_contract": CONTRACT}))
        (self.input / "task.md").write_text("Draw a pathway from material.docx.")
        (self.input / "image.png").write_bytes(b"not a real png")
        self.command("stage0_inputs.py")
        materials = json.loads((self.work / "materials.json").read_text())
        docx = next(item for item in materials["files"] if item["file"] == "material.docx")
        image = next(item for item in materials["files"] if item["file"] == "image.png")
        self.assertIn("A activates B.", docx["pages"][0]["text"])
        self.assertFalse(image["pages"])
        self.assertTrue(image["issues"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
