# Operation DRIFT test evidence index (`0.9.0-rc.4`)

This index records the `0.9.0-rc.3` baseline, unmodified-RC3 `DR-01` reproduction output, separate operator observations, `DR-01` through `DR-10` acceptance evidence, and reserved Wave 5 and Wave 6 sign-off sections for PUMA Canvas `0.9.0-rc.4` (branch `feat/drift-0.9.0-rc4`). All automated tests run offline with `PUMA_MAP_OFFLINE=1`, `PUMA_RUN_PHYSICAL_ACCEPTANCE=0`, isolated temporary data directories, and synthetic identifiers only.

## RC3 baseline (`af51210`)

| Suite or check | Environment | Exact outcome | Notes |
| --- | --- | --- | --- |
| Full RC3 unit discovery (`python -m unittest discover -s tests -p "test_*.py"`) | Windows Python `3.12` (offline) | `745` ran, `739` passed, `6` skipped, `0` failed, `0` errors (`246.503s`) | Recorded RC3 baseline prior to Operation DRIFT changes |
| Staged upstream verification checks | Windows Python `3.12` with staged read-only `pumapy==7.1.0` | `4/4` passed (`13.850s`) | Upstream repository untouched (`2692ddc896c624d12ea8f8c877948992375cb877`) |

## Unmodified RC3 `DR-01` failing trace

Running `tests/test_drift_rc3_repro.py` against an archived checkout of unmodified RC3 (`af51210`) reproduces the bundled iOS version-drift gap:

- The three target-contract tests (three-step preflight, three-iteration repeat preflight, and `authorise_exploratory_execution()`) fail with `FAILED (failures=2, errors=1)`.
- Executing the full five-test `tests/test_drift_rc3_repro.py` file against archived `af51210` exits non-zero with `Ran 5 tests in 9.417s` and `FAILED (failures=4, errors=1)`, because the two additional late-halt tests also assert `quick_run_drift is True` before entering the scheduler:

```text
test_dr01_authorise_exploratory_accepts_bundled_ios_os_derived_drift ... ERROR
test_dr01_three_iteration_repeat_preflight_exposes_os_derived_drift_and_quick_run_drift ... FAIL
test_dr01_three_iteration_repeat_unauthorised_runtime_reproduces_late_halt ... FAIL
test_dr01_three_steps_preflight_exposes_os_derived_drift_and_quick_run_drift ... FAIL
test_dr01_three_steps_unauthorised_runtime_reproduces_late_halt ... FAIL

ERROR: test_dr01_authorise_exploratory_accepts_bundled_ios_os_derived_drift
PermissionError: Exploratory authorisation requires a current version-drift blocker.

FAIL: test_dr01_three_iteration_repeat_preflight_exposes_os_derived_drift_and_quick_run_drift
AssertionError: False is not True : Expected quick_run_drift=True for bundled iOS 26.6.1 vs pin 26.2

FAIL: test_dr01_three_iteration_repeat_unauthorised_runtime_reproduces_late_halt
AssertionError: False is not True

FAIL: test_dr01_three_steps_preflight_exposes_os_derived_drift_and_quick_run_drift
AssertionError: False is not True : Expected quick_run_drift=True for bundled iOS 26.6.1 vs pin 26.2

FAIL: test_dr01_three_steps_unauthorised_runtime_reproduces_late_halt
AssertionError: False is not True

Ran 5 tests in 9.417s

FAILED (failures=4, errors=1)
```

## Separate operator observations (not automated tests)

These field observations are kept distinct from automated test suites and do not constitute `0.9.0-rc.4` physical acceptance.

| Date | Surface and build | Action observed | What was established and limitations | Acceptance impact |
| --- | --- | --- | --- | --- |
| 31 December 2026 | Standalone command-line interface (CLI) only | `ios_safari.visit_url_new_tab` | Operator CLI observation only; not Canvas User Interface (UI) acceptance | Recorded separately; `physically_observed` remains `false` on all 94 matrix rows |
| 31 December 2026 | Physical RC3 (`0.9.0-rc.3`, `af51210`) GUI on macOS `26.2`, Python `3.12.16`, `pumapy 7.1.0`, Appium `3.9.1`, iOS `26.6.1` | Safari `Visit URL` | Failed after approximately 13 seconds with two remaining rows skipped as `node_failed`; photograph does not prove session, launch, or navigation progress, nor whether skipped rows were distinct steps or repeats | Triggered Operation DRIFT; root cause analysed in [DRIFT_ROOT_CAUSE_REPORT.md](DRIFT_ROOT_CAUSE_REPORT.md) |

