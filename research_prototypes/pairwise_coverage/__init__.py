"""Isolated research prototype for constrained pairwise (t=2) coverage.

This package is strictly confined to ``research_prototypes/pairwise_coverage/``
and must remain excluded from shipped PUMA Canvas installers and archives.
It uses only the Python standard library and has zero imports from
``puma_canvas``.
"""

from .generator import (
    Constraint,
    CoveringArrayResult,
    Dimension,
    PairUniverse,
    VerificationReport,
    compute_cartesian_size,
    compute_valid_pair_universe,
    export_rows_csv,
    export_rows_json,
    forbid_combination,
    generate_pairwise_covering_array,
    require_value_if,
    verify_covering_array,
)

__all__ = [
    "Constraint",
    "CoveringArrayResult",
    "Dimension",
    "PairUniverse",
    "VerificationReport",
    "compute_cartesian_size",
    "compute_valid_pair_universe",
    "export_rows_csv",
    "export_rows_json",
    "forbid_combination",
    "generate_pairwise_covering_array",
    "require_value_if",
    "verify_covering_array",
]
