# Upstream Contribution Candidates (NFI PUMA 7.1.0 — Cycle 5 Review)

**Target upstream release:** `NetherlandsForensicInstitute/puma` `7.1.0` (`2692ddc896c624d12ea8f8c877948992375cb877`)  
**Upstream licence:** `EUPL-1.2` (`LICENSE.txt`, European Union Public Licence v. 1.2)  
**Canvas review cycle:** Cycle 5 (`0.8.0-beta.4`, Pod C5-14)  
**Submission status:** Local review only — zero pull requests, issues, pushes, or external posts have been submitted.

PUMA Canvas leaves third-party `puma/` sources unmodified on disk and applies runtime compatibility adjustments strictly in memory (`puma_canvas/compatibility/adapters.py`). This document separates genuine upstream NFI PUMA `7.1.0` candidates from Android OS behaviour, Chromium features, local Canvas/Farm defects, and optional architectural discussions.

> **Upstream policy note:** Both `CONTRIBUTING.md` (line 95) and `AGENTS.md` (line 91) state that each app class supports exactly one app version and ask contributors **not** to add backwards compatibility for older versions on `main`. Any candidate below that spans Android 15 and Android 16 (or older app versions) therefore carries an explicit maintainer-decision caveat.
>
> **Regulatory note:** Nothing in this document claims or implies automatic compliance with the UK Forensic Science Regulator (FSR) Statutory Code of Practice Version 2 or accreditation to ISO/IEC 17025:2017.

---

## 1. Genuine Upstream NFI PUMA 7.1.0 Candidates

| ID | Candidate | Upstream file(s) & line(s) | Status | Artefact |
| :--- | :--- | :--- | :--- | :--- |
| U1 | Android 15 `AndroidSettings` main search bar resource ID | `puma/apps/android/settings/xpaths.py:6` | **Included (policy caveat)** | [`nfi_puma_android15_settings_search_bar.patch`](nfi_puma_android15_settings_search_bar.patch) |
| U2 | Snapchat `CHAT_CAMERA_RECIPIENT` `"Send To"` case sensitivity | `puma/apps/android/snapchat/xpaths.py:15` | **Included (device test needed)** | [`nfi_puma_snapchat_send_to_case.patch`](nfi_puma_snapchat_send_to_case.patch) |
| U3 | Snapchat `CHAT_CAMERA_CLOSE_BUTTON` `content-desc` variation | `puma/apps/android/snapchat/xpaths.py:14` | **Issue-Only / Deferred** | Issue template below (no patch) |
| U4 | Snapchat profile screen unrecognised state recovery | `puma/apps/android/snapchat/snapchat.py:159–177`; `puma/state_graph/state_graph.py:495–510` | **Issue-Only / Deferred** | Issue template below (no patch) |
| U5 | Google Chrome FRE prerequisite & `ack_button` semantic warning | `puma/apps/android/google_chrome/google_chrome.py:59–63`; `xpaths.py:31–37`; `README.md:9–10` | **Issue-Only** | Issue template below (no auto-click patch) |
| U6 | Google Maps English-label prerequisite & `11.129` onboarding note | `puma/apps/android/google_maps/xpaths.py:6,17–25`; `google_maps.py:16–17`; `README.md:10–16` | **Issue-Only** | Issue template below (no patch) |

---

### U1. Android 15 `AndroidSettings` main search bar resource ID

