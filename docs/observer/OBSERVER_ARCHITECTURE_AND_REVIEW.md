# Operation OBSERVER architecture and critical review

- **Status:** Implemented in working tree and offline-verified on controlled doubles; physical Acceptance Case 12 pending hardware
- **Base revision:** `0.9.0-rc.4` (`3e24fd0e358b`)
- **Schema version:** `canvas.observer/1` (additive tables inside SQLite `SCHEMA_VERSION = 13`)
- **Last updated:** 2026-12-31

## Executive decision

Operation OBSERVER is delivered first as a narrow, self-contained feature inside PUMA Canvas rather than a separate daemon, companion application, or upstream pull request. It adds two tightly scoped capabilities:

1. **Manual external observation recording:** Practitioners can log out-of-scenario handset events (such as an unexpected carrier Short Message Service (SMS) banner, operating system (OS) dialogue, incoming call, or application update notice) without creating fake intended actions or altering Journal scenario and manual-action counts.
2. **Opt-in targeted checkpoint comparison:** Disabled by default, Canvas can collect lightweight, read-only OS and target-application version checkpoints around runs or on explicit request, compare compatible readings over time, surface unobserved gaps honestly, and record append-only practitioner review decisions.

Continuous background monitoring, companion Android or iOS agent applications, automated validity scoring, automatic test invalidation, automatic Universal Serial Bus (USB) reconnection, and upstream submission to Netherlands Forensic Institute (NFI) PUMA are explicitly deferred.

## Verified critical review findings against `3e24fd0e358b`

Before implementing Operation OBSERVER, the baseline `0.9.0-rc.4` checkout (`3e24fd0e358b`) was inspected empirically. Six architectural constraints shaped the design:

1. **Legacy manual entries misrepresent unsolicited events:** Running `tests/test_observer_baseline_proof.py` on unmodified `3e24fd0e358b` (`Ran 1 test in 0.403s`, `OK`) demonstrated that logging an unexpected carrier SMS through `journal_store.add_manual_entry()` assigns `truth_domain` of `"observed"` while still setting `epistemic_stages.intended`, `epistemic_stages.dispatched`, and `epistemic_stages.independently_observed` to `true`, and incrementing Journal totals and manual counts in both list responses and exported manifests:

   ```json
   {
     "carrier_truth_domain": "observed",
     "carrier_entry_kind": "manual_activity",
     "carrier_epistemic_stages": {
       "intended": true,
       "dispatched": true,
       "independently_observed": true
     },
     "list_summary_before": { "total": 11, "manual": 1 },
     "list_summary_after": { "total": 12, "manual": 2 },
     "manifest_summary_before": { "total": 11, "manual": 1 },
     "manifest_summary_after": { "total": 12, "manual": 2 }
   }
   ```

2. **`journal_entries` 59-column lock and `SCHEMA_VERSION = 13`:** The existing `journal_entries` table contains 59 columns under `SCHEMA_VERSION = 13` in `migrations.py`. Extending `journal_entries` with unsolicited-event columns or bumping the migration version would risk breaking legacy databases, queries, and compatibility checks.
3. **Fail-closed package verification allowlist:** `check_package.py` verifies exported full packages against a strict member allowlist (`manifest.json`, `activities.jsonl`, `activities.csv`, `execution-report.xlsx`, `OPEN-FIRST.html`, `SHA256SUMS.txt`, optional `scenario-revision.json`, `INTEGRITY_NOTES.txt`, `host-attempts.jsonl`, `phone-observations.jsonl`, and listed `artefacts/` entries). Adding extra top-level files into existing full Journal ZIP archives would cause `check_package.py` to reject those archives as containing unexpected files.
4. **`environment_lifecycle_events` monotonicity limit:** `journal_store.record_environment_lifecycle_event()` enforces epoch monotonicity specifically for `snapshot_restored` events and is tied to reset and clock-offset lifecycle transitions. It is not suited to unsolicited observations, repeated read-only checkpoint readings, or failed checks.
5. **Launcher environment-variable stripping:** `Start-PUMA-Canvas.ps1` removes inherited `GIT_*`, `PYTHON*`, and `PUMA_*` environment variables on startup (`Get-ChildItem Env: | Where-Object Name -Match '^(GIT_|PYTHON|PUMA_)'`). Persisted feature gating therefore lives in SQLite (`observer_settings`) rather than relying solely on environment variables. The `PUMA_OBSERVER_CHECKPOINTS` override remains available for controlled scripts and direct server launches.
6. **USB disruption risk in `reconnect_device()`:** `puma_canvas/farm_service.py` defines `reconnect_device()`, which executes `adb -s <serial> reconnect` for USB handsets (and `adb connect <endpoint>` for wireless Android Debug Bridge (ADB) targets). Automatic checkpoint collection must never call `reconnect_device()`, launch Appium or WebDriverAgent (WDA), open target applications, or run full package inventories.

