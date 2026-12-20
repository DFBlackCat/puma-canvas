# Upstream Contribution Candidates (NFI PUMA)

Target upstream release: `NetherlandsForensicInstitute/puma` `7.1.0` (`2692ddc896c624d12ea8f8c877948992375cb877`).

PUMA Canvas keeps third-party `puma/` sources untouched on disk and applies runtime compatibility adjustments strictly in memory. The items below are small, self-contained candidates that could reasonably be proposed upstream to reduce version-specific fragility across Android releases.

## 1. Android 15 `AndroidSettings` main search bar resource ID

- **File:** `puma/apps/android/settings/xpaths.py`
- **Patch:** [`nfi_puma_android15_settings_search_bar.patch`](nfi_puma_android15_settings_search_bar.patch)
- **Observed difference:** `AndroidSettings` declares `@supported_version("16")` and validates `main_state` using `com.android.settings:id/search_bar_title`. On Android 15 Google Pixel / AOSP images, the main Settings search bar uses `com.android.settings:id/search_action_bar_title`.
- **Proposed change:** Match either resource ID in `MAIN_SEARCH_BAR` using a single OR XPath. This preserves existing Android 16 behaviour while letting `main_state` validate cleanly on Android 15.
- **Note for broader Android 15 testing:** On some Android 15 builds, the display screen heading is `Display` rather than `Display & touch`. A follow-up check on physical Pixel hardware running Android 15 and Android 16 would confirm whether widening the `display_state` toolbar and transition label is warranted upstream.
- **Scope:** 1 constant in `xpaths.py`; no API or StateGraph signature changes.

## 2. Google Chrome first-run experience (FRE) documentation / detection

- **File:** `puma/apps/android/google_chrome/google_chrome.py` / `README.md`
- **Observed behaviour:** Fresh Chrome installs or reset virtual profiles present `Welcome to Chrome` (`Add account to device` / `Use without an account`) before `new_tab_state` (`search_box_text` / `url_bar`) is visible. Existing popup handlers cover ad privacy and notification prompts, not the initial FRE screen.
- **Suggested upstream scope:** Document completing Chrome initial setup as a prerequisite in `google_chrome/README.md`, or optionally expose a read-only detection helper so callers can report a clear setup message rather than timing out waiting for `new_tab_state`. Automatic dismissal is deliberately avoided in default runs so profile state is not altered silently.

## 3. Google Maps English-label prerequisite clarity

- **File:** `puma/apps/android/google_maps/xpaths.py` and `README.md`
- **Observed behaviour:** Several selectors rely on English accessibility labels and text (`Search here`, `Directions to`, `Directions`, `Start location`, `Driving mode`, `Bicycling mode`, `Start`, `Close navigation`).
- **Suggested upstream scope:** State the English device-locale requirement prominently in `google_maps/README.md` and consider resource-ID alternatives where Google Maps exposes stable IDs across locales.

## Contribution hygiene

- Each candidate should be submitted as a small, focused pull request with unit tests or recorded UI hierarchy snippets (no private device data).
- No change in this directory modifies installed third-party `puma/` files in PUMA Canvas.
