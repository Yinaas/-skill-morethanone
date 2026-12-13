#!/usr/bin/env python3
"""Manuscript ingestion, sentence spans, stable citation tokens and source locators."""
from __future__ import annotations

import re
import subprocess
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from common import author_key, normalize_doi, normalize_person, normalize_title, sha256_file, sha256_text, similarity

TOKEN_RE = re.compile(r"⟦cite:([^⟧]+)⟧")
GAP_RE = re.compile(r"⟦gap:([^⟧]+)⟧")
NUMERIC_RE = re.compile(r"(?:<sup>)?\[\s*(\d+(?:\s*(?:,|，|;|；|-)\s*\d+)*)\s*\](?:</sup>)?")
CITEKEY_RE = re.compile(r"\\cite\w*\s*\{([^}]+)\}")
FOOTNOTE_RE = re.compile(r"\[\^([^\]]+)\]")
REF_HEADING_RE = re.compile(r"^\s*(?:#{1,6}\s*)?(?:\d+(?:\.\d+)*[.、]?\s*)?(?:参考文献|References?|Bibliography|文献目录)\s*$", re.I)
APPENDIX_RE = re.compile(r"^\s*(?:#{1,6}\s*)?(?:附录|Appendix|Appendices)\b", re.I)
REF_ITEM_RE = re.compile(r"^\s*(?:\[(\d+)\]|(\d+)[.、)])\s*(.+)$", re.S)
EVIDENCE_NOTE_RE = re.compile(r"⟦gap:[^⟧]+⟧")


def paragraph(paragraph_id: str, text: str, locator: str, style: str = "body") -> dict[str, Any]:
    return {"paragraph_id": paragraph_id, "text": text, "locator": locator, "style": style}


def paragraphs_from_text(text: str, source: str) -> list[dict[str, Any]]:
    result = []
    for index, line in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), 1):
        stripped = line.strip()
        style = "heading" if re.match(r"^\s*#{1,6}\s+", line) else "body"
        if re.match(r"^\s*(?:图|表|Figure|Table)\s*\d+", line, re.I):
            style = "caption"
        result.append(paragraph(f"P{index:05d}", line, f"{source}#line={index}", style))
    return result


def read_docx(path: Path, source: str) -> list[dict[str, Any]]:
    with zipfile.ZipFile(path) as archive:
        if "word/document.xml" not in archive.namelist():
            raise ValueError("DOCX lacks word/document.xml")
        root = ET.fromstring(archive.read("word/document.xml"))
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paragraphs = []
    for index, node in enumerate(root.findall(".//w:p", ns), 1):
        pieces = []
        for child in node.iter():
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "t" and child.text:
                pieces.append(child.text)
            elif tag == "tab":
                pieces.append("\t")
            elif tag in {"br", "cr"}:
                pieces.append("\n")
        style_node = node.find("./w:pPr/w:pStyle", ns)
        style_value = style_node.attrib.get(f"{{{ns['w']}}}val", "") if style_node is not None else ""
        style = "heading" if "heading" in style_value.lower() or "标题" in style_value else "body"
        paragraphs.append(paragraph(f"P{index:05d}", "".join(pieces), f"{source}#paragraph={index}", style))
    return paragraphs


def read_pdf(path: Path, source: str, timeout: int = 60) -> list[dict[str, Any]]:
    process = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, timeout=timeout)
    if process.returncode != 0:
        raise ValueError("pdftotext failed: " + process.stderr.decode("utf-8", "replace")[:500])
    text = process.stdout.decode("utf-8", "strict")
    paragraphs = []
    counter = 0
    for page_number, page in enumerate(text.split("\f"), 1):
        if page_number == len(text.split("\f")) and not page.strip():
            continue
        blocks = re.split(r"\n\s*\n", page)
        line_offset = 0
        for block in blocks:
            if not block.strip():
                line_offset += block.count("\n") + 1
                continue
            counter += 1
            clean = "\n".join(line.rstrip() for line in block.split("\n")).strip("\n")
            paragraphs.append(paragraph(f"P{counter:05d}", clean, f"{source}#page={page_number};block={counter}"))
            line_offset += block.count("\n") + 1
    if not paragraphs:
        raise ValueError("PDF yielded no text; OCR or manual extraction is required")
    return paragraphs