## `DR-01` through `DR-10` acceptance evidence table

| Acceptance ID | Test module or guide | Environment | Scope verified | Outcome |
| --- | --- | --- | --- | --- |
| `DR-01` | `tests/test_drift_rc3_repro.py` and `tests/test_version_policy.py` | Offline unit tests (staged `pumapy==7.1.0` where configured) | Reproduces RC3 silent preflight miss (`FAILED (failures=2, errors=1)` on contract subset; `FAILED (failures=4, errors=1)` on five-test file) and verifies RC4 detects `ios_os_derived_bundled_app` while keeping unauthorised runtime strict | Implemented; Wave 5 full regression pending |
| `DR-02` | `tests/test_drift_authorisation_and_exceptions.py` (`test_dr02_exact_match_strict_and_known_drift_cancel_dispatches_zero`) | Offline unit tests | Exact-match strict execution and preflight **Cancel** on known mismatch dispatching zero runs | Implemented; `6/6 OK` (`10.637s`) prior to Wave 5 full regression |
| `DR-03` | `tests/test_drift_authorisation_and_exceptions.py` (`test_dr03_late_drift_review_run_once_and_second_launch_prompts_again`) | Offline unit tests | Late drift failure review, linked **Run once**, and second-launch re-prompting without silent persistence | Implemented; `6/6 OK` (`10.637s`) prior to Wave 5 full regression |
| `DR-04` | `tests/test_drift_authorisation_and_exceptions.py` (`test_dr04_recovery_three_step_three_iter_partial_and_uncertain`) | Offline unit tests | Mismatch recovery breakdown across three-step, three-iteration repeat, partial, and uncertain runs without modifying prior rows | Implemented; `6/6 OK` (`10.637s`, post `prepare_mismatch_recovery` contract patch) |
| `DR-05` | `tests/test_drift_authorisation_and_exceptions.py` (`test_dr05_remember_survives_restart_invalidations_and_export_parity`) and `tests/test_version_policy.py` | Offline unit tests | Remembered exception persistence across restart, strict invalidation matrix, Settings Forget revocation, and CSV/XLSX/JSON-LD export parity | Implemented; `6/6 OK` (`10.637s`) prior to Wave 5 full regression |
| `DR-06` | `tests/test_drift_authorisation_and_exceptions.py` (`test_dr06_negative_matrix_and_atomic_concurrent_grants`) | Offline unit tests | Negative security matrix (`unknown`, `stale`, `conflicting`, strict bench, bundle-backed, weak identity) and atomic single-use concurrent grants | Implemented; `6/6 OK` (`10.637s`) prior to Wave 5 full regression |
| `DR-07` | `tests/test_drift_authorisation_and_exceptions.py` (`test_dr07_cross_platform_android_ios_and_mixed`) | Offline unit tests | Cross-platform Android, iOS, and mixed-platform isolation (no OS fallback for third-party iOS or Android; `android_release` blank for iOS) | Implemented; `6/6 OK` (`10.637s`) prior to Wave 5 full regression |
| `DR-08` | `tests/test_drift_browser_e2e.py` | Controlled macOS and iOS test doubles in headless Chrome (`1366x768` and `1280x720`) | Preflight mismatch review and Cancel, Journal **Review mismatch** recovery, linked **Run once** and re-prompt, **Remember for this configuration**, server restart survival, Settings **Forget**, and CSV/JSON-LD/XLSX export checks | `PASS` (`Ran 1 test in 22.353s`, `OK`, exit `0`; controlled doubles only, not physical hardware) |
| `DR-09` | `scripts/mac_launch_rc4.sh` and `tests/test_mac_launch_rc4.py` | Git Bash (MSYS2 POSIX shell) on Windows | Bash 3.2 syntax, strict LF endings, `PYTHONPATH` isolation against decoy RC2 virtual environment, pinned `puma/` verification, and `local_version_exceptions` purge on profile import | Implemented; Wave 5 full regression pending (not yet run on physical macOS) |
| `DR-10` | [DRIFT_MAC_RUN_CARD.md](DRIFT_MAC_RUN_CARD.md) | Physical Apple Silicon Mac and trusted iPhone | Real preflight Cancel, Safari `visit_url_new_tab` (**Run once**), and independent Apple Maps `search_place` (`Enderby`) and `get_directions` (`Warwick`, `CAR`) | `BLOCKED-HARDWARE` (pending Wave 5, Wave 6, and physical Mac session) |

