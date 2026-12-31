# Operation OBSERVER acceptance evidence

- **Status:** Offline verification complete (unit tests, HTTP checks, and controlled headless Chrome End-to-End (E2E) doubles); physical Acceptance Case 12 pending hardware (`BLOCKED-HARDWARE`)
- **Base revision:** `0.9.0-rc.4` (`3e24fd0e358b`)
- **Independent review:** Pending Wave 4 (`docs/observer/OBSERVER_INDEPENDENT_REVIEW.md` is not yet authored)
- **Evidence date:** 2026-12-31

> **Evidence boundary:** All automated checks listed below ran offline using isolated temporary data directories and synthetic device fixtures (`mode: "controlled_test_doubles"`, `hardware_tested: false`). Zero physical Android or iOS handsets were exercised in this verification run.

## Verification suite summary

| Suite or check | Command scope | Result (31 December 2026) | Hardware tested |
| --- | --- | --- | --- |
| Baseline empirical proof | `tests.test_observer_baseline_proof` | 1/1 `OK` (0.403 s standalone baseline; included in 27/27 combined run) | No |
| Storage, ledger, and exports | `tests.test_observer_slice_a` | 8/8 `OK` (included in 27/27 combined run) | No |
| Collector, comparator, and runner hooks | `tests.test_observer_slice_b` | 18/18 `OK` (included in 27/27 combined run) | No |
| Combined observer unit suites | `tests.test_observer_baseline_proof`, `tests.test_observer_slice_a`, `tests.test_observer_slice_b` | 27/27 `OK` in 5.469 s | No |
| Headless Chrome CDP E2E (controlled doubles) | `tests.test_observer_browser_e2e` | 1/1 `OK` in 36.949 s | No |
| Documentation integrity | `tests.test_docs_integrity` | 10/10 `OK` in 0.237 s | Not applicable |

## Acceptance matrix (Cases 01 through 12)

| Case | Scenario | Unit or HTTP evidence | Controlled browser double evidence | Physical status | Overall status |
| --- | --- | --- | --- | --- | --- |
| 01 | Unsolicited Short Message Service (SMS) recorded separately with zero Journal count delta | `test_case_01_03_unsolicited_sms_zero_journal_delta_and_export_separation` (`OK`) | Recorded via **Device Manager** > **Actions** > **Record observation**; Journal summary stayed `total: 11, manual: 1` | Not run (`BLOCKED-HARDWARE`) | Offline-verified |
| 02 | Fixed-population comparison excludes environmental items from numerator and denominator | `test_case_02_fixed_population_comparison` (`OK`) | Not applicable (pure comparator function) | Not run (`BLOCKED-HARDWARE`) | Offline-verified |
| 03 | Export separation keeps `manifest.summary` unchanged while exposing `environmental_observations` | `test_case_01_03_unsolicited_sms_zero_journal_delta_and_export_separation` (`OK`) | `POST /api/journal/export` manifest kept `total: 12, manual: 1` after adding one overlapping Chrome step; `environmental_observations` present | Not run (`BLOCKED-HARDWARE`) | Offline-verified |
| 04 | Two devices, runless between-run scope, idempotency, and conflict detection | `test_case_04_two_devices_runless_idempotency_conflict_and_scope` (`OK`) | Two synthetic handsets (`Synthetic Pixel A` and `Synthetic iPhone B`) scoped independently with `Between runs` badge | Not run (`BLOCKED-HARDWARE`) | Offline-verified |
| 05 | Append-only amend and retract, restart survival, ledger tamper detection, and companion ZIP | `test_case_05_amend_retract_history_restart_ledger_tamper_and_companion_zip` (`OK`) | Revision 1 and Revision 2 survived loopback server restart; offline `verify_observer_ledger()` returned `valid: true` (`entry_count: 27`); companion ZIP `SHA256SUMS.txt` matched | Not run (`BLOCKED-HARDWARE`) | Offline-verified |
| 06 | Observed difference across intermediate failed check (Version A, `failed`, Version B) | `test_case_06_version_a_failed_check_version_b` (`OK`) | Controlled Android double recorded Chrome `130.0.6723.58`, timeout `failed`, then `131.0.6778.39`; UI displayed **Observed difference only** and `Intermediate failures: 1` | Not run (`BLOCKED-HARDWARE`) | Offline-verified |
| 07 | Equal endpoints across disconnection or discrete interval retain gap warning | `test_case_07_same_version_across_disconnection_retains_gap` (`OK`) | Environment tab displayed `Equal endpoints do not prove uninterrupted stability.` | Not run (`BLOCKED-HARDWARE`) | Offline-verified |
| 08 | Explicit `unsupported` and `permission_denied` statuses without false removal | `test_case_08_unsupported_and_denied_explicit_no_false_removal` (`OK`) | Controlled iOS double emitted `ios_whatsapp` `unsupported` (`third_party_ios_requires_session`) and rendered honestly | Not run (`BLOCKED-HARDWARE`) | Offline-verified |
| 09 | Strict six-tuple comparator blocks cross-device, cross-epoch, and incompatible-method diffs | `test_case_09_no_cross_device_epoch_or_incompatible_method_comparison` (`OK`) | Separate Android and iOS device cards with zero cross-device diffs | Not run (`BLOCKED-HARDWARE`) | Offline-verified |
| 10 | Overlapping action flagged for matching target only without automatic invalidation | `test_case_10_overlap_flags_target_only_without_invalidation` (`OK`) | Overlapping Chrome entry jump link rendered inside diff card; practitioner recorded append-only `repeat_test` review via **Record review decision** | Not run (`BLOCKED-HARDWARE`) | Offline-verified |
| 11 | Feature disabled by default: legacy parity and zero collector, Android Debug Bridge (ADB), or iOS calls | `test_case_11_empty_observer_tables_and_legacy_db_parity` and `test_case_11_disabled_calls_zero_collector_adb_or_ios_functions` (`OK`) | `/api/bootstrap` reported `checkpoints_enabled: false`; **Settings** toggle unchecked; zero observer collector, Android ADB, or iOS calls (`4` blocked `adb_pywrapper` import probes only) | Not run (`BLOCKED-HARDWARE`) | Offline-verified |
| 12 | Matched physical Android and iOS handset verification | Not applicable | Not applicable | Pending hardware (`BLOCKED-HARDWARE`) | `BLOCKED-HARDWARE` |

