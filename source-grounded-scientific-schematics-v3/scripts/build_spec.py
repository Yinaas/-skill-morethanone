"""Compile validated extraction.json into the single authoritative figure_spec.json.

Inputs: extraction.json, route.json, spec_validation.json, assets/glyph_map.json.
Outputs: entity/relation drafts, figure_spec.json, chart snapshots and provenance.
Dependencies: deterministic stage1/stage2 validators; no coordinates or model calls.
Degradation: stop on validation/compilation error and preserve drafts for one repair cycle.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

from common import (SKILL_ROOT, WORK, RunLogger, finish, read_json, write_json)

STAGE = "build_spec"


def run_stage(script: str, logger: RunLogger) -> None:
    result = logger.command([sys.executable, str(SKILL_ROOT / "scripts" / script)], timeout=180)
    if result.returncode != 0:
        raise RuntimeError(f"{script} failed with exit {result.returncode}: {result.stderr[-1000:]}")


def compile_edit(edit: dict, glyph: dict) -> dict:
    compiled = {"target_id": edit["target_id"], "source": edit.get("source", edit.get("evidence", {}))}
    if edit.get("style") or edit.get("new_style"):
        compiled.update({"edit_kind": "style", "style": edit.get("style", edit.get("new_style")),
                         "old_style": edit.get("old_style", {})})
    elif edit.get("new_polarity"):
        polarity = edit["new_polarity"]
        if polarity not in glyph["polarities"]:
            raise ValueError(f"unsupported edit polarity: {polarity}")
        compiled.update({"edit_kind": "relation", "new_polarity": polarity,
                         "new_type": glyph["polarities"][polarity]["legacy_type"],
                         "old_type": edit.get("old_type")})
    else:
        compiled.update({"edit_kind": "text", "old_text": edit.get("old_text"),
                         "text": edit.get("new_text", edit.get("text"))})
    return compiled


def main() -> int:
    started = time.monotonic()
    logger = RunLogger(STAGE)
    validation = read_json(WORK / "spec_validation.json")
    if not validation["pass"]:
        logger.record("compile_blocked", exit_code=2, details="repair extraction.json first")
        return 2
    extraction = read_json(WORK / "extraction.json")
    route = read_json(WORK / "route.json")["route"]
    glyph = read_json(SKILL_ROOT / "assets" / "glyph_map.json")
    records = extraction.get("records", [])
    entities, relations = [], []
    for record in records:
        if record["type"] == "entity":
            entities.append({"id": record["id"], "label": record["name"],
                             "kind": record.get("attributes", {}).get("kind", "entity"),
                             "confidence": record["confidence"], "source": record["evidence"],
                             "evidence_kind": record.get("evidence_kind", "direct"),
                             "uncertainty_status": record.get("uncertainty_status", "resolved"),
                             "human_confirmed": bool(record.get("human_confirmed", False))})
        elif record["type"] == "relation":
            polarity = record["relation"]["polarity"]
            relations.append({"id": record["id"], "source": record["relation"]["source"],
                              "target": record["relation"]["target"],
                              "type": glyph["polarities"][polarity]["legacy_type"],
                              "display_label": glyph["polarities"][polarity].get("label"),
                              "direction": glyph["polarities"][polarity]["direction"],
                              "confidence": record["confidence"], "evidence": record["evidence"],
                              "evidence_kind": record.get("evidence_kind", "direct"),
                              "uncertainty_status": record.get("uncertainty_status", "resolved"),
                              "human_confirmed": bool(record.get("human_confirmed", False))})
    write_json(WORK / "entities.draft.json", {"entities": entities})
    write_json(WORK / "relations.draft.json", {"relations": relations})
    figure = dict(extraction.get("figure", {}))
    figure["id"] = figure.get("id", read_json(WORK / "route.json")["default_figure_id"])
    figure["mode"] = "edit" if route == "C" else "generate"
    if route == "B":
        series = next((record for record in records if record["type"] == "data_series"), None)
        if not series:
            raise ValueError("route B requires one data_series record")
        attributes = series["attributes"]
        figure["kind"] = "chart"
        figure["chart"] = {"type": attributes.get("chart_type", "bar"),
                           "data_file": attributes["data_file"], "x": attributes["x"],
                           "y": attributes["y"], "series": attributes.get("series"),
                           "filters": attributes.get("filters", {})}
    elif route == "C":
        figure["kind"] = figure.get("kind", "mechanism")
        figure["base_svg"] = figure.get("base_svg", read_json(WORK / "route.json")["svg_sources"][0])
        figure["edits"] = [compile_edit(edit, glyph) for edit in extraction.get("edits", [])]
        figure["base_mapping"] = extraction.get("base_mapping", [])
    else:
        figure["kind"] = figure.get("kind", "mechanism")
        figure["entity_ids"] = [item["id"] for item in entities]
        figure["relation_ids"] = [item["id"] for item in relations]
    draft = {"preset": extraction.get("preset", "double_column"),
             "font_family": extraction.get("font_family", "DejaVu Sans"),
             "dpi": extraction.get("dpi", 300), "figures": [figure],
             "formats": extraction.get("formats"), "color_space": extraction.get("color_space", "RGB")}
    if "width_mm" in extraction:
        draft["width_mm"] = extraction["width_mm"]
    if "height_mm" in extraction:
        draft["height_mm"] = extraction["height_mm"]
    write_json(WORK / "figure_spec.draft.json", draft)
    run_stage("stage1_validate.py", logger)
    inherited = read_json(WORK / "uncertainties.stage1.json")
    inherited.extend(extraction.get("uncertainties", []))
    for record in records:
        status = record.get("uncertainty_status", "resolved")
        if status != "resolved":
            inherited.append({"element": record["id"], "reason": f"Extraction marked {status}; requires source or human review.",
                              "severity": "high" if status == "conflicted" else "medium",
                              "evidence": record.get("evidence", {})})
    write_json(WORK / "uncertainties.stage1.json", inherited)
    run_stage("stage2_spec.py", logger)
    finish(STAGE, logger, started, [WORK / "figure_spec.json"],
           {"route": route, "entities": len(entities), "relations": len(relations)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
