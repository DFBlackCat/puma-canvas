# Operation OBSERVER independent assurance review

- **Review date:** 31 December 2026
- **Branch and revision audited:** `feat/observer-0.9.0` at HEAD `b515bd3` (base `3e24fd0e358b`, four commits: `0320630`, `c49830f`, `690de3d`, and `b515bd3`)
- **Scope:** 29 changed files (10,156 insertions, 26 deletions), read-only staged `pumapy==7.1.0`, offline test execution, adversarial probing, and documentation audit
- **Physical hardware status:** Not exercised (`BLOCKED-HARDWARE`; Acceptance Case 12 remains pending)
- **Overall recommendation:** `CHANGES-REQUIRED` (zero Critical, zero High, four Medium, and six Low findings)

## Independence statement and scope

This review was performed by a fresh independent reviewer who authored zero code, tests, scripts, or documentation in the Operation OBSERVER campaign. No source files, tests, scripts, sibling worktrees, staged `pumapy==7.1.0` files, or existing documentation files were modified. Only this review report (`docs/observer/OBSERVER_INDEPENDENT_REVIEW.md`) was written. No Git commits, pushes, merges, or live handset commands were executed.

The four commits audited were:

| Commit | Summary |
| --- | --- |
| `0320630` | Append-only observation store, hash-chained ledger, migrations hook, and companion exports (`migrations.py`, `puma_canvas/observer_store.py`, `export.py`) |
| `c49830f` | Read-only version checkpoints, six-tuple comparator, runner metadata plumbing, and `dumpsys package` hardening (`action_runner.py`, `puma_canvas/engine/result_recording.py`, `puma_canvas/observer_collector.py`, `scenario_engine.py`) |
| `690de3d` | HTTP API routes, UI modals, Journal Environment tab, Settings toggle, and installer allowlists (`server.py`, `ui/modules/observer-panel.js`, UI host modules, installer scripts) |
| `b515bd3` | Baseline proof, Slice A and Slice B suites, headless Chrome End-to-End (E2E) test, and OBSERVER documentation |

## Executed verification summary

All automated checks ran offline (`PUMA_MAP_OFFLINE=1`, `PUMA_RUN_PHYSICAL_ACCEPTANCE=0`) against the staged read-only `pumapy==7.1.0` virtual environment, with `PUMA_OBSERVER_SCREENSHOT_DIR` omitted so no existing screenshots were overwritten. Controlled test doubles were used for browser E2E verification; zero physical Android or iOS handsets were tested.

| Suite or check | Environment notes | Exit code | Elapsed time | Result | Hardware tested |
| --- | --- | --- | --- | --- | --- |
| `tests.test_observer_baseline_proof` | Offline; default env | 0 | 0.64 s | 1/1 `OK` (proves legacy `manual_activity` sets `intended=true` and `dispatched=true` and increments totals from 11 to 12) | No |
| `tests.test_observer_slice_a` | Offline; default env | 0 | 3.41 s | 8/8 `OK` | No |
| `tests.test_observer_slice_b` | Offline; default env | 0 | 1.59 s | 18/18 `OK` | No |
| `tests.test_observer_browser_e2e` (without `PUMA_RESEARCH_ROOT`) | Offline; staged research root omitted | 0 | 0.14 s | 1 skipped (`OK (skipped=1)`) | No |
| `tests.test_observer_browser_e2e` (run one, with `PUMA_RESEARCH_ROOT`) | Offline; staged read-only `pumapy==7.1.0`; controlled doubles | 1 | 39.04 s | 0/1 `FAIL` at line 1221 (`Timed out waiting for Observer checkpoints enabled in Settings after 12.0s. last_val=False`; see finding `OBS-M4`) | No |
| `tests.test_observer_browser_e2e` (run two retry, with `PUMA_RESEARCH_ROOT`) | Offline; identical command and environment | 0 | 37.20 s | 1/1 `OK` (37.015 s unittest time) | No |
| `tests.test_docs_integrity` | Offline; before authoring this report | 0 | 0.28 s | 10/10 `OK` | Not applicable |
| `tests.test_wave1_exports_markers_ux22` | Standalone process; offline | 0 | 1.90 s | 7/7 `OK` | No |
| Physical Acceptance Case 12 | Dedicated physical Android and iOS handsets required | Not applicable | Not applicable | Pending hardware (`BLOCKED-HARDWARE`) | No |

