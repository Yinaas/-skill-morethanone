#!/usr/bin/env python3
"""Synthetic regression tests for audit_preservation.py; no official case data."""

import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import audit_preservation


class PreservationAuditTests(unittest.TestCase):
    def report(self, original, revised):
        return audit_preservation.audit(original, revised, "original", "revised")

    def assert_mismatch(self, original, revised, category):
        report = self.report(original, revised)
        self.assertEqual("mismatch", report["status"])
        self.assertFalse(report["categories"][category]["pass"], category)

    def test_unchanged_text_passes(self):
        text = (
            "The results indicate that X may improve recovery (Smith, 2020). "
            "Fig. 2a shows 12.4 ± 1.3 days [7].\\[y = 3\\]"
        )
        self.assertEqual("pass", self.report(text, text)["status"])

    def test_agreement_inflection_is_not_a_hedge_change(self):
        original = "The results indicates a trend."
        revised = "The results indicate a trend."
        report = self.report(original, revised)
        self.assertEqual("pass", report["status"])
        self.assertTrue(report["categories"]["hedges"]["pass"])

    def test_evidential_lexeme_change_fails(self):
        self.assert_mismatch(
            "The results indicate a trend.", "The results demonstrate a trend.", "hedges"
        )

    def test_volume_unit_change_fails(self):
        self.assert_mismatch("Use 10 mL.", "Use 10 L.", "numbers_and_units")

    def test_supplementary_and_panel_reference_changes_fail(self):
        self.assert_mismatch(
            "Table S1 and Fig. 2a", "Table S2 and Fig. 2b", "figure_table_equation_refs"
        )

    def test_inequality_range_and_uncertainty_deletion_fails(self):
        self.assert_mismatch(r"<5–10 \pm 2", "5 10 2", "numbers_and_units")

    def test_equation_environment_change_fails(self):
        self.assert_mismatch(
            r"\begin{equation}X=Y\end{equation}",
            r"\begin{equation}X=Z\end{equation}",
            "math_environments",
        )

    def test_modality_change_fails(self):
        self.assert_mismatch(
            "Users must verify and should report.",
            "Users can verify and need to report.",
            "hedges",
        )

    def test_condition_and_exception_deletion_fails(self):
        self.assert_mismatch(
            "If X occurs, except when Y, Z may occur.",
            "X occurs and Y and Z may occur.",
            "conditions_and_exceptions",
        )

    def test_author_year_change_fails(self):
        self.assert_mismatch("(Smith, 2020)", "(Jones, 2020)", "author_year_citations")
        self.assert_mismatch("Smith (2020)", "Jones (2020)", "author_year_citations")

    def test_double_optional_citation_argument_change_fails(self):
        self.assert_mismatch(
            r"\cite[see][p. 3]{smith}", r"\cite[see][p. 3]{jones}", "latex_citations_and_refs"
        )

    def test_display_math_change_fails(self):
        self.assert_mismatch(r"\[y = 3\]", r"\[y = 4\]", "display_math")

    def test_reordering_equal_multiset_fails(self):
        self.assert_mismatch(
            "Fig. 1 shows 10 mV. Fig. 2 shows 20 mV.",
            "Fig. 2 shows 20 mV. Fig. 1 shows 10 mV.",
            "figure_table_equation_refs",
        )

    def test_parenthesized_panel_changes_and_deletion_fail(self):
        self.assert_mismatch(
            "Fig. 1(a,b) shows X.", "Fig. 1(a,c) shows X.", "figure_table_equation_refs"
        )
        self.assert_mismatch(
            "Fig. 1(a–c) shows X.", "Fig. 1 shows X.", "figure_table_equation_refs"
        )

    def test_unicode_minus_and_range_deletion_fail(self):
        self.assert_mismatch("−5 mV", "5 mV", "numbers_and_units")
        self.assert_mismatch("1−3 mV", "1 3 mV", "numbers_and_units")

    def test_past_evidential_lexeme_and_tense_changes_fail(self):
        self.assert_mismatch(
            "The results indicated an effect.", "The results demonstrated an effect.", "hedges"
        )
        self.assert_mismatch(
            "The data suggested an effect.", "The data proved an effect.", "hedges"
        )
        self.assert_mismatch(
            "The results indicated an effect.", "The results indicate an effect.", "hedges"
        )

    def test_alignat_environment_symbol_change_fails(self):
        self.assert_mismatch(
            r"\begin{alignat}{2}X&=Y\end{alignat}",
            r"\begin{alignat}{2}X&=Z\end{alignat}",
            "math_environments",
        )

    def test_occurrence_offsets_support_source_mapping(self):
        report = self.report("Use 10 mL.", "Use 10 mL.")
        occurrence = report["categories"]["numbers_and_units"]["original_occurrences"][0]
        self.assertEqual({"text": "10 mL", "start": 4, "end": 9}, occurrence)


if __name__ == "__main__":
    unittest.main(verbosity=2)
