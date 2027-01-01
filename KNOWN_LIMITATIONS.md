# Platform support and known limitations

This page records the verified platform scope, upstream runtime constraints, gated paths, and documented limitations of PUMA Canvas `0.9.0-rc.6` (pinned to NFI PUMA `7.1.0`; local release candidate pending Gate J physical acceptance on dedicated Apple Silicon Mac, iPhone, and Android devices).

## Platform support

| Platform / target | Status | Notes |
| --- | --- | --- |
| Windows x64 + authoring, Library, Journal, Demo mode | Supported | Isolated Python `3.12` environment, online or air-gapped installation |
| Windows x64 + physical Android (USB or Wireless ADB) | Supported via gated paths | Unscoped default transport fails closed (`physical_transport_qualified: false`). Live runs use Quick Run (pledged device + sealed dispatch) or optional strict reviewed bench profiles |
| Windows x64 + Android Virtual Devices (AVDs) | Supported | Requires Android SDK `emulator`, `avdmanager`, and `sdkmanager`; protects `Medium_Phone_API_35` |
| Concurrent multi-phone orchestration | Authorable; pending formal qualification | Wave scheduler and **Phone lanes** support multi-phone plans; simultaneous handset runs are not formally qualified in this build |
| Physical Android `whatsapp_business` (`33` legacy methods plus constructor) | Not supported | Deprecated upstream since PUMA `3.0.0` (does not use `StateGraph`); retained strictly as `inventory_only` (`executable_on_host: false`) |
| Physical iOS (`10` apps, `102` declared actions plus `9` `ios_device_location` driver methods) | Planning and export only on Windows | All `111` matrix rows pass inert-double dispatch (`ok_inert_double`), with `physically_observed: false` pending Gate J on Apple Silicon macOS, Xcode, and WebDriverAgent (`executable_on_host: false` on Windows) |
| Plain `X.Y.Z` release (`offline_v1` stage) | Demo mode only | Normal/Live mode is blocked by launchers and `server.py` unless `VERSION` includes `-beta.` or `-rc.` |

## Upstream NFI PUMA `7.1.0` application quirks

