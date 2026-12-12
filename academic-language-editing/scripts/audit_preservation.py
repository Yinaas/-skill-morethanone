#!/usr/bin/env python3
"""Deterministic lexical preservation audit for academic language editing.

Usage:
  python3 audit_preservation.py --original ORIGINAL.txt --revised REVISED.txt \
      --output audit.json

Exit 0: all lexical checks passed. Exit 1: at least one mismatch was reported.
Exit 2: input/output failure. This script does not prove semantic equivalence;
the Agent must still perform the logical and paraphrase audits in SKILL.md.
Only the Python 3 standard library is required.
"""

import argparse
from collections import Counter
import json
import re
import sys
from pathlib import Path


def joined(words):
    return "|".join(re.escape(word) for word in sorted(words, key=len, reverse=True))


NUMBER = r"(?:[<>≤≥~≈]\s*)?[-+−]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?"
UNIT = joined([
    "%", "\\%", "°C", "°F", "μmol", "µmol", "μg", "µg", "μm", "µm", "μs", "µs",
    "μL", "µL", "uL", "nL", "mL", "dL", "cL", "L", "nmol", "mmol", "mol", "mM",
    "nM", "pM", "M", "kPa", "MPa", "GPa", "Pa", "keV", "MeV", "GeV", "eV",
    "kWh", "Wh", "mAh", "Ah", "mA", "kA", "A", "kV", "mV", "V", "kW", "MW",
    "W", "kHz", "MHz", "GHz", "Hz", "rpm", "ng", "mg", "kg", "g", "nm",
    "mm", "cm", "km", "m", "ms", "ns", "ps", "min", "h", "s", "K", "J",
    "kJ", "MJ", "bar", "atm", "ppm", "ppb", "dB", "mT", "T", "Oe", "days",
    "day", "hours", "hour", "weeks", "week", "years", "year", "mol/L", "mg/kg",
])
UNIT_WITH_AFFIXES = (
    r"(?:" + UNIT + r")(?:(?:\^\{?[-+]?\d+\}?)|(?:[-–−]\d+)|(?:/[A-Za-zμµ]+))?"
)
QUANTITY = (
    NUMBER + r"(?:\s*(?:±|\\pm)\s*" + NUMBER + r")?"
    r"(?:\s*" + UNIT_WITH_AFFIXES + r")?"
)
QUANTITY_OR_RANGE = (
    QUANTITY + r"(?:\s*(?:[-–—−]|\bto\b)\s*" + QUANTITY + r")?"
)

HEDGES = [
    "prove", "proves", "demonstrate", "demonstrates", "establish", "establishes",
    "confirm", "confirms", "show", "shows", "indicate", "indicates", "suggest",
    "suggests", "support", "supports", "appears to", "may", "might", "could",
    "possibly", "potentially", "approximately", "about", "roughly", "unclear",
    "hypothesize", "hypothesized", "expected", "will", "must", "should", "shall",
    "would", "can", "cannot", "can not", "need to", "needs to", "ought to",
    "proved", "demonstrated", "established", "confirmed", "showed", "shown",
    "indicated", "suggested", "supported", "appeared to",
]
# Only third-person singular/base agreement variants are normalized. Past tense,
# lexeme changes, and modal changes remain visible to the audit.
HEDGE_AGREEMENT_ALIASES = {
    "proves": "prove",
    "demonstrates": "demonstrate",
    "establishes": "establish",
    "confirms": "confirm",
    "shows": "show",
    "indicates": "indicate",
    "suggests": "suggest",
    "supports": "support",
}
NEGATIONS = [
    "no evidence of", "evidence of no", "not necessarily", "not significant",
    "not", "no", "none", "never", "neither", "nor", "unless", "only if",
]
QUANTIFIERS = [
    "at least", "at most", "more than", "less than", "up to", "all", "every",
    "each", "most", "many", "few", "several", "some", "always", "often",
    "frequently", "occasionally", "rarely",
]
CONDITIONS_AND_EXCEPTIONS = [
    "provided that", "except when", "except if", "except", "if", "when", "unless",
    "only if", "otherwise", "assuming", "given that", "subject to", "even if",
    "in the presence of", "in the absence of",
]
RELATIONS = [
    "is associated with", "are associated with", "associated with",
    "correlate with", "correlates with", "correlated with", "covary with",
    "contribute to", "contributes to", "lead to", "leads to", "result in",
    "results in", "cause", "causes", "caused", "drive", "drives", "inhibit",
    "inhibits", "predict", "predicts", "outperform", "outperforms", "exceed",
    "exceeds", "comparable to", "observe", "observes", "observed", "detect",
    "detects", "detected",
]
CASE_INSENSITIVE_SEMANTIC_CATEGORIES = {
    "hedges", "negations", "quantifiers", "conditions_and_exceptions", "relations",
}


