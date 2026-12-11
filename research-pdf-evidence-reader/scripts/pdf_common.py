#!/usr/bin/env python3
"""Shared, dependency-free helpers for Poppler-based PDF processing.

Physical page numbers are one-based throughout. Bounding boxes are PDF points
with their origin at the upper-left corner of the displayed page.
"""
from __future__ import annotations

import hashlib
import html
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Iterable, Sequence

EVIDENCE_STATUSES = {
    "reported", "derived", "inferred", "external", "missing",
    "conflicting", "unreadable",
}
RUN_STATUSES = {"success", "partial", "failed"}
POPPLER_TOOLS = ("pdfinfo", "pdftotext", "pdftoppm", "pdffonts", "pdfimages", "pdftohtml")


class ProcessingError(RuntimeError):
    """An observed processing failure, suitable for a structured error report."""


def clean_message(value: object, limit: int = 2000) -> str:
    """Remove secrets, network locations, and control characters from diagnostics."""
    text = str(value).replace("\x00", "")
    text = re.sub(r"(?i)\b(password|passwd|token|secret|api[_-]?key)\s*[=:]\s*\S+", r"\1=<redacted>", text)
    text = re.sub(r"(?i)(?:https?|ftp)://[^\s]+", "<url>", text)
    text = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "<network-address>", text)
    text = "".join(ch if ch in "\n\r\t" or ord(ch) >= 32 else "?" for ch in text)
    return text.strip()[:limit]


def require_tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise ProcessingError(f"Required executable is unavailable: {name}")
    return path


