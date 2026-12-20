"""Non-invasive in-memory runtime compatibility adapters for pinned NFI PUMA apps.

No third-party file inside ``puma/`` is ever modified on disk. All adjustments
apply strictly in memory for the duration of ``apply_runtime_adapters(...)`` and
are restored unconditionally on context exit.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
import threading
from typing import Any, Iterator

from puma_canvas.compatibility.diagnostics import diagnose_failure

_ADAPTER_LOCK = threading.RLock()

# Verified against pinned NFI PUMA 7.1.0 (commit 2692ddc896c624d12ea8f8c877948992375cb877).
ANDROID16_SETTINGS_SEARCH_BAR = '//*[@resource-id="com.android.settings:id/search_bar_title"]'
ANDROID15_SETTINGS_SEARCH_BAR_ID = "com.android.settings:id/search_action_bar_title"
ANDROID15_SETTINGS_SEARCH_BAR_COMBINED = (
    '//*[@resource-id="com.android.settings:id/search_bar_title" '
    'or @resource-id="com.android.settings:id/search_action_bar_title"]'
)
ANDROID15_DISPLAY_TOOLBAR_COMBINED = (
    '//*[@resource-id="com.android.settings:id/collapsing_toolbar" '
    'and (@content-desc="Display & touch" or @content-desc="Display")]'
)
ANDROID15_DISPLAY_ENTRY_COMBINED = (
    '//*[@resource-id="android:id/title" '
    'and (@text="Display & touch" or @text="Display")]'
)

SETTINGS_FLOW_SELECTORS: tuple[str, ...] = (
    "MAIN_SEARCH_BAR",
    "Display & touch",
    "Brightness level",
    "BRIGHTNESS_SLIDER",
    "Screen timeout",
    "SCREEN_TIMEOUT_SELECTED_OPTION",
)

CHROME_FRE_DISMISS_XPATH = (
    '//android.widget.Button[@resource-id="com.android.chrome:id/signin_fre_dismiss_button" '
    'or @text="Use without an account"]'
)

_CHROME_FRE_INDICATORS: tuple[tuple[str, str], ...] = (
    ("welcome to chrome", "Welcome to Chrome"),
    ("add account to device", "Add account to device"),
    ("use without an account", "Use without an account"),
    ("com.android.chrome:id/signin_fre_continue_button", "signin_fre_continue_button"),
    ("com.android.chrome:id/signin_fre_dismiss_button", "signin_fre_dismiss_button"),
    ("com.android.chrome:id/fre_pager", "fre_pager"),
)

GOOGLE_MAPS_ENGLISH_SELECTORS: tuple[tuple[str, str], ...] = (
    ("HOME_SEARCH_BOX", '@content-desc="Search here"'),
    ("PLACE_DIRECTIONS_BUTTON", 'starts-with(@content-desc, "Directions to") | @text="Directions"'),
    ("DIRECTIONS_START_LOCATION", 'starts-with(@content-desc, "Start location")'),
    ("DIRECTIONS_DRIVING_MODE", 'starts-with(@content-desc, "Driving mode")'),
    ("DIRECTIONS_START_BUTTON", '@content-desc="Start"'),
    ("NAVIGATION_CLOSE_BUTTON", '@content-desc="Close navigation"'),
    ("TransportType.CAR", "Driving mode"),
    ("TransportType.BIKE", "Bicycling mode"),
)


@dataclass
class AdapterContext:
    """Record of runtime adapters evaluated and applied during a single execution."""

    app_id: str
    os_version: str
    app_version: str
    locale: str = ""
    environment_kind: str = "unknown"
    applied_adapter_ids: list[str] = field(default_factory=list)
    diagnostics: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    inspected_selectors: dict[str, Any] = field(default_factory=dict)
    patched_in_memory: bool = False
    fre_detected: bool = False
    fre_dismissed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _normalize_app_id(app_id: str) -> str:
    low = str(app_id or "").strip().lower()
    if low in {"settings", "android_settings", "com.android.settings"}:
        return "settings"
    if low in {"google_chrome", "chrome", "com.android.chrome"}:
        return "google_chrome"
    if low in {"google_maps", "maps", "com.google.android.apps.maps"}:
        return "google_maps"
    return low


def _is_english_locale(locale: str) -> bool:
    raw = str(locale or "").strip().lower().replace("_", "-")
    if not raw:
        return True
    return raw == "en" or raw.startswith("en-")


def _os_major(os_version: str) -> str:
    raw = str(os_version or "").strip()
    if not raw:
        return ""
    return raw.split(".", 1)[0].strip()


def detect_chrome_fre(page_source: str) -> dict[str, Any]:
    """Inspect a UI XML dump for Chrome's First-Run Experience (FRE) screen."""
    raw = str(page_source or "")
    low = raw.lower()
    found = [label for needle, label in _CHROME_FRE_INDICATORS if needle in low]
    detected = bool(found)
    diagnostic: dict[str, Any] | None = None
    if detected:
        diagnostic = diagnose_failure(
            app_id="google_chrome",
            error_text="Chrome first-run setup screen detected in UI hierarchy.",
            page_source=raw,
        ).to_dict()
    return {
        "detected": detected,
        "indicators": found,
        "classification": "preparation_required" if detected else "",
        "dismiss_xpath": CHROME_FRE_DISMISS_XPATH if detected else "",
        "diagnostic": diagnostic,
    }


