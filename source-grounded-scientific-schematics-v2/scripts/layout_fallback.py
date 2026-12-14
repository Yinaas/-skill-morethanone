"""Pure-Python Sugiyama-lite fallback for mechanism/flow/structure layouts.

Inputs: work/figure_spec.json, verified entities and relations.
Outputs: work/layout.json with deterministic ranks, nesting, routing, and geometry issues.
Dependencies: stdlib only; implementation resides in stage3_layout.py.
Degradation: cycles/crossings/overflow are reported, never silently hidden.
"""
from stage3_layout import main, schematic_layout, topological_ranks


def sugiyama_lite(figure, spec, entities, relations, logger):
    """Public deterministic fallback entry point used by layout.py."""
    return schematic_layout(figure, spec, entities, relations, logger)


if __name__ == "__main__":
    raise SystemExit(main())
