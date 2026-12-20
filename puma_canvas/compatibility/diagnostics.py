"""Nine-category root-cause diagnostic classifier for app automation failures."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

DIAGNOSTIC_CATEGORIES: tuple[str, ...] = (
    "app_version_incompatibility",
    "android_os_incompatibility",
    "oem_interface_difference",
    "locale_difference",
    "first_run_preparation",
    "missing_permissions",
    "authentication_required",
    "automation_defect",
    "incorrect_starting_state",
)

_OEM_NON_PIXEL_MANUFACTURERS = frozenset({
    "samsung",
    "xiaomi",
    "redmi",
    "poco",
    "oneplus",
    "oppo",
    "vivo",
    "huawei",
    "honor",
    "realme",
    "sony",
    "lg",
    "asus",
    "motorola",
    "nokia",
    "nothing",
})


@dataclass(frozen=True)
class DiagnosticResult:
    """Structured plain-English diagnostic plus expandable technical details."""

    category: str
    summary: str
    recommended_action: str
    technical_details: str
    suggested_classification: str
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _is_english_locale(locale: str) -> bool:
    raw = str(locale or "").strip().lower().replace("_", "-")
    if not raw:
        return True
    return raw == "en" or raw.startswith("en-")


def _normalize_app_label(app_id: str) -> str:
    labels = {
        "google_chrome": "Chrome",
        "chrome": "Chrome",
        "com.android.chrome": "Chrome",
        "google_maps": "Google Maps",
        "com.google.android.apps.maps": "Google Maps",
        "settings": "Android Settings",
        "android_settings": "Android Settings",
        "com.android.settings": "Android Settings",
    }
    key = str(app_id or "").strip().lower()
    return labels.get(key, app_id or "The app")


def _extract_os_major(os_version: str) -> str:
    raw = str(os_version or "").strip()
    if not raw:
        return ""
    return raw.split(".", 1)[0].strip()


def _build_technical(
    *,
    category: str,
    app_id: str,
    error_text: str,
    os_version: str,
    installed_version: str,
    reference_version: str,
    manufacturer: str,
    locale: str,
    expected_state: str,
    actual_state: str,
    indicators: list[str],
) -> str:
    parts = [f"category={category}"]
    if app_id:
        parts.append(f"app={app_id}")
    if installed_version or reference_version:
        parts.append(f"version={installed_version or 'unknown'} (ref {reference_version or 'none'})")
    if os_version:
        parts.append(f"android={os_version}")
    if manufacturer:
        parts.append(f"manufacturer={manufacturer}")
    if locale:
        parts.append(f"locale={locale}")
    if expected_state or actual_state:
        parts.append(f"state={actual_state or 'unknown'} (expected {expected_state or 'unspecified'})")
    if indicators:
        parts.append(f"indicators={', '.join(indicators)}")
    if error_text:
        trimmed = " ".join(str(error_text).split())[:360]
        parts.append(f"error={trimmed}")
    return "; ".join(parts)


def diagnose_failure(
    *,
    app_id: str = "",
    error_text: str = "",
    page_source: str = "",
    os_version: str = "",
    installed_version: str = "",
    reference_version: str = "",
    manufacturer: str = "",
    locale: str = "",
    expected_state: str = "",
    actual_state: str = "",
    metadata: dict[str, Any] | None = None,
) -> DiagnosticResult:
    """Classify a failure into one of the 9 diagnostic root-cause categories."""
    meta = metadata if isinstance(metadata, dict) else {}
    explicit_cat = str(meta.get("diagnostic_category") or meta.get("category") or "").strip().lower()
    err_low = str(error_text or "").strip().lower()
    xml_low = str(page_source or "").strip().lower()
    combined = f"{err_low} {xml_low}"
    app_label = _normalize_app_label(app_id)
    mfg_low = str(manufacturer or "").strip().lower()
    app_low = str(app_id or "").strip().lower()
    os_major = _extract_os_major(os_version)
    ref_ver = str(reference_version or "").strip()
    inst_ver = str(installed_version or "").strip()
    version_diff = bool(inst_ver and ref_ver and inst_ver.casefold() != ref_ver.casefold())

    def result(
        category: str,
        summary: str,
        recommended_action: str,
        suggested_classification: str,
        indicators: list[str] | None = None,
    ) -> DiagnosticResult:
        inds = list(indicators or [])
        tech = _build_technical(
            category=category,
            app_id=app_id,
            error_text=error_text,
            os_version=os_version,
            installed_version=installed_version,
            reference_version=reference_version,
            manufacturer=manufacturer,
            locale=locale,
            expected_state=expected_state,
            actual_state=actual_state,
            indicators=inds,
        )
        return DiagnosticResult(
            category=category,
            summary=summary,
            recommended_action=recommended_action,
            technical_details=tech,
            suggested_classification=suggested_classification,
            evidence={"indicators": inds, "version_differs": version_diff},
        )

    if explicit_cat in DIAGNOSTIC_CATEGORIES:
        defaults = _category_templates(
            explicit_cat,
            app_label=app_label,
            inst_ver=inst_ver,
            ref_ver=ref_ver,
            os_version=os_version,
            manufacturer=manufacturer,
            locale=locale,
        )
        return result(
            explicit_cat,
            str(meta.get("summary") or defaults[0]),
            str(meta.get("recommended_action") or defaults[1]),
            defaults[2],
            indicators=[f"explicit:{explicit_cat}"],
        )

    # 1. First-run setup / FRE screens (Chrome and general onboarding).
    fre_markers = [
        tok
        for tok in (
            "welcome to chrome",
            "add account to device",
            "use without an account",
            "signin_fre_continue_button",
            "signin_fre_dismiss_button",
            "fre_pager",
            "first run",
            "first-run",
            "accept & continue",
            "get started",
        )
        if tok in combined
    ]
    if fre_markers:
        if "chrome" in app_low or any("chrome" in m or "fre" in m for m in fre_markers):
            return result(
                "first_run_preparation",
                "Chrome is displaying its first-run setup screen. Complete initial setup before executing this action.",
                "Dismiss or complete Chrome's welcome screen on the device (or opt in explicitly during disposable virtual lab setup).",
                "preparation_required",
                indicators=fre_markers,
            )
        return result(
            "first_run_preparation",
            f"{app_label} is showing its first-run setup screen. Complete onboarding before running this action.",
            f"Complete initial setup for {app_label} and re-run readiness checks.",
            "preparation_required",
            indicators=fre_markers,
        )

    # 2. Missing runtime permissions.
    perm_markers = [
        tok
        for tok in (
            "permission_allow_button",
            "permissioncontroller",
            "securityexception",
            "permission denied",
            "missing permission",
            "requires permission",
            "android.permission.",
            "grant permission",
            "allow ",
        )
        if tok in combined and (tok != "allow " or ("to access" in combined or "notifications" in combined or "location" in combined))
    ]
    if perm_markers:
        return result(
            "missing_permissions",
            f"{app_label} is blocked waiting for an Android permission grant.",
            f"Grant the required runtime permissions for {app_label} and retry the action.",
            "preparation_required",
            indicators=perm_markers[:4],
        )

    # 3. Authentication / login / MFA required.
    auth_markers = [
        tok
        for tok in (
            "sign in to continue",
            "sign in required",
            "authentication required",
            "enter your password",
            "enter password",
            "2-step verification",
            "two-factor",
            "verify your identity",
            "logged out",
            "not signed in",
            "please log in",
            "otp",
            "passcode required",
        )
        if tok in combined
    ]
    if auth_markers:
        return result(
            "authentication_required",
            f"{app_label} requires an authenticated session before this action can run.",
            f"Sign in to the prepared account for {app_label} on the device and update its status in Accounts.",
            "preparation_required",
            indicators=auth_markers[:4],
        )

    # 4. Locale / language mismatch.
    locale_markers = [
        tok for tok in ("locale mismatch", "language mismatch", "non-english", "english label")
        if tok in combined
    ]
    if locale_markers or (
        locale
        and not _is_english_locale(locale)
        and (
            app_low in {"google_maps", "com.google.android.apps.maps", "settings", "com.android.settings"}
            or any(t in err_low for t in ("xpath", "not found", "search here", "directions", "brightness"))
        )
    ):
        loc_display = locale or "non-English"
        return result(
            "locale_difference",
            f"{app_label} automation expects English UI labels, but the device locale is {loc_display}.",
            f"Switch the device language to English (en-GB or en-US) before running {app_label} actions.",
            "preparation_required",
            indicators=locale_markers or [f"locale:{loc_display}"],
        )

    # 5. OEM interface difference (non-Pixel Settings or OEM-customised shell).
    oem_markers = [
        tok for tok in ("oem", "samsung", "oneui", "one ui", "miui", "hyperos", "coloros", "oxygenos", "emui")
        if tok in combined
    ]
    if oem_markers or (
        app_low in {"settings", "android_settings", "com.android.settings"}
        and mfg_low in _OEM_NON_PIXEL_MANUFACTURERS
        and any(t in err_low for t in ("xpath", "not found", "selector", "state", "toolbar", "search_bar"))
    ):
        vendor = manufacturer or "this manufacturer"
        return result(
            "oem_interface_difference",
            f"{app_label} uses a customised {vendor} layout that differs from the reference Google Pixel interface.",
            "Verify the action on a Google Pixel/AOSP image, or record an OEM-specific compatibility adapter.",
            "known_incompatible",
            indicators=oem_markers or [f"manufacturer:{mfg_low}"],
        )

    # 6. Android OS incompatibility (e.g. Android 15 vs Android 16 Settings selectors).
    os_markers = [
        tok
        for tok in (
            "search_action_bar_title",
            "search_bar_title",
            "minsdkversion",
            "unsupported android",
            "android os incompatibility",
            "api level",
            "os version",
        )
        if tok in combined
    ]
    if os_markers or (
        app_low in {"settings", "android_settings", "com.android.settings"}
        and os_major
        and ref_ver
        and os_major != _extract_os_major(ref_ver)
        and any(t in err_low for t in ("xpath", "not found", "selector", "main_state", "validation failed"))
    ):
        return result(
            "android_os_incompatibility",
            (
                f"{app_label} UI differs on Android {os_version or 'this OS'} "
                f"compared with the reference Android {ref_ver or '16'} layout."
            ),
            "Enable the matching runtime compatibility adapter (when available) or re-test on the reference Android release.",
            "known_incompatible",
            indicators=os_markers or [f"android:{os_major}!={_extract_os_major(ref_ver)}"],
        )

    # 7. App version incompatibility (requires actual failure evidence, not version difference alone).
    ver_markers = [
        tok
        for tok in (
            "version mismatch",
            "incompatible app",
            "unsupported app",
            "app version",
            "pin mismatch",
            "activity not found",
            "unable to resolve intent",
        )
        if tok in err_low
    ]
    if ver_markers or (
        version_diff
        and any(t in err_low for t in ("xpath", "element not found", "no such element", "selector not found", "nosuchelement"))
    ):
        if error_text.strip():
            return result(
                "app_version_incompatibility",
                (
                    f"{app_label} v{inst_ver or 'unknown'} failed against selectors written for "
                    f"v{ref_ver or 'the reference version'}."
                ),
                "Record the affected actions and verify whether an adapter or app version alignment resolves the failure.",
                "known_incompatible",
                indicators=ver_markers or [f"version_diff:{inst_ver}!={ref_ver}"],
            )

    # 8. Incorrect starting state / blocking dialog / wrong screen.
    state_markers = [
        tok
        for tok in (
            "transitionerror",
            "validation failed",
            "not in initial state",
            "incorrect starting state",
            "unexpected screen",
            "wrong screen",
            "wrong state",
            "could not navigate",
            "popup",
            "dialog blocking",
            "not on home",
            "already open",
        )
        if tok in err_low
    ]
    if state_markers or (expected_state and actual_state and expected_state != actual_state):
        return result(
            "incorrect_starting_state",
            f"{app_label} was not on the expected starting screen when the action began.",
            f"Return {app_label} to its initial screen (or clear blocking dialogs) and retry the action.",
            "untested",
            indicators=state_markers or [f"state:{actual_state}!={expected_state}"],
        )

    # 9. Automation defect (framework/script/locator/WebDriver defect).
    defect_markers = [
        tok
        for tok in (
            "attributeerror",
            "typeerror",
            "keyerror",
            "valueerror",
            "indexerror",
            "zerodivisionerror",
            "syntaxerror",
            "invalid xpath",
            "invalidselector",
            "traceback",
            "uiautomator2",
            "webdriver",
            "staleelement",
            "appium",
        )
        if tok in err_low
    ]
    return result(
        "automation_defect",
        f"The automation step for {app_label} hit an internal or driver defect before completing.",
        "Inspect the technical details below to resolve the script, locator, or driver error and re-run.",
        "untested",
        indicators=defect_markers or ["unclassified_runtime_error"],
    )


def _category_templates(
    category: str,
    *,
    app_label: str,
    inst_ver: str,
    ref_ver: str,
    os_version: str,
    manufacturer: str,
    locale: str,
) -> tuple[str, str, str]:
    mapping = {
        "app_version_incompatibility": (
            f"{app_label} v{inst_ver or 'unknown'} is incompatible with selectors targeting v{ref_ver or 'reference'}.",
            "Install a verified version or apply a tested compatibility adapter.",
            "known_incompatible",
        ),
        "android_os_incompatibility": (
            f"{app_label} layout differs on Android {os_version or 'this release'}.",
            "Enable the Android OS compatibility adapter or run on the reference OS release.",
            "known_incompatible",
        ),
        "oem_interface_difference": (
            f"{manufacturer or 'OEM'} customisations alter the {app_label} interface.",
            "Re-test on a Google Pixel/AOSP image or add an OEM-specific adapter.",
            "known_incompatible",
        ),
        "locale_difference": (
            f"{app_label} expects English labels, whereas device locale is {locale or 'non-English'}.",
            "Switch device language to English before running this action.",
            "preparation_required",
        ),
        "first_run_preparation": (
            f"{app_label} is displaying its first-run setup screen. Complete initial setup before executing this action.",
            "Complete initial app onboarding on the device and re-run.",
            "preparation_required",
        ),
        "missing_permissions": (
            f"{app_label} is missing required Android runtime permissions.",
            "Grant the required permissions on the device before executing this action.",
            "preparation_required",
        ),
        "authentication_required": (
            f"{app_label} requires an active signed-in account.",
            "Sign in on the device and record account readiness in the Accounts tab.",
            "preparation_required",
        ),
        "automation_defect": (
            f"An automation script or driver defect prevented {app_label} from completing.",
            "Review the technical details and fix the underlying locator, script, or driver issue.",
            "untested",
        ),
        "incorrect_starting_state": (
            f"{app_label} started from an unexpected screen or state.",
            "Return the app to its initial screen and re-run the action.",
            "untested",
        ),
    }
    return mapping[category]


__all__ = [
    "DIAGNOSTIC_CATEGORIES",
    "DiagnosticResult",
    "diagnose_failure",
]