- **Status:** Included — verified LF unified diff (`git apply --check` passes on `2692ddc896c624d12ea8f8c877948992375cb877`). Maintainer decision required because `AndroidSettings` declares `@supported_version("16")`.
- **Exact upstream location:** `puma/apps/android/settings/xpaths.py:6` (`MAIN_SEARCH_BAR`). Related lines: `puma/apps/android/settings/settings.py:22` (`@supported_version("16")`), `:32` (`main_state`), `:35` (`display_state = _screen('Display & touch', ...)`), `:43` (`scroll_to(list_entry('Display & touch'), ...)`), and `puma/apps/android/settings/README.md:11`.
- **Patch:** [`nfi_puma_android15_settings_search_bar.patch`](nfi_puma_android15_settings_search_bar.patch) (converted from CRLF to LF in Cycle 5 so strict `git apply --check` succeeds).
- **Observed failure vs expected behaviour:** On Android 15 Google Pixel / AOSP images, the main Settings search bar uses resource ID `com.android.settings:id/search_action_bar_title`. Because `MAIN_SEARCH_BAR` matches only `com.android.settings:id/search_bar_title`, `AndroidSettings.main_state` fails to recognise the Settings home screen on Android 15. Expected behaviour (if cross-version Android 15/16 compatibility is accepted) is that `main_state` validates cleanly on both resource IDs.
- **Reproduction steps:**
  1. Launch `com.android.settings` on an Android 15 AOSP/Pixel emulator or handset (English locale).
  2. Instantiate `AndroidSettings(udid)` and attempt any action (for example `get_brightness()`).
  3. Observe `SimpleState` validation failing on `MAIN_SEARCH_BAR` because the UI hierarchy exposes `com.android.settings:id/search_action_bar_title`.
- **Proposed minimal fix:** Replace the single-ID string in `MAIN_SEARCH_BAR` with an OR XPath matching either `search_bar_title` or `search_action_bar_title`. No API or `StateGraph` signature changes are required.
- **Policy caveat:** Under `CONTRIBUTING.md:95`, maintainers may prefer to keep `main` strictly Android 16 and close this as out-of-policy, leaving Android 15 compatibility in downstream adapters (as Canvas already does in `puma_canvas/compatibility/adapters.py:26–31`).
- **Related follow-up note (not patched):** Some Android 15 builds label the display screen `Display` rather than `Display & touch`, and Canvas also widens `BRIGHTNESS_SLIDER` in memory (`adapters.py:32–44`). Do not submit those changes upstream until confirmed on physical Pixel Android 15 and Android 16 devices.
- **Test idea:** Add a unit test checking `MAIN_SEARCH_BAR` against two sanitised XML snippets (one containing `search_bar_title`, one containing `search_action_bar_title`, and one negative case without either), plus run `test_scripts/` on a Pixel Android 16 handset.
- **Licence note:** Proposed patch covers a single XPath constant derived from `EUPL-1.2` source; any accepted PR would be licensed under `EUPL-1.2`.

---

### U2. Snapchat `CHAT_CAMERA_RECIPIENT` `"Send To"` case sensitivity

- **Status:** Included — verified LF unified diff (`git apply --check` passes on `2692ddc896c624d12ea8f8c877948992375cb877`). **Live Snapchat `14.33.1.0` device verification is still required before opening a PR** (per `AGENTS.md:108`).
- **Exact upstream location:** `puma/apps/android/snapchat/xpaths.py:15` (used by `SnapchatChatCameraState.validate_context` at `puma/apps/android/snapchat/snapchat.py:118`).
- **Patch:** [`nfi_puma_snapchat_send_to_case.patch`](nfi_puma_snapchat_send_to_case.patch).
- **Observed failure vs expected behaviour:** Line 15 matches the label strictly as `@text="Send To"` (title case), whereas line 16 on the same constant already uses `lower-case(@text)=lower-case("{conversation}")`, lines 26, 34, 57, and 59 use `lower-case(...)`, and line 54 writes `# Send to`. If a Snapchat build or A/B rollout renders `"Send to"` instead of `"Send To"`, `SnapchatChatCameraState.validate_context()` returns `False` even when the chat camera targets the expected recipient. Expected behaviour is case-insensitive matching consistent with the rest of `snapchat/xpaths.py`.
- **Reproduction steps:**
  1. Open a friend's chat in Snapchat (`com.snapchat.android`) on a build or rollout whose chat-camera header renders `Send to` rather than `Send To`.
  2. Call `SnapchatChatCameraState.validate_context(driver, conversation="<friend>")` (for example via `send_snap_in_chat`).
  3. Observe `False` returned despite the matching friend name sibling.
