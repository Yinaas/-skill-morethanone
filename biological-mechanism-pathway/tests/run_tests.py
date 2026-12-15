#!/usr/bin/env python3
"""Repeatable V3 test runner with explicit expected/actual evidence."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
VERSION = "3.0.0"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run V3 unit/negative/adversarial/regression and package-limit checks")
    parser.add_argument("--output", help="Write a machine-readable test report")
    args = parser.parse_args()
    checks = []

    def record(name: str, expected: str, actual: str, passed: bool, evidence: str) -> None:
        checks.append({"name": name, "expected": expected, "actual": actual, "status": "passed" if passed else "failed", "evidence": evidence})
        print(f"{'PASS' if passed else 'FAIL'} {name}: {actual}")

    files = [path for path in ROOT.rglob("*") if path.is_file() and not path.is_symlink()]
    symlinks = [str(path.relative_to(ROOT)) for path in ROOT.rglob("*") if path.is_symlink()]
    caches = [str(path.relative_to(ROOT)) for path in ROOT.rglob("*") if "__pycache__" in path.parts or path.suffix == ".pyc"]
    oversize = [str(path.relative_to(ROOT)) for path in files if path.stat().st_size >= 500_000]
    total = sum(path.stat().st_size for path in files)
    record("package.file_count", "<=50 UTF-8 files", str(len(files)), len(files) <= 50, "recursive package inventory")
    record("package.total_bytes", "<=2,000,000 bytes", str(total), total <= 2_000_000, "sum of regular file sizes")
    record("package.per_file_bytes", "every file <500,000 bytes", str(oversize), not oversize, "stat per regular file")
    record("package.no_symlinks", "no symlinks", str(symlinks), not symlinks, "recursive lstat inventory")
    record("package.no_caches", "no __pycache__/.pyc", str(caches), not caches, "recursive path inventory")
    utf8_errors = []
    json_errors = []
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            utf8_errors.append(f"{path.relative_to(ROOT)}: {exc}")
            continue
        if path.suffix == ".json":
            try:
                json.loads(text)
            except json.JSONDecodeError as exc:
                json_errors.append(f"{path.relative_to(ROOT)}: {exc}")
    record("package.utf8", "all package files valid UTF-8", str(utf8_errors), not utf8_errors, "strict UTF-8 decode")
    record("package.json", "all JSON parses", str(json_errors), not json_errors, "Python strict JSON parser")
    with tempfile.TemporaryDirectory() as temporary:
        environment = dict(os.environ, PYTHONPYCACHEPREFIX=str(Path(temporary) / "pycache"))
        compiled = subprocess.run([sys.executable, "-m", "py_compile", *[str(path) for path in ROOT.glob("scripts/*.py")], *[str(path) for path in ROOT.glob("tests/*.py")]], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=environment)
        record("package.python_compile", "all Python compiles", f"returncode={compiled.returncode}", compiled.returncode == 0, compiled.stderr[-1000:])
    for test_file in ("test_semantics.py", "test_regression.py"):
        completed = subprocess.run([sys.executable, str(ROOT / "tests" / test_file)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=600)
        record(f"tests.{test_file}", "unittest return code 0", f"returncode={completed.returncode}", completed.returncode == 0, (completed.stdout + completed.stderr)[-6000:])
    failed = [check for check in checks if check["status"] != "passed"]
    result = {"schema_version": "1", "generator_version": VERSION, "status": "passed" if not failed else "failed", "summary": {"checks": len(checks), "passed": len(checks) - len(failed), "failed": len(failed)}, "checks": checks, "scope": "Synthetic software tests only. No formal Benchmark case, scientific truth score, or hidden-case completion is claimed."}
    if args.output:
        output = Path(args.output).expanduser().resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = output.with_name(f".{output.name}.tmp-{os.getpid()}")
        temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, output)
        print(f"Report: {output}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