Note on `tests.test_observer_browser_e2e`: the first-run failure under staged `pumapy==7.1.0` followed by a clean retry is consistent with an unguarded asynchronous status-fetch race in `ui/modules/workbench-settings.js` (finding `OBS-M4`), rather than a transient test-harness timeout.

## Negative-control and adversarial probe verdicts

A standalone temporary adversarial script exercised the store, comparator, exporter, Hypertext Transfer Protocol (HTTP) handlers (using a loopback `ThreadingHTTPServer`), `action_runner.py`, and static safety checks on `puma_canvas/observer_collector.py`. All temporary directories were cleaned up outside the repository.

| Area | Adversarial probe | Observed result | Verdict |
| --- | --- | --- | --- |
| Misclassification guards | Reject `truth_domain` set to `"intended"` or `"dispatched"`, and `is_unsolicited` set to `False`, `0`, or `"false"` | All five rejected with `ValueError` | Pass |
| Misclassification guards | Inject `epistemic_stages: {"intended": true, "dispatched": true, "observed": true}` into `record_observation()` | Ignored; returned `{"intended": false, "dispatched": false, "observed": true, "unsolicited": true}` and `truth_domain="observed"` | Pass |
| Count integrity | Record unsolicited Short Message Service (SMS) observation and re-check `journal_store.list_entries()`, `manifest.json`, Comma-Separated Values (CSV) (`journal.csv`), and Excel (`journal.xlsx`) | List summary unchanged (`total: 12, manual: 1`); manifest summary unchanged (`total: 12, manual: 1, cancelled: 0`); observation absent from `journal.csv`; placed only in dedicated `Environmental Observations` worksheet | Pass |
| JSON-LD semantics | Export JavaScript Object Notation for Linked Data (JSON-LD) (`gtd-provenance.jsonld`) with four observations present | Zero nodes tagged `case-investigation:InvestigativeAction` for unsolicited observations; four `puma:EnvironmentalObservation` nodes emitted | Pass |
| Runless scope (Journal bundle) | Export `scope="run"` for `srun-1` (`dev-a` only) with runless observations on both `dev-a` and unrelated `dev-b` | Included `dev-a` runless and `srun-1` observations; excluded `dev-b` runless observation | Pass |
| Runless scope (companion ZIP) | Call `export_observer_companion_package(scenario_run_ids=["srun-1"])` without `device_ids` | Included `dev-b` runless observation (`scenario_run_id=""`) despite `dev-b` not participating in `srun-1` | Fail (`OBS-M2`) |
| Companion analysis parity | Compare `potentially_affected_actions` from `analyse_device_checkpoints()` versus companion ZIP `observer-analysis.json` | API path returned 10 overlapping Chrome actions; companion ZIP omitted `journal_entries` and returned zero | Fail (`OBS-M2`) |
| Fixed-population comparison | Call `evaluate_population_comparison()` with 10 selected items, nine matched plus one carrier SMS recovered | Reported `score_label="9/10"`, `complete_claim_allowed=False`, and `environmental_recovered_ids=["carrier-sms-1"]` | Pass |
| Historical manual entries | Call `journal_store.add_manual_entry()` directly | Retained `entry_kind="manual_activity"`, `intended=True`, and `dispatched=True` | Pass |
| Comparator isolation | Cross-device, cross-epoch, cross-platform, and incompatible iOS methods (`ios_devicectl_os_derived_bundled_app` versus `ios_xcuitest_list_apps`) | Zero cross-device, cross-epoch, cross-platform, or incompatible-method differences produced | Pass |
| Comparator gap handling | Equal endpoints across `opt_in_reconnect` and intermediate `failed` check; missing reading (`unavailable`, `not_installed`) | Equal endpoints retained gap with `values_equal=True` and `stability_proven=False`; missing reading produced coverage warning with `removal_inferred=False` and zero differences | Pass |
| Comparator overlap matching | Observed Chrome diff with intermediate `failed` check, 10 overlapping Chrome entries, and one unrelated Messages entry | Flagged 10 Chrome entries only, `auto_invalidated=False` on all 10, and `intermediate_failures` count of one | Pass |
| Review caller gate | Call `record_review()` with `caller_kind` in `{"collector", "system", "llm", "agent", ""}` | All five refused with `PermissionError` | Pass |
| Review supersede binding | Pass `supersedes_review_id` belonging to observation A while recording review for observation B | Accepted cross-target supersede link | Fail (`OBS-L2`) |
| Collector safety | Static check on `puma_canvas/observer_collector.py` and disabled-state guard in `scenario_engine.py:1791-1839` | Zero calls to `adb reconnect`, `dumpsys package packages`, Appium, WebDriverAgent (WDA), app launch, threads, or polling loops; zero collector calls when `checkpoints_enabled` is `False` | Pass |
| `action_runner.py` hardening | Verify `appium_capability_unverified` tag and `parse_dumpsys_package_version()` stripping inactive sections | Tag present at `action_runner.py:974`; `parse_dumpsys_package_version()` ignored hidden block (`found=False`), whereas `_matches_exploratory_installation()` matched hidden block (`True`) | Partial (`OBS-L1`) |
| Schema and empty-export parity | Verify `SCHEMA_VERSION`, column counts, `check_package.py:_REQUIRED`, and empty-table exports across all seven formats | `SCHEMA_VERSION=13`, `journal_entries` 59 columns, `environment_lifecycle_events` 14 columns, `_REQUIRED` untouched, zero extra keys, worksheets, HTML sections, or JSON-LD nodes | Pass |
| HTTP authentication | Request all five `GET` and six `POST` `/api/observer/*` routes with missing and wrong `X-PUMA-Token` | All 22 requests returned HTTP `403` | Pass |
| HTTP input and mode guards | Demo-mode collect, disallowed `checkpoint_kind` (`opt_in_reconnect`, `before_run`), non-boolean `checkpoints_enabled` (`"true"`, `1`, `0`, `None`, `"false"`), spoofed `caller_kind` | Demo collect returned `403`; disallowed kinds returned `400`; all five non-boolean settings returned `400`; spoofed `caller_kind` ignored server-side (`201`) | Pass |
| Attachment safety | `../secret.txt`, absolute path outside allowed roots, and symlink check | Traversal and outside absolute paths rejected with `PermissionError`; symlink probe skipped locally because the host account lacks symlink creation privilege (code checks `S_ISLNK` and `FILE_ATTRIBUTE_REPARSE_POINT`) | Pass (code-reviewed for symlinks) |
| Serial scrubbing | Embed own device serial and a second registered device serial inside observation and checkpoint fields | Own serial redacted in observation text, checkpoint `value`, and `error_summary`; second device serial leaked in observation; own serial leaked in checkpoint `target_identifier` and `detail_code` | Fail (`OBS-M3`) |
| Formula injection sanitisation | Put `=CMD|' /C calc'!A0` in observation description and `=1+1` in checkpoint value | Inspected raw worksheet XML (`xl/worksheets/sheet10.xml`, `sheet11.xml`): written as `t="inlineStr"` with leading apostrophe (`'=CMD|...` and `'=1+1`); zero `<f>` formula elements | Pass |
| CRLF export header safety | Send `stem` containing Carriage Return Line Feed (CRLF), quotes, backslashes, slashes, semicolons, and `..` to `POST /api/observer/export` | Returned HTTP `200` with `Content-Disposition: attachment; filename="observer-environment-observations.zip"` | Pass |
| Ledger tampering (JSONL) | Modify one byte of `ledger.jsonl` and call `verify_observer_ledger()` | Returned `valid=False` (`entry_sha256 tampered or corrupted`) | Pass |
| Ledger tampering (SQLite) | Drop `BEFORE UPDATE` trigger and alter `observer_observations.description` while leaving `payload_sha256` and `ledger_hash` intact | Returned `valid=True` with zero errors | Fail (`OBS-M1`) |
| Date-range filtering | Direct `_observer_row_in_range()` check with `2026-12-31T09:00:00.500+00:00` against `from_utc="2026-12-31T09:00:00Z"`; observation-only `date_range` export | Standard `date_range` with journal entries normalised bounds via `_local_bound_to_utc_iso()` and passed; direct `Z` bound returned `False` and observation-only `date_range` omitted `environmental_observations` | Partial (`OBS-L4`) |
| Base64 attachment size cap | Compare maximum 15 MiB binary attachment after Base64 encoding against `server.py:2076` 24 MiB JSON body limit | 20,971,520 bytes encoded versus 25,165,824-byte cap (fits with margin) | Pass |

