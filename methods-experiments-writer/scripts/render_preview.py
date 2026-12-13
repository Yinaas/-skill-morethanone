#!/usr/bin/env python3
"""S6: render an honest HTML/PDF/PNG preview using only available local tools."""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def inline_markup(text: str) -> str:
    escaped = html.escape(text)
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"\[([^]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', escaped)
    return escaped


def markdown_to_html(text: str, title: str) -> str:
    """Small, deterministic fallback; not a complete Markdown implementation."""
    body = []
    in_code = False
    in_list = False
    in_table = False
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.strip().startswith("```"):
            if in_list:
                body.append("</ul>"); in_list = False
            if in_table:
                body.append("</table>"); in_table = False
            body.append("</code></pre>" if in_code else "<pre><code>")
            in_code = not in_code
            continue
        if in_code:
            body.append(html.escape(line) + "\n")
            continue
        if re.match(r"^\s*\|.*\|\s*$", line):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
                continue
            if not in_table:
                body.append("<table>"); in_table = True
            body.append("<tr>" + "".join(f"<td>{inline_markup(cell)}</td>" for cell in cells) + "</tr>")
            continue
        if in_table:
            body.append("</table>"); in_table = False
        heading = re.match(r"^(#{1,6})\s+(.+)$", line)
        if heading:
            if in_list:
                body.append("</ul>"); in_list = False
            level = len(heading.group(1))
            body.append(f"<h{level}>{inline_markup(heading.group(2))}</h{level}>")
        elif re.match(r"^\s*[-*+]\s+", line):
            if not in_list:
                body.append("<ul>"); in_list = True
            body.append("<li>" + inline_markup(re.sub(r"^\s*[-*+]\s+", "", line)) + "</li>")
        elif not line.strip():
            if in_list:
                body.append("</ul>"); in_list = False
        else:
            body.append(f"<p>{inline_markup(line)}</p>")
    if in_list:
        body.append("</ul>")
    if in_table:
        body.append("</table>")
    if in_code:
        body.append("</code></pre>")
    return """<!doctype html>
<html lang="zh"><head><meta charset="utf-8"><title>""" + html.escape(title) + """</title>
<style>body{max-width:960px;margin:2rem auto;padding:0 1.5rem;font-family:serif;line-height:1.55}table{border-collapse:collapse;width:100%}td,th{border:1px solid #888;padding:.35rem;vertical-align:top}pre{white-space:pre-wrap;background:#f4f4f4;padding:1rem}code{overflow-wrap:anywhere}</style>
</head><body>""" + "\n".join(body) + "</body></html>\n"


def run(command: list[str], timeout: int = 90) -> tuple[bool, str]:
    environment = os.environ.copy()
    environment["SOURCE_DATE_EPOCH"] = "0"
    environment["TZ"] = "UTC"
    try:
        completed = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, check=False, env=environment)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    message = completed.stderr.decode("utf-8", errors="replace").strip()
    return completed.returncode == 0, message or completed.stdout.decode("utf-8", errors="replace").strip()


def normalize_pdf_identifier(path: Path) -> bool:
    """Replace renderer-random trailer IDs with a content-derived ID, preserving byte length."""
    data = path.read_bytes()
    pattern = re.compile(rb"/ID\s*\[\s*<[0-9A-Fa-f]{32}>\s*<[0-9A-Fa-f]{32}>\s*\]")
    zero_id = b"0" * 32
    normalized, count = pattern.subn(b"/ID[<" + zero_id + b"><" + zero_id + b">]", data)
    if count != 1:
        return False
    content_id = hashlib.sha256(normalized).hexdigest()[:32].encode("ascii")
    final = pattern.sub(b"/ID[<" + content_id + b"><" + content_id + b">]", normalized)
    path.write_bytes(final)
    return True


