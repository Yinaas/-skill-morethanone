#!/usr/bin/env python3
"""Create editable, source-bound scientific charts and actual-artist readback.

Input chart_spec.json describes only mappings and presentation. Numeric values are
always loaded from ingest.py's data.json. The renderer writes SVG with live text,
PDF/PNG previews, figure_spec.json, source_data.json, mapping.json, and
render_state.json. See assets/examples/chart_spec.json for the public toy example.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import sys
import textwrap
from pathlib import Path
from typing import Any, Dict, List, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D

from common import (SCHEMA_VERSION, atomic_write_json, cell_value, dataset_by_id,
                    load_json, row_by_number, source_for_cell)
from style import load_style, rc_parameters, resolve_fonts


def numeric(value: Any, locator: str) -> float:
    if value is None or isinstance(value, bool):
        raise ValueError(f"Missing/non-numeric value at {locator}: {value!r}")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Non-numeric value at {locator}: {value!r}") from exc
    if not math.isfinite(result):
        raise ValueError(f"Non-finite value at {locator}: {value!r}")
    return result


def transformed(value: float, series: Dict[str, Any]) -> float:
    transform = series.get("transform", {})
    return value * float(transform.get("scale", 1.0)) + float(transform.get("offset", 0.0))


def add_element(mapping: Dict[str, Any], element: Dict[str, Any]) -> None:
    if element["element_id"] in mapping["by_element"]:
        raise ValueError(f"Duplicate element id {element['element_id']}")
    mapping["elements"].append(element)
    mapping["by_element"][element["element_id"]] = {"mapping_index": len(mapping["elements"]) - 1}
    sources = element.get("sources", [])
    for source in sources:
        key = "::".join(str(source.get(k, "")) for k in ("path", "table", "row", "column"))
        mapping["by_source"].setdefault(key, []).append(element["element_id"])


def collect_text(spec: Dict[str, Any]) -> str:
    values: List[str] = []
    def visit(value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key in {"label", "title", "xlabel", "ylabel", "text", "caption", "unit", "x_unit", "y_unit"} and isinstance(item, str):
                    values.append(item)
                elif isinstance(item, (dict, list)):
                    visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)
    visit(spec)
    return "\n".join(values)


def bbox_list(bbox: Any) -> List[float]:
    return [float(bbox.x0), float(bbox.y0), float(bbox.x1), float(bbox.y1)]


def overlap_area(first: List[float], second: List[float]) -> float:
    return max(0.0, min(first[2], second[2]) - max(first[0], second[0])) * max(0.0, min(first[3], second[3]) - max(first[1], second[1]))


def text_layout(fig: plt.Figure) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    renderer = fig.canvas.get_renderer()
    records = []
    for text in fig.findobj(matplotlib.text.Text):
        content = text.get_text()
        if not content or not text.get_visible():
            continue
        box = bbox_list(text.get_window_extent(renderer=renderer))
        gid = text.get_gid()
        record = {"gid": gid, "text": content, "bbox_display": box}
        records.append(record)
    overlaps = []
    for i, first in enumerate(records):
        for second in records[i + 1:]:
            if first["gid"] and second["gid"] and first["gid"].split(":")[0] == second["gid"].split(":")[0] == "tick":
                continue
            area = overlap_area(first["bbox_display"], second["bbox_display"])
            if area > 4.0:
                overlaps.append({"first": first["text"], "second": second["text"], "area_px2": area,
                                 "first_gid": first["gid"], "second_gid": second["gid"]})
    return records, [{"type": "text_overlap", **item} for item in overlaps]


def error_readback(errorbar: Any) -> Dict[str, List[float]]:
    lows, highs = [], []
    if errorbar is None:
        return {"low": lows, "high": highs}
    for collection in errorbar[2]:
        segments = collection.get_segments()
        for segment in segments:
            if len(segment) >= 2 and abs(segment[0][0] - segment[1][0]) < 1e-10:
                lows.append(float(min(segment[0][1], segment[1][1])))
                highs.append(float(max(segment[0][1], segment[1][1])))
    return {"low": lows, "high": highs}


def prepare_xy(data: Dict[str, Any], panel: Dict[str, Any], series: Dict[str, Any]) -> Tuple[List[Any], List[float], List[int], str, str]:
    dataset_id = panel["dataset"]
    rows = series.get("rows", panel.get("rows"))
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"Panel {panel['id']} series {series.get('id')} needs a non-empty rows list")
    x_column = series.get("x_column", panel.get("x", {}).get("column"))
    if not x_column:
        raise ValueError(f"Panel {panel['id']} requires x.column or series.x_column")
    x_values, y_values = [], []
    for row in rows:
        x_values.append(cell_value(data, dataset_id, x_column, int(row)))
        y_values.append(numeric(cell_value(data, dataset_id, series["column"], int(row)),
                                f"{dataset_id}!{series['column']}@{row}"))
    return x_values, y_values, [int(row) for row in rows], x_column, series["column"]


def draw_xy(fig: plt.Figure, ax: plt.Axes, data: Dict[str, Any], panel: Dict[str, Any], mapping: Dict[str, Any], palette: List[str]) -> Dict[str, Any]:
    chart_type = panel["type"]
    panel_id = panel["id"]
    all_x: List[Any] = []
    series_cache = []
    for series in panel.get("series", []):
        x_values, y_values, rows, x_column, y_column = prepare_xy(data, panel, series)
        series_cache.append((series, x_values, y_values, rows, x_column, y_column))
        all_x.append(x_values)
    categorical = chart_type == "bar" or any(not isinstance(value, (int, float)) or isinstance(value, bool) for values in all_x for value in values)
    categories: List[Any] = []
    if categorical:
        categories = list(dict.fromkeys(str(value) for values in all_x for value in values))
        if any([str(value) for value in values] != categories for values in all_x):
            raise ValueError(f"Panel {panel_id}: categorical bar/line series must use identical x categories in identical order")
    x_ticks = categories if categorical else None
    state: Dict[str, Any] = {"elements": [], "categorical": categorical, "raw_tick_values": x_ticks}
    legend_handles, legend_labels, legend_ids = [], [], []
    for series_index, (series, x_values, raw_y, rows, x_column, y_column) in enumerate(series_cache):
        sid = str(series.get("id", f"series_{series_index + 1}"))
        label = str(series.get("label", y_column))
        color = series.get("color", palette[series_index % len(palette)])
        y_values = [transformed(value, series) for value in raw_y]
        if categorical:
            positions = list(range(len(categories)))
            if chart_type == "bar":
                count = len(series_cache)
                width = float(panel.get("bar_width", 0.8 / count))
                positions = [value + (series_index - (count - 1) / 2) * width for value in positions]
        else:
            positions = [numeric(value, f"{panel['dataset']}!{x_column}@{row}") for value, row in zip(x_values, rows)]
        errors = None
        if series.get("error_column"):
            errors = [numeric(cell_value(data, panel["dataset"], series["error_column"], row),
                              f"{panel['dataset']}!{series['error_column']}@{row}") for row in rows]
            if any(value < 0 for value in errors):
                raise ValueError(f"Panel {panel_id}, series {sid}: negative error-bar magnitude")
        if chart_type == "bar":
            bars = ax.bar(positions, y_values, width=width, color=color, alpha=series.get("alpha", 0.9), label=label)
            handle = bars
            for index, patch in enumerate(bars.patches):
                gid = f"{panel_id}:{sid}:bar:{index}"
                patch.set_gid(gid)
            errorbar = ax.errorbar(positions, y_values, yerr=errors, fmt="none", ecolor=color, capsize=3, linewidth=0.8) if errors is not None else None
        elif chart_type == "line":
            errorbar = ax.errorbar(positions, y_values, yerr=errors, fmt=series.get("marker", "o-"), color=color,
                                   label=label, capsize=3, markersize=series.get("marker_size", 4)) if errors is not None else None
            if errorbar is None:
                handle = ax.plot(positions, y_values, series.get("marker", "o-"), color=color, label=label,
                                 markersize=series.get("marker_size", 4))[0]
            else:
                handle = errorbar[0]
        elif chart_type == "scatter":
            handle = ax.scatter(positions, y_values, color=color, label=label, s=series.get("size", 28), alpha=series.get("alpha", 0.9))
            errorbar = ax.errorbar(positions, y_values, yerr=errors, fmt="none", ecolor=color, capsize=3, linewidth=0.8) if errors is not None else None
        else:
            raise ValueError(f"Unsupported xy chart type {chart_type}")
        if chart_type == "bar":
            observed = [float(patch.get_height()) for patch in bars.patches]
            observed_x = [float(patch.get_x() + patch.get_width() / 2) for patch in bars.patches]
            element_kind = "bar"
        elif chart_type == "line":
            observed = [float(value) for value in handle.get_ydata()]
            observed_x = [float(value) for value in handle.get_xdata()]
            element_kind = "point"
        else:
            observed = [float(value) for value in handle.get_offsets()[:, 1]]
            observed_x = [float(value) for value in handle.get_offsets()[:, 0]]
            element_kind = "point"
        if hasattr(handle, "set_gid"):
            handle.set_gid(f"{panel_id}:{sid}:series")
        state["elements"].append({"series_id": sid, "kind": element_kind, "observed_values": observed,
                                  "observed_x": observed_x, "observed_error": error_readback(errorbar), "rows": rows})
        for index, (row, x_raw, y_raw, y_drawn) in enumerate(zip(rows, x_values, raw_y, y_values)):
            gid = f"{panel_id}:{sid}:value:{index}"
            add_element(mapping, {"element_id": gid, "panel": panel_id, "series_id": sid, "series_label": label,
                                  "role": "y_value", "observed_index": index, "transform": series.get("transform", {}),
                                  "sources": [source_for_cell(data, panel["dataset"], y_column, row)], "source_value": y_raw})
            x_gid = f"{panel_id}:{sid}:x:{index}"
            add_element(mapping, {"element_id": x_gid, "panel": panel_id, "series_id": sid, "series_label": label,
                                  "role": "x_value", "observed_index": index, "sources": [source_for_cell(data, panel["dataset"], x_column, row)],
                                  "source_value": x_raw, "display_position": positions[index]})
            if errors is not None:
                add_element(mapping, {"element_id": f"{panel_id}:{sid}:error:{index}", "panel": panel_id, "series_id": sid,
                                      "role": "error_magnitude", "observed_index": index, "sources": [source_for_cell(data, panel["dataset"], series["error_column"], row)],
                                      "source_value": errors[index], "definition": series.get("error_definition"),
                                      "definition_source": series.get("error_definition_source")})
        legend_handles.append(handle)
        legend_labels.append(label)
        legend_ids.append(sid)
    if categorical:
        positions = range(len(categories))
        wrap = int(panel.get("x_tick_wrap", 0))
        labels = ["\n".join(textwrap.wrap(str(value), wrap)) if wrap else str(value) for value in categories]
        ax.set_xticks(list(positions), labels, rotation=panel.get("x_tick_rotation", 0), ha=panel.get("x_tick_ha", "center"))
    if panel.get("legend", True):
        legend = ax.legend(legend_handles, legend_labels, loc=panel.get("legend_location", "best"))
        for text, sid in zip(legend.get_texts(), legend_ids):
            text.set_gid(f"legend:{panel_id}:{sid}")
        state["legend"] = [{"text": text.get_text(), "gid": text.get_gid()} for text in legend.get_texts()]
    else:
        state["legend"] = []
    state["legend_expected"] = [{"series_id": sid, "label": label} for sid, label in zip(legend_ids, legend_labels)]
    return state


def draw_box(ax: plt.Axes, data: Dict[str, Any], panel: Dict[str, Any], mapping: Dict[str, Any], palette: List[str]) -> Dict[str, Any]:
    state = {"elements": [], "legend": [], "legend_expected": [], "raw_tick_values": []}
    labels, all_values = [], []
    for index, series in enumerate(panel.get("series", [])):
        rows = [int(row) for row in series["rows"]]
        values = [numeric(cell_value(data, panel["dataset"], series["column"], row), f"{series['column']}@{row}") for row in rows]
        label = str(series.get("label", series["column"]))
        labels.append(label)
        all_values.append(values)
        artists = ax.boxplot(values, positions=[index + 1], widths=series.get("width", 0.6), patch_artist=True,
                             boxprops={"facecolor": series.get("color", palette[index % len(palette)]), "alpha": 0.6},
                             medianprops={"color": "black"}, showfliers=series.get("showfliers", True))
        for group, items in artists.items():
            for item_index, artist in enumerate(items):
                artist.set_gid(f"{panel['id']}:{series.get('id', index)}:{group}:{item_index}")
        observed = {"median": [float(value) for line in artists["medians"] for value in line.get_ydata()],
                    "box_path": [list(map(float, point)) for box in artists["boxes"] for point in box.get_path().vertices]}
        state["elements"].append({"series_id": str(series.get("id", index)), "kind": "box", "rows": rows,
                                  "source_values": values, "observed_box": observed})
        refs = [source_for_cell(data, panel["dataset"], series["column"], row) for row in rows]
        add_element(mapping, {"element_id": f"{panel['id']}:{series.get('id', index)}:box", "panel": panel["id"],
                              "series_id": str(series.get("id", index)), "series_label": label, "role": "boxplot",
                              "sources": refs, "source_values": values,
                              "transformation": "matplotlib boxplot: median, linear percentile quartiles, 1.5*IQR whiskers"})
    ax.set_xticks(range(1, len(labels) + 1), labels)
    state["raw_tick_values"] = labels
    return state


def draw_heatmap(ax: plt.Axes, data: Dict[str, Any], panel: Dict[str, Any], mapping: Dict[str, Any], fig: plt.Figure) -> Dict[str, Any]:
    rows = [int(row) for row in panel["rows"]]
    columns = panel["matrix_columns"]
    matrix = [[numeric(cell_value(data, panel["dataset"], column, row), f"{column}@{row}") for column in columns] for row in rows]
    x_edges = np.arange(len(columns) + 1, dtype=float) - 0.5
    y_edges = np.arange(len(rows) + 1, dtype=float) - 0.5
    image = ax.pcolormesh(x_edges, y_edges, matrix, cmap=panel.get("cmap", "viridis"),
                          vmin=panel.get("vmin"), vmax=panel.get("vmax"))
    ax.set_aspect(panel.get("aspect", "auto"))
    if panel.get("origin", "upper") == "upper":
        ax.invert_yaxis()
    image.set_gid(f"{panel['id']}:heatmap")
    row_labels = [str(cell_value(data, panel["dataset"], panel["row_label_column"], row)) if panel.get("row_label_column") else str(row) for row in rows]
    ax.set_xticks(range(len(columns)), panel.get("column_labels", columns), rotation=panel.get("x_tick_rotation", 0))
    ax.set_yticks(range(len(rows)), row_labels)
    if panel.get("show_values", False):
        for i in range(len(rows)):
            for j in range(len(columns)):
                text = ax.text(j, i, panel.get("value_format", "{:.3g}").format(matrix[i][j]), ha="center", va="center")
                text.set_gid(f"{panel['id']}:cell_label:{i}:{j}")
    for i, row in enumerate(rows):
        for j, column in enumerate(columns):
            add_element(mapping, {"element_id": f"{panel['id']}:cell:{i}:{j}", "panel": panel["id"], "role": "heatmap_cell",
                                  "matrix_index": [i, j], "sources": [source_for_cell(data, panel["dataset"], column, row)],
                                  "source_value": matrix[i][j]})
    colorbar = fig.colorbar(image, ax=ax)
    if getattr(colorbar, "solids", None) is not None:
        colorbar.solids.set_rasterized(False)
    if panel.get("colorbar_label"):
        colorbar.set_label(panel["colorbar_label"])
    return {"elements": [{"kind": "heatmap", "observed_values": np.asarray(image.get_array()).reshape(len(rows), len(columns)).tolist()}],
            "legend": [], "legend_expected": [], "raw_tick_values": row_labels}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True)
    parser.add_argument("--spec", required=True)
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--basename", default="figure")
    args = parser.parse_args()
    data, spec = load_json(args.data), load_json(args.spec)
    output, work = Path(args.output), Path(args.work)
    output.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    if not spec.get("panels"):
        raise ValueError("chart_spec must contain at least one panel")
    figure_spec = spec.get("figure", {})
    dpi = int(figure_spec.get("dpi", 300))
    if dpi < 300:
        raise ValueError("Export dpi must be at least 300")
    style = load_style(figure_spec.get("style", "default"), figure_spec.get("style_overrides"))
    language = figure_spec.get("language", style.get("language", "auto"))
    font_report = resolve_fonts(language, collect_text(spec))
    plt.rcParams.update(rc_parameters(style, font_report, dpi))
    width = float(figure_spec.get("width_mm", 180)) / 25.4
    height = float(figure_spec.get("height_mm", 110)) / 25.4
    ncols = int(figure_spec.get("ncols", min(2, len(spec["panels"]))))
    nrows = int(math.ceil(len(spec["panels"]) / ncols))
    fig, axes = plt.subplots(nrows, ncols, figsize=(width, height), squeeze=False,
                             layout="constrained", facecolor=figure_spec.get("background", style.get("background", "white")))
    mapping: Dict[str, Any] = {"schema_version": SCHEMA_VERSION, "kind": "source_bound_chart", "case_id": data.get("case_id"),
                               "elements": [], "by_element": {}, "by_source": {}, "panels": [], "font": font_report,
                               "export": {"dpi": dpi, "svg_fonttype": "none", "pdf_fonttype": 42,
                                          "color_mode": "RGB", "transparent": bool(style.get("transparent", False))}}
    render_state: Dict[str, Any] = {"schema_version": SCHEMA_VERSION, "panels": {}, "layout_warnings": []}
    used_datasets = set()
    for index, panel in enumerate(spec["panels"]):
        if not panel.get("id") or not panel.get("type") or not panel.get("dataset"):
            raise ValueError("Every panel needs id, type, and dataset")
        if panel["id"] in render_state["panels"]:
            raise ValueError(f"Duplicate panel id {panel['id']}")
        used_datasets.add(panel["dataset"])
        dataset_by_id(data, panel["dataset"])
        ax = axes.flat[index]
        ax.set_xscale(panel.get("xscale", "linear"))
        ax.set_yscale(panel.get("yscale", "linear"))
        palette = style["palette"]
        if panel["type"] in {"bar", "line", "scatter"}:
            state = draw_xy(fig, ax, data, panel, mapping, palette)
        elif panel["type"] == "box":
            state = draw_box(ax, data, panel, mapping, palette)
        elif panel["type"] == "heatmap":
            state = draw_heatmap(ax, data, panel, mapping, fig)
        else:
            raise ValueError(f"Unsupported panel type {panel['type']}")
        ax.set_xlabel(panel.get("xlabel", ""))
        ax.set_ylabel(panel.get("ylabel", ""))
        ax.set_title(panel.get("title", ""))
        if panel.get("xlim") is not None:
            ax.set_xlim(panel["xlim"])
        if panel.get("ylim") is not None:
            ax.set_ylim(panel["ylim"])
        grid_enabled = panel.get("grid", style.get("grid", False))
        ax.grid(bool(grid_enabled), alpha=0.25) if grid_enabled else ax.grid(False)
        if figure_spec.get("panel_labels", True):
            label = ax.text(-0.12, 1.05, str(panel["id"]), transform=ax.transAxes,
                            fontweight=style.get("panel_label_weight", "bold"), fontsize=style.get("panel_label_size_pt", 10),
                            va="top", ha="left")
            label.set_gid(f"panel_label:{panel['id']}")
        for annotation_index, annotation in enumerate(panel.get("annotations", [])):
            text = ax.annotate(annotation["text"], xy=annotation.get("xy", (0, 0)),
                               xytext=annotation.get("xytext", annotation.get("xy", (0, 0))),
                               textcoords=annotation.get("textcoords", "data"), ha=annotation.get("ha", "center"),
                               fontsize=annotation.get("fontsize", style.get("legend_size_pt", 7)),
                               arrowprops=annotation.get("arrowprops"))
            text.set_gid(f"annotation:{panel['id']}:{annotation_index}")
            add_element(mapping, {"element_id": f"annotation:{panel['id']}:{annotation_index}", "panel": panel["id"],
                                  "role": "annotation", "text": annotation["text"], "sources": annotation.get("sources", []),
                                  "annotation_type": annotation.get("type", "text")})
        state.update({"xlabel": ax.get_xlabel(), "ylabel": ax.get_ylabel(), "title": ax.get_title(),
                      "xscale": ax.get_xscale(), "yscale": ax.get_yscale(),
                      "x_unit": panel.get("x_unit"), "y_unit": panel.get("y_unit"),
                      "xlim": list(ax.get_xlim()), "ylim": list(ax.get_ylim()),
                      "actual_x_tick_texts": [text.get_text() for text in ax.get_xticklabels()],
                      "actual_y_tick_texts": [text.get_text() for text in ax.get_yticklabels()],
                      "tick_texts": [text.get_text() for text in list(ax.get_xticklabels()) + list(ax.get_yticklabels())]})
        render_state["panels"][panel["id"]] = state
        mapping["panels"].append({"id": panel["id"], "type": panel["type"], "dataset": panel["dataset"]})
    for ax in axes.flat[len(spec["panels"]):]:
        ax.set_visible(False)
    if figure_spec.get("title"):
        fig.suptitle(figure_spec["title"])
    fig.canvas.draw()
    texts, layout_warnings = text_layout(fig)
    render_state["texts"] = texts
    render_state["layout_warnings"] = layout_warnings
    for panel in spec["panels"]:
        if panel["id"] in render_state["panels"]:
            ax = axes.flat[spec["panels"].index(panel)]
            render_state["panels"][panel["id"]]["bbox_display"] = bbox_list(ax.get_window_extent(fig.canvas.get_renderer()))
    base = args.basename
    common_metadata = {"Creator": "source-bound-chart 1.0", "Date": None}
    fig.savefig(output / f"{base}.svg", format="svg", metadata=common_metadata)
    fig.savefig(output / f"{base}.pdf", format="pdf", metadata={"Creator": "source-bound-chart 1.0", "CreationDate": None})
    fig.savefig(output / f"{base}.png", format="png", dpi=dpi, metadata={"Software": "source-bound-chart 1.0"})
    plt.close(fig)
    if figure_spec.get("caption"):
        (output / f"{base}_caption.txt").write_text(figure_spec["caption"] + "\n", encoding="utf-8")
    atomic_write_json(output / "figure_spec.json", spec)
    atomic_write_json(output / "mapping.json", mapping)
    atomic_write_json(output / "render_state.json", render_state)
    atomic_write_json(work / "mapping.json", mapping)
    atomic_write_json(work / "render_state.json", render_state)
    used_data = {"schema_version": SCHEMA_VERSION, "case_id": data.get("case_id"),
                 "source_files": data.get("source_files", []),
                 "datasets": [dataset for dataset in data.get("datasets", []) if dataset["id"] in used_datasets],
                 "warnings": data.get("warnings", [])}
    atomic_write_json(output / "source_data.json", used_data)
    atomic_write_json(work / "font_report.json", font_report)
    print(json.dumps({"svg": str(output / f"{base}.svg"), "pdf": str(output / f"{base}.pdf"),
                      "png": str(output / f"{base}.png"), "mapped_elements": len(mapping["elements"]),
                      "layout_warnings": len(layout_warnings), "uncovered_glyphs": font_report["uncovered_characters"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(json.dumps({"status": "failed", "stage": "chart_factory", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        raise
