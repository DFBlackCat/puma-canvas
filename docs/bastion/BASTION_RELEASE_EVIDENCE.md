# Operation BASTION release evidence (`0.9.0-rc.7`)

- **Branch:** `feat/bastion-0.9.0-rc7` (branched cleanly from `610cde6a56d0238268554c6d114297da966f1852` on `feat/intervention-0.9.0-rc7`)
- **Pinned upstream source:** `NetherlandsForensicInstitute/puma` (`pumapy==7.1.0`, commit `2692ddc896c624d12ea8f8c877948992375cb877`; zero edits under `puma/`)
- **Orchestration disclosure:** `C:\Dev\BEDE` (`0.1`) is an offline reference control plane without live provider authentication; parallel Antigravity `self` subagents pinned to `Gemini Helium (XHigh)` ran under BEDE ownership rules with a separate zero-authoring independent reviewer.
- **Physical acceptance status:** `BLOCKED-HARDWARE` (Gate J pending on dedicated laboratory devices).

## 1. Mandatory RC7 remediations closed in BASTION

1. **Authoritative execution policies (`strict`, `assisted`, `best_effort`):** Implemented `VALID_EXECUTION_POLICIES` and `resolve_execution_policy()` in `puma_canvas/engine/intervention.py`, persisted `fitness_json["execution_policy"]` across `server.py`, `scenario_engine.py` (including `mode="step"` which previously dropped `interactive_recovery`), `scheduler.py`, `decide_intervention()`, and Journal exports, and exposed a calm **Execution policy** selector in `ui/modules/run-controls.js` across Run, step-through, and Quick Run launch paths. `best_effort` skips only eligible non-uncertain failures with `dependency_skipped` cascading and refuses to continue through uncertain physical effects, missing mandatory inputs, validation/compile errors, version-drift blockers, or provenance write failures.
2. **Atomic and idempotent crash recovery:** Upgraded `expire_orphaned_interventions()` (`puma_canvas/engine/intervention.py`) to run inside `BEGIN IMMEDIATE` and atomically reconcile `scenario_run_interventions` (`pending` to `expired`), `scenario_runs` (`awaiting_intervention` to `completed_with_review`, `recovery_state="interrupted"`, `verification_status="needs_review"`, `interrupted_during_intervention=True`), `scenario_node_runs` (`awaiting_intervention`/`running` to `inconclusive` preserving original error/outcome, `pending` to `skipped` with `skip_reason="run_interrupted"`), and `recovery.recover_lost()`. Unified `workbench.recover_scenario_owners()` to cover `awaiting_intervention` runs. Verified via real subprocess `proc.kill()` and fresh-process restart across four stages (`before_dispatch`, `mid_execution`, `awaiting_intervention`, `post_decision_before_ack`) plus browser reload/reconnect while paused in `tests/test_bastion_browser_e2e.py`.
3. **JSON-LD and cross-format intervention export parity:** Added `best_effort_skipped` and `execution_policy` to `journal_store.py`; added all 11 canonical intervention provenance properties (`puma:interventionId`, `puma:interventionKind`, `puma:recoveryOfNodeId`, `puma:interventionOperator`, `puma:interventionNote`, `puma:skipReason`, `puma:skippedByNodeId`, `puma:operatorReported`, `puma:independentlyVerified`, `puma:relatedEntryId`, `puma:executionPolicy`), `prov:wasInformedBy` graph links resolving to `@graph` URNs, `puma:manualMode`, and dataset-level counts (`puma:interventionCount`, `puma:includedCount`, `puma:excludedCount`, `puma:totalMatchingDataset`, `puma:executionPolicy`) to `_journal_case_uco_jsonld_bytes_from_ctx()`. Verified semantic equivalence across CSV, companion `interventions.csv`, JSONL, JSON-LD, manifest JSON, ZIP (`SHA256SUMS.txt`), `gtd-dossier.html`, `OPEN-FIRST.html`, and XLSX (`openpyxl` and `xlsxwriter` fallback) in `tests/test_bastion_export_parity.py`.
4. **Fresh zero-authoring Gate I independent review:** Completed in [BASTION assurance review](BASTION_ASSURANCE_REVIEW.md) (`APPROVED-WITH-MINOR-FINDINGS`, `0` Critical, `0` High, `2` Medium, `7` Low). Both Medium findings (`BAS-M01`, `BAS-M02`) and low items `BAS-L04`, `BAS-L05`, and `BAS-L06` (docs count and banner state clear) were remediated immediately afterwards prior to packaging.

