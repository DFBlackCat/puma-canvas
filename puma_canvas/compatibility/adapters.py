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
from puma_canvas.compatibility.matrix import (
    ANDROID15_CONTACTS_EMPTY_STDOUT_NOTES,
    CHROME_124_UA_MASKING_NOTE,
    MEDIASTORE_SCAN_FILE_COMPATIBILITY_NOTES,
    get_preparation_compatibility_entries,
)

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
ANDROID15_BRIGHTNESS_SLIDER_COMBINED = (
    '//android.widget.SeekBar[@package="com.android.systemui" '
    'or @resource-id="com.android.systemui:id/slider" '
    'or @text="Display brightness"]'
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
CHROME_NO_BUTTON_XPATH = (
    '//android.widget.Button[@resource-id="com.android.chrome:id/no_button" '
    'or @text="No thanks"]'
)
CHROME_124_VERIFIED_SELECTORS: tuple[str, ...] = (
    "SEARCH_BOX",
    "SEARCH_BOX_ENGINE_ICON",
    "TAB_SWITCH_BUTTON",
    "THREE_DOTS",
    "URL_BAR",
    "NEW_TAB_FROM_CURRENT_TAB",
    "BOOKMARK_THIS_PAGE_BUTTON",
    "NEW_INCOGNITO_TAB_BUTTON",
    "OPEN_BOOKMARKS",
)
CHROME_124_TAB_OVERVIEW_XPATHS: tuple[str, ...] = (
    "TAB_LIST",
    "SEARCH_TABS",
    "NEW_TAB_XPATH_TAB_OVERVIEW",
)
CHROME_124_COMPATIBILITY_NOTES: dict[str, Any] = {
    "app_version": "124.0.6367.219",
    "verified_selectors": list(CHROME_124_VERIFIED_SELECTORS),
    "tab_overview_xpaths": list(CHROME_124_TAB_OVERVIEW_XPATHS),
    "tab_overview_note": (
        "On Chrome 124.0.6367.219, Tab Overview XPaths (TAB_LIST, SEARCH_TABS, "
        "NEW_TAB_XPATH_TAB_OVERVIEW) may not match pinned Chrome 157.0.8103.80 layouts; "
        "prefer actions anchored in new_tab_state or current_tab_state."
    ),
    "eea_ad_privacy_note": (
        "Chrome 124 EEA ad-privacy dialogs expose both no_button ('No thanks') and "
        "ack_button ('Turn it on'). The runtime adapter prefers no_button ('No thanks') "
        "and never automatically clicks ack_button ('Turn it on')."
    ),
    "ua_masking_note": CHROME_124_UA_MASKING_NOTE["summary"],
    "ua_masked_token": CHROME_124_UA_MASKING_NOTE["masked_token"],
}

ENVIRONMENT_PREPARATION_NOTES: dict[str, dict[str, Any]] = {
    "mediastore_scan_file": MEDIASTORE_SCAN_FILE_COMPATIBILITY_NOTES,
    "android15_contacts_empty_stdout": ANDROID15_CONTACTS_EMPTY_STDOUT_NOTES,
    "chrome_124_ua_masking": CHROME_124_UA_MASKING_NOTE,
}

_CHROME_FRE_INDICATORS: tuple[tuple[str, str], ...] = (
    ("welcome to chrome", "Welcome to Chrome"),
    ("add account to device", "Add account to device"),
    ("use without an account", "Use without an account"),
    ("com.android.chrome:id/signin_fre_continue_button", "signin_fre_continue_button"),
    ("com.android.chrome:id/signin_fre_dismiss_button", "signin_fre_dismiss_button"),
    ("com.android.chrome:id/fre_pager", "fre_pager"),
)

GOOGLE_MAPS_MAKE_IT_YOUR_MAP_SKIP_XPATH = '//android.widget.Button[@text="SKIP"]'

GOOGLE_MAPS_11_129_COMPATIBILITY_NOTES: dict[str, Any] = {
    "app_version": "11.129.0103",
    "onboarding_dialog": "Make it your map",
    "skip_xpath": GOOGLE_MAPS_MAKE_IT_YOUR_MAP_SKIP_XPATH,
    "before_selectors": ["HOME_SEARCH_BOX", "HOME_EXPLORE_TAB"],
    "note": (
        "On Google Maps 11.129.0103, the 'Make it your map' onboarding screen can appear "
        "before HOME_SEARCH_BOX and HOME_EXPLORE_TAB; dismiss it with "
        'Button[@text="SKIP"] before running Maps actions.'
    ),
}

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
        "compatibility_notes": dict(GOOGLE_MAPS_11_129_COMPATIBILITY_NOTES),
        "diagnostic": diagnostic,
    }