- **Proposed minimal fix:** Change `@text="Send To"` to `lower-case(@text)="send to"` on line 15. `lower-case()` is already used elsewhere in `puma/apps/android/snapchat/xpaths.py` and `puma/apps/android/google_chrome/xpaths.py:17–18,23`.
- **Test idea:** Unit-test `CHAT_CAMERA_RECIPIENT.format(conversation="Alice")` against sanitised XML containing `<TextView text="Send To"/>` and `<TextView text="Send to"/>`, then verify `send_snap_in_chat` on a real device running Snapchat `14.33.1.0`.
- **Licence note:** Single-line XPath edit to `EUPL-1.2` source; any accepted PR would be licensed under `EUPL-1.2`.

---

### U3. Snapchat `CHAT_CAMERA_CLOSE_BUTTON` close-button `content-desc` variation

- **Status:** **Issue-Only / Deferred** — no patch produced.
- **Exact upstream location:** `puma/apps/android/snapchat/xpaths.py:14`:
  ```python
  CHAT_CAMERA_CLOSE_BUTTON = '//android.widget.ImageView[@content-desc="Close camera"]'
  ```
- **Observed vs expected:** Line 14 matches a single exact accessibility string, `"Close camera"`. Older and newer Snapchat builds or per-account rollouts may alter this `content-desc`. However, **no retained Cycle 3–5 Snapchat UI hierarchy XML documenting an alternate `content-desc` value exists in the audited Canvas worktree or research directories**. We deliberately do not fabricate a speculative XPath patch without verified XML evidence.
- **Upstream fit:** Because `snapchat/xpaths.py:36–46` already accommodates Snapchat's per-account editor rollout with OR XPaths (`|`), maintainers may accept an alternate locator **only** if a verified `14.33.1.0` rollout exposes a second `content-desc`. Older-version differences alone are out of scope under `CONTRIBUTING.md:95`.
- **Licence note:** Issue report only (`EUPL-1.2` applies if a subsequent patch is contributed).

---

### U4. Snapchat profile screen unrecognised state recovery

- **Status:** **Issue-Only / Deferred** — enhancement discussion, not a small bugfix patch.
- **Exact upstream location:**
  - `puma/apps/android/snapchat/snapchat.py:159–177` defines seven states (`camera_state`, `conversations_state`, `chat_state`, `chat_camera_state`, `chat_snap_preview_state`, `snap_preview_state`, and `send_to_state` with `recognize_only=True`). There is no `profile_state`.
  - `puma/state_graph/state_graph.py:495–510` (`_search_state`): when zero states match, `StateGraph` restarts the app once (`self.driver.restart_app()`, `sleep(3)`, line 504) if `self.try_restart` is `True`; otherwise line 502 raises `ValueError("Unknown state, cannot recover")`.
- **Observed vs expected:** If Snapchat opens on or navigates onto the user's profile screen (or another unmodelled tab such as Stories/Map/Spotlight), `StateGraph` cannot recognise the screen. It either triggers a full app restart (which interrupts flow and may alter app state) or raises a generic `ValueError("Unknown state, cannot recover")` with no active screen diagnostic.
- **Why this is NOT a small patch:**
  1. Adding a `profile_state` changes Snapchat's `StateGraph` topology and requires a verified `14.33.1.0` profile-screen UI hierarchy (not retained in the audited directories).
  2. Maintainers may prefer to keep `Snapchat` minimal (modelling only screens visited by its four actions) or to improve `StateGraph._search_state()` error reporting generally rather than adding `recognize_only=True` states for every unmodelled tab.
- **Suggested upstream scope:** Either add a lightweight `profile_state` with `recognize_only=True` (if confirmed on `14.33.1.0` and paired with a safe transition back to `camera_state`) or enrich `ValueError` in `state_graph.py:502` to note the current Android package/activity where available.
- **Licence note:** Enhancement/issue report only (`EUPL-1.2` applies to any future code contribution).