## Additional security and hardening checks

- `test_migration_keeps_schema_v13_and_creates_observer_tables` (`OK`): SQLite `SCHEMA_VERSION` stays `13` with four additive observer tables and 59 untouched `journal_entries` columns.
- `test_security_fail_closed_ledger_permissions_settings_and_timestamps` (`OK`): fail-closed ledger writes, practitioner-only review enforcement, persisted settings override, and strict verbatim timezone offsets.
- `test_attachment_verification_traversal_and_symlink_rejection` (`OK`): rejects path traversal, symlinks, reparse points, and digest mismatches.
- `test_collect_android_checkpoint_targeted_distinct_props_and_packages`, `test_parse_dumpsys_strips_hidden_disabled_dexopt_and_1970`, `test_collect_android_never_conflates_empty_fingerprint_with_display_id`, and `test_collect_android_maps_unauthorized_offline_timeout_and_scrubs_serial` (`OK`).
- `test_collect_ios_checkpoint_non_darwin_devicectl_xctrace_pairing_and_name_safety` (`OK`).
- `test_ios_platform_version_capability_fallback_tagged_unverified`, `test_action_runner_execute_and_preflight_record_observed_app_build`, and `test_result_recording_passes_observed_app_build_to_version_policy` (`OK`).
- `test_enabled_hooks_run_before_and_after_even_on_failure_before_lease_release` (`OK`).

## Controlled browser E2E telemetry (`observer_e2e_evidence.json`)

The headless Chrome DevTools Protocol (CDP) evidence receipt was written outside the repository via `PUMA_OBSERVER_SCREENSHOT_DIR`:

- **Mode:** `controlled_test_doubles` (`hardware_tested: false`)
- **Baseline summary before SMS:** `total: 11, manual: 1`
- **Summary after SMS between runs:** `total: 11, manual: 1`
- **Final exported Journal manifest summary (after adding one overlapping Chrome step):** `total: 12, manual: 1`
- **Off-state collector calls:** `observer_collect_checkpoint_called: 0`, `observer_android_adb_called: 0`, `observer_ios_collect_called: 0`, `adb_call_blocked: 0` (`adb_pywrapper_import_probe_blocked: 4` on initial import, `8` total across server restarts)
- **Restart persistence:** Observation Revision 1 and Revision 2 survived server restart; `checkpoints_enabled: true` survived server restart
- **Offline ledger verification:** `valid: true`, `entry_count: 27` (`observer_observations: 2`, `observer_checkpoints: 24`, `observer_reviews: 1`)
- **Companion ZIP members verified against `SHA256SUMS.txt`:** `environment-observations.jsonl`, `observer-checkpoints.jsonl`, `observer-analysis.json`, `observer-reviews.jsonl`, `environment-manifest.json`, and `SHA256SUMS.txt`
- **Viewport fit checks:** Zero horizontal overflow and zero clipped cards or modal buttons at `1366x768` and `1280x720`; **Cancel** received default focus in Record, Amend, and Review modals
- **Browser errors:** `console_errors: []`, `page_exceptions: []`, `ignored_favicon_404: []`

