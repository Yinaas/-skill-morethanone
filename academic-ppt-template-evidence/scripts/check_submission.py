#!/usr/bin/env python3
"""Validate UTF-8 text-only Skill packaging, frontmatter, size, safety and Python syntax."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

import yaml

ALLOWED = {".md", ".py", ".json", ".txt", ".yaml", ".yml", ".toml"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", nargs="?", default=str(Path(__file__).resolve().parents[1]))
    args = ap.parse_args()
    root = Path(args.root).resolve()
    errors = []
    files = [p for p in root.rglob("*") if p.is_file() or p.is_symlink()]
    if len(files) > 50: errors.append(f"too many files: {len(files)} > 50")
    total = 0
    for path in files:
        if path.is_symlink(): errors.append(f"symlink forbidden: {path}"); continue
        size = path.stat().st_size; total += size
        if size > 500 * 1024: errors.append(f"file >500KB: {path}")
        if path.suffix.lower() not in ALLOWED: errors.append(f"non-text extension: {path}")
        try: text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError) as exc: errors.append(f"not UTF-8 text: {path}: {exc}"); continue
        if "\x00" in text: errors.append(f"NUL/binary content: {path}")
        if re.search(r"asp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|-----BEGIN (?:RSA |OPENSSH )?PRIVATE KEY-----", text):
            errors.append(f"potential credential: {path}")
        if path.suffix == ".py":
            try: compile(text, str(path), "exec")
            except SyntaxError as exc: errors.append(f"Python syntax: {path}: {exc}")
    if total > 2 * 1024 * 1024: errors.append(f"total >2MB: {total}")
    skill = root / "SKILL.md"
    if not skill.exists(): errors.append("SKILL.md missing")
    else:
        text = skill.read_text(encoding="utf-8")
        match = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.S)
        if not match: errors.append("invalid YAML frontmatter delimiters")
        else:
            data = yaml.safe_load(match.group(1))
            if set(data or {}) != {"name", "description"}: errors.append("frontmatter must contain only name/description")
            if not isinstance(data, dict) or data.get("name") != "academic-ppt-template-evidence":
                errors.append("unexpected or missing Skill name")
            if not isinstance(data, dict) or len(data.get("description", "")) < 60:
                errors.append("description too short for reliable triggering")
    for required in ("SUBMISSION.md", "GITHUB_URL.txt", "rules/defaults.json", "examples/run_selftest.py"):
        if not (root / required).exists(): errors.append(f"required file missing: {required}")
    github = root / "GITHUB_URL.txt"
    if github.exists():
        first = github.read_text(encoding="utf-8").splitlines()[0] if github.read_text(encoding="utf-8").splitlines() else ""
        if not re.match(r"^https://github\.com/[^\s]+/[^\s]+", first) or "UNSET" in first:
            errors.append("GITHUB_URL.txt first line is not a published GitHub URL")
    print(f"files={len(files)} bytes={total} errors={len(errors)}")
    for error in errors: print("ERROR", error)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
