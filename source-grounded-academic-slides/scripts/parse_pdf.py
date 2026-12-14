#!/usr/bin/env python3
"""Parse an academic PDF into deterministic, source-grounded JSON and text.

The PDF is the only source of content.  PyMuPDF is used when available because
it supplies text, block geometry, image/vector evidence, and table extraction.
If it is unavailable, ``pdftotext -layout`` is used and all unavailable geometry
is explicitly marked as uncertain.  No OCR or content reconstruction is done.

Examples:
    python parse_pdf.py --pdf /input/paper.pdf
    python parse_pdf.py --out /app/work/paper.json --text-out /app/work/paper.txt
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import re
import shutil
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from common import (
    INPUT,
    WORK,
    compact,
    exact_excerpt,
    file_record,
    issue,
    write_json,
    write_text,
)

CAPTION_RE = re.compile(
    r"^(?P<label>Figure|Fig\.?|图|Table|表)\s*"
    r"(?P<number>[A-Za-z]?\d+(?:[-–—.][A-Za-z0-9]+)*)"
    r"(?:\s*[:：.]|\s+|$)",
    re.IGNORECASE,
)
HEADING_RE = re.compile(
    r"^(?:"
    r"(?:\d+(?:\.\d+){0,4})[.)]?\s+\S|"
    r"(?:abstract|introduction|background|methods?|methodology|results?|"
    r"discussion|conclusions?|references|acknowledg(?:e)?ments?|"
    r"supplementary\s+(?:material|information)|附录|摘要|引言|绪论|背景|方法|"
    r"结果|讨论|结论|参考文献|致谢)(?=\s|$)"
    r")",
    re.IGNORECASE,
)
TERMINAL = (".", "!", "?", "。", "！", "？", ";", "；")


def bbox(value: Any) -> list[float] | None:
    """Return finite PDF-point geometry, rounded for stable serialization."""
    if value is None:
        return None
    try:
        values = list(value)
        if len(values) != 4:
            return None
        result = [float(v) for v in values]
        if not all(math.isfinite(v) for v in result):
            return None
        return [round(v, 3) for v in result]
    except (TypeError, ValueError):
        return None


def union_bbox(values: list[list[float] | None]) -> list[float] | None:
    boxes = [v for v in values if v]
    if not boxes:
        return None
    return [
        round(min(v[0] for v in boxes), 3),
        round(min(v[1] for v in boxes), 3),
        round(max(v[2] for v in boxes), 3),
        round(max(v[3] for v in boxes), 3),
    ]


def valid_box(value: list[float] | None) -> bool:
    return bool(value and value[2] > value[0] and value[3] > value[1])


def probe_dependencies() -> dict[str, Any]:
    """Report observed local capabilities without treating absence as success."""
    return {
        "pymupdf": importlib.util.find_spec("fitz") is not None,
        "pdftotext": shutil.which("pdftotext"),
    }


def caption_match(text: Any) -> re.Match[str] | None:
    value = compact(text)
    match = CAPTION_RE.match(value)
    if not match:
        return None
    # A sentence such as "Figure 2 shows ..." is a body reference, not a
    # caption.  Caption predicates (for example, "shows") are therefore an
    # explicit negative signal while genuine captions retain their full text.
    remainder = value[match.end():]
    if re.match(
        r"^(?:shows?|illustrates?|depicts?|presents?|reports?|demonstrates?|"
        r"compares?|summari[sz]es?|is|are|was|were|has|have|can|could|"
        r"and|or|显示|展示|表明|给出|报告|比较|是|和|与)(?=\s|$|[,.，。:：])",
        remainder,
        re.IGNORECASE,
    ):
        return None
    return match


def caption_kind(match: re.Match[str]) -> str:
    return "figure" if match.group("label").lower() in {"figure", "fig", "fig.", "图"} else "table"


def is_heading(text: str) -> bool:
    value = compact(text)
    if not value or len(value) > 140 or caption_match(value):
        return False
    if value.endswith(TERMINAL):
        return False
    if "\n" in str(text).strip() and len(value) > 100:
        return False
    return bool(HEADING_RE.match(value))


def block_text(block: dict[str, Any]) -> str:
    lines = []
    for line in block.get("lines", []):
        spans = line.get("spans", [])
        lines.append("".join(str(span.get("text", "")) for span in spans))
    return "\n".join(lines)


def horizontal_overlap(a: list[float], b: list[float]) -> float:
    width = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    denominator = max(1.0, min(a[2] - a[0], b[2] - b[0]))
    return width / denominator


def can_continue_caption(current: dict[str, Any], following: dict[str, Any]) -> bool:
    """Conservatively join an adjacent caption block only with strong evidence."""
    if current["page"] != following["page"] or not current.get("bbox") or not following.get("bbox"):
        return False
    if caption_match(following["text"]) or is_heading(following["text"]):
        return False
    previous_text = compact(current["text"])
    next_text = compact(following["text"])
    if not previous_text or not next_text or len(next_text) > 320:
        return False
    a, b = current["bbox"], following["bbox"]
    gap = b[1] - a[3]
    if not (-2.0 <= gap <= 18.0) or horizontal_overlap(a, b) < 0.5:
        return False
    if abs(a[0] - b[0]) > 24.0:
        return False
    continuation_start = bool(re.match(r"^[a-z(]", next_text)) or bool(re.match(r"^[\u4e00-\u9fff]", next_text))
    return previous_text.endswith(("-", "–", "—")) or (
        not previous_text.endswith(TERMINAL) and continuation_start
    )


def reference_pattern(identifier: str) -> re.Pattern[str] | None:
    match = caption_match(identifier + " ")
    if not match:
        return None
    label = match.group("label").lower()
    number = re.escape(match.group("number"))
    if label in {"图", "表"}:
        return re.compile(r"(?<![\w])" + re.escape(match.group("label")) + r"\s*" + number + r"(?![\w])")
    word = "Table" if label == "table" else "(?:Figure|Fig\\.?)"
    return re.compile(r"(?<![\w])" + word + r"\s*" + number + r"(?![\w])", re.IGNORECASE)


def table_distance(table_box: list[float], caption_box: list[float]) -> float | None:
    if table_box[3] <= caption_box[1] + 2:
        gap = caption_box[1] - table_box[3]
    elif table_box[1] >= caption_box[3] - 2:
        gap = table_box[1] - caption_box[3]
    else:
        return None
    if gap > 180 or horizontal_overlap(table_box, caption_box) < 0.05:
        return None
    return float(gap)


def assemble_structure(
    pages: list[dict[str, Any]],
    units: list[dict[str, Any]],
    extracted_tables: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
    geometry_available: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    paragraphs: list[dict[str, Any]] = []
    sections: list[dict[str, Any]] = []
    figures: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    page_paragraph_counts: dict[int, int] = defaultdict(int)
    current_section: dict[str, Any] | None = None
    consumed: set[int] = set()

    for index, unit in enumerate(units):
        if index in consumed:
            continue
        text = compact(unit.get("text"))
        if not text:
            continue
        match = caption_match(text)
        if match:
            kind = caption_kind(match)
            caption_text = text
            caption_boxes = [unit.get("bbox")]
            block_ids = [unit.get("block_id")]
            if index + 1 < len(units) and can_continue_caption(unit, units[index + 1]):
                following = units[index + 1]
                caption_text = compact(caption_text + " " + compact(following["text"]))
                caption_boxes.append(following.get("bbox"))
                block_ids.append(following.get("block_id"))
                consumed.add(index + 1)
            label = compact(match.group("label"))
            identifier = f"{label} {match.group('number')}"
            item = {
                "key": f"{kind}-{(len(figures) if kind == 'figure' else len(tables)) + 1:04d}",
                "id": identifier,
                "kind": kind,
                "caption": caption_text,
                "caption_page": unit["page"],
                "caption_bbox": union_bbox(caption_boxes),
                "caption_block_ids": [v for v in block_ids if v],
                "geometry_status": "observed" if geometry_available else "unavailable",
                "body_references": [],
            }
            if kind == "figure":
                figures.append(item)
            else:
                tables.append(item)
            continue

        if is_heading(text):
            current_section = {
                "id": f"sec{len(sections) + 1:04d}",
                "heading": text,
                "page": unit["page"],
                "paragraph_span": [None, None],
                "paragraph_ids": [],
            }
            sections.append(current_section)
            continue

        page_number = unit["page"]
        page_paragraph_counts[page_number] += 1
        paragraph = {
            "id": f"p{page_number:04d}-par{page_paragraph_counts[page_number]:04d}",
            "page": page_number,
            "section": current_section["id"] if current_section else None,
            "text": text,
            "bbox": unit.get("bbox"),
            "block_id": unit.get("block_id"),
        }
        paragraphs.append(paragraph)
        if current_section:
            current_section["paragraph_ids"].append(paragraph["id"])
            if current_section["paragraph_span"][0] is None:
                current_section["paragraph_span"][0] = paragraph["id"]
            current_section["paragraph_span"][1] = paragraph["id"]

    page_map = {page["page"]: page for page in pages}
    for figure in figures:
        page = page_map.get(figure["caption_page"], {})
        figure["evidence"] = {
            "image_block_ids": [b["id"] for b in page.get("blocks", []) if b.get("type") == "image"],
            "drawing_block_ids": [d["id"] for d in page.get("drawings", [])],
        }

    # Match each geometrically extracted table to at most one nearby caption.
    unused = set(range(len(extracted_tables)))
    for table in tables:
        candidates = []
        cap_box = table.get("caption_bbox")
        if cap_box:
            for position in unused:
                extracted = extracted_tables[position]
                if extracted["page"] != table["caption_page"]:
                    continue
                distance = table_distance(extracted["bbox"], cap_box)
                if distance is not None:
                    candidates.append((distance, position))
        if candidates:
            _, position = min(candidates)
            unused.remove(position)
            extracted = extracted_tables[position]
            table["bbox"] = extracted["bbox"]
            table["data"] = extracted["data"]
            table["extraction_method"] = "pymupdf.find_tables"
        else:
            table["bbox"] = None
            table["data"] = None
            table["extraction_method"] = None

    for position in sorted(unused):
        extracted = extracted_tables[position]
        tables.append({
            "key": f"table-{len(tables) + 1:04d}",
            "id": None,
            "kind": "table",
            "caption": None,
            "caption_page": None,
            "caption_bbox": None,
            "caption_block_ids": [],
            "geometry_status": "observed",
            "body_references": [],
            "page": extracted["page"],
            "bbox": extracted["bbox"],
            "data": extracted["data"],
            "extraction_method": "pymupdf.find_tables",
        })
        warnings.append(issue(
            "uncaptioned_table",
            "A table was geometrically extracted but no caption could be associated with it.",
            page=extracted["page"],
            bbox=extracted["bbox"],
        ))

    for item in figures + tables:
        if not item.get("id"):
            continue
        pattern = reference_pattern(item["id"])
        if not pattern:
            continue
        for paragraph in paragraphs:
            found = pattern.search(paragraph["text"])
            if found:
                item["body_references"].append({
                    "paragraph_id": paragraph["id"],
                    "page": paragraph["page"],
                    "match": found.group(0),
                    "excerpt": exact_excerpt(paragraph["text"], 360),
                })

    for collection, label in ((figures, "figure"), (tables, "table")):
        seen: dict[str, int] = defaultdict(int)
        for item in collection:
            if item.get("id"):
                seen[compact(item["id"]).lower()] += 1
        for identifier, count in sorted(seen.items()):
            if count > 1:
                warnings.append(issue(
                    "duplicate_caption_id",
                    "Multiple captions have the same identifier; downstream region selection must resolve ambiguity.",
                    kind=label,
                    id=identifier,
                    count=count,
                ))
    return paragraphs, sections, figures, tables


def extract_pymupdf(pdf: Path) -> dict[str, Any]:
    import fitz  # type: ignore

    warnings: list[dict[str, Any]] = []
    pages: list[dict[str, Any]] = []
    units: list[dict[str, Any]] = []
    extracted_tables: list[dict[str, Any]] = []
    document = fitz.open(str(pdf))
    try:
        metadata = {
            str(key): str(value)
            for key, value in (document.metadata or {}).items()
            if value is not None and str(value).strip()
        }
        for page_index, page in enumerate(document):
            number = page_index + 1
            raw = page.get_text("dict", sort=True)
            blocks: list[dict[str, Any]] = []
            block_number = 0
            for raw_block in raw.get("blocks", []):
                block_number += 1
                block_id = f"p{number:04d}-b{block_number:04d}"
                block_box = bbox(raw_block.get("bbox"))
                if raw_block.get("type") == 0:
                    text = block_text(raw_block)
                    block = {
                        "id": block_id,
                        "type": "text",
                        "bbox": block_box,
                        "text": compact(text),
                    }
                    blocks.append(block)
                    chunks = re.split(r"\n\s*\n", text)
                    for chunk in chunks:
                        if compact(chunk):
                            units.append({
                                "page": number,
                                "block_id": block_id,
                                "bbox": block_box,
                                "text": chunk,
                            })
                elif raw_block.get("type") == 1:
                    blocks.append({
                        "id": block_id,
                        "type": "image",
                        "bbox": block_box,
                        "width": raw_block.get("width"),
                        "height": raw_block.get("height"),
                        "ext": raw_block.get("ext"),
                    })
            drawings: list[dict[str, Any]] = []
            try:
                for drawing_index, drawing in enumerate(page.get_drawings(), 1):
                    drawing_box = bbox(drawing.get("rect"))
                    if valid_box(drawing_box):
                        drawings.append({
                            "id": f"p{number:04d}-d{drawing_index:04d}",
                            "type": "drawing",
                            "bbox": drawing_box,
                            "path_item_count": len(drawing.get("items", [])),
                        })
            except Exception as exc:
                warnings.append(issue(
                    "drawing_extraction_failed",
                    f"Vector drawing evidence could not be extracted on page {number}: {type(exc).__name__}: {exc}",
                    page=number,
                ))
            if hasattr(page, "find_tables"):
                try:
                    finder = page.find_tables()
                    for table_index, found in enumerate(finder.tables, 1):
                        table_box = bbox(found.bbox)
                        data = found.extract()
                        cleaned = [
                            [compact(cell) if cell is not None else None for cell in row]
                            for row in (data or [])
                        ]
                        if valid_box(table_box):
                            extracted_tables.append({
                                "page": number,
                                "bbox": table_box,
                                "data": cleaned,
                                "extracted_id": f"p{number:04d}-t{table_index:04d}",
                            })
                except Exception as exc:
                    warnings.append(issue(
                        "table_extraction_failed",
                        f"find_tables failed on page {number}; no table values were inferred: {type(exc).__name__}: {exc}",
                        page=number,
                    ))
            page_text = page.get_text("text", sort=True)
            pages.append({
                "page": number,
                "width": round(float(page.rect.width), 3),
                "height": round(float(page.rect.height), 3),
                "text": page_text,
                "blocks": blocks,
                "drawings": drawings,
                "drawing_count": len(drawings),
            })
        paragraphs, sections, figures, tables = assemble_structure(
            pages, units, extracted_tables, warnings, geometry_available=True
        )
        if not any(hasattr(page, "find_tables") for page in document):
            warnings.append(issue(
                "table_extraction_unavailable",
                "This PyMuPDF version does not expose page.find_tables; table captions have no extracted cell data.",
            ))
        return {
            "page_count": len(document),
            "metadata": metadata,
            "pages": pages,
            "paragraphs": paragraphs,
            "sections": sections,
            "figures": figures,
            "tables": tables,
            "warnings": warnings,
            "backend": "pymupdf",
            "backend_version": str(getattr(fitz, "VersionBind", "unknown")),
        }
    finally:
        document.close()


def fallback_units(page_number: int, text: str) -> list[dict[str, Any]]:
    """Split layout text while conservatively isolating caption paragraphs."""
    result: list[dict[str, Any]] = []
    buffer: list[str] = []
    active_caption = False

    def flush() -> None:
        nonlocal buffer, active_caption
        value = compact(" ".join(buffer))
        if value:
            result.append({
                "page": page_number,
                "block_id": f"p{page_number:04d}-b{len(result) + 1:04d}",
                "bbox": None,
                "text": value,
            })
        buffer = []
        active_caption = False

    for raw_line in text.splitlines():
        line = compact(raw_line)
        if not line:
            flush()
            continue
        if caption_match(line):
            flush()
            buffer = [line]
            active_caption = True
            continue
        if is_heading(line):
            flush()
            buffer = [line]
            flush()
            continue
        if active_caption:
            previous = compact(" ".join(buffer))
            continuation = previous.endswith(("-", "–", "—")) or (
                not previous.endswith(TERMINAL)
                and bool(re.match(r"^(?:[a-z(]|[\u4e00-\u9fff])", line))
            )
            if not continuation or is_heading(line):
                flush()
        buffer.append(line)
    flush()
    return result


def extract_pdftotext(pdf: Path, executable: str) -> dict[str, Any]:
    command = [executable, "-layout", "-enc", "UTF-8", str(pdf), "-"]
    completed = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, timeout=180)
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"pdftotext exited {completed.returncode}: {detail}")
    raw = completed.stdout.decode("utf-8", errors="strict")
    page_texts = raw.split("\f")
    if page_texts and not page_texts[-1].strip():
        page_texts.pop()
    if not page_texts:
        page_texts = [""]
    warnings = [
        issue(
            "fallback_geometry_unavailable",
            "PyMuPDF is unavailable or failed; pdftotext preserves page breaks but bbox, image/vector evidence, and caption geometry are unavailable.",
        ),
        issue(
            "table_extraction_unavailable",
            "pdftotext fallback does not extract table cells; table data and table bbox are null rather than inferred.",
        ),
    ]
    pages: list[dict[str, Any]] = []
    units: list[dict[str, Any]] = []
    for page_number, page_text in enumerate(page_texts, 1):
        current = fallback_units(page_number, page_text)
        units.extend(current)
        pages.append({
            "page": page_number,
            "width": None,
            "height": None,
            "text": page_text,
            "blocks": [
                {
                    "id": unit["block_id"],
                    "type": "text",
                    "bbox": None,
                    "geometry_status": "unavailable",
                    "text": compact(unit["text"]),
                }
                for unit in current
            ],
            "drawings": [],
            "drawing_count": 0,
        })
    paragraphs, sections, figures, tables = assemble_structure(
        pages, units, [], warnings, geometry_available=False
    )
    for table in tables:
        table["page"] = table["caption_page"]
        table["bbox"] = None
        table["data"] = None
        table["extraction_method"] = None
    return {
        "page_count": len(pages),
        "metadata": {},
        "pages": pages,
        "paragraphs": paragraphs,
        "sections": sections,
        "figures": figures,
        "tables": tables,
        "warnings": warnings,
        "backend": "pdftotext",
        "backend_version": None,
    }


def human_text(document: dict[str, Any]) -> str:
    chunks = []
    total = document["page_count"]
    for page in document["pages"]:
        chunks.append(f"===== Page {page['page']} / {total} =====\n{page['text'].rstrip()}")
    return "\n\n".join(chunks) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pdf", help="Source PDF; defaults to the lexicographically first PDF under /input.")
    parser.add_argument("--out", default=str(WORK / "paper.json"), help="Structured JSON output path.")
    parser.add_argument("--text-out", default=str(WORK / "paper.txt"), help="Human-readable page-tagged text output.")
    args = parser.parse_args()

    if args.pdf:
        pdf = Path(args.pdf).expanduser().resolve()
    else:
        candidates = sorted(p.resolve() for p in INPUT.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf")
        if not candidates:
            raise FileNotFoundError(f"No PDF was supplied and none exists under {INPUT}.")
        pdf = candidates[0]
    if not pdf.is_file():
        raise FileNotFoundError(f"PDF does not exist or is not a file: {pdf}")

    dependencies = probe_dependencies()
    parsed: dict[str, Any] | None = None
    fallback_error: Exception | None = None
    if dependencies["pymupdf"]:
        try:
            parsed = extract_pymupdf(pdf)
        except Exception as exc:
            fallback_error = exc
            if not dependencies["pdftotext"]:
                raise RuntimeError(f"PyMuPDF failed and pdftotext is unavailable: {exc}") from exc
    if parsed is None:
        if not dependencies["pdftotext"]:
            raise RuntimeError("Neither PyMuPDF nor pdftotext is available; PDF text cannot be extracted.")
        parsed = extract_pdftotext(pdf, dependencies["pdftotext"])
        if fallback_error:
            parsed["warnings"].insert(0, issue(
                "pymupdf_failed_using_fallback",
                f"PyMuPDF failed; pdftotext was used instead: {type(fallback_error).__name__}: {fallback_error}",
            ))

    result = {
        "schema_version": "1.0",
        "source": file_record(pdf, "paper"),
        "page_count": parsed["page_count"],
        "metadata": parsed["metadata"],
        "extraction": {
            "backend": parsed["backend"],
            "backend_version": parsed["backend_version"],
            "dependencies": dependencies,
            "bbox_units": "PDF points" if parsed["backend"] == "pymupdf" else None,
            "deterministic": True,
        },
        "pages": parsed["pages"],
        "sections": parsed["sections"],
        "paragraphs": parsed["paragraphs"],
        "figures": parsed["figures"],
        "tables": parsed["tables"],
        "warnings": parsed["warnings"],
    }
    write_json(args.out, result)
    write_text(args.text_out, human_text(result))
    print(json.dumps({
        "status": "ok",
        "pdf": str(pdf),
        "out": str(Path(args.out).resolve()),
        "text_out": str(Path(args.text_out).resolve()),
        "backend": parsed["backend"],
        "pages": result["page_count"],
        "figures": len(result["figures"]),
        "tables": len(result["tables"]),
        "warnings": len(result["warnings"]),
    }, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"parse_pdf.py: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(2)