def inspect_google_maps_locale(locale: str) -> dict[str, Any]:
    """Emit locale diagnostics when Google Maps runs under a non-English locale."""
    clean_locale = str(locale or "").strip()
    english = _is_english_locale(clean_locale)
    selectors = [{"name": name, "selector": expr} for name, expr in GOOGLE_MAPS_ENGLISH_SELECTORS]
    diagnostic: dict[str, Any] | None = None
    if clean_locale and not english:
        diagnostic = diagnose_failure(
            app_id="google_maps",
            error_text="Non-English locale detected for Google Maps English-label selectors.",
            locale=clean_locale,
        ).to_dict()
    return {
        "locale": clean_locale,
        "is_english": english,
        "requires_english_labels": True,
        "affected_selectors": selectors,
        "diagnostic": diagnostic,
    }


def _apply_android15_settings_patch(ctx: AdapterContext) -> list[tuple[str, Any]]:
    """Patch pinned AndroidSettings selectors in memory and return restore callbacks."""
    restore_ops: list[tuple[str, Any]] = []
    try:
        from puma.apps.android.settings import settings as settings_mod
        from puma.apps.android.settings import xpaths as settings_xpaths
        from puma.state_graph.state import scroll_to
    except ImportError:
        ctx.warnings.append(
            "PUMA AndroidSettings module is not importable in this environment; recorded adapter metadata only."
        )
        return restore_ops

    ctx.inspected_selectors["settings"] = {
        "original_main_search_bar": getattr(settings_xpaths, "MAIN_SEARCH_BAR", ""),
        "combined_main_search_bar": ANDROID15_SETTINGS_SEARCH_BAR_COMBINED,
        "combined_display_toolbar": ANDROID15_DISPLAY_TOOLBAR_COMBINED,
        "combined_display_entry": ANDROID15_DISPLAY_ENTRY_COMBINED,
        "display_brightness_label": getattr(settings_xpaths, "DISPLAY_BRIGHTNESS_LEVEL", "Brightness level"),
        "brightness_slider": getattr(settings_xpaths, "BRIGHTNESS_SLIDER", ""),
        "screen_timeout_selected_option": getattr(settings_xpaths, "SCREEN_TIMEOUT_SELECTED_OPTION", ""),
        "verified_flow_selectors": list(SETTINGS_FLOW_SELECTORS),
    }

    # 1. Patch xpaths.MAIN_SEARCH_BAR and settings_mod.MAIN_SEARCH_BAR in memory.
    orig_xpaths_bar = settings_xpaths.MAIN_SEARCH_BAR
    settings_xpaths.MAIN_SEARCH_BAR = ANDROID15_SETTINGS_SEARCH_BAR_COMBINED
    restore_ops.append(("xpaths.MAIN_SEARCH_BAR", (settings_xpaths, "MAIN_SEARCH_BAR", orig_xpaths_bar)))

    if hasattr(settings_mod, "MAIN_SEARCH_BAR"):
        orig_mod_bar = settings_mod.MAIN_SEARCH_BAR
        settings_mod.MAIN_SEARCH_BAR = ANDROID15_SETTINGS_SEARCH_BAR_COMBINED
        restore_ops.append(("settings.MAIN_SEARCH_BAR", (settings_mod, "MAIN_SEARCH_BAR", orig_mod_bar)))

    # 2. Patch AndroidSettings.main_state.present_xpaths in memory.
    settings_cls = getattr(settings_mod, "AndroidSettings", None)
    main_state = getattr(settings_cls, "main_state", None) if settings_cls is not None else None
    if main_state is not None and isinstance(getattr(main_state, "present_xpaths", None), list):
        orig_main_xpaths = list(main_state.present_xpaths)
        new_main_xpaths = [
            ANDROID15_SETTINGS_SEARCH_BAR_COMBINED if xp == orig_xpaths_bar or "search_bar_title" in xp else xp
            for xp in orig_main_xpaths
        ]
        if ANDROID15_SETTINGS_SEARCH_BAR_COMBINED not in new_main_xpaths:
            new_main_xpaths.insert(0, ANDROID15_SETTINGS_SEARCH_BAR_COMBINED)
        main_state.present_xpaths = new_main_xpaths
        restore_ops.append(("main_state.present_xpaths", (main_state, "present_xpaths", orig_main_xpaths)))

    ctx.applied_adapter_ids.append("android15_settings_search_bar_title")

    # 3. Patch Display & touch / Display label on display_state and transition for set_brightness/get_brightness.
    display_state = getattr(settings_cls, "display_state", None) if settings_cls is not None else None
    if display_state is not None and isinstance(getattr(display_state, "present_xpaths", None), list):
        orig_display_xpaths = list(display_state.present_xpaths)
        new_display_xpaths = [
            ANDROID15_DISPLAY_TOOLBAR_COMBINED
            if ("collapsing_toolbar" in xp and "Display & touch" in xp)
            else xp
            for xp in orig_display_xpaths
        ]
        if new_display_xpaths != orig_display_xpaths:
            display_state.present_xpaths = new_display_xpaths
            restore_ops.append(("display_state.present_xpaths", (display_state, "present_xpaths", orig_display_xpaths)))

    if main_state is not None and display_state is not None:
        from time import sleep as _sleep

        for trans in getattr(main_state, "transitions", ()):
            if getattr(trans, "to_state", None) is display_state:
                orig_fn = trans.ui_actions
                target_scroll = scroll_to(ANDROID15_DISPLAY_ENTRY_COMBINED, swipe_down=False)

                def _open_display_compat(driver: Any, _st: Any = target_scroll) -> None:
                    driver.swipe_to_find_element(_st.locator, _st.max_swipes, _st.swipe_down).click()
                    _sleep(1)

                _open_display_compat.__name__ = "open_display_and_touch_compat"
                trans.ui_actions = _open_display_compat
                restore_ops.append(("main_to_display.ui_actions", (trans, "ui_actions", orig_fn)))
                ctx.applied_adapter_ids.append("android15_settings_display_label")
                break

    ctx.patched_in_memory = bool(restore_ops)
    return restore_ops


