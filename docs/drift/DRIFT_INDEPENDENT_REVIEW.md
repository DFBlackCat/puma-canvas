# Operation DRIFT independent assurance review (`0.9.0-rc.4`)

This document records the Wave 6 independent assurance review for **Operation DRIFT | PUMA Canvas `0.9.0-rc.4`**, evaluating original Foundation **Gate I: Independent assurance**.

| Field | Value |
| --- | --- |
| Release candidate | `0.9.0-rc.4` (`preliminary_v1_candidate`) |
| Branch reviewed | `feat/drift-0.9.0-rc4` |
| Base revision | `af51210febcb1ce00a7a20f4fd08c5675a962ea7` (`0.9.0-rc.3`) |
| Head revision | `3494aea63235993feefb00e6fdd7c3b8eb9cc042` |
| Commits audited | `7b78adc`, `7d999c5`, `a2ad1f6`, and `3494aea` |
| Upstream pin | `pumapy==7.1.0` (`2692ddc896c624d12ea8f8c877948992375cb877`, read-only) |
| Canonical source archive | `PUMA-Canvas-0.9.0-rc.4-Source-3494aea63235.zip` (`4597343` bytes, 395 files) |
| Review date | 31 December 2026 |
| Gate I verdict | `PASS-WITH-MINOR-FINDINGS` (zero Critical, zero High, one Medium, seven Low) |
| Gate J status | `BLOCKED-HARDWARE` (physical Mac and iPhone trial not executed) |

## Independence statement and scope

The Wave 6 reviewer authored no code, tests, scripts, or prior documentation in Operation DRIFT. All inspection, code execution, adversarial probes, archive verification, and prose audits were executed independently against the committed `feat/drift-0.9.0-rc4` head (`3494aea`) and the canonical source archive, leaving source files, tests, scripts, sibling repositories, and staged upstream `pumapy==7.1.0` unmodified.

Review coverage comprised:

- Four commits (`7b78adc`, `7d999c5`, `a2ad1f6`, and `3494aea`; 59 files changed, 9208 insertions, and 247 deletions).
- Security-critical runtime, persistence, validation, authorisation, scheduling, export, HTTP, user interface (UI), and launch-helper modules:
  - `puma_canvas/version_policy.py`
  - `migrations.py`, `action_runner.py`, and `puma_canvas/engine/result_recording.py`
  - `puma_canvas/engine/validator.py`, `puma_canvas/normal_readiness.py`, `scenario_engine.py`, `puma_canvas/normal_admission.py`, and `puma_canvas/engine/scheduler.py`
  - `journal_store.py`, `export.py`, and `server.py`
  - `ui/modules/run-controls.js`, `ui/modules/workbench-settings.js`, `ui/journal/inspector.js`, `ui/journal/row.js`, `ui/modules/journal-workspace.js`, and `ui/canvas.js`
  - `scripts/mac_launch_rc4.sh`, `Start-Canvas-Mac.command`, `Install-PUMA-Canvas-Native.ps1`, `Review-PUMA-Canvas-Install.ps1`, and `scripts/build-mac-acceptance-kit.py`
- Documentation and privacy hygiene across `docs/drift/*.md` and `git diff af51210..HEAD`.
- Archive checksum, manifest parity, POSIX metadata, line-ending, and exclusion checks on `PUMA-Canvas-0.9.0-rc.4-Source-3494aea63235.zip`.
- Read-only verification of six controlled browser end-to-end (E2E) screenshot and receipt digests referenced in [DRIFT_TEST_EVIDENCE_INDEX.md](DRIFT_TEST_EVIDENCE_INDEX.md).

## BEDE assurance status disclosure

Read-only inspection of the BEDE assurance status document (`RELEASE_STATUS.md`) confirms BEDE remains at **`OFFLINE REFERENCE PASS; LIVE COMMISSIONING HOLD`**. Its offline reference checks ran only with the Python standard library and temporary synthetic Git repositories under Linux, and live commissioning gates (Windows process control, provider authentication, real review identities, adversarial containment, comparative evaluation, and PUMA release acceptance) remain unverified. No BEDE claim is promoted into this review, and offline automated passes here do not constitute unattended production assurance.

