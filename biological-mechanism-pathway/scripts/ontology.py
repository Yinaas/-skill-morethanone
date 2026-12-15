#!/usr/bin/env python3
"""Single executable vocabulary for biological IR semantics and visual channels.

The registry constrains representation; it never supplies a biological assertion.
V2 relation identifiers remain valid. New V3 identifiers retain their specific
semantics through parent/qualifier metadata instead of being flattened.
"""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path
import re
import subprocess
from typing import Any

VERSION = "3.0.0"

ENTITY_TYPES: dict[str, dict[str, Any]] = {
    "protein": {"parent": "gene_product", "typography": "protein"},
    "gene": {"parent": "genetic_entity", "typography": "gene"},
    "rna": {"parent": "gene_product", "typography": "rna"},
    "small_molecule": {"parent": "chemical", "typography": "plain"},
    "ion": {"parent": "chemical", "typography": "plain"},
    "complex": {"parent": "multimer", "typography": "plain"},
    "family": {"parent": "entity_set", "typography": "plain"},
    "isoform": {"parent": "protein", "typography": "protein"},
    "modified_protein": {"parent": "protein", "typography": "protein"},
    "process": {"parent": "biological_process", "typography": "plain"},
    "cell": {"parent": "biological_entity", "typography": "plain"},
    "organelle": {"parent": "cellular_component", "typography": "plain"},
    "compartment": {"parent": "cellular_component", "typography": "plain"},
    "dna": {"parent": "genetic_entity", "typography": "gene"},
    "metabolite": {"parent": "chemical", "typography": "plain"},
    "receptor": {"parent": "protein", "typography": "protein"},
    "kinase": {"parent": "protein", "typography": "protein"},
    "transcription_factor": {"parent": "protein", "typography": "protein"},
    "cell_type": {"parent": "cell", "typography": "plain"},
    "other": {"parent": None, "typography": "plain"},
    "transporter": {"parent": "protein", "typography": "protein"},
    "lipid": {"parent": "chemical", "typography": "plain"},
    "peptide": {"parent": "gene_product", "typography": "plain"},
    "structure": {"parent": "biological_entity", "typography": "plain"},
    "phenotype": {"parent": "biological_process", "typography": "plain"},
    "unknown": {"parent": None, "typography": "plain"},
}

COMPARTMENTS = {
    "extracellular", "cytosol", "nucleus", "plasma_membrane", "membrane",
    "mitochondrion", "mitochondrial_matrix", "intermembrane_space",
    "inner_mitochondrial_membrane", "outer_mitochondrial_membrane",
    "endoplasmic_reticulum", "er_lumen", "er_membrane", "golgi",
    "golgi_lumen", "golgi_membrane", "lysosome", "lysosomal_lumen",
    "endosome", "endosomal_lumen", "peroxisome", "vacuole", "chloroplast",
    "cytoplasm", "nucleoplasm", "nuclear_membrane", "vesicle", "organelle", "tissue",
    "vesicle_lumen", "membrane_vesicle", "cell_wall", "other", "unknown",
}