---

### U5. Google Chrome first-run experience (FRE) and `ack_button` semantic warning

- **Status:** **Issue-Only** — documentation, read-only detection, and safety review. **No auto-click patch.**
- **Exact upstream location:**
  - `puma/apps/android/google_chrome/google_chrome.py:59–63`
  - `puma/apps/android/google_chrome/xpaths.py:31–37`
  - `puma/apps/android/google_chrome/README.md:9–10`
- **Observed behaviour in pinned `puma/` 7.1.0:**
  1. `google_chrome/README.md:9–10` lists only `The application is installed on your device`. Fresh Chrome installs or reset profiles present the FRE (`Welcome to Chrome` / `Add account to device` / `Use without an account`) before `new_tab_state` (`SEARCH_BOX` / `SEARCH_BOX_ENGINE_ICON`) appears.
  2. `google_chrome.py:59–62` registers:
     ```python
     PopUpHandler([NEW_ADS_PRIVACY_TEXT_XPATH], [ACK_BUTTON_XPATH]),
     PopUpHandler([OTHER_ADS_PRIVACY_TEXT_XPATH], [MORE_BUTTON_XPATH, ACK_BUTTON_XPATH]),
     PopUpHandler([TURN_ON_AD_PRIVACY_TEXT_XPATH], [ACK_BUTTON_XPATH]),
     PopUpHandler([CHROME_NOTIFICATIONS_TEXT_XPATH], [NEGATIVE_BUTTON_XPATH]),
     ```
     where `ACK_BUTTON_XPATH` (`xpaths.py:35`) matches `com.android.chrome:id/ack_button` solely by resource ID, without checking the button's visible text or preferring `com.android.chrome:id/no_button` (`"No thanks"`).
- **Why generic blind-clicking `"Turn it on"` / `ack_button` MUST NOT be proposed upstream:**
  - On Chrome `124.0.6367.219` EEA ad-privacy dialogs, `com.android.chrome:id/ack_button` is labelled `"Turn it on"` alongside `com.android.chrome:id/no_button` (`"No thanks"`).
  - Blindly clicking `ack_button` silently opts the device/profile into privacy or tracking features, mutates preference state without examiner consent, and contaminates forensic reference data with unintended opt-in artefacts.
  - Likewise, silently dismissing the initial FRE screen (`Use without an account`) alters first-run profile state unexpectedly during default runs.
- **Suggested upstream scope:**
  1. Document completing Chrome's initial FRE and ad-privacy prompts as prerequisites in `google_chrome/README.md`.
  2. Audit `google_chrome.py:59–61` on pinned Chrome `157.0.8103.80` to confirm what `ack_button` actually says on EEA and non-EEA builds; never click `"Turn it on"` or equivalent consent opt-ins without explicit caller opt-in, and prefer declining (`no_button` / `negative_button`) where a decline control exists.
  3. Optionally expose a **read-only** FRE-detection check that raises a clear prerequisite error rather than timing out waiting for `new_tab_state`.
- **Note on Chrome `124.0.6367.219` Tab Overview XPaths:** On Chrome `124`, `TAB_LIST`, `SEARCH_TABS`, and `NEW_TAB_XPATH_TAB_OVERVIEW` may differ from pinned Chrome `157.0.8103.80`. That older-version drift is **out of upstream `main` scope** under `CONTRIBUTING.md:95` and is documented locally in `puma_canvas/compatibility/adapters.py:74–95`.
- **Licence note:** Documentation/issue report only (`EUPL-1.2` applies to any future code contribution).

---

### U6. Google Maps English-label prerequisite and `11.129` onboarding note