## Executed verification evidence

All automated checks below were executed independently on Windows with `PUMA_MAP_OFFLINE=1`, `PUMA_RUN_PHYSICAL_ACCEPTANCE=0`, and read-only staged upstream `pumapy==7.1.0` on `PYTHONPATH`. No physical Apple Silicon Mac, physical iPhone, or live Android Debug Bridge (ADB) command was invoked.

| Evidence class | Command or check | Exit code | Elapsed time | Exact outcome | Limitations |
| --- | --- | --- | --- | --- | --- |
| Automated unit tests (offline) | `python -m unittest tests.test_version_policy -v` | `0` | `1.295 s` (`1.088 s` runner) | `12` ran, `12` passed, `0` skipped, `0` failed, `0` errors | Pure logic, SQLite persistence, and mocked runner paths |
| Automated unit tests (offline) | `python -m unittest tests.test_drift_rc3_repro -v` | `0` | `11.917 s` (`11.598 s` runner) | `5` ran, `5` passed, `0` skipped, `0` failed, `0` errors | Synthetic iOS device double and inert upstream driver |
| Automated unit tests (offline) | `python -m unittest tests.test_drift_authorisation_and_exceptions -v` | `0` | `11.766 s` (`11.472 s` runner) | `6` ran, `6` passed, `0` skipped, `0` failed, `0` errors | Offline test doubles; real WebDriverAgent (WDA) untested |
| Controlled browser doubles | `python -m unittest tests.test_drift_browser_e2e -v` (screenshot override omitted) | `0` | `26.358 s` (`26.205 s` runner) | `1` ran, `1` passed, `0` skipped, `0` failed, `0` errors | Headless Chromium with controlled macOS and iOS doubles |
| MSYS2 POSIX shell checks | `python -m unittest tests.test_mac_launch_rc4 -v` | `0` | `3.786 s` (`3.688 s` runner) | `8` ran, `8` passed, `0` skipped, `0` failed, `0` errors | Git Bash on Windows; not Finder, Gatekeeper, or macOS Bash 3.2 |
| Documentation integrity | `python -m unittest tests.test_docs_integrity -v` | `0` | `0.252 s` (`0.154 s` runner) | `10` ran, `10` passed, `0` skipped, `0` failed, `0` errors | Structural checks only; human prose review recorded separately |
| Export and UX-22 regression | `python -m unittest tests.test_wave1_exports_markers_ux22 -v` | `0` | `2.848 s` (`2.423 s` runner) | `7` ran, `7` passed, `0` skipped, `0` failed, `0` errors | Synthetic and minimal Node stub checks |
| Adversarial stdin probes | Direct probes against `version_policy.py`, `scenario_engine.py`, `server.py`, `export.py`, and `action_runner.py` | `0` | Under `5 s` | Confirmed all `DR-06` boundaries and surfaced findings `F-01`, `F-02`, and `F-04` | No temp files written inside the repository |
| Archive verification | Secure Hash Algorithm 256-bit (SHA-256), manifest parity, POSIX mode, line-ending, and exclusion checks | `0` | Under `2 s` | `395/395` manifest match (`254` non-UI, `141` UI), `0` hash mismatches, `11/11` scripts `create_system=3`/`0o755`/zero carriage return (CR) | Windows-built archive; macOS `ditto -x -k` extraction untested |
| Physical hardware (`DR-10`) | Physical Apple Silicon Mac and trusted iPhone trial | Not applicable | Not applicable | `BLOCKED-HARDWARE` (not executed) | Required before any production or public release claim |