# id: parent, default visual semantics, directedness. Colors are not evidence ranks.
_RELATIONS: dict[str, tuple[str | None, str, str, str, bool, str]] = {
    "activation": (None, "#1b9e77", "arrow", "solid", True, "activation"),
    "inhibition": (None, "#d95f02", "t-bar", "solid", True, "inhibition"),
    "binding": (None, "#333333", "none", "solid", False, "binding"),
    "association": (None, "#7570b3", "none", "solid", False, "association"),
    "phosphorylation": ("modification", "#0072B2", "arrow", "solid", True, "P"),
    "dephosphorylation": ("modification", "#56B4E9", "arrow", "solid", True, "deP"),
    "ubiquitination": ("modification", "#8e44ad", "arrow", "solid", True, "Ub"),
    "acetylation": ("modification", "#e6ab02", "arrow", "solid", True, "Ac"),
    "modification": (None, "#666666", "arrow", "dashed", True, "modification"),
    "recruitment": ("association", "#666666", "none", "dashed", False, "recruitment"),
    "translocation": (None, "#666666", "arrow", "solid", True, "translocation"),
    "transport": (None, "#666666", "arrow", "solid", True, "transport"),
    "expression": (None, "#1b9e77", "arrow", "solid", True, "expression"),
    "flow": (None, "#333333", "arrow", "solid", True, "flow"),
    "cleavage": ("modification", "#a6761d", "arrow", "solid", True, "cleavage"),
    "unknown": (None, "#777777", "question", "dotted", False, "?"),
    "uncertain": (None, "#777777", "question", "dotted", False, "?"),
    "deubiquitination": ("modification", "#CC79A7", "arrow", "solid", True, "deUb"),
    "deacetylation": ("modification", "#F0E442", "arrow", "solid", True, "deAc"),
    "methylation": ("modification", "#009E73", "arrow", "solid", True, "Me"),
    "demethylation": ("modification", "#56B4E9", "arrow", "solid", True, "deMe"),
    "sumoylation": ("modification", "#D55E00", "arrow", "solid", True, "SUMO"),
    "glycosylation": ("modification", "#0072B2", "arrow", "solid", True, "Gly"),
    "degradation": (None, "#D55E00", "arrow", "solid", True, "degradation"),
    "dissociation": ("association", "#7570B3", "arrow", "dashed", True, "dissociation"),
    "transcriptional_regulation": ("expression", "#1B9E77", "arrow", "solid", True, "transcriptional regulation"),
    "translation_regulation": ("expression", "#009E73", "arrow", "solid", True, "translation regulation"),
    "complex_formation": ("association", "#7570B3", "none", "solid", False, "complex formation"),
    "secretion": ("transport", "#666666", "arrow", "solid", True, "secretion"),
    "endocytosis": ("transport", "#666666", "arrow", "solid", True, "endocytosis"),
    "feedback_regulation": (None, "#E69F00", "arrow", "dashed", True, "feedback regulation"),
}
LEGACY_RELATIONS = ("activation", "inhibition", "binding", "association", "phosphorylation", "dephosphorylation", "ubiquitination", "acetylation", "modification", "recruitment", "translocation", "transport", "expression", "flow", "cleavage", "unknown", "uncertain")
RELATIONS = {
    key: {"id": key, "parent": parent, "color": color, "marker": marker,
          "line": line, "width": 2, "directed": directed, "label": label,
          "abbreviation": label if parent == "modification" else None}
    for key, (parent, color, marker, line, directed, label) in _RELATIONS.items()
}
DIRECTED_RELATIONS = {key for key, value in RELATIONS.items() if value["directed"]}
MODIFICATION_RELATIONS = {key for key, value in RELATIONS.items() if value["parent"] == "modification"} | {"modification"}
MEMBRANES = {
    "plasma_membrane", "membrane", "inner_mitochondrial_membrane",
    "outer_mitochondrial_membrane", "er_membrane", "golgi_membrane",
    "nuclear_membrane", "cell_wall",
}
NON_MEMBRANE_LAYOUT = {"mitochondrion", "endoplasmic_reticulum", "golgi"}

