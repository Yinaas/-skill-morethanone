#!/usr/bin/env python3
"""Reusable journal-style presets and deterministic CJK font fallback."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

import yaml
from common import atomic_write_json, load_json

LATIN_FALLBACK = ["Arial", "Helvetica", "Liberation Sans", "Nimbus Sans", "DejaVu Sans"]
CJK_FALLBACK = [
    "Noto Sans CJK SC", "Noto Sans CJK JP", "Source Han Sans SC", "Source Han Sans CN",
    "WenQuanYi Zen Hei", "WenQuanYi Micro Hei", "Microsoft YaHei", "SimHei",
    "PingFang SC", "Hiragino Sans GB", "Arial Unicode MS", "DejaVu Sans",
]


def style_directory() -> Path:
    return Path(__file__).resolve().parents[1] / "assets" / "styles"


def load_style(name: str, overrides: Dict[str, Any] | None = None) -> Dict[str, Any]:
    path = style_directory() / f"{name}.yaml"
    if not path.exists():
        raise FileNotFoundError(f"Unknown style {name!r}; choose from {', '.join(p.stem for p in style_directory().glob('*.yaml'))}")
    with path.open("r", encoding="utf-8") as handle:
        style = yaml.safe_load(handle) or {}
    if overrides:
        for key, value in overrides.items():
            if isinstance(value, dict) and isinstance(style.get(key), dict):
                style[key].update(value)
            else:
                style[key] = value
    return style


def installed_fonts() -> Dict[str, str]:
    fonts: Dict[str, str] = {}
    try:
        from matplotlib import font_manager
        for entry in font_manager.fontManager.ttflist:
            fonts.setdefault(entry.name, entry.fname)
    except Exception:
        pass
    try:
        process = subprocess.run(["fc-list", "--format", "%{family[0]}\t%{file}\n"], capture_output=True, text=True, timeout=20)
        if process.returncode == 0:
            for line in process.stdout.splitlines():
                if "\t" in line:
                    family, path = line.split("\t", 1)
                    if family and path:
                        fonts.setdefault(family, path)
    except (OSError, subprocess.SubprocessError):
        pass
    return fonts


def glyph_coverage(font_path: str, characters: Iterable[str]) -> Tuple[List[str], str]:
    chars = sorted({char for char in characters if not char.isspace()})
    try:
        from fontTools.ttLib import TTFont
        font = TTFont(font_path, fontNumber=0, lazy=True)
        cmap = font.getBestCmap() or {}
        missing = [char for char in chars if ord(char) not in cmap]
        font.close()
        return missing, "fontTools cmap"
    except Exception as exc:
        return [], f"coverage unavailable: {type(exc).__name__}: {exc}"


def resolve_fonts(language: str = "auto", text: str = "") -> Dict[str, Any]:
    available = installed_fonts()
    preference = CJK_FALLBACK + [item for item in LATIN_FALLBACK if item not in CJK_FALLBACK] if language in {"zh", "auto"} else LATIN_FALLBACK
    selected = [{"family": family, "path": available[family]} for family in preference if family in available]
    if not selected:
        selected = [{"family": "DejaVu Sans", "path": available.get("DejaVu Sans", "matplotlib built-in")}]
    uncovered: Dict[str, List[str]] = {}
    methods = []
    characters = set(text)
    for font in selected:
        missing, method = glyph_coverage(font["path"], characters)
        methods.append(method)
        characters = set(missing)
        if not characters:
            break
    if characters:
        uncovered["characters"] = sorted(characters)
    return {
        "language": language, "available_font_count": len(available), "selected": selected,
        "families": [font["family"] for font in selected],
        "uncovered_characters": uncovered.get("characters", []),
        "coverage_method": sorted(set(methods)),
        "fallback_chain": CJK_FALLBACK if language in {"zh", "auto"} else LATIN_FALLBACK,
        "status": "ok" if not characters else "missing_glyphs",
    }


def rc_parameters(style: Dict[str, Any], fonts: Dict[str, Any], dpi: int = 300) -> Dict[str, Any]:
    return {
        "font.family": fonts["families"], "font.size": style.get("font_size_pt", 8),
        "axes.labelsize": style.get("axis_label_size_pt", style.get("font_size_pt", 8)),
        "axes.titlesize": style.get("title_size_pt", style.get("font_size_pt", 8)),
        "axes.linewidth": style.get("axis_line_width_pt", 0.8),
        "xtick.labelsize": style.get("tick_size_pt", 7), "ytick.labelsize": style.get("tick_size_pt", 7),
        "xtick.major.width": style.get("tick_line_width_pt", 0.7), "ytick.major.width": style.get("tick_line_width_pt", 0.7),
        "lines.linewidth": style.get("line_width_pt", 1.4), "lines.markersize": style.get("marker_size_pt", 4),
        "legend.fontsize": style.get("legend_size_pt", 7), "legend.frameon": style.get("legend_frame", False),
        "figure.dpi": dpi, "savefig.dpi": dpi, "savefig.bbox": "tight", "savefig.pad_inches": 0.02,
        "svg.fonttype": "none", "pdf.fonttype": 42, "ps.fonttype": 42,
        "axes.unicode_minus": False, "axes.spines.top": False, "axes.spines.right": False,
        "savefig.transparent": bool(style.get("transparent", False)),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    show = sub.add_parser("show")
    show.add_argument("--style", default="default")
    fonts = sub.add_parser("fonts")
    fonts.add_argument("--language", default="auto", choices=["auto", "zh", "en"])
    fonts.add_argument("--text-file")
    fonts.add_argument("--output")
    args = parser.parse_args()
    if args.command == "list":
        print(json.dumps([path.stem for path in sorted(style_directory().glob("*.yaml"))]))
        return 0
    if args.command == "show":
        print(json.dumps(load_style(args.style), ensure_ascii=False, indent=2))
        return 0
    text = Path(args.text_file).read_text(encoding="utf-8") if args.text_file else ""
    report = resolve_fonts(args.language, text)
    if args.output:
        atomic_write_json(args.output, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 2 if report["uncovered_characters"] else 0


if __name__ == "__main__":
    sys.exit(main())
