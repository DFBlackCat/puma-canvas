# macOS and physical iPhone setup guide (PUMA Canvas 0.9.0-rc.7)

This guide covers installing, verifying, launching, and troubleshooting PUMA Canvas `0.9.0-rc.7` on Apple Silicon macOS with a dedicated physical iPhone connected over USB. For a shorter onboarding checklist, start with [iOS setup quick guide](ios-setup.md).

## 1. Supported scope and hardware status

- **Host platform:** Apple Silicon macOS (`arm64`, Darwin) running Xcode, Appium with the `xcuitest` driver, and an isolated CPython `3.12` virtual environment.
- **Target handset:** A dedicated laboratory test iPhone connected directly over a USB data cable, unlocked and trusted by the Mac, with Developer Mode and UI Automation turned on, and with no personal accounts or live case data present.
- **Pinned upstream library:** Official Netherlands Forensic Institute (NFI) `pumapy==7.1.0` (`NetherlandsForensicInstitute/puma` commit `2692ddc896c624d12ea8f8c877948992375cb877`). PUMA Canvas treats the upstream `puma/` checkout as read-only and never modifies files inside it.
- **Honest hardware verification status:** `0.9.0-rc.7` is a local release candidate (`preliminary_v1_candidate`). All `111` iOS rows (`102` declared application entries across 10 iOS apps plus `9` shared `ios_device_location` driver methods) pass offline schema, binding, and inert-double dispatch checks (`ok_inert_double`), while physical acceptance remains experimental and pending (`physically_observed: false`) until Gate J completes on dedicated Apple Silicon macOS and iPhone hardware. See [Physical acceptance card](parity/PHYSICAL_ACCEPTANCE_CARD.md).
- **Security invariants:** Do not disable Gatekeeper, System Integrity Protection (SIP), Developer Mode, or Transport Layer Security (TLS) verification, and do not set `SYSTEM_VERSION_COMPAT`.

## 2. Prerequisites

Verify every prerequisite before starting a live iPhone session:

1. **Xcode and Command Line Tools:** Install full Xcode from the App Store or Apple Developer downloads, accept the licence, and confirm both `xcrun` and `xcodebuild` are selected on `PATH`:
   ```sh
   xcode-select -p
   xcrun --version
   xcodebuild -version
   ```
   If Command Line Tools are missing, install them with `xcode-select --install`.
2. **Physical iPhone preparation:**
   - Connect the dedicated test iPhone directly to the Mac using a known-good USB data cable (avoid unpowered hubs).
   - Unlock the handset and accept the **Trust This Computer** prompt.
   - Enable **Developer Mode** under **Settings > Privacy & Security > Developer Mode** (requires a reboot on first activation).
   - Enable **UI Automation** under **Settings > Developer > Enable UI Automation**.
   - Set the device language to English (`en-US` or `en-GB`), as pinned `pumapy==7.1.0` iOS locators assume English labels across Apple Maps, Calendar, Contacts, Messages, Reminders, Safari, Telegram, and WhatsApp.
3. **WebDriverAgent (WDA) code signing:**
   - Configure a valid Apple Development signing certificate and team (`DEVELOPMENT_TEAM` / `appium:xcodeOrgId`) in Xcode before a cold start.
   - If using a free or custom team profile, set a unique bundle identifier (`appium:updatedWDABundleId`) for WebDriverAgentRunner and trust the installed developer profile on the iPhone under **Settings > General > VPN & Device Management**.
   - Never share raw Team IDs, signing identities, Apple Account details, or hardware UDIDs in logs or bug reports. Canvas export scrubbing replaces them with `<TEAM_ID>`, `<SIGNING_IDENTITY>`, and `<DEVICE_ID>`.
4. **Node.js, Appium, and XCUITest driver:**
   - Install Node.js LTS, Appium (Appium 3.x or compatible Appium 2.x), and the `xcuitest` driver:
     ```sh
     appium --version
     appium driver install xcuitest
     appium driver list --installed
     ```
