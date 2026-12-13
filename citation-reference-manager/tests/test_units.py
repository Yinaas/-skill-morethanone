#!/usr/bin/env python3
"""Unit tests for generic citation-engine behavior; no official case data."""
from __future__ import annotations

import copy
import json
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from dedup import deduplicate
from format_refs import format_apa, format_gbt
from manuscript import (load_manuscript, match_reference_items, parse_reference_items, paragraphs_from_text,
                        replace_author_year_citations, sentence_spans, split_reference_section)
from evidence import NUMBER_RE
from ingest import structured_libraries
from run_pipeline import contract_names
from parse_library import parse_library_file, parse_library_text
from renumber import renumber_document
from verify import compare_metadata, verify_entries


class ParserTests(unittest.TestCase):
    def test_four_formats_and_provenance(self):
        expected = {"library.bib": 3, "library.ris": 2, "library_endnote.txt": 2, "library.cnki.txt": 2}
        for filename, count in expected.items():
            entries, errors = parse_library_file(ROOT / "examples" / filename, filename)
            self.assertEqual(len(entries), count, filename)
            self.assertEqual(errors, [])
            self.assertTrue(all(entry["raw_id"] and entry["field_sources"] for entry in entries))
        cnki, _ = parse_library_file(ROOT / "examples" / "library.cnki.txt", "library.cnki.txt")
        self.assertEqual(cnki[0]["keywords"], ["Beta", "数据集", "工况"])
        self.assertEqual(cnki[1]["doi"], "not-a-doi")

    def test_endnote_xml_and_json(self):
        xml = """<?xml version="1.0"?><xml xmlns="urn:endnote"><records><record><ref-type name="Journal Article">17</ref-type><contributors><authors><author><style face="normal">Doe, Jane</style></author></authors></contributors><titles><title><style face="normal">XML paper</style></title></titles><dates><year><style face="normal">2020</style></year></dates><electronic-resource-num><style face="normal">10.1000/xml</style></electronic-resource-num></record></records></xml>"""
        entries, errors = parse_library_text(xml, "inline.xml", ".xml")
        self.assertEqual(errors, [])
        self.assertEqual(entries[0]["title"], "XML paper")
        self.assertEqual(entries[0]["doi"], "10.1000/xml")
        csl = json.dumps([{"id": "x", "type": "article-journal", "title": "JSON paper", "author": [{"family": "Doe", "given": "J"}], "issued": {"date-parts": [[2021, 2, 1]]}, "DOI": "https://doi.org/10.1000/json"}])
        entries, errors = parse_library_text(csl, "inline.json", ".json")
        self.assertEqual(errors, [])
        self.assertEqual(entries[0]["year"], "2021")
        self.assertEqual(entries[0]["citekey"], "x")

    def test_bad_library_is_explicit(self):
        entries, errors = parse_library_text("not a known library", "bad.dat")
        self.assertEqual(entries, [])
        self.assertEqual(errors[0]["code"], "LIBRARY_PARSE_ERROR")

    def test_structured_case_library_and_required_contract(self):
        case = {"library": {"entries": [{"title": "Embedded", "year": "2024"}]},
                "output_contract": {"required": ["manuscript", "uncertainty"]}}
        groups = structured_libraries(case)
        self.assertEqual(len(groups), 1)
        self.assertEqual(contract_names(case["output_contract"]), ["manuscript", "uncertainty"])

    def test_docx_and_pdf_actual_reading(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            docx = root / "manuscript.docx"
            xml = """<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>DOCX claim.</w:t></w:r></w:p></w:body></w:document>"""
            with zipfile.ZipFile(docx, "w") as archive:
                archive.writestr("word/document.xml", xml)
            manuscript, errors = load_manuscript(docx, "manuscript.docx")
            self.assertEqual(errors, [])
            self.assertIn("DOCX claim.", manuscript["paragraphs"][0]["text"])
            if shutil.which("pdftotext"):
                content = b"BT /F1 12 Tf 72 720 Td (PDF claim.) Tj ET"
                objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                           b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
                           b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
                           b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
                pdf = b"%PDF-1.4\n"
                offsets = [0]
                for index, obj in enumerate(objects, 1):
                    offsets.append(len(pdf))
                    pdf += f"{index} 0 obj\n".encode() + obj + b"\nendobj\n"
                xref = len(pdf)
                pdf += f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n"
                pdf += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets[1:])
                pdf += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
                path = root / "manuscript.pdf"
                path.write_bytes(pdf)
                manuscript, errors = load_manuscript(path, "manuscript.pdf")
                self.assertEqual(errors, [])
                self.assertIn("PDF claim.", " ".join(item["text"] for item in manuscript["paragraphs"]))
                self.assertIn("page=1", manuscript["paragraphs"][0]["locator"])


