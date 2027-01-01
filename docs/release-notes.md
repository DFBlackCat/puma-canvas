# Release notes

The current release candidate of PUMA Canvas is **`0.9.0-rc.7`** (`1 January 2027`, branch `feat/bastion-0.9.0-rc7`, built on `feat/intervention-0.9.0-rc7`, stage `preliminary_v1_candidate`, local release candidate pending Gate J physical acceptance on dedicated Apple Silicon Mac, iPhone, and Android devices). For the complete chronological record, see [CHANGELOG.md](../CHANGELOG.md).

## Current release candidate: `0.9.0-rc.7` (`preliminary_v1_candidate`)

- **Operation INTERVENTION mid-run failure recovery:** Added append-only `scenario_run_interventions` persistence with monotonic triggers (`puma_canvas/engine/intervention.py`), fast missing-element (`SearchCell`) versus long-running stall and uncertain-physical-effect classification, fail-closed replay refusal (`HTTP 409`) on uncertain effects or exhausted retries, authoritative DAG blast-radius analysis, strict `action_catalog` parameter-override validation, loopback endpoints `GET /api/scenario-runs/<srun_id>/intervention` and `POST /api/scenario-runs/<srun_id>/intervention/decide`, and the calm hotkey-guarded Focal Recovery Panel (`ui/modules/intervention-panel.js`).
- **Append-only provenance and Excel-independent exports:** Linked every intervention decision to immutable Journal records (`operator_reported=True`, `independently_verified=False`) and `manual_intervention` lifecycle events, exposing all nine intervention provenance fields across CSV, JSONL, HTML dossier, manifest JSON, ZIP evidence packages, and `xlsxwriter`-backed XLSX workbooks (including the `Interventions` worksheet) when `openpyxl` is absent.
- **Operation CLARITY `CLR-L01` to `CLR-L07` closure:** Resolved responsive Journal Inspector CSS specificity, Build lane header truncation and unassigned-role copy, node-editor sentence punctuation, Library single-scroll detail layout, residual pill-radius consolidation across Journal and Observer badges, and polite `aria-live` resizer announcements.
- **Operation BASTION hardening, provenance, and onboarding remediations:** Enforced authoritative **Strict**, **Assisted**, and **Best effort** execution policies; tightened atomic and idempotent `awaiting_intervention` crash recovery (safe expiry to `completed_with_review` with zero auto-replay); aligned JSON-LD export parity across all eleven intervention provenance fields plus `prov:wasInformedBy`; added the **Return to intervention** link from **Journal** when a run awaits operator input; wrapped long keys in the Journal Inspector **Details** view; hardened preview-mode server guards; applied measured performance optimisations; pinned `lxml==6.2.1` explicitly in `pyproject.toml` and `requirements-canvas-native.in` (matching both `win-amd64` and `darwin-arm64` lockfiles); and added the concise [iOS setup quick guide](ios-setup.md) alongside [macOS and physical iPhone setup guide](IOS_MACOS_SETUP.md). Physical Gate J acceptance remains `BLOCKED-HARDWARE`.
- **Documentation and reconciliation:** Delivered [iOS setup quick guide](ios-setup.md), [macOS and physical iPhone setup guide](IOS_MACOS_SETUP.md), [INTERVENTION design and audit](intervention/INTERVENTION_DESIGN_AND_AUDIT.md), and [PARITY and INTERVENTION reconciliation](intervention/PARITY_AND_INTERVENTION_RECONCILIATION.md). Physical Gate J acceptance on Apple Silicon Mac, iPhone, and Android hardware remains pending (`BLOCKED-HARDWARE`).

## Prior release candidate: `0.9.0-rc.6` (`preliminary_v1_candidate`)