ENCODINGS = {
    "fill": {"value_type": "color", "applies_to": ["entity"]},
    "stroke": {"value_type": "color", "applies_to": ["entity", "edge"]},
    "stroke_width": {"value_type": "number", "applies_to": ["entity", "edge"]},
    "opacity": {"value_type": "number", "applies_to": ["entity", "edge"]},
    "size": {"value_type": "number", "applies_to": ["entity"]},
    "shape": {"value_type": "shape", "applies_to": ["entity"]},
    "label": {"value_type": "text", "applies_to": ["entity", "edge"]},
    "marker": {"value_type": "marker", "applies_to": ["edge"]},
    "line_style": {"value_type": "line_style", "applies_to": ["edge"]},
}
ENCODING_ALIASES = {"color": "fill", "line": "line_style", "dash": "line_style"}
LINE_STYLES = {"solid": None, "dotted": "1 4", "dashed": "6 4"}
MARKERS = {"none", "arrow", "t-bar", "tbar", "bar", "circle", "dot", "question", "diamond"}
MISSING_POLICIES = {"default", "omit", "gray", "hatch", "error", "neutral", "hatched", "omit_encoding", "unknown"}
MISSING_ALIASES = {"default": "gray", "neutral": "gray", "gray": "gray", "hatched": "hatch", "hatch": "hatch", "omit_encoding": "omit", "omit": "omit", "unknown": "hatch", "error": "error"}


