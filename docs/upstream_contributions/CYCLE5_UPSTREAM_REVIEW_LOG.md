# Cycle 5 Upstream NFI PUMA Review Log

**Worktree:** `C:\Dev\Canvas-v080-b4-Cycle5-Worktree` (`feature/0.8.0-beta.4-cycle5`)  
**Pod:** C5-14 (Upstream NFI PUMA Patch Review)  
**Cycle:** Cycle 5 (`0.8.0-beta.4`)  
**Date:** 20 December 2026

## 1. Read-Only Pinned Upstream Baseline Inspected

- **Path (read-only):** `C:\Dev\Canvas-v1-Candidate-Staging\Clean-Recipient-Beta080-b3\puma`
- **Repository:** `NetherlandsForensicInstitute/puma`
- **Tag / version:** `7.1.0`
- **Exact commit SHA:** `2692ddc896c624d12ea8f8c877948992375cb877` (`Merge pull request #349 from NetherlandsForensicInstitute/348-support-newest-versions-of-google-chrome-open-camera-and-slack`)
- **Licence:** `EUPL-1.2` (`LICENSE.txt`)
- **Pinned working tree cleanliness:** Verified via `git status --short` (clean; zero edits made to `puma/`).

Files inspected read-only inside pinned `puma/`:
- `CONTRIBUTING.md`, `AGENTS.md`, `LICENSE.txt`, `RELEASE_NOTES` (lines 1–80)
- `puma/apps/android/settings/{xpaths.py,settings.py,README.md}`
- `puma/apps/android/snapchat/{xpaths.py,snapchat.py,README.md}` (plus commits `750f6e0` and `1120307` on `snapchat/xpaths.py`)
- `puma/apps/android/google_chrome/{xpaths.py,google_chrome.py,states.py,README.md}`
- `puma/apps/android/google_maps/{xpaths.py,google_maps.py,README.md}`
- `puma/state_graph/{state_graph.py,popup_handler.py,puma_driver.py}`

Canvas / research context inspected read-only:
- `puma_canvas/compatibility/{adapters.py,matrix.py,diagnostics.py}`
- `puma_canvas/synthetic_provisioner.py`, `puma_canvas/persistent_appium.py`, `export.py`, `farm_domain.py`, `puma_canvas/farm_service.py`, `journal_store.py`, `ui/modules/synthetic-drawer.js`, `ui/canvas.js`, `tests/run_virtual_regression_lab.py`
- `C:\Dev\PUMA-Synthetic-Strategy-Research-2026-12\02_AS_BUILT_TECHNICAL_DEEP_DIVE.md`
- `C:\Dev\PUMA-Synthetic-Strategy-Research-2026-12\03_APPLICATION_CAPABILITY_MATRIX.csv` (lines 1–19 inspected)

## 2. Candidate Classification Summary

