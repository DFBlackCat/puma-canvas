# Platform support and known limitations

This page records the verified platform scope, upstream runtime constraints, gated paths, and documented code quirks of PUMA Canvas `0.8.0-beta.7` (pinned to NFI PUMA `7.1.0`).

## Platform support

| Platform / target | Status | Notes |
| --- | --- | --- |
| Windows x64 + authoring, Library, Journal, Demo mode | Supported | Isolated Python `3.12` environment, online or air-gapped installation |
| Windows x64 + physical Android (USB or Wireless ADB) | Supported via gated paths | Unscoped default transport fails closed (`physical_transport_qualified: false`). Live runs use Quick Run (pledged device + sealed dispatch) or optional strict reviewed bench profiles |
| Windows x64 + Android Virtual Devices (AVDs) | Supported | Requires Android SDK `emulator`, `avdmanager`, and `sdkmanager`; protects `Medium_Phone_API_35` |
| Concurrent multi-phone orchestration | Authorable; pending formal qualification | Wave scheduler and **Phone lanes** support multi-phone plans; simultaneous handset runs are not formally qualified in this build |
| Physical Android `whatsapp_business` (`33` actions) | Not supported | Uses deprecated legacy Appium implementation in NFI PUMA `7.1.0` (`executable_on_host: false`) |
| Physical iOS (`10` apps, `102` actions) | Planning and export only | Execution requires macOS, Xcode, and WebDriverAgent (`executable_on_host: false` on Windows) |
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
- **Exported Python source (`.py`):** Canvas exports `.py` plans for inspection only and does not execute them internally.
- **Install isolation:** Each release installs into a fresh empty folder; data directories are bound to one build and mode.
- **Pinned transitive dependencies:** Locked packages retain strict compatibility with `pumapy==7.1.0` (`~=`) bounds. See [Security policy](SECURITY.md) for advisory reachability analysis.

## Documented `0.8.0-beta.7` code quirks

The following minor defects exist in the `0.8.0-beta.7` codebase and are documented here without altering application code:

- **Blueprint ID collision (`blueprints.py:702-720`):** `maps-calculated-route.yaml` seeds whenever `"google_maps" in defs` without verifying that `calculate_route` exists. On NFI PUMA `7.1.0` (which has no `calculate_route`), both `maps-calculated-route.yaml` and `maps-route.yaml` emit ID `bp-builtin-maps-route`.
- **Device Manager live-theme sync (`ui/modules/farm-workspace.js`):** Switching between Light and Dark mode updates Home, Library, Build, and Journal immediately, but Device Manager updates `data-farm-theme` only when re-rendered.
- **Stale Help Guide audio reference (`ui/help.html:1330`):** Directs readers to a top-right **Sound** button that moved to **Settings** > **Audio & sound**.
- **Stale Settings fallback text (`ui/modules/workbench-settings.js`):** Theme helper text mentions only Build, Journal, and Farm (omitting Home and Library), and the version fallback string reads `"0.6.0-beta.1"` when server version metadata is absent.
- **Stale component version constant (`puma_canvas/synthetic_studio.py:70`):** `STUDIO_VERSION` reports `"0.8.0-b4"` instead of `"0.8.0-beta.7"`.
- **Directory-install `$runtimeFiles` coverage (`Install-PUMA-Canvas-Native.ps1`):** Full non-UI Python coverage relies on installing from a paired archive with `canvas-native-source-manifest-v1`; the fallback `$runtimeFiles` list omits 30 of the 34 root `.py` modules.
- **Legacy `ui/index.html` and `synthetic-drawer.js`:** `ui/index.html` is unserved; `ui/modules/synthetic-drawer.js` is deprecated (replaced by **Library** > **Datasets & Packs**) though still imported in `ui/canvas.js`.