## Architecture summary

### Separate append-only storage and fail-closed ledger

Operation OBSERVER creates four additive tables via `puma_canvas/observer_store.py` (`ensure_schema()`), called from `migrations.py` while keeping `SCHEMA_VERSION = 13` and leaving `journal_entries` completely untouched:

| Table | Mutability | Purpose |
| --- | --- | --- |
| `observer_observations` | Append-only (`BEFORE UPDATE` and `BEFORE DELETE` abort triggers) | Unsolicited external observations with revision chains (`root_observation_id`, `supersedes_observation_id`, `revision_n`), retractions, verbatim timezone offsets, and scrubbed attachment references |
| `observer_checkpoints` | Append-only (`BEFORE UPDATE` and `BEFORE DELETE` abort triggers) | Point-in-time OS and target-application version or build readings recording SHA-256 digests rather than raw serials or Unique Device Identifiers (UDIDs) |
| `observer_reviews` | Append-only (`BEFORE UPDATE` and `BEFORE DELETE` abort triggers) | Practitioner review decisions (`disposition`, `rationale`, `affected_action_ids`, `original_snapshot`) with superseding revision links |
| `observer_settings` | Mutable key-value configuration | Stores persisted `checkpoints_enabled` boolean (default `false`) with timestamp and actor metadata |

Every mutating write to `observer_observations`, `observer_checkpoints`, or `observer_reviews` appends an entry to the dedicated hash-chained ledger under `DATA/observer/ledger.jsonl` (and updates `ledger_manifest.json`) before executing the SQLite `INSERT`. If ledger persistence fails, the database write aborts (fail-closed behaviour). Evidence attachments are stored under `DATA/observer_attachments/`, restricted to allowed suffixes and size limits (15 MB per file, 20 MB per write), checked against symlink, reparse-point, and traversal paths, and re-read for SHA-256 verification.

Observer timestamp parsing uses strict ISO 8601 handling (`_parse_strict_iso()`) rather than `journal_store._parse_iso()`. Explicit timezone offsets (such as `+01:00`, `-05:00`, or `Z`) are stored verbatim in `observed_tz_offset` and `occurred_tz_offset`, and naive timestamps remain explicitly marked with no fabricated offset.

### Six-status taxonomy and six-tuple comparator

Targeted checkpoint readings emitted by `puma_canvas/observer_collector.py` record one of six explicit statuses so missing data is never silently dropped or confused with removal:

| Status | Meaning |
| --- | --- |
| `observed` | Value read directly by the targeted collector method |
| `unavailable` | Device or field absent, offline, or omitted by the tool (for example `xctrace` omitting `os_build`) |
| `unsupported` | Platform or target cannot be read without a session or unsupported host (for example `third_party_ios_requires_session` on iOS or non-macOS host) |
| `permission_denied` | Device unauthorised in ADB or pairing rejected/denied on iOS |
| `failed` | Collection attempt timed out, raised an error, or received an invalid package identifier |
| `not_requested` | Explicit placeholder when a field or target was not queried |

Comparisons in `analyse_device_checkpoints()` only compare `observed` readings sharing an identical six-tuple key:

```text
(device_id, device_epoch_id, platform, target_identifier, field, compatible_collection_method)
```