- **Status:** **Issue-Only** — documentation fix and resource-ID investigation on `26.47.00`.
- **Exact upstream location:**
  - `puma/apps/android/google_maps/README.md:10–16` (omits English-locale prerequisite, unlike `puma/apps/android/settings/README.md:13` and `AGENTS.md:61`).
  - `puma/apps/android/google_maps/xpaths.py:6,17–18,20–22,25` (`Search here`, `Directions to`, `Directions`, `Start location`, `Driving mode`, `Start`, `Close navigation`).
  - `puma/apps/android/google_maps/google_maps.py:16–17` (`TransportType.CAR = 'Driving mode'`, `TransportType.BIKE = 'Bicycling mode'`).
- **Observed vs expected:** Non-English devices fail to match `home_state`, `place_state`, `directions_state`, and `navigation_state` despite `google_maps/README.md` not stating an English-locale prerequisite. Expected behaviour is an explicit prerequisite line in `google_maps/README.md`, and where Google Maps `26.47.00` exposes stable `resource-id` values, preferring those over English strings (consistent with `AGENTS.md:97`).
- **Version-drift caveat (`11.129.0103` onboarding):** Google Maps `11.129.0103` displays a `'Make it your map'` onboarding prompt (`Button[@text="SKIP"]`) before `HOME_SEARCH_BOX` and `HOME_EXPLORE_TAB` (`adapters.py:112–124`). Because `11.129.0103` is older than pinned `26.47.00`, do **not** propose an onboarding handler upstream unless reproduced on `26.47.00`.
- **Licence note:** Documentation/issue report only (`EUPL-1.2` applies to any future code contribution).

---

## 2. Not Upstream PUMA Issues (Canvas, Farm, Android OS, Chromium, and RFC)

These Cycle 3–5 findings must **not** be filed as NFI PUMA bugfixes.

| Finding | Owner / Layer | Rationale | Local Canvas Cycle 5 status |
| :--- | :--- | :--- | :--- |
| Android 15 `raw_contacts` insert returns empty stdout (`rc=0`, omits `raw_contacts/<id>`) | **Android OS** (`content` CLI / `ContactsContract`) | OS CLI behaviour, unrelated to PUMA `7.1.0` (PUMA has no Android Contacts app module). | Fixed locally in `puma_canvas/synthetic_provisioner.py:1195–1240` via pre/post `_id` query diffing; fails explicitly rather than guessing `_id=1`. |
| Android 15 MediaStore `scan_file` & `owner_package_name=com.android.shell` | **Android OS** (`MediaProvider` / FUSE) | API 29+ requires `content call --uri content://media --method scan_file`; ADB-pushed files receive `owner_package_name=com.android.shell`. | Fixed locally in `puma_canvas/synthetic_provisioner.py:320–383` (`scan_file` primary with legacy broadcast fallback and `owner_package_name` capture). |
| Chrome 124 User-Agent reduction (`Android 10; K`) | **Chromium** (intended privacy feature) | Deliberate UA reduction across Chrome builds; not a bug in Chrome or PUMA. Read `ro.build.version.release` / `ro.build.version.sdk` via ADB instead. | Documented in `puma_canvas/compatibility/matrix.py:354–364` and `adapters.py:93–94`. |
| `emulator-*` stamped as `physical` (`live_c3\e2e_receipt.json:162,1984–1985`) | **Canvas / Farm** | Split between `devices` and `farm_devices` tables allowed emulator serials to be stamped `physical`. | Fixed locally in `farm_domain.py` (`classify_device_origin`) and `puma_canvas/farm_service.py` (authoritative `virtual` / `synthetic` / `physical` classification). |
| Frozen `clock_offset_ms` across snapshot restores (`-3073531` ms stale offset in Cycle 4) | **Canvas / Farm / Journal** | Snapshot restores rewound guest UTC without creating a new epoch or refreshing stored `clock_offset_ms`. | Handled locally in `journal_store.py` (`environment_lifecycle_events` table requiring a new `environment_epoch_id` on `snapshot_restored` and storing updated `clock_offset_ms`) and `puma_canvas/farm_service.py`. |
| Streaming ZIP `manifest.json` `"entries": []` causing false `"has_synthetic_entries": false` | **Canvas** (`export.py`) | Streaming serialiser passed an empty `entries` list into `_journal_manifest_dict_from_ctx()`. | Fixed locally in `export.py:5561–5567` by computing `counts = _compute_journal_manifest_counts(ctx["entries"], ctx["amendment_rows"])` and passing `counts_override=counts`. |
| `ui/modules/synthetic-drawer.js:998` reads `initialContext.source` while `ui/canvas.js:2184,2540` passes `{ sourceContext }` | **Canvas UI** | Pure Canvas frontend key mismatch; unrelated to PUMA. | **Not yet patched in this worktree snapshot** (tracked as a local Canvas UI fix). |
| `tests/run_virtual_regression_lab.py:195–196` stubs `verify_journal` to `{"ok": True, "verified": True}` | **Canvas test harness** | Local harness defect; unrelated to PUMA. | **Not yet patched in this worktree snapshot** (tracked as a local Canvas harness fix). |
| Persistent Appium session reuse (`newSession` 42.5–73.1% of local latency, Exp D: `3,319–5,327 ms`) | **Optional architectural RFC** (not a bugfix patch) | `puma/state_graph/puma_driver.py:67–89` caches a process-global `__drivers` dict keyed by `f"{appium_server}${udid}"` with no explicit lease/epoch isolation, stale-session recovery, or phase timing. Re-designing session lifecycle is an architectural trade-off, not a minimal bugfix. Note that `setTimeouts` was 62.5–65.0% of HTTP calls yet only 0.6–1.3% (`54.5–62.1 ms`) of local wall time. | Implemented locally in Cycle 5 in `puma_canvas/persistent_appium.py` (lease- and epoch-aware session reuse). |

