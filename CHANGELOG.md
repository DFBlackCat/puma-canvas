# Changelog

## 0.9.0-rc.7 (2027-01-01)

Local release candidate (`preliminary_v1_candidate`, pending Gate J physical acceptance on dedicated Apple Silicon Mac, iPhone, and Android devices). Operation INTERVENTION adds interactive mid-run failure recovery with strict forensic provenance, closes all seven Operation CLARITY low-severity findings (`CLR-L01` to `CLR-L07`), delivers a dedicated GitHub-ready macOS and physical iPhone setup guide, extends Excel-independent reporting with intervention provenance, and reconciles Operation PARITY and Operation INTERVENTION end to end without modifying pinned upstream `puma/` files.

### Operation INTERVENTION mid-run recovery and forensic provenance
- **Append-only intervention engine (`puma_canvas/engine/intervention.py`, `puma_canvas/engine/scheduler.py`, `scenario_engine.py`, `server.py`):** Added the `scenario_run_interventions` SQLite table with monotonic transition and no-delete triggers, additive `scenario_node_runs` linkage columns (`skip_reason`, `skipped_by_node_id`, `intervention_id`), fast missing-element (`SearchCell`) versus long-running stall and uncertain-physical-effect classification (`classify_step_failure()`), fail-closed replay refusal (`HTTP 409`) whenever `uncertain_physical_effect` is true or `max_retries` (`3`) is reached, authoritative DAG blast-radius calculation (`compute_dependency_blast_radius()`), strict `action_catalog.definitions()` parameter-override validation (`validate_input_overrides()`), single-use SHA-256 `decision_token` verification, `expire_orphaned_interventions()` restart safety, and loopback endpoints `GET /api/scenario-runs/<srun_id>/intervention` and `POST /api/scenario-runs/<srun_id>/intervention/decide`.
- **Focal Recovery Panel (`ui/modules/intervention-panel.js`, `ui/intervention.css`):** Added a calm, hotkey-guarded recovery panel mounted only during `awaiting_intervention` with five focused decision tabs (`Retry step`, `Assisted retry` with mandatory edit-then-preview confirmation, `Manual substitution` with operator-reported provenance, `Skip step & dependents` with blast-radius acknowledgement, and `Stop run`).
- **Journal and Excel-independent export parity (`journal_store.py`, `export.py`):** Recorded append-only intervention events (`manual_substitution`, `assisted_recovery`, `retry_attempt`, `operator_skipped`, `dependency_skipped`, `stop_run`) plus `manual_intervention` lifecycle events with `operator_reported=True` and `independently_verified=False`, preserving all nine intervention provenance fields across CSV, JSONL, HTML dossier, JSON manifest, ZIP evidence packages, and `xlsxwriter`-backed XLSX workbooks (including the `Interventions` worksheet) when `openpyxl` is absent.

### Operation CLARITY `CLR-L01` to `CLR-L07` polish closure
- **Responsive inspector, lane headers, and pill harmonisation (`ui/journal/tokens.css`, `ui/journal/shell.js`, `ui/journal/row.js`, `ui/modules/journal-workspace.js`, `ui/canvas.css`, `ui/modules/graph-renderer.js`, `ui/modules/node-editor.js`, `ui/library/library.css`, `ui/modules/library-workspace.js`, `ui/modules/observer-panel.js`, `ui/modules/synthetic-drawer.js`):** Fixed responsive Journal Inspector CSS specificity (`CLR-L01`), refined Build lane header width, labels, and unassigned role copy (`CLR-L03`), aligned node-editor sentence punctuation (`CLR-L04`), consolidated Library detail pane into a single scroll container (`CLR-L05`), harmonised residual pill radii across Journal and Observer badges (`CLR-L06`), and added polite `aria-live` resizer announcements and narrow-column polish (`CLR-L07`).

### Documentation and PARITY reconciliation
- **New guides and audit records (`docs/IOS_MACOS_SETUP.md`, `docs/intervention/INTERVENTION_DESIGN_AND_AUDIT.md`, `docs/intervention/PARITY_AND_INTERVENTION_RECONCILIATION.md`):** Delivered the standalone GitHub-ready Apple Silicon macOS and physical iPhone setup and troubleshooting guide, the Operation INTERVENTION design rationale and API audit, and the complete Operation PARITY and Operation INTERVENTION reconciliation with Foundation Gates A through J status.

## 0.9.0-rc.6 (2027-01-01)

Local release candidate (`preliminary_v1_candidate`, pending Gate J physical acceptance on dedicated Apple Silicon Mac, iPhone, and Android devices). Operation CLARITY refines visual restraint, spatial ergonomics, dark-mode contrast, and cross-workspace consistency across all five workspaces without modifying backend execution behaviour or upstream `puma/` files.

### Design tokens, pill restraint, and unified toast
- **Tighter badge and panel geometry (`ui/design-tokens.css`, `ui/concept-shell.css`, `ui/canvas.css`, `ui/farm/farm.css`, `ui/home/home.css`, `ui/library/library.css`, `ui/journal/tokens.css`, `ui/journal/inspector.js`, `ui/modules/graph-renderer.js`):** Added `--puma-radius-badge: 4px`, tightened `--puma-radius-xs`/`sm`/`md`/`card`/`panel`/`lg`, and removed or converted `119` full-pill (`999px` / `radius-pill`) declarations (`118` net, with one intentional pill notch added for the iOS lane bezel).
- **Unified bottom-right toast (`ui/concept-shell.css`, `ui/canvas.js`):** Styled `#toast` as a consistent bottom-right surface notice with `border-radius: 6px`, a `3px` semantic left accent bar (`info`, `success`, `warn`, `error`), and dark-mode accent contrast.

### Journal Inspector ergonomics and dark-mode simulated-location fix
- **Resizable Inspector and compact header (`ui/journal/shell.js`, `ui/journal/inspector.js`, `ui/journal/tokens.css`, `ui/modules/journal-workspace.js`):** Added `#ov-insp-resizer` (pointer drag, keyboard `ArrowLeft`/`ArrowRight`/`Home`/`End`, double-click reset, persisted under `localStorage["puma.journal.inspectorWidthPx"]`), moved the **Build** action button into `.ov-insp-head-actions`, and tightened header/footer spacing.
- **Collapsible Practitioner Review (`ui/journal/inspector.js`, `ui/modules/journal-workspace.js`, `ui/journal/tokens.css`):** Collapsed empty review note textareas behind **Add note** by default, auto-expanded entries carrying an existing note, and reclaimed vertical space inside `.ov-insp-body`.
- **Dark-mode simulated-location panel fix (`ui/journal/tokens.css`):** Updated `#journal-workspace .ic-sim-loc-panel` to use calibrated dark theme tokens while retaining the `#DD4027` (`rgb(221, 64, 39)`) left border on `.ic-residual-loc-warn`.

### Build device-frame lane headers and PARITY form polish
- **Device-frame lane headers (`ui/modules/graph-renderer.js`, `ui/modules/board-interactions.js`, `ui/canvas.css`):** Replaced solid Deep Lyons Blue (`#1C4286`) swimlane blocks with neutral rail headers featuring a `3px` accent bar, minimal device-frame silhouette, platform eyebrow (`iOS`, `Android`, `Virtual`, or `Unassigned`), persona/device name, connection indicator, and **Assign name** affordance for unnamed or unassigned lanes.
- **Control and overflow hardening (`ui/modules/node-editor.js`, `ui/modules/node-editor-interactions.js`, `ui/canvas.css`):** Prevented horizontal overflow in `#node-config-form` and the Open Camera zoom slider, tightened zoom metadata layout, improved follow-on spawn collision spacing, and clarified route pause speed unit hints.

### Verification and documentation
- **Automated visual and UX suite (`tests/test_clarity_visual_and_ux.py`):** Added a stdlib-only headless Chrome CDP verification test covering all five viewports (`1280x720` to `2560x1440`), Light and Dark themes, `125%` and `150%` browser zoom, resizer persistence, collapsible review height reclaim, Build device-frame lanes, unified toast styling, manual activity chip presence, and the Journal **Environment** tab.
- **Design audit and Priority 10 status (`docs/clarity/CLARITY_DESIGN_AND_AUDIT.md`):** Documented HCI design rationale, Worker A/B/C changes, verification matrix, and an honest integration status table for INTERVENTION, OBSERVER, and PARITY.

## 0.9.0-rc.5 (2026-12-31)