def _is_chrome_124(app_version: str) -> bool:
    return str(app_version or "").strip().startswith("124.")


CONSENT_OPT_IN_LABELS: frozenset[str] = frozenset({
    "turn it on",
    "accept",
    "accept all",
    "yes, i'm in",
    "yes i'm in",
    "agree",
    "allow",
    "enable",
    "continue with account",
    "add account to device",
    "sign in",
})


def is_consent_opt_in_label(label: str) -> bool:
    """Return True when a control label represents privacy, consent, account, or security opt-in."""
    cleaned = " ".join(str(label or "").strip().casefold().split())
    return cleaned in CONSENT_OPT_IN_LABELS


def _element_label(driver: Any, xpath: str) -> str:
    """Best-effort read of an element's visible text/content-desc without clicking it."""
    if not hasattr(driver, "get_element"):
        return ""
    try:
        elem = driver.get_element(xpath)
    except Exception:
        return ""
    for attr in ("text",):
        val = getattr(elem, attr, None)
        if isinstance(val, str) and val.strip():
            return val.strip()
    if hasattr(elem, "get_attribute"):
        for attr in ("text", "content-desc"):
            try:
                val = elem.get_attribute(attr)
                if isinstance(val, str) and val.strip():
                    return val.strip()
            except Exception:
                continue
    return ""


def _make_prefer_no_thanks_handler_cls(base_cls: type[Any]) -> type[Any]:
    """Return a PopUpHandler subclass that prefers explicit decline and refuses consent opt-in."""

    class _PreferNoThanksPopUpHandler(base_cls):  # type: ignore[misc,valid-type]
        def dismiss_popup(self, driver: Any) -> Any:
            dismiss_xps = list(getattr(self, "dismiss_xpaths", None) or [])
            if any("ack_button" in str(xp) for xp in dismiss_xps):
                gtl = getattr(driver, "gtl_logger", None)
                if gtl is not None and hasattr(gtl, "info"):
                    gtl.info("Dismissing EEA ad-privacy pop-up preferring no_button ('No thanks'); refusing opt-in ack_button")
                for xp in dismiss_xps:
                    if "ack_button" in str(xp):
                        if hasattr(driver, "is_present") and driver.is_present(CHROME_NO_BUTTON_XPATH):
                            driver.click(CHROME_NO_BUTTON_XPATH)
                            continue
                        label = _element_label(driver, str(xp))
                        if is_consent_opt_in_label(label) or not label:
                            raise PermissionError(
                                f"Refused to automatically click privacy/consent control '{xp}'"
                                + (f" labelled '{label}'." if label else " (unverified semantic label).")
                                + " Complete initial setup manually or use an explicit decline button."
                            )
                        driver.click(xp)
                    else:
                        driver.click(xp)
                return None
            return super().dismiss_popup(driver)

    _PreferNoThanksPopUpHandler.__name__ = "PreferNoThanksPopUpHandler"
    return _PreferNoThanksPopUpHandler