### `DR-08` captured evidence (`CONTROLLED_TEST_DOUBLE`)

- **Command:** `tests.test_drift_browser_e2e` with `PUMA_MAP_OFFLINE=1`, `PUMA_RUN_PHYSICAL_ACCEPTANCE=0`, staged read-only `PUMA_RESEARCH_ROOT`, and `PUMA_DRIFT_SCREENSHOT_DIR` pointing outside the repository tree.
- **Outcome:** `Ran 1 test in 22.353s`, `OK` (exit code `0`).
- **Mode:** `controlled_macos_ios_test_doubles` (`hardware_tested: false`; synthetic alias `DFU Phone 6`, synthetic Unique Device Identifier (UDID) `00008110-0000000000000006`, synthetic CoreDevice UUID `00000000-0000-4000-8000-000000000006`).
- **Execution checks:** four `ios_discovery` calls, six runner dispatches (three `exploratory_once` linked to `srun-dr03-prior`, three `exploratory_remembered`), all containing `--allow-ios-execution` and `require_app_version=False`, original three historical rows unchanged, server restart survival confirmed, Settings **Forget** returned `"No saved local version exceptions."`, next Run re-prompted, and exports (`csv`, `jsonld`, `xlsx`) passed exploratory column and privacy assertions (`puma:artefactVerificationClaim: "none_exploratory_only"`, zero `local_version_exceptions` leaks, zero private paths or Team IDs).
- **Android Debug Bridge (ADB) isolation:** zero operational ADB subprocess invocations (`adb_subprocess_invocations: 0`). Four discovery probes (`wb._adb`) and six import-time `adb --version` probes from third-party `adb_pywrapper` were intercepted and blocked.
- **Viewport and console checks:** zero header overflow, top-bar overflow, dialog horizontal overflow, or button clipping at both `1366x768` and `1280x720`; `console_errors: []`, `ignored_favicon_404: []`, `page_exceptions: []`.
- **Recovery modal counts:** `Completed: 0`, `Failed: 1`, `Uncertain: 0`, `Skipped: 2`, `selectable_count: 3`.
- **Screenshots and receipt (outside repository tree, synthetic data only; refreshed after `0.9.0-rc.4` bump and visual polish fixes):**
  - `drift_mismatch_modal_1366x768.png` (`139324` bytes, SHA-256 `4e8179410bdb380177e0e6269b11ba2dea54da4b7090aa8cd3ef8d7d2f083af1`)
  - `drift_mismatch_modal_1280x720.png` (`130078` bytes, SHA-256 `f9ee8b8f22f406ce2b68d994ab40f8b22672cfcdac49eeefd4830f2c7eed101e`)
  - `drift_journal_review_mismatch_1366x768.png` (`155322` bytes, SHA-256 `6e337531090e01366ff6074f6367e46427eaa7432b08e27ef64df132447e7acf`)
  - `drift_journal_exploratory_1366x768.png` (`160993` bytes, SHA-256 `742178c605e0ffdf0c5e8c03cc53e5a2db99788c0ecaa3ee3fe4f782aab77f4f`)
  - `drift_settings_exceptions_1366x768.png` (`150433` bytes, SHA-256 `b1df71baaa35b5dcd2332dc1668d14518d220a155d2e298034a64a6c51cef7f4`)
  - `drift_e2e_evidence.json` (`2456` bytes, SHA-256 `67857bb2bd154f69d64907e7d57bf392f2d6f240820f0825541e83e194bf6b77`, `mode: "controlled_macos_ios_test_doubles"`)

