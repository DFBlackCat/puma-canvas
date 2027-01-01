# Practitioner parity summary (`0.9.0-rc.5`)

This single-page guide answers one question: **what can a practitioner do in native `pumapy==7.1.0` that they still cannot do in PUMA Canvas?**

Status: local release candidate `0.9.0-rc.5` (`preliminary_v1_candidate`), pinned to `NetherlandsForensicInstitute/puma` commit `2692ddc896c624d12ea8f8c877948992375cb877` (94 `.py` files, byte-identical to installed `pumapy==7.1.0`, 545 live `inspect.signature` checks with zero mismatches). Physical acceptance on dedicated Apple Silicon Mac, iPhone, and Android hardware remains pending under Gate J; see [Physical acceptance card](PHYSICAL_ACCEPTANCE_CARD.md).

## Current eligible parity status

| Category | Raw operations | Eligible operations | Covered in `0.9.0-rc.5` | Unresolved |
| --- | ---: | ---: | ---: | ---: |
| Android app actions and verification predicates | 256 | 96 | 96 | 0 |
| iOS app actions, public methods, and verification predicates | 206 | 102 | 102 | 0 |
| Shared `PumaDriver` location and route methods | 46 | 9 | 9 | 0 |
| Shared non-driver framework helpers | 70 | 0 | 0 | 0 |
| **Total** | **578** | **207** | **207** | **0** |

The remaining 371 raw operations break down into 21 mapped constructor options (`covered`), 35 aliases plus four private backing wrappers (`alias_traced`), 50 deprecated legacy operations (`deferred_legacy`), 63 low-level driver plumbing methods (`internal_non_user_facing`), 195 framework-internal helpers (`internal_non_user_facing`), and three developer/template helpers (`internal_non_user_facing`). Machine-readable source: [PUMAPY_API_INVENTORY.json](PUMAPY_API_INVENTORY.json).

## What remains outside Canvas in `0.9.0-rc.5`

1. **Legacy `whatsapp_business` Android automation (33 methods plus constructor):** Upstream marks `WhatsappBusinessActions` and `WhatsAppCommon` deprecated since PUMA `3.0.0` because they do not use `StateGraph`. Canvas keeps them explicitly as `inventory_only` (`executable_on_host: false`).
2. **Custom Python driver scripting and low-level plumbing (261 internal operations):** Practitioners cannot write arbitrary `PumaDriver`, `AndroidPumaDriver`, or `IOSPumaDriver` calls (63 plumbing methods such as raw clicks, keycodes, XPath queries, and recording hooks), call internal `StateGraph`, `RouteSimulator`, OCR, or locator helpers (195 internals), or run developer debugging helpers (three methods). Canvas exports `.py` plans for inspection only and does not execute exported Python inside Canvas.
3. **Physical iOS execution from Windows x64:** Windows hosts can author, validate, and export iOS workflows, and all 111 rows of [`docs/bridge/IOS_ACTION_MATRIX.csv`](../bridge/IOS_ACTION_MATRIX.csv) pass inert-double dispatch (`ok_inert_double`), including the eight newly exposed public methods and nine `ios_device_location` methods. Actually driving an iPhone still requires Apple Silicon macOS, Xcode, WebDriverAgent, and Appium (`physically_observed: false` on all 111 rows pending Gate J).
4. **Unverified upstream changes beyond `pumapy==7.1.0`:** Canvas remains pinned to official NFI release `7.1.0`. A separate non-upstream local research clone containing `files_by_google` is excluded from this parity claim; see [Upstream release delta](UPSTREAM_RELEASE_DELTA.md).
5. **Upstream `pumapy==7.1.0` behavioural limits (same in native Python and Canvas):**
   - `ios_apple_maps.start_route` accepts integer speeds (`>= 0`) only and rejects `TRANSIT`.
   - `google_maps.get_directions` and `ios_apple_maps.get_directions` route from the device's current GPS position, not from an earlier `search_place` pin.
   - Place-query routes (`start_route_with_queries`, `google_maps.start_route`, `ios_apple_maps.start_route`) require online OpenStreetMap Nominatim and OSRM (`routing.openstreetmap.de`). Local `.gpx` and explicit waypoint routes run offline.
   - On Android emulators, `reset_location()` stops the Appium mock-location service, but the emulator retains the last injected coordinates because it has no physical GPS hardware.
   - Six `ios_messages` group actions carry upstream `TODO: not verified on a device yet` caveats.
   - Google Maps `en-GB` uses `Cycling mode` rather than US `Bicycling mode` (upstream [PR #362](https://github.com/NetherlandsForensicInstitute/puma/pull/362)); Android Settings targets Pixel Android 16 in English; Telegram `send_media_from_gallery` falls back to unreliable OCR when `folder` is a string; Slack collection can miss messages taller than roughly 70% of viewport height; App Store lookup uses `itunes.apple.com/lookup`.
6. **Canvas safety and evidence gates (intentional):** Unscoped physical transport fails closed (live runs use Quick Run or strict reviewed bench profiles); plain `X.Y.Z` (`offline_v1`) builds disable Normal mode; post-activity steps do not auto-retry; simulated-location actions always emit `Simulated location (not physical travel)` (`physical_travel_claim: false`) and warn `residual_location_state_possible` whenever reset is unconfirmed; and `AppendOnlyLedger` has no off-host anchor.

## Closed in `0.9.0-rc.5`

- Exposed all eight previously omitted undecorated iOS public methods (`ios_app_store.uninstall_app`, `ios_apple_maps.end_navigation`, `start_route`, `stop_route`, `ios_whatsapp.answer_call`, `decline_call`, `group_exists`, and `in_connected_call`) and all nine shared `PumaDriver` location and route methods (`device_location` on Android, `ios_device_location` on iOS).
- Added the scoped persistent per-device session worker (`puma_canvas/engine/persistent_session_worker.py`), five inspectable visible-step workflow presets (`puma_canvas/parity/presets.py`), hardened parameter contracts (see [Application compatibility](../application-compatibility.md)), collapsible **More options** drawer, 20 **Next steps** follow-on chips, `OpenCamera` normalised `0.0 to 1.0` control-bar zoom slider, tri-state `GoogleCamera` `front_camera`, simulated-location provenance in Journal and exports, and `xlsxwriter` XLSX fallback when `openpyxl` is absent.
- Note on macOS setup guides: see [macOS and physical iPhone setup](../IOS_MACOS_SETUP.md) and the concise [iOS setup quick guide](../ios-setup.md), alongside [macOS acceptance kit](../macos-acceptance-kit.md), [Mac on-site run card](../bridge/MAC_ONSITE_RUN_CARD.md), [Drift Mac run card](../drift/DRIFT_MAC_RUN_CARD.md), and [Physical acceptance card](PHYSICAL_ACCEPTANCE_CARD.md). `Start-Canvas-Mac.command` delegates to `scripts/mac_launch_rc4.sh` (which loads this checkout's `VERSION`, checks the pinned `puma/` commit, and under Operation KEYSTONE Wave 2 receives `--data-dir ../canvas-rc7-data`).
