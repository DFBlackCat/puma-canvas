# Troubleshooting

This guide uses a symptom-first format to diagnose and resolve installation, startup, device connection, execution, compatibility, Journal, and export issues in PUMA Canvas `0.9.0-rc.7`.

## Installation errors

### Python `3.12` check fails during installation

- **Message:** `Cannot start Windows x64 CPython 3.12 with this Python input.` or `Installer command failed with exit code ...`
- **Explanation:** 64-bit CPython `3.12` is not installed, or the Windows Python Launcher (`py`) cannot locate it.
- **Response:** Install official 64-bit Python `3.12` with the `py` launcher enabled, or pass `-PythonExe <path>` to `Install-PUMA-Canvas-Native.ps1`. Confirm in PowerShell:

  ```powershell
  py -3.12 -c "import platform, struct, sys; assert platform.system()=='Windows' and platform.machine().upper()=='AMD64' and struct.calcsize('P')==8 and sys.version_info[:2]==(3,12)"
  ```

### NFI PUMA `7.1.0` pin mismatch

- **Message:** `The supplied PUMA source (...) does not match the verified NFI PUMA 7.1.0 release pin`
- **Explanation:** The supplied `-PumaBundle` or `-Online` clone does not resolve tag `7.1.0` to commit `2692ddc896c624d12ea8f8c877948992375cb877` and tree `8336f526e5e216a666745e0f697bad457e2009ef`, or the clone uses Git alternates.
- **Response:** Rebuild a complete, non-shallow Git bundle from upstream `NetherlandsForensicInstitute/puma` at tag `7.1.0`, or re-run `Install-PUMA-Canvas-Native.ps1` with `-Online`.

### Destination directory already exists

- **Message:** `Choose a new installation directory (already exists: ...)`
- **Explanation:** `Install-PUMA-Canvas-Native.ps1` installs only into a new empty directory so previous builds and databases remain isolated.
- **Response:** Provide a destination path that does not exist yet (for example `Join-Path $env:LOCALAPPDATA 'PumaCanvas-0.9.0-rc.7'`).

### Source manifest or archive digest mismatch

- **Message:** `Canvas archive SHA-256 mismatch` or `Source manifest SHA-256 mismatch`
- **Explanation:** The archive, `.manifest.json`, or separately retained SHA-256 digest does not match.
- **Response:** Stop the installation, re-download the archive and paired manifest from a trusted source, verify both digests, and re-run with `-ReviewOnly` before installing.

## Startup and mode errors

### Live ADB discovery, APK install, provisioning, or Run returns `HTTP 403`

- **Message:** `HTTP 403` on `/api/discover`, `/api/farm/devices/*/install-apk`, `/api/farm/devices/*/populate/*`, or execution routes.
- **Explanation:** PUMA Canvas is running in **Demo** mode (`Start-PUMA-Canvas-Demo.ps1` or `--preview`), which isolates synthetic fixtures and blocks all live device operations server-side.
- **Response:** Stop the Demo server and launch **Normal** mode with `Start-PUMA-Canvas.ps1 -Port 0`.

### Local port already in use

- **Message:** `WinError 10048` or occupied fixed-port refusal.
- **Explanation:** Another process is already bound to port `8642` (Normal) or `8643` (Demo). On Windows, `allow_reuse_address` is disabled to prevent silent port shadowing.
- **Response:** Pass `-Port 0` to the launcher so Windows assigns an open loopback port, then open the printed `http://127.0.0.1:<port>/` address.

### Profile directory mismatch or non-empty data folder

- **Message:** `Demonstration mode must use an isolated data directory, not native-data` or profile pin refusal.
- **Explanation:** Demo mode cannot target `native-data`, and Normal mode profiles carry mode-specific markers (`.canvas-native-profile.json`).
- **Response:** Supply a separate empty directory with `-DataDir` for the target build and mode.

### Normal mode refused on an `offline_v1` build

