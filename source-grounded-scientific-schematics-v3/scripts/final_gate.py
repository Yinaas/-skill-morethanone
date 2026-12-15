"""Independent final gate: reopen and validate actual contracted artifacts.

Inputs: output/result.json, source contract summary, mapping/layout/export evidence.
Outputs: evidence/final_gate.json and JSON stdout; nonzero exit on any failure.
Dependencies: stdlib; Pillow for raster checks; PyPDF/Poppler for actual PDF checks.
Degradation: unavailable probes become explicit failed checks; no export is assumed valid from JSON alone.
"""
from __future__ import annotations

import json
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from common import OUTPUT, WORK, normalize_space, read_json, write_json


def declaration_valid(declaration: Any, value: Any) -> bool:
    if isinstance(declaration, dict):
        if value is None and not declaration.get("nullable", False):
            return False
        kind = declaration.get("type")
        if kind in {"string", "str", "path"}:
            return isinstance(value, str) and bool(value.strip())
        if kind in {"array", "list"}:
            return isinstance(value, list)
        if kind in {"object", "dict"}:
            return isinstance(value, dict)
        if kind in {"boolean", "bool"}:
            return isinstance(value, bool)
        if kind == "integer":
            return isinstance(value, int) and not isinstance(value, bool)
        if kind == "number":
            return isinstance(value, (int, float)) and not isinstance(value, bool)
        return value is not None
    if isinstance(declaration, str) and declaration.casefold() in {
        "string", "str", "path", "array", "list", "object", "dict", "boolean", "bool", "number", "integer"}:
        return declaration_valid({"type": declaration.casefold()}, value)
    return value is not None


def command(path: str | None, arguments: list[str]) -> subprocess.CompletedProcess[str] | None:
    if not path:
        return None
    try:
        return subprocess.run([path] + arguments, capture_output=True, text=True, timeout=45)
    except (OSError, subprocess.TimeoutExpired):
        return None