def canonical_encoding(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    key = value.strip().lower()
    return ENCODING_ALIASES.get(key, key)


def relation_style(relation: str, evidence: str = "direct", modifier: Any = None,
                   style: dict[str, Any] | None = None) -> dict[str, Any]:
    if relation not in RELATIONS:
        raise ValueError(f"Unknown relation: {relation}")
    result = dict(RELATIONS[relation])
    # Visual overrides are presentation only and never change the relation ID.
    override = ((style or {}).get("relations") or {}).get(relation, {})
    for key in ("color", "marker", "line", "width", "label", "abbreviation", "directed_marker"):
        if key in override:
            result[key] = override[key]
    if relation == "recruitment" and isinstance(modifier, dict) and modifier.get("direction") == "source_to_target":
        result["marker"] = result.get("directed_marker", "arrow")
        result["direction_evidence"] = "modifier.direction=source_to_target"
    relation_dash = LINE_STYLES.get(result.get("line", "solid"), "INVALID")
    if relation_dash == "INVALID":
        raise ValueError(f"Unsupported line style for {relation}")
    evidence_dash = ((style or {}).get("evidence") or {}).get(evidence, {"direct": None, "indirect": "6 4", "uncertain": "1 4"}.get(evidence, "INVALID"))
    if evidence_dash == "INVALID":
        raise ValueError(f"Unsupported evidence state: {evidence}")
    result.update({"relation_dash": relation_dash, "evidence_dash": evidence_dash,
                   "dash": evidence_dash if evidence != "direct" else relation_dash})
    return result


def edge_directed(edge: dict[str, Any]) -> bool:
    relation = edge.get("relation")
    if relation not in RELATIONS:
        return False
    if relation == "recruitment":
        return isinstance(edge.get("modifier"), dict) and edge["modifier"].get("direction") == "source_to_target"
    return bool(RELATIONS[relation]["directed"])


def ancestor_ids(relation: str) -> list[str]:
    result = []
    seen = set()
    current = RELATIONS.get(relation, {}).get("parent")
    while current and current not in seen:
        result.append(current)
        seen.add(current)
        current = RELATIONS.get(current, {}).get("parent")
    return result


def normalize_species(value: Any, default: Any = None) -> dict[str, Any]:
    raw = value if value is not None else default
    if isinstance(raw, str):
        return {"scientific_name": raw.strip() or None, "common_name": None, "taxon_id": None}
    if isinstance(raw, dict):
        taxon = raw.get("taxon_id")
        if isinstance(taxon, float) and taxon.is_integer():
            taxon = int(taxon)
        return {"scientific_name": raw.get("scientific_name"), "common_name": raw.get("common_name"), "taxon_id": taxon}
    return {"scientific_name": None, "common_name": None, "taxon_id": None}


def mapping_errors(mapping: Any, owner: str) -> list[str]:
    errors: list[str] = []
    if not isinstance(mapping, dict):
        return [f"{owner}: mapping must be an object"]
    channel = canonical_encoding(mapping.get("encoding"))
    if channel not in ENCODINGS:
        return [f"{owner}: unsupported encoding {mapping.get('encoding')!r}"]
    if not isinstance(mapping.get("id"), str) or not mapping.get("id"):
        errors.append(f"{owner}: mapping id must be nonempty")
    if not mapping.get("evidence_refs") and not mapping.get("source_ref"):
        errors.append(f"{owner}: evidence_refs/source_ref required")
    if mapping.get("normalized") is not None and (not isinstance(mapping["normalized"], (int, float)) or isinstance(mapping["normalized"], bool) or not math.isfinite(mapping["normalized"]) or not 0 <= mapping["normalized"] <= 1):
        errors.append(f"{owner}: normalized must be finite and in [0,1]")
    if mapping.get("missing_value") not in MISSING_POLICIES:
        errors.append(f"{owner}: missing_value must be one of {sorted(MISSING_POLICIES)}")
    if channel == "opacity" and isinstance(mapping.get("value"), (int, float)) and not isinstance(mapping.get("value"), bool) and not 0 <= mapping["value"] <= 1:
        errors.append(f"{owner}: opacity must be in [0,1]")
    if channel == "stroke_width" and isinstance(mapping.get("value"), (int, float)) and not isinstance(mapping.get("value"), bool) and mapping["value"] <= 0:
        errors.append(f"{owner}: stroke_width must be positive")
    if channel == "line_style" and "value" in mapping and mapping.get("value") not in LINE_STYLES:
        errors.append(f"{owner}: line_style must be solid/dashed/dotted")
    if channel == "marker" and "value" in mapping and mapping.get("value") not in MARKERS:
        errors.append(f"{owner}: unsupported marker")
    return errors


def semantic_errors(spec: dict[str, Any]) -> list[str]:
    """Structural semantic checks; no biological truth is inferred here."""
    errors: list[str] = []
    entities = spec.get("entities", [])
    ids = set()
    for index, entity in enumerate(entities if isinstance(entities, list) else []):
        if not isinstance(entity, dict):
            errors.append(f"entities[{index}] must be an object")
            continue
        eid = entity.get("id")
        if not isinstance(eid, str) or not eid or eid in ids:
            errors.append(f"entities[{index}]: missing/duplicate id")
        ids.add(eid)
        kind = entity.get("entity_type", entity.get("kind"))
        if kind not in ENTITY_TYPES:
            errors.append(f"entity {eid}: unsupported entity_type/kind {kind!r}")
        species = normalize_species(entity.get("species"), spec.get("species"))
        taxon = species.get("taxon_id")
        if taxon is not None and (not isinstance(taxon, int) or isinstance(taxon, bool) or taxon <= 0):
            errors.append(f"entity {eid}: taxon_id must be a positive integer")
        for key in ("aliases", "evidence_refs"):
            if key in entity and (not isinstance(entity[key], list) or not all(isinstance(item, str) and item for item in entity[key])):
                errors.append(f"entity {eid}: {key} must be a string array")
        for map_index, mapping in enumerate(entity.get("data_mappings", [])):
            errors.extend(mapping_errors(mapping, f"entity {eid} mapping {map_index}"))
    for index, edge in enumerate(spec.get("edges", [])):
        if not isinstance(edge, dict):
            errors.append(f"edges[{index}] must be an object")
            continue
        relation = edge.get("relation")
        if relation not in RELATIONS:
            errors.append(f"edge {edge.get('id')}: unsupported relation {relation!r}")
        if edge.get("source") not in ids or edge.get("target") not in ids:
            errors.append(f"edge {edge.get('id')}: unresolved endpoint")
        if not edge.get("evidence_refs") and not edge.get("source_ref"):
            errors.append(f"edge {edge.get('id')}: evidence_refs/source_ref required")
        for key in ("causal", "negated"):
            if key in edge and not isinstance(edge[key], bool):
                errors.append(f"edge {edge.get('id')}: {key} must be boolean")
        for key in ("condition", "scope", "polarity", "target_scope"):
            if key in edge and edge[key] is not None and not isinstance(edge[key], str):
                errors.append(f"edge {edge.get('id')}: {key} must be string or null")
    for mapping in spec.get("data_mappings", []):
        errors.extend(mapping_errors(mapping, "data mapping"))
        if isinstance(mapping, dict):
            channel = canonical_encoding(mapping.get("encoding"))
            target_kind = "edge" if mapping.get("edge_id") is not None else "entity"
            if channel in ENCODINGS and target_kind not in ENCODINGS[channel]["applies_to"]:
                errors.append(f"data mapping {mapping.get('id')}: {channel} does not apply to {target_kind}")
            policy = MISSING_ALIASES.get(mapping.get("missing_value", "unknown"))
            if policy == "gray" and channel not in {"fill", "stroke"}:
                errors.append(f"data mapping {mapping.get('id')}: gray is only meaningful for fill/stroke; use hatch, omit, or error")
    return errors


def schema_validation_errors(spec: Any, schema_path: Path) -> list[str]:
    try:
        import jsonschema  # type: ignore
    except ImportError:
        return ["JSON Schema validation unavailable: install jsonschema; structural checks remain pending"]
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        validator = jsonschema.Draft202012Validator(schema)
        return [f"{list(error.absolute_path)}: {error.message}" for error in sorted(validator.iter_errors(spec), key=lambda item: list(item.absolute_path))]
    except Exception as exc:
        return [f"JSON Schema validation could not run: {type(exc).__name__}: {exc}"]


def _source_path(root: Path, relative: Any) -> Path:
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        raise ValueError("source locator.file must be a relative nonempty path")
    root = root.resolve()
    path = (root / relative).resolve()
    if root not in path.parents or not path.is_file() or path.is_symlink():
        raise ValueError(f"source is not a regular file below input root: {relative}")
    return path


def _read_table(path: Path, sheet: str | None = None) -> tuple[list[str], list[dict[str, Any]]]:
    suffix = path.suffix.lower()
    if suffix in {".csv", ".tsv", ".tab"}:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle, delimiter="," if suffix == ".csv" else "\t"))
        if not rows:
            raise ValueError("empty source table")
        headers = [item.strip() for item in rows[0]]
        if not headers or any(not item for item in headers) or len(set(headers)) != len(headers):
            raise ValueError(f"empty or duplicate source table headers: {headers}")
        result = []
        for row_number, values in enumerate(rows[1:], 2):
            values += [None] * (len(headers) - len(values))
            result.append({"row": row_number, "values": dict(zip(headers, values)), "cells": {name: f"{chr(65 + index)}{row_number}" for index, name in enumerate(headers)}})
        return headers, result
    if suffix == ".xlsx":
        try:
            import openpyxl  # type: ignore
        except ImportError as exc:
            raise ValueError("XLSX source verification requires openpyxl") from exc
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            worksheet = workbook[sheet] if sheet else workbook.active
            matrix = list(worksheet.iter_rows(values_only=True))
            if not matrix:
                raise ValueError("empty worksheet")
            headers = [str(item).strip() if item is not None else "" for item in matrix[0]]
            if not headers or any(not item for item in headers) or len(set(headers)) != len(headers):
                raise ValueError(f"empty or duplicate XLSX headers: {headers}")
            result = []
            for row_number, values in enumerate(matrix[1:], 2):
                values = list(values) + [None] * (len(headers) - len(values))
                result.append({"row": row_number, "values": dict(zip(headers, values)), "cells": {name: f"{chr(65 + index)}{row_number}" for index, name in enumerate(headers)}})
            return headers, result
        finally:
            workbook.close()
    raise ValueError(f"unsupported mechanism data table: {path.suffix}")


