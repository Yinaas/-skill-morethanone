"""Initialize a case, write an immediate result, probe tools, and select A/B/C route.

Inputs: /input/case.json, task.md, real materials, environment/resources.yaml.
Outputs: env_summary.json, materials.json, route.json, source_structure.json, result.json.
Dependencies: stdlib plus probed optional tools; stage0 performs real PDF parsing.
Degradation: route failures preserve in_progress/failed JSON and run.log; no content guessing.
"""
from __future__ import annotations

import time
import xml.etree.ElementTree as ET
from pathlib import Path

import stage0_inputs
from common import (INPUT, OUTPUT, WORK, RunLogger, case_identifier, finish, read_json,
                    write_json, write_result)
from stage7_finalize import merge_contract


def minimal_result(case: dict) -> dict:
    case_id = case_identifier(case)
    result = {"case_id": case_id}
    result = merge_contract(case.get("output_contract", {}), result,
                            {"case_id": case_id, "svgs": [], "pngs": [], "pdfs": [], "exports": []})
    result.update({"status": "in_progress", "artifacts": [], "sources": [],
                   "uncertainties": [], "limits": [], "checks": {}, "notes": "Initialization in progress"})
    return result


def detect_route(materials: dict, task: str) -> dict:
    files = [item["file"] for item in materials["files"]]
    svg = sorted(name for name in files if name.lower().endswith(".svg"))
    tables = sorted(name for name in files if name.lower().endswith((".csv", ".tsv", ".xlsx")))
    documents = sorted(name for name in files if name.lower().endswith((".pdf", ".txt", ".docx", ".pptx")))
    lowered = task.casefold()
    if svg:
        route, reason = "C", "existing SVG source requires minimal-invasion editing"
    elif tables and any(word in lowered for word in ("chart", "plot", "graph", "数据图", "图表", "重绘")):
        route, reason = "B", "task requests a chart and an actual data table is present"
    elif documents and any(word in lowered for word in ("figure03", "mechanism", "pathway", "机制", "通路", "流程")):
        route, reason = "A", "biological/technical source documents and mechanism wording are present"
    elif tables:
        route, reason = "B", "actual tabular data is the primary drawable material"
    elif documents:
        route, reason = "A", "source documents are available for entity-relation extraction"
    else:
        route, reason = "failed", "no readable document, table, or editable SVG material was found"
    return {"route": route, "reason": reason, "svg_sources": svg, "data_tables": tables,
            "documents": documents, "default_figure_id": "figure03" if route == "A" else "chart01" if route == "B" else "edited_figure"}


def svg_structure(path: Path) -> dict:
    root = ET.parse(path).getroot()
    return {"file": path.name, "root_id": root.attrib.get("id"),
            "layers": [element.attrib["id"] for element in root if element.attrib.get("id")],
            "ids": sorted(element.attrib["id"] for element in root.iter() if element.attrib.get("id")),
            "texts": [{"id": element.attrib.get("id"), "text": "".join(element.itertext())}
                      for element in root.iter() if element.tag.endswith("}text")]}


def main() -> int:
    started = time.monotonic()
    logger = RunLogger("init_run")
    case = read_json(INPUT / "case.json")
    write_result(OUTPUT / "result.json", minimal_result(case))
    logger.record("immediate_result_written", decision="case_id first; original contract fields preserved")
    try:
        stage0_inputs.main()
        materials = read_json(WORK / "materials.json")
        task = (INPUT / "task.md").read_text(encoding="utf-8") if (INPUT / "task.md").is_file() else ""
        route = detect_route(materials, task)
        write_json(WORK / "route.json", route)
        if route["svg_sources"]:
            write_json(WORK / "source_structure.json",
                       svg_structure(INPUT / route["svg_sources"][0]))
        result = minimal_result(case)
        result["notes"] = f"Route {route['route']}: {route['reason']}"
        if route["route"] == "failed":
            result["status"] = "failed"
            result["limits"] = ["No supported source material was extracted; provide a readable PDF/text/table/SVG and rerun init_run.py."]
        write_result(OUTPUT / "result.json", result)
        finish("init_run", logger, started, [WORK / "route.json", OUTPUT / "result.json"], route)
        return 0 if route["route"] != "failed" else 2
    except Exception as exc:
        result = minimal_result(case)
        result.update({"status": "failed", "limits": [f"Initialization failed: {type(exc).__name__}: {exc}; inspect work/run.log and rerun init_run.py."]})
        write_result(OUTPUT / "result.json", result)
        logger.record("init_failed", exit_code=1, details=result["limits"])
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