def load_manuscript(path: str | Path, source: str | None = None) -> tuple[dict[str, Any], list[dict[str, str]]]:
    target = Path(path)
    label = source or target.name
    errors: list[dict[str, str]] = []
    try:
        suffix = target.suffix.lower()
        if suffix == ".docx":
            paragraphs = read_docx(target, label)
            fmt = "docx"
        elif suffix == ".pdf":
            paragraphs = read_pdf(target, label)
            fmt = "pdf"
        elif suffix in {".md", ".markdown", ".txt", ".tex", ".html"}:
            paragraphs = paragraphs_from_text(target.read_text(encoding="utf-8-sig"), label)
            fmt = suffix.lstrip(".")
        else:
            return {}, [{"code": "MANUSCRIPT_FORMAT_UNSUPPORTED", "message": f"unsupported suffix {suffix}; use editable text/Markdown/DOCX or text PDF", "path": label, "action": "skip_file"}]
        if not any(item["text"].strip() for item in paragraphs):
            raise ValueError("manuscript is empty")
        return {"source_path": label, "format": fmt, "sha256": sha256_file(target), "paragraphs": paragraphs}, errors
    except (OSError, UnicodeDecodeError, ValueError, ET.ParseError, zipfile.BadZipFile, RuntimeError, subprocess.TimeoutExpired) as exc:
        return {}, [{"code": "MANUSCRIPT_READ_ERROR", "message": str(exc), "path": label, "action": "skip_file"}]