def run_process(
    args: Sequence[str],
    *,
    timeout: float = 180.0,
    sensitive: bool = False,
) -> subprocess.CompletedProcess[bytes]:
    """Run without a shell and never include arguments in returned diagnostics."""
    try:
        return subprocess.run(
            list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL, timeout=timeout, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        name = Path(args[0]).name if args else "process"
        raise ProcessingError(f"{name} exceeded the {timeout:g}s execution limit") from exc
    except OSError as exc:
        name = Path(args[0]).name if args else "process"
        raise ProcessingError(f"Could not execute {name}: {clean_message(exc)}") from exc


def process_error(name: str, result: subprocess.CompletedProcess[bytes]) -> ProcessingError:
    stderr = clean_message(result.stderr.decode("utf-8", "replace"))
    if not stderr:
        stderr = f"exit code {result.returncode}"
    return ProcessingError(f"{name}: {stderr}")


def decode_stdout(result: subprocess.CompletedProcess[bytes]) -> str:
    return result.stdout.decode("utf-8", "replace")


def sha256_file(path: str | os.PathLike[str]) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def finite_number(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def bbox(x0: Any, y0: Any, x1: Any, y1: Any) -> list[float]:
    values = [finite_number(v) for v in (x0, y0, x1, y1)]
    values[2] = max(values[0], values[2])
    values[3] = max(values[1], values[3])
    return [round(v, 4) for v in values]


def union_bbox(boxes: Iterable[Sequence[float]]) -> list[float] | None:
    items = [box for box in boxes if box and len(box) == 4]
    if not items:
        return None
    return bbox(min(b[0] for b in items), min(b[1] for b in items),
                max(b[2] for b in items), max(b[3] for b in items))


def bbox_outside(box: Sequence[float], width: float, height: float, tolerance: float = 1.0) -> bool:
    return (box[0] < -tolerance or box[1] < -tolerance or
            box[2] > width + tolerance or box[3] > height + tolerance or
            box[2] < box[0] or box[3] < box[1])


def normalize_space(text: str) -> str:
    return " ".join(text.split())


def short_quote(text: str, limit: int = 240) -> str:
    compact = normalize_space(text)
    if len(compact) <= limit:
        return compact
    return compact[: max(1, limit - 1)].rstrip() + "…"


def source_anchor(
    source_file: str,
    page: int,
    box: Sequence[float] | None,
    block_id: str | None,
    text: str,
    status: str = "reported",
    confidence: float = 1.0,
) -> dict[str, Any]:
    if status not in EVIDENCE_STATUSES:
        raise ValueError(f"Invalid evidence status: {status}")
    return {
        "source_file": source_file,
        "page": int(page),
        "bbox": list(box) if box is not None else None,
        "block_id": block_id,
        "quote": short_quote(text),
        "original_text": text,
        "status": status,
        "confidence": round(max(0.0, min(1.0, confidence)), 4),
    }


def write_json(path: str | os.PathLike[str], value: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def write_jsonl(path: str | os.PathLike[str], records: Iterable[dict[str, Any]]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def write_bytes(path: str | os.PathLike[str], data: bytes) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def parse_bbox_xhtml(data: bytes | str) -> list[dict[str, Any]]:
    """Parse pdftotext -bbox-layout XHTML without merging its native blocks."""
    if isinstance(data, bytes):
        data = data.decode("utf-8", "replace")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ProcessingError(f"Invalid bbox XHTML: {clean_message(exc)}") from exc

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    pages: list[dict[str, Any]] = []
    for page_el in [el for el in root.iter() if local(el.tag) == "page"]:
        width = finite_number(page_el.attrib.get("width"))
        height = finite_number(page_el.attrib.get("height"))
        page: dict[str, Any] = {
            "width": width, "height": height, "blocks": [], "page_attributes": dict(page_el.attrib),
        }
        for block_el in [el for el in page_el.iter() if local(el.tag) in {"block", "flow"} and el is not page_el]:
            if local(block_el.tag) == "flow":
                # Flows are containers, not native text blocks.
                continue
            native_block = {
                "bbox": bbox(block_el.attrib.get("xMin"), block_el.attrib.get("yMin"),
                             block_el.attrib.get("xMax"), block_el.attrib.get("yMax")),
                "lines": [],
            }
            for line_el in [el for el in list(block_el) if local(el.tag) == "line"]:
                words = []
                for word_el in [el for el in line_el.iter() if local(el.tag) == "word"]:
                    text = "".join(word_el.itertext())
                    words.append({
                        "text": text,
                        "original_text": text,
                        "bbox": bbox(word_el.attrib.get("xMin"), word_el.attrib.get("yMin"),
                                     word_el.attrib.get("xMax"), word_el.attrib.get("yMax")),
                    })
                if words:
                    native_block["lines"].append({
                        "bbox": bbox(line_el.attrib.get("xMin"), line_el.attrib.get("yMin"),
                                     line_el.attrib.get("xMax"), line_el.attrib.get("yMax")),
                        "words": words,
                    })
            if native_block["lines"]:
                page["blocks"].append(native_block)
        pages.append(page)
    return pages


def page_text_from_bbox(page: dict[str, Any]) -> str:
    return "\n".join(
        " ".join(word["text"] for word in line["words"])
        for block in page["blocks"] for line in block["lines"]
    )


def poppler_versions() -> dict[str, Any]:
    tools: dict[str, Any] = {}
    for name in POPPLER_TOOLS:
        path = shutil.which(name)
        if not path:
            tools[name] = {"available": False, "version": None, "path": None}
            continue
        result = run_process([path, "-v"], timeout=20)
        output = clean_message((result.stderr + b"\n" + result.stdout).decode("utf-8", "replace"), 1000)
        first = next((line.strip() for line in output.splitlines() if line.strip()), "version unavailable")
        tools[name] = {
            "available": result.returncode == 0,
            "version": first,
            "path": path,
        }
    return tools


def password_args(password: str | None, owner: bool = False) -> list[str]:
    if password is None:
        return []
    return [("-opw" if owner else "-upw"), password]


def validate_pdf_path(path: str | os.PathLike[str]) -> tuple[str, str]:
    resolved = str(Path(path).expanduser().resolve())
    if not os.path.isfile(resolved):
        raise ProcessingError("Input is not a readable regular file")
    if not os.access(resolved, os.R_OK):
        raise ProcessingError("Input PDF is not readable")
    return resolved, sha256_file(resolved)


def empty_source(source_file: str, page: int = 0, reason: str = "") -> dict[str, Any]:
    return source_anchor(source_file, page, None, None, reason, "missing", 0.0)


def read_png_size(path: str | os.PathLike[str]) -> tuple[int, int]:
    """Read PNG IHDR dimensions using only the standard library."""
    with open(path, "rb") as handle:
        header = handle.read(24)
    if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise ProcessingError("Rendered preview is not a valid PNG with an IHDR header")
    return int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")


def natural_key(value: str) -> list[Any]:
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", value)]
