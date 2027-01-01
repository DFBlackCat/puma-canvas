# iOS and macOS setup quick guide (`0.9.0-rc.7`)

This concise entry guide gets a practitioner from a clean Apple Silicon Mac and USB-connected test iPhone to a verified launch, a first Safari run, and aware Apple Maps authoring.

For exhaustive prerequisites, side-by-side upgrades, WDA signing details, version-drift review rules, and full troubleshooting procedures, see the authoritative manual: [macOS and physical iPhone setup guide](IOS_MACOS_SETUP.md). This page stays intentionally brief so the two guides do not diverge.

> **Hardware status:** Physical iOS acceptance remains pending (`BLOCKED-HARDWARE`, Gate J) until executed on dedicated Apple Silicon Mac and iPhone hardware. All `111` iOS rows pass offline schema, binding, and inert-double dispatch checks (`ok_inert_double`; `physically_observed: false`). See [Physical acceptance card](parity/PHYSICAL_ACCEPTANCE_CARD.md).

## 1. Clean Mac prerequisites

- Apple Silicon macOS (`arm64`) with full **Xcode** and Command Line Tools (`xcode-select -p`, `xcrun --version`, `xcodebuild -version`).
- Dedicated laboratory test iPhone connected directly over a USB data cable, unlocked, trusted by the Mac, set to English (`en-US` or `en-GB`), with **Developer Mode** and **UI Automation** enabled and no personal accounts present.
- Valid Apple Development signing identity and team in Xcode (plus a unique `appium:updatedWDABundleId` if using a personal profile), with the developer profile trusted on the iPhone under **Settings > General > VPN & Device Management**.
- Node.js LTS, Appium, and the `xcuitest` driver installed (`appium driver install xcuitest` and `appium driver list --installed`).
- Do not disable Gatekeeper, System Integrity Protection (SIP), Developer Mode, or TLS verification, and do not set `SYSTEM_VERSION_COMPAT`.

## 2. Python, `uv`, and upstream pin check

Canvas requires CPython `>=3.12,<3.13`. Prefer a `uv`-managed interpreter rather than Homebrew Python `3.12`, because some Homebrew builds hit the `pyexpat` import failure (`FG-018`) when loading `plistlib`.

```sh
uv python install 3.12
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements-canvas-native.in
```

Both `pyproject.toml` and `requirements-canvas-native.in` pin `lxml==6.2.1` to match `requirements-canvas-native-darwin-arm64-py312.lock` and `requirements-canvas-native-win-amd64-py312.lock`. Confirm the active interpreter and pinned upstream `pumapy==7.1.0` (read-only commit `2692ddc896c624d12ea8f8c877948992375cb877`):

```sh
.venv/bin/python -c "import plistlib, importlib.metadata; print(importlib.metadata.version('pumapy'))"
```

Expected output is `7.1.0` with exit code `0`.

## 3. Appium, XCUITest, and WDA

Start Appium in a separate Terminal tab and confirm loopback readiness:

```sh
appium --port 4723
curl -fsS http://127.0.0.1:4723/status
```

WebDriverAgent (WDA) starts only when a live session opens. Canvas derives deterministic per-UDID loopback ports:

- **WDA local port (`8200` to `8999`):** `8200 + (zlib.crc32(udid.encode("utf-8")) % 800)`
- **MJPEG screen port (`9200` to `9999`):** `9200 + (zlib.crc32(udid.encode("utf-8")) % 800)`

Run `puma-canvas doctor --full --platform ios` to check Xcode, Appium, `xcuitest`, and Python without requiring Android `adb`. If the `puma-canvas` console script is not editable-installed in the virtual environment, run the module fallback directly:

```sh
.venv/bin/python -m puma_canvas.cli doctor --full --platform ios
```

## 4. Launch and first Safari run

1. Ensure the pinned upstream `puma/` checkout exists at commit `2692ddc896c624d12ea8f8c877948992375cb877` (skip if already present beside this checkout):
   ```sh
   git clone https://github.com/NetherlandsForensicInstitute/puma.git <your-root>/puma
   git -C <your-root>/puma checkout 2692ddc896c624d12ea8f8c877948992375cb877
   ```
