# Operation BASTION Gate J physical acceptance card (`0.9.0-rc.7`)

Status: **Pending physical execution** (`preliminary_v1_candidate`). Do not mark `0.9.0-rc.7` as physically accepted or generally available until the applicable rows below are executed on dedicated laboratory hardware and recorded with sanitised evidence.

## Safety rules and scope boundaries

- Use **dedicated laboratory test devices and test accounts only**. Never connect personal handsets or signed-in personal accounts.
- **Zero bulk communications:** never execute `whatsapp.send_broadcast`, bulk messaging, or repeated outreach steps.
- **Zero account-changing runs:** never create, delete, migrate, or alter account credentials, security settings, or storefront billing.
- Keep handset serial numbers, IMEIs, UDIDs, private LAN IP addresses, personal paths, Team IDs, and raw captures out of committed notes. Record pseudonymous labels only (for example `TEST-AND-01` and `TEST-IOS-01`).
- Setup manuals: start with [Set up an iPhone on a Mac](../ios-setup.md) and the full [macOS and physical iPhone setup guide](../IOS_MACOS_SETUP.md) (links also appear in **Help** inside the running app).

## Clean install, side-by-side upgrade, and rollback commands

### Apple Silicon macOS (side-by-side alongside an existing RC4 checkout)

```bash
git clone --branch rc/puma-canvas-0.9.0-rc7 --single-branch https://github.com/DFBlackCat/puma-canvas.git ~/canvas-rc7
```

```bash
cd ~/canvas-rc7 && ln -s ~/canvas-rc2/puma ./puma && ln -s ~/canvas-rc2/.venv ./.venv
```

```bash
bash scripts/mac_launch_rc4.sh --check-only --data-dir ~/canvas-rc7-data
```

```bash
bash scripts/mac_launch_rc4.sh --data-dir ~/canvas-rc7-data
```

When launching via Finder, `Start-Canvas-Mac.command` passes `--data-dir ../canvas-rc7-data` automatically (remediated in Operation KEYSTONE Wave 2) so RC7 remains isolated from earlier profiles. `scripts/mac_launch_rc4.sh` also checks both `venv/bin/python` and `.venv/bin/python` (remediated in Wave 2).

Clean macOS hosts without `~/canvas-rc2` must follow [docs/ios-setup.md](../ios-setup.md) first (Xcode, `uv`-managed CPython `3.12`, pinned `pumapy==7.1.0` at `2692ddc896c624d12ea8f8c877948992375cb877`, Appium, XCUITest, and WDA signing).

### Windows x64 (side-by-side from extracted source archive)

```powershell
Get-FileHash -LiteralPath .\PUMA-Canvas-0.9.0-rc.7-Source-<sha>.zip -Algorithm SHA256
```

```powershell
.\Install-PUMA-Canvas-Native.ps1 -CanvasDir .\PUMA-Canvas-0.9.0-rc.7 -Destination "$env:LOCALAPPDATA\PumaCanvas-0.9.0-rc.7" -Online -ReviewOnly
```

For an offline preflight review instead of `-Online`, supply `-PumaBundle <path>` and `-Wheelhouse <path>`.

```powershell
powershell -NoProfile -File "$env:LOCALAPPDATA\PumaCanvas-0.9.0-rc.7\canvas\Start-PUMA-Canvas.ps1" -DataDir .\canvas-rc7-data -Port 0
```

Do not call `Start-PUMA-Canvas-Native.ps1 -DataDir <dir>` expecting Normal mode: that wrapper defaults to Demo mode unless you pass `-Live` or `-Mode Normal`. For the consolidated Tier 1 to Tier 4 lab runbook and ready-to-import JSON scenarios, see [Physical acceptance pack](../keystone/PHYSICAL_ACCEPTANCE_PACK.md).

### Rollback (both platforms)

Stop the running Canvas server, then relaunch your preserved earlier checkout using its original data directory (`~/canvas-rc4-data` or `.\canvas-rc6-data`). `0.9.0-rc.7` uses an isolated profile directory and never modifies pinned `puma/` or prior databases.

## Preflight checklist

| Check ID | Host | Verification | Expected result | Result |
| --- | --- | --- | --- | --- |
| PF-01 | Both | Confirm `VERSION` reads `0.9.0-rc.7`, `lxml==6.2.1` matches lockfile, and pinned `puma/` commit is `2692ddc896c624d12ea8f8c877948992375cb877` | Exact match; zero edits inside `puma/` | Pending |
| PF-02 | Both | Confirm Appium is listening on `http://127.0.0.1:4723/status` | Reachable JSON status response | Pending |
| PF-03 | Android | Run `adb devices`; confirm `io.appium.settings` is installed and mock-location app is authorised on dedicated test phone | One test phone listed as `device`; screen unlocked; English locale noted | Pending |
| PF-04 | Mac + iOS | Run `bash scripts/mac_launch_rc4.sh --check-only --data-dir ~/canvas-rc7-data`; confirm dedicated iPhone appears under `Devices` (not `Devices Offline` or `Simulators`) with Developer Mode and UI Automation turned on | Preflight passes with zero blockers; isolated RC7 data directory active | Pending |
| PF-05 | Mixed | Verify missing `adb` on an iOS-only Mac never blocks iPhone discovery or Safari execution; verify mixed Android + iOS session keeps distinct device aliases and versions | Clean separation with no cross-platform blocker | Pending |

## Risk-ranked execution sequence

### Tier 1: Core execution, Safari, Maps recovery, policies, and camera zoom