def run_gate() -> dict[str, Any]:
    issues: list[str] = []
    checks = {"export_pass": False, "legend_consistent": False, "traceability_complete": False,
              "redraw_pass": False, "contract_complete": False, "case_id_match": False,
              "svg_parse": False, "pdf_pages": False, "png_dpi": False, "tiff_valid": False,
              "fonts_embedded": False, "text_selectable": False, "artifact_paths": False}
    try:
        result = read_json(OUTPUT / "result.json")
    except Exception as exc:
        return {"pass": False, "checks": checks, "issues": [f"result.json invalid: {exc}"]}
    summary = read_json(WORK / "input_summary.json") if (WORK / "input_summary.json").is_file() else {}
    contract = summary.get("output_contract", {})
    declarations = contract if isinstance(contract, dict) else {
        str(item.get("name")): item for item in contract if isinstance(item, dict) and item.get("name")
    } if isinstance(contract, list) else {}
    if isinstance(contract, list):
        declarations.update({str(item): None for item in contract if not isinstance(item, dict)})
    invalid_fields = sorted(name for name, declaration in declarations.items()
                            if name not in result or not declaration_valid(declaration, result[name]))
    checks["contract_complete"] = not invalid_fields
    checks["case_id_match"] = bool(summary.get("case_id")) and result.get("case_id") == summary.get("case_id")
    if invalid_fields:
        issues.append("missing/null/wrongly typed output_contract fields: " + ", ".join(invalid_fields))
    if not checks["case_id_match"]:
        issues.append("result.case_id does not exactly match input case_id")

    artifacts = result.get("artifacts", [])
    declared_paths = {item.get("path", "") for item in artifacts}
    missing_artifacts = []
    for item in artifacts:
        relative = Path(item.get("path", ""))
        target = OUTPUT / relative
        if relative.is_absolute() or ".." in relative.parts or not target.is_file() or target.stat().st_size == 0:
            missing_artifacts.append(str(relative))
    checks["artifact_paths"] = bool(artifacts) and not missing_artifacts
    if missing_artifacts:
        issues.append("missing/empty/unsafe artifacts: " + ", ".join(missing_artifacts))

    required_evidence = ["mapping.json", "export_report.json", "change_log.md", "figure_manifest.md",
                         "extraction.json", "run.log", "figure_spec.json", "provenance.json"]
    absent_evidence = [name for name in required_evidence if not (OUTPUT / "evidence" / name).is_file() or
                       (OUTPUT / "evidence" / name).stat().st_size == 0]
    undeclared_evidence = [name for name in required_evidence if f"evidence/{name}" not in declared_paths]
    checks["evidence_package"] = not absent_evidence and not undeclared_evidence
    if absent_evidence or undeclared_evidence:
        issues.append(f"evidence package absent={absent_evidence}, undeclared={undeclared_evidence}")

    svg_paths = sorted((OUTPUT / "figures").glob("*.editable.svg"))
    svg_ids_by_figure: dict[str, set[str]] = {}
    expected_exports = []
    spec = read_json(WORK / "figure_spec.json") if (WORK / "figure_spec.json").is_file() else {}
    export_formats = spec.get("export_formats", ["pdf", "png"])
    try:
        for path in svg_paths:
            root = ET.parse(path).getroot()
            ids = [element.attrib["id"] for element in root.iter() if "id" in element.attrib]
            if len(ids) != len(set(ids)):
                issues.append(f"{path.name}: duplicate XML IDs")
            figure = path.name[len(str(result.get("case_id")) + "_"):].removesuffix(".editable.svg")
            svg_ids_by_figure[figure] = set(ids)
            layers = {element.attrib.get("id") for element in root}
            required_layers = {"layer:nodes", "layer:edges", "layer:labels", "layer:legend", "layer:annotations"}
            if not required_layers.issubset(layers):
                issues.append(f"{path.name}: required layers absent")
            if any(element.tag.endswith("image") for element in root.iter()):
                issues.append(f"{path.name}: raster image found in editable source")
            for extension in export_formats:
                expected = path.with_name(path.name.replace(".editable.svg", "." + extension))
                expected_exports.append(expected)
                if not expected.is_file() or expected.stat().st_size == 0:
                    issues.append(f"expected export absent: {expected.name}")
                if expected.relative_to(OUTPUT).as_posix() not in declared_paths:
                    issues.append(f"export absent from result.artifacts: {expected.name}")
        checks["svg_parse"] = bool(svg_paths) and not any("XML IDs" in item or "required layers" in item or "raster image" in item for item in issues)
    except Exception as exc:
        issues.append(f"SVG XML parse failed: {exc}")

    mapping_path = OUTPUT / "evidence" / "mapping.json"
    mapping = read_json(mapping_path).get("mappings", []) if mapping_path.is_file() else []
    mapping_issues = []
    for figure, identifiers in svg_ids_by_figure.items():
        figure_mapping = [item for item in mapping if item.get("figure_id") == figure]
        missing = sorted({item["element_id"] for item in figure_mapping} - identifiers)
        sourced = set()
        svg_path = OUTPUT / "figures" / f"{result.get('case_id')}_{figure}.editable.svg"
        if svg_path.is_file():
            root = ET.parse(svg_path).getroot()
            sourced = {element.attrib["id"] for element in root.iter()
                       if element.attrib.get("id") and element.attrib.get("data-source")}
        unmapped = sorted(sourced - {item["element_id"] for item in figure_mapping})
        if missing or unmapped:
            mapping_issues.append(f"{figure}: missing IDs={missing}, unmapped sourced IDs={unmapped}")
    checks["traceability_complete"] = bool(svg_paths) and not mapping_issues and bool(mapping) and all(item.get("verified") for item in mapping)
    issues.extend(mapping_issues)

    verification = read_json(WORK / "verification.json") if (WORK / "verification.json").is_file() else {}
    checks["legend_consistent"] = bool(verification.get("legend_consistent"))
    checks["redraw_pass"] = bool(verification.get("redraw_pass"))
    export = read_json(OUTPUT / "evidence" / "export_report.json") if (OUTPUT / "evidence" / "export_report.json").is_file() else {"exports": [], "pass": False}
    report_entries = {(item.get("figure"), item.get("format")): item for item in export.get("exports", [])}
    env = read_json(WORK / "env_summary.json") if (WORK / "env_summary.json").is_file() else {"tools": {}, "modules": {}}
    layouts = {item["id"]: item for item in read_json(WORK / "layout.json").get("figures", [])} if (WORK / "layout.json").is_file() else {}
    actual_pdf = actual_png = actual_tiff = actual_fonts = actual_text = actual_eps = bool(svg_paths)

    for svg in svg_paths:
        figure = svg.name[len(str(result.get("case_id")) + "_"):].removesuffix(".editable.svg")
        pdf = svg.with_name(svg.name.replace(".editable.svg", ".pdf"))
        pages, embedded, selectable = 0, False, False
        if pdf.is_file():
            try:
                from pypdf import PdfReader
                pages = len(PdfReader(str(pdf)).pages)
            except Exception:
                info = command(env.get("tools", {}).get("pdfinfo"), [str(pdf)])
                match = re.search(r"^Pages:\s+(\d+)", info.stdout, re.MULTILINE) if info and info.returncode == 0 else None
                pages = int(match.group(1)) if match else 0
                if not match:
                    issues.append(f"{pdf.name}: actual PDF page count unavailable through PyPDF and pdfinfo")
            fonts = command(env.get("tools", {}).get("pdffonts"), [str(pdf)])
            if fonts and fonts.returncode == 0:
                lines = [line for line in fonts.stdout.splitlines()[2:] if line.strip()]
                embedded = bool(lines) and all(re.search(r"\byes\s+yes\s+(?:yes|no)\s+\d+\s+\d+\s*$", line) for line in lines)
            else:
                issues.append(f"{pdf.name}: actual font embedding could not be verified")
            text = command(env.get("tools", {}).get("pdftotext"), [str(pdf), "-"])
            expected_text = [node["label"] for node in layouts.get(figure, {}).get("nodes", [])] + [
                label["text"] for label in layouts.get(figure, {}).get("labels", [])]
            if text and text.returncode == 0:
                extracted = normalize_space(text.stdout).casefold()
                extracted_compact = re.sub(r"\s+", "", extracted)
                expected = [re.sub(r"\s+", "", normalize_space(item).casefold()) for item in expected_text if normalize_space(item)]
                selectable = bool(extracted) and all(item in extracted_compact for item in expected)
            else:
                issues.append(f"{pdf.name}: actual selectable text could not be verified")
        report = report_entries.get((figure, "pdf"), {})
        actual_pdf &= pages > 0 and report.get("pages") == pages
        actual_fonts &= embedded and report.get("fonts_embedded") is True
        actual_text &= selectable and report.get("text_selectable") is True

        for fmt in [item for item in ("png", "tiff") if item in export_formats]:
            path = svg.with_name(svg.name.replace(".editable.svg", "." + fmt))
            valid = False
            try:
                from PIL import Image
                with Image.open(path) as image:
                    image.verify()
                with Image.open(path) as image:
                    dpi = image.info.get("dpi")
                    size_ok = list(image.size) == report_entries.get((figure, fmt), {}).get("pixel_size")
                    dpi_ok = bool(dpi) and abs(float(dpi[0]) - float(report_entries.get((figure, fmt), {}).get("dpi", 0))) <= 1 and float(dpi[0]) >= 299
                    if fmt == "png":
                        valid = size_ok and dpi_ok and image.mode in {"RGB", "RGBA"}
                        actual_png &= valid
                    else:
                        valid = size_ok and dpi_ok and image.mode == "RGB" and image.info.get("compression") == "tiff_lzw"
                        actual_tiff &= valid
                    if not valid:
                        issues.append(f"{path.name}: actual size/DPI/mode/compression mismatch")
            except Exception as exc:
                issues.append(f"{path.name}: actual {fmt.upper()} open failed: {exc}")
                if fmt == "png":
                    actual_png = False
                else:
                    actual_tiff = False
        if "eps" in export_formats:
            eps = svg.with_name(svg.name.replace(".editable.svg", ".eps"))
            try:
                content = eps.read_bytes()
                actual_eps &= content.startswith(b"%!PS-Adobe") and b"%%BoundingBox:" in content[:2048] and (b"%%EOF" in content[-2048:] or b"showpage" in content[-2048:])
                if not actual_eps:
                    issues.append(f"{eps.name}: actual EPS structure check failed")
            except Exception as exc:
                actual_eps = False
                issues.append(f"{eps.name}: actual EPS open failed: {exc}")
    snapshot_issues = []
    for figure in spec.get("figures", []):
        if figure.get("kind") == "chart" and figure.get("mode") != "edit":
            snapshot = figure.get("chart", {}).get("snapshot")
            target = OUTPUT / "figures" / str(snapshot)
            if not snapshot or not target.is_file() or target.stat().st_size == 0:
                snapshot_issues.append(f"{figure.get('id')}: missing data snapshot {snapshot}")
            elif target.relative_to(OUTPUT).as_posix() not in declared_paths:
                snapshot_issues.append(f"{figure.get('id')}: data snapshot absent from result.artifacts")
    checks["data_snapshots"] = not snapshot_issues
    issues.extend(snapshot_issues)
    checks["pdf_pages"] = actual_pdf
    checks["fonts_embedded"] = actual_fonts
    checks["text_selectable"] = actual_text
    checks["png_dpi"] = actual_png
    checks["tiff_valid"] = actual_tiff
    checks["eps_valid"] = actual_eps
    checks["export_pass"] = all((actual_pdf, actual_png, actual_tiff, actual_eps, actual_fonts, actual_text)) and bool(export.get("pass"))
    checks["pass"] = all(checks.values())
    return {"pass": checks["pass"], "checks": checks, "issues": issues}


def main() -> int:
    report = run_gate()
    write_json(OUTPUT / "evidence" / "final_gate.json", report)
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
