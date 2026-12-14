#!/usr/bin/env python3
"""Validate the text-only Skill submission without creating cache files."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SECRET_PATTERNS = [
    re.compile(r"\basp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
]
BINARY_SUFFIXES = {".pdf", ".ppt", ".pptx", ".doc", ".docx", ".png", ".jpg", ".jpeg", ".gif", ".zip", ".pyc"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", default="/skills/weekly-skill")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    errors = []
    warnings = []
    files = sorted(p for p in root.rglob("*") if p.is_file() or p.is_symlink())
    if len(files) > 50:
        errors.append(f"file count {len(files)} > 50")
    total = 0
    for path in files:
        relative = path.relative_to(root)
        if path.is_symlink():
            errors.append(f"symlink forbidden: {relative}")
            continue
        size = path.stat().st_size
        total += size
        if size > 500 * 1024:
            errors.append(f"file >500KB: {relative} ({size})")
        if path.suffix.lower() in BINARY_SUFFIXES or "__pycache__" in path.parts:
            errors.append(f"binary/cache forbidden: {relative}")
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            errors.append(f"not UTF-8: {relative}")
            continue
        for pattern in SECRET_PATTERNS:
            if pattern.search(text):
                errors.append(f"credential-like content: {relative}")
        if path.suffix == ".py":
            try:
                compile(text, str(path), "exec")
            except SyntaxError as exc:
                errors.append(f"Python syntax: {relative}: {exc}")
    if total > 2 * 1024 * 1024:
        errors.append(f"total bytes {total} > 2MB")
    skill = root / "SKILL.md"
    if not skill.is_file():
        errors.append("SKILL.md missing")
    else:
        text = skill.read_text(encoding="utf-8")
        match = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.S)
        if not match:
            errors.append("SKILL.md YAML frontmatter missing")
        else:
            front = match.group(1)
            if not re.search(r"(?m)^name:\s*[a-z0-9]+(?:-[a-z0-9]+)*\s*$", front):
                errors.append("frontmatter name missing/invalid")
            if not re.search(r"(?m)^description:\s*\S.+$", front):
                errors.append("frontmatter description missing")
    for required in ("README.md", "SUBMISSION.md", "GITHUB_URL.txt", "examples/minimal_example.md"):
        if not (root / required).is_file():
            errors.append(f"required file missing: {required}")
    print(json.dumps({"root": str(root), "files": len(files), "bytes": total, "errors": errors, "warnings": warnings, "status": "passed" if not errors else "failed"}, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