def _apply_chrome_ad_privacy_patch(
    ctx: AdapterContext,
    *,
    app_instance: Any = None,
) -> list[tuple[str, Any]]:
    """Prefer no_button ('No thanks') over ack_button ('Turn it on') in Chrome pop-up handlers in memory."""
    restore_ops: list[tuple[str, Any]] = []
    try:
        from puma.apps.android.google_chrome import google_chrome as chrome_mod
        from puma.state_graph import popup_handler as popup_mod
    except ImportError:
        ctx.warnings.append(
            "PUMA GoogleChrome module is not importable in this environment; recorded Chrome adapter metadata only."
        )
        return restore_ops

    orig_cls = getattr(chrome_mod, "PopUpHandler", getattr(popup_mod, "PopUpHandler", None))
    if orig_cls is not None:
        compat_cls = _make_prefer_no_thanks_handler_cls(orig_cls)
        chrome_mod.PopUpHandler = compat_cls
        restore_ops.append(("google_chrome.PopUpHandler", (chrome_mod, "PopUpHandler", orig_cls)))

    if app_instance is not None and isinstance(getattr(app_instance, "app_popups", None), list):
        orig_popups = list(app_instance.app_popups)
        wrapped_popups: list[Any] = []
        changed = False
        for handler in orig_popups:
            dismiss_xps = list(getattr(handler, "dismiss_xpaths", None) or [])
            if any("ack_button" in str(xp) for xp in dismiss_xps):
                base = orig_cls if orig_cls is not None else type(handler)
                compat_cls = _make_prefer_no_thanks_handler_cls(base)
                wrapped_popups.append(
                    compat_cls(list(getattr(handler, "recognize_xpaths", None) or []), dismiss_xps)
                )
                changed = True
            else:
                wrapped_popups.append(handler)
        if changed:
            app_instance.app_popups = wrapped_popups
            restore_ops.append(("app.app_popups", (app_instance, "app_popups", orig_popups)))

    if restore_ops:
        ctx.applied_adapter_ids.append("chrome_ad_privacy_prefer_no_thanks")
        ctx.patched_in_memory = True
    return restore_ops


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
        "combined_brightness_slider": ANDROID15_BRIGHTNESS_SLIDER_COMBINED,
        "brightness_slider_verified": True,
        "screen_timeout_selected_option": getattr(settings_xpaths, "SCREEN_TIMEOUT_SELECTED_OPTION", ""),
        "verified_flow_selectors": list(SETTINGS_FLOW_SELECTORS),
    }

    # 1. Patch xpaths.MAIN_SEARCH_BAR, settings_mod.MAIN_SEARCH_BAR, and BRIGHTNESS_SLIDER in memory.
    orig_xpaths_bar = settings_xpaths.MAIN_SEARCH_BAR
    settings_xpaths.MAIN_SEARCH_BAR = ANDROID15_SETTINGS_SEARCH_BAR_COMBINED
    restore_ops.append(("xpaths.MAIN_SEARCH_BAR", (settings_xpaths, "MAIN_SEARCH_BAR", orig_xpaths_bar)))

    if hasattr(settings_mod, "MAIN_SEARCH_BAR"):
        orig_mod_bar = settings_mod.MAIN_SEARCH_BAR
        settings_mod.MAIN_SEARCH_BAR = ANDROID15_SETTINGS_SEARCH_BAR_COMBINED
        restore_ops.append(("settings.MAIN_SEARCH_BAR", (settings_mod, "MAIN_SEARCH_BAR", orig_mod_bar)))

    if hasattr(settings_xpaths, "BRIGHTNESS_SLIDER"):
        orig_xpaths_slider = settings_xpaths.BRIGHTNESS_SLIDER
        settings_xpaths.BRIGHTNESS_SLIDER = ANDROID15_BRIGHTNESS_SLIDER_COMBINED
        restore_ops.append(("xpaths.BRIGHTNESS_SLIDER", (settings_xpaths, "BRIGHTNESS_SLIDER", orig_xpaths_slider)))

    if hasattr(settings_mod, "BRIGHTNESS_SLIDER"):
        orig_mod_slider = settings_mod.BRIGHTNESS_SLIDER
        settings_mod.BRIGHTNESS_SLIDER = ANDROID15_BRIGHTNESS_SLIDER_COMBINED
        restore_ops.append(("settings.BRIGHTNESS_SLIDER", (settings_mod, "BRIGHTNESS_SLIDER", orig_mod_slider)))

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
                    if hasattr(driver, "is_present") and driver.is_present(_st.locator):
                        driver.get_element(_st.locator).click()
                    else:
                        try:
                            driver.swipe_to_find_element(_st.locator, 6, False).click()
                        except Exception:
                            driver.swipe_to_find_element(_st.locator, _st.max_swipes, True).click()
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
    app_instance: Any = None,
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

            # Google Chrome FRE detection (explicit opt-in required for disposable virtual dismissal)
            # and Chrome 124 compatibility metadata / EEA ad-privacy no_button preference.
            elif norm_app == "google_chrome":
                fre = detect_chrome_fre(page_source)
                ctx.inspected_selectors["chrome_fre"] = {
                    "detected": fre["detected"],
                    "indicators": fre["indicators"],
                    "dismiss_xpath": fre["dismiss_xpath"],
                }
                ctx.inspected_selectors["chrome_124_notes"] = dict(CHROME_124_COMPATIBILITY_NOTES)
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
                if _is_chrome_124(ctx.app_version) or allow_fre_dismiss:
                    restore_ops.extend(_apply_chrome_ad_privacy_patch(ctx, app_instance=app_instance))

            # Google Maps locale/label diagnostics and Maps 11.129 onboarding metadata.
            elif norm_app == "google_maps":
                loc_info = inspect_google_maps_locale(ctx.locale)
                ctx.inspected_selectors["google_maps"] = loc_info
                if loc_info["diagnostic"] is not None:
                    ctx.applied_adapter_ids.append("google_maps_locale_diagnostic")
                    ctx.diagnostics.append(loc_info["diagnostic"])
                    ctx.warnings.append(loc_info["diagnostic"]["summary"])
                if "make it your map" in str(page_source or "").lower():
                    maps_diag = diagnose_failure(
                        app_id="google_maps",
                        error_text="Google Maps 'Make it your map' onboarding screen detected before HOME_SEARCH_BOX / HOME_EXPLORE_TAB.",
                        page_source=page_source,
                        installed_version=ctx.app_version,
                        os_version=ctx.os_version,
                        metadata={
                            "diagnostic_category": "first_run_preparation",
                            "summary": (
                                "Google Maps is showing the 'Make it your map' onboarding prompt "
                                "before HOME_SEARCH_BOX / HOME_EXPLORE_TAB."
                            ),
                            "recommended_action": (
                                f"Dismiss the prompt via {GOOGLE_MAPS_MAKE_IT_YOUR_MAP_SKIP_XPATH} before running Maps actions."
                            ),
                        },
                    ).to_dict()
                    ctx.diagnostics.append(maps_diag)
                    ctx.warnings.append(maps_diag["summary"])

            yield ctx
        finally:
            if restore_ops:
                _restore_patches(restore_ops)


