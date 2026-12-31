# Operation BRIDGE v2 test evidence index (`0.9.0-rc.3`)

This index records exact baseline, reproduction, operator-observation, and Wave 1 through Wave 4 verification entries for PUMA Canvas `0.9.0-rc.3` (branch `feat/bridge-0.9.0-rc3`). Every automated run used `PUMA_MAP_OFFLINE=1`, `PUMA_RUN_PHYSICAL_ACCEPTANCE=0`, temporary data directories, and synthetic identifiers only.

## RC2 baseline (`33064419a6ea1ed4f1fe92b431f73450a4a84906`)

| Suite or check | Environment | Exact outcome | Notes |
| --- | --- | --- | --- |
| Full RC2 unit discovery (`python -m unittest discover -s tests -p "test_*.py"`) | Windows Python `3.12` | `683` ran, `680` passed, `3` skipped, `0` failed, `0` errors (`216.827s`) | The three skips were caused by Windows symlink-creation privilege restrictions |

## Unmodified RC2 `BR-01` failing reproduction trace

Running `tests/test_bridge_rc2_repro.py` against unmodified RC2 (`33064419a6ea1ed4f1fe92b431f73450a4a84906`) reproduced all three primary iOS gaps (`FAILED (failures=2, errors=1)`):

```text
FAILED (failures=2, errors=1)
- test_br01_discover_devices_must_find_connected_iphone_without_adb:
  ERROR: FileNotFoundError: adb not installed
- test_br01_macos_ios_maps_not_blocked_by_unconditional_windows_message:
  FAIL: assertion failure ('require a macOS host' present in validation errors)
- test_br01_manual_ios_registration_must_not_fabricate_last_seen:
  FAIL: AssertionError: '2026-12-31T09:19:07.654+00:00' != ''
```

## Separate operator observations (not automated tests)

| Date | Surface | Action | Scope and limitations | Matrix impact |
| --- | --- | --- | --- | --- |
| 31 December 2026 | Standalone command-line interface (CLI) only | `ios_safari.visit_url_new_tab` | Operator CLI observation only; **not** Canvas User Interface (UI) acceptance and **not** part of any automated test suite | Recorded in `prior_operator_cli_observation`; `physically_observed` remains `false` for all 94 rows |

## Wave 1, Wave 1.5, and Wave 2 automated test suites

All suites below run offline with synthetic identifiers and inert or controlled test doubles. No physical handset or Android Debug Bridge (ADB) command is invoked.