def _restore_patches(restore_ops: list[tuple[str, Any]]) -> None:
    for _label, (target, attr_name, orig_val) in reversed(restore_ops):
        setattr(target, attr_name, orig_val)


@contextmanager
def apply_runtime_adapters(
    app_id: str,
    os_version: str = "",
    app_version: str = "",
    page_source: str = "",
    *,
    locale: str = "",
    environment_kind: str = "unknown",
    allow_fre_dismiss: bool = False,
    driver: Any = None,
) -> Iterator[AdapterContext]:
    """Apply non-invasive in-memory runtime adapters for the duration of a block.

    Returns an ``AdapterContext`` listing ``applied_adapter_ids``, ``diagnostics``,
    and ``warnings`` so callers can record them honestly in ``results.json`` and
    Journal entries.
    """
    norm_app = _normalize_app_id(app_id)
    ctx = AdapterContext(
        app_id=norm_app or str(app_id or ""),
        os_version=str(os_version or "").strip(),
        app_version=str(app_version or "").strip(),
        locale=str(locale or "").strip(),
        environment_kind=str(environment_kind or "unknown").strip().lower() or "unknown",
    )
    restore_ops: list[tuple[str, Any]] = []

    with _ADAPTER_LOCK:
        try:
            # Android 15 Settings in-memory adapter.
            if norm_app == "settings" and (
                _os_major(ctx.os_version) == "15"
                or ANDROID15_SETTINGS_SEARCH_BAR_ID in str(page_source or "")
            ):
                restore_ops.extend(_apply_android15_settings_patch(ctx))

            # Google Chrome FRE detection (explicit opt-in required for disposable virtual dismissal).
            elif norm_app == "google_chrome":
                fre = detect_chrome_fre(page_source)
                ctx.inspected_selectors["chrome_fre"] = {
                    "detected": fre["detected"],
                    "indicators": fre["indicators"],
                    "dismiss_xpath": fre["dismiss_xpath"],
                }
                if fre["detected"]:
                    ctx.fre_detected = True
                    if fre["diagnostic"] is not None:
                        ctx.diagnostics.append(fre["diagnostic"])
                    if allow_fre_dismiss:
                        if ctx.environment_kind != "virtual":
                            ctx.warnings.append(
                                "Refused automatic Chrome FRE dismissal on non-virtual device; complete setup manually."
                            )
                            raise PermissionError(
                                "Chrome FRE opt-in dismissal is restricted to disposable virtual environments."
                            )
                        ctx.applied_adapter_ids.append("chrome_fre_explicit_dismiss_opt_in")
                        if driver is not None and hasattr(driver, "click"):
                            driver.click(CHROME_FRE_DISMISS_XPATH)
                            ctx.fre_dismissed = True
                    else:
                        ctx.warnings.append(
                            "Chrome is displaying its first-run setup screen. Complete initial setup before executing this action."
                        )

            # Google Maps locale/label diagnostics.
            elif norm_app == "google_maps":
                loc_info = inspect_google_maps_locale(ctx.locale)
                ctx.inspected_selectors["google_maps"] = loc_info
                if loc_info["diagnostic"] is not None:
                    ctx.applied_adapter_ids.append("google_maps_locale_diagnostic")
                    ctx.diagnostics.append(loc_info["diagnostic"])
                    ctx.warnings.append(loc_info["diagnostic"]["summary"])

            yield ctx
        finally:
            if restore_ops:
                _restore_patches(restore_ops)


__all__ = [
    "ANDROID15_DISPLAY_ENTRY_COMBINED",
    "ANDROID15_DISPLAY_TOOLBAR_COMBINED",
    "ANDROID15_SETTINGS_SEARCH_BAR_COMBINED",
    "ANDROID15_SETTINGS_SEARCH_BAR_ID",
    "ANDROID16_SETTINGS_SEARCH_BAR",
    "AdapterContext",
    "CHROME_FRE_DISMISS_XPATH",
    "GOOGLE_MAPS_ENGLISH_SELECTORS",
    "SETTINGS_FLOW_SELECTORS",
    "apply_runtime_adapters",
    "detect_chrome_fre",
    "inspect_google_maps_locale",
]