def _values_equal(actual: Any, expected: Any) -> bool:
    if actual is None or expected is None:
        return actual is expected
    try:
        if isinstance(actual, (int, float)) or isinstance(expected, (int, float)):
            return math.isclose(float(actual), float(expected), rel_tol=1e-12, abs_tol=1e-12)
    except (TypeError, ValueError):
        pass
    return str(actual) == str(expected)


def source_bound_errors(spec: dict[str, Any], input_root: Path) -> list[str]:
    """Verify real source bytes, locator-specific statements, and mapped cells.

    This deterministic check establishes read-back fidelity only. Scientific
    interpretation remains the independent reviewer obligation.
    """
    errors: list[str] = []
    sources = {item.get("source_id", item.get("id")): item for item in spec.get("sources", []) if isinstance(item, dict)}
    cache: dict[Path, tuple[list[str], list[dict[str, Any]]]] = {}
    verified_refs: dict[str, tuple[Path, dict[str, Any]]] = {}
    for item in spec.get("evidence_ledger", []):
        key = item.get("key") if isinstance(item, dict) else None
        try:
            source = sources.get(item.get("source"), {})
            relative = item.get("locator", {}).get("file") or source.get("locator", {}).get("file")
            path = _source_path(input_root, relative)
            import hashlib
            if hashlib.sha256(path.read_bytes()).hexdigest() != str(item.get("sha256", "")).lower():
                raise ValueError("source SHA-256 differs from evidence ledger")
            statement = item.get("statement")
            if not isinstance(statement, str) or not statement.strip():
                raise ValueError("empty evidence statement")
            if path.suffix.lower() == ".pdf":
                locator = item.get("locator", {})
                page = locator.get("page")
                command = ["pdftotext"]
                if isinstance(page, int) and page > 0:
                    command += ["-f", str(page), "-l", str(page)]
                command += ["-layout", str(path), "-"]
                completed = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False)
                if completed.returncode != 0:
                    raise ValueError(f"pdftotext failed: {completed.stderr.decode('utf-8', errors='replace')[-200:]}")
                text = completed.stdout.decode("utf-8", errors="strict")
                if statement not in text:
                    raise ValueError(f"statement is absent from requested PDF page {page or 'all'}")
            elif path.suffix.lower() in {".txt", ".text", ".md", ".markdown", ".csv", ".tsv", ".tab", ".json", ".svg"}:
                text = path.read_text(encoding="utf-8-sig")
                if statement not in text:
                    raise ValueError("statement is not an exact source-file substring")
                locator = item.get("locator", {})
                selected = locator.get("lines", locator.get("line"))
                if selected is not None:
                    lines = text.splitlines(keepends=True)
                    numbers = selected if isinstance(selected, list) else [selected]
                    if not all(isinstance(number, int) and 1 <= number <= len(lines) for number in numbers):
                        raise ValueError("locator line(s) are outside the source")
                    if statement not in "".join(lines[number - 1] for number in numbers):
                        raise ValueError("statement is absent from its declared line locator")
            verified_refs[key] = (path, item)
        except Exception as exc:
            errors.append(f"evidence {key}: {exc}")
    entities = {item.get("id"): item for item in spec.get("entities", []) if isinstance(item, dict)}
    edges = {item.get("id"): item for item in spec.get("edges", []) if isinstance(item, dict)}
    for mapping in spec.get("data_mappings", []):
        mid = mapping.get("id")
        target_id = mapping.get("entity_id", mapping.get("edge_id"))
        target = entities.get(target_id, edges.get(target_id, {}))
        refs = mapping.get("evidence_refs") or ([mapping["evidence_ref"]] if mapping.get("evidence_ref") else [])
        table_refs = []
        for ref in refs:
            if ref not in verified_refs:
                continue
            path, item = verified_refs[ref]
            if path.suffix.lower() in {".csv", ".tsv", ".tab", ".xlsx"}:
                table_refs.append((ref, path, item))
        if not table_refs:
            errors.append(f"data mapping {mid}: no hash-verified CSV/TSV/XLSX evidence")
            continue
        matched = False
        for ref, path, item in table_refs:
            try:
                if path not in cache:
                    cache[path] = _read_table(path, item.get("locator", {}).get("sheet"))
                headers, rows = cache[path]
                column = mapping.get("column")
                if column not in headers:
                    raise ValueError(f"mapped column {column!r} is absent; actual headers {headers}")
                candidates = []
                target_names = {str(value) for value in [target_id, target.get("label"), target.get("canonical_name"), target.get("original_label"), *(target.get("aliases") or [])] if value is not None}
                if "entity_id" in headers and target_names & {str(row["values"].get("entity_id")) for row in rows}:
                    candidates = [row for row in rows if str(row["values"].get("entity_id")) in target_names]
                elif "edge_id" in headers:
                    candidates = [row for row in rows if str(row["values"].get("edge_id")) == str(target_id)]
                explicit = mapping.get("source_cells", {}).get(target_id) if isinstance(mapping.get("source_cells"), dict) else mapping.get("source_cell")
                if explicit:
                    candidates = [row for row in rows if row["cells"].get(column) == explicit]
                if len(candidates) != 1:
                    raise ValueError("source row must be unique via entity_id/edge_id or explicit source_cell(s)")
                row = candidates[0]
                locator = item.get("locator", {})
                declared_row = locator.get("source_row", locator.get("row", locator.get("line")))
                if declared_row is not None and declared_row != row["row"]:
                    raise ValueError(f"cited locator row {declared_row!r} does not match the actual mapped source row {row['row']}")
                declared_lines = locator.get("lines")
                if declared_lines is not None and row["row"] not in (declared_lines if isinstance(declared_lines, list) else [declared_lines]):
                    raise ValueError(f"cited locator lines {declared_lines!r} exclude actual mapped source row {row['row']}")
                declared_cell = locator.get("data_cell", locator.get("cell"))
                if isinstance(declared_cell, dict):
                    if declared_cell.get("row") is not None and declared_cell["row"] != row["row"]:
                        raise ValueError(f"structured data_cell row {declared_cell['row']!r} does not match mapped row {row['row']}")
                    declared_column = declared_cell.get("column")
                    if declared_column is not None and declared_column not in {column, row["cells"].get(column)}:
                        raise ValueError(f"structured data_cell column {declared_column!r} does not match mapped column {column!r}")
                    declared_entity = declared_cell.get("entity_id", declared_cell.get("edge_id"))
                    if declared_entity is not None and str(declared_entity) not in target_names:
                        raise ValueError(f"structured data_cell target {declared_entity!r} does not match {target_id!r}")
                    if declared_cell.get("cell") is not None and declared_cell["cell"] != row["cells"].get(column):
                        raise ValueError(f"structured data_cell address {declared_cell['cell']!r} does not match {row['cells'].get(column)}")
                elif declared_cell is not None and declared_cell != row["cells"].get(column):
                    raise ValueError(f"cited cell {declared_cell!r} does not match mapped cell {row['cells'].get(column)}")
                expected = target.get("data", {}).get(column)
                actual = row["values"].get(column)
                if expected is None and actual == "":
                    actual = None
                if not _values_equal(actual, expected):
                    raise ValueError(f"cell {row['cells'].get(column)} value {actual!r} != IR value {expected!r}")
                units_column = "units" if "units" in headers else "unit" if "unit" in headers else None
                if mapping.get("units") is not None and units_column and not _values_equal(row["values"].get(units_column), mapping["units"]):
                    raise ValueError(f"source units {row['values'].get(units_column)!r} != mapping units {mapping['units']!r}")
                matched = True
                break
            except Exception as exc:
                errors.append(f"data mapping {mid} evidence {ref}: {exc}")
        if not matched:
            errors.append(f"data mapping {mid}: no referenced source cell matched the IR value")
    return errors
