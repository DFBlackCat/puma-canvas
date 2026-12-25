"""PUMA Canvas Operation Ecosystem — capability expansion, blueprint library, interop, and diagnostics."""

from .app_catalogue import (
    TARGET_21_APPLICATIONS,
    build_capability_maturity_matrix,
    get_application_audit,
    list_application_audits,
)
from .candidate_integrations import (
    CANDIDATE_INTEGRATIONS,
    build_candidate_action_plan,
    get_candidate_integration,
    list_candidate_integrations,
)

__all__ = [
    "CANDIDATE_INTEGRATIONS",
    "TARGET_21_APPLICATIONS",
    "build_candidate_action_plan",
    "build_capability_maturity_matrix",
    "get_application_audit",
    "get_candidate_integration",
    "list_application_audits",
    "list_candidate_integrations",
]
