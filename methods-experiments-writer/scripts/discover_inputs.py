#!/usr/bin/env python3
"""S1: inventory real input files and extract text without network access."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET

TEXT_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".tex", ".bib", ".json", ".jsonl",
    ".yaml", ".yml", ".toml", ".csv", ".tsv", ".log", ".py", ".sh",
    ".ini", ".cfg", ".conf", ".xml", ".html", ".htm", ".r", ".java",
    ".cpp", ".c", ".h", ".js", ".ts", ".sql", ".ipynb",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def decode_text(data: bytes) -> str:
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"text is not valid UTF-8: {exc}") from exc


def extract_pdf(path: Path) -> tuple[str, str]:
    executable = shutil.which("pdftotext")
    if executable:
        completed = subprocess.run(
            [executable, "-layout", str(path), "-"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60, check=False,
        )
        if completed.returncode == 0:
            text = decode_text(completed.stdout)
            if text.strip():
                return text, "pdftotext -layout"
        error = completed.stderr.decode("utf-8", errors="replace").strip()
    else:
        error = "pdftotext is unavailable"
    try:
        import pypdf  # type: ignore
    except ImportError as exc:
        raise ValueError(error + "; pypdf is unavailable") from exc
    try:
        reader = pypdf.PdfReader(str(path))
        pages = [(page.extract_text() or "") for page in reader.pages]
    except Exception as exc:  # library-specific parse errors are reported as gaps
        raise ValueError(error + f"; pypdf failed: {exc}") from exc
    text = "\f".join(pages)
    if not text.strip():
        raise ValueError(error + "; pypdf returned no text")
    return text, "pypdf"


def extract_office_xml(path: Path) -> tuple[str, str]:
    try:
        with zipfile.ZipFile(path) as archive:
            if path.suffix.lower() == ".docx":
                names = ["word/document.xml"]
            elif path.suffix.lower() == ".pptx":
                names = sorted(
                    (name for name in archive.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)),
                    key=lambda name: int(re.search(r"(\d+)", Path(name).stem).group(1)),
                )
            else:
                raise ValueError("unsupported Office format")
            chunks = []
            for name in names:
                root = ET.fromstring(archive.read(name))
                paragraphs = []
                for element in root.iter():
                    if element.tag.endswith("}t") and element.text:
                        paragraphs.append(element.text)
                    elif element.tag.endswith("}p"):
                        paragraphs.append("\n")
                chunks.append("".join(paragraphs))
            text = "\f".join(chunks)
    except (OSError, KeyError, zipfile.BadZipFile, ET.ParseError) as exc:
        raise ValueError(f"Office XML extraction failed: {exc}") from exc
    if not text.strip():
        raise ValueError("Office XML extraction returned no text")
    return text, "stdlib Office XML"


def classify_role(path: Path, text: str) -> str:
    """Use content for the decision; a filename only supplies a draft hint."""
    suffix = path.suffix.lower()
    lower_name = path.name.lower()
    if suffix in {".json", ".jsonl", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".csv", ".tsv"}:
        return "structured_source"
    if suffix in {".py", ".sh", ".r", ".java", ".cpp", ".c", ".h", ".js", ".ts", ".sql", ".ipynb"}:
        return "code_source"
    if suffix == ".log":
        return "log_source"
    if suffix == ".pdf":
        return "document_source"
    if suffix in {".md", ".markdown", ".tex", ".docx", ".pptx"}:
        has_heading = bool(re.search(r"(?m)^\s{0,3}#{1,6}\s+\S|\\(?:sub)*section\*?\{", text))
        prose_lines = [line for line in text.splitlines() if len(line.strip()) >= 60]
        draft_hint = any(token in lower_name for token in ("draft", "manuscript", "section", "草稿", "正文"))
        if has_heading and (draft_hint or len(prose_lines) >= 3):
            return "draft"
    return "text_source"


def parse_file(path: Path) -> tuple[str, str]:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return extract_pdf(path)
    if suffix in {".docx", ".pptx"}:
        return extract_office_xml(path)
    data = path.read_bytes()
    if suffix in TEXT_EXTENSIONS or b"\x00" not in data[:4096]:
        return decode_text(data), "UTF-8 text"
    raise ValueError(f"unsupported binary file type: {suffix or 'no extension'}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-root", default="/input", help="Root containing actual case materials")
    parser.add_argument("--case", default="/input/case.json", help="Path to case.json")
    parser.add_argument("--task", default="/input/task.md", help="Path to task.md")
    parser.add_argument("--work-dir", default="/app/work", help="Directory for deterministic intermediate files")
    args = parser.parse_args()
    root = Path(args.input_root).resolve()
    case_path = Path(args.case).resolve()
    task_path = Path(args.task).resolve()
    work = Path(args.work_dir).resolve()
    if not root.is_dir():
        parser.error(f"input root is not a directory: {root}")
    if not case_path.is_file():
        parser.error(f"case file is missing: {case_path}")
    try:
        case = json.loads(case_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        parser.error(f"cannot read case.json: {exc}")
    work.mkdir(parents=True, exist_ok=True)
    parsed_dir = work / "parsed"
    parsed_dir.mkdir(parents=True, exist_ok=True)

    records = []
    issues = []
    excluded = {case_path, task_path}
    if not task_path.is_file():
        issues.append({"kind": "missing_task", "path": str(task_path), "error": "task.md is missing"})

    for current, directories, filenames in os.walk(root, followlinks=False):
        directories[:] = sorted(d for d in directories if not (Path(current) / d).is_symlink())
        for filename in sorted(filenames):
            path = (Path(current) / filename).resolve()
            if path in excluded:
                continue
            try:
                relative = path.relative_to(root).as_posix()
            except ValueError:
                issues.append({"kind": "path_outside_input", "path": str(path), "error": "resolved path escapes input root"})
                continue
            record = {
                "path": str(path), "relative_path": relative, "extension": path.suffix.lower(),
                "size_bytes": path.stat().st_size, "sha256": sha256_file(path),
                "role": "unknown", "parse_status": "failed", "text_path": None,
                "parser": None, "error": None,
            }
            if path.is_symlink():
                record["error"] = "symbolic links are not read"
                issues.append({"kind": "symlink", "path": relative, "error": record["error"]})
                records.append(record)
                continue
            try:
                text, parser_name = parse_file(path)
                record["role"] = classify_role(path, text)
                record["parser"] = parser_name
                record["parse_status"] = "parsed"
                digest = hashlib.sha256(relative.encode("utf-8")).hexdigest()[:16]
                text_path = parsed_dir / f"{digest}.txt"
                text_path.write_text(text, encoding="utf-8")
                record["text_path"] = str(text_path)
                record["line_count"] = len(text.splitlines())
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                record["error"] = str(exc)
                issues.append({"kind": "parse_failure", "path": relative, "error": str(exc)})
            records.append(record)

    declared = case.get("materials", [])
    if isinstance(declared, dict):
        declared = [{"path": key, **(value if isinstance(value, dict) else {})} for key, value in declared.items()]
    if isinstance(declared, list):
        for item in declared:
            if isinstance(item, str):
                item = {"path": item, "required": True}
            if not isinstance(item, dict) or not item.get("required", True):
                continue
            declared_name = item.get("path", item.get("relative_path"))
            if not isinstance(declared_name, str) or not declared_name:
                continue
            candidate = (root / declared_name).resolve()
            try:
                candidate.relative_to(root)
            except ValueError:
                issues.append({"kind": "invalid_material_path", "path": declared_name, "error": "declared path escapes input root"})
                continue
            if not candidate.is_file():
                issues.append({"kind": "missing_material", "path": declared_name, "error": "required material declared by case.json is missing"})

    inventory = {
        "schema_version": "1.0", "case_id": case.get("case_id", case.get("id")),
        "input_root": str(root), "case_path": str(case_path), "task_path": str(task_path),
        "task_text": task_path.read_text(encoding="utf-8") if task_path.is_file() else "",
        "files": sorted(records, key=lambda item: item["relative_path"]), "issues": issues,
    }
    write_json(work / "inventory.json", inventory)
    summary = {
        "inventory": str(work / "inventory.json"), "case_id": inventory["case_id"],
        "files": len(records), "parsed": sum(r["parse_status"] == "parsed" for r in records),
        "failed": sum(r["parse_status"] != "parsed" for r in records),
        "drafts": sum(r["role"] == "draft" for r in records), "issues": len(issues),
    }
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:
        raise SystemExit(1)