Local release candidate (`preliminary_v1_candidate`, pending Gate J physical acceptance on dedicated Apple Silicon Mac, iPhone, and Android devices). Closes all 47 eligible upstream parity gaps identified in the Operation PARITY audit across all 94 Python files in pinned `pumapy==7.1.0` (`578` raw operations, `207` eligible operations covered, zero unresolved), adds scoped persistent per-device session workers for multi-step route and location workflows, adds five inspectable visible-step workflow presets, hardens parameter validation and editor UX, propagates simulated-location provenance and `residual_location_state_possible` warnings into Journal and exports, and provides an `xlsxwriter` XLSX export fallback when `openpyxl` is absent.

### Upstream `pumapy==7.1.0` parity audit and newly exposed operations
- **Exhaustive parity audit (`puma_canvas/parity/audit.py`, `scripts/generate_pumapy_parity_audit.py`, `docs/parity/`):** Audited all 94 `.py` files in pinned `pumapy==7.1.0` (`578` raw operations, `207` eligible operations, `545` live `inspect.signature` checks, zero mismatches), advancing eligible coverage from `160` to `207` with zero unresolved eligible gaps (`33` deprecated `whatsapp_business` legacy methods plus constructor explicitly remain `deferred_legacy` / `inventory_only`). Added `docs/parity/PRACTITIONER_PARITY_SUMMARY.md` and `docs/parity/PHYSICAL_ACCEPTANCE_CARD.md`.
- **Eight newly exposed iOS public methods (`action_catalog.py`, `action_runner.py`, `docs/bridge/IOS_ACTION_MATRIX.csv`):** Exposed `ios_app_store.uninstall_app`, `ios_apple_maps.end_navigation`, `ios_apple_maps.start_route`, `ios_apple_maps.stop_route`, `ios_whatsapp.answer_call`, `ios_whatsapp.decline_call`, `ios_whatsapp.group_exists`, and `ios_whatsapp.in_connected_call`. Expanded `IOS_ACTION_MATRIX.csv` from `94` to `111` rows (`ok_inert_double` on all `111` rows; `physically_observed` remains `false` on all `111` rows pending physical acceptance).
- **Nine shared `PumaDriver` location and route methods (`action_catalog.py`, `action_runner.py`):** Exposed `set_location`, `reset_location`, `start_route_with_points`, `start_route_with_gpx`, `start_route_with_queries`, `update_route_speed`, `is_route_finished`, `wait_until_route_finished`, and `stop_route` under `device_location` (Android) and `ios_device_location` (iOS).
- **Contract and cross-platform validation fixes (`action_catalog.py`, `presentation_catalog.py`):** Enforced integer `speed` (`minimum=0`) and excluded `TRANSIT` on `ios_apple_maps.start_route`; enforced target presence and mutual-exclusion rules on `snapchat.send_snap`; enforced positive-integer bounds on `google_camera.record_video.duration` and Android media/timeout parameters; added choices `[1, 2, 3]` on `telegram.create_group.auto_delete`; added union/minimum contracts on `telegram.send_live_location.duration_option`, `telegram.send_media_from_gallery` (`media_index`, `folder`), `whatsapp.create_group.members`, `whatsapp.send_broadcast.receivers` (`min_items=2`), `telegram.add_members.new_members` (`min_items=1`), and non-negative `implicit_wait` bounds.

### Persistent session workers, workflow presets, and location provenance
- **Scoped persistent per-device session worker (`puma_canvas/engine/persistent_session_worker.py`, `puma_canvas/engine/executor.py`, `scenario_engine.py`):** Runs one isolated child worker process per `(scenario_run_id, device_id)` for session-stateful route, navigation, and location steps so `RouteSimulator` threads and WebDriver handles survive across sequential nodes. Runs explicit cleanup on normal completion, failure, or cancellation (`stop_route`, `reset_location`, `is_route_finished()`), records `location_cleanup.json`, and sets `location_reset_confirmed=false` and `residual_location_state_possible=true` whenever cleanup is unconfirmed.
- **Five inspectable visible-step workflow presets (`puma_canvas/parity/presets.py`):** Added `preset-route-queries-android`, `preset-route-gpx-android`, `preset-route-google-maps-android`, `preset-route-apple-maps-ios`, and `preset-maps-search-then-directions-android` composed purely of ordinary editable Canvas action nodes with explicit cleanup edges and simulated-location notices.
- **Simulated-location provenance and `xlsxwriter` fallback (`journal_store.py`, `export.py`):** Persists `simulated_location`, `simulated_location_label` (`Simulated location (not physical travel)`), `physical_travel_claim: false`, `location_provenance`, and `residual_location_state_possible` in Journal and exports, adding `Simulated Location`, `Simulated Location Label`, `Residual Location State Possible`, and `Location Provenance` CSV columns plus dossier warnings. Added `_render_sheets_to_xlsx_xlsxwriter()` fallback so `.xlsx` exports continue working when `openpyxl` is absent.

### Node editor ergonomics and parameter controls
- **`More options` drawer and contextual follow-on chips (`ui/modules/node-editor.js`, `ui/modules/node-editor-interactions.js`, `ui/modules/action-catalogue.js`, `ui/canvas.css`):** Moved secondary optional action parameters into a collapsible `More options` drawer showing set-count badges, added contextual `Next steps` follow-on chips (20 curated follow-on definitions), added `.gpx` filename browsing hints and route-pause speed hints (`0 km/h`), rendered `OpenCamera` `zoom_amount` as a normalised `0.0–1.0` control-bar fraction slider with reset control, and made `GoogleCamera` `front_camera` tri-state (`Default (keep current)` / `True` / `False`, preserving explicit `null`).

## 0.9.0-rc.4 (2026-12-31)

Release candidate (`preliminary_v1_candidate`, pending physical Apple Silicon Mac and iPhone verification). Replaces late, unrecoverable version-drift halts with one structured `canvas.version-decision/1` policy shared across preflight validation, Run review, Journal recovery, runtime enforcement, and exports, while keeping strict bench profiles, upstream compatibility pins, and unrelated blockers unchanged.

### Shared Version Policy and Bundled iOS Provenance
- **Structured version decision contract (`puma_canvas/version_policy.py`, `migrations.py`, `action_runner.py`, `puma_canvas/engine/result_recording.py`):** Introduced `canvas.version-decision/1` with five distinct states (`exact_match`, `known_mismatch`, `unknown`, `stale`, and `conflicting`), persisted trustworthy readings including exit-2 halts into `device_version_observations` (hashed device identifiers only), labelled bundled Apple system apps explicitly as OS-derived without extending that fallback to third-party apps (`ios_whatsapp` and `ios_telegram`), and blocked live dispatch with `approval_version_changed` when an observed version shifts after approval.
- **Authorisation, recovery, and export lineage (`puma_canvas/engine/validator.py`, `puma_canvas/normal_readiness.py`, `scenario_engine.py`, `puma_canvas/normal_admission.py`, `puma_canvas/engine/scheduler.py`, `journal_store.py`, `export.py`):** Extended drift detection across Android and iOS nodes, enabled direct local exploratory Run approval without requiring a separate repair-commission setting, added device-scoped revocable `local_version_exceptions` (30-day default expiry, blocked under strict bench profiles, never exported), added atomic single-use grant consumption, added `prepare_mismatch_recovery()` with `parent_scenario_run_id` linking and replay protection for completed or uncertain steps, and added four additive export columns and JSON-LD `puma:*` provenance fields with `puma:artefactVerificationClaim: "none_exploratory_only"`.

### Run, Journal, Settings, and Mac Launcher
- **In-workflow mismatch resolution (`server.py`, `ui/modules/run-controls.js`, `ui/modules/workbench-settings.js`, `ui/journal/inspector.js`, `ui/journal/row.js`, `ui/modules/journal-workspace.js`, `ui/canvas.js`):** Added `GET`/`POST`/`DELETE` endpoints for `/api/version-exceptions` and `POST /api/scenarios/prepare-mismatch-recovery`; added a compact Wada-179 **Version mismatch review** modal with safe **Cancel** default, **Run once**, and scoped **Remember for this configuration**; added a **Saved version exceptions** card in Settings with human-readable observation sources and one-click **Forget**; exposed `pinned_version` in Journal entries; displayed non-truncating **Exploratory** pills alongside Journal status chips; and added **Review mismatch** recovery directly from failed Journal entries.
- **Side-by-side RC4 Mac launcher and allowlists (`Start-Canvas-Mac.command`, `scripts/mac_launch_rc4.sh`, `Install-PUMA-Canvas-Native.ps1`, `Review-PUMA-Canvas-Install.ps1`, `scripts/build-mac-acceptance-kit.py`):** Added a Bash `3.2`-safe RC4 launcher that forces `PYTHONPATH` to resolve `puma_canvas` from the RC4 checkout, checks pinned `puma/` commit and `pumapy==7.1.0`, isolates runtime data under `../canvas-rc4-data`, purges `local_version_exceptions` during optional data import from RC2 or RC3, prints rollback instructions, and preserves `scripts/mac_launch_rc3.sh`.