class DedupAndFormatTests(unittest.TestCase):
    def all_entries(self):
        entries = []
        for filename in ["library.bib", "library.ris", "library_endnote.txt", "library.cnki.txt"]:
            parsed, _ = parse_library_file(ROOT / "examples" / filename, filename)
            entries.extend(parsed)
        return entries

    def test_dedup_signals_and_vetoes(self):
        result = deduplicate(self.all_entries())
        self.assertEqual(result["counts"]["input"], 9)
        self.assertEqual(result["counts"]["canonical"], 7)
        self.assertEqual(result["counts"]["review_pairs"], 1)
        decisions = {(item["left"]["title"], item["right"]["title"]): item for item in result["decisions"]}
        alpha_distinct = next(item for item in result["decisions"] if "Distinct reactor design for heat transfer" in {item["left"]["title"], item["right"]["title"]})
        self.assertEqual(alpha_distinct["decision"], "kept_separate")
        self.assertIn("doi_conflict", alpha_distinct["signals"])
        self.assertTrue(any("doi_exact" in item["signals"] for item in result["decisions"]))
        self.assertTrue(any("explicit_version_relation" in item["signals"] and item["decision"] == "auto_merged" for item in result["decisions"]))

    def test_gbt_and_apa(self):
        entries = self.all_entries()
        alpha = next(entry for entry in entries if entry.get("citekey") == "smith2024alpha")
        formatted = format_gbt(alpha)
        self.assertIn("[J]", formatted)
        self.assertIn("et al. Alpha", formatted)
        self.assertNotIn("et al..", formatted)
        self.assertIn("12(2): 101-110", formatted)
        self.assertIn("10.1000/alpha.2024", formatted)
        self.assertIn("https://doi.org/10.1000/alpha.2024", format_apa(alpha, "7"))
        chinese = copy.deepcopy(alpha)
        chinese.update({"language": "zh", "title": "合成题名", "authors": [{"family": "张三", "given": "", "literal": "张三"}, {"family": "李四", "given": "", "literal": "李四"}, {"family": "王五", "given": "", "literal": "王五"}, {"family": "赵六", "given": "", "literal": "赵六"}]})
        self.assertIn("等", format_gbt(chinese))
        self.assertIn("，", format_gbt(chinese))