- **Design tokens, badge restraint, and unified toast:** Introduced `--puma-radius-badge: 4px`, tightened panel and control radii across the shared CSS layers, removed or converted `119` full-pill (`999px` / `radius-pill`) declarations (`118` net), and unified `#toast` as a bottom-right surface notice with a `3px` semantic accent bar.
- **Resizable Journal Inspector and dark-mode contrast:** Added `#ov-insp-resizer` (drag, keyboard, double-click reset, persisted under `localStorage["puma.journal.inspectorWidthPx"]`), moved the **Build** jump button into `.ov-insp-head-actions`, defaulted empty Practitioner Review notes collapsed behind **Add note** (auto-expanding existing notes), and fixed dark-mode surface tokens on `.ic-sim-loc-panel` while preserving the `#DD4027` warning accent.
- **Build device-frame lane headers and form hardening:** Replaced solid Deep Lyons Blue (`#1C4286`) swimlane blocks with neutral rail headers, device-frame silhouettes, platform eyebrows, connection status, and **Assign name** affordances for unnamed or unassigned lanes. Eliminated horizontal overflow in `#node-config-form` and the Open Camera zoom slider.
- **Verification and audit record:** Added `tests/test_clarity_visual_and_ux.py` (stdlib-only headless Chrome CDP suite) and [CLARITY design and audit](clarity/CLARITY_DESIGN_AND_AUDIT.md), including an honest integration status audit of INTERVENTION, OBSERVER, and PARITY. Physical Gate J acceptance on Apple Silicon Mac, iPhone, and Android hardware remains pending.

## Prior release candidate: `0.9.0-rc.5` (`preliminary_v1_candidate`)

- **Complete eligible `pumapy==7.1.0` parity (`207/207`, zero unresolved):** Audited all 94 `.py` files (`578` raw operations, `545` live `inspect.signature` checks, zero mismatches). Exposed eight undecorated iOS public methods (`ios_app_store.uninstall_app`, `ios_apple_maps.end_navigation`, `start_route`, `stop_route`, `ios_whatsapp.answer_call`, `decline_call`, `group_exists`, `in_connected_call`) and nine shared `PumaDriver` location and route methods under `device_location` / `ios_device_location`. `docs/bridge/IOS_ACTION_MATRIX.csv` now covers `111` rows (`ok_inert_double` on all `111`; `physically_observed: false` pending Gate J). Legacy `whatsapp_business` (`33` methods deprecated since PUMA `3.0.0`) stays explicitly `inventory_only`.
- **Scoped persistent session worker and five inspectable presets:** Added `puma_canvas/engine/persistent_session_worker.py` (one isolated child worker per `(scenario_run_id, device_id)` with explicit cleanup and `location_cleanup.json`), five editable visible-step presets (`puma_canvas/parity/presets.py`), and hardened parameter contracts (`ios_apple_maps.start_route` integer speed and no `TRANSIT`, `snapchat.send_snap` mutual exclusion, `google_camera.record_video.duration`, `telegram` and `whatsapp` bounds and unions).
- **Editor ergonomics, provenance, and XLSX fallback:** Added collapsible `More options` drawer, `20` contextual `Next steps` follow-on chips, `OpenCamera` `0.0–1.0` control-bar fraction zoom slider, tri-state `GoogleCamera` `front_camera`, simulated-location provenance (`Simulated location (not physical travel)`, `physical_travel_claim: false`) and `residual_location_state_possible` warnings across Journal and exports, and an automatic `xlsxwriter` XLSX export fallback when `openpyxl` is absent.
- **Practitioner guides:** Added [Practitioner parity summary](parity/PRACTITIONER_PARITY_SUMMARY.md) and [Physical acceptance card](parity/PHYSICAL_ACCEPTANCE_CARD.md). Separate visual-design feedback (tighter radii, popup harmonisation, and Build phone-frame lane header) is not included in `0.9.0-rc.5`.

## Prior release candidate: `0.9.0-rc.4` (`preliminary_v1_candidate`)

- **Shared version decision contract (`canvas.version-decision/1`):** Unified version evaluation across preflight validation, Run review, Journal recovery, runtime execution, and exports (`puma_canvas/version_policy.py`), distinguishing `exact_match`, `known_mismatch`, `unknown`, `stale`, and `conflicting` readings. Persists trustworthy observations even on exit-2 halts into `device_version_observations` (hashed identifiers only), labels bundled Apple system apps explicitly as OS-derived without applying OS fallback to third-party apps (`ios_whatsapp` and `ios_telegram`), and rejects live version shifts after approval (`approval_version_changed`).
- **In-workflow Run review, scoped exceptions, and linked recovery:** Added the **Version mismatch review** modal in Run (`Cancel` safe default, **Run once**, and revocable **Remember for this configuration** stored in `local_version_exceptions` with 30-day default expiry), the **Saved version exceptions** card in Settings, non-truncating **Exploratory** pills and `pinned_version` display in Journal, **Review mismatch** recovery linked by `parent_scenario_run_id`, and strict-profile protection preventing remembered exceptions from relaxing pinned bench runs.
- **Export provenance and isolated Mac launch:** Added additive CSV, XLSX, and JSON-LD version-decision provenance columns and `puma:*` properties while excluding `local_version_exceptions` from exports. Added `scripts/mac_launch_rc4.sh` (targeted by `Start-Canvas-Mac.command` while preserving `scripts/mac_launch_rc3.sh`) with import-path guards, isolated `../canvas-rc4-data`, and automatic stripping of remembered exceptions when importing prior RC2 or RC3 data.