## 0.9.0-rc.3 — 2026-12-31

Release candidate (`preliminary_v1_candidate`, pending physical Apple Silicon Mac and iPhone verification). Connects the Canvas UI to native pinned NFI PUMA `7.1.0` on macOS for local iOS discovery, readiness, approval, dispatch, version readback, and Journal reporting, and completes an exhaustive sweep across all 94 decorated iOS `@action` methods.

### iOS Discovery, Reconciliation, and Unified Readiness
- **Read-only macOS discovery and UDID reconciliation (`puma_canvas/ios_discovery.py`, `workbench.py`, `farm_domain.py`, `puma_canvas/farm_service.py`, `puma_canvas/remote_node.py`):** Added bounded `xcrun devicectl` discovery with strict `== Devices ==` `xctrace` fallback, separated CoreDevice UUIDs from physical UDIDs, preserved manual device records with blank `last_seen` (`Never connected`), added monotonic generation guarding against stale scans, wrote `selected_endpoint_sha256` snapshots during reconciliation (`link_existing` and `create_new`), and explicitly suppressed unimplemented remote `ios_native` execution (`NATIVE_IOS_EXECUTOR_WIRED = False`).
- **Single authoritative iOS readiness evaluator (`puma_canvas/ios_readiness.py`, `action_catalog.py`, `puma_canvas/engine/validator.py`, `puma_canvas/normal_readiness.py`, `puma_canvas/doctor.py`):** Separated catalogue support, physical presence, host prerequisites, action support, operator consent, and run state across 13 stable `ios_*` reason codes; computed `executable_on_host` dynamically on Darwin; added `--appium-url` and non-blocking `IOS-SIMCTL` runtime filtering to Doctor; and kept on-demand per-UDID WDA ports (`8200–8999`) from producing false failures.

### Execution, Action Matrix Remediation, and Cross-Module Alignment
- **Backend-only iOS dispatch and version readback (`puma_canvas/engine/compiler.py`, `puma_canvas/engine/executor.py`, `action_runner.py`, `puma_canvas/engine/result_recording.py`, `journal_store.py`, `export.py`, `puma_canvas/ios_smoke.py`, `puma_canvas/macos_diag.py`):** Enforced backend-verified `--allow-ios-execution`, added 360-second WDA cold-start timeout floors, recorded observed iOS OS/app versions with blank `android_release`, added additive Journal/CSV/XLSX/JSON-LD columns while preserving the 59-column SQLite schema, expanded Team ID/signing/UDID redaction, deferred `plistlib`/`pyexpat` imports inside `macos_diag.py`, and wired local CLI Canvas comparison inside `ios_smoke.py`.
- **Cross-module pledge, admission, and provenance (`puma_canvas/test_device_registry.py`, `scenario_engine.py`, `puma_canvas/normal_admission.py`, `puma_canvas/normal_owned_dispatch.py`):** Allowed `ios_discovery` alongside `adb_discovery` for test-device pledges with strict matching snapshot sources, replaced unconditional Windows refusal in `normal_admission.py` with macOS `ios_readiness` checks and Darwin lockfile preference, added confirmed `udid`/`ios_udid` fallback in `direct_hardware_sha256()`, and propagated iOS provenance fields to Journal.
- **iOS action matrix sweep (`scripts/generate_ios_action_matrix.py`, `docs/bridge/IOS_ACTION_MATRIX.csv`, `action_catalog.py`, `action_runner.py`, `presentation_catalog.py`):** Remediated 17 contract/validation/coercion/metadata defect groups across the 94 decorated `@action` methods (`rows_with_defects`: `88` down to `6` upstream `ios_messages` `TODO` caveats; `ok_with_type_gap`: `1` down to `0`).

### UI Coherence, Mac Launcher, and Packaging
- **Platform-aware UI and refresh (`server.py`, `ui/canvas.js`, `ui/modules/device-workspace.js`, `ui/modules/run-controls.js`, `ui/modules/workbench-settings.js`, `ui/modules/farm-workspace.js`, `ui/modules/toolbar-interactions.js`, `ui/modules/node-editor.js`):** Exposed `host_platform` in `/api/bootstrap`, `X-PUMA-Discovery-Status` on discovery, and `GET /api/discovery-status`; rendered `Never connected` when `last_seen` is blank; refreshed Phones and run eligibility in place; and replaced Windows-only copy on macOS with honest host, iPhone, Appium, UDID pledge, and on-demand WDA guidance.
- **Mac launcher and installer allowlists (`Start-Canvas-Mac.command`, `scripts/mac_launch_rc3.sh`, `scripts/build-mac-acceptance-kit.py`, `Install-PUMA-Canvas-Native.ps1`, `Review-PUMA-Canvas-Install.ps1`):** Added a Bash `3.2`-safe single-entry launcher checking Python `plistlib`/`pumapy`, pinned upstream `puma/`, Appium `/status`, and an isolated `../canvas-rc3-data` profile with safe RC2 copy and rollback; added `ios_discovery.py` and `ios_readiness.py` to kit and Windows installer allowlists.

## 0.9.0-rc.2 — 2026-12-29

Release candidate (`preliminary_v1_candidate`, pending physical Apple Silicon Mac and iPhone verification). Hardens remote transport, persisted leases, Doctor authentication and approvals, installer safety, Darwin ARM64 packaging, diagnostic redaction, and export parity; adds a read-only macOS diagnostic probe, local reachable test page, and five-stage macOS acceptance kit.

### Transport, Leases & Security Hardening
- **Bounded TLS handshake & persisted leases (`puma_canvas/remote_node.py`, `puma_canvas/remote_client.py`):** Replaced listening-socket TLS wrapping with per-connection worker-thread handshakes under `_BoundedTLSThreadingHTTPServer` (`tls_handshake_timeout_s=5.0`, `max_concurrent_connections=32`, `request_timeout_s=30.0`, `daemon_threads=True`, `allow_reuse_address = os.name != "nt"`), persisted exclusive device leases atomically alongside jobs with `reconciliation_required` recovery across restarts (including `DELETE /v1/leases/<id>` returning HTTP `409` `device_reconciliation_required`), added `POST /v1/leases/<id>/reconcile`, emitted `job.recovered_uncertain` audit events, and added PID-checked JSON lock files in `_exchange_append()`.
- **Unified endpoint policy (`puma_canvas/remote_client.py`, `puma_canvas/farm_service.py`, `puma_canvas/farm_routes.py`, `ui/modules/farm-workspace.js`):** Enforced `validate_remote_endpoint_url()` across host registration, probe, qualification, and dispatch (rejecting non-loopback plaintext HTTP and unsafe redirects via `_NoRedirectHandler`, returning HTTP `400` with migration guidance).
- **Doctor auth, scoped approval & redaction (`server.py`, `ui/canvas.js`, `puma_canvas/doctor.py`, `puma_canvas/doctor_remediation.py`):** Enforced `X-PUMA-Token` on `GET /api/doctor/full` and `GET /api/runtime/status` (updated `ui/canvas.js` `api()` and `fetchJson`), added Demo-mode guard and HMAC-signed `approval_token` enforcement to `POST /api/doctor/remediate`, kept `dry_run=True` side-effect free, scoped `IOS-APPIUM` and `IOS-XCUITEST` to `not_applicable` on non-Darwin local Android runs, added `pip._vendor.packaging.tags` fallback for `PY-PACKAGING-TAGS`, and expanded redaction for prefixed device/host/user keys, link-local IPv4/IPv6, passwordless URL userinfo, Windows project paths, and short usernames.

### Installer, Darwin ARM64 Packaging & macOS Acceptance Kit
- **Line endings & installer hardening (`.gitattributes`, `scripts/install-mac-node.sh`, `scripts/uninstall-mac-node.sh`, `puma_canvas/runtime_manager.py`, `scripts/build-offline-bundle.py`):** Pinned `*.sh` and `*.command` to LF, switched staging to private `mktemp -d` (`0700`) with atomic swaps, rejected empty/root/`$HOME`/relative/symlink/read-only targets, pinned CPython to `>=3.12,<3.13`, added Windows Store alias stub detection, and prioritised bundled wheel SHA-256 values in CycloneDX `1.5` SBOM generation.
- **Darwin ARM64 lockfile & macOS acceptance kit (`requirements-canvas-native-darwin-arm64-py312.lock`, `scripts/mac_acceptance/`, `scripts/build-mac-acceptance-kit.py`):** Added a 31-package hashed Darwin ARM64 Python `3.12` lockfile and built the five-stage `PUMA-Canvas-Mac-Acceptance-0.9.0-rc.2.zip` kit with `Start.command`, POSIX `0o755` script permissions, Bash `3.2`-safe quoting, and a pure-shell `05-Export-Evidence.command` fallback.