---

## 3. Ready-to-Review Issue Drafts (NOT Submitted)

Use these templates only after manual review and — for code PRs — after completing upstream's device verification rules (`CONTRIBUTING.md:40–56`, `AGENTS.md:66–78`).

### Draft Issue — U3 (`CHAT_CAMERA_CLOSE_BUTTON` `content-desc` evidence request)
- **Labels:** `Android`, `Snapchat`, `question` / `bug`
- **Title:** `Snapchat: verify CHAT_CAMERA_CLOSE_BUTTON content-desc across 14.33.1.0 rollouts`
- **Body:**
  > In `puma/apps/android/snapchat/xpaths.py:14`, `CHAT_CAMERA_CLOSE_BUTTON` matches `@content-desc="Close camera"` verbatim. We noted potential variation in the close-button accessibility label across Snapchat rollouts, though we do not have a retained `14.33.1.0` XML snippet demonstrating an alternate label. Before proposing any locator update (or OR XPath in the style of lines 38–46), could maintainers or contributors share a redacted UI dump snippet from the chat-camera screen on the currently supported version (`14.33.1.0`)?

### Draft Issue — U4 (Snapchat profile screen unrecognised state)
- **Labels:** `Android`, `Snapchat`, `enhancement`
- **Title:** `Snapchat: handle or diagnose unrecognised profile screen during StateGraph recovery`
- **Body:**
  > `Snapchat` (`puma/apps/android/snapchat/snapchat.py:159–177`) models seven states and has no `profile_state`. When the app lands on the profile screen (or another unmodelled tab), `StateGraph._search_state()` (`puma/state_graph/state_graph.py:495–510`) restarts the app once (`try_restart`) and otherwise raises `ValueError("Unknown state, cannot recover")`.
  >
  > Would maintainers prefer: (a) a `recognize_only=True` `profile_state` if verified on `14.33.1.0`, (b) richer diagnostic context in the `ValueError` message (active package/activity), or (c) leaving profile screens out of scope?