Total across the seven executed `unittest` modules: **49 ran, 49 passed, 0 skipped, 0 failed, 0 errors**. The prior full 777-test offline discovery suite recorded in [DRIFT_TEST_EVIDENCE_INDEX.md](DRIFT_TEST_EVIDENCE_INDEX.md) was not re-executed during this targeted Gate I review.

### Canonical archive verification summary

- `PUMA-Canvas-0.9.0-rc.4-Source-3494aea63235.zip` size: `4597343` bytes.
- Computed SHA-256: `fc33e786f8c61c2102976c65fb3aa28ec5f83814f7d1fcd6ace20e603ecfa8b8` (matches both `.zip.sha256` and manifest `archive_sha256`).
- Manifest metadata: `version == "0.9.0-rc.4"`, `source_git_commit == "3494aea63235993feefb00e6fdd7c3b8eb9cc042"`, `VERSION` inside archive equals `0.9.0-rc.4`.
- Entry parity: 395 archive entries matching 254 `canvas_non_ui_files` plus 141 `ui_files` entries with zero missing, zero extra, and zero SHA-256 mismatches.
- Shell scripts: all 11 `.sh` and `.command` files carry `create_system == 3`, permission mode `0o755`, and zero CR bytes.
- Exclusions: confirmed absence of `full_offline_wave5.log`, `.git/`, `__pycache__/`, `.pyc`, `.db`, `.sqlite`, `.p8`, `.mobileprovision`, screenshot directories, `drift_e2e` receipts, and `data/` folders.
- All six external screenshot and receipt files referenced in [DRIFT_TEST_EVIDENCE_INDEX.md](DRIFT_TEST_EVIDENCE_INDEX.md) match their recorded byte lengths and SHA-256 digests.

## `DR-01` through `DR-10` closure register

| Requirement | Status after Gate I review | Basis | Notes |
| --- | --- | --- | --- |
| `DR-01` | `CLOSED-OFFLINE` | `tests.test_drift_rc3_repro` (`5/5 OK`), `tests.test_version_policy` (`12/12 OK`) | Bundled iOS operating system (OS)-derived drift surfaced at preflight; unauthorised runtime remains strict |
| `DR-02` | `CLOSED-OFFLINE` | `tests.test_drift_authorisation_and_exceptions` (`6/6 OK`), code audit | Exact-match stays strict; Cancel on known mismatch dispatches zero runs |
| `DR-03` | `CLOSED-OFFLINE` | `tests.test_drift_authorisation_and_exceptions` (`6/6 OK`), `action_runner.py` audit | Late failure review, linked **Run once**, and re-prompting verified |
| `DR-04` | `CLOSED-OFFLINE` | `tests.test_drift_authorisation_and_exceptions` (`6/6 OK`), `scenario_engine.py` audit | Non-destructive recovery across three-step, three-iteration, partial, and uncertain runs; see `F-03` |
| `DR-05` | `CLOSED-OFFLINE` | `tests.test_drift_authorisation_and_exceptions`, `tests.test_version_policy`, direct `export.py` probe | Restart survival, invalidation matrix, Forget revocation, and CSV, XLSX, and JSON-LD parity verified |
| `DR-06` | `CLOSED-WITH-NOTES` | `tests.test_drift_authorisation_and_exceptions`, independent adversarial probes | All security controls held; see `F-01`, `F-02`, and `F-04` |
| `DR-07` | `CLOSED-OFFLINE` | `tests.test_drift_authorisation_and_exceptions`, direct `version_policy.py` and `export.py` probes | No OS fallback for third-party iOS or Android; `android_release` blank for iOS |
| `DR-08` | `CLOSED-DOUBLES` | `tests.test_drift_browser_e2e` (`1/1 OK`, `26.205 s`), hash-verified screenshots | Controlled macOS and iOS doubles in headless Chrome only |
| `DR-09` | `CLOSED-SHELL` | `tests.test_mac_launch_rc4` (`8/8 OK`), `scripts/mac_launch_rc4.sh` audit, archive check | Verified in MSYS2 Git Bash and ZIP inspection; see `F-06` |
| `DR-10` | `BLOCKED-HARDWARE` | [DRIFT_MAC_RUN_CARD.md](DRIFT_MAC_RUN_CARD.md) reviewed | Physical Apple Silicon Mac and iPhone acceptance trial not yet executed |