### macOS Diagnostics, Reachable Test Page & Export Parity
- **Read-only macOS diagnostic probe (`puma_canvas/macos_diag.py`):** Pure standard-library probe comparing `sw_vers`, `SystemVersion.plist`, `SYSTEM_VERSION_COMPAT`, interpreter metadata, `ensurepip`, `packaging`, and `truststore` without spoofing OS versions or weakening TLS.
- **Controlled test page & evidence separation (`puma_canvas/local_test_page.py`, `puma_canvas/ios_smoke.py`, `export.py`):** Upgraded `ios_smoke.py` to `canvas.ios-smoke/2` with unique run markers, four distinct Safari stages, pseudonymous `device_ref`, separated `raw/` and `shareable/` folders, `smoke_report.md`, and `SHA256SUMS.txt`. Fixed partial-run and cancelled-run classification, case-insensitive `run_outcome` matching, `cancelled` summary counts, and empty-string integer guards across CSV, XLSX, JSON-LD, and HTML exports.
- **Allowlists & UI polish (`Install-PUMA-Canvas-Native.ps1`, `Review-PUMA-Canvas-Install.ps1`, `ui/modules/farm-workspace.js`, `ui/modules/workbench-settings.js`):** Added `macos_diag.py` and `local_test_page.py` to installer and review allowlists, formatted Doctor `Observed` objects as key-value lines, removed duplicate trailing punctuation in platform summaries, and aligned Settings prose with repository style rules.

## 0.9.0-rc.1 — 2026-12-29

Pre-release candidate (`preliminary_v1_candidate`, pending physical Mac and iPhone verification). Establishes reproducible runtime provisioning, standalone diagnostics, authenticated remote execution nodes, three-layer capability preflight, iOS Safari smoke harness, and five-level epistemic ground-truth separation.

### Managed Runtime, Packaging & Diagnostics
- **Managed runtime (`puma_canvas/runtime_manager.py`, `scripts/build-offline-bundle.py`, `scripts/install-mac-node.sh`, `scripts/uninstall-mac-node.sh`):** Pure standard-library `canvas.runtime/1` platform/ensurepip/`packaging`/`truststore` probes (no OS version spoofing or weakened TLS), hash-verified offline bundle verification, CycloneDX 1.5 SBOM generation, staged atomic install/upgrade/repair/rollback, and guarded uninstall.
- **Standalone PUMA Doctor (`puma_canvas/doctor.py`, `puma_canvas/doctor_remediation.py`):** Preserved `diagnose()` backward compatibility and added `canvas.doctor/2` (`43` checks across `host`, `python`, `android`, `ios`, and `canvas`, five separate readiness pillars, strict non-passing invariants), explicit authorised remediation with JSONL logging, and sanitised diagnostic bundle export.

### Execution Nodes, iOS Preparation & Ground Truth
- **Remote execution protocol (`puma_canvas/remote_node.py`, `puma_canvas/remote_client.py`, `puma_canvas/farm_service.py`, `puma_canvas/farm_routes.py`):** Upgraded to `canvas.remote-node/2` (backward compatible with `/1`), optional TLS 1.2+ with SHA-256 certificate pinning, Bearer enforcement on sensitive routes, nine-state host qualification lifecycle, exclusive per-device leases, `mission_sha256` validation, redacted `/v1/events`, and exact `pumapy==7.1.0` pin checking.
- **iOS fixes, smoke harness & capability model (`action_runner.py`, `puma_canvas/ios_smoke.py`, `puma_canvas/capability_model.py`):** Quarantined `IOSAlertHandler.click_buttons` permission-grant labels, propagated `platform` instead of hardcoding `"android"`, replaced unconditional iOS refusal with a host/prerequisite gate, added `Safari` smoke harness (returning honest `pending_physical_hardware` outside qualified macOS), and separated platform-independent intents from platform bindings and mission preflight.
- **Ground-truth & export hardening (`journal_store.py`, `export.py`):** Added five-level epistemic stage derivation (`intended`, `dispatched`, `reported_successful`, `independently_observed`, `artefact_independently_verified`), `mission_sha256`, `runtime_identity`, forged-claim stripping, platform-aware OS formatting, CSV/XLSX/JSON-LD parity, and explicit non-accreditation validation record notes.
- **UI, CLI & routes (`server.py`, `puma_canvas/cli.py`, `ui/modules/farm-workspace.js`, `ui/modules/workbench-settings.js`):** Added `/api/doctor/full`, `/api/doctor/export`, `/api/doctor/remediate`, `/api/runtime/status`, `/api/capability/preflight`, CLI `runtime` and `ios-smoke` subcommands, extended `doctor`, and added the Device Manager Qualification & Onboarding panel and Settings runtime summary.

## 0.8.0-rc.1 — 2026-12-25

Release candidate consolidating the Sanzo Wada No. 179 transformation, Operation Ecosystem, Operation Convergence Canvas improvements, and final maturation reliability, packaging, UX, and accessibility fixes (`preliminary_v1_candidate` stage).

### Reliability, Recovery & Blueprint Integrity
- **Single active lease invariant & port pool hygiene (`puma_canvas/farm_service.py`):** Added partial unique index `idx_farm_leases_one_active` enforcing at most one active lease per device; updated `_allocate_appium_port_locked()` to reclaim `external` ports once they are no longer busy; re-read fresh DB rows inside `reconnect_device()` before writing so concurrent leases/details are preserved.
- **Peer lease cleanup & scheduler cancellation (`puma_canvas/farm_provider.py`, `puma_canvas/engine/scheduler.py`):** Continued releasing remaining leases in `release_reservation()` if an earlier release fails (re-raising the first error), and called `cancel_event.set()` when a scheduler task raises `first_error`.
- **Process checks & graceful shutdown (`workbench.py`, `puma_canvas/cli.py`, `server.py`):** Handled Windows `ERROR_ACCESS_DENIED (5)` and POSIX `PermissionError` in `process_exists()`, added `TimeoutExpired -> proc.kill()` + inner `finally:` stdout close in CLI smoke check, and added `SIGTERM`/`SIGBREAK` handlers, bounded `worker.join(timeout=15)`, and clean-exit passive WAL checkpointing in `server.py`.
- **Blueprint seeding, hashing & book creation (`blueprints.py`):** Guarded `maps-calculated-route.yaml` with `_has_actions("google_maps", "search_place", "calculate_route")` to prevent `bp-builtin-maps-route` collision, included `condition` in edge sorting and preserved numeric `0` defaults in `compute_content_hash()`, and stripped `new_book_name` before truthiness checks.

### Packaging, UX, Theme & Accessibility
- **Version & allowlist alignment (`VERSION`, `pyproject.toml`, `Install-PUMA-Canvas-Native.ps1`, `Review-PUMA-Canvas-Install.ps1`, `New-PUMA-Canvas-NativeArchive.ps1`, `Start-PUMA-Canvas-Native.ps1`, `puma_canvas/synthetic_studio.py`):** Set version to `0.8.0-rc.1` (`0.8.0rc1`), added `puma_canvas.ecosystem` and `puma_canvas.interop` to `pyproject.toml`, synchronized all 10 live `puma_canvas/` files across installer and review allowlists, excluded `convergence/` and standalone `START_HERE.html` / `CONVERGENCE_START_HERE.html` from release archives, read `VERSION` dynamically in `synthetic_studio.py`, and replaced hardcoded `'Canvas 1.0.0'` in `Start-PUMA-Canvas-Native.ps1`.
- **Theme sync, Command Palette, docs & modal a11y (`ui/modules/journal-workspace.js`, `ui/modules/workbench-settings.js`, `ui/help.html`, `ui/canvas.css`, `ui/modules/blueprint-library.js`):** Honoured root `data-theme` inside Journal overlays and `Ctrl+K` Command Palette, grouped Command Palette `ACTIONS` contiguously, added explicit dark-theme selectors for the Blueprint board skin, updated Settings (`0.8.0-rc.1`, `· RC`, 5-workspace text) and Help (`Settings → Audio & Sound`), corrected blueprint import placeholder to `"format"`, cleared stale `#imp-bp-warn` banners on retry, and added `for=` associations on blueprint modal labels.

## 0.8.0-beta.7 — 2026-12-21