class RenumberTests(unittest.TestCase):
    def entries(self):
        return [dict(entry_id="ref_a", title="Alpha", authors=[{"family": "Smith", "given": "A", "literal": ""}], year="2020", language="en", type="article", container_title="J", volume="1", issue="2", pages="1-2", doi="10.1000/a"),
                dict(entry_id="ref_b", title="Beta", authors=[{"family": "Li", "given": "B", "literal": ""}], year="2021", language="en", type="article", container_title="J", volume="2", issue="", pages="3-4", doi="10.1000/b"),
                dict(entry_id="ref_c", title="Gamma", authors=[{"family": "Chen", "given": "C", "literal": ""}], year="2022", language="en", type="article", container_title="J", volume="3", issue="", pages="5-6", doi="10.1000/c")]

    def config(self, mode="numeric"):
        return {"citation_mode": mode, "numeric_style": "bracket", "reference_style": "gbt7714-2015", "apa_version": "7", "max_authors_gbt": 3, "mark_evidence_gaps": True}

    def test_first_appearance_grouping_and_idempotence(self):
        body = paragraphs_from_text("First ⟦cite:ref_b|ref_a⟧.\nSecond ⟦cite:ref_a⟧.\nThird ⟦cite:ref_c⟧.", "inline.md")
        first = renumber_document(body, [], self.entries(), self.config())
        self.assertEqual(first["order"], ["ref_b", "ref_a", "ref_c"])
        self.assertEqual(first["numbers"], {"ref_b": 1, "ref_a": 2, "ref_c": 3})
        self.assertIn("[1,2]<!--cite:ref_b|ref_a-->", first["manuscript"])
        self.assertEqual(first["coverage"]["reference_items"], 3)
        paragraphs = paragraphs_from_text(first["manuscript"], "inline.md")
        new_body, _, trailing = split_reference_section(paragraphs)
        second = renumber_document(new_body, trailing, self.entries(), self.config())
        self.assertEqual(first["manuscript"], second["manuscript"])
        deleted = renumber_document(body[1:], [], self.entries(), self.config())
        self.assertEqual(deleted["order"], ["ref_a", "ref_c"])
        self.assertNotIn("ref_b", deleted["manuscript"])

    def test_author_date_footnote_and_superscript(self):
        body = paragraphs_from_text("Claim ⟦cite:ref_a|ref_b⟧.", "inline.md")
        author_date = renumber_document(body, [], self.entries(), self.config("author-date"))
        self.assertIn("Smith, 2020", author_date["manuscript"])
        self.assertIn("Li, 2021", author_date["manuscript"])
        footnote = renumber_document(body, [], self.entries(), self.config("footnote"))
        self.assertIn("[^1][^2]", footnote["manuscript"])
        self.assertTrue(footnote["references"][0].startswith("[^1]:"))
        superscript_config = self.config()
        superscript_config["numeric_style"] = "superscript"
        superscript = renumber_document(body, [], self.entries(), superscript_config)
        self.assertIn("<sup>[1,2]</sup>", superscript["manuscript"])

    def test_author_year_existing_conversion(self):
        text, unresolved = replace_author_year_citations("Known (Smith et al., 2020; Li, 2021).", self.entries())
        self.assertEqual(unresolved, [])
        self.assertIn("⟦cite:ref_a|ref_b⟧", text)
        self.assertEqual(len(sentence_spans("Dr. Smith reported Fig. 2 in 2020. Next claim.")), 2)
        numbers = NUMBER_RE.findall("Values -1.2e-3, 1,200 and 550 °C; range 3-5.")
        self.assertIn("-1.2e-3", numbers)
        self.assertIn("1,200", numbers)
        self.assertIn("550 °C", numbers)
        self.assertIn("3-5", numbers)


class VerificationTests(unittest.TestCase):
    def test_offline_is_never_verified(self):
        entries = [dict(entry_id="ref_a", doi="10.1000/a"), dict(entry_id="ref_b", doi="bad"), dict(entry_id="ref_c", doi="")]
        with tempfile.TemporaryDirectory() as directory:
            report = verify_entries(entries, directory, "offline")
        self.assertEqual(report["counts"]["unverified"], 1)
        self.assertEqual(report["counts"]["invalid_doi"], 1)
        self.assertEqual(report["counts"]["not_checked"], 1)
        self.assertEqual(report["counts"]["verified"], 0)
        self.assertFalse(any(item["network_attempted"] for item in report["reports"]))

    def test_metadata_mismatch(self):
        entry = {"entry_id": "ref_a", "title": "Expected title", "year": "2020", "authors": [{"family": "Smith", "given": "A", "literal": ""}]}
        report = compare_metadata(entry, {"title": ["Different work"], "issued": {"date-parts": [[2020]]}, "author": [{"family": "Jones", "given": "B"}]}, "https://resolver.invalid")
        self.assertEqual(report["status"], "metadata_mismatch")


if __name__ == "__main__":
    unittest.main(verbosity=2)