This prevents cross-device, cross-epoch, cross-platform, and incompatible-method comparisons. When two observed values differ across an interval `[interval_start_utc, interval_end_utc]`, the analyser reports an **observed difference only** (never claiming causation or an inferred update timestamp), records any intermediate non-observed readings, and lists overlapping non-lifecycle `journal_entries` matching the same device, epoch, and target as potentially affected actions without invalidating them. Equal endpoints across a time gap, reconnect boundary, or intermediate failure explicitly report `stability_proven: false` ("Equal endpoints do not prove uninterrupted stability").

### Collector safety boundaries

- **Android (`collect_android_checkpoint`):** Runs `adb -s <serial> get-state`, a single delimited `getprop` batch for five OS fields (`os_version`, `os_build`, `build_fingerprint` with `ro.system.build.fingerprint` fallback tagged distinctly, `security_patch`, and `api_level`), and `dumpsys package <pkg>` strictly for validated target package names. Strips `Hidden system packages:`, `Disabled system packages:`, and `Dexopt state:` sections and ignores `1970-*` placeholder timestamps. Never runs `dumpsys package packages`, never launches apps, never starts Appium, and never calls `adb reconnect`.
- **iOS (`collect_ios_checkpoint`):** On non-macOS hosts emits `unsupported` (`ios_host_not_macos`). On macOS reads existing `ios_discovery.discover_ios_devices()` output (`devicectl` or `xctrace`) for `os_version`, `os_build`, and OS-derived bundled Apple app versions (`is_os_derived: true`). Third-party iOS applications always emit `unsupported` with `detail_code="third_party_ios_requires_session"` because reading their versions requires an active session. Never launches WDA or apps.
- **Runner metadata hardening:** `action_runner.py` tags user-supplied Appium `platformVersion` capability fallbacks as `appium_capability_unverified` and records `observed_app_build` alongside `observed_app_version`, which `puma_canvas/engine/result_recording.py` forwards to `version_policy`.

### Feature gating and user interface surfaces

- **Default off:** `observer_settings.checkpoints_enabled` defaults to `false`. When disabled, `scenario_engine.py` skips `before_run` and `after_run` hooks with zero collector, ADB, or iOS calls. When enabled, hooks run around scenario execution before releasing device leases (`collect_checkpoint_safe()`).
- **Environment override:** `PUMA_OBSERVER_CHECKPOINTS=0` or `PUMA_OBSERVER_CHECKPOINTS=1` overrides the persisted SQLite toggle for scripted or direct launches.
- **User interface (`ui/modules/observer-panel.js`):** Exposes **Observer checkpoint collection** in Settings > General (`[data-settings-card="observer"]`), **Record observation** buttons in Device Manager (selected phone inspector > **Actions**, `[data-fm-record-obs]`), the phone configuration modal (`[data-dev-record-obs]`), the run overlay (`#run-overlay-record-obs-btn`), and the test stepper (`#test-record-obs-btn`), plus the **Environment** subview tab (`[data-ov-subview="environment"]`, `#ov-env-pane`) inside PUMA Journal for inspecting observations, revision histories, version differences, gaps, unsupported checks, practitioner review decisions, manual checkpoint checks, and companion exports. Destructive or accidental-submit risk is mitigated by setting initial focus on **Cancel** (`[data-obs-cancel]`) inside `<dialog class="obs-dialog">` modals.
- **Hypertext Transfer Protocol (HTTP) Application Programming Interface (API):** All endpoints under `/api/observer/` require `X-PUMA-Token`: `GET /api/observer/status`, `GET /api/observer/observations`, `GET /api/observer/checkpoints`, `GET /api/observer/analysis`, `GET /api/observer/reviews`, `POST /api/observer/settings`, `POST /api/observer/observations`, `POST /api/observer/observations/<id>/amend`, `POST /api/observer/checkpoints/collect`, `POST /api/observer/reviews` (enforcing `caller_kind="practitioner"` server-side), and `POST /api/observer/export`.

### Exports and compatibility

