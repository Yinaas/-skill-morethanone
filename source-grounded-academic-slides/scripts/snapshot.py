#!/usr/bin/env python3
"""Version snapshots, page-level plan diffs, rollback records, final pointer."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from common import OUTPUT, WORK, file_record, issue, read_json, utc_now, write_json, write_text


def diff_plans(before: dict[str, Any] | None, after: dict[str, Any]) -> dict[str, Any]:
    old_slides = (before or {}).get("slides", [])
    new_slides = after.get("slides", [])
    entries = []
    for index in range(max(len(old_slides), len(new_slides))):
        old = old_slides[index] if index < len(old_slides) else None
        new = new_slides[index] if index < len(new_slides) else None
        if old is None:
            status = "added"
        elif new is None:
            status = "removed"
        elif old == new:
            status = "unchanged"
        else:
            status = "changed"
        fields = []
        if old and new:
            for key in sorted(set(old) | set(new)):
                if old.get(key) != new.get(key):
                    fields.append({"field": key, "before": old.get(key), "after": new.get(key)})
        entries.append({
            "slide": index + 1, "status": status,
            "before_id": old.get("id") if old else None, "after_id": new.get("id") if new else None,
            "before_assertion": old.get("assertion") if old else None,
            "after_assertion": new.get("assertion") if new else None,
            "changed_fields": fields,
        })
    return {
        "schema_version": "1.0", "case_id": after.get("case_id"),
        "before_case_id": (before or {}).get("case_id"),
        "summary": {status: sum(1 for item in entries if item["status"] == status) for status in ("added", "removed", "changed", "unchanged")},
        "slides": entries,
    }


def append_changelog(path: Path, entry: dict[str, Any]) -> None:
    previous = path.read_text(encoding="utf-8") if path.exists() else "# Change log\n"
    rollback = str(entry.get("rollback") or "Restore the snapshot plan/deck, then rerun audits and rendering.")
    text = (
        f"\n## {entry['version']} — {entry['created_at']}\n\n"
        f"- What: {entry['what']}\n"
        f"- Why: {entry['why']}\n"
        f"- Rollback: {rollback}\n"
        f"- Deck SHA-256: {entry.get('deck_sha256') or 'not available'}\n"
        f"- Plan SHA-256: {entry['plan_sha256']}\n"
    )
    write_text(path, previous.rstrip() + "\n" + text)


def create(args: argparse.Namespace) -> int:
    versions = Path(args.versions).resolve()
    versions.mkdir(parents=True, exist_ok=True)
    if args.version:
        version = args.version
    else:
        numbers = [int(p.name[1:]) for p in versions.glob("v[0-9][0-9][0-9]") if p.is_dir() and p.name[1:].isdigit()]
        version = f"v{(max(numbers) if numbers else 0) + 1:03d}"
    target = versions / version
    if target.exists():
        raise FileExistsError(f"Version already exists; refusing to overwrite: {target}")
    target.mkdir()
    plan_path = Path(args.plan).resolve()
    if not plan_path.is_file():
        raise FileNotFoundError(plan_path)
    plan = read_json(plan_path)
    previous_dirs = sorted((p for p in versions.glob("v[0-9][0-9][0-9]") if p.is_dir()), key=lambda p: p.name)
    before = None
    for old in previous_dirs:
        if (old / "plan.json").is_file():
            before = read_json(old / "plan.json")
    diff = diff_plans(before, plan)
    write_json(target / "page_diff.json", diff)
    write_json(args.diff_out, diff)
    files = {}
    for role, value in (("plan", args.plan), ("deck", args.deck), ("evidence_map", args.evidence), ("audit_report", args.audit), ("layout_report", args.layout), ("render_report", args.render)):
        if not value:
            continue
        source = Path(value).resolve()
        if not source.is_file():
            continue
        destination = target / source.name
        shutil.copyfile(source, destination)
        files[role] = file_record(destination, role)
    if "plan" not in files:
        raise RuntimeError("Plan snapshot failed.")
    rollback = args.rollback or (
        f"Copy {target}/plan.json to /app/work/plan.json"
        + (f" and {target}/deck.pptx to /app/output/deck.pptx" if "deck" in files else "")
        + "; rerun audit_numbers.py, check_layout.py and export_render.py."
    )
    entry = {
        "version": version, "created_at": utc_now(), "what": args.what, "why": args.why,
        "rollback": rollback, "plan_sha256": files["plan"]["sha256"],
        "deck_sha256": files.get("deck", {}).get("sha256"), "files": files,
        "page_diff_summary": diff["summary"], "final": False,
    }
    write_json(target / "manifest.json", entry)
    append_changelog(Path(args.changelog).resolve(), entry)
    pointer = {"latest_version": version, "path": str(target), "manifest": str(target / "manifest.json"), "final_version": None}
    write_json(args.pointer, pointer)
    print(json.dumps({"status": "ok", "version": version, "path": str(target), "diff": diff["summary"]}, ensure_ascii=False))
    return 0


def finalize(args: argparse.Namespace) -> int:
    target = Path(args.versions).resolve() / args.version
    manifest_path = target / "manifest.json"
    manifest = read_json(manifest_path)
    if not isinstance(manifest, dict):
        raise FileNotFoundError(f"No snapshot manifest for {args.version}: {manifest_path}")
    manifest["final"] = True
    manifest["finalized_at"] = utc_now()
    write_json(manifest_path, manifest)
    pointer = {
        "latest_version": args.version, "final_version": args.version,
        "path": str(target), "manifest": str(manifest_path),
        "deck": str(target / "deck.pptx") if (target / "deck.pptx").exists() else None,
        "plan": str(target / "plan.json"),
        "rollback": manifest.get("rollback"),
    }
    write_json(args.pointer, pointer)
    print(json.dumps({"status": "ok", "final_version": args.version}, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    create_parser = sub.add_parser("create", help="Create an immutable numbered snapshot.")
    create_parser.add_argument("--versions", default=str(WORK / "versions"))
    create_parser.add_argument("--plan", default=str(WORK / "plan.json"))
    create_parser.add_argument("--deck", default=str(OUTPUT / "deck.pptx"))
    create_parser.add_argument("--evidence", default=str(OUTPUT / "evidence_map.json"))
    create_parser.add_argument("--audit", default=str(OUTPUT / "audit_report.json"))
    create_parser.add_argument("--layout", default=str(WORK / "layout_report.json"))
    create_parser.add_argument("--render", default=str(WORK / "render_report.json"))
    create_parser.add_argument("--version")
    create_parser.add_argument("--what", required=True)
    create_parser.add_argument("--why", required=True)
    create_parser.add_argument("--rollback")
    create_parser.add_argument("--changelog", default=str(OUTPUT / "CHANGELOG.md"))
    create_parser.add_argument("--diff-out", default=str(OUTPUT / "page_diff.json"))
    create_parser.add_argument("--pointer", default=str(OUTPUT / "version_manifest.json"))
    create_parser.set_defaults(func=create)
    diff_parser = sub.add_parser("diff", help="Compare two plan.json files page by page.")
    diff_parser.add_argument("--before", required=True)
    diff_parser.add_argument("--after", default=str(WORK / "plan.json"))
    diff_parser.add_argument("--out", default=str(OUTPUT / "page_diff.json"))
    diff_parser.set_defaults(func=diff_command)
    final_parser = sub.add_parser("finalize", help="Explicitly mark the delivered version.")
    final_parser.add_argument("--versions", default=str(WORK / "versions"))
    final_parser.add_argument("--version", required=True)
    final_parser.add_argument("--pointer", default=str(OUTPUT / "version_manifest.json"))
    final_parser.set_defaults(func=finalize)
    args = parser.parse_args()
    return args.func(args)


def diff_command(args: argparse.Namespace) -> int:
    before, after = read_json(args.before), read_json(args.after)
    if not isinstance(after, dict):
        raise ValueError("After-plan must be a JSON object.")
    result = diff_plans(before, after)
    write_json(args.out, result)
    print(json.dumps({"status": "ok", "summary": result["summary"], "out": str(Path(args.out).resolve())}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"snapshot.py: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(2)