def phrase_pattern(expressions, ignore_case=False):
    body = joined(expressions)
    flags = re.IGNORECASE if ignore_case else 0
    return re.compile(r"(?<![A-Za-z])(" + body + r")(?![A-Za-z])", flags)


PANEL_LIST = r"\(\s*[a-z](?:\s*(?:,|[-–—−])\s*[a-z])*\s*\)"
REFERENCE_ID = r"S?\d+(?:\.\d+)*(?:" + PANEL_LIST + r"|[a-z])?"
NEXT_REFERENCE_ID = r"(?:S?\d+(?:\.\d+)*(?:" + PANEL_LIST + r"|[a-z])?|[a-z])"
MATH_ENVIRONMENTS = (
    r"\\begin\{(?P<environment>equation\*?|align\*?|aligned|gather\*?|multline\*?|eqnarray\*?|"
    r"alignat\*?|alignedat|flalign\*?|split|cases|array|matrix|pmatrix|bmatrix|vmatrix|Vmatrix|Bmatrix)\}"
    r".*?\\end\{(?P=environment)\}"
)

PATTERNS = {
    "urls_and_dois": re.compile(r"(?:https?://[^\s<>]+|\b10\.\d{4,9}/[^\s<>]+)", re.IGNORECASE),
    "latex_citations_and_refs": re.compile(
        r"\\(?:cite\w*|ref\w*|eqref|autoref|[Cc]ref|label|pageref)\s*"
        r"(?:\[[^\]]*\]\s*){0,2}\{[^{}]+\}"
    ),
    "numeric_bracket_citations": re.compile(
        r"\[\s*\d+(?:\s*(?:,|;|[-–])\s*\d+)*\s*\]"
    ),
    "author_year_citations": re.compile(
        r"\([^()\n]{0,200}?\b(?:19|20)\d{2}[a-z]?"
        r"(?:\s*[-–]\s*(?:19|20)?\d{2}[a-z]?)?[^()\n]{0,100}?\)"
        r"|\b[A-Z][A-Za-z'’\-]+(?:\s+(?:et al\.|and\s+[A-Z][A-Za-z'’\-]+|&\s+[A-Z][A-Za-z'’\-]+))?"
        r"\s+\((?:19|20)\d{2}[a-z]?\)"
    ),
    "figure_table_equation_refs": re.compile(
        r"\b(?:Supplementary\s+)?(?:Fig(?:ure)?s?\.?|Tables?|Equations?|Eqs?\.?|Sections?|Secs?\.?)\s*"
        + REFERENCE_ID
        + r"(?:\s*(?:[-–,]|\band\b)\s*" + NEXT_REFERENCE_ID + r")*",
        re.IGNORECASE,
    ),
    "display_math": re.compile(r"\$\$.*?\$\$|\\\[.*?\\\]", re.DOTALL),
    "inline_math": re.compile(r"(?<!\$)\$(?!\$).*?(?<!\$)\$(?!\$)|\\\(.*?\\\)", re.DOTALL),
    "math_environments": re.compile(MATH_ENVIRONMENTS, re.DOTALL),
    "numbers_and_units": re.compile(
        r"(?<![A-Za-z0-9_.])" + QUANTITY_OR_RANGE + r"(?![A-Za-z0-9_])"
    ),
    "hedges": phrase_pattern(HEDGES, ignore_case=True),
    "negations": phrase_pattern(NEGATIONS, ignore_case=True),
    "quantifiers": phrase_pattern(QUANTIFIERS, ignore_case=True),
    "conditions_and_exceptions": phrase_pattern(CONDITIONS_AND_EXCEPTIONS, ignore_case=True),
    "relations": phrase_pattern(RELATIONS, ignore_case=True),
}


