"""External ecosystem interoperability contracts (PUMA Quest v3)."""

from .quest_v3 import (
    CANVAS_INTEROP_CAPABILITIES,
    build_hybrid_gt_manifest,
    exchange_portable_blueprint,
    import_codegen_candidate_action,
    map_observed_outcomes,
    negotiate_compatibility,
    normalize_quest_device_metadata,
    normalize_research_mission,
    normalize_synthetic_persona,
    parse_hybrid_gt_manifest,
    parse_quest_dataset_manifest,
    verify_signed_execution_receipt,
)

__all__ = [
    "CANVAS_INTEROP_CAPABILITIES",
    "build_hybrid_gt_manifest",
    "exchange_portable_blueprint",
    "import_codegen_candidate_action",
    "map_observed_outcomes",
    "negotiate_compatibility",
    "normalize_quest_device_metadata",
    "normalize_research_mission",
    "normalize_synthetic_persona",
    "parse_hybrid_gt_manifest",
    "parse_quest_dataset_manifest",
    "verify_signed_execution_receipt",
]