### Minor visual polish items resolved before Wave 5 sign-off

- **Journal Inspector `pinned_version`:** Updated `journal_store.py` (`_row_to_dict`) and all three `record_automated_action` sites in `puma_canvas/engine/scheduler.py` to persist and project `pinned_version`. Refreshed screenshots show `Pinned 26.2 vs observed 26.6.1`.
- **Journal grid `STATUS` column:** Separated `Exploratory` and `Exploratory (remembered)` into a stacked pill below `Ran · awaiting review` across `ui/modules/journal-workspace.js` and `ui/journal/row.js`, removing horizontal truncation at `1366x768`.
- **Settings exception source label:** Mapped raw observation source codes in `ui/modules/workbench-settings.js` so bundled iOS entries render `Source: iOS OS version (bundled app)`.
- **Version badge:** Updated release metadata to `0.9.0-rc.4`; refreshed headers render `0.9.0-rc.4 · RC`.

## Wave 5 full regression

| Check | Scope | Exact outcome | Notes |
| --- | --- | --- | --- |
| JavaScript syntax | `node --check` on `ui/**/*.js` | `65/65` passed (`0` failed) | Re-checked `ui/modules/run-controls.js` after the `bindForgetActiveExceptions` guard |
| Python syntax | `py_compile` across repository `.py` files | `234/234` passed (`0` failed) | Passed after fixing a temporary duplicate keyword argument in `scheduler.py` |
| Shell syntax and line endings | Git Bash `bash -n` and zero-CR check on `.sh` and `.command` files | `11/11` passed (`0` failed) | MSYS2 POSIX shell check on Windows, not macOS execution |
| Combined staged-upstream, docs, DRIFT, and packaging run | 13 modules (`test_docs_integrity`, `test_ios_action_matrix`, `test_bridge_browser_e2e`, `test_drift_browser_e2e`, `test_drift_rc3_repro`, `test_drift_authorisation_and_exceptions`, `test_version_policy`, `test_mac_launch_rc4`, `test_mac_launch_helper`, `test_macos_acceptance_kit`, `test_rc1_maturation_regressions`, `test_v080_farm`, `test_wave5_packaging_and_preservation`) | `97/97` passed (`107.052s`, exit `0`) | Includes refreshed `DR-08` screenshots with `0.9.0-rc.4 · RC` |
| Offline full unit discovery (pre-guard) | `python -m unittest discover -s tests -p "test_*.py"` (`PUMA_MAP_OFFLINE=1`, `PUMA_RUN_PHYSICAL_ACCEPTANCE=0`, empty `PUMA_RESEARCH_ROOT`) | `777` ran, `769` passed, `7` skipped, `1` failed (`262.380s`) | Three symlink OS permission skips and four staged-upstream-absent skips; sole failure was `test_ux22_js_prepare_run_syncs_and_invalidates_authoring_check` (`container.querySelectorAll` absent in minimal Node stub) |
| Post-guard verification | `tests.test_wave1_exports_markers_ux22` and `tests.test_drift_browser_e2e` (staged) | `8/8` passed (`28.443s`, exit `0`) | Confirms `bindForgetActiveExceptions` guard in `ui/modules/run-controls.js` resolves the stub failure without regressing browser E2E; full offline rerun executes in Wave 6 sign-off |

`docs/convergence/convergence_adversarial_report.json` was restored to `af51210` after offline discovery. Source archive packaging and `DR-09` extracted-package checks execute immediately after the Wave 5 local commits.

## Wave 6 independent review

Fresh independent assurance review (`docs/drift/DRIFT_INDEPENDENT_REVIEW.md`, Gate I) ran `49/49` targeted checks (`0` skipped, `0` failed, `0` errors), verified all `DR-06` negative controls, export rows, archive integrity (`395/395` manifest parity, `11/11` scripts `create_system=3`, `0o755`, zero CR), and prose/privacy compliance. Gate I verdict: **`PASS-WITH-MINOR-FINDINGS`** (`0` Critical, `0` High, `1` Medium `F-01`, `7` Low `F-02` through `F-08`).

Remediation applied before final Wave 6 archive rebuild:

- **`F-01` (Medium):** Added `is_non_hardware_serial()` in `puma_canvas/version_policy.py` and wired it into `puma_canvas/engine/result_recording.py` and `scenario_engine.py` so network ADB endpoints (`host:port`), `emulator-*`, and `_adb-tls-connect` serials never populate `hardware_serial_sha256` or qualify for **Remember for this configuration**. Added regression coverage in `tests/test_version_policy.py`.
- **`F-02` (Low):** Passed `unrelated_blockers_by_node` into `evaluate_plan_versions()` inside `scenario_engine.py` and blocked `last_used_at` updates when any unrelated blocker is present.
- **`F-03` (Low):** Disabled `#mismatch-rec-continue` in `ui/modules/run-controls.js` when zero unstarted steps remain selectable.
- **`F-04` (Low):** Rejected boolean `ttl_days` values explicitly in `server.py` before `int()` conversion.
- **`F-05` (Low):** Set `d["pinned_version"] = ""` in the malformed-JSON fallback branch of `journal_store.py`.
- **`F-07` and `F-08` (Low):** Corrected UDID expansion to `Unique Device Identifier`, corrected `Foundation` casing in `docs/README.md`, linked `DRIFT_INDEPENDENT_REVIEW.md`, and updated Gate I sign-off text in `DRIFT_GATE_DECISION.md`.
- **`F-06` (Low, documented):** Retained `scripts/mac_launch_rc4.sh` unchanged to avoid late churn; operators must stop RC2 or RC3 before copying a profile with `--import-rc2-data` or `--import-rc3-data` (documented in [DRIFT_MAC_RUN_CARD.md](DRIFT_MAC_RUN_CARD.md)).

Final post-remediation verification passed on the working tree prior to the Wave 6 commit:

| Check | Scope | Exact outcome | Notes |
| --- | --- | --- | --- |
| Staged-upstream, docs, DRIFT, and launcher suites | 8 modules (`test_docs_integrity`, `test_ios_action_matrix`, `test_bridge_browser_e2e`, `test_drift_browser_e2e`, `test_drift_rc3_repro`, `test_drift_authorisation_and_exceptions`, `test_version_policy`, `test_mac_launch_rc4`) | `47/47` passed (`0` skipped, `0` failed, `0` errors) | Includes new `test_wifi_adb_endpoint_serial_not_treated_as_hardware_serial` (`F-01`) |
| Standalone UX-22 suite | `tests.test_wave1_exports_markers_ux22` | `7/7` passed (`1.530s`, exit `0`) | Run standalone; earlier multi-module run hit module-level `_TMP_ROOT` collision after `test_drift_authorisation_and_exceptions` |
| Full offline unit discovery | `python -m unittest discover -s tests -p "test_*.py"` (`PUMA_MAP_OFFLINE=1`, `PUMA_RUN_PHYSICAL_ACCEPTANCE=0`, empty `PUMA_RESEARCH_ROOT`) | `778` ran, `771` passed, `7` skipped, `0` failed, `0` errors (`268.937s` runner / `269.79s` wall, exit `0`) | Three symlink OS permission skips and four staged-upstream-absent skips; `convergence_adversarial_report.json` restored to `af51210` |
| Independent delta re-verification | Same Wave 6 reviewer (`DRIFT_INDEPENDENT_REVIEW.md` addendum) | `29/29` OK (`12.283s`), `node --check` exit `0`, post-append `test_docs_integrity` `10/10` OK (`0.206s`) | `F-01` through `F-05`, `F-07`, and `F-08` closed (`0` Critical, `0` High, `0` Medium); `F-06` deferred documented; residual Low note on direct `record_version_observation()` callers (`version_policy.py:294`) |

## Related documentation

- [DRIFT_ROOT_CAUSE_REPORT.md](DRIFT_ROOT_CAUSE_REPORT.md) – incident scope, five-link RC3 causal chain, and `canvas.version-decision/1` remediation
- [DRIFT_MAC_RUN_CARD.md](DRIFT_MAC_RUN_CARD.md) – physical Apple Silicon Mac operator run card for `DR-10`
- [DRIFT_GATE_DECISION.md](DRIFT_GATE_DECISION.md) – Foundation Gates A through J crosswalk and readiness decisions
