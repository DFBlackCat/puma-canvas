"""Non-invasive runtime compatibility adapters, diagnostics, and honesty matrix."""

from puma_canvas.compatibility.adapters import (
    ANDROID15_DISPLAY_ENTRY_COMBINED,
    ANDROID15_DISPLAY_TOOLBAR_COMBINED,
    ANDROID15_SETTINGS_SEARCH_BAR_COMBINED,
    ANDROID15_SETTINGS_SEARCH_BAR_ID,
    ANDROID16_SETTINGS_SEARCH_BAR,
    CHROME_FRE_DISMISS_XPATH,
    GOOGLE_MAPS_ENGLISH_SELECTORS,
    SETTINGS_FLOW_SELECTORS,
    AdapterContext,
    apply_runtime_adapters,
    detect_chrome_fre,
    inspect_google_maps_locale,
)
from puma_canvas.compatibility.diagnostics import (
    DIAGNOSTIC_CATEGORIES,
    DiagnosticResult,
    diagnose_failure,
)
from puma_canvas.compatibility.matrix import (
    CLASSIFICATION_META,
    CLASSIFICATIONS,
    classify_compatibility,
    normalize_classification,
    summarize_classifications,
    versions_differ,
)

__all__ = [
    "ANDROID15_DISPLAY_ENTRY_COMBINED",
    "ANDROID15_DISPLAY_TOOLBAR_COMBINED",
    "ANDROID15_SETTINGS_SEARCH_BAR_COMBINED",
    "ANDROID15_SETTINGS_SEARCH_BAR_ID",
    "ANDROID16_SETTINGS_SEARCH_BAR",
    "CHROME_FRE_DISMISS_XPATH",
    "CLASSIFICATION_META",
    "CLASSIFICATIONS",
    "DIAGNOSTIC_CATEGORIES",
    "GOOGLE_MAPS_ENGLISH_SELECTORS",
    "SETTINGS_FLOW_SELECTORS",
    "AdapterContext",
    "DiagnosticResult",
    "apply_runtime_adapters",
    "classify_compatibility",
    "detect_chrome_fre",
    "diagnose_failure",
    "inspect_google_maps_locale",
    "normalize_classification",
    "summarize_classifications",
    "versions_differ",
]