## Prior release candidate: `0.9.0-rc.3` (`preliminary_v1_candidate`)

- **macOS iOS discovery, reconciliation, and unified readiness:** Added bounded read-only `xcrun devicectl` discovery with strict `xctrace` fallback (`puma_canvas/ios_discovery.py`), UDID reconciliation preserving manual aliases and blank `last_seen` (`Never connected`), stale-scan generation guards, and a single authoritative six-dimension readiness evaluator (`puma_canvas/ios_readiness.py`) shared across Phones, Build, Quick Run, admission, and dispatch.
- **Backend-only iOS dispatch, version readback, and export parity:** Added verified `--allow-ios-execution` enforcement in `executor.py` and `normal_admission.py`, `ios_discovery` test-device pledge support, observed iOS OS/app version readback with blank `android_release`, additive Journal and export metadata, strengthened signing/UDID redaction, lazy `plistlib`/`pyexpat` probing inside `macos_diag.py`, and local CLI Canvas comparison in `ios_smoke.py`.
- **Exhaustive iOS action matrix sweep:** Audited all 10 iOS apps (`102` declared actions: `94` `@action` methods and `8` undecorated `public_method` entries) in [`docs/bridge/IOS_ACTION_MATRIX.csv`](bridge/IOS_ACTION_MATRIX.csv), remediating 17 contract, validation, coercion, and presentation defect groups (`rows_with_defects`: `88` down to `6` upstream `ios_messages` `TODO` caveats).
- **Platform-aware UI and single Mac launcher:** Added `host_platform` and `/api/discovery-status`, refreshed Device Manager and run eligibility in place, updated macOS Quick Run and Device Manager copy, and added `Start-Canvas-Mac.command` / `scripts/mac_launch_rc3.sh` with an isolated `../canvas-rc3-data` profile, safe RC2 copy, and rollback.

## Prior release candidate: `0.9.0-rc.2` (`preliminary_v1_candidate`)

- **Hardened transport, leases, and endpoint policy:** Per-connection bounded TLS handshakes (`_BoundedTLSThreadingHTTPServer`), persisted cross-restart exclusive device leases with `reconciliation_required` recovery (including `DELETE /v1/leases/<id>` refusal until explicit reconciliation), PID-checked exchange locks, unified `validate_remote_endpoint_url()` rejecting non-loopback plaintext HTTP and unsafe redirects, and HTTP `400` migration guidance.
- **Doctor auth, scoped approvals, and platform scoping:** `X-PUMA-Token` enforcement on `GET /api/doctor/full` and `GET /api/runtime/status`, Demo-mode guard and HMAC `approval_token` verification on `POST /api/doctor/remediate`, side-effect-free `dry_run=True`, `not_applicable` scoping for Darwin-only iOS checks on non-Darwin Android runs, and strengthened diagnostics bundle redaction.
- **Installer hardening, Darwin ARM64 lockfile, and macOS acceptance kit:** LF line-ending rules in `.gitattributes`, private `mktemp -d` staging with target validation and `>=3.12,<3.13` Python pinning, a 31-package hashed `darwin-arm64` Python `3.12` lockfile, and the five-stage `PUMA-Canvas-Mac-Acceptance-0.9.0-rc.2.zip` kit with `Start.command`. See [macOS acceptance kit](macos-acceptance-kit.md).
- **macOS diagnostics, reachable test page, and export parity:** Read-only `puma_canvas/macos_diag.py` probe for macOS Python metadata and `ensurepip` issues, `puma_canvas/local_test_page.py`, `canvas.ios-smoke/2` with `raw/` versus `shareable/` separation, and partial/cancelled export parity across CSV, XLSX, JSON-LD, and HTML.

## Prior release candidate: `0.9.0-rc.1` (`preliminary_v1_candidate`)