- **Google Maps `en-GB` cycling directions:** On UK English (`en-GB`) handsets, Google Maps labels the bicycle tab `Cycling mode` rather than US English `Bicycling mode` (upstream [PR #362](https://github.com/NetherlandsForensicInstitute/puma/pull/362)).
- **Google Maps `26.49.00` vs pinned `26.47.00`:** Newer versions replace `@content-desc="Search here"` with rotating search prompts, affecting `home_state` detection.
- **OEM Android Settings layouts:** Settings labels and hierarchy differ across OEM skins and Android versions. Reversible in-memory adapters cover key Android 15 and 16 Settings, Chrome `124`, and Maps `11.129` differences without modifying upstream `puma/` files (see [Application compatibility](docs/application-compatibility.md)).
- **Android 15 brightness gamma curve:** Raw `settings.system.screen_brightness` integers (`0`–`255`) do not map linearly to Settings slider percentages (`0`–`100%`). Record both values when comparing brightness states (see [`docs/research_notes/android_brightness_gamma_mapping.md`](docs/research_notes/android_brightness_gamma_mapping.md)).
- **Messaging and signed-in apps:** Automated flows in WhatsApp, Telegram, Snapchat, and Slack require signed-in accounts and configured contacts on the target handsets.

## Functional and architectural boundaries

- **On-device file chaining:** At pinned NFI PUMA `7.1.0`, Google Camera and Open Camera `take_picture` do not return exact created item identifiers, and several messaging apps select media by gallery index. Workstation-local **Prepare a test image** (`prepared_file_chain.py`) creates a 48×48 reference PNG on disk only and does not prove device receipt.
- **Contextual parameter pickers:** Only the `location` picker (Leaflet `1.9.4` + offline grid fallback) is implemented. `contact`, `media`, `file`, `date`, and `duration` pickers are not implemented.
- **Control-flow blocks and edge conditions:** Dedicated **Loop**, **Condition**, and **Parallel** Canvas palette blocks are disabled/absent; use per-action **Repeat**, scenario **Repeat ×N**, parallel **Phone lanes**, and directional edges (`always`, `on_success`, `on_failure`). Click-to-cycle edges do not expose `if_contains:`.
- **Single-step execution and `repeat.count`:** **Step through scenario** runs one attempt per step; per-action `repeat.count > 1` applies under **Run complete scenario**, **Run selected actions**, and **Repeat scenario**.
- **Demo rehearsal scope:** `rehearsal.py` executes only `settings.get_brightness` and `google_chrome.visit_url_new_tab` (for `https://example.test/...`) against static synthetic fixtures.
- **Execution ledger anchoring:** `AppendOnlyLedger` chains SHA-256 hashes locally (`ledger.jsonl`). Without off-host signing or anchoring, someone with host filesystem write access can rewrite the chain.
- **KDL `v0.6` bridge:** `puma_canvas/ledger/kdl_bridge.py` performs read-only text hash-chain verification only (`media_verification: "not_performed"`).
- **Upstream update checker:** `upstream_updates.py` is strictly read-only and has no update install or activation API.
- **Excel cell length limit:** Cells exceeding Excel's 32,767-character limit are truncated inside `.xlsx` exports (disclosed on `Overview`; full text remains in `.csv` and `.jsonl`).
- **Journal density at `1366×768`:** **Clean** view fits without truncation; **Detailed** and **Technical** fit without horizontal scrolling by trimming long inner labels until columns are widened.
- **Offline maps and AI classifier:** Launchers enforce `PUMA_MAP_OFFLINE=1` (disabling online map tiles and geocoding). The optional AI interruption classifier defaults to `none` and never invokes ADB or Appium.
- **Simulated locations and emulator cleanup:** `device_location` and `ios_device_location` inject software coordinates rather than physical travel. On Android emulators, `reset_location()` stops the Appium mock-location service but the emulator retains the last spoofed coordinates because it has no physical GPS receiver. When worker cleanup cannot confirm reset, Canvas records `location_reset_confirmed=false` and `residual_location_state_possible=true`.
- **Cross-platform route and camera quirks:** `ios_apple_maps.start_route` accepts integer `speed` (`>= 0`) and rejects `TRANSIT`; `google_maps.get_directions` routes from current device GPS rather than a preceding `search_place` pin. `open_camera` `zoom_amount` is a normalised `0.0–1.0` control-bar fraction rather than optical magnification. `google_camera` `front_camera` is tri-state (`Default (keep current)` leaves the active lens unchanged).
- **Online external routing and lookup services:** Place-query route presets (`start_route_with_queries`, `google_maps.start_route`, `ios_apple_maps.start_route`) depend on OpenStreetMap Nominatim and OSRM (`routing.openstreetmap.de`). Local `.gpx` and explicit waypoint routes operate offline. iOS App Store lookups depend on `itunes.apple.com/lookup`.
- **macOS launcher and setup guide paths:** This repository does not include `docs/IOS_MACOS_SETUP.md`; macOS and iOS guidance lives in [macOS acceptance kit](docs/macos-acceptance-kit.md), [macOS and iOS compatibility sweep](docs/bridge/MAC_IOS_SWEEP.md), [Mac on-site run card](docs/bridge/MAC_ONSITE_RUN_CARD.md), [Drift Mac run card](docs/drift/DRIFT_MAC_RUN_CARD.md), and [Physical acceptance card](docs/parity/PHYSICAL_ACCEPTANCE_CARD.md). `Start-Canvas-Mac.command` currently invokes `scripts/mac_launch_rc4.sh` (which still prints RC4 labels while loading this checkout's `VERSION`).
- **XLSX fallback when `openpyxl` is absent:** `export.py` automatically falls back to `_render_sheets_to_xlsx_xlsxwriter()` using `xlsxwriter` when `openpyxl` is unavailable.
- **Operation CLARITY visual refinements (`0.9.0-rc.6`):** Tighter border radii, unified bottom-right toast notices, resizable Journal Inspector with collapsible Practitioner Review, dark-mode simulated-location panel contrast, and Build device-frame lane headers with **Assign name** are included in `0.9.0-rc.6`. Secondary overlays (such as Hover Peek, Lightbox, and offline Help badges) retain legacy pill radii pending a later sweep. See [CLARITY design and audit](docs/clarity/CLARITY_DESIGN_AND_AUDIT.md).
- **Exported Python source (`.py`):** Canvas exports `.py` plans for inspection only and does not execute them internally.
- **Install isolation:** Each release installs into a fresh empty folder; data directories are bound to one build and mode.
- **Pinned transitive dependencies:** Locked packages retain strict compatibility with `pumapy==7.1.0` (`~=`) bounds. See [Security policy](SECURITY.md) for advisory reachability analysis.

## Resolved in `0.8.0-rc.1` and remaining minor quirks

Resolved in `0.8.0-rc.1`: `maps-calculated-route.yaml` ID collision (`blueprints.py`), Journal `Ctrl+K` / overlay Light-theme sync (`ui/modules/journal-workspace.js`), duplicate Command Palette `ACTIONS` header, explicit dark-theme Blueprint board CSS (`ui/canvas.css`), stale `ui/help.html` Audio & Sound reference, stale `ui/modules/workbench-settings.js` fallback version and 3-workspace label, stale `synthetic_studio.STUDIO_VERSION`, missing `puma_canvas.ecosystem` / `puma_canvas.interop` in `pyproject.toml`, and missing 10 live `puma_canvas/` entries in `Install-PUMA-Canvas-Native.ps1` / `Review-PUMA-Canvas-Install.ps1`.

Remaining non-blocking quirks in `0.8.0-rc.1`:

- **Physical handset acceptance pending:** Live USB/Wireless handset qualification remains gated by the Christmas handset freeze; see [Release-readiness report](docs/RELEASE_READINESS_REPORT_0.8.0_RC1.md).
- **Directory-install `$runtimeFiles` coverage (`Install-PUMA-Canvas-Native.ps1`):** Full non-UI Python coverage relies on installing from a paired archive with `canvas-native-source-manifest-v1`; the fallback `$runtimeFiles` list omits older root `.py` modules (all 10 live `puma_canvas/` ecosystem/interop/engine modules are now synchronized in both installer and review allowlists).
- **Legacy `ui/index.html` and `synthetic-drawer.js`:** `ui/index.html` is unserved; `ui/modules/synthetic-drawer.js` is deprecated (replaced by **Library** > **Datasets & Packs**) though still imported in `ui/canvas.js`.
- **Deferred minor hardening items:** `farm_service.py` `executescript()` inside transactions and 15-minute lease TTL heartbeat (`DEFAULT_LEASE_TTL_SECONDS = 900`), `library_service.py` collection validation/race, asymmetric blueprint export sanitization, silent exception swallowing in `server.py`/`workbench.py`, raw hex token drift in secondary CSS files, and staging-dir atomic rename in `Install-PUMA-Canvas-Native.ps1` (tracked in the release-readiness report).
