#!/usr/bin/env python3
"""Validate the static submission contract without network access."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

REQUIRED = [
    "SKILL.md", "GITHUB_URL.txt", "resources/ir_schema.json", "resources/glyph_library.md",
    "resources/layout_templates.md", "resources/export_checklist.json", "resources/templates/figure_skeleton.svg",
    "resources/scripts/run_pipeline.py", "resources/scripts/validate_ir.py",
    "resources/scripts/render_svg.py", "resources/scripts/export_diagram.py", "resources/scripts/edit_svg.py",
    "resources/scripts/common.py", "resources/scripts/extract_materials.py", "resources/scripts/finalize_result.py",
    "resources/scripts/check_package.py", "resources/examples/run.md", "resources/examples/case.json",
    "resources/examples/ir.json", "resources/examples/materials.txt", "resources/examples/task.md",
    "resources/examples/contract-values.json", "resources/prompts/extract.md", "resources/prompts/layout.md",
    "resources/prompts/audit.md", "docs/USAGE.md", "docs/LIMITATIONS.md", "docs/FAILURE_MODES.md",
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", default="/app/submission")
    parser.add_argument("--allow-github-placeholder", action="store_true")
    parser.add_argument("--expected-skill-name", default="editable-graphical-abstract", help="Temporary migration/testing override; production default is the future Skill name")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    errors = []
    if not root.is_dir():
        errors.append(f"Missing root {root}")
        files = []
    else:
        files = sorted(path for path in root.rglob("*") if path.is_file() or path.is_symlink())
    for relative in REQUIRED:
        if not (root / relative).is_file():
            errors.append(f"Missing required file: {relative}")
    if len(files) > 50:
        errors.append(f"Too many files: {len(files)} > 50")
    total = 0
    for path in files:
        if path.is_symlink():
            errors.append(f"Symlink forbidden: {path.relative_to(root)}")
            continue
        size = path.stat().st_size
        total += size
        if size > 500 * 1024:
            errors.append(f"File too large: {path.relative_to(root)} ({size})")
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            errors.append(f"Not UTF-8: {path.relative_to(root)}")
            continue
        if path.suffix == ".json":
            try:
                json.loads(text)
            except json.JSONDecodeError as exc:
                errors.append(f"Invalid JSON {path.relative_to(root)}: {exc}")
        if path.suffix == ".py":
            try:
                compile(text, str(path), "exec")
            except SyntaxError as exc:
                errors.append(f"Python syntax error {path.relative_to(root)}: {exc}")
        if path.name != "check_package.py" and re.search(r"\b(TODO|TBD|FIXME)\b|此处略|伪代码", text):
            errors.append(f"Placeholder marker in {path.relative_to(root)}")
    if total > 2 * 1024 * 1024:
        errors.append(f"Total size too large: {total} > 2 MiB")
    skill = root / "SKILL.md"
    if skill.exists():
        text = skill.read_text(encoding="utf-8")
        match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
        if not match:
            errors.append("SKILL.md lacks valid frontmatter delimiters")
        else:
            keys = [line.split(":", 1)[0].strip() for line in match.group(1).splitlines() if line and not line.startswith((" ", "-"))]
            if set(keys) != {"name", "description"} or len(keys) != 2:
                errors.append(f"Frontmatter must contain only name/description, got {keys}")
            if f"name: {args.expected_skill_name}" not in match.group(1):
                errors.append(f"Unexpected Skill name; expected {args.expected_skill_name}")
    github = root / "GITHUB_URL.txt"
    if github.exists() and not args.allow_github_placeholder:
        first = github.read_text(encoding="utf-8").splitlines()[0].strip()
        if not re.match(r"^https://github\.com/[^/]+/[^/]+(?:/.*)?$", first):
            errors.append("GITHUB_URL.txt first line is not a concrete public GitHub repository/directory URL")
    report = {"root": str(root), "files": len(files), "bytes": total, "status": "pass" if not errors else "fail", "errors": errors}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