Major usability release introducing the Steam-style **Library** and **Datasets & Packs** workspace, **Device Manager** operational states and guided **Reset Readiness**, inline **GTL** log viewing inside **Journal**, and direct failure-to-Journal navigation from **Build**.

### Library & Datasets & Packs
- **Steam-style Library workspace (`puma_canvas/library_service.py`, `ui/modules/library-workspace.js`, `ui/library/library.css`):** Unified shelf view for saved scenarios, reusable blueprints, and test datasets with inline SVG geometric capsule artwork, smart collections, custom manual collection CRUD, Grid/Compact/List layouts, search, persistent notes and tags, and a device compatibility matrix showing live `Ready`, `Quarantined`, and `Maintenance` states.
- **Guided Launch scenario modal:** Explicit **Physical phone**, **Virtual phone**, and **Dry-run simulation** target selector, disabling quarantined or maintenance devices with plain-English reasons and supporting optional dataset pack attachment.
- **Preset-first test-data generation & uploads (`puma_canvas/synthetic_studio.py`):** Added **Datasets & Packs** with **Two-person chat**, **Web & media pack**, and **Quick smoke pack** presets, Small/Medium/Large sizes, collapsed **Reproducibility & advanced** settings, instant inline preview with copyable `Seed #...` badge, `Download .zip` (verified `application/zip` with `synthetic_ground_truth_manifest.json`), `Copy folder path`, and file-upload import clearly labelled **User-supplied** alongside **Generated** packs.
- **Instant cached notes hydration:** Hydrated item notes and tags immediately from the local cache when opening a Library detail view before background refresh completes.

### Build, Canvas Failure UX & Inline GTL Logs
- **Clearer halted runs & failure-to-Journal jumps (`ui/modules/run-overlay.js`, `ui/modules/execution-diagnostics.js`):** Halted or review-needed runs display **Stopped · review required** with an amber dot, inline stop reason, and direct **View failure & logs** buttons on the overlay, step popover, and right-click context menu.
- **Fixed execution step right-click routing (`ui/modules/board-interactions.js`):** Prevented the Canvas authoring `contextmenu` handler from swallowing right-clicks with `stopPropagation()` when an execution overlay covers a step card, allowing `#exec-step-ctx-menu` (`View failure & logs`, `View step status`, `Open in Journal`, `Copy diagnostic summary`) to open reliably above the bottom switcher bar.
- **Inline GTL viewer & 0-byte fallback (`server.py`, `journal_store.py`, `ui/journal/inspector.js`, `ui/journal/lightbox.js`):** Added `/api/journal/capture-snippet` and `.gtl` preview support so non-empty GTL logs render inline in both Inspector and Lightbox (`GTL log` badge, **Wrap**, **Copy**), while 0-byte pre-driver logs display a plain-English reason and structured `results.json` diagnostics inline.

### Device Manager & Navigation Shell
- **Renamed workspace & calm Home launchpad (`ui/modules/home-launchpad.js`, `ui/canvas.html`, `ui/modules/farm-workspace.js`):** Completed the transition from Farm to **Device Manager**, added the 4-card **Home** launchpad, standardised the bottom switcher order to **`Home | Library | Build | Journal | Device Manager`**, and moved dataset creation out of Device Manager into **Library → Datasets & Packs**.
- **Operational states & guided Reset Readiness (`puma_canvas/farm_service.py`):** Added persistent `available`, `quarantined`, and `maintenance` states with audit-diff history and live Library compatibility propagation, plus `/api/farm/devices/<id>/reset-readiness` blocking resets on active leases or running scenarios and warning about recorded accounts (Factory Reset Protection).
- **Packaging & version alignment:** Updated `VERSION` (`0.8.0-beta.7`), `pyproject.toml` (`0.8.0b7`), and runtime allowlists across `Install-PUMA-Canvas-Native.ps1` and `Review-PUMA-Canvas-Install.ps1` to include `library_service.py`, `library-workspace.js`, and `library.css`.

## 0.8.0-beta.6 — 2026-12-21

Reliability and polish release adding ADB refresh coalescing, faster device bundles, Journal verdict/overlap/inspector/peek/`WHERE` improvements, context-menu bottom-bar clamping, and Windows emulator RAM headroom checks.

## 0.8.0-beta.5 — 2026-12-21

Walkthrough refinement release delivering unified design tokens, the **Home** launchpad, persistent device profiles with field-level audit logs and live operations views, Journal usability improvements, and updated packaging pins.

## 0.8.0-beta.4 — 2026-12-20

Consolidation release bringing together provenance dimensions, environment epochs, `synthetic_core`, disposable provisioning, persistent Appium, the controlled browser harness, isolated live-lab subprocess iterations, MediaStore canonical paths, and synthetic export attribution.

## 0.8.0-beta.3 — 2026-12-20

Ecosystem integration release merging `0.7.0-beta.4` Journal correctness and 100k-row scalability with **PUMA Farm** compatibility adapters, diagnostics, **Synthetic Studio**, and controlled disposable provisioning.

### Compatibility Adapters, Diagnostics & Farm Completeness
- **In-memory runtime compatibility adapters (`puma_canvas/compatibility/adapters.py`):** Non-invasive, unconditionally restored patches (zero modifications to third-party `puma/` files) covering Android 15 Settings (`search_action_bar_title` / `search_bar_title`, `Display & touch` / `Display` scrolling both directions, and `BRIGHTNESS_SLIDER` `com.android.systemui:id/slider` verification), Chrome `124.0.6367.219` (FRE detection with virtual-only opt-in dismissal, EEA ad-privacy popup handler preferring `no_button` / `'No thanks'` over `ack_button` / `'Turn it on'`, and Tab Overview XPath compatibility notes), and Google Maps `11.129.0103` (locale diagnostics plus `"Make it your map"` → `Button[@text="SKIP"]` onboarding note).
- **Nine-category failure diagnostics & seven-state honesty matrix:** Wired `action_runner.py` to record `compatibility_adapters_applied` in `results.json` and the append-only ledger, attach plain-English `compatibility_diagnostic` summaries on `"Unknown state, cannot recover"` failures, and surface Farm compatibility readiness warnings in Canvas validation without weakening fail-closed physical handset transport or pledge guards.
- **Farm HTTP routes & operations (`puma_canvas/farm_routes.py`):** Mounted compatibility matrix, record, readiness, local APK installation, and ADB reconnect endpoints in `server.py` (with Demo mode mutations disabled).

### Synthetic Studio & Controlled Disposable Provisioning
- **Offline Synthetic Studio (`puma_canvas/synthetic_studio.py`, `ui/modules/synthetic-drawer.js`):** Mounted `/api/synthetic-studio/*` in `server.py`, allowlisted `/modules/synthetic-drawer.js` with `X-PUMA-Token` authentication, and added **Synthetic Studio** entry buttons inside **Blueprints** and **Farm** opening the modal drawer without adding a fourth primary workspace tab.
- **Merged `0.7.0-beta.4` Journal & Export improvements:** Preserved full server-side search/pagination, SQL planner fixes, bounded timezone caching, and streaming XLSX/temp-file ZIP exports.
- **Packaging & upstream patches:** Updated `Install-PUMA-Canvas-Native.ps1`, `Review-PUMA-Canvas-Install.ps1`, and `pyproject.toml` for all new `0.8.0-beta.3` modules and `docs/upstream_contributions/*`.

## 0.7.0-beta.4 — 2026-12-20

Journal correctness, full-dataset server-side search/pagination, SQL planner fixes, bounded timezone caching, and streaming exports.

### Journal Correctness & Server-Side Search / Pagination
- **Resolved the 500-row client-side search ceiling:** Moved search, filtering (device, app, session, scenario run, execution outcome, practitioner verdict, triage, evidence availability, date range, column filters, `include_system_audit`, `include_retracted`, `include_archived_epochs`, `record_scope`), deterministic sorting (`started_at`/`occurred_at_us`, `seq`, `id`), and pagination (`limit`, `offset`, snapshot-pinned `max_seq`) server-side in `journal_store.py`, `journal_query.py`, `server.py`, and `ui/modules/journal-workspace.js`.
- **Snapshot-pinned pagination & honest status banners:** Added `ov-pagination-bar` showing exact matching and total counts across the full dataset, server-computed summaries across both `GET /api/journal` and `POST /api/journal/query`, distinct `known_apps` across the whole dataset, snapshot-pinned `max_seq` paging for duplicate-free pagination during live recording, explicit error banners on backend failure (never masquerading as zero matches), and a unified `"page"` export scope alongside `"filtered"`, `"selected"`, and `"all_phones"`.