- **Message:** `Canvas v1 is offline only. Use Start-PUMA-Canvas-Demo.ps1.`
- **Explanation:** Builds whose `VERSION` contains no `-beta.` or `-rc.` suffix resolve to release stage `offline_v1`, which disables live Android execution.
- **Response:** Run `Start-PUMA-Canvas-Demo.ps1 -Port 0` or install a `public_beta` (`-beta.N`) release.

## Device connection and execution issues

### `ADB was not found on PATH`

- **Explanation:** `adb.exe` from Android SDK Platform-Tools is missing from `PATH`.
- **Response:** Install Android SDK Platform-Tools, add `platform-tools` to `PATH`, open a new PowerShell window, restart Canvas, and confirm `adb devices` lists the handset as `device`.

### `No online Appium session` or device shows `offline` / `unauthorized`

- **Explanation:** The handset has not authorised USB debugging, or Appium is not listening on loopback `127.0.0.1:4723`.
- **Response:**
  1. Unlock the handset, accept the USB debugging prompt, and verify `adb devices` reports `device`.
  2. Start Appium on loopback (or use **Device Manager** > **Live operations** > **Appium & connections**):

     ```powershell
     appium --address 127.0.0.1 --port 4723
     ```

  3. Select **Refresh** in **Device Manager** or **Run** in **Build**.

### Pending identity reconciliation blocks auto-matching

- **Explanation:** Discovery found an endpoint whose serial or properties could match multiple saved device profiles (`device_reconciliations`).
- **Response:** Open **Phones** in the top bar or **Device Manager**, review the pending reconciliation banner, and explicitly link the endpoint to the existing profile or register it as a new device.

### Device unavailable in the Library launch modal

- **Explanation:** The device is set to **Quarantine** or **Maintenance** in **Device Manager**, or holds an active lease (**Reserved**).
- **Response:** Open **Device Manager**, inspect the operational state reason or active leases under **Live operations** > **Appium & connections**, and return the device to **Available** once cleared.

### Teardown notice or quarantine hold after an interrupted run

- **Explanation:** Appium did not close cleanly during a prior attempt.
- **Response:**
  - **Quick Run:** Verify the handset screen is idle, then open **Settings** > **Runtime & about** > **Strict bench cleanup checks** and select **Mark phone idle & clear check**.
  - **Strict reviewed bench profile:** Complete the interactive cleanup review documented in [Strict bench Windows eligibility](docs/WINDOWS-NORMAL-ELIGIBILITY.md). Do not edit or delete quarantine markers manually.

### Interrupted `awaiting_intervention` run after listener restart

- **Explanation:** The Canvas server restarted while a run was paused in `awaiting_intervention` waiting for an operator decision, so the in-process waiter no longer exists.
- **Response:** On startup, Canvas expires orphaned pending interventions safely and transitions the run to `completed_with_review` with zero automatic replay. Open **Journal** to review the recorded failure and expired intervention event, inspect the handset directly to confirm its real state, and launch a new run intentionally only if repeat execution is appropriate. See [INTERVENTION design and audit](docs/intervention/INTERVENTION_DESIGN_AND_AUDIT.md).

### Apple Maps `SearchCell` missing-element fast failure

- **Explanation:** In pinned `pumapy==7.1.0` (`puma/apps/ios/apple_maps/locators.py:8`), Apple Maps category search clicks `(//XCUIElementTypeTable[@name="ResultsViewTable"]//XCUIElementTypeButton[@name="SearchCell"])[1]`. Newer iOS Maps layouts can fail quickly with `NoSuchElementException`.
- **Response:** Do not blind-retry uncertain actions. In **Assisted** mode, use the Operation INTERVENTION recovery panel to confirm the fast missing-element classification, preview dependent blast-radius steps before skipping, or record a manual substitution (marked operator-reported in **Journal**). If you leave for **Journal**, use **Return to intervention** to come back. See [iOS setup quick guide](docs/ios-setup.md), [macOS and physical iPhone setup guide](docs/IOS_MACOS_SETUP.md), and [INTERVENTION design and audit](docs/intervention/INTERVENTION_DESIGN_AND_AUDIT.md).

### `Unknown state, cannot recover` on an app screen