## Negative-control and adversarial verdict table

| Control | Verdict | Independent evidence |
| --- | --- | --- |
| `unknown`, `stale`, and `conflicting` observations cannot be approved as known mismatch | `PASS` | `evaluate_node_version_decision()` returned `action_eligible=False`, `exception_eligible=False`, and `remember_eligible=False` for all three; `create_local_version_exception()` raised `PermissionError`; `_grant_binding(..., require_known_mismatch=True)` and `_drift_validation()` refuse non-confirmed states; UI disables **Start run** |
| Unsupported actions and unrelated blockers remain blocking even with an active remembered exception | `PASS` (`NOTE`: `F-02`) | `evaluate_node_version_decision()` with `unrelated_blockers=["offline"]` returned `remembered_exception_active=False` and `action_eligible=False`; `start_scenario_execution()` rejects via `val["valid"]` and `quick_run_eligible`; see `F-02` for premature `last_used_at` update in `_validation_for_execution()` |
| Strict or pinned bench profiles block **Remember for this configuration** and ignore existing remembered exceptions | `PASS` | `strict_profile=True` returned `remember_eligible=False`, `remembered_exception_active=False`, and `action_eligible=False`; `scenario_engine.create_version_exception()` raises `PermissionError` when `_is_strict_bench_active()` is true; UI disables the radio option and button |
| Stale or expired, replayed, mismatched-digest, and concurrent single-use grants cannot be reused or double-dispatched | `PASS` | `_EXPLORATORY_GRANTS.pop(grant, None)` executes under `_GRANT_LOCK`; eight-thread race probe yielded exactly `1` winner; expired grant raised `PermissionError`; tampered `config_digest` in SQLite was rejected by `find_matching_exception()` |
| Live runtime `approval_version_changed` refuses execution when observed version shifts between approval and execution | `PASS` | `action_runner.py:1454–1552` sets `outcome_status="approval_version_changed"`, `execution_stage="pre_activity_not_started"`, `retry_eligible=False`, and returns exit `2`; `scheduler.py:834–839` halts the device regardless of `on_failure`; verified by `test_live_version_changed_after_approval_refuses_exit_2_and_persists_observation` |
| `local_version_exceptions` rows are purged on RC2 or RC3 profile import and never exported in CSV, XLSX, or JSON-LD | `PASS` | `scripts/mac_launch_rc4.sh:384–439` deletes all rows from `local_version_exceptions` across copied SQLite files (skipping symlinks); `git grep` confirms zero references to `local_version_exceptions` in `export.py`; direct CSV, XLSX, and JSON-LD probes confirmed absence |
| Third-party iOS apps (`ios_whatsapp`, `ios_telegram`) never use iOS `os_version` fallback | `PASS` | Both returned `("unknown", is_os_derived=False, exception_eligible=False, remember_eligible=False, requires_consent_to_observe=True)`; `record_version_observation()` returned `None` when given `ios_os_derived_bundled_app` for `ios_whatsapp` |
| Raw device serials or Unique Device Identifiers (UDIDs) are never persisted in `device_version_observations` or `local_version_exceptions` | `PASS` (`NOTE`: `F-01`) | Full JSON row dumps confirmed the synthetic UDID was absent and its SHA-256 hex digest was stored in both tables; see `F-01` for `dev["serial"]` fallback when `hardware_serial` is blank |
| All new HTTP routes enforce `X-PUMA-Token` and protect Demo mode | `PASS` (`NOTE`: `F-04`) | In-process `ThreadingHTTPServer` returned HTTP `403` without token and HTTP `403` with wrong token on `GET /api/version-exceptions`, `POST /api/version-exceptions`, `DELETE /api/version-exceptions/<id>`, `POST /api/version-exceptions/<id>/forget`, and `POST /api/scenarios/prepare-mismatch-recovery`; Demo mode returned HTTP `403` on mutating routes; `_trusted()` enforces loopback origin |
| `ui/modules/run-controls.js` keeps `Start run` blocked if neither **Run once** nor **Remember for this configuration** is selected | `PASS` | Lines `1930–1937` reject dispatch when `needsDriftDecision && !chosenDriftMode`, display a prompt message, and move focus to the radio option or **Cancel** |
| Direct `export.py` parity on exploratory CSV, JSON-LD, and XLSX rows | `PASS` | Confirmed columns `Version Decision Mode`, `Observation Label`, `Remembered Exception ID`, and `Parent Scenario Run ID`; JSON-LD emitted `puma:artefactVerificationClaim == "none_exploratory_only"`, `puma:exploratoryVersionDrift == true`, and `puma:isOsDerived == true`; `android_release` blanked on iOS and preserved (`15`) on Android |
| `DRIFT_MAC_RUN_CARD.md` operational safety checks | `PASS` | Explicitly forbids `git pull` on unpublished branch; runs Safari `Visit URL` to a reachable URL first; separates Apple Maps `Search place` (`Enderby`) and `Get directions` (`Warwick`, `CAR`); forbids turn-by-turn navigation; warns not to assume `Enderby` is the route origin |
| Privacy hygiene across `docs/drift/*.md` and `git diff af51210..HEAD` | `PASS` | Zero real UDIDs, Team IDs, personal filesystem paths, private LAN IP addresses, or conversation identifiers found; only synthetic RFC 5737/placeholder IDs and the WebSocket RFC 6455 GUID appeared |