5. **CPython `3.12` (`uv`-managed recommended):**
   - Canvas requires CPython `>=3.12,<3.13` (`scripts/install-mac-node.sh` rejects Python `3.13+` and `<3.12` until qualified).
   - **Important macOS Homebrew Python caveat (`FG-018`):** On Apple Silicon macOS, certain Homebrew Python `3.12` builds (`3.12.16`) fail on `import plistlib` because `pyexpat` raises an `ImportError` for a missing Expat symbol (`_XML_SetReparseDeferralEnabled`). A `uv`-managed CPython `3.12` interpreter loads `pyexpat` and `plistlib` cleanly.
   - Verify your target virtual environment interpreter before launching Canvas:
     ```sh
     <python-bin> -c "import plistlib, importlib.metadata; print(importlib.metadata.version('pumapy'))"
     ```
     Expected output is `7.1.0` with exit code `0`. Note that `puma_canvas/macos_diag.py` loads `plistlib` lazily so read-only host diagnostics still complete and record `plistlib_import_error` if a broken `PATH` interpreter is inspected.

## 3. Clean side-by-side installation versus fresh installation

Never run `git pull` over an active release candidate directory, and never overwrite an existing pinned `puma/` checkout or a previous release's data profile.

### Option A: Side-by-side upgrade reusing an existing `.venv` and pinned `puma/` checkout

Use this path when an earlier Canvas release (such as `~/canvas-rc4` or `~/canvas-rc6`) already has a verified CPython `3.12` virtual environment and pinned `puma/` checkout on the Mac:

1. Verify the source archive SHA-256 digest against its `.sha256` and `.manifest.json` files, then extract into a clean sibling directory using `ditto -x -k` so POSIX executable permission bits remain intact:
   ```sh
   shasum -a 256 -c PUMA-Canvas-0.9.0-rc.7-Source-<commit>.zip.sha256
   ditto -x -k PUMA-Canvas-0.9.0-rc.7-Source-<commit>.zip ~/canvas-rc7
   ```
