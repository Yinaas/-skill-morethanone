#!/usr/bin/env python3
"""Reproducible offline end-to-end, idempotence and failure-path self-test."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "scripts" / "run_pipeline.py"
INPUT_FILES = ["case.json", "task.md", "manuscript.md", "library.bib", "library.ris", "library_endnote.txt", "library.cnki.txt"]


def run(command: list[str]) -> dict:
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    process = subprocess.run(command, capture_output=True, text=True, env=environment, timeout=120)
    if process.returncode != 0:
        raise AssertionError(f"command failed ({process.returncode}): {' '.join(command)}\n{process.stdout}\n{process.stderr}")
    return json.loads(process.stdout.strip().splitlines()[-1]) if process.stdout.strip() else {}


def hashes(directory: Path) -> dict[str, str]:
    return {str(path.relative_to(directory)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(directory.rglob("*")) if path.is_file()}


def copy_inputs(destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for filename in INPUT_FILES:
        shutil.copy2(ROOT / "examples" / filename, destination / filename)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="citation-skill-selftest-") as temporary:
        base = Path(temporary)
        input_dir, work, output = base / "input", base / "work", base / "output"
        copy_inputs(input_dir)
        baseline = run([sys.executable, str(ENGINE), "prepare", "--input", str(input_dir), "--work", str(work), "--output", str(output), "--offline"])
        assert baseline["status"] == "partial"
        assert (output / "result.json").is_file()
        assert (work / "llm" / "batches" / "batch_001.json").is_file()
        response_dir = work / "llm" / "responses"
        shutil.copy2(ROOT / "examples" / "llm_response.example.json", response_dir / "batch_001.json")
        final = run([sys.executable, str(ENGINE), "finalize", "--input", str(input_dir), "--work", str(work), "--output", str(output)])
        result = json.loads((output / "result.json").read_text(encoding="utf-8"))
        coverage = json.loads((output / "coverage.json").read_text(encoding="utf-8"))
        verification = json.loads((output / "verification_report.json").read_text(encoding="utf-8"))
        manuscript = (output / "manuscript.md").read_text(encoding="utf-8")
        facts = json.loads((output / "fact_source_map.json").read_text(encoding="utf-8"))
        assert final["status"] == result["status"] == "partial"  # offline verification is honestly incomplete
        assert result["case_id"] == "synthetic-citation-demo"
        assert all(name in result for name in ["case_id", "manuscript", "references", "fact_source_map", "change_records", "status", "sources", "uncertainty"])
        assert coverage["claims_total"] == coverage["claims_assessed"] == 5
        assert coverage["citation_points"] == 4 and coverage["citation_links"] == 5
        assert coverage["library_input_records"] == 9 and coverage["library_canonical_records"] == 6
        assert coverage["unresolved_citations"] == 0 and coverage["reference_items"] == 3
        assert "⟦cite:" not in manuscript and "UNRESOLVED_CITATION" not in manuscript
        assert "[1,2]<!--cite:" in manuscript and "〔证据待核：" in manuscript
        assert any(item["text"] == "1200" and item["citation_ids"] for item in facts)
        assert any(item["text"] == "550 °C" and not item["citation_ids"] for item in facts)
        assert verification["counts"]["verified"] == 0
        assert verification["counts"]["unverified"] == 4
        assert verification["counts"]["invalid_doi"] == 1
        assert not any(item["network_attempted"] for item in verification["reports"])
        before = hashes(output)
        run([sys.executable, str(ENGINE), "finalize", "--input", str(input_dir), "--work", str(work), "--output", str(output)])
        assert before == hashes(output), "finalize is not byte-idempotent"
        renumbered = base / "renumbered.md"
        report = base / "renumbered.json"
        run([sys.executable, str(ROOT / "scripts" / "renumber.py"), "--manuscript", str(output / "manuscript.md"),
             "--library", str(output / "canonical_library.json"), "--config", str(work / "stage" / "config.json"),
             "--output", str(renumbered), "--report", str(report)])
        assert renumbered.read_bytes() == (output / "manuscript.md").read_bytes(), "renumber f(f(x)) != f(x)"

        # Unknown LLM entry IDs must be rejected rather than fabricated into the manuscript.
        bad_work, bad_output = base / "bad-work", base / "bad-output"
        shutil.copytree(work, bad_work)
        response_path = bad_work / "llm" / "responses" / "batch_001.json"
        response = json.loads(response_path.read_text(encoding="utf-8"))
        response["claim_decisions"][0]["citation_ids"] = ["ref_not_in_library"]
        response_path.write_text(json.dumps(response, ensure_ascii=False), encoding="utf-8")
        run([sys.executable, str(ENGINE), "finalize", "--input", str(input_dir), "--work", str(bad_work), "--output", str(bad_output)])
        bad_result = json.loads((bad_output / "result.json").read_text(encoding="utf-8"))
        assert bad_result["status"] == "partial"
        assert any(item["code"] == "LLM_CITATION_INVALID" for item in bad_result["exceptions"])
        assert "ref_not_in_library" not in (bad_output / "manuscript.md").read_text(encoding="utf-8")

        # A corrupt library file degrades that source without interrupting other records.
        corrupt_input, corrupt_work, corrupt_output = base / "corrupt-input", base / "corrupt-work", base / "corrupt-output"
        copy_inputs(corrupt_input)
        (corrupt_input / "library.ris").write_bytes(b"\xff\xfe\x00\x80")
        run([sys.executable, str(ENGINE), "prepare", "--input", str(corrupt_input), "--work", str(corrupt_work), "--output", str(corrupt_output), "--offline"])
        corrupt_result = json.loads((corrupt_output / "result.json").read_text(encoding="utf-8"))
        assert corrupt_result["status"] == "partial"
        assert any(item["code"] == "FILE_UNREADABLE" for item in corrupt_result["exceptions"])
        assert (corrupt_output / "result.json").is_file()

        summary = {"status": "PASS", "synthetic_case": result["case_id"], "result_status": result["status"],
                   "coverage": coverage, "offline_verification": verification["counts"],
                   "idempotent_finalize": True, "idempotent_rendered_renumber": True,
                   "invalid_llm_id_rejected": True, "corrupt_library_degraded": True,
                   "note": "Synthetic fixtures only; no official case or benchmark score used."}
        print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "error": str(exc)}, ensure_ascii=False))
        raise