## Severity-ranked findings

No **Critical** or **High** findings were identified.

| ID | Severity | Location | Finding | Reproduction or evidence | Recommended remediation |
| --- | --- | --- | --- | --- | --- |
| `F-01` | Medium | `puma_canvas/version_policy.py:176–178`, `puma_canvas/version_policy.py:772`, `puma_canvas/engine/result_recording.py:483`, `scenario_engine.py:2065–2066` | `_extract_hardware_serial_sha256()` and `has_strong_serial` fall back to `dev["serial"]` when `hardware_serial` is blank. On wireless ADB targets whose `serial` is an `IP:port` string, `hardware_serial_sha256` hashes a mutable network endpoint rather than hardware identity. (Raw serials are still never persisted, and `device_id`, `epoch_id`, and `endpoint_sha256` mitigate cross-device reuse; conversely, a device record carrying only pre-hashed `hardware_serial_sha256` fails closed at line `772`.) | Direct probe with `serial="192.0.2.55:5555"`, `hardware_serial=""`, `device_origin="physical"`, and `origin_provenance="adb_discovery"` returned `remember_eligible: True` and `hardware_serial_sha256 == endpoint_sha256 == SHA-256("192.0.2.55:5555")`. Pre-hashed-only probe returned `remember_eligible: False`. | Reject `IP:port` and `emulator-*` values in `_extract_hardware_serial_sha256()` and `has_strong_serial` (or require explicit `hardware_serial` / `hardware_serial_sha256` for Android wireless endpoints); accept pre-hashed `hardware_serial_sha256` + `endpoint_sha256` consistently where origin provenance is verified. |
| `F-02` | Low | `scenario_engine.py:2269–2305` | Inside `_validation_for_execution()`, the remembered-exception path re-evaluates `version_policy.evaluate_plan_versions()` without `unrelated_blockers_by_node` and updates `local_version_exceptions.last_used_at` before `start_scenario_execution()` rejects the run on `val["valid"]` or `quick_run_eligible`. Execution remains blocked, so this is an audit-trail accuracy defect rather than a bypass. | Probe with an offline iOS device and active remembered exception produced `val_valid: False`, `val_rem_exc_active_in_validator: [False]`, `binding_returned: True`, and stamped `last_used_at` to `2026-12-31T12:23:28.080+00:00`. | Only update `last_used_at` after `val["valid"]` and `quick_run_eligible` pass (or pass `unrelated_blockers_by_node` into the re-evaluation query). |
| `F-03` | Low | `ui/modules/run-controls.js:2139–2177` | In `openMismatchRecoveryModal()`, **Review linked new attempt** remains enabled when `selectableSteps` is empty (for example when all prior steps are `uncertain`), and clicking it invokes `runScenario(null, "", { parentScenarioRunId })`, opening full-plan preflight review. No automatic replay or dispatch occurs because preflight validation and confirmation still apply. | Code inspection of `chosenIds.length` fallback (`else { void runScenario(null, "", { parentScenarioRunId: resolvedRunId }); }`). | Disable **Review linked new attempt** (or show an explicit warning) when `rec.has_uncertain` is true and no safe unstarted steps exist. |
| `F-04` | Low | `server.py:2545–2546` versus `scenario_engine.py:2401–2402` | `server.py` calls `int(raw_ttl)` before `create_version_exception()` checks `isinstance(ttl_days, bool)`. JSON `"ttl_days": true` silently coerces to `1` day instead of returning HTTP `400` (`false` coerces to `0` and fails range validation with HTTP `400`). Fail-narrower impact only. | Direct expression check confirmed `int(True)` produces `1` (`bool` is `False`). | Reject `isinstance(raw_ttl, bool)` in `server.py` before calling `int(raw_ttl)`. |
| `F-05` | Low | `journal_store.py:1798–1812` | The malformed-JSON exception fallback branch of `_row_to_dict()` resets six new version-decision fields but omits `d["pinned_version"] = ""` (present in the other two branches at lines `1729` and `1775`). | Diff inspection of `journal_store.py`. | Add `d["pinned_version"] = ""` in the exception fallback branch. |
| `F-06` | Low | `scripts/mac_launch_rc4.sh:196`, `scripts/mac_launch_rc4.sh:237–241`, `scripts/mac_launch_rc4.sh:456` | `for entry in ${PY_CAND_LIST}` relies on `IFS=$'\n'` without disabling pathname expansion (`set -f`), so glob characters in custom paths could expand. `probe_python_candidate()` imports `plistlib` without parsing a minimal XML property list to catch broken `pyexpat` shared libraries, and `cp -R` import assumes the source RC2 or RC3 server is stopped so SQLite Write-Ahead Log (WAL) files are quiescent. | Code inspection and Python `3.12` source check (`plistlib._PlistParser.parse` check returned `False` for inline `expat` reference). | Wrap the candidate loop in `set -f`/`set +f`, parse a minimal XML bytes payload in `probe_python_candidate()`, and note stopping older servers before `--import-rc3-data` or `--import-rc2-data` in operator guidance. |
| `F-07` | Low | `docs/drift/DRIFT_MAC_RUN_CARD.md:15`, `docs/drift/DRIFT_ROOT_CAUSE_REPORT.md:15`, `docs/drift/DRIFT_TEST_EVIDENCE_INDEX.md:74` | `UDID` is expanded as "Universal Device Identifier" instead of Apple's standard term "Unique Device Identifier". | Manual prose audit of `docs/drift/*.md`. | Replace with "Unique Device Identifier" during post-review documentation refresh. |
| `F-08` | Low | `docs/drift/DRIFT_GATE_DECISION.md:23,28,36`, `docs/drift/DRIFT_TEST_EVIDENCE_INDEX.md:57–64,104–110`, `docs/README.md:55`, `ui/modules/run-controls.js:669,1832`, `scenario_engine.py:2241–2246` | Pre-sign-off transition wording remains `PENDING Wave 6` in two DRIFT documents (expected before Gate I closes); `docs/README.md:55` uses all-capitals `FOUNDATION`; `ui/modules/run-controls.js:669` uses an em dash in UI text and line `1832` retains a `Ready to run` badge pill during an unapproved known mismatch (run remains blocked until a radio option is selected); `scenario_engine.py:2241–2246` labels a single-use grant dispatch `exploratory_remembered` if a matching remembered exception already exists (UI does not offer **Run once** in that state). | Diff and manual prose review across `docs/drift/*.md`, `docs/README.md`, `ui/modules/run-controls.js`, and `scenario_engine.py`. | Update Gate I status lines after review sign-off; optionally refine the UI badge text, em dash, and grant-mode label in a follow-up patch. |