| Wave | Test module | Exact command | Scope verified | Status |
| --- | --- | --- | --- | --- |
| Wave 1 | `tests/test_bridge_rc2_repro.py` | `python -m unittest -v tests.test_bridge_rc2_repro` | `BR-01` regressions: offline manual iOS `last_seen=""`, macOS discovery without ADB, and macOS Apple Maps validation without Windows-only `ios_host` copy | Implemented; included in Wave 3 full regression |
| Wave 1 | `tests/test_ios_discovery_reconciliation.py` | `python -m unittest -v tests.test_ios_discovery_reconciliation` | `BR-02` and `BR-09`: `devicectl` JSON parsing, `xctrace` section bounding, non-iOS exclusion, CoreDevice UUID non-substitution, reconciliation, and `NATIVE_IOS_EXECUTOR_WIRED = False` | Implemented; included in Wave 3 full regression |
| Wave 1 | `tests/test_ios_readiness_and_doctor_sweep.py` | `python -m unittest -v tests.test_ios_readiness_and_doctor_sweep` | `BR-03` and Sweep Leads 2–4: unified six-dimension iOS readiness evaluator, dynamic `executable_on_host`, Doctor `--appium-url`, on-demand WDA ports (`8200–8999`), and `IOS-SIMCTL` iOS-family filter | Implemented; included in Wave 3 full regression |
| Wave 1 | `tests/test_ios_admission_and_pledge.py` | `python -m unittest -v tests.test_ios_admission_and_pledge` | `test_device_registry.py` `ios_discovery` binding, `normal_admission.py`, `normal_owned_dispatch.py` UDID alias hashing, `scenario_engine.py`, and journal provenance | Implemented; included in Wave 3 full regression |
| Wave 1.5 | `tests/test_ios_action_matrix.py` | `python -m unittest -v tests.test_ios_action_matrix` | `docs/bridge/IOS_ACTION_MATRIX.csv` schema, uniqueness, hygiene, completeness against 94 `@action` rows, and all 17 remediated iOS contract and coercion groups | Implemented; included in Wave 3 full regression |
| Wave 1.5 | `tests/test_ios_runner_and_sweep.py` | `python -m unittest -v tests.test_ios_runner_and_sweep` | `BR-08` and Sweep Leads 1, 5, and 6: lazy `plistlib`/`pyexpat`, signing env scrubbing, 360-second cold-start floor, `TransportType.CAR` coercion, `--allow-ios-execution` fail-closed gating, `PUMA-IOS-WDA-PORT-` lock, `ios_smoke --compare-canvas`, and Journal/CSV/XLSX/JSON-LD parity | Implemented; included in Wave 3 full regression |
| Wave 2 | `tests/test_mac_launch_helper.py` | `python -m unittest -v tests.test_mac_launch_helper` | `BR-07`: Bash 3.2 syntax/execution checks in Git Bash, healthy Python selection, pinned `puma/` check, separate `../canvas-rc3-data`, and read-only `--import-rc2-data` | Implemented (Git Bash on Windows, not physical macOS) |
| Wave 2 | `tests/test_macos_acceptance_kit.py` | `python -m unittest -v tests.test_macos_acceptance_kit` | Kit packaging, LF line endings, POSIX executable bits, and checksum verification including `Start-Canvas-Mac.command` and `scripts/mac_launch_rc3.sh` | Implemented; included in Wave 3 full regression |
| Wave 2 | `tests/test_bridge_browser_e2e.py` | `python -m unittest -v tests.test_bridge_browser_e2e` | `BR-04` headless Chrome DevTools Protocol (CDP) end-to-end test using `CONTROLLED_TEST_DOUBLE` macOS/iOS doubles (`1366x768` and `1280x720`, `--allow-ios-execution` argv proof, zero console errors/page exceptions, and Journal entries) | `PASS` (`Ran 1 test in 11.520s`, `OK`; controlled doubles only, not physical hardware) |

### `BR-04` captured evidence (`CONTROLLED_TEST_DOUBLE`)

- **Command:** `python -m unittest -v tests.test_bridge_browser_e2e` (with `PUMA_MAP_OFFLINE=1` and `PUMA_RUN_PHYSICAL_ACCEPTANCE=0`)
- **Result:** `Ran 1 test in 11.520s`, `OK` (exit code `0`)
- **Mode:** `controlled_macos_ios_test_doubles` (`hardware_tested: false`; synthetic alias `DFU Phone 6`, synthetic UDID `00008110-0000000000000006`, synthetic CoreDevice UUID `00000000-0000-4000-8000-000000000006`)
- **Execution checks:** two `ios_discovery` calls, three runner dispatches (`visit_url_new_tab`, `search_place`, `get_directions`), all three containing `--allow-ios-execution`, three persisted Journal entries with `platform` `ios` and blank `android_release`, zero console errors, and zero page exceptions
- **ADB isolation notes:** zero operational ADB subprocess invocations occurred. The controlled wrapper intercepted and blocked two `wb._adb` discovery probes (from `workbench.py` checking ADB before falling through to iOS discovery on simulated macOS) and four import-time `adb --version` probes from third-party dependency `adb_pywrapper/__init__.py` (line 49).
- **Layout checks:** `run_clipped: false`, `header_overflow: false`, `top_overflow: false` at both `1366x768` and `1280x720`; Quick Run `Start run` button `btn_visible: true` at `1280x720`
- **Screenshots and receipt (outside repository tree, synthetic data only):**
  - `bridge_phones_before_discover_1366x768.png` (`106221` bytes, SHA-256 `b7fe9329696df2eca1506e0c108c9dd764ec9edc4005fccd41a33594279559d2`)
  - `bridge_phones_connected_1366x768.png` (`109224` bytes, SHA-256 `2351692d90601ebda015defa723e46fb381df91021ecfa2481a049a7fbc4e27f`)
  - `bridge_quick_run_modal_1366x768.png` (`136574` bytes, SHA-256 `a306dae11b4689aeb78494e7177577b2098f4e86683b02799da716cf55c3c58c`)
  - `bridge_quick_run_modal_1280x720.png` (`124389` bytes, SHA-256 `92c587967ec6d0e883639c634811d7498340141297c4655ce9f0b399ff1dccec`)
  - `bridge_journal_ios_1366x768.png` (`119319` bytes, SHA-256 `62dbcf155dbde182370171283b7c47f4af44a2678134f35157cc215b6c4b5c82`)
  - `bridge_e2e_evidence.json` (`mode: "controlled_macos_ios_test_doubles"`)