def discover_cjk_font() -> str | None:
    executable = shutil.which("fc-list")
    if not executable:
        return None
    try:
        completed = subprocess.run(
            [executable, ":lang=zh", "family"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    families = set()
    for line in completed.stdout.decode("utf-8", errors="replace").splitlines():
        families.update(item.strip() for item in line.split(",") if item.strip())
    for preferred in ("Noto Sans CJK SC", "Noto Serif CJK SC", "Droid Sans Fallback", "AR PL UMing CN"):
        if preferred in families:
            return preferred
    return sorted(families)[0] if families else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="Actual editable manuscript or Office artifact")
    parser.add_argument("--output-dir", default="/app/output")
    parser.add_argument("--work-dir", default="/app/work")
    args = parser.parse_args()
    source = Path(args.input).resolve()
    output = Path(args.output_dir).resolve()
    work = Path(args.work_dir).resolve()
    if not source.is_file():
        print(f"render_preview: input is missing: {source}", file=sys.stderr)
        return 2
    output.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    suffix = source.suffix.lower()
    html_path = output / f"{source.stem}.preview.html"
    pdf_path = output / f"{source.stem}.preview.pdf"
    png_path = output / f"{source.stem}.preview-1.png"
    attempts = []
    errors = []

    if suffix == ".pdf":
        pdf_path = source
    elif suffix in {".docx", ".pptx", ".odt", ".odp"}:
        executable = shutil.which("libreoffice") or shutil.which("soffice")
        if executable:
            ok, message = run([executable, "--headless", "--convert-to", "pdf", "--outdir", str(output), str(source)])
            attempts.append({"tool": Path(executable).name, "ok": ok, "message": message[-1000:]})
            generated = output / f"{source.stem}.pdf"
            if ok and generated.is_file():
                generated.replace(pdf_path)
            else:
                errors.append(message or "Office conversion did not create a PDF")
        else:
            errors.append("LibreOffice is unavailable; Office preview was not rendered")
    else:
        pandoc = shutil.which("pandoc")
        if pandoc:
            ok, message = run([pandoc, str(source), "--standalone", "--metadata", f"title={source.stem}", "-o", str(html_path)])
            attempts.append({"tool": "pandoc-html", "ok": ok, "message": message[-1000:]})
            if not ok:
                errors.append(message)
        if not html_path.is_file():
            if suffix in {".md", ".markdown", ".txt", ".tex"}:
                text = source.read_text(encoding="utf-8")
                html_path.write_text(markdown_to_html(text, source.stem), encoding="utf-8")
                attempts.append({"tool": "stdlib-html", "ok": True, "message": "local fallback renderer"})
            elif suffix in {".html", ".htm"}:
                shutil.copyfile(source, html_path)
                attempts.append({"tool": "HTML copy", "ok": True, "message": "source already HTML"})
        weasyprint = shutil.which("weasyprint")
        if html_path.is_file() and weasyprint:
            ok, message = run([weasyprint, str(html_path), str(pdf_path)])
            attempts.append({"tool": "weasyprint", "ok": ok, "message": message[-1000:]})
            if not ok:
                errors.append(message)
        elif html_path.is_file() and pandoc:
            engine = shutil.which("xelatex") or shutil.which("pdflatex") or shutil.which("lualatex")
            if engine:
                command = [pandoc, str(html_path), "--pdf-engine", engine]
                if Path(engine).name in {"xelatex", "lualatex"}:
                    cjk_font = discover_cjk_font()
                    if cjk_font:
                        command.extend(["-V", f"mainfont={cjk_font}"])
                command.extend(["-o", str(pdf_path)])
                ok, message = run(command)
                attempts.append({"tool": f"pandoc-{Path(engine).name}", "ok": ok, "message": message[-1000:]})
                if not ok:
                    errors.append(message)
            else:
                errors.append("No local PDF engine; HTML preview retained")
        elif not html_path.is_file():
            errors.append("No supported HTML fallback for this input type")

    if pdf_path.is_file():
        if pdf_path != source and normalize_pdf_identifier(pdf_path):
            attempts.append({"tool": "content-derived PDF ID", "ok": True, "message": "deterministic trailer identifier"})
        pdftoppm = shutil.which("pdftoppm")
        if pdftoppm:
            prefix = str(png_path.with_suffix(""))
            ok, message = run([pdftoppm, "-f", "1", "-singlefile", "-png", str(pdf_path), prefix])
            attempts.append({"tool": "pdftoppm", "ok": ok, "message": message[-1000:]})
            if not ok:
                errors.append(message)
        else:
            errors.append("pdftoppm is unavailable; PDF preview retained without PNG")
    if pdf_path.is_file():
        status = "rendered"
    elif html_path.is_file():
        status = "html_only"
    else:
        status = "unavailable"
    artifacts = [str(path) for path in (html_path, pdf_path, png_path) if path.is_file()]
    report = {
        "schema_version": "1.0", "input": str(source), "status": status,
        "artifacts": artifacts, "attempts": attempts, "errors": errors,
        "limitation": None if status == "rendered" else "PDF/PNG preview unavailable; inspect the real HTML preview and recorded tool limitations.",
    }
    write_json(work / "preview_report.json", report)
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
