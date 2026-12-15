#!/usr/bin/env python3
"""Capacity-aware text fitting using real font metrics and an auditable degradation chain."""
from __future__ import annotations

import argparse
from functools import lru_cache
import json
from pathlib import Path
import shutil
import subprocess

from PIL import ImageFont

from common import load_rules, record, sentence_clip, write_json

EMU_PER_PT = 12700


@lru_cache(maxsize=64)
def discover_font(family: str) -> str | None:
    if not shutil.which("fc-match"):
        return None
    proc = subprocess.run(["fc-match", "-f", "%{file}", family or "sans-serif"],
                          text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False)
    return proc.stdout.strip() or None


@lru_cache(maxsize=256)
def font_at(path: str | None, quarter_points: int):
    if path:
        try: return ImageFont.truetype(path, quarter_points)
        except OSError: pass
    return ImageFont.load_default(size=quarter_points)


def tokenize(text: str) -> list[str]:
    import re
    return re.findall(r"[A-Za-z0-9_+./%×−-]+\s*|\S", text)


def wrap_lines(text: str, font, max_width: int) -> int:
    """Count lines including forced wraps of a single over-wide unbroken token."""
    rendered = []
    for paragraph in (text or "").split("\n"):
        current = ""
        for token in tokenize(paragraph):
            while token and font.getlength(token) > max_width:
                if current:
                    rendered.append(current); current = ""
                low, high = 1, len(token)
                while low < high:
                    middle = (low + high + 1) // 2
                    if font.getlength(token[:middle]) <= max_width: low = middle
                    else: high = middle - 1
                rendered.append(token[:low]); token = token[low:]
            candidate = current + token
            if current and font.getlength(candidate) > max_width:
                rendered.append(current); current = token.lstrip()
            else:
                current = candidate
        rendered.append(current)
    return max(1, len(rendered))


def measure(text: str, width_emu: int, height_emu: int, pt: float, family: str,
            line_spacing: float = 1.15, padding_in: float = 0.08) -> dict:
    scale = 4
    font = font_at(discover_font(family), max(4, round(pt * scale)))
    width_px = max(4, int((width_emu / EMU_PER_PT - padding_in * 72 * 2) * scale))
    height_px = max(4, int((height_emu / EMU_PER_PT - padding_in * 72 * 2) * scale))
    lines = wrap_lines(text, font, width_px)
    ascent, descent = font.getmetrics()
    line_height = (ascent + descent) * line_spacing
    paragraph_gaps = max(0, len((text or "").split("\n")) - 1) * 6 * scale
    needed = lines * line_height + paragraph_gaps
    return {"fits": needed <= height_px, "lines": lines, "needed_height_pt": needed / scale,
            "available_height_pt": height_px / scale, "font_path": discover_font(family)}


def fit(text: str, width_emu: int, height_emu: int, start_pt: float, min_pt: float,
        family: str, target: str = "text", condense: bool = True) -> tuple[str, float, dict, list[dict]]:
    rules = load_rules()["text"]
    original = text
    records = []
    current = text
    # First prefer an Agent-provided concise version, then clause-boundary condensation.
    measurement = measure(current, width_emu, height_emu, start_pt, family,
                          rules["line_spacing"], rules["box_padding_in"])
    if measurement["fits"]:
        return current, start_pt, measurement, records
    concise = sentence_clip(current, min(len(current), rules["max_bullet_chars"])) if condense else current
    if concise != current and rules["allow_clause_ellipsis"]:
        records.append(record("S3", "condense-text", "capacity exceeded at initial size", target,
                              before=len(current), after=len(concise)))
        current = concise
        measurement = measure(current, width_emu, height_emu, start_pt, family,
                              rules["line_spacing"], rules["box_padding_in"])
        if measurement["fits"]:
            return current, start_pt, measurement, records
    candidates = [p for p in rules["font_steps_pt"] if min_pt <= p < start_pt]
    for pt in sorted(candidates, reverse=True):
        trial = measure(current, width_emu, height_emu, pt, family,
                        rules["line_spacing"], rules["box_padding_in"])
        if trial["fits"]:
            records.append(record("S3", "reduce-font", "condensation insufficient", target,
                                  before=start_pt, after=pt))
            return current, float(pt), trial, records
    # Never go below the floor. A visible ellipsis is preferable to hidden overflow.
    if condense and rules["allow_clause_ellipsis"]:
        for fraction in (0.85, 0.7, 0.55, 0.4):
            trial_text = sentence_clip(current, max(20, int(len(current) * fraction)))
            trial = measure(trial_text, width_emu, height_emu, min_pt, family,
                            rules["line_spacing"], rules["box_padding_in"])
            if trial["fits"]:
                records.append(record("S3", "clause-ellipsis", "font floor reached; split was not available in fixed deck",
                                      target, before=len(current), after=len(trial_text), severity="WARN"))
                return trial_text, float(min_pt), trial, records
    final = measure(current, width_emu, height_emu, min_pt, family,
                    rules["line_spacing"], rules["box_padding_in"])
    records.append(record("S3", "overflow-unresolved", "content cannot fit at font floor", target,
                          before=start_pt, after=min_pt, severity="WARN"))
    return current, float(min_pt), final, records


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("spec", help="JSON: text,width,height in EMU,start_pt,min_pt,family,target")
    ap.add_argument("output")
    args = ap.parse_args()
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    text, pt, measurement, records = fit(**{k: spec[k] for k in ("text", "width_emu", "height_emu", "start_pt", "min_pt", "family") if k in spec},
                                        target=spec.get("target", "text"))
    write_json(args.output, {"text": text, "font_pt": pt, "measurement": measurement,
                             "change_records": records, "pass": measurement["fits"]})
    print(json.dumps({"pass": measurement["fits"], "font_pt": pt, "lines": measurement["lines"]}))
    return 0 if measurement["fits"] else 4


if __name__ == "__main__":
    raise SystemExit(main())