## Severity-ranked findings

### Critical

None.

### High

None.

### Medium

#### `OBS-M1` – `verify_observer_ledger()` does not recompute SQLite row `payload_sha256` digests

- **Location:** `puma_canvas/observer_store.py:2040-2125` (specifically lines `2085-2119`)
- **Impact:** The verifier validates the `ledger.jsonl` hash chain and confirms that SQLite rows match ledger metadata (`id`, `seq`, `payload_sha256`, and `ledger_hash`), yet it never recomputes `payload_sha256` from the row's stored columns (`description`, `category`, `details_json`, `value`, `rationale`, and so on). If an actor drops the SQLite `BEFORE UPDATE` trigger offline and modifies payload text while keeping `payload_sha256` and `ledger_hash` untouched, `verify_observer_ledger()` reports `valid: True`. The `ledger.jsonl` file still preserves the original record, so the flaw is silent SQLite-to-ledger divergence rather than undetected JSONL rewriting.
- **Reproduction:** Recorded one observation, ran `DROP TRIGGER trg_observer_observations_no_update`, executed `UPDATE observer_observations SET description = 'SILENTLY TAMPERED TEXT' WHERE id = ?`, and ran `observer_store.verify_observer_ledger()`. Observed `valid=True, errors=[]`.
- **Remediation:** Recompute canonical `payload_sha256` (and key fields) from each SQLite row during `verify_observer_ledger()` and compare against both `db_row["payload_sha256"]` and the payload stored in `ledger.jsonl`.

