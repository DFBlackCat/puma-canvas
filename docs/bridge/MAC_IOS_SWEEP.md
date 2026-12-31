# macOS and iOS compatibility sweep (`0.9.0-rc.3`)

This document records the Operation BRIDGE v2 macOS and iOS compatibility sweep performed for PUMA Canvas `0.9.0-rc.3` against pinned upstream `NetherlandsForensicInstitute/puma` (`pumapy==7.1.0`, commit `2692ddc896c624d12ea8f8c877948992375cb877`). No upstream files inside `puma/` were modified, and no physical Apple Silicon or iPhone hardware tests were run as part of this automated sweep.

## Scope and denominator reconciliation

Two authoritative artefacts define the iOS action surface:

- `docs/puma_app_capabilities.json` (`ios_applications`) declares 10 iOS applications and 102 `declared_actions` entries: 94 decorated `state_graph_action` (`@action`) methods and eight undecorated `public_method` entries.
- `docs/bridge/IOS_ACTION_MATRIX.csv` covers all 94 decorated `@action` rows discovered by `action_catalog.definitions(...)` and verified by `tests/test_ios_action_matrix.py`.

The table below reconciles every iOS application across both files.

| Application identifier | Display name | Bundle identifier | Pinned version | Declared entries | `@action` rows | `public_method` entries | CSV rows | Consequential (`true`) | Non-consequential (`false`) | Defect rows remaining |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `ios_app_store` | App Store | `com.apple.AppStore` | `27.2` | 5 | 4 | 1 | 4 | 3 | 1 | 0 |
| `ios_apple_maps` | Apple Maps | `com.apple.Maps` | `26.2` | 6 | 3 | 3 | 3 | 0 | 3 | 0 |
| `ios_calendar` | Calendar | `com.apple.mobilecal` | `26.2` | 3 | 3 | 0 | 3 | 2 | 1 | 0 |
| `ios_contacts` | Contacts | `com.apple.MobileAddressBook` | `26.2` | 3 | 3 | 0 | 3 | 2 | 1 | 0 |
| `ios_messages` | Messages | `com.apple.MobileSMS` | `26.6` | 25 | 25 | 0 | 25 | 18 | 7 | 6 |
| `ios_reminders` | Reminders | `com.apple.reminders` | `26.2` | 7 | 7 | 0 | 7 | 5 | 2 | 0 |
| `ios_safari` | Safari | `com.apple.mobilesafari` | `26.2` | 6 | 6 | 0 | 6 | 2 | 4 | 0 |
| `ios_settings` | Settings | `com.apple.Preferences` | `26.6` | 2 | 2 | 0 | 2 | 1 | 1 | 0 |
| `ios_telegram` | Telegram | `ph.telegra.Telegraph` | `13.0` | 4 | 4 | 0 | 4 | 3 | 1 | 0 |
| `ios_whatsapp` | WhatsApp | `net.whatsapp.WhatsApp` | `26.38.74` | 41 | 37 | 4 | 37 | 32 | 5 | 0 |
| **Total** | **10 apps** | **Not applicable** | **Pinned per app** | **102** | **94** | **8** | **94** | **68** | **26** | **6** |

The eight undecorated `public_method` entries recorded in `docs/puma_app_capabilities.json` (excluded from the 94-row `@action` matrix because upstream does not expose them as StateGraph `@action` nodes) are listed below.

| Application identifier | Class name | Method name | Upstream source path | Upstream line |
| --- | --- | --- | --- | --- |
| `ios_app_store` | `AppStore` | `uninstall_app` | `puma/apps/ios/app_store/app_store.py` | 305 |
| `ios_apple_maps` | `AppleMaps` | `end_navigation` | `puma/apps/ios/apple_maps/apple_maps.py` | 153 |
| `ios_apple_maps` | `AppleMaps` | `start_route` | `puma/apps/ios/apple_maps/apple_maps.py` | 164 |
| `ios_apple_maps` | `AppleMaps` | `stop_route` | `puma/apps/ios/apple_maps/apple_maps.py` | 202 |
| `ios_whatsapp` | `WhatsApp` | `group_exists` | `puma/apps/ios/whatsapp/whatsapp.py` | 1029 |
| `ios_whatsapp` | `WhatsApp` | `in_connected_call` | `puma/apps/ios/whatsapp/whatsapp.py` | 1185 |
| `ios_whatsapp` | `WhatsApp` | `answer_call` | `puma/apps/ios/whatsapp/whatsapp.py` | 1211 |
| `ios_whatsapp` | `WhatsApp` | `decline_call` | `puma/apps/ios/whatsapp/whatsapp.py` | 1220 |