## Prose and formatting compliance note

Automated scanning of `docs/drift/*.md` found zero em dashes, zero contractions, zero Latin abbreviations (`e.g.`, `i.e.`, `etc.`), zero American spellings (`authorization`, `behavior`, `artifact`, and similar checked terms), zero blank table cells, zero trailing heading punctuation, zero exclamation marks, and zero private identifiers or paths. Minor items `F-07` (`UDID` expansion) and `F-08` (transition wording and `FOUNDATION` casing in `docs/README.md`) are logged above.

## Gate I verdict and controlled physical-trial decision

- **Original Foundation Gate I (`Independent assurance`):** **`PASS-WITH-MINOR-FINDINGS`**. Zero **Critical** and zero **High** defects were found. All `DR-06` negative controls, single-use grant atomicity, strict bench enforcement, runtime `approval_version_changed` refusal, `X-PUMA-Token` authentication, non-export of `local_version_exceptions`, third-party iOS isolation, and RC4 archive integrity checks passed independently.
- **Original Foundation Gate J (`Physical acceptance`):** **`BLOCKED-HARDWARE`** (unchanged; Gate I and Gate J are not swapped).
- **Controlled physical trial readiness (`DR-10`):** **`READY FOR CONTROLLED PHYSICAL TRIAL`**. Finding `F-01` does not weaken USB-connected physical iPhone trial safety (where `serial` is the device UDID) or strict bench enforcement, and `F-02` through `F-08` are non-blocking minor items that can be addressed in a post-trial or `0.9.0-rc.5` hardening commit. Before declaring local production readiness or general public release, close `F-01` and execute Gate J (`DR-10`) on an Apple Silicon Mac and trusted physical iPhone following [DRIFT_MAC_RUN_CARD.md](DRIFT_MAC_RUN_CARD.md), transferring the checksummed archive rather than running `git pull`.