#### `OBS-M2` – Companion ZIP export leaks runless records from unrelated devices and omits `potentially_affected_actions`

- **Location:** `export.py:7309-7353` (specifically line `7311` and lines `7332` and `7340`)
- **Impact:**
  1. In `export_observer_companion_package()`, calling with `scenario_run_ids=["srun-1"]` and empty `device_ids` evaluates `if clean_sruns and r_srun not in clean_sruns and r_srun != "": return False`. Any runless (`scenario_run_id == ""`) observation, checkpoint, or review from an unrelated device (`dev-b`) that did not participate in `srun-1` is exported into the companion ZIP. In contrast, `_load_observer_export_data()` (`export.py:7099-7101`) correctly scopes runless records to participating `dev_set` devices only.
  2. `export_observer_companion_package()` calls `analyse_fn(db, target_devs[0], epoch_id=ep)` (and the multi-device loop) without passing `journal_entries`. Consequently, `observer-analysis.json` in exported companion archives omits `potentially_affected_actions` even when `/api/observer/analysis` reports overlapping actions for the same device.
- **Reproduction:** With `srun-1` on `dev-a` and a runless observation on `dev-b`, `export.export_observer_companion_package(scenario_run_ids=["srun-1"], tz_name="UTC")` emitted rows for `devs=['dev-a', 'dev-b']` (`dev_b_runless_leaked=True`). Separately, for `dev-a`, `analyse_device_checkpoints()` returned `10` affected actions whereas `observer-analysis.json` inside `export_observer_companion_package(device_id="dev-a")` contained `0`.
- **Remediation:** Resolve participating devices for `clean_sruns` (or exclude `r_srun == ""` unless `r_dev` belongs to resolved participating devices) before keeping runless rows, and pass scoped `journal_entries` into `analyse_device_checkpoints()` inside `export_observer_companion_package()`.

#### `OBS-M3` – Incomplete serial scrubbing across sibling devices and checkpoint metadata fields

- **Location:** `puma_canvas/observer_store.py:1135, 1404, 1598-1605, 1804`
- **Impact:**
  1. `_lookup_device_context(conn, dev_id)` reads `devices.serial` solely for the single record's `device_id`. If an observation or note on `dev-a` accidentally contains a second registered device's raw serial (`dev-b`), it is not redacted.
  2. In `record_checkpoint()` (`puma_canvas/observer_store.py:1601-1605`), `value` and `error_summary` pass through `_scrub_text()`, whereas `target_identifier` and `detail_code` are stored verbatim without scrubbing. Normal `collect_android_checkpoint()` runs validate package names and emit fixed detail codes, limiting routine exposure, but direct store callers and unexpected inputs are unguarded.
- **Reproduction:** Recorded an observation on `dev-a` containing `SYNTH-SER-ALPHA-99` (own) and `SYNTH-SER-BETA-88` (`dev-b`); output showed `own_leaked=False, other_leaked=True`. Recorded a checkpoint on `dev-a` with `SYNTH-SER-ALPHA-99` in `target_identifier`, `value`, `detail_code`, and `error_summary`; output showed `val='v-[DEVICE_SERIAL_REDACTED]'`, `err='fail [DEVICE_SERIAL_REDACTED]'`, `tid_leaked=True`, and `detail_leaked=True`.
- **Remediation:** Collect all registered non-generic `devices.serial` values (cached per call or transaction) when building `raw_serials`, and pass `target_identifier` and `detail_code` in `record_checkpoint()` through `_scrub_text()`.