## Before and after remediation metrics

The CSV generator (`scripts/generate_ios_action_matrix.py`) evaluates every `@action` row for import, authoring validation, compilation, signature binding, and inert test-double dispatch without contacting Appium, WebDriverAgent (WDA), or any physical device.

| Metric | Before remediation | After remediation | Notes |
| --- | --- | --- | --- |
| `rows_with_defects` | 88 | 6 | Only the six upstream `ios_messages` `TODO` docstring caveats remain |
| `ok_inert_double` | 93 | 94 | All 94 `@action` rows dispatch cleanly against inert test doubles |
| `ok_with_type_gap` | 1 | 0 | Closed after `str` to `datetime` and enum/union coercion fixes |
| `consequential_flag` (`true`) | 68 | 68 | Flags actions that alter accounts, messages, contacts, calendar, reminders, or apps |
| `consequential_flag` (`false`) | 26 | 26 | Read-only queries, navigation views, or tab opens |
| `physically_observed` (`true` / `false`) | 0 / 94 | 0 / 94 | Canvas User Interface (UI) physical acceptance has not run on any row |

A separate note applies to `ios_safari.visit_url_new_tab`: on 31 December 2026, an operator recorded a standalone command-line interface (CLI) observation only (`prior_operator_cli_observation`). That observation is distinct from automated testing and does not constitute Canvas UI acceptance, so `physically_observed` remains `false` for all 94 rows.

See [BRIDGE_ISSUE_REGISTER.md](BRIDGE_ISSUE_REGISTER.md) for the 17 remediated defect groups behind the drop from 88 to 6 rows with defects.

## Sweep leads 1–6 status

Six targeted platform-readiness leads were investigated and remediated during Operation BRIDGE v2.

| Lead | Primary module and symbol | Issue addressed | Status |
| --- | --- | --- | --- |
| Lead 1 | `puma_canvas/macos_diag.py` (lazy `plistlib` and `pyexpat` imports) | Importing `plistlib` at module load crashed the whole macOS diagnostic report when a broken Python build lacked Expat symbols. Imports are now lazy and isolated so independent probes finish and record `plistlib_import_error`. | Fixed and unit-tested (`tests/test_ios_runner_and_sweep.py`) |
| Lead 2 | `action_catalog.py` (dynamic `executable_on_host`) | iOS application definitions previously returned hard-coded `executable_on_host=False` even on macOS (`darwin`). Host executability is now evaluated dynamically from `sys.platform == "darwin"`. | Fixed and unit-tested (`tests/test_ios_readiness_and_doctor_sweep.py`) |
| Lead 3 | `puma_canvas/doctor.py` (`--appium-url` and on-demand WDA `8200–8999`) | Doctor previously assumed default port `4723` and treated absent pre-listening WDA ports as faults. Doctor now accepts `--appium-url` (or `PUMA_APPIUM_URL`), computes per-UDID WDA/MJPEG ports (`8200–8999` and `9200–9999`), and states that pre-listening is not required. | Fixed and unit-tested (`tests/test_ios_readiness_and_doctor_sweep.py`) |
| Lead 4 | `puma_canvas/doctor.py` (`IOS-SIMCTL` iOS-family non-blocking filter) | Simulator checks previously mixed unrelated Apple runtime families into diagnostics. `IOS-SIMCTL` now filters to the iOS runtime family and treats simulator findings as non-blocking for physical-iPhone workflows. | Fixed and unit-tested (`tests/test_ios_readiness_and_doctor_sweep.py`) |
| Lead 5 | `action_runner.py` (observed iOS OS/app versions and blank `android_release`) | iOS execution now records `device_os_version`, `device_os_version_source`, `observed_app_version`, `observed_app_version_source`, and `observed_at_utc` while forcing `android_release` to an empty string (`""`). | Fixed and unit-tested (`tests/test_ios_runner_and_sweep.py`) |
| Lead 6 | `puma_canvas/ios_smoke.py` (`_run_local_canvas_comparison`) | Added local Canvas comparison execution using a distinct `PUMA-CANVAS-` marker labelled honestly as `cli_canvas_runner_comparison` (never browser UI acceptance). | Fixed and unit-tested (`tests/test_ios_runner_and_sweep.py`) |