2. Run the macOS launch helper in read-only `--check-only` mode, pointing `--research-root` at the folder containing your existing `puma/` checkout and `docs/puma_app_capabilities.json`, and assigning an explicit isolated `--data-dir`:
   ```sh
   cd ~/canvas-rc7
   bash scripts/mac_launch_rc4.sh --check-only --research-root <your-existing-root> --data-dir ~/canvas-rc7-data
   ```
   (The helper script `scripts/mac_launch_rc4.sh` is invoked by `Start-Canvas-Mac.command` and reads this checkout's `VERSION` file dynamically; it still displays its original RC4 helper banner while validating the current checkout. Under Operation KEYSTONE Wave 2, `Start-Canvas-Mac.command` passes `--data-dir ../canvas-rc7-data` and `scripts/mac_launch_rc4.sh` checks both `venv/bin/python` and `.venv/bin/python`.)
3. Confirm all five preflight outputs before launching:
   - `Canvas VERSION` matches this checkout.
   - A managed Python interpreter reports `plistlib + puma/pumapy 7.1.0 OK`.
   - `puma_canvas.__file__` resolves inside `~/canvas-rc7` (the helper prepends `REPO_ROOT` to `PYTHONPATH` so reusing an older virtual environment cannot silently import stale modules from an earlier checkout).
   - `Upstream puma/ commit` equals `2692ddc896c624d12ea8f8c877948992375cb877`.
   - Zero `[BLOCK]` lines appear.

### Option B: Fresh installation on a new Apple Silicon Mac

1. Extract or clone PUMA Canvas into `~/canvas-rc7` and clone the pinned upstream `puma/` repository into a sibling folder at exact commit `2692ddc896c624d12ea8f8c877948992375cb877`:
   ```sh
   git clone https://github.com/NetherlandsForensicInstitute/puma.git ~/puma-pinned/puma
   git -C ~/puma-pinned/puma checkout 2692ddc896c624d12ea8f8c877948992375cb877
   ```
2. Provision an isolated CPython `3.12` virtual environment using `uv` (recommended) and install the locked macOS ARM64 dependencies:
   ```sh
   cd ~/canvas-rc7
   uv python install 3.12
   uv venv --python 3.12 .venv
   uv pip install --python .venv/bin/python -r requirements-canvas-native.in
   ```
   For air-gapped or hash-locked installs using an offline wheelhouse bundle, use `requirements-canvas-native-darwin-arm64-py312.lock` or the managed node installer dry-run first:
   ```sh
   bash scripts/install-mac-node.sh --dry-run --repo-root ~/canvas-rc7
   ```
   For the standalone five-stage macOS diagnostic and smoke kit (`PUMA-Canvas-Mac-Acceptance-*.zip`), see [macOS acceptance kit](macos-acceptance-kit.md).
3. Verify `plistlib` and `pumapy==7.1.0`, then run read-only preflight:
   ```sh
   .venv/bin/python -c "import plistlib, importlib.metadata; print(importlib.metadata.version('pumapy'))"
   bash scripts/mac_launch_rc4.sh --check-only --research-root ~/canvas-rc7 --data-dir ~/canvas-rc7-data
   ```

### Isolated `--data-dir` and rollback rules

- Always supply a release-specific `--data-dir` (such as `~/canvas-rc7-data`). If `--data-dir` is omitted, `scripts/mac_launch_rc4.sh` defaults to `../canvas-rc4-data`.
- Never point a new release directly at an earlier release's active data directory. If you copy an older profile into an empty directory using `--import-rc3-data` or `--import-rc2-data`, the helper leaves the source intact and purges saved `local_version_exceptions` rows automatically.
- To roll back, stop the server (`Ctrl+C`) and relaunch the previous checkout against its untouched data directory.

## 4. Launching Canvas on `127.0.0.1` and discovering iPhones

### Starting the local server

Launch Canvas bound strictly to loopback (`127.0.0.1`) with your isolated data directory:

```sh
cd ~/canvas-rc7
bash scripts/mac_launch_rc4.sh --research-root <your-existing-root> --data-dir ~/canvas-rc7-data --port 0
```

Alternatively, launch `server.py` directly using the verified virtual environment interpreter:

```sh
export PUMA_RESEARCH_ROOT="<your-repo-path>"
export PUMA_MAP_OFFLINE="1"
export PYTHONNOUSERSITE="1"
export PYTHONUTF8="1"
~/canvas-rc7/.venv/bin/python ~/canvas-rc7/server.py --data-dir ~/canvas-rc7-data --port 0
```

Pass `--no-browser` if you prefer to copy the printed `http://127.0.0.1:<port>/` address manually. You may also double-click `Start-Canvas-Mac.command` in Finder (if Gatekeeper blocks it, right-click and choose **Open**, or allow it under **System Settings > Privacy & Security > Open Anyway**). Under Operation KEYSTONE Wave 2, `Start-Canvas-Mac.command` forwards `--data-dir ../canvas-rc7-data` to `scripts/mac_launch_rc4.sh` so RC7 profiles stay isolated from earlier releases; pass `--data-dir <custom-path>` explicitly from Terminal if you want another location.

### Confirming `Find connected phones` and identifier boundaries

Open **Device Manager** (or **Phones**) in Canvas and select **Find connected phones**.

Canvas runs bounded, read-only macOS discovery (`puma_canvas/ios_discovery.py`):

1. **Primary probe (`devicectl`):** Executes `xcrun devicectl list devices --json-output <temp_json>`, parses structured JSON, filters strictly to `reality == "physical"` and iOS/iPadOS platforms, reads `hardwareProperties.udid`, and classifies transport (`USB` versus `Wireless`).
2. **Fallback and cross-check (`xctrace`):** Executes `xcrun xctrace list devices` with strict section bounds, reading connected candidates only from `== Devices ==` and offline candidates only from `== Devices Offline ==`, and stopping immediately at `== Simulators ==`.

Confirm the discovered handset identifier matches the physical hardware UDID:

| Identifier type | Format | Accepted for physical iOS runs | Notes |
| --- | --- | --- | --- |
| Physical hardware UDID (modern) | `8-16` hexadecimal (`XXXXXXXX-XXXXXXXXXXXXXXXX`) | Yes | Reported by `devicectl` (`hardwareProperties.udid`) and `xctrace` `== Devices ==` |
| Physical hardware UDID (legacy) | `40` hexadecimal characters | Yes | Older iPhone hardware format; accepted by Appium XCUITest |
| CoreDevice identifier | `8-4-4-4-12` UUID | No | Stored only as metadata (`coredevice_id`); Canvas never substitutes a CoreDevice UUID for a hardware UDID |
| iOS Simulator | `8-4-4-4-12` UUID under `== Simulators ==` | Excluded from physical discovery | Simulators cannot run `ios_app_store`, `ios_telegram`, `ios_whatsapp`, Settings Auto-Lock, or Apple Maps turn-by-turn navigation |

## 5. Appium, WDA ports, Safari, and Apple Maps prerequisites

### Appium server and per-UDID WDA port allocation

Start Appium in a separate Terminal tab before running live iOS scenarios:

```sh
appium --port 4723
```

Confirm Appium is ready on loopback:

```sh
curl -fsS http://127.0.0.1:4723/status
```

If Appium runs on a custom loopback port, set `PUMA_APPIUM_URL=http://127.0.0.1:<port>`.

WebDriverAgent does **not** listen before a session opens. When a live iOS step starts, `IOSPumaDriver` (matched by `puma_canvas/ios_readiness.py:derive_wda_ports`) derives deterministic per-handset local ports from the hardware UDID:

- **WDA local port (`8200` to `8999`):** `8200 + (zlib.crc32(udid.encode("utf-8")) % 800)`
- **MJPEG screen port (`9200` to `9999`):** `9200 + (zlib.crc32(udid.encode("utf-8")) % 800)`

Run `puma-canvas doctor --full --platform ios` to verify Xcode tooling, Appium `/status`, XCUITest driver availability, and Python health without requiring Android ADB.

### Safari prerequisites

- Keep the device language in English.
- Open Safari once on the test handset to clear first-run welcome or privacy onboarding sheets manually before unattended runs (if an onboarding sheet appears during a run, dismiss it manually and record the interaction).
- Test with a controlled loopback page or an authorised reachable URL (for CLI-level native-versus-Canvas smoke comparison, `puma-canvas ios-smoke --udid <DEVICE_UDID> --output <dir>` uses distinct `PUMA-NATIVE-` and `PUMA-CANVAS-` markers).

### Apple Maps prerequisites and `SearchCell` caveat

- Keep the device language in English and confirm location permissions match your test design.
- **Route origin behaviour (`Enderby` to `Warwick` caveat):** Upstream `ios_apple_maps.get_directions` routes from the iPhone's **current device location**, not from the pin selected by an earlier `search_place` step. Searching for `Enderby` and then requesting directions to `Warwick` does not use `Enderby` as the origin.
- **Simulated travel rules:** `ios_apple_maps.start_route` accepts integer `speed` only (`>= 0`, unit km/h, where `0` holds at the starting location) and rejects `TRANSIT` (only `CAR`, `WALK`, and `BIKE` are valid). Place-query routes require online OpenStreetMap Nominatim and OSRM (`routing.openstreetmap.de`); local `.gpx` and explicit waypoint routes operate offline. Every simulated location or route action is labelled `Simulated location (not physical travel)` (`physical_travel_claim: false`) throughout Canvas and exports.
- **`stop_route()` signature:** `ios_apple_maps.stop_route()` has no `reset_location` parameter; it stops route simulator threads, ends navigation, and resets simulated location directly.
- **`SearchCell` selector caveat:** In pinned `pumapy==7.1.0` (`puma/apps/ios/apple_maps/locators.py:8`), Apple Maps category search clicks `(//XCUIElementTypeTable[@name="ResultsViewTable"]//XCUIElementTypeButton[@name="SearchCell"])[1]`. On newer iOS versions where Apple Maps changes that accessibility identifier or table hierarchy, the locator fails quickly with a missing-element error (`NoSuchElementException`). Canvas treats this as an upstream selector mismatch rather than a long-running stall; do not blind-retry uncertain actions. Use Operation INTERVENTION to inspect grounded diagnostics, skip dependent steps with a blast-radius preview, or substitute a manually recorded operator observation.

### Execution policy, Journal navigation, and Excel-independent exports

- **Execution policy modes:** Before starting a run, choose the **Execution policy** matching your test protocol: **Strict** (fails closed on unexpected errors without pausing interactively), **Assisted** (pauses in `awaiting_intervention` and opens the Operation INTERVENTION recovery panel for grounded review, validated overrides, blast-radius skipping, or manual substitution), or **Best effort** (continues eligible independent work while preserving failure evidence and review flags).
- **Return to intervention from Journal:** If you navigate to **Journal** to inspect prior evidence while a run is paused in `awaiting_intervention`, select **Return to intervention** to jump straight back to the pending decision panel.
- **Excel-independent reporting on macOS:** Export **GTD Dossier (`gtd-dossier.html`)** to view in Safari or print to PDF, and export `.csv` to open cleanly in Apple Numbers. `.jsonl`, `.jsonld`, `manifest.json`, and verified `.zip` packages also require no Excel software; `.xlsx` falls back automatically to `XlsxWriter` when `openpyxl` is absent.

## 6. Handling app and OS version drift via Run review

Canvas never modifies global version pins in `docs/puma_app_capabilities.json` or files inside `puma/`.

- **Bundled Apple apps (`OS-derived`):** Eight built-in iOS apps (`ios_safari`, `ios_apple_maps`, `ios_calendar`, `ios_contacts`, `ios_messages`, `ios_reminders`, `ios_settings`, and `ios_app_store`) report the device iOS version through `IOSPumaDriver.get_app_version()`. When a connected iPhone runs a newer iOS release than the pinned `pumapy==7.1.0` baseline (`26.2` or `26.6`), preflight (`canvas.version-decision/1`) halts before Appium starts and opens **Version mismatch review** with the explicit provenance line `iOS <ver> reported for <App> (OS-derived; <App> is bundled with iOS)`.
- **Third-party iOS apps:** `ios_whatsapp` and `ios_telegram` never fall back to the iOS version and remain `unknown` until observed with operator consent.
- **Operator choices in Run review:**
  - **Cancel:** Stops immediately with zero handset activity.
  - **Run once:** Issues a single-use exploratory authorisation recorded in Journal and exports as `Exploratory · once` (`exploratory_once`).
  - **Remember for this configuration:** Stores a scoped 30-day entry in `local_version_exceptions` bound by `config_digest` (device, lifecycle epoch, hashed serial/endpoint, app, pinned version, observed version, observation source, OS version, and sorted action IDs). Remembered exceptions are excluded from strict bench profiles, Journal exports, and profile imports.
- Only `known_mismatch` is eligible for exploratory approval; `unknown`, `stale` (older than 24 hours), and `conflicting` readings cannot be bypassed.
- If the observed iOS or app version changes after approval but before or during dispatch, Canvas halts with `approval_version_changed` (late version mismatch) so a stale approval cannot silently run against a different version.

## 7. Troubleshooting matrix

| Symptom | Likely cause | Exact check and fix |
| --- | --- | --- |
| `ImportError` in `pyexpat` (`_XML_SetReparseDeferralEnabled`) or `plistlib` import failure | Broken Homebrew Python `3.12` Expat linkage (`FG-018`) on `PATH` | Switch to a `uv`-managed CPython `3.12` interpreter (`uv python install 3.12`), verify `<python-bin> -c "import plistlib, importlib.metadata; print(importlib.metadata.version('pumapy'))"`, and set `PUMA_PYTHON` to that healthy virtual environment Python before re-running `--check-only`. |
| Empty `platform.mac_ver()` result during diagnostics or Doctor checks | Interpreter metadata issue or compatibility shim affecting macOS version reporting | Confirm `SYSTEM_VERSION_COMPAT` is unset, run `sw_vers` alongside `<python-bin> -c "import platform; print(platform.mac_ver())"`, and switch to a `uv`-managed CPython `3.12` interpreter without spoofing OS version strings. |
| Wrong Python interpreter path selected (`pumapy` missing or wrong version) | Shell resolved Homebrew, system, or an older release `.venv` Python instead of this checkout's `.venv/bin/python` | Invoke `~/canvas-rc7/.venv/bin/python` explicitly (or set `PUMA_PYTHON`), re-run `scripts/mac_launch_rc4.sh --check-only`, and confirm `puma_canvas.__file__` resolves inside `~/canvas-rc7`. |
| iPhone appears under `== Devices Offline ==` in `xctrace` or shows `Offline` in Canvas | Locked handset, untrusted Mac pairing, loose USB cable/hub, or disabled Developer Mode | Connect directly via USB data cable, unlock the iPhone, tap **Trust** if prompted, confirm **Developer Mode** and **UI Automation** are enabled, run `xcrun devicectl list devices`, then click **Find connected phones** in Canvas. |
| Late version mismatch (`approval_version_changed`) halts a run | Observed iOS or app version changed after the Run review approval was issued | Re-run discovery, inspect the updated version reading in **Version mismatch review**, and approve or cancel intentionally; prior approvals are never reused across shifted versions. |
| WebDriverAgent build or code-signing failure, or untrusted developer alert on iPhone | Missing Apple Development team/certificate, conflicting WDA bundle ID, or untrusted device profile | Verify `xcodebuild -version` and Xcode signing settings; supply a unique `appium:updatedWDABundleId` for free/personal teams; on the iPhone open **Settings > General > VPN & Device Management** and trust the developer profile. Scrub any `<TEAM_ID>` before sharing error text. |
| `Connection refused` or Appium unreachable at `http://127.0.0.1:4723` | Appium server is not running, listening on a different port, or lacks the `xcuitest` driver | Start `appium --port 4723` in a separate Terminal tab, verify `curl -fsS http://127.0.0.1:4723/status` returns `ready: true`, run `appium driver list --installed` to confirm `xcuitest`, and set `PUMA_APPIUM_URL` if using another loopback port. |
| Missing `openpyxl` during report export | Optional `openpyxl` package is not installed in the active virtual environment | All forensic non-Excel exports (`.csv`, `.jsonl`, `.jsonld`, `gtd-dossier.html`, `manifest.json`, and `.zip` evidence packages with `SHA256SUMS.txt`) run without Excel libraries. For `.xlsx` workbooks, `export.py` automatically falls back to `xlsxwriter` (`_render_sheets_to_xlsx_xlsxwriter()`). Install `XlsxWriter` or `openpyxl` from `requirements-canvas.txt` only if `.xlsx` output is required and neither package is present. |
| Apple Maps fails quickly with `SearchCell` missing element (`NoSuchElementException`) | Upstream `pumapy==7.1.0` locator expects `ResultsViewTable` / `SearchCell` on a changed iOS Maps UI | Confirm fast failure versus long-running stall in the Operation INTERVENTION failure drawer; never blind-retry uncertain actions. Choose **Skip step** (reviewing the dependent blast-radius preview) or **Record manual substitution** (logged with operator-reported provenance in the append-only Journal). See [INTERVENTION design and audit](intervention/INTERVENTION_DESIGN_AND_AUDIT.md). |
| `adb` not found on macOS | Optional Android Platform-Tools (`adb`) are not installed on an iOS-only Mac | Expected on iOS-only hosts; absent `adb` does not block iOS discovery, readiness evaluation, or execution. Built-in iOS apps require no ADB package scan. Run `puma-canvas doctor --full --platform ios` to restrict host diagnostics to iOS. |

## 8. Physical hardware verification boundary (Gate J)

Automated offline tests verify macOS diagnostics, `devicectl`/`xctrace` parsers, WDA port derivation, version-drift preflight (`canvas.version-decision/1`), all `111` iOS inert-double dispatches, Operation INTERVENTION recovery flows, and Excel-independent exports.

Live execution on physical Apple Silicon macOS and iPhone hardware remains **pending (`BLOCKED-HARDWARE`)** until Gate J is completed on dedicated laboratory equipment with sanitised evidence. Use these companion run cards when performing physical verification:

- [Physical acceptance card (Gate J)](parity/PHYSICAL_ACCEPTANCE_CARD.md): risk-ranked Tier 1, Tier 2, and Tier 3 physical test sequence (`T1-01` to `T1-05`, `T2-01` to `T2-05`, and `T3-01` to `T3-03`).
- [Physical acceptance pack (Operation KEYSTONE)](keystone/PHYSICAL_ACCEPTANCE_PACK.md): consolidated Tier 1 to Tier 4 lab runbook linking ready-to-import JSON scenarios.
- [Drift Mac run card](drift/DRIFT_MAC_RUN_CARD.md): focused Safari and Apple Maps `canvas.version-decision/1` verification card.
- [macOS acceptance kit](macos-acceptance-kit.md): standalone five-stage read-only diagnostics and native-versus-Canvas CLI smoke kit.
- [Mac on-site run card](bridge/MAC_ONSITE_RUN_CARD.md): concise on-site checklist for USB discovery, Safari, Apple Maps, and rollback.