#### `OBS-M4` – Race condition in Settings Observer toggle caused intermittent browser E2E failure

- **Location:** `ui/modules/workbench-settings.js:996-1025`
- **Impact:** When the Settings view opens, `void api("observer/status")` fires asynchronously without cancellation or a mutation sequence counter. If a practitioner (or automated test) toggles `#settings-observer-checkpoints` before that initial status fetch resolves, the stale `checkpoints_enabled: false` response can arrive after `obsToggle.onchange` updates the UI and overwrite `obsToggle.checked` and `#settings-observer-status` back to the disabled text.
- **Reproduction:** Executed `tests.test_observer_browser_e2e` with `PUMA_RESEARCH_ROOT` set to the staged `pumapy==7.1.0` folder. Run one failed at `tests/test_observer_browser_e2e.py:1221` with `Timed out waiting for Observer checkpoints enabled in Settings after 12.0s. last_val=False` (exit code 1, 39.04 s). An immediate retry passed (exit code 0, 37.20 s).
- **Remediation:** Guard `api("observer/status").then(...)` with a boolean `userToggled` flag or monotonically increasing request sequence counter (and disable or wait appropriately while initial status loads) so stale status responses never overwrite a newer user toggle.

### Low

#### `OBS-L1` – `action_runner._matches_exploratory_installation()` does not strip inactive `dumpsys` sections

- **Location:** `action_runner.py:154-159` (called at lines `2618` and `2624`)
- **Impact:** Although `action_runner.py:2602-2607` calls `parse_dumpsys_package_version()` to gate missing active versions before reaching lines `2618` and `2624`, `_matches_exploratory_installation()` itself runs regex searches on raw `dumpsys package` output without stripping `Hidden system packages:`, `Disabled system packages:`, or `Dexopt state:`. If an active stanza contains `versionName` without `versionCode` while a hidden or disabled stanza contains a stale `versionCode`, `_matches_exploratory_installation()` could match the inactive build code.
- **Reproduction:** Synthetic `dumpsys` text lacking an active version but containing `Hidden system packages:` with `versionName=1.0.0` and `versionCode=100` returned `parse_dumpsys_found=False` and `matched_hidden=True`.
- **Remediation:** Reuse `parse_dumpsys_package_version()` inside `_matches_exploratory_installation()`.

#### `OBS-L2` – `record_review()` does not verify `supersedes_review_id` matches the same target

- **Location:** `puma_canvas/observer_store.py:1817-1825`
- **Impact:** When `supersedes_review_id` is supplied, the store verifies that the referenced review row exists, but does not verify that its `target_kind` and `target_id` match the new review. A review for one observation can therefore be linked as superseding a review for a different observation, corrupting revision chain semantics.
- **Reproduction:** Created review `orev-7ee6b53169ab42` for observation A, then called `record_review()` for observation B with `supersedes_review_id` set to review A's identifier; the write succeeded.
- **Remediation:** Reject mismatched `target_kind` or `target_id` with `ValueError` when `supersedes_review_id` is supplied.

#### `OBS-L3` – Overlap detection in HTTP analysis and collect routes is capped at 500 journal entries

- **Location:** `server.py:1055` and `server.py:2711`
- **Impact:** `GET /api/observer/analysis` and `POST /api/observer/checkpoints/collect` both call `journal_store.list_entries(device_id=dev_id, limit=500)`. Because `journal_store.list_entries()` sorts descending by default (`journal_store.py:5570-5572`), devices with more than 500 entries silently lose older overlapping entries from `potentially_affected_actions`.
- **Remediation:** Query entries bounded to the checkpoint interval (`from_iso`/`to_iso`) or paginate without a hard 500-row ceiling, and surface a truncation notice if capped.

#### `OBS-L4` – `_observer_row_in_range()` uses lexicographical comparison and observation-only `date_range` exports omit observer data