## External finding FG-018 separation

Finding `FG-018` is an external host-environment defect observed outside Canvas application logic: a Homebrew Python `3.12.16` build raised an `ImportError` inside `pyexpat` referencing a missing Expat symbol (`_XML_SetReparseDeferralEnabled`), whereas a `uv`-managed Python `3.12.16` runtime loaded `plistlib` and `pyexpat` cleanly.

Canvas keeps `FG-018` strictly separate from Canvas discovery, readiness, and UI defects:

- The root cause of the Homebrew Expat symbol mismatch remains external and environment-specific.
- `scripts/mac_launch_rc3.sh` probes managed virtual environments first and verifies `plistlib` and `pumapy` before launching `server.py`, preventing a broken `PATH` interpreter from blocking a healthy virtual environment.
- `puma_canvas/macos_diag.py` isolates `plistlib` and `pyexpat` import failures so diagnostics still report every other probe result cleanly.

## Upstream `pumapy==7.1.0` behavioural findings

Two upstream behaviours in pinned `pumapy==7.1.0` affect physical test interpretation and must not be mistaken for Canvas bugs:

1. **`AppleMaps.get_directions` routing origin:** In `puma/apps/ios/apple_maps/apple_maps.py`, `get_directions(search_string, transport_type=TransportType.CAR)` searches for the destination string and requests directions from the **current location of the device** to that destination. It does not route from the pin opened by an immediately preceding `search_place` step. Practitioners running `S1 Search place` (`Enderby`) followed by `S2 Get directions` (`Warwick`) should expect the route origin to reflect the iPhone's current location.
2. **`IOSPumaDriver.get_app_version()` on bundled apps:** In `puma/state_graph/ios_driver.py`, Apple apps bundled with iOS do not consistently report an independent `CFBundleShortVersionString`. When `bundled_with_ios` is true, `get_app_version()` returns `self._ios_version()` instead (for example `26.6.1`). On newer iOS releases, bundled apps such as Safari, Apple Maps, Calendar, Contacts, and Reminders therefore report the device OS version rather than Canvas's pinned `26.2` baseline, triggering expected version-drift prompts unless the operator explicitly runs an exploratory drift check or records the OS-version readback.

## Remaining upstream `ios_messages` caveats

Six `ios_messages` `@action` rows remain flagged in `docs/bridge/IOS_ACTION_MATRIX.csv` solely because the pinned upstream docstrings mark them as `TODO` and not yet verified on a physical device:

| Application identifier | Action identifier | Matrix defect detail | Consequential |
| --- | --- | --- | --- |
| `ios_messages` | `add_members` | Upstream docstring flags action as TODO / not yet verified on a device | `true` |
| `ios_messages` | `create_group` | Upstream docstring flags action as TODO / not yet verified on a device | `true` |
| `ios_messages` | `edit_group_name` | Upstream docstring flags action as TODO / not yet verified on a device | `true` |
| `ios_messages` | `group_exists` | Upstream docstring flags action as TODO / not yet verified on a device | `false` |
| `ios_messages` | `leave_group` | Upstream docstring flags action as TODO / not yet verified on a device | `true` |
| `ios_messages` | `remove_member` | Upstream docstring flags action as TODO / not yet verified on a device | `true` |

No automated double or schema fix removes those six upstream hardware-verification caveats; closing them requires dedicated physical iPhone testing under an authorised test account (or an upstream `puma` update).