- **Managed runtime and offline packaging (`canvas.runtime/1`):** Pure standard-library platform/ensurepip/`packaging`/`truststore` probes without OS version spoofing or weakened TLS, CycloneDX 1.5 SBOM, hash-verified offline bundles, staged atomic install/upgrade/repair/rollback, and macOS node installer/uninstaller scripts.
- **Standalone PUMA Doctor (`canvas.doctor/2`):** Backward-compatible `diagnose()` plus 43-check diagnostics across five domains, five separate readiness pillars, safe authorised remediation with JSONL logs, and sanitised diagnostic exports.
- **Execution nodes (`canvas.remote-node/2`):** Optional TLS 1.2+ with SHA-256 certificate pinning, Bearer auth on sensitive endpoints, nine-state qualification lifecycle, exclusive device leases, `mission_sha256` validation, redacted `/v1/events`, and backward compatibility for `/1`.
- **iOS readiness and ground truth:** `action_runner.py` popup quarantine and platform propagation fixes, `Safari` smoke harness (`ios_smoke.py`), three-layer capability preflight (`capability_model.py`), five-level epistemic separation, platform-aware OS formatting, and CSV/XLSX/JSON-LD export parity.

## Prior release candidate: `0.8.0-rc.1` (`preliminary_v1_candidate`)

### Highlights

- **Sanzo Wada No. 179 design system:** Consistent colour tokens, typography, and shell navigation across **Home**, **Library**, **Build**, **Journal**, and **Device Manager**.
- **Reliability and concurrency hardening:** Enforced one active lease per device (`idx_farm_leases_one_active`), reclaimed idle `external` Appium ports (`4725–4799`), prevented stale `reconnect_device` overwrites, kept releasing peer leases after an error, cancelled unstarted peer nodes on first scheduler failure, handled permission-denied errors in `process_exists()`, added `SIGTERM`/`SIGBREAK` bounded shutdown with passive WAL checkpointing, and closed CLI smoke subprocesses cleanly after timeout.
- **Blueprint and packaging integrity:** Guarded `maps-calculated-route.yaml` behind `search_place` and `calculate_route` (removing the `bp-builtin-maps-route` collision on NFI PUMA `7.1.0`), fixed `compute_content_hash()` edge sorting and numeric `0` defaults, ignored whitespace-only `new_book_name`, added `puma_canvas.ecosystem` and `puma_canvas.interop` to `pyproject.toml`, and synchronised all 10 live `puma_canvas/` modules across `Install-PUMA-Canvas-Native.ps1` and `Review-PUMA-Canvas-Install.ps1`.
- **UX, theme, and accessibility fixes:** Synced the **Journal** `Ctrl+K` Command Palette and overlays to root `data-theme`, grouped `ACTIONS` under one header, added explicit dark-theme rules for the Blueprint board skin, aligned **Settings** (`0.8.0-rc.1`, `· RC`, five-workspace copy) and **Help** (`Settings > Audio & Sound`), fixed the blueprint import placeholder (`"format": "puma-blueprint-v1"`), cleared stale `#imp-bp-warn` banners on retry, and added `for=` labels to blueprint modal controls.
- **Practitioner UX polish (499/499 tests):** Updated **Journal** status pills from **Ran · awaiting review** to **Ran · confirmed** (or the matching verdict) after review; calmed fully reviewed failures to an outlined **failed · reviewed** filter pill; fixed the **Inspector** toggle (toolbar sync, Export Hub close, and auto-focus on first entry); linked **Build** swimlane phone headers directly to **Device Manager**; and added **Rename scenario…** in **Library** with a restart-Canvas warning when that scenario is open in **Build**.
- **Readiness status:** Ready for authorised physical handset acceptance (deferred under the Christmas handset freeze) before tagging `0.8.0` and moving to maintenance mode. See [Release-readiness report](RELEASE_READINESS_REPORT_0.8.0_RC1.md).

## Prior milestone: `0.8.0-beta.7` (`public_beta`)

### Highlights

