# Operation DRIFT root cause report (`0.9.0-rc.4`)

This report documents the root cause of the 31 December 2026 iOS version-mismatch failure observed on PUMA Canvas `0.9.0-rc.3` (commit `af51210`), records the reproducible failure evidence, and defines the `canvas.version-decision/1` remediation implemented in `0.9.0-rc.4`.

## Incident summary and evidential boundary

On 31 December 2026, a physical trial on macOS `26.2` (`Python 3.12.16`, `pumapy 7.1.0`, Appium `3.9.1`, and an attached iPhone running iOS `26.6.1`) ran a Safari `Visit URL` workflow through PUMA Canvas `0.9.0-rc.3`. Execution failed after approximately 13 seconds, and the remaining two rows were recorded as skipped with reason `node_failed`.

The incident photograph establishes only those visible outcomes:

- It **does** show that the Safari `Visit URL` run ended in failure after approximately 13 seconds and that two subsequent rows were skipped with `node_failed`.
- It **does not** prove whether Appium completed session creation, whether Safari launched, or whether URL navigation began before failure.
- It **does not** distinguish whether the two skipped rows represented two distinct downstream steps or two remaining repeat iterations of a single node.

Both workflow shapes (three distinct Safari steps and one Safari node repeated three times) are therefore reproduced in automated testing under synthetic identifiers (`DFU Phone 6`, synthetic Universal Device Identifier (UDID) `00008110-0000000000000006`).

## Exact five-link RC3 causal chain

In unmodified `0.9.0-rc.3` (`af51210`), preflight silently omitted bundled Apple app version checks while the runtime runner enforced strict equality against upstream `pumapy==7.1.0` pins (`26.2`), causing a late halt before activity started:

| Link | File, symbol, and lines (RC3 `af51210`) | Behaviour on RC3 |
| --- | --- | --- |
| 1 | `puma_canvas/engine/validator.py`, `validate_scenario()` (`630–690`, specifically `660–667`) | Reads `pkgs = dev.get("packages") or []`. Discovered iOS devices carry an empty `packages` list because there is no Android Debug Bridge (ADB) package scan, so validation appends only an `unscanned` warning and executes `continue`, skipping version-drift detection entirely. |
| 2 | `puma_canvas/normal_readiness.py`, readiness evaluation (`184`, `207`, `213`) | Computes `quick_drift = bool(versions) or any(item.get("code") == "version_drift" for item in (errors or ()))`. Because link one emits no `version_drift` error, both `can_request_one_drift_run` (`207`) and `quick_run_drift` (`213`) evaluate to `False`. |
| 3 | `scenario_engine.py`, `_grant_binding()` (`1985–2002`) and `_apply_exploratory_policy()` (`2102–2114`) | Looks up installed versions solely in `device.get("packages") or []` (`1988–1991`). For bundled iOS apps with empty `packages`, `drift` is `False`, exploratory authorisation is refused with `PermissionError: Exploratory authorisation requires a current version-drift blocker.`, and `_apply_exploratory_policy()` leaves `cfg["policies"]["require_app_version"] = True` (`2105`). |
| 4 | `action_runner.py`, `_execute()` (`1352–1370`) and `puma/state_graph/ios_driver.py`, `get_app_version()` (`148–159`) | At runtime, pinned upstream `IOSPumaDriver.get_app_version()` executes `mobile: listApps`, checks whether `applicationType == "System"`, and returns `self._ios_version()` (`26.6.1`) for bundled Apple apps (`ios_driver.py:151–152`). Comparing `26.6.1` against pinned `26.2` with `require_app_version=True` fails before any action runs (`exit 2`, `VersionMismatchError`, `execution_stage: "pre_activity_not_started"`). |
| 5 | `puma_canvas/engine/scheduler.py` (`812`, `1164`) and `ui/modules/run-controls.js` (`371`, `1382`, `1877`) | When the first step fails with `on_failure == "stop"`, the scheduler calls `_mark_device_halted(did, "node_failed")`, marking remaining steps or iterations skipped as `node_failed`. On the User Interface (UI) side, `run-controls.js` keys drift review strictly on `"Version drift on "` messages and `readiness.quick_run_drift`, so neither Quick Run (`1382`) nor the fallback dialogue (`371`, `1877`) presents a version-mismatch decision before launch. |

## Unmodified RC3 `DR-01` reproduction trace

Running `tests/test_drift_rc3_repro.py` against an archived checkout of unmodified RC3 (`af51210`) under offline test doubles (`PUMA_MAP_OFFLINE=1`, `PUMA_RUN_PHYSICAL_ACCEPTANCE=0`) confirms the failure.

- The **three target-contract tests** (preflight detection for three distinct steps, preflight detection for a three-iteration repeat, and `authorise_exploratory_execution()` acceptance) fail with **`FAILED (failures=2, errors=1)`**:
  - `test_dr01_authorise_exploratory_accepts_bundled_ios_os_derived_drift`: `ERROR` (`PermissionError: Exploratory authorisation requires a current version-drift blocker.`).
  - `test_dr01_three_iteration_repeat_preflight_exposes_os_derived_drift_and_quick_run_drift`: `FAIL` (`AssertionError: False is not True : Expected quick_run_drift=True for bundled iOS 26.6.1 vs pin 26.2`).
  - `test_dr01_three_steps_preflight_exposes_os_derived_drift_and_quick_run_drift`: `FAIL` (`AssertionError: False is not True : Expected quick_run_drift=True for bundled iOS 26.6.1 vs pin 26.2`).
- Executing the **current five-test `tests/test_drift_rc3_repro.py` file** verbatim against archived `af51210` yields `Ran 5 tests in 9.417s` and `FAILED (failures=4, errors=1)` because the two additional late-halt reproduction tests also assert `quick_run_drift is True` before entering the scheduler:

```text
test_dr01_authorise_exploratory_accepts_bundled_ios_os_derived_drift ... ERROR
test_dr01_three_iteration_repeat_preflight_exposes_os_derived_drift_and_quick_run_drift ... FAIL
test_dr01_three_iteration_repeat_unauthorised_runtime_reproduces_late_halt ... FAIL
test_dr01_three_steps_preflight_exposes_os_derived_drift_and_quick_run_drift ... FAIL
test_dr01_three_steps_unauthorised_runtime_reproduces_late_halt ... FAIL

ERROR: test_dr01_authorise_exploratory_accepts_bundled_ios_os_derived_drift
  File "scenario_engine.py", line 2019, in _drift_validation
    raise PermissionError("Exploratory authorisation requires a current version-drift blocker.")
PermissionError: Exploratory authorisation requires a current version-drift blocker.

FAIL: test_dr01_three_iteration_repeat_preflight_exposes_os_derived_drift_and_quick_run_drift
AssertionError: False is not True : Expected quick_run_drift=True for bundled iOS 26.6.1 vs pin 26.2; got readiness={..., 'can_request_one_drift_run': False, 'versions': [], 'quick_run_eligible': True, 'quick_run_drift': False, ...}

FAIL: test_dr01_three_iteration_repeat_unauthorised_runtime_reproduces_late_halt
AssertionError: False is not True

FAIL: test_dr01_three_steps_preflight_exposes_os_derived_drift_and_quick_run_drift
AssertionError: False is not True : Expected quick_run_drift=True for bundled iOS 26.6.1 vs pin 26.2; got readiness={..., 'can_request_one_drift_run': False, 'versions': [], 'quick_run_drift': False, ...}

FAIL: test_dr01_three_steps_unauthorised_runtime_reproduces_late_halt
AssertionError: False is not True

Ran 5 tests in 9.417s

FAILED (failures=4, errors=1)
```

Note that `puma/state_graph/ios_driver.py` was not modified. Upstream remains pinned at `pumapy==7.1.0` (`2692ddc896c624d12ea8f8c877948992375cb877`).

## Resolution via `canvas.version-decision/1`

PUMA Canvas `0.9.0-rc.4` adds `puma_canvas/version_policy.py` defining schema `canvas.version-decision/1` as the single shared contract for preflight validation, authorisation, runtime enforcement, Journal recording, and UI display.

### Classification rules by platform and app type

| Class | Apps covered | Observation source | Operating System (OS) fallback allowed | Exact behaviour |
| --- | --- | --- | --- | --- |
| Bundled iOS system apps (8 verified apps) | `ios_safari` (`com.apple.mobilesafari`), `ios_apple_maps` (`com.apple.Maps`), `ios_calendar` (`com.apple.mobilecal`), `ios_contacts` (`com.apple.MobileAddressBook`), `ios_messages` (`com.apple.MobileSMS`), `ios_reminders` (`com.apple.reminders`), `ios_settings` (`com.apple.Preferences`), `ios_app_store` (`com.apple.AppStore`) | `ios_os_derived_bundled_app` (or app-specific observation when newer) | Yes, only when `dev["last_seen"]` is non-empty from real discovery | Reports `iOS <ver> reported for <App> (OS-derived; <App> is bundled with iOS)`. Surfaces `known_mismatch` before launch when OS version differs from the pinned version (`26.2`). Manual registrations with blank `last_seen` remain `unknown`. |
| Third-party iOS apps | `ios_whatsapp` (`net.whatsapp.WhatsApp`), `ios_telegram` (`ph.telegra.Telegraph`) | `ios_package_inventory` or persisted `device_version_observations` | Never | Never derives a version from `os_version`. Remains `unknown` until explicitly observed with operator consent (`requires_consent_to_observe: true`). |
| Android apps | All Android `puma` apps | `adb_package_inventory` or persisted `device_version_observations` | Never | Preserves exact string equality including patch-level precision (`compare_versions()`). No OS-version fallback applies. |

### Safeguards preserved

- **Strict default:** Unauthorised runs still enforce `require_app_version=True` and halt before activity begins if an unexpected mismatch occurs.
- **Explicit decision states:** `exact_match`, `known_mismatch`, `unknown`, `stale` (older than 24 hours by default), and `conflicting` are kept distinct. Only `known_mismatch` is eligible for exploratory approval; `unknown`, `stale`, and `conflicting` readings cannot be bypassed.
- **Scoped persistence:** Two additive Structured Query Language (SQL) tables (`device_version_observations` and `local_version_exceptions`) keep database `user_version` at `13` and store Secure Hash Algorithm 256-bit (SHA-256) hashes instead of raw serial numbers or UDIDs.
- **Remembered exceptions:** `local_version_exceptions` entries bind via `config_digest` to profile scope, host OS, platform, device ID, lifecycle epoch, hashed hardware serial, hashed endpoint, app ID, bundle or package ID, 40-hex integration commit, pinned version, observed version and build, observation source, OS version, and sorted action IDs, with a 30-day Time to Live (TTL). Exceptions are excluded from strict bench profiles, bundle-backed integrations, unrelated blockers, Journal exports, and profile imports (`scripts/mac_launch_rc4.sh` purges `local_version_exceptions` on copy).
- **Non-destructive recovery and export transparency:** Failed historical rows are never overwritten; linked exploratory retries record `parent_scenario_run_id`, `version_decision_mode` (`exploratory_once` or `exploratory_remembered`), `observation_label`, and `puma:artefactVerificationClaim: "none_exploratory_only"` in JavaScript Object Notation for Linked Data (JSON-LD) exports.