2. Run read-only preflight first, pointing `--data-dir` at a release-specific folder (never overwrite an earlier profile). Under Operation KEYSTONE Wave 2, `scripts/mac_launch_rc4.sh` checks both `venv/bin/python` and `.venv/bin/python`, and `Start-Canvas-Mac.command` passes `--data-dir ../canvas-rc7-data` automatically:
   ```sh
   bash scripts/mac_launch_rc4.sh --check-only --research-root <your-root> --data-dir ~/canvas-rc7-data
   ```
3. Launch Canvas on loopback (`127.0.0.1`):
   ```sh
   bash scripts/mac_launch_rc4.sh --research-root <your-root> --data-dir ~/canvas-rc7-data --port 0
   ```
4. Open **Device Manager** and select **Find connected phones**. Canvas parses `xcrun devicectl` (with strict `xctrace` fallback), keeps physical hardware UDIDs separate from CoreDevice UUIDs, and excludes iOS Simulators.
5. Clear Safari first-run welcome or privacy onboarding manually on the iPhone before running a step against a loopback page or authorised URL.
6. Choose the run **Execution policy** matching your session:
   - **Strict:** Fails closed on unexpected step failures with no mid-run interactive pause.
   - **Assisted:** Pauses on unexpected failures in the Operation INTERVENTION recovery panel for operator review, safe skipping, or manual substitution (if you switch to **Journal** while paused, use **Return to intervention** to jump straight back).
   - **Best effort:** Continues independent work where policy allows while preserving failure records and review flags for operator triage.
7. Export results without Microsoft Excel: open `gtd-dossier.html` in Safari (printable to PDF), open `.csv` exports directly in Apple Numbers, or use `.jsonl`, `.jsonld`, `manifest.json`, and verified `.zip` packages (`.xlsx` falls back to `XlsxWriter` when `openpyxl` is absent).

## 5. Apple Maps `SearchCell` and `Enderby` to `Warwick` caveats

- **Search does not set the route origin:** In pinned `pumapy==7.1.0`, `ios_apple_maps.get_directions` routes from the iPhone's **current device location**, not from the pin chosen by an earlier `search_place` call (searching `Enderby` and then requesting directions to `Warwick` still routes from current GPS rather than `Enderby`).
- **`SearchCell` selector fragility:** Category search clicks the pinned XPath `(//XCUIElementTypeTable[@name="ResultsViewTable"]//XCUIElementTypeButton[@name="SearchCell"])[1]` (`puma/apps/ios/apple_maps/locators.py:8`). Newer iOS layouts can cause a fast `NoSuchElementException`. Do not blind-retry uncertain actions; triage the fast failure in Operation INTERVENTION.
- **Simulated route parameters:** `ios_apple_maps.start_route` accepts integer `speed` only (`>= 0`, km/h) and rejects `TRANSIT` (`CAR`, `WALK`, and `BIKE` only). Place-query routes require online OSM Nominatim and OSRM services, and every simulated route carries `Simulated location (not physical travel)` provenance (`physical_travel_claim: false`).
- **Cleanup signature:** `ios_apple_maps.stop_route()` accepts no `reset_location` parameter; it stops route simulation threads, ends navigation, and resets simulated location directly.

## 6. Deep manual and companion references

- Full installation, signing, version-drift, and troubleshooting manual: [macOS and physical iPhone setup guide](IOS_MACOS_SETUP.md)
- Symptom-first troubleshooting (including `pyexpat`, empty `mac_ver()`, wrong Python path, offline iPhone, missing `adb`, `SearchCell`, interrupted `awaiting_intervention`, and `approval_version_changed`): [Troubleshooting](../TROUBLESHOOTING.md)
- Standalone five-stage diagnostic and smoke kit: [macOS acceptance kit](macos-acceptance-kit.md)
- Intervention recovery state machine and API contract: [INTERVENTION design and audit](intervention/INTERVENTION_DESIGN_AND_AUDIT.md)
- Windows quick start: [Getting started](../GETTING_STARTED.md)
