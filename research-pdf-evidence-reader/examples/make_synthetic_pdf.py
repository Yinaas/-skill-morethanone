#!/usr/bin/env python3
"""Generate an explicitly synthetic two-page PDF for layout integration tests.

Matplotlib is a test-generator dependency only.  The product pipeline does not
import it.  The output path must be outside the Skill directory.
"""
from __future__ import annotations

import argparse
from pathlib import Path


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, help="destination PDF outside the Skill directory")
    return parser.parse_args()


def main() -> int:
    args = arguments()
    destination = Path(args.out).expanduser().resolve()
    skill_root = Path(__file__).resolve().parent.parent
    if destination == skill_root or skill_root in destination.parents:
        parser_message = "refusing to place a generated PDF inside the Skill directory"
        raise SystemExit(parser_message)
    destination.parent.mkdir(parents=True, exist_ok=True)

    try:
        from matplotlib.backends.backend_pdf import PdfPages
        import matplotlib.pyplot as plt
    except ImportError as exc:
        raise SystemExit("Matplotlib is required only to generate this test PDF") from exc
    # TrueType fonts plus ToUnicode maps make Poppler's native text layer useful.
    plt.rcParams["pdf.fonttype"] = 42

    def new_page(pdf: PdfPages, page_number: int):
        figure = plt.figure(figsize=(8.5, 11))
        figure.text(0.5, 0.965, "SYNTHETIC LAYOUT FIXTURE — NOT SCIENTIFIC DATA",
                    ha="center", va="top", fontsize=13, family="DejaVu Sans")
        figure.text(0.5, 0.94, f"Synthetic running header | page {page_number}",
                    ha="center", va="top", fontsize=8, family="DejaVu Sans")
        return figure

    with PdfPages(destination, metadata={
        "Title": "Synthetic two-column continued-table layout fixture",
        "Author": "Synthetic generator",
        "Subject": "Non-scientific layout integration fixture",
        "Keywords": "synthetic, layout, two-column, continued-table",
    }) as pdf:
        figure = new_page(pdf, 1)
        left = [
            (0.895, "1. Layout methods"),
            (0.855, "L1-alpha left column first line."),
            (0.820, "L2-beta left column second line."),
            (0.770, "The entries below are layout tokens only."),
        ]
        for y, text in left:
            figure.text(0.065, y, text, ha="left", va="top", fontsize=10,
                        family="DejaVu Sans")
        figure.text(0.065, 0.705, "Table 1: Synthetic layout tokens",
                    ha="left", va="top", fontsize=10, family="DejaVu Sans")
        figure.text(0.065, 0.667,
                    "Item       Value     Unit\n"
                    "L-row-1    11        token\n"
                    "L-row-2    12        token",
                    ha="left", va="top", fontsize=9, family="DejaVu Sans Mono",
                    linespacing=1.8)
        figure.text(0.065, 0.090, "Synthetic footer: table continues on page 2.",
                    ha="left", va="bottom", fontsize=8, family="DejaVu Sans")

        right = [
            (0.895, "2. Formula and layout observations"),
            (0.855, "R1-gamma right column first line."),
            (0.820, "R2-delta right column second line."),
            (0.765, "Plain Unicode formula in the PDF text layer:"),
            (0.715, "E₀ = α² + β₁"),
            (0.660, "These symbols test only extraction and conversion."),
        ]
        for y, text in right:
            figure.text(0.555, y, text, ha="left", va="top", fontsize=10,
                        family="DejaVu Sans")
        pdf.savefig(figure)
        plt.close(figure)

        figure = new_page(pdf, 2)
        left = [
            (0.895, "3. Continued layout observations"),
            (0.855, "L3-epsilon page two left first line."),
            (0.820, "L4-zeta page two left second line."),
        ]
        for y, text in left:
            figure.text(0.065, y, text, ha="left", va="top", fontsize=10,
                        family="DejaVu Sans")
        figure.text(0.065, 0.755, "Table 1 (continued): no repeated header",
                    ha="left", va="top", fontsize=10, family="DejaVu Sans")
        # Deliberately no header row in this continuation.  tables.py must copy
        # the first-page header and mark that copy as derived.
        figure.text(0.065, 0.705,
                    "L-row-3    13        token\n"
                    "L-row-4    14        token",
                    ha="left", va="top", fontsize=9, family="DejaVu Sans Mono",
                    linespacing=1.8)
        figure.text(0.065, 0.090, "Synthetic footer: end of layout fixture.",
                    ha="left", va="bottom", fontsize=8, family="DejaVu Sans")

        right = [
            (0.895, "4. Non-scientific notice"),
            (0.855, "R3-eta page two right first line."),
            (0.820, "R4-theta page two right second line."),
            (0.755, "No commercial or scientific conclusion is supplied."),
            (0.700, "Numbers 11–14 only identify synthetic table rows."),
        ]
        for y, text in right:
            figure.text(0.555, y, text, ha="left", va="top", fontsize=10,
                        family="DejaVu Sans")
        pdf.savefig(figure)
        plt.close(figure)

    print(destination)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