## Post-remediation verification addendum (31 December 2026)

Independent delta re-verification was executed against the uncommitted remediation working tree on top of `3494aea` (`feat/drift-0.9.0-rc4`), covering `F-01` through `F-05`, `F-07`, and `F-08`. No source files, tests, scripts, or other documents were edited by the reviewer.

### Re-verification commands executed

| Check | Exit code | Elapsed time | Outcome |
| --- | --- | --- | --- |
| `node --check ui/modules/run-controls.js` | `0` | Under `1 s` | Syntax valid |
| `python -m unittest tests.test_version_policy tests.test_drift_authorisation_and_exceptions tests.test_docs_integrity -v` | `0` | `12.283 s` | `29` ran, `29` passed, `0` skipped, `0` failed, `0` errors (includes new `test_wifi_adb_endpoint_serial_not_treated_as_hardware_serial`) |
| Delta adversarial probes (`F-01`, `F-02`, `F-04`, `F-05`) and modified-document prose/privacy scan (`F-07`, `F-08`) | `0` | Under `5 s` | Verified fixes directly; two minor residual Low notes recorded below |

The full `778`-test offline discovery run and `47/47` staged suite cited by the orchestrator were not re-executed during this delta check; the `29/29` targeted suites and direct adversarial probes were run independently.

### Per-finding closure status