## 2. Appendix A (`IN-01` to `IN-10`) and Appendix B (`PARITY`) traceability

Pinned upstream `puma/apps/ios/apple_maps/locators.py:8` defines `HOME_FIRST_SEARCH_RESULT = '(//XCUIElementTypeTable[@name="ResultsViewTable"]//XCUIElementTypeButton[@name="SearchCell"])[1]'`. Both `AppleMaps.search_place()` and `AppleMaps.get_directions()` call `_search()`, exposing category searches to `SearchCell`; `get_directions()` routes from current GPS rather than the prior search pin; `start_route()` requires integer speed and rejects `TRANSIT`; and `stop_route()` accepts no `reset_location` parameter.

| ID | Area | Status | Key source and verification |
| --- | --- | --- | --- |
| IN-01 | Unexpected recovery across policies (`Strict`, `Assisted`, `Best effort`) | VERIFIED | `intervention.py`, `scheduler.py`, `scenario_engine.py`, `run-controls.js`, `tests/test_bastion_policy_and_crash.py`, `tests/test_bastion_browser_e2e.py` |
| IN-02 | Fast missing-element versus slow-action warning separation | VERIFIED | `classify_step_failure()`, `run-overlay.js` (`visibilitychange`, per-node `timeout_s`, `fast_missing_element` suppression) |
| IN-03 | Uncertain-effect replay refusal | VERIFIED | `uncertain_physical_effect` disables `retry_step` and `assisted_execute` (`409`); `best_effort` halts safely |
| IN-04 | Assisted execution two-step preview and sensitive masking | VERIFIED | `intervention-panel.js` (`type="password"`, redacted preview, optional numeric clears to `null`); `validate_input_overrides()` |
| IN-05 | Dependency-aware skip with authoritative blast radius | VERIFIED | `compute_dependency_blast_radius()`, exact `confirmed_blast_radius_node_ids` match (`409` on mismatch), `dependency_skipped` cascade |
| IN-06 | Manual substitution and planned checkpoint distinction | VERIFIED | `manual_activity` / `operator_reported=True` / `independently_verified=False`; distinct `Planned checkpoint` versus `Manual intervention` badges in UI and exports |
| IN-07 | Append-only Journal provenance and pending-decision return link | VERIFIED | Atomic Journal rollback (`INT-M03`), `_LOG.warning` on write failures, Journal `#ov-pending-intervention-banner` **Return to intervention** |
| IN-08 | Mac-friendly Excel-independent exports and redaction | VERIFIED | `gtd-dossier.html` (zero JS/external assets, A4 print CSS, Print/Save PDF banner), macOS Export Hub default, CSV leading-zero note, JSON-LD 11-field parity, `xlsxwriter` fallback |
| IN-09 | GitHub and in-app iPhone/macOS setup documentation | VERIFIED | Top `README.md` link, `docs/ios-setup.md`, `docs/IOS_MACOS_SETUP.md`, `GETTING_STARTED.md`, `TROUBLESHOOTING.md`, `ui/canvas.html`, `ui/help.html#ios-setup`, `ui/modules/workbench-settings.js` |
| IN-10 | Physical acceptance on dedicated hardware (Gate J) | BLOCKED-HARDWARE | All `111` iOS matrix rows remain `physically_observed: false`; see [Physical acceptance card](../parity/PHYSICAL_ACCEPTANCE_CARD.md) |

**PARITY denominator (`docs/parity/PUMAPY_API_INVENTORY.json`):** `578` raw operations, **`207` eligible** (`184` `eligible_app_action`, `14` `eligible_verification_predicate`, `9` `eligible_driver_location_route`), `371` non-eligible (`21` constructor options, `35` aliases, `4` private backings, `50` deprecated legacy, `63` driver plumbing, `195` framework internal, `3` unsafe/dev-only). `scripts/generate_pumapy_parity_audit.py --check` exits `0` (`0` failures, `0` unresolved).

## 3. Defensive hardening register