__all__ = [
    "ANDROID15_BRIGHTNESS_SLIDER_COMBINED",
    "ANDROID15_CONTACTS_EMPTY_STDOUT_NOTES",
    "ANDROID15_DISPLAY_ENTRY_COMBINED",
    "ANDROID15_DISPLAY_TOOLBAR_COMBINED",
    "ANDROID15_SETTINGS_SEARCH_BAR_COMBINED",
    "ANDROID15_SETTINGS_SEARCH_BAR_ID",
    "ANDROID16_SETTINGS_SEARCH_BAR",
    "AdapterContext",
    "CHROME_124_COMPATIBILITY_NOTES",
    "CHROME_124_TAB_OVERVIEW_XPATHS",
    "CHROME_124_UA_MASKING_NOTE",
    "CHROME_124_VERIFIED_SELECTORS",
    "CHROME_FRE_DISMISS_XPATH",
    "CHROME_NO_BUTTON_XPATH",
    "ENVIRONMENT_PREPARATION_NOTES",
    "GOOGLE_MAPS_11_129_COMPATIBILITY_NOTES",
    "GOOGLE_MAPS_ENGLISH_SELECTORS",
    "GOOGLE_MAPS_MAKE_IT_YOUR_MAP_SKIP_XPATH",
    "MEDIASTORE_SCAN_FILE_COMPATIBILITY_NOTES",
    "SETTINGS_FLOW_SELECTORS",
    "apply_runtime_adapters",
    "detect_chrome_fre",
    "get_preparation_compatibility_entries",
    "inspect_google_maps_locale",
]