- **Explanation:** The app opened on a screen outside NFI PUMA `7.1.0`'s modelled `StateGraph` (for example, a profile page or unexpected onboarding sheet).
- **Response:** Inspect the attached nine-category `compatibility_diagnostic` inside **Journal** (**View failure & logs**). In Quick Run, Canvas performs one logged pre-activity restart (`app_restarted_pre_activity`). On strict bench profiles, return the app to its modelled home screen manually before running the step.

## Application version and locale quirks

### Google Maps `Bicycling mode` fails on UK English (`en-GB`) handsets

- **Explanation:** Pinned NFI PUMA `7.1.0` matches `"Bicycling mode"`, whereas `en-GB` Google Maps labels the tab `"Cycling mode"` (tracked upstream at [NetherlandsForensicInstitute/puma#362](https://github.com/NetherlandsForensicInstitute/puma/pull/362)).
- **Response:** Switch the handset language to **English (United States)** or omit cycling-direction steps until Canvas updates to a PUMA release containing the upstream fix.

### Google Maps `home_state` fails on `26.49.00`

- **Explanation:** Pinned NFI PUMA `7.1.0` expects `google_maps` `26.47.00`; version `26.49.00` replaces `@content-desc="Search here"` with rotating prompts.
- **Response:** Install the pinned version if reproducible automation is required, or record the version drift in **Device Manager** and review failed steps in **Journal**.

### App-version drift prompt appears in Review run

- **Explanation:** The installed app version differs from NFI PUMA `7.1.0`'s pin.
- **Response:** Acknowledge the one-time prompt in **Review run** to proceed with the installed version. Canvas records the actual installed version in **Journal** and exports.

### `Reset Readiness` blocks advancing a device generation

- **Explanation:** One or more active leases or running scenarios reference the device.
- **Response:** Stop active runs, release leases in **Device Manager** > **Live operations** > **Appium & connections**, review any Factory Reset Protection warnings for recorded accounts, and re-run **Start fresh generation…**.

## Journal, maps, and export errors

### Empty `.gtl` log displays diagnostic text instead of log lines

- **Explanation:** Execution stopped before the PUMA driver initialised, so the `.gtl` file is 0 bytes.
- **Response:** Read the inline `results.json` diagnostic rendered directly beneath the notice in the **Journal** Inspector or Lightbox, and check ADB/Appium connectivity.

### `WHERE` filter reports a syntax error

- **Explanation:** `journal_query.py` rejected malformed filter syntax before querying SQLite.
- **Response:** Select **Restore last valid filter**, verify field names and quoted values, or choose one of the eight built-in presets.

### Map tiles show an offline grid in the location picker

- **Explanation:** `PUMA_MAP_OFFLINE=1` is active (the default set by all PowerShell launchers), or no `PUMA_MAP_TILE_URL` is configured.
- **Response:** Enter coordinates directly or use the offline grid. Configure `PUMA_MAP_OFFLINE=0`, `PUMA_MAP_TILE_URL`, and `PUMA_GEOCODER_URL` only on a workstation permitted to contact external map providers.

### Export returns `HTTP 400` or Excel truncates a long cell

- **Explanation:** `HTTP 400` occurs when no rows, runs, or phones are selected for export (`run_ids: []`). Excel cells exceeding 32,767 characters are truncated by `.xlsx` format limits.
- **Response:** Select at least one entry, phone, or run before exporting. Read the `Overview` sheet truncation disclosure and consult `activities.csv` or `activities.jsonl` for full untruncated text.

### `ios_apple_maps.start_route` rejects `TRANSIT` or decimal speed

- **Explanation:** Upstream `AppleMaps.ROUTE_TRANSPORT_MODES` excludes `TRANSIT` from simulated routes and annotates `speed` as an integer (`minimum=0`). Note also that `ios_apple_maps.stop_route()` accepts no `reset_location` parameter, and `search_place` (for example `Enderby`) does not set the origin for a later `get_directions` call (for example `Warwick`).
- **Response:** Choose `CAR`, `WALK`, or `BIKE`, and enter a whole-number speed in km/h (`0` pauses the simulated route at the start location). For full Apple Maps and iOS details, see [iOS setup quick guide](docs/ios-setup.md) and [macOS and physical iPhone setup guide](docs/IOS_MACOS_SETUP.md).

### `snapchat.send_snap` validation fails on empty target or conflicting stories

- **Explanation:** `snapchat.send_snap` requires at least one target and forbids setting both `my_story` and `public_story` to `true` simultaneously.
- **Response:** Specify a recipient or exactly one story flag before saving or running the step.

### `Residual simulated location state possible` warning appears after a run

- **Explanation:** Either the scoped persistent session worker crashed, timed out, or failed to verify `reset_location()` / `is_route_finished()`, or the target is an Android emulator (which retains the last injected coordinates after stopping the mock-location service).
- **Response:** Inspect `location_cleanup.json` in the run artefacts directory, confirm mock location is cleared on the device directly before running location-sensitive scenarios, and do not describe simulated inputs as physical travel.

### `XLSX export requires optional dependency 'openpyxl' or 'xlsxwriter'`

- **Explanation:** Neither `openpyxl` nor the `xlsxwriter` fallback renderer could be imported in the active Python environment.
- **Response:** Install dependencies from the repository lockfile (both `openpyxl==3.1.5` and `XlsxWriter==3.3.5` are listed in `pyproject.toml`), or export as `.csv` or `.jsonl` until the environment is repaired.

### `check_package.py` returns exit code `2` or `3`

- **Explanation:** Exit `2` indicates a hash mismatch, duplicate JSON key, unsafe path, or unreadable archive; exit `3` indicates one or more required bundle members (`manifest.json`, `activities.jsonl`, `activities.csv`, `execution-report.xlsx`, `OPEN-FIRST.html`, `SHA256SUMS.txt`) are missing.
- **Response:** Re-export the bundle cleanly without modifying archive contents and confirm no disk-full or antivirus interruption occurred.

## Virtual device (AVD) issues

### AVD launch blocked on Windows memory headroom

- **Explanation:** `avd_manager.py` checks available host RAM (`_MemoryStatusEx`) before booting an emulator.
- **Response:** Close unused applications or other running emulators and retry from **Device Manager** > **Virtual phones**.

### Destructive action refused on `Medium_Phone_API_35`

- **Explanation:** `Medium_Phone_API_35` is listed in `PROTECTED_AVD_NAMES` inside `puma_canvas/avd_manager.py`.
- **Response:** Create a new disposable AVD from **Device Manager** > **Virtual phones** rather than modifying or deleting the protected AVD.

## macOS and physical iOS setup issues

Start with the [iOS setup quick guide](docs/ios-setup.md) and full troubleshooting matrix in [macOS and physical iPhone setup guide](docs/IOS_MACOS_SETUP.md) for:

- **`pyexpat` / `plistlib` import failure (`FG-018`):** Certain Homebrew Python `3.12` builds fail on `_XML_SetReparseDeferralEnabled`. Switch to a `uv`-managed CPython `3.12` interpreter and verify `plistlib` plus `pumapy==7.1.0`.
- **Empty `platform.mac_ver()`:** Confirm `SYSTEM_VERSION_COMPAT` is unset, check `sw_vers`, and run under a healthy `uv`-managed CPython `3.12` interpreter without spoofing OS metadata.
- **Wrong Python interpreter path:** Ensure `PUMA_PYTHON` and shell commands point to this checkout's `.venv/bin/python` rather than system Python, Homebrew Python, or an older release virtual environment.
- **Offline iPhone (`== Devices Offline ==`):** Connect directly over a USB data cable, unlock and trust the Mac, confirm **Developer Mode** and **UI Automation**, verify `xcrun devicectl list devices`, and select **Find connected phones** in **Device Manager**.
- **Missing `adb` on an iOS-only Mac:** Expected when Android Platform-Tools are absent; run `puma-canvas doctor --full --platform ios` to restrict diagnostics to iOS.
- **Late version mismatch (`approval_version_changed`):** Observed iOS or app version shifted after Run review approval; re-run discovery and approve or cancel intentionally in **Version mismatch review**.