### Database Planner & Streaming Exports
- **SQL fast path & planner fixes:** Enabled `include_system_audit=False` (including exact `attempted_execution` stub exclusion), date bounds, archived-epoch filtering, and offset pagination on the SQL fast path; fixed the `manual_amend_cnt` `idx_journal_entries_kind_retracted` planner trap with unary `+entry_kind` (forcing PK lookup even without `ANALYZE`); replaced `get_summary()` full Python hydration with pure SQL aggregation; removed duplicate `list_entries(limit=0)` in `export.py` via `journal_store.count_entries()`.
- **Bounded timezone caching:** Added `@lru_cache(maxsize=256)` to `puma_canvas.timezones._resolve_zoneinfo`, eliminating repeated uncached `ZoneInfo` / `importlib` filesystem lookups on Windows without `tzdata` while preserving exact historical/DST semantics.
- **Streaming XLSX & temp-file ZIP assembly:** Switched `journal.xlsx` export to streaming `xlsxwriter(constant_memory=True)` with reused format objects, literal-string formula-injection protection, preserved leading zeros/Unicode/multiline content, and transparent disclosure on `Overview` when cells exceed Excel's 32,767-character limit (full text remains in CSV/JSONL/HTML/ZIP). Temp-file ZIP assembly ensures failed exports never emit partial archives.

## 0.7.0-beta.3 — 2026-12-20

End-to-end runtime integration release connecting every `0.7.0` seam across live HTTP routes, execution runtime, Journal persistence, and exports.

### Runtime Integration & Connected Call Paths
- **`DeviceProvider` across runtime & APIs:** `scenario_engine._run_with_device_ownership()` now acquires and releases device reservations exclusively via `puma_canvas.device_provider.get_device_provider()` (zero double-locking, strict `finally` release on success, error, or cancellation), captures deep-copied immutable environment snapshots and `device_epoch_id` before execution, and persists them through Journal entries and all export formats. `server.py` consults any custom non-`LocalAdbDeviceProvider` on `GET /api/devices`, `POST /api/discover`, and `POST /api/devices/discover` while preserving default local ADB behaviour.
- **Dynamic device file-chain wiring:** `action_runner.py` now records immutable on-device produced-file receipts via `record_produced_file()` (with live ADB size + SHA-256 probing via shared `probe_device_file_adb()` and explicit ledger events) and enforces fail-closed consumer verification across both navigated and direct action dispatch paths. `compiler.py` and `scheduler.py` propagate upstream receipt IDs from DB/diagnostics into downstream `device_file_bindings` and attribute both producer receipts and verified consumer bindings in Journal `evidence_refs` and exports.
- **Manual-checkpoint `/resume` verification forwarding:** `POST /api/scenario-runs/<id>/resume`, `scenario_engine.resume_mixed_plan()`, and `ui/modules/manual-activity.js` now forward `fresh_state_sha256` and `device_epoch_id` into constant-time `consume_resume_authorization()`, failing closed without burning the single-use token on mismatch.
- **Synthetic provenance & bundle import:** Added strict `normalize_synthetic_provenance()` validation, `scenario_engine.import_synthetic_bundle()`, and `POST /api/synthetic/import-bundle` requiring explicit `is_synthetic: true` attribution and SHA-256 manifest verification. Synthetic provenance flows intact through scenarios, runs, append-only Journal `parameters_json` (no v13 schema bump), and CSV/XLSX/HTML/JSON/JSON-LD/ZIP exports, always distinctly labelled as synthetic.

## 0.7.0-beta.2 — 2026-12-20

Standalone **Canvas & Journal** hardening release delivering software independence from developer env vars, up to `39.8×` faster 100k-row Journal queries, unified Light / Dark / Auto appearance across the entire app, hardened manual-checkpoint resumption, and clean-recipient **Operation Wear** compatibility on pinned NFI PUMA `7.1.0`.

### Independence, Demo & Installer Verification
- **Bundled capability register (`docs/puma_app_capabilities.json`):** Shipped pinned NFI PUMA `7.1.0` capabilities (`0` developer paths) with deterministic resolution order (`PUMA_RESEARCH_ROOT` → sibling `docs/` → repo-bundled `docs/`).
- **Clean-recipient `Operation Wear`:** Added `blueprints/operation_wear_native.yaml` (`bp-demo-operation-wear-native`) built solely from pinned upstream NFI PUMA `7.1.0` actions (`whatsapp`, `open_camera`, `google_chrome`, `google_maps`, `settings`, plus `manual_checkpoint`) while keeping `operation_wear_demo.yaml` for research branches.
- **Disposable migration verification:** Tested disposable copies of `Beta05` (`v11 → v13`) and `Beta062-Cycle8` (`v13 → v13`) SQLite profiles confirming zero lost records and untouched original SHA-256 digests.

### Journal Scale, Manual Recording & Unified Theme
- **100k-row scalability (no schema bump):** Added 9 idempotent composite/partial covering indexes in `journal_store.py`, split `IS_SUPERSEDED_SQL` `EXISTS` branches, reverse time-index driving, scoped hydration in `query_entries`, SQL fast-path `list_entries`, and `heapq` causal ordering (`query_entries` p1 @ 100k: `8,249.97 ms → 207.53 ms`, SQL `646.89 ms → 3.37 ms`).
- **Quick Record rapid-entry polish:** Added **Duplicate previous**, **Dataset / Session** selector (including explicit `Unassigned` while another session is active), and sticky Enter-to-save description focus.
- **Unified Light / Dark / Auto theme:** Single shared `puma.appearance.v1` preference in **Settings → General & Timezone → Appearance**, synchronised across Build, Journal, popovers, and dialogs without altering `Board colours`.

### Execution Assurance
- **Manual-checkpoint hardening:** `manual_checkpoint.consume_resume_authorization()` now verifies `fresh_state_sha256` and `device_epoch_id` using constant-time `hmac.compare_digest` without burning the single-use token on mismatch.
- **Gap analysis & failure-mode tests:** Recorded full §9–§26 status in `v070_gap_analysis.md` and added real-runtime failure-mode tests covering uncertain outcomes, owner loss, single-use resume tokens, cancellation, and stop-on-failure semantics.

## 0.7.0-beta.1 — 2026-12-20

Focused **Canvas & Journal** stabilisation release delivering independent manual recording, immutable historical device snapshots, filter-aware transparent exports, Canvas authoring upgrades, the flagship `OPERATION WEAR` demo blueprint, and the pre-Farm `DeviceProvider` seam.

### PUMA Journal, Integrity & Exports
- **Immutable historical device snapshots:** Records phone alias, model, manufacturer, Android version, clock offset, timezone, and measurement timestamp inside each entry's immutable `parameters_json` (no v13 schema bump; append-only triggers remain intact). Renaming a phone or changing its clock offset later no longer rewrites older Journal rows.
- **Quick Record bar & direct screenshot capture:** Toggle with **Record activity** (`Shift+M`) to log manual or retrospective entries without Appium, remembering the last phone and app, offering 6 quick activity chips, preserving distinct `occurred_at` vs `recorded_at`, flagging retrospective entries, and capturing authorised connected Android screenshots via `POST /api/journal/capture-screenshot` with SHA-256 verification.
- **Spreadsheet ergonomics:** Added `Ctrl+C`/`Cmd+C` TSV copy of selected or focused rows matching visible columns, plus double-click / button inline Notes editing routed cleanly through revisioned `amend_entry`.
- **Transparent `"filtered"` export scope:** Export the exact active Journal search / `WHERE` / column / triage view alongside the existing 6 scopes. `manifest`, `html_dossier`, `OPEN-FIRST.html`, and the XLSX `Overview` sheet now record `scope`, `included_count`, `excluded_count`, `total_matching_dataset`, `active_filters`, `selected_devices`, `selected_sessions`, `timezone`, and `export_version`.

### PUMA Canvas, Roles & Pre-Farm Boundary
- **Cleaner control palette:** Removed disabled `Loop`, `Condition`, and `Parallel` chips from the modal and dead stub toast from `spawnControlNode`, pointing practitioners directly to **Repeat**, **Phone Lanes** parallel stages, and **Edge Conditions**.
- **Copy & paste + crash-safe drafts:** Added in-app `Ctrl+C`/`Ctrl+V` cloning for single or multi-selected nodes (preserving internal edges and offsetting `+40, +40`), plus debounced single-slot `localStorage` draft autosave (`puma_canvas_unsaved_draft_v1`) and a calm recovery banner on reload.
- **Consistent role colours & swapping:** Deterministic role colour palette shared across Canvas node pills, Phone Lanes headers, and Step Stack chips, plus one-click **Swap phones** for two-role plans in **Phone Roles**.
- **Human-assisted step clarity:** Enhanced the paused intervention panel with live elapsed timer, target phone, operator note, optional evidence attachment hook, explicit **Confirm completed & resume**, **Skip step**, and **Stop scenario** controls, and clear wording that showing an instruction does not prove completion.
- **Flagship demo & pre-Farm seam:** Added `blueprints/operation_wear_demo.yaml` (fictional **Alice** & **Bob** two-phone workflow with file-chained photo send, browser visit, human-assisted checkpoint, and deletion step) and `puma_canvas/device_provider.py` (`DeviceProvider` ABC + `LocalAdbDeviceProvider` + immutable environment snapshots + virtual/physical capability reporting).
- **Version & CI alignment:** Aligned `VERSION` (`0.7.0-beta.1`) and `pyproject.toml` (`0.7.0b1`), added explicit Node 20 setup to the `python-windows` workflow in `.github/workflows/ci.yml`, and updated receipt allowlists in `Review-PUMA-Canvas-Install.ps1`.

