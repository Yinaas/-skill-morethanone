#!/usr/bin/env python3
"""Extract a PDF deterministically with PyMuPDF, pypdf, then pdftotext fallback.

Outputs normalized paragraph locators, a verbatim verification corpus, caption
candidates, and extraction diagnostics. It never invents missing text/metadata.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from pipeline_common import (
    normalize_text, null_or_text, sha256_file, utc_now, write_json, write_jsonl,
)

MIN_TOTAL_CHARS = 100
MIN_AVERAGE_CHARS = 100.0
SECTION_NAMES = {
    "abstract", "introduction", "background", "methods", "materials and methods",
    "results", "discussion", "conclusion", "conclusions", "references",
    "acknowledgements", "acknowledgments", "supplementary material", "appendix",
}


def clean_metadata(raw: Any) -> dict[str, Any]:
    result = {"title": None, "author": None, "journal": None, "year": None, "doi": None,
              "subject": None, "creator": None, "producer": None}
    if isinstance(raw, dict):
        for key in result:
            result[key] = null_or_text(raw.get(key))
    return result


def extract_pymupdf(path: Path) -> dict[str, Any]:
    try:
        import pymupdf as fitz  # type: ignore
    except ImportError:
        import fitz  # type: ignore  # compatibility with older PyMuPDF
    doc = fitz.open(str(path))
    try:
        pages: list[dict[str, Any]] = []
        for index, page in enumerate(doc):
            blocks: list[str] = []
            # Preserve the PDF content-stream block order. Coordinate sorting can
            # interleave independent columns; downstream agents still inspect the
            # retained page/section/paragraph anchors for ambiguous layouts.
            for block in page.get_text("blocks", sort=False):
                if isinstance(block, (list, tuple)) and len(block) > 4 and block[4]:
                    text = str(block[4]).strip()
                    if text:
                        blocks.append(text)
            if not blocks and page.get_text("text"):
                blocks = [page.get_text("text", sort=False)]
            images = []
            for image_index, image in enumerate(page.get_images(full=True), 1):
                images.append({"figure_id": f"fig-p{index + 1}-i{image_index}",
                               "page": index + 1, "xref": int(image[0])})
            pages.append({"page": index + 1, "blocks": blocks, "images": images})
        return {"pages": pages, "metadata": clean_metadata(doc.metadata)}
    finally:
        doc.close()


def split_text_blocks(text: str) -> list[str]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    blocks = [v.strip() for v in re.split(r"\n\s*\n+", text) if v.strip()]
    if len(blocks) <= 1 and text.strip():
        # Plain-text fallbacks often emit one line per visual row. Keep short
        # headings separate and combine adjacent lines into deterministic blocks.
        blocks = []
        current: list[str] = []
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                if current:
                    blocks.append("\n".join(current))
                    current = []
                continue
            if looks_like_heading(stripped) and current:
                blocks.append("\n".join(current))
                current = []
                blocks.append(stripped)
            elif looks_like_heading(stripped):
                blocks.append(stripped)
            else:
                current.append(stripped)
        if current:
            blocks.append("\n".join(current))
    return blocks


def extract_pypdf(path: Path) -> dict[str, Any]:
    from pypdf import PdfReader  # type: ignore
    reader = PdfReader(str(path))
    pages = []
    for index, page in enumerate(reader.pages):
        text = page.extract_text() or ""
        pages.append({"page": index + 1, "blocks": split_text_blocks(text), "images": []})
    raw_meta: dict[str, Any] = {}
    if reader.metadata:
        mapping = {"title": "/Title", "author": "/Author", "subject": "/Subject",
                   "creator": "/Creator", "producer": "/Producer"}
        for target, source in mapping.items():
            value = reader.metadata.get(source)
            if value is not None:
                raw_meta[target] = str(value)
    return {"pages": pages, "metadata": clean_metadata(raw_meta)}


def extract_pdftotext(path: Path) -> dict[str, Any]:
    executable = shutil.which("pdftotext")
    if not executable:
        raise RuntimeError("pdftotext executable not found")
    proc = subprocess.run(
        # Poppler's default reading-order analysis is preferable to -layout for
        # multi-column papers; visual-space alignment can merge unrelated columns.
        [executable, "-enc", "UTF-8", str(path), "-"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace").strip()
                           or f"pdftotext exited {proc.returncode}")
    text = proc.stdout.decode("utf-8", "replace")
    pages = []
    for index, page_text in enumerate(text.split("\f")):
        if index == len(text.split("\f")) - 1 and not page_text.strip():
            continue
        pages.append({"page": index + 1, "blocks": split_text_blocks(page_text), "images": []})
    return {"pages": pages, "metadata": clean_metadata({})}


def looks_like_heading(line: str) -> bool:
    text = normalize_text(line).strip(":")
    if not text or len(text) > 120:
        return False
    if text.casefold() in SECTION_NAMES:
        return True
    if re.match(r"^(?:\d+(?:\.\d+)*[.)]?|appendix\s+[A-Z])\s+\S", text, re.I):
        return True
    return bool(re.match(r"^(?:abstract|introduction|methods?|results?|discussion|conclusions?)\b[:\-]?$",
                         text, re.I))


def split_paragraphs_from_block(block: str, section: str) -> tuple[list[tuple[str, str]], str]:
    """Return (section, text) paragraphs and the final current section."""
    rows: list[tuple[str, str]] = []
    current_lines: list[str] = []

    def flush() -> None:
        nonlocal current_lines
        text = normalize_text(" ".join(current_lines))
        current_lines = []
        if text:
            rows.append((section, text))

    for raw_line in block.replace("\r", "\n").split("\n"):
        line = raw_line.strip()
        if not line:
            flush()
            continue
        if not current_lines and looks_like_heading(line):
            flush()
            section = normalize_text(line).strip(":")
        else:
            current_lines.append(line)
    flush()
    return rows, section


def sentence_spans(text: str, start: int, paragraph_id: str) -> list[dict[str, Any]]:
    spans: list[dict[str, Any]] = []
    pieces = list(re.finditer(r".*?(?:[.!?。！？]+(?:\s+|$)|$)", text))
    index = 0
    for match in pieces:
        piece = match.group(0)
        if not piece.strip():
            continue
        leading = len(piece) - len(piece.lstrip())
        trailing = len(piece) - len(piece.rstrip())
        local_start = match.start() + leading
        local_end = match.end() - trailing
        if local_end <= local_start:
            continue
        index += 1
        spans.append({
            "sentence_id": f"{paragraph_id}-s{index:02d}",
            "text": text[local_start:local_end],
            "char_start": start + local_start,
            "char_end": start + local_end,
        })
    if not spans and text:
        spans.append({"sentence_id": f"{paragraph_id}-s01", "text": text,
                      "char_start": start, "char_end": start + len(text)})
    return spans


def materialize(extracted: dict[str, Any], work: Path, case_id: str = "document") -> dict[str, Any]:
    paragraphs: list[dict[str, Any]] = []
    markdown: list[str] = []
    corpus_parts: list[str] = []
    caption_rows: list[dict[str, Any]] = []
    image_rows: list[dict[str, Any]] = []
    corpus_offset = 0
    paragraph_number = 0
    pages_out = []

    for page in extracted["pages"]:
        page_number = int(page["page"])
        page_paragraph_number = 0
        page_sentence_number = 0
        markdown.extend([f"[[PAGE {page_number}]]", ""])
        section = "Unknown"
        page_chars = 0
        for block in page.get("blocks", []):
            rows, section = split_paragraphs_from_block(block, section)
            for para_section, text in rows:
                paragraph_number += 1
                page_paragraph_number += 1
                paragraph_id = f"p{page_number}-k{page_paragraph_number}"
                if corpus_parts:
                    corpus_offset += 2  # two newlines between corpus paragraphs
                start = corpus_offset
                end = start + len(text)
                corpus_parts.append(text)
                corpus_offset = end
                sentences = sentence_spans(text, start, paragraph_id)
                for sentence in sentences:
                    page_sentence_number += 1
                    sentence["sentence_id"] = (
                        f"{case_id}-p{page_number}-s{page_sentence_number}"
                    )
                row = {
                    "paragraph_id": paragraph_id, "page": page_number,
                    "section": para_section, "text": text,
                    "char_start": start, "char_end": end,
                    "sentences": sentences,
                }
                paragraphs.append(row)
                page_chars += len(text)
                markdown.extend([f"[[SECTION: {para_section}]]", f"[[PARA {paragraph_id}]]", text, ""])
                caption_match = re.match(r"^(Fig(?:ure)?\.?\s*[\w.-]+|Table\s+[\w.-]+)\s*[:.]?\s*(.*)$",
                                         text, re.I)
                if caption_match:
                    kind = "table" if caption_match.group(1).lower().startswith("table") else "figure"
                    caption_rows.append({
                        "id": f"{kind}-p{page_number}-c{len(caption_rows) + 1}",
                        "kind": kind, "page": page_number, "paragraph_id": paragraph_id,
                        "label": caption_match.group(1), "caption": text,
                    })
        for image in page.get("images", []):
            image_rows.append(image)
        pages_out.append({"page": page_number, "characters": page_chars,
                          "embedded_image_count": len(page.get("images", []))})

    corpus = "\n\n".join(corpus_parts)
    # Guard the global offset contract if there are no paragraphs or unusual input.
    calculated = 0
    for row in paragraphs:
        if calculated:
            calculated += 2
        assert row["char_start"] == calculated
        assert corpus[row["char_start"]:row["char_end"]] == row["text"]
        calculated = row["char_end"]

    (work / "extracted_text.md").write_text("\n".join(markdown).rstrip() + "\n", encoding="utf-8")
    (work / "verification_corpus.txt").write_text(corpus + ("\n" if corpus else ""), encoding="utf-8")
    write_jsonl(work / "paragraphs.jsonl", paragraphs)

    ft_lines = ["# Figures and tables", "",
                "Only detected caption text and image placement are reported; no missing content is inferred.", ""]
    if not caption_rows and not image_rows:
        ft_lines.append("No figure/table captions or embedded images detected.")
    for caption in caption_rows:
        ft_lines.extend([f"## {caption['label']} (page {caption['page']})",
                         f"ID: {caption['id']}; paragraph: {caption['paragraph_id']}", caption["caption"], ""])
    for image in image_rows:
        ft_lines.append(f"- Embedded image `{image['figure_id']}` on page {image['page']} (xref {image['xref']}).")
    (work / "figures_tables.md").write_text("\n".join(ft_lines).rstrip() + "\n", encoding="utf-8")

    total_chars = sum(len(p["text"]) for p in paragraphs)
    page_count = len(extracted["pages"])
    average = total_chars / page_count if page_count else 0.0
    no_text = page_count == 0 or total_chars < MIN_TOTAL_CHARS or average < MIN_AVERAGE_CHARS
    return {
        "status": "cannot_determine" if no_text else "success",
        "reason": "NO_TEXT_LAYER" if no_text else None,
        "page_count": page_count,
        "paragraph_count": len(paragraphs),
        "total_characters": total_chars,
        "average_characters_per_page": average,
        "pages": pages_out,
        "caption_candidates": caption_rows,
        "embedded_images": image_rows,
        "corpus_normalization": "Unicode NFC; all whitespace runs collapsed to one ASCII space; offsets are zero-based [start,end) in normalized verification_corpus.txt",
    }


def run_extraction(pdf: Path, work: Path, case_id: str | None = None) -> dict[str, Any]:
    work.mkdir(parents=True, exist_ok=True)
    if case_id is None:
        case_id = "document"
        context_path = work / "run_context.json"
        if context_path.is_file():
            try:
                case_id = str(json.loads(context_path.read_text(encoding="utf-8")).get("case_id") or "document")
            except (OSError, json.JSONDecodeError):
                case_id = "document"
    attempts: list[dict[str, Any]] = []
    selected: dict[str, Any] | None = None
    selected_name: str | None = None
    selected_stats: dict[str, Any] | None = None
    extractors = (("pymupdf", extract_pymupdf), ("pypdf", extract_pypdf), ("pdftotext", extract_pdftotext))
    for name, function in extractors:
        try:
            candidate = function(pdf)
            stats = materialize(candidate, work, case_id)
            attempts.append({"extractor": name, "error": None,
                             "total_characters": stats["total_characters"],
                             "average_characters_per_page": stats["average_characters_per_page"]})
            if selected is None or stats["total_characters"] > (selected_stats or {}).get("total_characters", -1):
                # Temporarily retain the richest extraction in case every method is sparse.
                selected, selected_name, selected_stats = candidate, name, stats
            if stats["status"] == "success":
                selected, selected_name, selected_stats = candidate, name, stats
                break
        except Exception as exc:  # fallback requires containing extractor failures
            attempts.append({"extractor": name, "error": f"{type(exc).__name__}: {exc}"})
    if selected is None or selected_stats is None:
        # Deterministic empty artifacts, with extractor errors rather than invented text.
        selected = {"pages": [], "metadata": clean_metadata({})}
        selected_stats = materialize(selected, work, case_id)
        selected_name = None
    else:
        # Rewrite artifacts for the selected extractor (a later sparse fallback may
        # have been tried and must not overwrite a richer prior extraction).
        selected_stats = materialize(selected, work, case_id)
    metadata = clean_metadata(selected.get("metadata"))
    first_page_text = ""
    if selected.get("pages"):
        first_page_text = normalize_text(" ".join(selected["pages"][0].get("blocks", [])))
    if not metadata.get("doi"):
        doi_match = re.search(r"\b10\.\d{4,9}/[^\s\"<>]+", first_page_text, re.I)
        if doi_match:
            metadata["doi"] = doi_match.group(0).rstrip(".,;)]:}")
    if not metadata.get("year"):
        year_match = re.search(r"\b(?:published|publication date|copyright)\b[^\n]{0,80}?\b((?:19|20)\d{2})\b",
                               first_page_text, re.I)
        if year_match:
            metadata["year"] = year_match.group(1)
    result = {
        "status": selected_stats["status"],
        "reason": selected_stats["reason"] if selected_stats["reason"] else (None if selected_name else "PDF_EXTRACTION_FAILED"),
        "extractor": selected_name,
        "extractor_attempts": attempts,
        "pdf_path": str(pdf.resolve()),
        "pdf_sha256": sha256_file(pdf),
        "extracted_at": utc_now(),
        "metadata": metadata,
        **selected_stats,
    }
    if result["status"] == "cannot_determine" and not result["reason"]:
        result["reason"] = "PDF_EXTRACTION_FAILED"
    files = {
        "extracted_text": "extracted_text.md", "figures_tables": "figures_tables.md",
        "paragraphs": "paragraphs.jsonl", "verification_corpus": "verification_corpus.txt",
    }
    result["files"] = files
    write_json(work / "extraction.json", result)
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pdf", required=True, help="Input PDF path")
    parser.add_argument("--work", default="/app/work", help="Artifact directory (default: /app/work)")
    parser.add_argument("--case-id", default=None, help="Case ID prefix for stable sentence IDs; otherwise read work/run_context.json")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    pdf = Path(args.pdf)
    if not pdf.is_file():
        print(f"ERROR: PDF not found: {pdf}", file=sys.stderr)
        return 2
    result = run_extraction(pdf, Path(args.work), args.case_id)
    print(json.dumps({"status": result["status"], "reason": result["reason"],
                      "extractor": result["extractor"], "characters": result["total_characters"]},
                     ensure_ascii=False, sort_keys=True))
    return 0 if result["status"] == "success" else 4


if __name__ == "__main__":
    raise SystemExit(main())