- **Dedicated companion ZIP (`POST /api/observer/export`):** Produces `<stem>-environment-observations.zip` containing `environment-observations.jsonl`, `observer-checkpoints.jsonl`, `observer-analysis.json`, `observer-reviews.jsonl`, `environment-manifest.json`, and `SHA256SUMS.txt`. All outputs are secret-scrubbed and free of raw device serials and UDIDs.
- **Non-breaking Journal export additions:** When observer records exist for the selected scope, `export.py` adds an `environmental_observations` block to `manifest.json`, optional **Environmental Observations** and **Version Checkpoints** sheets in Excel workbooks, an unsolicited-observations section in `OPEN-FIRST.html` and `gtd-dossier.html`, and `puma:EnvironmentalObservation` and `puma:ObserverReview` nodes in CASE/UCO JavaScript Object Notation for Linked Data (JSON-LD). When no observer records exist, legacy exports stay structurally identical. `manifest.summary` counts always exclude unsolicited observer records.

## Attribution table

| Layer | Ownership | Contributions used or added |
| --- | --- | --- |
| NFI PUMA (`pumapy==7.1.0`, commit `2692ddc896c624d12ea8f8c877948992375cb877`) | Upstream dependency (unmodified) | Android and iOS `StateGraph` models, UI selectors, action implementations, and native `.gtl` logging |
| PUMA Canvas (`0.9.0-rc.4`, commit `3e24fd0e358b`) | Existing repository foundation | SQLite `SCHEMA_VERSION = 13` store, `AppendOnlyLedger` (`execution_ledger.py`), `ios_discovery.py`, `version_policy.py`, `journal_store.py`, `check_package.py`, Export Hub, Device Manager, Journal shell, and Sanzo Wada No. 179 theme tokens |
| Operation OBSERVER | Added in this branch | `observer_store.py`, `observer_collector.py`, `ui/modules/observer-panel.js`, additive `/api/observer/*` routes, Settings toggle, Journal **Environment** tab, Record/Amend/Review modals, companion ZIP exporter, non-breaking Journal export sections, `observed_app_build` plumbing, `appium_capability_unverified` tagging, installer manifest updates, tests, and OBSERVER documentation |

## Upstream proposal assessment (not drafted or submitted)

No upstream pull request or issue has been drafted or submitted to NFI PUMA. If physical Case 12 testing reveals a reusable upstream benefit, only two narrow items warrant consideration for upstream contribution:

1. A session-less, read-only targeted Android OS property and single-package version/build reader helper (without full package enumeration or Appium startup).
2. Optional `CFBundleVersion` and `BuildVersion` metadata fields alongside existing iOS version reporting when a session is already active.

Device discovery orchestration, the six-status taxonomy, append-only SQLite and ledger storage, six-tuple interval comparison, Journal separation, companion export packaging, and practitioner review workflows belong strictly inside PUMA Canvas.

## Rollback procedure

1. **Immediate operational rollback (no data removal):** Open **Settings** > **General** and turn off **Observer checkpoint collection**. Canvas immediately stops running `before_run` and `after_run` checkpoint hooks while keeping all previously recorded observations, checkpoints, and reviews readable for audit.
2. **Code rollback:** Check out or redeploy the `0.9.0-rc.4` baseline (`3e24fd0e358b`). Because `SCHEMA_VERSION` remains `13`, `journal_entries` was never altered, and observer records sit in separate tables and under `DATA/observer/`, rolling back the application leaves `journal_entries`, `device_epochs`, `version_policy` tables, and historical exports intact.

## Separate Android and iOS readiness

| Platform | Offline status (31 December 2026) | Physical hardware status | Remaining gate |
| --- | --- | --- | --- |
| Android | Offline-verified via unit tests, HTTP checks, and controlled headless Chrome End-to-End (E2E) doubles | Pending hardware (`BLOCKED-HARDWARE`) | Acceptance Case 12 matched physical run card |
| iOS | Offline-verified via unit tests (`devicectl`, `xctrace`, pairing denial, non-macOS host, third-party `unsupported`) and controlled headless Chrome E2E double | Pending hardware (`BLOCKED-HARDWARE`) | Acceptance Case 12 matched physical macOS and iPhone run card |