| ID | Original severity | Post-remediation status | Independent verification evidence |
| --- | --- | --- | --- |
| `F-01` | Medium | `CLOSED` (residual Low note) | `is_non_hardware_serial()` rejected `192.0.2.55:5555`, `[::1]:5555`, `phone.local:5555`, `emulator-5554`, and `adb-ABC123._adb-tls-connect._tcp` (`hardware_serial_sha256 == ""`, `remember_eligible == False`); USB serial and Wi-Fi endpoint paired with explicit `hardware_serial` remained eligible; `result_recording.py:478–480` and `scenario_engine.py:2064–2071` guard fallback `serial`; pre-hashed-only dict still fails closed. Residual Low note: direct `record_version_observation()` callers (`puma_canvas/version_policy.py:294`) still invoke `_is_generic_serial(raw_hw)` rather than `is_non_hardware_serial(raw_hw)`. |
| `F-02` | Low | `CLOSED` | Offline iOS device probe with active remembered exception returned `val_valid: False`, `binding_returned: False`, `last_used_at_stamped: False`, and `last_used_at_val: ""`. |
| `F-03` | Low | `CLOSED` | `ui/modules/run-controls.js:2152,2160` disables `#mismatch-rec-continue` (`disabled`, `aria-disabled="true"`) and adds an early return when `selectableSteps.length === 0`; `node --check` passed. |
| `F-04` | Low | `CLOSED` | In-process HTTP `POST /api/version-exceptions` returned HTTP `400` (`"ttl_days must be an integer, not a boolean."`) for both `true` and `false`. |
| `F-05` | Low | `CLOSED` | `journal_store._row_to_dict()` with malformed `parameters_json` returned `pinned_version == ""`. |
| `F-06` | Low | `OPEN-DOCUMENTED` (deferred) | `scripts/mac_launch_rc4.sh` intentionally unchanged to avoid late churn. Residual Low doc note: `docs/drift/DRIFT_TEST_EVIDENCE_INDEX.md:119` states that stopping RC2 or RC3 before import is documented in [DRIFT_MAC_RUN_CARD.md](DRIFT_MAC_RUN_CARD.md), but that sentence was not added to `DRIFT_MAC_RUN_CARD.md` (only line `15` changed). |
| `F-07` | Low | `CLOSED` | Zero occurrences of `Universal Device Identifier` remain across the five modified docs; `Unique Device Identifier` verified in `DRIFT_MAC_RUN_CARD.md`, `DRIFT_ROOT_CAUSE_REPORT.md`, and `DRIFT_TEST_EVIDENCE_INDEX.md`. |
| `F-08` | Low | `CLOSED-DOCS` (optional UI/label polish deferred) | `docs/README.md` uses `Foundation` and links `DRIFT_INDEPENDENT_REVIEW.md`; `DRIFT_GATE_DECISION.md` and `DRIFT_TEST_EVIDENCE_INDEX.md` reflect Gate I status; zero prose or privacy issues found across all five modified docs. Optional items (`ui/modules/run-controls.js:669,1832` and `scenario_engine.py:2241–2246`) remain benign deferred Low notes. |

### Updated Gate I verdict and readiness status

- **Original Foundation Gate I (`Independent assurance`):** **`PASS-WITH-MINOR-FINDINGS`** (zero **Critical**, zero **High**, zero **Medium**, and minor Low notes only: `F-06` deferred, `record_version_observation()` direct-caller guard, `DRIFT_MAC_RUN_CARD.md` stop-prior-server sentence mismatch, and optional `F-08` UI/label polish).
- **Original Foundation Gate J (`Physical acceptance`):** **`BLOCKED-HARDWARE`** (unchanged; physical Apple Silicon Mac and iPhone trial not executed).
- **Controlled physical trial readiness (`DR-10`):** **`READY FOR CONTROLLED PHYSICAL TRIAL`** once the remediation changes are committed and a final checksummed RC4 source archive replaces the pre-remediation `3494aea` archive (transfer without `git pull`). Production and public release remain **`NOT READY` (`BLOCKED-HARDWARE`)**.