- **Location:** `export.py:7047-7062` and `export.py:7090-7102`
- **Impact:** Inside `_collect_journal_export_context()`, `_local_bound_to_utc_iso()` (`export.py:2229, 3688, 3720`) normalises bounds to `.000+00:00`, so standard `date_range` exports containing journal entries worked in testing. However, `_observer_row_in_range()` compares strings directly rather than parsed datetimes, so callers passing `Z`-suffixed bounds misorder `.500+00:00` before `Z` (ASCII `.` is 46, `Z` is 90). Separately, a `date_range` export covering a window containing observations without any `journal_entries` omits `environmental_observations` because `dev_set` and `srun_set` are empty.
- **Reproduction:** Direct `_observer_row_in_range({"occurred_start_utc": "2026-12-31T09:00:00.500+00:00"}, "2026-12-31T09:00:00Z", "", ("occurred_start_utc",))` returned `False`. An observation-only `date_range` export returned `has_env_obs: False`.
- **Remediation:** Parse ISO 8601 timestamps before comparison and handle observation-only `date_range` windows if standalone export coverage is desired.

#### `OBS-L5` – Unscoped reviews render under the first device card alphabetically

- **Location:** `ui/modules/observer-panel.js:1235`
- **Impact:** `const key = r.device_id || (sortedDevIds[0] || "__unscoped__");` attaches any review lacking a `device_id` to the first device alphabetically rather than a dedicated unscoped section, risking minor practitioner confusion on multi-device views.
- **Remediation:** Group empty `device_id` reviews under an explicit unscoped bucket (`"__unscoped__"`) instead of `sortedDevIds[0]`.

#### `OBS-L6` – Minor input-validation and defence-in-depth scrubbing gaps

- **Locations:** `puma_canvas/observer_store.py:1421-1422`, `export.py:70`, `export.py:944`
- **Impact:** `amend_observation()` coerces `expected_revision` with `int(...)` without rejecting Python `bool` (`True`/`False`). In `export.py`, `_scrub_json_value()` strips `"serial"` but not `"device_serial"`, `"raw_serial"`, `"adb_serial"`, or `"udid"` (already stripped upstream by `observer_store._scrub_json_obj()`), and `export._scrub_text()` does not accept registered raw Android serials.
- **Remediation:** Reject `isinstance(body["expected_revision"], bool)` with `ValueError` and align `export.py` stripped-key names with `observer_store._STRIP_DETAIL_KEYS`.

## Documentation, claim honesty, and `AGENTS.md` §3 audit

Audited `docs/observer/OBSERVER_ACCEPTANCE_EVIDENCE.md`, `docs/observer/OBSERVER_ARCHITECTURE_AND_REVIEW.md`, `docs/observer/OBSERVER_PHYSICAL_RUN_CARD.md`, `README.md`, `docs/README.md`, `docs/feature-reference.md`, and `docs/journal.md`.

- **Claim honesty:** All audited documents explicitly distinguish offline and controlled-double verification from pending physical Acceptance Case 12 (`BLOCKED-HARDWARE`), state that checkpoint collection defaults to off, disclaim automatic carrier SMS detection and continuous monitoring, and state that no upstream pull request or issue has been drafted or submitted to Netherlands Forensic Institute (NFI) PUMA.
- **Style and privacy hygiene:** Automated scanning found zero em dashes, zero Latin abbreviations, zero contractions, zero blank table cells, zero British-English spelling violations in prose, and zero private paths, Unique Device Identifiers (UDIDs), private local area network (LAN) Internet Protocol (IP) addresses, or conversation identifiers across all seven files. The 13 `center` regex matches in `README.md` are solely HTML `align="center"` attributes rather than prose. Note one factual update needed after fixing `OBS-M1` through `OBS-M4`: `docs/observer/OBSERVER_ACCEPTANCE_EVIDENCE.md` should continue reflecting actual re-run results once remediation commits land.
- **Cross-Site Scripting (XSS) review (`ui/modules/observer-panel.js`):** All dynamic values rendered into HTML templates were checked; string fields pass through local `esc(...)` and numeric values are coerced or derived from array lengths. No unescaped injection sink was identified.

## Acceptance cases 01–12 review verdict