## Wave 3 full regression and checks

- **Status:** `PASS` (offline Windows Python `3.12`, `PUMA_MAP_OFFLINE=1`, `PUMA_RUN_PHYSICAL_ACCEPTANCE=0`, empty `PUMA_RESEARCH_ROOT`).
- **UI JavaScript syntax (`node --check`):** `65/65` files passed (`0` failures).
- **Python syntax compilation (`python -m py_compile`):** `228/228` files passed (`exit 0`).
- **Shell syntax and strict LF check (`bash -n` plus zero CR bytes):** `10/10` `.sh` and `.command` files passed (`0` failures).
- **Focused suites (`tests.test_docs_integrity`, `tests.test_mac_launch_helper`, `tests.test_macos_acceptance_kit`, `tests.test_bridge_browser_e2e`):** `27` ran, `27` passed (`31.447s`, `exit 0`).
- **iOS action matrix suite (`tests.test_ios_action_matrix` with staged read-only PUMA `7.1.0`):** `3` ran, `3` passed (`2.665s`, `exit 0`).
- **Full unit discovery (`python -m unittest discover -s tests -p "test_*.py"`):** `745` ran, `742` passed, `3` skipped (Windows symlink-creation privilege restrictions, matching RC2 baseline), `0` failed, `0` errors (`240.748s` unittest / `241.6s` wall, `exit 0`).
- **Archive build and extracted-candidate checks (`BR-09`):** Executed immediately after local Wave 3 commits; see archive paths and SHA-256 digests in the handover and Wave 4 review.

## Wave 4 independent review

- **Status:** `APPROVED WITH MINOR NOTES` (fresh independent reviewer with zero prior authoring; full report in [BRIDGE_INDEPENDENT_REVIEW.md](BRIDGE_INDEPENDENT_REVIEW.md)).
- **Initial review (`df579e74197c`):** `82` ran, `82` passed, `0` failed, `0` errors (`74.058s`). Verdict: `CHANGES REQUIRED` (`Critical: 0`, `High: 1`, `Medium: 5`, `Low: 4`).
- **Remediations (`F-01` through `F-06`):** All six findings remediated and independently verified `CLOSED`: private paths removed from committed tests (`F-01`), run card archive extraction split clarified (`F-02`), POSIX `create_system=3` and `0o755`/`0o644` modes stamped into source archive ZIPs (`F-03`), unmocked `ios_smoke --compare-canvas` pledge guard added (`F-04`), `scripts/mac_launch_rc3.sh` `RESEARCH_ROOT` overwrite removed and `pumapy == 7.1.0` enforced (`F-05`), and iOS signing environment capabilities moved out of serialized config and `node_runner.py` into in-memory `action_runner.py` session setup (`F-06`).
- **Post-remediation verification:** `34` ran, `34` passed, `0` failed, `0` errors (`18.215s`), including independent temp-dir source archive check confirming `10/10` scripts at `create_system=3` / `0o755` / zero CR and `379/379` regular files at `0o644`.
- **Remaining findings:** `Critical: 0`, `High: 0`, `Medium: 0`, `Low: 4` (`F-07` through `F-10`). Final local commit and canonical archive rebuild follow immediately before initiating [MAC_ONSITE_RUN_CARD.md](MAC_ONSITE_RUN_CARD.md).

## Related documentation

- [MAC_IOS_SWEEP.md](MAC_IOS_SWEEP.md) – full macOS and iOS compatibility sweep findings and denominator reconciliation
- [BRIDGE_ISSUE_REGISTER.md](BRIDGE_ISSUE_REGISTER.md) – complete defect register (`BR-01` to `BR-09`, 17 matrix groups, cross-module fixes, and Sweep Leads 1–6)
- [MAC_ONSITE_RUN_CARD.md](MAC_ONSITE_RUN_CARD.md) – physical Apple Silicon Mac run card
- [BRIDGE_GATE_DECISION.md](BRIDGE_GATE_DECISION.md) – Foundation Gates A through J crosswalk and four readiness decisions
- [IOS_ACTION_MATRIX.csv](IOS_ACTION_MATRIX.csv) – 94-row `@action` matrix CSV
