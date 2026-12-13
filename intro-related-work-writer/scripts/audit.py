#!/usr/bin/env python3
"""Audit structural provenance; scientific fidelity requires independent review."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

CLAIM_RE = re.compile(r"\bCL-\d{2,}\b")
FACT_RE = re.compile(r"^(?:F|R)-\d{2,}$")
CONTRIB_RE = re.compile(r"\bC-\d+\b")
GAP_RE = re.compile(r"\bG-\d+\b")
R_RE = re.compile(r"\bR-\d{2,}\b")
F_RE = re.compile(r"\bF-\d{2,}\b")
FILE_RE = re.compile(r"[^\s/\\]+\.(?:pdf|txt|md|json|docx|html?|xml|jats|csv|tsv|xlsx)", re.I)
LOCATOR_RE = re.compile(
    r"第\s*[0-9一二三四五六七八九十]+\s*[页段章节]|页码?\s*\d+|段落?\s*\d+|表\s*\d+|图\s*\d+|章节\s*\d+|"
    r"\bp{1,2}\.?\s*\d+|\bpage\s+\d+|\bparagraph(?:_id)?\s*[:=]?\s*P?\d+|"
    r"\bsection\s+\d+|\bsec\.?\s*\d+|\btable\s+\d+|\bfig(?:ure)?\.?\s*\d+|\bchapter\s+\d+|§\s*\d+",
    re.I,
)
REQUIRED_FIELDS = {"case_id", "status", "artifacts", "sources", "uncertainty", "change_records", "errors"}
TEXT_ARTIFACTS = {
    "manuscript", "factsheet", "contribution_alignment", "grouping_rationale",
    "gap_chains", "evidence_cards", "review_report",
}
SYNCED_ARTIFACTS = TEXT_ARTIFACTS - {"review_report"}
REQUIRED_ARTIFACTS = TEXT_ARTIFACTS | {"preview"}


def read_text(path):
    return path.read_text(encoding="utf-8")


def read_json(path):
    try:
        value = json.loads(read_text(path))
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in {path}: {exc}")
    if not isinstance(value, dict):
        raise ValueError(f"JSON root must be an object: {path}")
    return value


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalized(text):
    return "".join(character.lower() for character in text if character.isalnum())


def placeholders(text):
    without_comments = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    values = re.findall(r"<[^>\n]+>", without_comments)
    for token in ("这是可恢复骨架", "最终删除本说明", "尚未执行"):
        if token in text:
            values.append(token)
    return values


def fact_blocks(factsheet):
    blocks = {}
    duplicates = []
    current = None
    for line in factsheet.splitlines():
        match = re.match(r"^- ((?:F|R)-\d{2,})\b", line)
        if match:
            current = match.group(1)
            if current in blocks:
                duplicates.append(current)
                blocks[current].append(line)
            else:
                blocks[current] = [line]
        elif current is not None:
            blocks[current].append(line)
    return blocks, duplicates


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-root", type=Path, default=Path("/app"))
    parser.add_argument("--case", type=Path, default=Path("/input/case.json"))
    parser.add_argument("--json-out", type=Path)
    args = parser.parse_args()

    app_root = args.app_root.resolve()
    output = app_root / "output"
    checks = []

    def add(check_id, ok, detail):
        checks.append({"id": check_id, "status": "pass" if ok else "fail", "detail": detail})

    result_path = output / "result.json"
    result = None
    try:
        result = read_json(result_path)
        add("R0", True, f"read object {result_path}")
    except (OSError, ValueError, UnicodeError) as exc:
        add("R0", False, str(exc))

    if result is not None:
        missing = sorted(REQUIRED_FIELDS - set(result))
        add("R1", not missing, f"missing fields: {missing}" if missing else "all result fields present")
        add("R2", result.get("status") in {"complete", "partial", "failed"}, "valid status")
        for field in ("uncertainty", "errors"):
            value = result.get(field)
            add(field, isinstance(value, list) and all(isinstance(item, str) for item in value), f"{field} must be a list of strings")
        records = result.get("change_records")
        records_ok = isinstance(records, list) and all(
            isinstance(item, dict)
            and type(item.get("round")) is int
            and isinstance(item.get("issue"), str) and item.get("issue").strip()
            and isinstance(item.get("action"), str) and item.get("action").strip()
            for item in records
        )
        add("R3", records_ok, "change_records require integer round and non-empty issue/action")

        if args.case.exists():
            try:
                case = read_json(args.case)
                expected_id = case.get("case_id", case.get("id"))
                valid_expected = isinstance(expected_id, str) and bool(expected_id.strip())
                add("R4", valid_expected and result.get("case_id") == expected_id and type(result.get("case_id")) is type(expected_id), "input needs a non-empty string case_id; result case_id and type must match exactly")
            except (OSError, ValueError, UnicodeError) as exc:
                add("R4", False, str(exc))
        else:
            add("R4", False, f"input case not found: {args.case}")

        state_path = app_root / "work" / "run_state.json"
        try:
            state = read_json(state_path)
            state_ok = (
                state.get("case_id") == result.get("case_id")
                and isinstance(state.get("deadline_at_utc"), str)
                and isinstance(state.get("current_stage"), str)
                and isinstance(state.get("completed_stages"), list)
            )
            add("W-state", state_ok, "run_state case_id, deadline, current stage and completed stages")
        except (OSError, ValueError, UnicodeError) as exc:
            add("W-state", False, str(exc))

        artifacts = result.get("artifacts") if isinstance(result.get("artifacts"), dict) else {}
        add("A0", REQUIRED_ARTIFACTS <= set(artifacts), f"missing artifact keys: {sorted(REQUIRED_ARTIFACTS - set(artifacts))}")
        resolved = {}
        texts = {}
        for key in sorted(TEXT_ARTIFACTS):
            value = artifacts.get(key)
            try:
                if not isinstance(value, str) or not value.strip():
                    raise ValueError("path is empty")
                candidate = Path(value)
                path = candidate.resolve() if candidate.is_absolute() else (app_root / candidate).resolve()
                path.relative_to(app_root)
                resolved[key] = path
                add(f"A-{key}", path.is_file(), str(path))
                if path.is_file():
                    texts[key] = read_text(path)
            except (ValueError, OSError, UnicodeError) as exc:
                add(f"A-{key}", False, f"invalid text artifact: {exc}")

        for key in sorted(SYNCED_ARTIFACTS & set(resolved)):
            work_path = app_root / "work" / resolved[key].name
            try:
                add(f"W-{key}", work_path.is_file() and sha256(work_path) == sha256(resolved[key]), "work/output versions must be byte-identical")
            except OSError as exc:
                add(f"W-{key}", False, str(exc))

        preview = artifacts.get("preview")
        if preview is not None:
            try:
                if not isinstance(preview, str) or not preview.strip():
                    raise ValueError("preview must be null or a non-empty path")
                preview_path = Path(preview)
                preview_path = preview_path.resolve() if preview_path.is_absolute() else (app_root / preview_path).resolve()
                preview_path.relative_to(app_root)
                signature = preview_path.read_bytes()[:8]
                is_pdf = signature.startswith(b"%PDF-")
                is_png = signature == b"\x89PNG\r\n\x1a\n"
                add("A-preview", preview_path.is_file() and ((preview_path.suffix.lower() == ".pdf" and is_pdf) or (preview_path.suffix.lower() == ".png" and is_png)), "preview requires a genuine PDF or PNG signature")
            except (ValueError, OSError) as exc:
                add("A-preview", False, str(exc))

        complete = result.get("status") == "complete"
        if complete:
            for key, text in texts.items():
                add(f"P-{key}", not placeholders(text), f"unresolved placeholders: {placeholders(text)[:8]}")

        factsheet = texts.get("factsheet")
        blocks, duplicates = fact_blocks(factsheet) if factsheet is not None else ({}, [])
        add("F0", not duplicates, f"duplicate fact definitions: {sorted(set(duplicates))}")
        malformed_facts = []
        for fact_id, lines in blocks.items():
            block = "\n".join(lines)
            if "来源：" not in block or not FILE_RE.search(block) or not LOCATOR_RE.search(block):
                malformed_facts.append(fact_id)
        add("F1", not malformed_facts, f"facts without file and granular location: {malformed_facts}")

        manuscript = texts.get("manuscript")
        if manuscript is not None:
            matches = list(CLAIM_RE.finditer(manuscript))
            occurrences = [match.group(0) for match in matches]
            manuscript_claims = set(occurrences)
            expected = [f"CL-{index:02d}" for index in range(1, len(occurrences) + 1)]
            add("M0", bool(occurrences) and occurrences == expected, f"claims must be unique, sequential and ordered; observed: {occurrences}")
            bare_claims = []
            previous_end = 0
            for match in matches:
                segment = manuscript[previous_end:match.start()]
                segment = re.sub(r"^#{1,6}.*$", "", segment, flags=re.M)
                substantive = re.sub(r"\W", "", segment, flags=re.U)
                if len(substantive) < 4:
                    bare_claims.append(match.group(0))
                previous_end = match.end()
            add("M0-text", not bare_claims, f"claims without preceding substantive text: {bare_claims}")
            if complete:
                section_patterns = {
                    "background": r"^##\s+.*(?:研究背景|Introduction|Background)",
                    "related": r"^##\s+.*(?:相关工作|Related Work)",
                    "gap": r"^##\s+.*(?:研究空白|Research Gap)",
                    "contribution": r"^##\s+.*(?:本文贡献|Contributions?)",
                    "references": r"^##\s+.*(?:参考文献|References)",
                }
                missing_sections = [name for name, pattern in section_patterns.items() if not re.search(pattern, manuscript, re.M | re.I)]
                add("M2", not missing_sections, f"missing sections: {missing_sections}")
        else:
            manuscript_claims = set()

        sources_value = result.get("sources")
        add("S-schema", isinstance(sources_value, list), "sources must be a list")
        sources = sources_value if isinstance(sources_value, list) else []
        mapped_claims = set()
        source_rows_ok = True
        missing_facts = []
        location_mismatches = []
        for row in sources:
            if not isinstance(row, dict):
                source_rows_ok = False
                continue
            claim = row.get("claim_id")
            fact = row.get("fact_id")
            location = row.get("location")
            if not isinstance(claim, str) or not CLAIM_RE.fullmatch(claim):
                source_rows_ok = False
            else:
                mapped_claims.add(claim)
            if not isinstance(fact, str) or not FACT_RE.fullmatch(fact):
                source_rows_ok = False
            elif fact not in blocks:
                missing_facts.append(fact)
            if not isinstance(location, str) or not FILE_RE.search(location) or not LOCATOR_RE.search(location):
                source_rows_ok = False
            elif fact in blocks and normalized(location) not in normalized("\n".join(blocks[fact])):
                location_mismatches.append({"claim_id": claim, "fact_id": fact, "location": location})
        add("S0", source_rows_ok, "source rows need valid IDs and locations containing filename plus page/section/table/paragraph")
        add("S1", not missing_facts, f"fact IDs without a unique definition: {sorted(set(missing_facts))}")
        add("S1-location", not location_mismatches, f"source locations not found in corresponding factsheet block: {location_mismatches[:5]}")
        add("S2", manuscript_claims == mapped_claims, f"unmapped: {sorted(manuscript_claims - mapped_claims)}; orphan mappings: {sorted(mapped_claims - manuscript_claims)}")

        alignment = texts.get("contribution_alignment")
        if alignment is not None and manuscript is not None:
            manuscript_contribs = set(CONTRIB_RE.findall(manuscript))
            rows = re.findall(r"^\|\s*(C-\d+)\b.*$", alignment, re.M)
            missing_rows = sorted(manuscript_contribs - set(rows))
            duplicate_rows = sorted({item for item in rows if rows.count(item) > 1})
            add("C0", bool(manuscript_contribs) and not missing_rows and not duplicate_rows, f"missing unique alignment rows: {missing_rows}; duplicate rows: {duplicate_rows}")
            bad_rows = []
            alignment_map = {}
            for line in alignment.splitlines():
                match = re.match(r"^\|\s*(C-\d+)\b", line)
                if match:
                    cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
                    if len(cells) != 6 or not F_RE.search(line) or not GAP_RE.search(line) or not cells[-1] or cells[-1] in {"无", "-"}:
                        bad_rows.append(line)
                    else:
                        alignment_map[match.group(1)] = {"F": set(F_RE.findall(line)), "G": set(GAP_RE.findall(line))}
            add("C1", not bad_rows, f"alignment rows require six cells, G, F and concrete scope: {bad_rows[:3]}")
            unknown_alignment_facts = sorted({fact for row in alignment_map.values() for fact in row["F"] if fact not in blocks})
            add("C2", not unknown_alignment_facts, f"alignment references undefined F IDs: {unknown_alignment_facts}")

            gap_text = texts.get("gap_chains", "")
            gap_blocks = {}
            current = None
            for line in gap_text.splitlines():
                match = re.match(r"^##\s+(G-\d+)\b", line)
                if match:
                    current = match.group(1)
                    gap_blocks[current] = [line]
                elif current:
                    gap_blocks[current].append(line)
            required_gaps = {gap for row in alignment_map.values() for gap in row["G"]}
            bad_gaps = []
            link_errors = []
            for gap_id in sorted(required_gaps | set(gap_blocks)):
                block = "\n".join(gap_blocks.get(gap_id, []))
                r_ids = set(R_RE.findall(block))
                f_ids = set(F_RE.findall(block))
                c_ids = set(CONTRIB_RE.findall(block))
                if gap_id not in required_gaps or not block or not r_ids or not f_ids or not c_ids or "→" not in block:
                    bad_gaps.append(gap_id)
                undefined = sorted({item for item in r_ids | f_ids if item not in blocks} | {item for item in c_ids if item not in alignment_map})
                if undefined:
                    link_errors.append(f"{gap_id} undefined IDs: {undefined}")
                expected_facts = set()
                for contribution in c_ids & set(alignment_map):
                    if gap_id not in alignment_map[contribution]["G"]:
                        link_errors.append(f"{gap_id} lists {contribution}, but its alignment row does not")
                    expected_facts |= alignment_map[contribution]["F"]
                if c_ids and f_ids != expected_facts:
                    link_errors.append(f"{gap_id} F IDs {sorted(f_ids)} do not equal aligned F IDs {sorted(expected_facts)}")
                for contribution, row in alignment_map.items():
                    if gap_id in row["G"] and contribution not in c_ids:
                        link_errors.append(f"{gap_id} omits aligned contribution {contribution}")
            add("G0", bool(required_gaps) and not bad_gaps, f"gap chains missing complete R/F/C chain: {bad_gaps}")
            add("G1", not link_errors, f"undefined or inconsistent gap/alignment links: {link_errors[:6]}")

        evidence = texts.get("evidence_cards", "")
        card_blocks = {}
        current = None
        for line in evidence.splitlines():
            match = re.match(r"^#{2,3}\s+(?:Evidence Card：)?(R-\d+)\b", line)
            if match:
                current = match.group(1)
                card_blocks[current] = [line]
            elif current:
                card_blocks[current].append(line)
        reference_ids = {fact for fact in blocks if fact.startswith("R-")}
        missing_cards = sorted(reference_ids - set(card_blocks))
        unknown_cards = sorted(set(card_blocks) - reference_ids)
        bad_cards = []
        for reference in sorted(reference_ids & set(card_blocks)):
            card = "\n".join(card_blocks[reference])
            if "结论" not in card or not any(term in card for term in ("条件", "局限", "适用边界")) or not any(term in card for term in ("定位", "材料文件")) or not FILE_RE.search(card) or not LOCATOR_RE.search(card):
                bad_cards.append(reference)
        add("E0", not missing_cards and not unknown_cards and not bad_cards, f"missing cards: {missing_cards}; undefined cards: {unknown_cards}; cards lacking conclusion/scope/numbered source: {bad_cards}")

        grouping = texts.get("grouping_rationale", "")
        grouping_refs = set(R_RE.findall(grouping))
        grouping_fields_ok = (
            "分组维度" in grouping
            and "选择依据" in grouping
            and any(term in grouping for term in ("比较轴", "同一比较", "同轴", "取舍"))
            and any(term in grouping for term in ("共同局限", "组级局限"))
            and "正文" in grouping
            and bool(FILE_RE.search(grouping))
            and bool(LOCATOR_RE.search(grouping))
        )
        add("G-groups", bool(grouping_refs) and grouping_refs <= reference_ids and grouping_fields_ok, f"grouping needs defined R IDs, dimension, rationale, comparison axis, shared limitation, manuscript mapping and numbered source; undefined: {sorted(grouping_refs - reference_ids)}")

        review = texts.get("review_report")
        if review is not None and complete:
            hashes_ok = False
            if "manuscript" in resolved and "factsheet" in resolved:
                hashes_ok = sha256(resolved["manuscript"]) in review and sha256(resolved["factsheet"]) in review
            declarations_ok = (
                "敌对审稿人" in review
                and bool(re.search(r"核验范围.*A[-–]D", review))
                and bool(re.search(r"结论[：:]\s*(?:\*\*)?\s*(?:通过|修订后通过)", review))
                and all(re.search(rf"^##\s+{letter}\.", review, re.M) for letter in "ABCD")
                and "未独立核验" not in review
            )
            add("V0", hashes_ok and declarations_ok, "review declarations and current manuscript/factsheet hashes; reviewer independence itself is not machine-proven")

    failures = [check for check in checks if check["status"] == "fail"]
    report = {
        "status": "pass" if not failures else "fail",
        "app_root": str(app_root),
        "checks": checks,
        "failure_count": len(failures),
        "semantic_review_required": True,
        "semantic_review_machine_verified": False,
        "note": "Structural provenance can pass while scientific fidelity or actual reviewer independence remains unverified.",
    }
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": report["status"],
        "failure_count": len(failures),
        "failures": failures,
        "semantic_review_required": True,
        "semantic_review_machine_verified": False,
    }, ensure_ascii=False, indent=2))
    return 0 if not failures else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, UnicodeError, ValueError, AttributeError) as exc:
        print(f"audit error: {exc}", file=sys.stderr)
        sys.exit(2)