- **Library and Datasets & Packs:** Added the unified shelf workspace (`puma_canvas/library_service.py`, `ui/modules/library-workspace.js`) with geometric capsule artwork, smart and custom collections, Grid/Compact/List layouts, persistent notes and tags (with instant local-cache hydration), device compatibility matrix, guided **Launch scenario** modal, and preset-first **Datasets & Packs** generation (`Two-person chat`, `Web & media pack`, `Quick smoke pack`) plus **User-supplied** uploads.
- **Device Manager and Home launchpad:** Completed the transition from Farm to **Device Manager** with persistent `available`, `quarantined`, and `maintenance` operational states, field-level audit diffs, guided **Reset Readiness**, the four-card **Home** launchpad, and the five-workspace bottom switcher (`Home`, `Library`, `Build`, `Journal`, `Device Manager`).
- **Inline GTL logs and failure-to-Journal navigation:** Added `/api/journal/capture-snippet` so non-empty `.gtl` logs render inline in both the **Inspector** and **Lightbox** (with **Wrap** and **Copy**), added plain-English 0-byte fallback diagnostics sourced from `results.json`, displayed **Stopped · review required** on halted runs, and fixed right-click routing onto `#exec-step-ctx-menu` with direct **View failure & logs** jumps.
- **Security and packaging:** Applied Cycle 7 Phase 1 hardening fixes and updated `VERSION` (`0.8.0-beta.7`), `pyproject.toml` (`0.8.0b7`), and runtime allowlists in `Install-PUMA-Canvas-Native.ps1` and `Review-PUMA-Canvas-Install.ps1`.

## Tagged release history

| Tag / version | Date | Summary |
| --- | --- | --- |
| `0.8.0-rc.1` (RC branch) | 26 December 2026 | Final maturation RC: Wada 179 UI, reliability/shutdown hardening, blueprint and allowlist fixes, Journal/Build/Library UX polish (`499/499` tests) |
| `v0.8.0-beta.7` | 21 December 2026 | Library, Datasets & Packs, Device Manager states & Reset Readiness, inline GTL viewer, halted-run failure jumps, Cycle 7 hardening |
| `0.8.0-beta.6` (branch) | 21 December 2026 | ADB refresh coalescing, Journal verdict/inspector/peek/`WHERE` fixes, context-menu clamping, Windows RAM headroom checks |
| `0.8.0-beta.5` (branch) | 21 December 2026 | Unified design tokens, Home launchpad, Farm profile/audit/live-ops rework, Journal polish |
| `0.8.0-beta.4` (branch) | 20 December 2026 | Provenance dimensions, epochs, `synthetic_core`, disposable provisioning, persistent Appium, controlled browser harness, isolated live-lab runner |
| `0.8.0-beta.3` (branch) | 20 December 2026 | Merged `0.7.0-beta.4` Journal scale with compatibility adapters, diagnostics, Farm routes, and Synthetic Studio |
| `0.7.0-beta.4` (branch) | 20 December 2026 | Server-side Journal search/pagination (past 500-row ceiling), SQL planner fixes, bounded TZ cache, streaming XLSX/ZIP |
| `0.7.0-beta.3` (branch) | 20 December 2026 | Runtime `DeviceProvider` integration, dynamic file-chain wiring, checkpoint resume token verification, synthetic provenance import |
| `0.7.0-beta.2` (branch) | 20 December 2026 | Standalone capability register, `operation_wear_native.yaml`, 100k-row Journal indexes, Quick Record polish, unified appearance |
| `0.7.0-beta.1` (branch) | 20 December 2026 | Immutable device snapshots, Quick Record (`Shift`+`M`), transparent `"filtered"` export scope, copy/paste, draft autosave |
| `v0.6.0-beta.2` | 20 December 2026 | Clean Sheet Journal default, dual clocks, Hover Peek, Lightbox, 18-stage blueprint expansion, multi-phone Export Hub |
| `v0.5.0-beta.1` | 19 December 2026 | First functional Windows x64 + Android beta: Quick Run, Phone Lanes, 31 ES modules, 23 SVGs, 24 CC0 cues, 419 IANA zones |
| `v0.1.0-alpha.1` | 14 December 2026 | Prevented silent parameter loss on Apply; added Intended activity summaries |
| `v0.1.0-alpha.0` | 14 December 2026 | Initial experimental alpha under `EUPL-1.2` with Normal and Demo launchers |

## Release-stage rules

| `VERSION` format | Stage | Normal mode | Demo mode |
| --- | --- | --- | --- |
| `X.Y.Z-beta.N` | `public_beta` | Enabled | Enabled |
| `X.Y.Z-rc.N` | `preliminary_v1_candidate` | Enabled | Enabled |
| `X.Y.Z` | `offline_v1` | Blocked | Enabled |

## Schema and upgrade notes

- SQLite `workbench.sqlite3` migrates additively from `v1` through `v13` with automatic pre-migration backup (`migrations.py`).
- Install each release into a new empty directory rather than overwriting an earlier install. Use **Export plan** > **Portable plan (.json)** to carry reusable scenarios across versions.
