# Physical acceptance pack (`0.9.0-rc.7`)

Status: **`PENDING` (physical acceptance has NOT been run).** Do not mark `0.9.0-rc.7` physically accepted or generally available until all applicable tiers below pass on dedicated laboratory hardware with sanitised evidence.

Related documents: [Physical acceptance card](../parity/PHYSICAL_ACCEPTANCE_CARD.md), [iOS setup quick guide](../ios-setup.md), [macOS and physical iPhone setup](../IOS_MACOS_SETUP.md), [Native Windows installation](../CANVAS_NATIVE_INSTALL.md), and [Final release assurance](FINAL_RELEASE_ASSURANCE.md).

## 1. Ready-to-import acceptance scenario JSONs

All four scenarios reside in `docs/keystone/acceptance_scenarios/`, conform to `puma-scenario-v1`, use RFC 2606 `https://example.test/...` witness URLs and synthetic placeholders (`TEST-AND-01`, `TEST-IOS-01`), and contain zero real device IDs, LAN IP addresses, or credentials.

| Tier | Scenario JSON | Platform | Purpose | Linked card IDs |
| --- | --- | --- | --- | --- |
| Tier 1 | [`tier1_android_baseline.json`](acceptance_scenarios/tier1_android_baseline.json) | Android | Read-only Settings (`get_brightness`, `get_screen_timeout`), Chrome new tab and bookmark, Open Camera `0.5` zoom, Google Camera omitted `front_camera` default | `T1-03`, `T1-04` |
| Tier 2 | [`tier2_ios_safari_maps_drift.json`](acceptance_scenarios/tier2_ios_safari_maps_drift.json) | Apple Silicon Mac + iPhone | iOS Settings Auto-Lock, Safari new tab, Apple Maps `search_place` (`Enderby`) versus `get_directions` (`Warwick`, current GPS), simulated `start_route` (integer `speed=30`, `CAR`) and `stop_route` cleanup | `T1-01`, `T1-02`, `T2-03` |
| Tier 3 | [`tier3_intervention_recovery.json`](acceptance_scenarios/tier3_intervention_recovery.json) | Android (rebindable) | `on_failure="continue"` and outgoing `on_failure` fallback edge, prerequisite-to-dependent chain for blast-radius skip, independent sibling branch | `T1-02`, `T3-01` |
| Tier 4 | [`tier4_mixed_observer_export.json`](acceptance_scenarios/tier4_mixed_observer_export.json) | Mixed Android + iOS | Two-lane workflow with simulated location set/reset for OBSERVER Case 12 environmental observations and Journal export parity checks | `T2-05`, `T3-02`, `T3-03` |

### Programmatic validation summary (offline verified)

Executed with `require_live_devices=False` against an isolated temporary `wb.DATA` (removed immediately after validation) and synthetic placeholder device entries (`TEST-AND-01`, `TEST-IOS-01`):

- **Staged catalogue (`pumapy==7.1.0`):** `4/4` scenarios returned `valid=True`, `logical_valid=True`, **`0` semantic errors**, **`0` configuration errors**, and **`0` operational errors**. Expected warnings are limited to un-scanned placeholder Android packages (`tier1`: 4 operational; `tier3`: 1 semantic multi-root note + 3 operational), Windows host iOS execution notice and missing version readings (`tier2`: 1 semantic `stop_route` StateGraph note + 4 operational), and driver location StateGraph notices (`tier4`: 5 semantic + 7 operational).
- **Offline empty catalogue (no `puma/` directory):** `normalize_scenario()` passed cleanly on `4/4` scenarios with `0` configuration errors and `0` operational errors; `validate_scenario()` reported the expected semantic error `"Application '<app>' is not in the local PUMA integration registry."` for each node because no `puma/` checkout is attached.

Note on Tier 3 `manual_checkpoint`: `validator.py` holds any automated scenario containing `action_id == "manual_checkpoint"` with `MANUAL_RUN_BLOCKED`. Exercise manual substitution inside an Assisted recovery pause, or author a separate boundary-paused manual plan when testing planned checkpoints.

## 2. Safety rules

- Dedicated laboratory devices and test accounts only; zero personal devices or personal accounts.
- Zero bulk messaging or account-changing actions.
- Rebind `TEST-AND-01` and `TEST-IOS-01` to laboratory aliases after import; never commit raw serials, UDIDs, IMEIs, Team IDs, LAN IP addresses, or unredacted screenshots.
- Every route or `set_location` step injects software coordinates and **must never** be reported as physical travel (`Simulated location (not physical travel)`, `physical_travel_claim: false`).

## 3. Verified preflight and launch commands

### Windows x64

```powershell
Get-FileHash -LiteralPath .\PUMA-Canvas-0.9.0-rc.7-Source-<sha>.zip -Algorithm SHA256
.\Install-PUMA-Canvas-Native.ps1 -CanvasDir .\PUMA-Canvas-0.9.0-rc.7 -Destination "$env:LOCALAPPDATA\PumaCanvas-0.9.0-rc.7" -Online -ReviewOnly
```

For offline review, omit `-Online` and pass `-PumaBundle <path>` and `-Wheelhouse <path>`. Verify Android and Appium before launch:

```powershell
adb devices
curl.exe -fsS http://127.0.0.1:4723/status
powershell -NoProfile -File "$env:LOCALAPPDATA\PumaCanvas-0.9.0-rc.7\canvas\Start-PUMA-Canvas.ps1" -DataDir .\canvas-rc7-data -Port 0
```

Do not invoke `Start-PUMA-Canvas-Native.ps1 -DataDir <dir>` expecting Normal mode: pass `-Live` or `-Mode Normal`, or call `Start-PUMA-Canvas.ps1` directly as shown above.

### Apple Silicon macOS (with USB-connected laboratory iPhone)

```sh
shasum -a 256 -c PUMA-Canvas-0.9.0-rc.7-Source-<sha>.zip.sha256
ditto -x -k PUMA-Canvas-0.9.0-rc.7-Source-<sha>.zip ~/canvas-rc7
git clone https://github.com/NetherlandsForensicInstitute/puma.git <your-root>/puma
git -C <your-root>/puma checkout 2692ddc896c624d12ea8f8c877948992375cb877
cd ~/canvas-rc7
bash scripts/mac_launch_rc4.sh --check-only --research-root <your-root> --data-dir ~/canvas-rc7-data
bash scripts/mac_launch_rc4.sh --research-root <your-root> --data-dir ~/canvas-rc7-data --port 0
```

Finder launches via `Start-Canvas-Mac.command` pass `--data-dir ../canvas-rc7-data` automatically (Wave 2), and `scripts/mac_launch_rc4.sh` checks both `venv/bin/python` and `.venv/bin/python` (Wave 2). For CLI diagnostics without `adb`:

```sh
.venv/bin/python -m puma_canvas.cli doctor --full --platform ios
puma-canvas ios-smoke --udid <DEVICE_UDID> --output <dir>
```

## 4. Tier-by-tier execution protocol and pass/fail criteria

| Tier | Policy to select | Expected behaviour and pass criteria | Fail / stop triggers | Status |
| --- | --- | --- | --- | --- |
| Tier 1 (Android) | `strict` | Settings return values read-only; Chrome opens witness URL and bookmarks tab 1; Open Camera uses `0.5` zoom; Google Camera preserves active lens when `front_camera` is omitted. | Wrong-target dispatch, unexpected lens flip, duplicate action, false `completed` status | `PENDING` |
| Tier 2 (iOS) | `assisted` | OS-derived version-drift prompt displays clearly before Appium launch; Safari opens URL with `device_os_version` and blank `android_release`; `get_directions` routes from current GPS (not `Enderby`); any `SearchCell` error fails fast and opens Focal Recovery Panel; `start_route` enforces integer `speed=30` and `stop_route` records residual location warning. | Simulator accepted as physical iPhone, stale approval reused after version change, duplicate retry on uncertain effect | `PENDING` |
| Tier 3 (Recovery) | `assisted`, then duplicate without fallback for `best_effort` | With fallback edge: `on_failure` branch fires on eligible non-safety failure while hard safety blockers halt first (Rule 1). Without fallback edge: `assisted` pauses with **Return to intervention** banner in Journal; `best_effort` skips eligible failure, cascades `dependency_skipped`, and completes independent Chrome sibling. | Fallback edge bypasses `uncertain_physical_effect` or `version_drift_blocker`; missing Journal provenance; sibling branch falsely skipped | `PENDING` |
| Tier 4 (Mixed + OBSERVER + Export) | `assisted` | Android and iOS lanes stay strictly separated by alias and OS field; simulated coordinates label `Simulated location (not physical travel)`; unsolicited observation logs cleanly (`is_unsolicited=true`); Safari opens `gtd-dossier.html` offline (zero JS/external assets) and Numbers opens `.csv`; `check_package.py <package.zip>` exits `0`. | Cross-platform leakage, unredacted path/UDID/LAN IP in exports, broken `SHA256SUMS.txt` | `PENDING` |

## 5. Evidence capture checklist

Retain locally inside an access-controlled laboratory folder (never commit raw files):

- [ ] Preflight output from `mac_launch_rc4.sh --check-only` or Windows `Install-PUMA-Canvas-Native.ps1 -ReviewOnly`
- [ ] Sanitised `gtd-dossier.html` and print-preview PDF check (A4 landscape, print banner hidden)
- [ ] `manifest.json`, `gtd-provenance.jsonld` (verifying 11 canonical intervention properties and `prov:wasInformedBy`), and `interventions.csv`
- [ ] `location_cleanup.json` for every Tier 2 and Tier 4 simulated-location run
- [ ] `check_package.py <package.zip>` exit code `0` transcript and `SHA256SUMS.txt`
- [ ] Redacted screenshots confirming `Simulated location (not physical travel)` and no leaked serials, UDIDs, Team IDs, or LAN IPs
- [ ] Signed Gate J decision record in [Physical acceptance card](../parity/PHYSICAL_ACCEPTANCE_CARD.md)

## 6. Side-by-side rollback and cleanup

1. Stop the running Canvas server cleanly (`Ctrl+C`) and verify no lingering simulated-location service remains on test phones (`location_cleanup.json` plus manual Maps/Settings check).
2. Remove disposable exported scratch packages once retained in the laboratory archive.
3. To roll back to an earlier release, launch the preserved previous checkout against its untouched profile directory (`~/canvas-rc4-data` or `.\canvas-rc6-data`). `0.9.0-rc.7` never writes into earlier data directories or pinned `puma/`.