def split_reference_section(paragraphs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    body, reference_paragraphs, trailing = [], [], []
    mode = "body"
    for item in paragraphs:
        stripped = item["text"].strip()
        if REF_HEADING_RE.match(stripped):
            mode = "references"
            continue
        if mode == "references" and APPENDIX_RE.match(stripped):
            mode = "trailing"
        if mode == "body":
            body.append(item)
        elif mode == "references":
            if stripped:
                reference_paragraphs.append(item)
        else:
            trailing.append(item)
    return body, reference_paragraphs, trailing


def guess_reference_title(text: str) -> str:
    value = REF_ITEM_RE.sub(lambda m: m.group(3), text.strip(), count=1)
    value = re.sub(r"\b(?:doi\s*:?\s*)?https?://\S+", "", value, flags=re.I)
    year_match = re.search(r"\(\s*(?:19|20|21)\d{2}[a-z]?\s*\)\s*[.。]?\s*", value)
    if year_match:
        remainder = value[year_match.end():]
        return re.split(r"(?<=[^\s])\s*[.。]\s+|\[[A-Z]+(?:/[A-Z]+)?\]", remainder, maxsplit=1)[0].strip(" .。")
    typed = re.search(r"(.+?)\[[A-Z]+(?:/[A-Z]+)?\]", value)
    if typed:
        prefix = typed.group(1)
        parts = re.split(r"[.。]\s*", prefix)
        return parts[-1].strip() if parts else prefix.strip()
    parts = re.split(r"[.。]\s+", value)
    if len(parts) >= 2:
        return parts[1].strip()
    return ""


def parse_reference_items(paragraphs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for para in paragraphs:
        text = para["text"].strip()
        match = REF_ITEM_RE.match(text)
        if match:
            if current:
                items.append(current)
            old_index = int(match.group(1) or match.group(2))
            current = {"old_index": old_index, "text": match.group(3).strip(), "locator": para["locator"],
                       "doi": normalize_doi((re.search(r"(?:doi\s*:?\s*|doi\.org/)(10\.\d{4,9}/[^\s，。；]+)", text, re.I) or [None, ""])[1])}
            current["title_guess"] = guess_reference_title(text)
        elif current:
            current["text"] += " " + text
            if not current.get("doi"):
                doi_match = re.search(r"(?:doi\s*:?\s*|doi\.org/)(10\.\d{4,9}/[^\s，。；]+)", text, re.I)
                if doi_match:
                    current["doi"] = normalize_doi(doi_match.group(1))
        elif text:
            current = {"old_index": len(items) + 1, "text": text, "locator": para["locator"], "doi": "",
                       "title_guess": guess_reference_title(text)}
    if current:
        items.append(current)
    return items


def match_reference_items(items: list[dict[str, Any]], entries: list[dict[str, Any]]) -> tuple[dict[int, str], list[dict[str, Any]]]:
    mapping: dict[int, str] = {}
    audits = []
    for item in items:
        matches, signals = [], []
        if item.get("doi"):
            matches = [entry["entry_id"] for entry in entries if entry.get("doi") == item["doi"]]
            signals = ["doi_exact"]
        if not matches and item.get("title_guess"):
            normalized = normalize_title(item["title_guess"])
            exact = [entry for entry in entries if normalized and normalized in {normalize_title(entry.get("title")), normalize_title(entry.get("title_zh")), normalize_title(entry.get("title_en"))}]
            if len(exact) == 1:
                matches, signals = [exact[0]["entry_id"]], ["title_exact"]
            elif not exact:
                scored = sorted(((similarity(item["title_guess"], entry.get("title", "")), entry) for entry in entries), key=lambda pair: (-pair[0], pair[1]["entry_id"]))
                if scored and scored[0][0] >= 0.90 and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.08):
                    matches, signals = [scored[0][1]["entry_id"]], [f"title_similarity={scored[0][0]:.3f}"]
        if len(matches) == 1:
            mapping[item["old_index"]] = matches[0]
            status = "matched"
        else:
            status = "ambiguous" if matches else "unmatched"
        audits.append({**item, "status": status, "candidate_entry_ids": matches, "signals": signals})
    return mapping, audits


def expand_numeric_group(value: str) -> list[int]:
    numbers: list[int] = []
    for part in re.split(r"[,，;；]", value):
        part = part.strip()
        if "-" in part:
            bounds = part.split("-", 1)
            try:
                start, end = int(bounds[0].strip()), int(bounds[1].strip())
            except ValueError:
                continue
            if start <= end and end - start <= 10000:
                numbers.extend(range(start, end + 1))
        else:
            try:
                numbers.append(int(part))
            except ValueError:
                pass
    return list(dict.fromkeys(numbers))


def make_token(entry_ids: list[str]) -> str:
    return "⟦cite:" + "|".join(dict.fromkeys(entry_ids)) + "⟧"


def token_ids(text: str) -> list[str]:
    result = []
    for match in TOKEN_RE.finditer(text):
        result.extend(item.strip() for item in match.group(1).split("|") if item.strip())
    return list(dict.fromkeys(result))


def replace_existing_citations(text: str, numeric_map: dict[int, str], citekey_map: dict[str, str],
                               footnote_map: dict[str, str] | None = None) -> tuple[str, list[str]]:
    unresolved: list[str] = []
    footnote_map = footnote_map or {}

    def numeric_replacement(match: re.Match[str]) -> str:
        old_numbers = expand_numeric_group(match.group(1))
        ids, missing = [], []
        for number in old_numbers:
            if number in numeric_map:
                ids.append(numeric_map[number])
            else:
                missing.append(str(number))
        if missing:
            unresolved.append("numeric:" + ",".join(missing))
        return make_token(ids) if ids else match.group(0)

    text = NUMERIC_RE.sub(numeric_replacement, text)

    def citekey_replacement(match: re.Match[str]) -> str:
        keys = [key.strip() for key in match.group(1).split(",")]
        ids = [citekey_map[key] for key in keys if key in citekey_map]
        missing = [key for key in keys if key not in citekey_map]
        if missing:
            unresolved.append("citekey:" + ",".join(missing))
        return make_token(ids) if ids else match.group(0)

    text = CITEKEY_RE.sub(citekey_replacement, text)

    def footnote_replacement(match: re.Match[str]) -> str:
        key = match.group(1)
        if key in footnote_map:
            return make_token([footnote_map[key]])
        return match.group(0)

    text = FOOTNOTE_RE.sub(footnote_replacement, text)
    return text, unresolved


AUTHOR_YEAR_RE = re.compile(r"[（(]([^()（）\n]{0,180}?(?:19|20|21)\d{2}[a-z]?[^()（）\n]{0,80}?)[）)]")


def replace_author_year_citations(text: str, entries: list[dict[str, Any]]) -> tuple[str, list[str]]:
    """Convert unambiguous parenthetical author-year groups; leave narrative text intact."""
    unresolved: list[str] = []

    def replacement(match: re.Match[str]) -> str:
        content = match.group(1)
        if not re.search(r"[,，;；]", content):
            return match.group(0)
        ids = []
        for part in re.split(r"[;；]", content):
            item = re.match(r"\s*(.+?)[,，]\s*((?:19|20|21)\d{2})[a-z]?\s*$", part)
            if not item:
                return match.group(0)
            raw_author = re.sub(r"\s+(?:et\s+al\.?|等)\s*$", "", item.group(1).strip(), flags=re.I)
            raw_author = raw_author.split("&")[0].split("和")[0].strip()
            key, year = normalize_person(raw_author), item.group(2)
            candidates = [entry["entry_id"] for entry in entries
                          if str(entry.get("year", "")) == year and author_key(entry) and
                          (author_key(entry) == key or author_key(entry) in key or key in author_key(entry))]
            if len(candidates) != 1:
                unresolved.append("author-year:" + part.strip())
                return match.group(0)
            ids.append(candidates[0])
        return make_token(list(dict.fromkeys(ids)))

    return AUTHOR_YEAR_RE.sub(replacement, text), unresolved


def sentence_spans(text: str) -> list[tuple[int, int]]:
    """Return sentence spans including terminal punctuation; decimals and et al. do not split."""
    spans, start, index = [], 0, 0
    while index < len(text):
        char = text[index]
        if char in ".!?。！？":
            if char == ".":
                previous = text[index - 1] if index else ""
                following = text[index + 1] if index + 1 < len(text) else ""
                if previous.isdigit() and following.isdigit():
                    index += 1
                    continue
                if text[max(0, index - 7):index + 1].lower().endswith("et al."):
                    index += 1
                    continue
                prefix = text[max(0, index - 8):index + 1].lower()
                if any(prefix.endswith(abbreviation) for abbreviation in ("e.g.", "i.e.", "cf.", "fig.", "figs.", "eq.", "sec.", "vol.", "pp.", "dr.", "prof.", "vs.")):
                    index += 1
                    continue
                if re.search(r"(?:^|\s)[A-Z]\.$", text[max(0, index - 2):index + 1]):
                    index += 1
                    continue
                if following and following not in " \t\n\"'”’）)]}":
                    index += 1
                    continue
            end = index + 1
            while end < len(text) and text[end] in "\"'”’）)]}":
                end += 1
            if text[start:end].strip():
                left = start
                while left < end and text[left].isspace():
                    left += 1
                spans.append((left, end))
            start = end
            while start < len(text) and text[start].isspace():
                start += 1
            index = start
        else:
            index += 1
    if start < len(text) and text[start:].strip():
        left = start
        while left < len(text) and text[left].isspace():
            left += 1
        spans.append((left, len(text)))
    return spans


def extract_claims(paragraphs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    claims = []
    for para in paragraphs:
        if para.get("style") == "heading" or not para["text"].strip():
            continue
        for start, end in sentence_spans(para["text"]):
            original = para["text"][start:end]
            if not original.strip():
                continue
            claim_id = "C" + sha256_text(para["paragraph_id"] + f":{start}:" + original)[:12]
            claims.append({"claim_id": claim_id, "paragraph_id": para["paragraph_id"], "start": start,
                           "end": end, "text": original, "locator": para["locator"] + f";chars={start}-{end}",
                           "style": para.get("style", "body"), "existing_entry_ids": token_ids(original)})
    return claims


def insertion_offset(sentence: str, footnote: bool = False) -> int:
    trailing = len(sentence) - len(sentence.rstrip())
    core_end = len(sentence) - trailing
    if footnote:
        return core_end
    index = core_end
    while index > 0 and sentence[index - 1] in "\"'”’）)]}":
        index -= 1
    if index > 0 and sentence[index - 1] in ".!?。！？":
        index -= 1
    return index


def insert_tokens(paragraphs: list[dict[str, Any]], claims: list[dict[str, Any]], decisions: dict[str, dict[str, Any]],
                  footnote_mode: bool = False, mark_gaps: bool = True) -> list[dict[str, Any]]:
    by_paragraph: dict[str, list[dict[str, Any]]] = {}
    for claim in claims:
        by_paragraph.setdefault(claim["paragraph_id"], []).append(claim)
    output = []
    for para in paragraphs:
        text = para["text"]
        # Later spans are edited first, so original offsets remain valid.
        for claim in sorted(by_paragraph.get(para["paragraph_id"], []), key=lambda item: item["start"], reverse=True):
            decision = decisions.get(claim["claim_id"], {})
            start, end = claim["start"], claim["end"]
            if not decision:
                if mark_gaps:
                    segment = text[start:end]
                    marker = "⟦gap:" + claim["claim_id"] + "⟧"
                    if marker not in segment:
                        text = text[:start] + segment + marker + text[end:]
                continue
            segment = text[start:end]
            # Replace the whole old citation set for this sentence, allowing one grouped marker.
            segment = TOKEN_RE.sub("", segment)
            ids = decision.get("citation_ids") or []
            if ids:
                offset = insertion_offset(segment, footnote_mode)
                segment = segment[:offset] + make_token(ids) + segment[offset:]
            if mark_gaps and decision.get("evidence_gap"):
                segment += "⟦gap:" + claim["claim_id"] + "⟧"
            text = text[:start] + segment + text[end:]
        updated = dict(para)
        updated["text"] = text
        output.append(updated)
    return output


def paragraphs_to_markdown(body: list[dict[str, Any]], references: list[str], trailing: list[dict[str, Any]],
                           heading: str = "## 参考文献") -> str:
    parts = [item["text"] for item in body]
    while parts and not parts[-1].strip():
        parts.pop()
    parts.extend(["", heading, ""])
    parts.extend(references)
    if trailing:
        parts.extend(["", ""])
        parts.extend(item["text"] for item in trailing)
    return "\n".join(parts).rstrip() + "\n"