| ID | Candidate | Classification | Patch / Evidence | Notes |
| :--- | :--- | :--- | :--- | :--- |
| U1 | Android 15 `AndroidSettings` main search bar (`search_action_bar_title`) | **Included** (policy caveat) | `nfi_puma_android15_settings_search_bar.patch` | Refreshed from CRLF to LF; passes strict `git apply --check`. Single-version policy in `CONTRIBUTING.md:95` noted. |
| U2 | Snapchat `CHAT_CAMERA_RECIPIENT` `"Send To"` vs `"Send to"` case sensitivity | **Included** (device test needed) | `nfi_puma_snapchat_send_to_case.patch` | Matches upstream `lower-case(...)` idiom (`snapchat/xpaths.py:16,26,34,57,59`). Live Snapchat `14.33.1.0` device test NOT run. |
| U3 | Snapchat `CHAT_CAMERA_CLOSE_BUTTON` `content-desc` variation | **Issue-Only / Deferred** | None (no retained XML) | Verified hardcoded `"Close camera"` at `snapchat/xpaths.py:14`; no alternate value fabricated without XML evidence. |
| U4 | Snapchat profile screen unrecognised state recovery | **Issue-Only / Deferred** | None (state-machine scope) | Verified no `profile_state` in `snapchat.py:159–177` and single restart / `ValueError` in `state_graph.py:495–510`. |
| U5 | Chrome 124 FRE prerequisite & `ack_button` (`"Turn it on"`) semantic warning | **Issue-Only** | None (no auto-click patch) | Verified `ACK_BUTTON_XPATH` in `google_chrome.py:59–61` and missing FRE prerequisite in `README.md:9–10`. Explicitly warns against blind-clicking `"Turn it on"`. |
| U6 | Google Maps English-label prerequisite & `11.129` onboarding note | **Issue-Only** | None (docs / locale) | Verified English labels in `google_maps/xpaths.py` and missing English prerequisite in `README.md:10–16`. `11.129` onboarding deferred pending check on `26.47.00`. |
| N1 | Android 15 `raw_contacts` empty stdout on `content insert` | **Not-Upstream** | Android OS | Fixed locally in `puma_canvas/synthetic_provisioner.py`. |
| N2 | Android 15 MediaStore `scan_file` / `owner_package_name=com.android.shell` | **Not-Upstream** | Android OS | Fixed locally in `puma_canvas/synthetic_provisioner.py`. |
| N3 | Chrome 124 UA reduction (`Android 10; K`) | **Not-Upstream** | Chromium privacy feature | Documented in `puma_canvas/compatibility/matrix.py`. |
| N4 | `emulator-*` stamped `physical` | **Not-Upstream** | Canvas / Farm bug | Fixed locally in `farm_domain.py` and `puma_canvas/farm_service.py`. |
| N5 | Frozen `clock_offset_ms` across snapshot restores | **Not-Upstream** | Canvas / Farm / Journal | Handled locally in `journal_store.py` (`environment_lifecycle_events`) and `puma_canvas/farm_service.py`. |
| N6 | Streaming ZIP `manifest.json` `"entries": []` (`has_synthetic_entries: false`) | **Not-Upstream** | Canvas export bug | Fixed locally in `export.py:5561–5567` (`counts_override`). |
| N7 | `ui/modules/synthetic-drawer.js:998` `sourceContext` vs `initialContext.source` | **Not-Upstream** | Canvas UI bug | Not yet patched in this worktree snapshot. |
| N8 | `tests/run_virtual_regression_lab.py:195–196` `verify_journal` stub | **Not-Upstream** | Canvas test harness | Not yet patched in this worktree snapshot. |
| R1 | Persistent Appium session reuse (`newSession` 42.5–73.1% latency) | **Deferred (Architectural RFC)** | `puma_driver.py:67–89` | Optional discussion only, not a bugfix patch. Local implementation exists in `puma_canvas/persistent_appium.py`. |

## 3. Verification Checks

- `nfi_puma_android15_settings_search_bar.patch` (515 B, `has_CR=False`): strict `git apply --check` passed (`exit 0`) read-only against `2692ddc896c624d12ea8f8c877948992375cb877`.
- `nfi_puma_snapchat_send_to_case.patch` (565 B, `has_CR=False`): strict `git apply --check` passed (`exit 0`) read-only against `2692ddc896c624d12ea8f8c877948992375cb877`.
- Pinned `puma/` `git status --short` returned empty (clean); `git rev-parse HEAD` confirmed `2692ddc896c624d12ea8f8c877948992375cb877`.
- Worktree `git status --short docs/upstream_contributions/` confirmed edits strictly to `UPSTREAM_CONTRIBUTION_CANDIDATES.md`, `nfi_puma_android15_settings_search_bar.patch`, `nfi_puma_snapchat_send_to_case.patch`, and `CYCLE5_UPSTREAM_REVIEW_LOG.md`.
- **Not run:** Live Android handset/emulator tests for U1 or U2 (no device actions performed in this documentation pod), and upstream `python -m unittest discover test`.

## 4. Boundary & Non-Submission Confirmations

- Pinned third-party `puma/` (`C:\Dev\Canvas-v1-Candidate-Staging\Clean-Recipient-Beta080-b3\puma`) was **not modified** in any way.
- No Python, JavaScript, or PowerShell source file inside `C:\Dev\Canvas-v080-b4-Cycle5-Worktree` was created or modified by Pod C5-14; edits were confined strictly to `docs/upstream_contributions/`.
- **Zero** external GitHub pull requests, issues, discussions, comments, pushes, or network posts were created or submitted.
- Nothing in this review claims automatic UK FSR Statutory Code of Practice v2 compliance or ISO/IEC 17025:2017 accreditation.