### Draft Issue — U5 (Google Chrome FRE docs & `ack_button` semantic review)
- **Labels:** `Android`, `Google Chrome`, `documentation`, `bug`
- **Title:** `Google Chrome: document FRE prerequisite and avoid blind consent clicks on ack_button`
- **Body:**
  > Two observations against `puma` `7.1.0` (`2692ddc896c624d12ea8f8c877948992375cb877`):
  >
  > 1. `puma/apps/android/google_chrome/README.md:9–10` does not mention completing Chrome's First-Run Experience (`Welcome to Chrome` / `Use without an account`) before running actions. Adding this prerequisite (or an optional read-only FRE check with a clear error) would prevent confusing timeouts waiting for `new_tab_state`.
  > 2. `puma/apps/android/google_chrome/google_chrome.py:59–61` dismisses ad-privacy prompts using `ACK_BUTTON_XPATH` (`com.android.chrome:id/ack_button`). On Chrome `124.0.6367.219` EEA builds, `ack_button` carries the opt-in label `"Turn it on"` alongside `no_button` (`"No thanks"`). Clicking `ack_button` by resource ID alone risks silently enabling privacy/ad features and altering forensic test state. We explicitly do **not** propose auto-clicking `"Turn it on"` or auto-dismissing FRE; instead, could `google_chrome.py` be checked on `157.0.8103.80` to verify button semantics and prefer explicit decline controls (`no_button` / `negative_button`) where present?

### Draft Issue — U6 (Google Maps English-locale prerequisite)
- **Labels:** `Android`, `Google Maps`, `documentation`
- **Title:** `Google Maps: state English device-locale prerequisite in README.md`
- **Body:**
  > `puma/apps/android/google_maps/xpaths.py:6,17–25` and `TransportType` (`google_maps.py:16–17`) match English accessibility labels and text (`Search here`, `Directions to`, `Directions`, `Start location`, `Driving mode`, `Bicycling mode`, `Start`, `Close navigation`). Unlike `puma/apps/android/settings/README.md:13`, `puma/apps/android/google_maps/README.md:10–16` does not list an English device language as a prerequisite.
  >
  > Proposal: add `- Device language set to English` to `google_maps/README.md`, and optionally assess whether any of those controls expose stable `resource-id` values on Maps `26.47.00`.

### Draft Discussion / RFC — Persistent Appium session reuse
- **Title:** `RFC: Optional lease- and epoch-aware Appium session reuse in PumaDriver`
- **Summary:** Share empirical timing observations (`newSession` accounted for 42.5–73.1% / `3,319–5,327 ms` of local execution latency in Android 15 lab runs; `setTimeouts` was 62.5–65.0% of HTTP calls yet only 0.6–1.3% / `54.5–62.1 ms` of wall time) and invite discussion on whether `puma_driver.py:67–89` should remain a simple `__drivers` dict or adopt explicit opt-in session scoping (server URL, UDID, reservation owner, and environment epoch) with bounded stale-session recovery. Clearly outside small-bugfix PR scope.

---

## 4. Upstream Contribution Hygiene & Licence

- **Licence:** `NetherlandsForensicInstitute/puma` is licensed under **`EUPL-1.2`**. Keep every patch minimal and clearly attributable; do not copy unrelated Canvas code into upstream patches.
- **Process (`CONTRIBUTING.md`, `AGENTS.md`):**
  1. Open or link a GitHub issue first; name branches `<issue-number>-<slug>` and prefix PR titles with `<issue-number>: `.
  2. Add an entry at the top of `RELEASE_NOTES` matching the branch issue number (upstream unit tests enforce this).
  3. Keep syntax compatible with Python `3.11–3.15`, follow PEP 8 / PEP 484 typing hints, and write reStructuredText docstrings for public symbols.
  4. Run `python -m unittest discover test` and verify on physical/target hardware matching `@supported_version` before submitting any app PR.
  5. Strip UDIDs, phone numbers, account names, tokens, and private device dumps from all patches, screenshots, and issues.
- **Local isolation:** No file inside pinned third-party `puma/` is modified by PUMA Canvas.