def read_utf8(path):
    return Path(path).read_text(encoding="utf-8")


def normalize_token(category, value):
    if category not in CASE_INSENSITIVE_SEMANTIC_CATEGORIES:
        return value
    normalized = value.lower()
    if category == "hedges":
        normalized = HEDGE_AGREEMENT_ALIASES.get(normalized, normalized)
    return normalized


def counter_difference(original, revised):
    return {
        "missing_from_revised": dict(sorted((original - revised).items())),
        "added_in_revised": dict(sorted((revised - original).items())),
    }


def first_order_difference(original_sequence, revised_sequence):
    for index, (original, revised) in enumerate(zip(original_sequence, revised_sequence)):
        if original != revised:
            return {"index": index, "original": original, "revised": revised}
    if len(original_sequence) != len(revised_sequence):
        index = min(len(original_sequence), len(revised_sequence))
        return {
            "index": index,
            "original": original_sequence[index] if index < len(original_sequence) else None,
            "revised": revised_sequence[index] if index < len(revised_sequence) else None,
        }
    return None


def audit(original_text, revised_text, original_path, revised_path):
    categories = {}
    all_passed = True
    for name, pattern in PATTERNS.items():
        original_matches = list(pattern.finditer(original_text))
        revised_matches = list(pattern.finditer(revised_text))
        original_sequence = [normalize_token(name, match.group(0)) for match in original_matches]
        revised_sequence = [normalize_token(name, match.group(0)) for match in revised_matches]
        original = Counter(original_sequence)
        revised = Counter(revised_sequence)
        counts_passed = original == revised
        order_passed = original_sequence == revised_sequence
        passed = counts_passed and order_passed
        all_passed = all_passed and passed
        categories[name] = {
            "pass": passed,
            "counts_pass": counts_passed,
            "order_pass": order_passed,
            "first_order_difference": first_order_difference(original_sequence, revised_sequence),
            "original_counts": dict(sorted(original.items())),
            "revised_counts": dict(sorted(revised.items())),
            **counter_difference(original, revised),
            "original_occurrences": [
                {"text": match.group(0), "start": match.start(), "end": match.end()}
                for match in original_matches
            ],
            "revised_occurrences": [
                {"text": match.group(0), "start": match.start(), "end": match.end()}
                for match in revised_matches
            ],
        }
    return {
        "status": "pass" if all_passed else "mismatch",
        "original_file": str(original_path),
        "revised_file": str(revised_path),
        "categories": categories,
        "normalization": (
            "Semantic phrase categories are case-insensitive. Only third-person singular/base "
            "agreement variants of the same evidential lexeme are normalized; tense and lexeme changes are not."
        ),
        "limitations": (
            "Deterministic lexical and ordering comparison only. A pass does not establish semantic equivalence, "
            "correct citation-to-claim attachment, or correct grammar. Inspect every mismatch; explicit "
            "case-authorized formatting changes require a documented manual review and resolution record."
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", required=True, help="UTF-8 source text")
    parser.add_argument("--revised", required=True, help="UTF-8 polished text")
    parser.add_argument("--output", required=True, help="UTF-8 JSON audit report")
    args = parser.parse_args()
    try:
        original_text = read_utf8(args.original)
        revised_text = read_utf8(args.revised)
        report = audit(original_text, revised_text, args.original, args.revised)
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    except (OSError, UnicodeError, ValueError, re.error) as exc:
        print(f"audit_preservation: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"status": report["status"], "output": str(output)}, ensure_ascii=False))
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
