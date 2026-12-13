#!/usr/bin/env python3
"""Extract a real PDF text layer with page markers and page-coverage warnings."""

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--remaining-seconds", type=float, default=120.0, help="remaining run budget used to cap the 120-second default timeout")
    args = parser.parse_args()

    if not args.pdf.is_file():
        print(f"extract error: PDF not found: {args.pdf}", file=sys.stderr)
        return 2
    if args.remaining_seconds <= 0:
        print("extract error: no run time remains; freeze outputs and degrade", file=sys.stderr)
        return 2
    executable = shutil.which("pdftotext")
    if executable is None:
        print("extract error: pdftotext is unavailable; use the declared OCR fallback", file=sys.stderr)
        return 3
    timeout = min(120.0, args.remaining_seconds)

    try:
        completed = subprocess.run(
            [executable, "-layout", "-enc", "UTF-8", str(args.pdf), "-"],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        print(f"extract error: pdftotext exceeded {timeout:.1f} seconds", file=sys.stderr)
        return 4
    except OSError as exc:
        print(f"extract error: could not execute pdftotext: {exc}", file=sys.stderr)
        return 3
    if completed.returncode != 0:
        message = completed.stderr.decode("utf-8", errors="replace").strip()
        print(f"extract error: pdftotext failed: {message}", file=sys.stderr)
        return 5

    try:
        text = completed.stdout.decode("utf-8", errors="strict")
    except UnicodeError as exc:
        print(f"extract error: invalid UTF-8 from pdftotext: {exc}", file=sys.stderr)
        return 6
    pages = text.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    character_counts = [len(re.sub(r"\s+", "", page)) for page in pages]
    if not pages or not any(character_counts):
        print("extract error: no usable text layer; declare OCR fallback and its limits", file=sys.stderr)
        return 7

    empty_pages = [index for index, count in enumerate(character_counts, start=1) if count == 0]
    low_text_pages = [index for index, count in enumerate(character_counts, start=1) if 0 < count < 20]
    marked = []
    for number, page in enumerate(pages, start=1):
        marked.append(f"===== PAGE {number} =====\n{page.strip()}\n")
    try:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text("\n".join(marked), encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        print(f"extract error: could not write output: {exc}", file=sys.stderr)
        return 8

    review_required = bool(empty_pages or low_text_pages)
    print(json.dumps({
        "status": "ok_with_page_warnings" if review_required else "ok",
        "pdf": str(args.pdf),
        "output": str(args.output),
        "pages": len(pages),
        "characters": sum(character_counts),
        "page_nonwhitespace_characters": character_counts,
        "empty_pages": empty_pages,
        "low_text_pages_under_20_characters": low_text_pages,
        "page_review_required": review_required,
        "required_action": "OCR or visually inspect listed pages, or record a source-based reason they carry no needed text; unresolved coverage enters uncertainty" if review_required else "none",
        "method": "pdftotext -layout -enc UTF-8",
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