### Captured screenshots (external evidence directory)

| Filename | Bytes | SHA-256 |
| --- | --- | --- |
| `observer_settings_off_1366x768.png` | 123684 | `35b5e62bf4daa575228d51525d5b1c60eb528bb580df343ee90edcc4841ef510` |
| `observer_record_modal_1366x768.png` | 142985 | `bab63962301115412992031c61bcb3fad18c26f876bb1e2f2e08736922417b7a` |
| `observer_record_modal_1280x720.png` | 134224 | `6707f28ee54699906d1e361495136769f13d9092fbb0c1fa2734aa2454540705` |
| `observer_environment_tab_1366x768.png` | 102642 | `9feae74fba598a97e6b68fc323b808c2fcdc3deef09428a89757f8a833f06083` |
| `observer_environment_tab_1280x720.png` | 93692 | `d9355c5408219c8fbd4df5644180b6b1c79db4bcdaeec68e063c6bed939a0d52` |
| `observer_review_modal_1366x768.png` | 131812 | `12ad441d8c48043dffa589aad0b802a88587ed9a8dbe70fb31f62085f29ab4f7` |

## Wave 4 independent review and post-remediation verification

The zero-authoring independent assurance review is recorded in [Operation OBSERVER independent review](OBSERVER_INDEPENDENT_REVIEW.md). The initial audit returned `CHANGES-REQUIRED` with zero Critical, zero High, four Medium (`OBS-M1` through `OBS-M4`), and six Low (`OBS-L1` through `OBS-L6`) findings.

Targeted remediation closed all four Medium findings plus `OBS-L1`, `OBS-L2`, and `OBS-L6`, and the same reviewer independently re-probed every fix and appended the post-remediation verification addendum:

- **Updated overall recommendation:** `APPROVED-WITH-MINOR-FINDINGS` for offline merge readiness (zero Critical, zero High, zero open Medium).
- **Closed findings:** `OBS-M1` (SQLite column digest recomputation in `verify_observer_ledger()`), `OBS-M2` (`scenario_run_ids`-only scoping and `journal_entries` pre-load outside `wb.transaction()` in `export_observer_companion_package()`), `OBS-M3` (cross-device raw serial scrubbing and `target_identifier`/`detail_code` scrubbing), `OBS-M4` (`obsMutationSeq` race guard on the Settings toggle), `OBS-L1` (hidden/disabled/dexopt stripping in `_matches_exploratory_installation()`), `OBS-L2` (cross-target `supersedes_review_id` rejection), and `OBS-L6` (boolean `expected_revision` rejection in `amend_observation()`).
- **Deferred non-blocking Low notes:** `OBS-L3` (`limit=500`/`5000` overlap cap), `OBS-L4` (string timestamp bound check in `_observer_row_in_range()`), `OBS-L5` (unscoped review placement in `observer-panel.js`), indented header matching in `_matches_exploratory_installation()`, and `export.py` scrub-key parity.
- **Post-remediation verification totals:** Staged Observer and docs suites `39/39 OK` (`42.288s`, including `test_review_remediations_m1_m2_m3_l1_l2_l6`); standalone `tests.test_wave1_exports_markers_ux22` `7/7 OK` (`2.459s`); reviewer independent delta run `1/1` baseline, `9/9` Slice A, `18/18` Slice B, `1/1` browser E2E (`37.219s`), `7/7` UX-22, and `10/10` docs integrity. Final full offline `unittest discover` runs immediately prior to the Wave 4 remediation commits.

## Pending work

1. **Physical Acceptance Case 12 (`BLOCKED-HARDWARE`):** Execute [Operation OBSERVER physical run card](OBSERVER_PHYSICAL_RUN_CARD.md) on dedicated physical Android and iOS test handsets and attach scrubbed evidence.