## 0.6.0-beta.2 — 2026-12-20

Major **PUMA Journal** and multi-phone workflow release built on the append-only SQLite v13 backend, plus nine polish cycles driven directly by live two-phone Android testing.

### PUMA Journal & Evidence UX
- **Calm one-pane Clean Sheet default:** Opens to a single readable table (`Date & Time`, `Phone`, `App`, `Activity`, `Evidence`, `Status`, `Notes`) with optional slide-over **Inspector** and **Runs & Sessions** tree. Switch anytime to **Detailed** or **Technical** (`0px` horizontal overflow at `1366×768`), **Ledger / Run-Step / App-Grouped**, or **Light / Dark / Auto** theme.
- **Clear execution vs verdict states:** Separates execution outcome (`Not run (skipped)`, `Attempted · failed`, `Ran · awaiting review`, `Ran · passed`, `Manual entry`) from practitioner verdict (`Confirmed`, `Partial`, `Failed`, `Unable`, `Unreviewed`), adds **Hide not-run (skipped) entries** (retaining keyboard focus), and hides duplicate `attempted_execution` stubs by default.
- **Zero-new-tab evidence & smart auto-save:** Adds Hover-Peek previews, Split View & Full View Lightbox with scrollable GTL logs, SHA-256 verification, red **Close split** button, click-outside minimise, `Save & exit`, and revision-synced auto-save with zero `HTTP 409` conflicts. **Edit…** and **Mark invalid…** modals layer cleanly above Split View.
- **Columns, dual clocks & lifecycle archiving:** Adds drag-to-reorder and drag-to-resize columns, per-column filters with **Reset filters**, separate `Phone` and `App` columns with Android/iOS logos, editable phone aliases, high-contrast spectrum colours, non-blocking PC vs phone clock-drift notices, OS/app install-date prompts, and archived phone lifecycles (removing unused `Custodian` and `Bench location` fields).
- **Multi-phone Export Hub:** Select multiple phones or runs and export beautified `.xlsx`, `.csv` (with separate local Journal and device-clock columns), print-ready `gtd-dossier.html`, CASE/UCO JSON-LD (`gtd-provenance.jsonld`), and complete `.zip` bundles with `SHA256SUMS.txt`.

