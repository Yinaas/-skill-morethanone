#!/usr/bin/env python3
"""Check the challenge's text-only Skill or submission resource limits.

Usage: python3 checks/check_package.py /path/to/package
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

CREDENTIAL_PATTERNS = [re.compile(r"asp_[a-fA-F0-9]{24,}"), re.compile(r"sk-[A-Za-z0-9_-]{20,}"), re.compile(r"AKIA[0-9A-Z]{16}"), re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")]


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: check_package.py PACKAGE_DIRECTORY", file=sys.stderr)
        return 2
    root = Path(sys.argv[1])
    findings: list[str] = []
    files = []
    if not root.is_dir():
        print(json.dumps({"passed": False, "errors": ["Not a directory"]}))
        return 1
    for path in root.rglob("*"):
        if path.is_symlink():
            findings.append(f"Symlink prohibited: {path.relative_to(root)}")
        elif path.is_file():
            files.append(path)
    if len(files) > 50:
        findings.append(f"Too many files: {len(files)} > 50")
    total = 0
    for path in files:
        relative = path.relative_to(root)
        size = path.stat().st_size
        total += size
        if size > 500 * 1024:
            findings.append(f"File too large: {relative} = {size}")
        if any(part in {"__pycache__", ".git", ".pytest_cache"} for part in relative.parts):
            findings.append(f"Cache/VCS content prohibited in deliverable: {relative}")
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError) as exc:
            findings.append(f"Not readable UTF-8 text: {relative}: {exc}")
            continue
        if "\x00" in text:
            findings.append(f"NUL/binary content: {relative}")
        for pattern in CREDENTIAL_PATTERNS:
            if pattern.search(text):
                findings.append(f"Potential credential in {relative}")
        if re.search(r"/(?:bohr-workspace|run/csi/mount-root|home/[^\s/]+|Users/[^\s/]+)/", text):
            findings.append(f"Environment-specific absolute path in {relative}")
    if total > 2 * 1024 * 1024:
        findings.append(f"Total package too large: {total} > {2 * 1024 * 1024}")
    skill = root / "SKILL.md"
    if not skill.exists():
        findings.append("Missing SKILL.md at package root")
    else:
        text = skill.read_text(encoding="utf-8")
        if not text.startswith("---\n") or "\nname: evidence-literature-graph\n" not in "\n" + text or "\ndescription:" not in text.split("---", 2)[1]:
            findings.append("SKILL.md frontmatter lacks required name/description")
    print(json.dumps({"passed": not findings, "file_count": len(files), "total_bytes": total, "findings": findings}, ensure_ascii=False, indent=2))
    return 0 if not findings else 1


if __name__ == "__main__":
    sys.exit(main())