| Control | Defect / risk addressed | Fix and verification |
| --- | --- | --- |
| Preview/demo mutation gating | `intervention/decide`, `capture-screenshot`, `appium/stop`, and `/api/import` lacked `_require_live(...)` | Added `self._require_live(...)` on all four routes (HTTP `403` in preview mode); tested in `tests/test_bastion_policy_and_crash.py` |
| Local filesystem import containment | `POST /api/import` accepted arbitrary host paths | Restricted canonical resolved paths to `wb.DATA`, `wb.PROJECT`, and `wb.RESEARCH` (HTTP `403` outside) |
| Recording export CSRF enforcement | `GET /api/recording-sessions/<id>/export.*` omitted `X-PUMA-Token` | Added header in `ui/modules/recorder-controls.js` and enforced unconditional `_check_token()` plus same-origin `Sec-Fetch-Site` check in `server.py` (missing, bad, and cross-site return `403`) |
| Request framing and size limits | Non-integer `Content-Length` raised `ValueError`; tiny control routes accepted 24 MiB | Returned HTTP `400` JSON on malformed/negative `Content-Length` and capped control endpoints at 256 KiB (HTTP `413`) |
| Error message sanitisation | Raw `OSError` / local paths could leak via `(ValueError, TypeError, OSError, SubprocessError)` | Added `_public_error_message()` stripping Windows/POSIX paths, `OSError.filename`, and tracebacks |
| Export redaction hardening | `_HOST_PATH_RE` missed non-system roots; phone profiles leaked serials, emails, UUIDs, LAN IPv4s, IMEIs | Extended `_HOST_PATH_RE`, added UUID/LAN IPv4/Luhn-IMEI/labelled-field redaction, redacted `phone_profiles` including `audit_logs[*].details.changes` while preserving loopback `127.0.0.1` and safe URLs (`tests/test_voice_batch_fixes.py`, `tests/test_bastion_export_parity.py`) |
| Supply-chain pin alignment | `lxml` unpinned in `pyproject.toml` and `requirements-canvas-native.in` | Pinned `lxml==6.2.1` to match Windows (`33` wheels) and Darwin ARM64 (`31` wheels) lockfiles; named `openpyxl==3.1.5` and `XlsxWriter==3.3.5` in `THIRD_PARTY_NOTICES.md`. Residual gap: live online vulnerability advisory scan unavailable offline. |

## 4. Measured performance results (before versus after)

Same benchmark script (`bastion_bench.py`), Python `3.12.6`, `PUMA_MAP_OFFLINE=1`, `PUMA_RUN_PHYSICAL_ACCEPTANCE=0`, disposable temp data directories (medians reported).

| Workload | Baseline | Post-BASTION | Change |
| --- | ---: | ---: | --- |
| `action_catalog.definitions()` 100x offline calls | 3,196.46 ms | 44.07 ms | `72.5x` faster (removed missing-`.git` subprocess spawn; cached `{}`) |
| `validate_scenario` 8-step synthetic catalogue (`require_live_devices=False`) | 2,084.51 ms | 34.04 ms | `61.2x` faster (skipped closed-port `appium_health()` socket connect) |
| `validate_scenario` 8-step offline empty catalogue | 162.35 ms | 14.66 ms | `11.1x` faster |
| Mocked device discovery (2 devices) | 122.51 ms | 12.28 ms | `10.0x` faster |
| `wb.transaction() + intervention.ensure_schema()` | 1.93 ms (`5 CREATE`) | 0.166 ms (`0 CREATE`) | `11.6x` faster |
| Cold subprocess import + `wb.setup()` | 499.21 ms | 450.94 ms | `1.11x` faster |
| Journal `list_entries(limit=50)` SQL | 7.93 ms (`53` stmts, `34 CREATE`) | 6.90 ms (`15` stmts, `0 CREATE`) | Eliminated all per-query DDL |
| 500-entry Journal CSV export | 166.06 ms (`19` conns, `480 CREATE`) | 145.53 ms (`9` conns, `0 CREATE`) | Batched EO query; removed `reap_stale_leases()` from export |
| 500-entry Journal JSON-LD export | 213.00 ms | 151.77 ms | `1.40x` faster even with 11 new fields and `prov:wasInformedBy` |
| 500-entry Journal HTML dossier export | 159.42 ms | 140.57 ms | `1.13x` faster |
| 500-entry Journal ZIP package export | 1,151.08 ms (`29` conns, `480 CREATE`) | 1,201.79 ms (`19` conns, `0 CREATE`) | ~4% delta from added companion `interventions.csv` and redaction regexes |

