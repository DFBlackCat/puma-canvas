# Operation PARITY Gate J physical acceptance card (`0.9.0-rc.5`)

Status: **Pending physical execution** (`preliminary_v1_candidate`). Do not mark `0.9.0-rc.5` as physically accepted or generally available until the applicable rows below are executed on dedicated test hardware and recorded with sanitised evidence.

## Safety rules and scope boundaries

- Use **dedicated laboratory test devices and test accounts only**. Do not connect personal phones or signed-in personal accounts.
- **Zero bulk communications:** do not execute `whatsapp.send_broadcast`, bulk messaging, or repeated outreach steps.
- **Zero account-changing runs:** do not create, delete, migrate, or alter account credentials, security settings, or storefront billing.
- Keep handset serial numbers, IMEIs, UDIDs, private LAN IP addresses, personal paths, Team IDs, and raw captures out of committed notes. Record pseudonymous labels only (for example `TEST-AND-01` and `TEST-IOS-01`).
- Use `Start-Canvas-Mac.command` on Apple Silicon macOS (note: it currently calls `scripts/mac_launch_rc4.sh`, which displays RC4 launcher labels while checking the pinned `puma/` commit, isolating data, and launching this checkout's `0.9.0-rc.5` `VERSION`). No `docs/IOS_MACOS_SETUP.md` exists in this repository; refer to [macOS acceptance kit](../macos-acceptance-kit.md) and [Mac on-site run card](../bridge/MAC_ONSITE_RUN_CARD.md) for host setup.

## Preflight checklist

| Check ID | Host | Verification | Expected result | Result |
| --- | --- | --- | --- | --- |
| PF-01 | Both | Confirm `VERSION` reads `0.9.0-rc.5` and pinned `puma/` commit is `2692ddc896c624d12ea8f8c877948992375cb877` | Exact match; zero edits inside `puma/` | Pending |
| PF-02 | Both | Confirm Appium is listening on `http://127.0.0.1:4723/status` | Reachable JSON status response | Pending |
| PF-03 | Android | Run `adb devices`; confirm `io.appium.settings` is installed and mock-location app is authorised on dedicated test phone | One test phone listed as `device`; screen unlocked; English locale noted | Pending |
| PF-04 | Mac + iOS | Run `bash scripts/mac_launch_rc4.sh --check-only --data-dir ../canvas-rc5-data`; confirm dedicated iPhone is trusted with Developer Mode and UI Automation turned on | Preflight passes with zero blockers; explicit isolated RC5 data directory active (launcher defaults to `../canvas-rc4-data` if `--data-dir` is omitted) | Pending |
| PF-05 | Both | Record installed app versions for targeted apps and keep `location_cleanup.json` / exported bundles local until sanitised | Baseline versions logged | Pending |

## Risk-ranked execution sequence

### Tier 1: Low risk (read-only, UI contract, and local non-sharing actions)

| Test ID | Target | Procedure | Pass criteria | Result |
| --- | --- | --- | --- | --- |
| T1-01 | UI (both) | Open **Build**, select an action card, open **More options**, and inspect **Next steps** chips | Secondary optional parameters collapse cleanly with accurate set-count badge; **Next steps** chips insert valid linked follow-on actions | Pending |
| T1-02 | Android | Run `google_camera.take_picture` with `front_camera` set to `Default (keep current)` from front lens, then repeat from rear lens | Active lens does not unexpectedly flip; omitted default leaves lens unchanged | Pending |
| T1-03 | Android | Inspect and run `open_camera.take_picture` with `zoom_amount` slider at `0.0`, `0.5`, and `1.0` | Slider displays normalised `0.0–1.0` control-bar fraction label and **Reset** button; instruction summary reflects supplied zoom | Pending |
| T1-04 | Android | Validate (do not dispatch) `snapchat.send_snap` with `{}` and with both `my_story=true` and `public_story=true` | Blocked in preflight validation with clear error before any Appium launch | Pending |
| T1-05 | iOS | Validate (do not dispatch) `ios_apple_maps.start_route` with `transport_type=TRANSIT` and with `speed=30.5` | Blocked in preflight validation (`TRANSIT` excluded; integer speed required) | Pending |
| T1-06 | Mac + iOS | Run `ios_safari.visit_url_new_tab` against a loopback or `https://example.test` controlled page (or `ios-smoke` helper) | Succeeds on dedicated iPhone; Journal shows `device_os_version` with blank `android_release` | Pending |

### Tier 2: Medium risk (simulated location, persistent worker lifecycle, and cleanup)

All Tier 2 tests inject software coordinates and **must never be reported as physical travel**.

| Test ID | Target | Procedure | Pass criteria | Result |
| --- | --- | --- | --- | --- |
| T2-01 | Android | Run `device_location.set_location` (synthetic coordinate) followed by `device_location.reset_location` in one scenario | Both steps execute inside one persistent worker; Journal labels entry `Simulated location (not physical travel)`; `location_cleanup.json` records outcome honestly | Pending |
| T2-02 | Android | Run `preset-route-gpx-android` using a local synthetic `.gpx` track (`speed=30`, update to `50`, stop with `reset_location=true`) | Works offline; `RouteSimulator` survives across steps; stop step runs on `always` edge; verify mock location cleared on handset (note emulator retention if tested on AVD) | Pending |
| T2-03 | Android | Run `preset-route-google-maps-android` (`CAR`, `speed=30`, update to `50`, wait, stop) | Requires online OSM Nominatim and OSRM; persistent worker keeps route alive across steps; `google_maps.stop_route` exits navigation and stops `LocationService` | Pending |
| T2-04 | Android | Run `preset-maps-search-then-directions-android` (`search_place` then `get_directions`) | Confirms directions origin is current device GPS, not the prior `search_place` pin; `simulated_location` stays `false` | Pending |
| T2-05 | Mac + iOS | Run `preset-route-apple-maps-ios` (`CAR`, integer `speed=30`, update to `50`, wait, stop) on a **physical iPhone** (not simulator) | All four visible steps run in one persistent worker; `ios_apple_maps.stop_route` ends navigation and calls `mobile: resetSimulatedLocation`; verify normal location returns | Pending |
| T2-06 | Android or iOS | Start a simulated route preset and intentionally select **Stop** mid-route | Owned worker PID terminates cleanly; if cleanup is unconfirmed, `location_cleanup.json`, Journal, and exports explicitly record `location_reset_confirmed=false` and `residual_location_state_possible=true`; reset device location manually afterwards | Pending |

### Tier 3: Higher risk (optional, strictly isolated test accounts only)

Skip any Tier 3 row and record `Not run (unscoped)` unless dedicated isolated test accounts or disposable free apps are explicitly authorised.

| Test ID | Target | Procedure | Pass criteria | Result |
| --- | --- | --- | --- | --- |
| T3-01 | Mac + iOS | Single call-state verification across two dedicated test WhatsApp accounts (`start_voice_call`, `in_connected_call`, `answer_call` or `decline_call`, `end_voice_call`, `group_exists` read-only check) | No personal contacts contacted; call terminates cleanly; results recorded accurately | Pending |
| T3-02 | Mac + iOS | `ios_app_store.uninstall_app` strictly on one disposable, non-account-critical test app | Appium removes only the nominated disposable app without altering Apple Account state | Pending |

**Explicitly excluded from Gate J:** `whatsapp_business` (deprecated legacy API), `whatsapp.send_broadcast` and any bulk messaging, account creation/deletion, password or payment edits, and the six upstream `TODO` `ios_messages` group actions unless separately scoped.

## Journal, export, and package verification

| Check ID | Procedure | Pass criteria | Result |
| --- | --- | --- | --- |
| EX-01 | Export a Tier 2 run as `.zip`, `.csv`, `.xlsx`, and `gtd-dossier.html` | CSV contains `Simulated Location`, `Simulated Location Label`, `Residual Location State Possible`, and `Location Provenance`; HTML dossier displays simulated-location banner and any residual warning | Pending |
| EX-02 | Verify `.xlsx` export succeeds when `openpyxl` is unavailable (optional isolated environment test with `xlsxwriter` present) | `_render_sheets_to_xlsx_xlsxwriter()` generates a valid multi-sheet workbook | Pending |
| EX-03 | Run `check_package.py <package.zip>` on the exported archive | Exits `0` with verified `SHA256SUMS.txt` | Pending |

## Gate J decision record

| Field | Value |
| --- | --- |
| Candidate version | `0.9.0-rc.5` (`preliminary_v1_candidate`) |
| Android test device alias | Pending |
| Mac host and iPhone test alias | Pending |
| Residual location state confirmed cleared | Pending |
| Gate J outcome (`pass_scoped`, `partial_pending`, `fail_blocker`) | Pending |
| Operator notes (sanitised) | None |
