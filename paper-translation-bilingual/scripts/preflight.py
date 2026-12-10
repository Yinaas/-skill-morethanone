#!/usr/bin/env python3
"""preflight.py -- Step 0: input physical exam. Write preflight.json BEFORE any work.

Routes by format: PDF (pdf-text-tool + optional OCR branch), DOCX (python-docx
styles), LaTeX (source sections), HTML (DOM), plain text (layout_available=false).
Decides native text layer vs OCR, estimates budget, and serves as evidence for
exception handling and documentation completeness. Also records the file hash
used by parse.py's cache.

Usage: python3 preflight.py FILE --out preflight.json [--workdir /app/work]
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def pdf_info(path):
    info = {}
    r = run(["pdfinfo", path])
    for k, pat in [("pages", r"^Pages:\s+(\d+)"), ("encrypted", r"^Encrypted:\s+(\w+)")]:
        m = re.search(pat, r.stdout, re.M)
        if m:
            info[k] = int(m.group(1)) if k == "pages" else (m.group(1).lower() == "yes")
    m = re.search(r"Page\s+1\s+size:\s+([\d.]+)\s*x\s*([\d.]+)", r.stdout) or \
        re.search(r"Page size:\s+([\d.]+)\s*x\s*([\d.]+)", r.stdout)
    if m:
        info["page_width"] = float(m.group(1))
        info["page_height"] = float(m.group(2))
    return info


def pdf_exam(path):
    info = pdf_info(path)
    n = info.get("pages", 0)
    coverage, sizes = [], {}
    counts = {"图": 0, "表": 0, "公式": 0, "引用标记": 0, "参考文献": 0}
    in_refs = False
    for p in range(1, n + 1):
        r = run(["pdftotext", "-f", str(p), "-l", str(p), "-layout", path, "-"])
        txt = r.stdout
        chars = len(re.sub(r"\s", "", txt))
        coverage.append(round(min(1.0, chars / 1500.0), 2))
        counts["图"] += len(re.findall(r"(?im)^\s*(Figure|Fig\.?)\s*\d+", txt))
        counts["表"] += len(re.findall(r"(?im)^\s*Table\s*\d+", txt))
        counts["公式"] += len(re.findall(r"\(\d+[a-z]?\)\s*$", txt, re.M))
        counts["引用标记"] += len(re.findall(r"\[\d+(?:\s*[,–-]\s*\d+)*\]", txt))
        for line in txt.splitlines():
            t = line.strip()
            if t.lower() in ("references", "bibliography") or \
                    t.lower().replace(" ", "") in ("references", "bibliography"):
                in_refs = True
            elif in_refs and t:
                counts["参考文献"] += 1
        rx = run(["pdftohtml", "-xml", "-i", "-hidden", "-nodrm",
                  "-f", str(p), "-l", str(p), path, "/dev/stdout"])
        for m in re.finditer(r'<fontspec id="\d+" size="(\d+)"', rx.stdout):
            s = int(m.group(1))
            sizes[s] = sizes.get(s, 0) + 1
    scan_pages = [i + 1 for i, c in enumerate(coverage) if c < 0.1]
    return {
        "文件": os.path.basename(path), "格式": "pdf",
        "页数": n,
        "逐页文字层覆盖率": coverage,
        "扫描页": scan_pages,
        "页宽": info.get("page_width"), "页高": info.get("page_height"),
        **counts,
        "语言混杂": None, "加密": info.get("encrypted", False),
        "字号序列": sorted(sizes, key=lambda s: -sizes[s])[:8],
        "ocr_pages_needed": scan_pages,
        "route": "ocr" if scan_pages else "native_text_layer",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--out", required=True)
    ap.add_argument("--workdir", default=".")
    a = ap.parse_args()

    ext = os.path.splitext(a.file)[1].lower()
    rep = {"文件哈希": sha256(a.file), "layout_available": True}
    if ext == ".pdf":
        rep.update(pdf_exam(a.file))
    elif ext == ".docx":
        rep.update({"文件": os.path.basename(a.file), "格式": "docx",
                    "route": "python-docx styles"})
    elif ext in (".tex",):
        rep.update({"文件": os.path.basename(a.file), "格式": "latex",
                    "route": "source \\section hierarchy"})
    elif ext in (".html", ".htm"):
        rep.update({"文件": os.path.basename(a.file), "格式": "html", "route": "DOM hierarchy"})
    else:
        rep.update({"文件": os.path.basename(a.file), "格式": ext.lstrip(".") or "txt",
                    "route": "plain text by blank lines", "layout_available": False})
    rep["output_contract_fields"] = "record every field name from /input/case.json here at run time"
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: rep[k] for k in ("格式", "route") if k in rep}, ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