## 5. Conservative gardening and deferred debt

- **Applied:** Removed unused imports in `puma_canvas/engine/compiler.py` (`os`), `puma_canvas/engine/persistent_session_worker.py` (`logging`), and `scenario_engine.py` (`deepcopy`, `dataclass`, `random`, `subprocess`, `ThreadPoolExecutor`, `datetime`, `timezone`, `observations`); added `_LOG.warning(...)` to high-risk silent catches (`journal_store.py`, `scheduler.py`, `intervention.py`, `server.py`, `export.py`); removed residual `999px` live-refresh pill radius in `ui/modules/journal-workspace.js`; fixed overlapping `.ov-tl-note-chip` labels on the Journal Timeline Notes row (`ui/journal/shell.js`); hid redundant minimised recovery dock inside Journal (`ui/intervention.css`); replaced UI em dashes in touched files.
- **Deferred (deliberately untouched under feature freeze):** Consolidating repeated helper definitions (`_utc_now`, `_parse_iso`, `_table_exists`, `_scrub_text`), splitting large modules (`export.py`, `journal_store.py`, `server.py`), switching `_render_sheets_to_xlsx` default from `openpyxl` to `xlsxwriter` before visual diff sign-off, relaxing `check_package.py:409` strict bare-package member whitelist, promoting `best_effort_skipped` visibility out of `Show system events`, running an online `pip-audit`/OSV vulnerability scan, and resolving the pre-existing `test_wave1_exports_markers_ux22` / `test_wave10_timeline_and_exports` module-level `wb.DATA` isolation quirk.

## 6. Foundation Gates A through J (`0.9.0-rc.7` BASTION)

| Gate | Scope | Status | Notes |
| --- | --- | --- | --- |
| A | Baseline and upstream pin | PASS | Isolated branch `feat/bastion-0.9.0-rc7` from `610cde6`; zero edits under pinned `puma/` (`2692ddc8`) |
| B | Runtime and host tooling | PASS | Python `3.12.6`, `node`, `git`, `67/67` JS, `257/257` Python, LF + `bash -n` shell scripts, `lxml==6.2.1` lockfile parity |
| C | Capability and contract qualification | PASS-WITH-NOTES | `207/207` eligible `pumapy==7.1.0` operations verified; parity check exits `0` (`0` failures, `0` unresolved) |
| D | Native execution layer | PASS-WITH-NOTES | Authoritative `strict`/`assisted`/`best_effort` policies, `best_effort` safety refusals, atomic/idempotent subprocess crash recovery across 4 stages |
| E | Canvas execution and UI layer | PASS-WITH-NOTES | Policy selector, Journal **Return to intervention**, `.ov-kv-key` wrapping, macOS Export Hub default, Run Overlay `visibilitychange` + `timeout_s`, non-overlapping timeline Notes |
| F | Remote execution | UNCHANGED-OUT-OF-SCOPE | Zero remote-orchestration expansion |
| G | Forensic assurance and exports | PASS-WITH-NOTES | Full 11-field JSON-LD + `prov:wasInformedBy`, companion `interventions.csv`, offline HTML/PDF dossier, tightened redaction, `xlsxwriter` fallback |
| H | Practitioner onboarding and documentation | PASS-WITH-NOTES | `README.md` top link, `docs/ios-setup.md`, `docs/IOS_MACOS_SETUP.md`, in-app Help anchors, updated [Physical acceptance card](../parity/PHYSICAL_ACCEPTANCE_CARD.md) |
| I | Independent assurance review | APPROVED-WITH-MINOR-FINDINGS | Recorded in [BASTION assurance review](BASTION_ASSURANCE_REVIEW.md); `BAS-M01`, `BAS-M02`, `BAS-L04`, `BAS-L05`, and `BAS-L06` (partial) remediated before packaging |
| J | Physical acceptance on dedicated hardware | BLOCKED-HARDWARE | Requires dedicated Apple Silicon Mac, iPhone, and Android lab handsets; GA remains blocked |