| Case | Scenario | Independent review verdict | Notes |
| --- | --- | --- | --- |
| 01 | Unsolicited SMS recorded separately with zero Journal count delta | Pass (offline) | Verified in `test_observer_slice_a` and independent probe (`total: 12, manual: 1` unchanged) |
| 02 | Fixed-population comparison excludes environmental items | Pass (offline) | Verified `9/10`, `complete_claim_allowed=False`, carrier SMS isolated |
| 03 | Export separation keeps `manifest.summary` unchanged | Pass (offline) | Verified across manifest, CSV, Excel, HTML, dossier, and JSON-LD |
| 04 | Two devices, runless between-run scope, idempotency, conflict detection | Conditional pass (`OBS-M2`) | Journal bundle scoping passed; companion ZIP leaks unrelated-device runless rows when `device_ids` is omitted |
| 05 | Append-only amend and retract, restart survival, ledger tamper, companion ZIP | Conditional pass (`OBS-M1`, `OBS-M2`) | JSONL tamper caught; silent SQLite column mutation after trigger removal not caught |
| 06 | Observed difference across intermediate failed check | Pass (offline) | Verified `intermediate_failures` preserved and no causation inferred |
| 07 | Equal endpoints across disconnection retain gap warning | Pass (offline) | Verified `values_equal=True` and `stability_proven=False` |
| 08 | Explicit `unsupported` and `permission_denied` without false removal | Pass (offline) | Verified `removal_inferred=False` and `third_party_ios_requires_session` |
| 09 | Strict six-tuple comparator blocks cross-device, cross-epoch, and incompatible methods | Pass (offline) | Verified against all four adversarial mismatch vectors |
| 10 | Overlapping action flagged for matching target only without auto-invalidation | Conditional pass (`OBS-M2`, `OBS-L3`) | Core comparator passed (`auto_invalidated=False`); companion export omits `potentially_affected_actions`, and API lookup caps at 500 entries |
| 11 | Feature disabled by default: legacy parity and zero collector, ADB, or iOS calls | Pass (offline) | Verified `SCHEMA_VERSION=13`, 59 columns, empty-export parity, and zero collector calls when off |
| 12 | Matched physical Android and iOS handset verification | `BLOCKED-HARDWARE` | Pending dedicated physical Android and iOS test handsets and run-card execution |

## Separate platform readiness and overall recommendation

| Platform | Offline assurance status | Physical hardware status | Gate to release |
| --- | --- | --- | --- |
| Android | Offline-verified with four Medium findings (`OBS-M1` to `OBS-M4`) requiring targeted remediation | `BLOCKED-HARDWARE` | Fix `OBS-M1`–`OBS-M4`, re-run observer suites and browser E2E, then complete Case 12 Android run card |
| iOS | Offline-verified on controlled `devicectl`/`xctrace`/non-macOS doubles with the same shared four Medium findings (`OBS-M1` to `OBS-M4`) | `BLOCKED-HARDWARE` | Fix `OBS-M1`–`OBS-M4`, re-run observer suites and browser E2E, then complete Case 12 macOS and iPhone run card |

**Overall recommendation: `CHANGES-REQUIRED`.** The core isolation architecture, epistemic safeguards, append-only triggers, HTTP token enforcement, Demo-mode gating, formula sanitisation, CRLF header handling, and documentation honesty are strong and well designed. Resolving the four bounded Medium findings (`OBS-M1`, `OBS-M2`, `OBS-M3`, and `OBS-M4`) before merging will close the verified tamper-detection, companion-export, scrubbing, and Settings-race gaps; the six Low findings should be addressed in the same pass or tracked explicitly. Physical Acceptance Case 12 remains `BLOCKED-HARDWARE` pending dedicated Android and iOS test handsets.

## Post-remediation verification addendum (31 December 2026)

Following remediation in the uncommitted working tree on top of `b515bd3` (`action_runner.py`, `export.py`, `puma_canvas/observer_store.py`, `tests/test_observer_slice_a.py`, and `ui/modules/workbench-settings.js`), the reviewer independently inspected the diff, ran targeted adversarial re-probes against every closed finding, and re-executed the affected test suites offline (`PUMA_MAP_OFFLINE=1`, `PUMA_RUN_PHYSICAL_ACCEPTANCE=0`, staged read-only `pumapy==7.1.0`, `PUMA_OBSERVER_SCREENSHOT_DIR` omitted).

### Per-finding closure status