| Test ID | Target | Procedure | Pass criteria | Result |
| --- | --- | --- | --- | --- |
| T1-01 | Mac + iOS | Run `ios_safari.visit_url_new_tab` against a controlled test URL with a unique marker (reviewing exploratory version-drift prompt once if iOS OS-derived version differs from `26.2`) | Safari opens target URL; Journal records `device_os_version` with blank `android_release` and explicit version decision | Pending |
| T1-02 | Mac + iOS | Run Apple Maps `search_place` (`Enderby`) then `get_directions` (`Warwick`) in **Assisted** mode; if `SearchCell` fails, inspect the Focal Recovery Panel, switch to **Journal** to confirm the **Return to intervention** banner, test **Assisted retry** preview or **Manual substitution**, and verify **Strict** fails fast and **Best effort** skips eligible missing-element failure while blocking uncertain effects | Recovery panel displays `App: Apple Maps`, balanced XPath under disclosure, single-use token, linked immutable Journal entries, and zero duplicate dispatch | Pending |
| T1-03 | Android | Run `google_camera.take_picture` with `front_camera` set to `Default (keep current)` from front lens, then repeat from rear lens | Active lens does not unexpectedly flip; omitted default leaves lens unchanged | Pending |
| T1-04 | Android | Inspect and run `open_camera.take_picture` with `zoom_amount` slider at `0.0`, `0.5`, and `1.0` | Slider displays normalised `0.0 to 1.0` control-bar fraction label and **Reset** button; instruction summary reflects supplied zoom | Pending |
| T1-05 | Both | Validate (do not dispatch) `snapchat.send_snap` with `{}` and `ios_apple_maps.start_route` with `transport_type=TRANSIT` and `speed=30.5` | Blocked in preflight validation before any Appium launch | Pending |

### Tier 2: Simulated routes, speed changes, cleanup, and OBSERVER Case 12

All Tier 2 route tests inject software coordinates and **must never be reported as physical travel**.

| Test ID | Target | Procedure | Pass criteria | Result |
| --- | --- | --- | --- | --- |
| T2-01 | Android | Run `preset-route-gpx-android` using a local synthetic `.gpx` track (`speed=30`, update to `50`, wait, stop with `reset_location=true`) | Works offline; persistent worker survives across steps; `Simulated location (not physical travel)` logged; mock location reset confirmed | Pending |
| T2-02 | Android | Run `preset-route-google-maps-android` (`CAR`, `speed=30`, update to `50`, wait, stop) | Online OSM Nominatim/OSRM route runs inside one persistent worker; `google_maps.stop_route` exits navigation and stops `LocationService` | Pending |
| T2-03 | Mac + iOS | Run `preset-route-apple-maps-ios` (`CAR`, integer `speed=30`, update to `50`, wait, stop) on a **physical iPhone** (not simulator) | Persistent worker keeps route alive; `stop_route` ends navigation (note upstream `stop_route()` has no `reset_location` parameter; confirm residual warning) | Pending |
| T2-04 | Android or iOS | Start a simulated route preset and select **Stop** mid-route | Worker terminates cleanly; if reset is unconfirmed, `location_cleanup.json`, Journal, and exports set `residual_location_state_possible=true` | Pending |
| T2-05 | Both | Execute **OBSERVER Case 12**: record one unsolicited external observation (such as a carrier SMS prompt) during an active scenario run, review its disposition in Journal, and verify it stays distinct from automated actions | Observation persists append-only with `truth_domain=observed`, `is_unsolicited=true`, and exports cleanly across CSV, HTML, and JSON-LD | Pending |

### Tier 3: Mixed dependencies and Excel-free exports

| Test ID | Target | Procedure | Pass criteria | Result |
| --- | --- | --- | --- | --- |
| T3-01 | Both | Trigger a `skip_with_dependents` or **Best effort** skip on a prerequisite step with both a downstream dependent step and an independent sibling step | Prerequisite marked skipped (`operator_skipped` or `best_effort_skipped`), dependent marked `dependency_skipped` without running, independent sibling completes once | Pending |
| T3-02 | macOS Safari & Numbers | From **Journal > Export Hub** on macOS, confirm **HTML report (Safari / Print PDF)** and **CSV for Numbers (.csv)** default to selected; open `gtd-dossier.html` offline in Safari, print preview A4 landscape, open CSV in Numbers with leading zeros as text, and inspect `gtd-provenance.jsonld` and `interventions.csv` | Self-contained offline HTML (zero JS/external assets) renders cleanly; print banner hides in print preview; redaction hides paths, serials, UUIDs, LAN IPv4s, IMEIs, and emails | Pending |
| T3-03 | Both | Run `check_package.py <package.zip>` on exported evidence archive | Exits `0` with verified `SHA256SUMS.txt` | Pending |

## Stop conditions and evidence to retain

Stop immediately and retain sanitised logs if any run shows: wrong-target dispatch, duplicate physical action after pause/reload/restart, automatic replay of an uncertain outcome, false success on a skipped or failed step, or leaked unredacted credentials/UDIDs/LAN IPs in exports.

Retain locally: sanitised `gtd-dossier.html`, `SHA256SUMS.txt`, manifest JSON, `location_cleanup.json` (for route runs), and redacted screenshots. Never commit raw captures, UDIDs, Team IDs, serial numbers, or personal messages.

## Gate J decision record

| Field | Value |
| --- | --- |
| Candidate version | `0.9.0-rc.7` (`preliminary_v1_candidate`) |
| Android test device alias | Pending |
| Mac host and iPhone test alias | Pending |
| Residual location state confirmed cleared | Pending |
| Safari / Numbers manual check recorded | Pending |
| Gate J outcome (`pass_scoped`, `partial_pending`, `fail_blocker`) | Pending |
| Operator notes (sanitised) | None |