### Build, Phone Lanes & Quick Run
- **18-stage blueprint expansion & Receiving cards:** Multi-stage blueprints (including the neutral **Two-phone multi-app workflow (18 stages)**) expand across their real execution stages in **Phone Lanes** and **Step Stack** with a collapse toggle. Target-handset cards show dashed **Receiving** styling so sender actions and receiving phones stay unmistakable.
- **Scroll preservation & wheel pan:** Preserves `scrollTop` and `.ic-timeline-scroll.scrollLeft` across every live rebuild and maps vertical mouse wheel cleanly to horizontal **Phone Lanes** scroll.
- **Shared Blueprint Quick Setup & authoring:** Adds **Auto-assign connected phones**, **Swap phones**, inline unconfirmed-account check, collapsed optional parameters, grouped readiness issues, **Smart snap** on click (default on in **Settings**), searchable package/app dropdowns, and cross-phone recipient lookup.
- **Quick Run smoothness & reliability:** Auto-refreshes connected phones on **Run**, replaces blocking Quick Run failure holds with non-blocking teardown notices (strict bench profiles retain holds), preserves explicit non-default step `on_failure` overrides in `blueprint_compiler.py`, parses camera booleans case-insensitively, and allows logged one-shot Phase-1 `app_restarted_pre_activity` recovery in Quick Run only.
- **Masthead & switcher logo fix:** Removed `image-rendering: pixelated` on high-resolution `canvas-mark.png` and `journal-mark.png` marks and aligned intrinsic dimensions so both logos render sharply.
- **Relational backend & packaging:** SQLite v13 append-only triggers, parameterised `WHERE` compiler, optimistic concurrency control, and offline install receipts covering all new modules.
- **Upstream NFI PUMA fix:** Reported `en-GB` Google Maps `"Cycling mode"` selector mismatch upstream at [NetherlandsForensicInstitute/puma#361](https://github.com/NetherlandsForensicInstitute/puma/issues/361) with minimal backwards-compatible [PR #362](https://github.com/NetherlandsForensicInstitute/puma/pull/362).

## `0.5.0-beta.1` — Functional Windows + Android Beta (`2026-12-19`)

First functional **Windows x64 + Android** beta release (`public_beta` stage), advancing from `0.1.0-alpha.1` as a no-code visual workbench for generating realistic mobile ground-truth and training data — featuring a modular frontend, automated tests, GitHub Actions CI, live Android Quick Run execution, DaVinci-style multi-phone sequencing, and beautified Excel and CSV exports.

### Execution & multi-phone sequencing
- **Quick Run direct Android execution:** Run connected, ADB/Appium-ready Android handsets directly from a saved plan with one-tick phone confirmation, cooperative device ownership locks, single-use receipts, exact saved-plan SHA approval, no automatic retry, and sticky quarantine on unclean exits (plus guarded **Phone checked — clear hold** recovery).
- **DaVinci-style Phone Lanes timeline & shared stage ordering (`ui/modules/plan-sequence.js`):** One deterministic topological stage sequence drives **Canvas** (`S1`/`S2` stage pills and multi-phone `Arrange`), **Step Stack** (grouped by concurrent execution stage with phone colour indicators), and **Phone Lanes** (sticky stage ruler, Phone × Stage tracks ordered top-to-bottom by first stage appearance, live playhead, SVG cross-track Bezier connectors, compact payload snippets, `+Xs wait` delay pills, explicit `After S# · Phone` dependency badges, one-click **`+ Next on [Phone]`** cross-phone chaining, and drop-to-chain in `+ Next stage`).
- **Always-visible Stop & long-running detection:** Dedicated **Stop** button during active runs (top bar, overlay pill, and inspector), optimistic `"Stopping…"` state, and automatic long-running prompt (`60s` warning / `120s` critical) with pulsing ring, floating `?` dismissal dialog, operator-reported note logging, and `? Slow` reopen chip.
- **Explicit app-version drift handling:** One-time confirmation for testing a different installed app version without blocking the workflow or misrepresenting compatibility.

### Authoring UX, visual polish & audio
- **Modular frontend (zero build step):** Split monolithic `ui/canvas.js` down from ~637 KB to 31 focused ES modules (~92 KB entry point) with zero Node build requirement.
- **Original artwork & persistent per-app colours:** 23 original PUMA Canvas SVG application cues (`EUPL-1.2`), deterministic per-app card colours across Canvas / Step Stack / Phone Lanes, inline phone selector dropdown directly on action and blueprint blocks, Select-group drag-box marquee with inline group renaming, and manual activity app-context inheritance.
- **Traffic-light execution styling & Power Automate indicators:** Crisp green (returned/confirmed/verified), orange (needs review / drift), red (failed/rejected), and blue (running) borders, progress tracks, spinners, and live elapsed counters across all views; fixed execution overlay clearance, unclipped `Return to Canvas`, expanded Blueprint `z-index`, and wrapping drift pills.
- **Audio cues (`24` CC0 Soft `.mp3` files):** Bundled 24 unmodified CC0 cues from `romainsimon/uisfx` mapped by action valence (positive, negative, neutral) with mute/volume controls.
- **Built-in offline Help guide (`/help.html`):** Self-contained, CSP-compliant plain-English help guide covering setup, ADB/Appium prerequisites, authoring, execution, and evidence export.

### Exports, timezones & automated tests
- **Offline IANA timezone engine (`puma_canvas/timezones.py` + `iana_tz_data.json`):** 419 zones and 4,132 DST transitions (2020–2035) with **UK (`Europe/London`)** default and live filterable pickers in Settings and Export modals.
- **Beautified Excel & CSV exports (all writers):** Upgraded both `export.py` (pure Python `openpyxl`, removing `excel.mjs` / Node runtime coupling) and `session_recorder.py` (`xlsxwriter`) with navy banners, `#2563EB` accent borders, coloured sheet tabs, `Segoe UI` typography, zebra rows, crisp borders, `auto_filter` dropdowns (preserving custom fills instead of `TableStyleLight9`), traffic-light status badges across all sheets, primary vs secondary header hierarchy, `>= 27`-char date columns (preventing `######`), UK day-first `dd/mm/yyyy hh:mm:ss.000` dates, left-aligned key operational columns, clean UTC CSV timestamps (`dd/mm/yyyy HH:MM:SS.mmm UTC`), UTF-8 BOM + CRLF, newline collapsing, and formula-injection neutralisation. Canonical ISO UTC remains preserved in `manifest.json` and `activities.jsonl`.
- **Automated testing, CI & packaging:** Added `.gitignore`, `.github/workflows/ci.yml`, `151` Python unit/integration/adversarial tests, `46` JS `node --check` syntax checks, deterministic `New-PUMA-Canvas-NativeArchive.ps1` source manifests, and `Review-PUMA-Canvas-Install.ps1` receipt checks covering `timezones.py`, `iana_tz_data.json`, `app-colors.js`, `plan-sequence.js`, and `help.html`.

### Current beta scope
- Windows x64 + **Android** physical execution (physical iOS execution requires macOS/Xcode/WDA and is unsupported on Windows).
- Interactive drag-to-retime and ripple-delete on Phone Lanes and Run Journal are planned for `0.6-beta` and later releases.
- See [`KNOWN_LIMITATIONS.md`](KNOWN_LIMITATIONS.md) for platform support and app quirks.

## 1.0.0 Offline · private release qualification (historical snapshot)

- Clear Canvas drag-and-drop, Step Stack and Phone Lanes share one plan, with a readable inspector, Library and named dialogs.
- Reuse pinned blueprint books and typed inputs. Planned links, unresolved prerequisites and verified outcomes remain distinct.
- Rehearse bounded local fixtures, review ordered Demo trials and open portable receipts; keep original timestamps and append corrections.
- Build editable reciprocal text threads for exact saved test contacts. These are review-only and never dispatch or verify delivery.
- Separate offline Windows installation and rollback; physical handset PUMA, live multi-device ordering, on-device recovery and independent examiner review are deferred.

## 0.1.0-alpha.1+candidate.3 · Unreleased · 16 December 2026

- Occupied fixed ports stop with the exact build, mode and a next step, before opening a browser or initialising the profile.
- Explicit -Port 0 obtains an OS-assigned port and the launcher prints the actual address. The browser identifies the server's build.
- Existing installs, execution behavior, runtime pin and schemas are unchanged.

## 0.1.0-alpha.1+candidate.2 · Unreleased · 16 December 2026

- Named Canvas controls, keeping native action and blueprint composition.
- Linked test-phone accounts fail closed on identity conflicts.
- Imported outcomes retain their declared status without establishing physical dispatch.
- Append-only recorder corrections include reason, reported author and original time.

See Candidate 2 review (archived `docs/CANDIDATE_2_REVIEW.md`, removed in the documentation rewrite) for historical limits and release gates.

## `0.1.0-alpha.1+candidate.1` · Unreleased · 16 December 2026

Derived from public `9c000a88ac17457a0acd160fc7b240c1f555637d`. Changes are private candidate modifications, not a new public tag.

- Isolated offline rehearsal through the real scheduler, with explicit non-device outcomes and a deliberate failure.
- Revision-aware save, run and history checks; no pre-filled successful result; blocked approval of simulated activity.
- A static review report in the run ZIP and offline checker with optional expected digest, run and revision.
- New local approval on plan transfer, typed input preservation and correction to the WhatsApp starter output. A single tick is not proof of delivery.
- Stronger selection, viewport, keyboard and colour feedback. Avoid rebuilding every card on same-density wheel zoom.
- Optional installer ZIP digest check, local regression suite, and archive packaging without third-party app icons.
- No claim of general physical compatibility, successful migration, tool validation or human acceptance.

## `0.1.0-alpha.1` — Experimental Alpha (`2026-12-14`)

### Bug fixes

- **Prevented silent parameter loss on Apply (P0):** Updated `ui/canvas.js`, `blueprints.py`, `scenario_engine.py`, and `action_catalog.py` so opening and applying a configuration card preserves unrecognised action inputs (`node.inputs`), session inputs (`session_inputs`), blueprint parameters (`param_values`), nested blueprint step parameters, and Magic Variable bindings with their original JSON types and structure.
- Added a compact **Unavailable parameters** section in affected configuration cards showing the parameter name, preserved value (with existing sensitive-value redaction), explanation, and explicit confirmation-gated removal, while keeping backend compatibility validation fail-closed for incompatible actions.

### Practitioner review and usability improvements

- Added **Intended activity** summaries and absolute execution timing (`DD/MM/YYYY HH:mm:ss` with explicit timezone and timestamp provenance) in the Execution Inspector and evidence exports, sourced strictly from preserved executed scenario revisions and recorded attempt inputs.
- Removed inappropriate platform and origin filter controls from the Blueprints library tab while retaining them in the Actions tab and preserving underlying platform compatibility metadata.

## `0.1.0-alpha.0` — Experimental Alpha (`2026-12-14`)

### Packaging, launchers, and documentation

- Added dedicated **Normal practitioner mode** (`Start-PUMA-Canvas.ps1`, port `8642`, `--native-only`, `native-data`) and isolated **Demonstration mode** (`Start-PUMA-Canvas-Demo.ps1`, port `8643`, `--native-only --preview`, `demo-data` seeded with synthetic `[SIMULATION]` Native fixtures via `preview_seed.ensure_native_demo_db()`).
- Updated `Start-PUMA-Canvas-Native.ps1` with `-Live` and `-Mode` parameters while retaining Demonstration mode as the safe default when run without arguments.
- Updated `Install-PUMA-Canvas-Native.ps1` to support destination paths with spaces, offline (`-PumaBundle`, `-Wheelhouse`) or verified `-Online` NFI PUMA `7.1.0` installation, and archive (`-CanvasArchive`) or extracted directory (`-CanvasDir`) sources.
- Added the toolbar **Device execution disabled** badge in Demonstration mode and the **About & compatibility** dialogue displaying Canvas version, Native PUMA pin, active mode, tested platform scope, and known limitations.
- Updated `New-PUMA-Canvas-NativeArchive.ps1` to assemble clean, sanitised recipient ZIP archives from a pinned commit.
- Licensed PUMA Canvas under `EUPL-1.2` (`LICENSE`, `Copyright (c) 2026 DFBlackCat`) and published complete British English documentation (`README.md`, `GETTING_STARTED.md`, `USER_GUIDE.md`, `KNOWN_LIMITATIONS.md`, `TROUBLESHOOTING.md`, `CONTRIBUTING.md`, `SECURITY.md`, `THIRD_PARTY_NOTICES.md`).

### Product safeguards

- Added visible unsaved-state indicators (**Save •**, browser tab `• ` prefix), `Ctrl+S` / `Cmd+S` save interception, `beforeunload` warning, Save / Discard / Cancel prompts across scenario switches, and `#node-card` unapplied-edit protection.
- Preserved unsaved device-profile edits across workspace reloads and added inline confirmations before clearing the canvas or deleting accounts, recipients, or personas.
- Disabled unsupported control-flow blocks (**Loop**, **Condition**, **Parallel**), blocked mixed physical-and-synthetic workflows fail-closed, enforced Native-only pack restrictions, and restored nested popover focus on `Escape`.

### Execution history and recorder-independent exports

- Added persistent cross-scenario **Runs** execution history that survives restarts and edits or deletions of the original scenario.
- Added read-only historical scenario inspection, deferred practitioner review completion, scenario duplication from preserved revisions, and recorder-independent exports (`CSV`, formula-neutralised `XLSX`, `JSONL`, `JSON` manifest, individual native artefacts, and `.zip` packages with `SHA256SUMS.txt`).

### Forensic integrity and attribution

- Enforced strict run-selection isolation (`run_ids: []` and malformed payloads return `HTTP 400`).
- Added explicit synthetic attribution (`[SIMULATION]` / `is_synthetic_simulation`) across JSON, XLSX, and ZIP manifests.
- Preserved earlier repetition failures, practitioner rejections, and partial evidence on exceptions.
- Separated `Returned`, `Confirmed`, `Rejected`, and `Independently verified` semantics and protected recording and manual evidence directories.