| Finding | Severity | Closure status | Independent re-probe evidence |
| --- | --- | --- | --- |
| `OBS-M1` | Medium | Closed | `verify_observer_ledger()` now runs `SELECT *` and recomputes canonical `payload_sha256` from SQLite row columns across all three append-only tables. Clean ledger returned `valid=True` (`entry_count=7`); after dropping all three `BEFORE UPDATE` triggers and mutating `observer_observations.description`, `observer_checkpoints.value`, and `observer_reviews.rationale` while preserving stored `payload_sha256`, verification returned `valid=False` with three digest mismatch errors (one per table). |
| `OBS-M2` | Medium | Closed | `export_observer_companion_package(scenario_run_ids=["srun-1"])` without `device_ids` restricted output to `['dev-a']` and excluded the unrelated runless `dev-b` observation; a nonexistent `scenario_run_ids` query returned zero rows. Single-device and multi-device exports both populated top-level `potentially_affected_actions` (`1` overlapping Chrome action, `auto_invalidated=False`) with journal entries pre-loaded outside `wb.transaction()`. Minor note: `export.py:7317` and `export.py:7344` cap lookups at `limit=5000` (consistent with `OBS-L3`). |
| `OBS-M3` | Medium | Closed | `_all_registered_raw_serials(db)` scrubbed both own (`dev-a`) and sibling (`dev-b`) registered serials across observations, amendments, checkpoints (`target_identifier`, `value`, `detail_code`, and `error_summary`), and reviews (`leaked=False`). |
| `OBS-M4` | Medium | Closed | `ui/modules/workbench-settings.js:996-1010` guards the initial `api("observer/status")` promise with `statusFetchSeq !== obsMutationSeq`, incremented on `obsToggle.onchange`, preventing stale status responses from overwriting a user toggle. Verified by diff inspection, `node --check` (exit `0`), and a clean first-run `tests.test_observer_browser_e2e` pass. |
| `OBS-L1` | Low | Closed (minor residual note) | `action_runner._matches_exploratory_installation()` now splits before column-zero `Hidden system packages:`, `Disabled system packages:`, and `Dexopt state:` headers; all three returned `False` in re-probing. Residual note: unlike `observer_collector.py:52` (`(?mi)^\s*...`), `action_runner.py:156` matches column-zero exact case only, so an indented `"  Hidden system packages:"` synthetic input still matched (`True`). |
| `OBS-L2` | Low | Closed | `record_review()` rejected a `supersedes_review_id` belonging to a different `(target_kind, target_id)` with `ValueError`. |
| `OBS-L3` | Low | Open (non-blocking) | Retained as documented Low note (`server.py:1055, 2711` `limit=500`). |
| `OBS-L4` | Low | Open (non-blocking) | Retained as documented Low note (`export.py:7047-7062, 7090-7102`). |
| `OBS-L5` | Low | Open (non-blocking) | Retained as documented Low note (`ui/modules/observer-panel.js:1235`). |
| `OBS-L6` | Low | Closed (partial; `export.py` note open) | `amend_observation()` rejected both `expected_revision=True` and `expected_revision=False` with `ValueError`. Defence-in-depth alignment in `export.py:70` and `export.py:944` remains a non-blocking Low note. |

### Post-remediation test re-run summary

| Suite or check | Exit code | Elapsed time | Result | Hardware tested |
| --- | --- | --- | --- | --- |
| `node --check ui/modules/workbench-settings.js` | 0 | Not recorded | Syntax OK | Not applicable |
| `tests.test_observer_baseline_proof` | 0 | 0.65 s | 1/1 `OK` (0.432 s unittest) | No |
| `tests.test_observer_slice_a` | 0 | 3.85 s | 9/9 `OK` (3.444 s unittest, including new regression test) | No |
| `tests.test_observer_slice_b` | 0 | 1.63 s | 18/18 `OK` (1.399 s unittest) | No |
| `tests.test_observer_browser_e2e` (staged `PUMA_RESEARCH_ROOT`) | 0 | 37.36 s | 1/1 `OK` (37.219 s unittest; clean first run) | No |
| `tests.test_wave1_exports_markers_ux22` (standalone) | 0 | 2.86 s | 7/7 `OK` (2.420 s unittest) | No |
| `tests.test_docs_integrity` | 0 | 0.36 s | 10/10 `OK` (0.229 s unittest) | Not applicable |
| Physical Acceptance Case 12 | Not applicable | Not applicable | Pending hardware (`BLOCKED-HARDWARE`) | No |

### Updated acceptance verdict and recommendation

- **Open findings:** zero Critical, zero High, zero Medium, three non-blocking Low (`OBS-L3`, `OBS-L4`, `OBS-L5`), plus two minor residual notes (`OBS-L1` indented header regex; `OBS-L6` defence-in-depth key parity in `export.py`).
- **Acceptance cases 01–11:** Pass (offline / controlled doubles).
- **Acceptance case 12:** `BLOCKED-HARDWARE` (both Android and iOS physical run-card executions remain required before claiming hardware verification).
- **Updated overall recommendation:** `APPROVED-WITH-MINOR-FINDINGS` for offline merge readiness of Operation OBSERVER (`feat/observer-0.9.0`), with physical Acceptance Case 12 explicitly retained as `BLOCKED-HARDWARE`.
