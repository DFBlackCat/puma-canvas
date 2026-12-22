# Technical architecture

PUMA Canvas `0.8.0-beta.7` is a local-first, single-host Python and zero-build ES-module web application built on pinned NFI PUMA `7.1.0` (`pumapy==7.1.0`).

## System overview

```mermaid
flowchart TB
    Browser["Local browser UI<br/>(65 JS modules, 9 CSS files, zero build step)"]
    Server["Loopback HTTP server<br/>(server.py, 127.0.0.1, Host/Origin/X-PUMA-Token)"]
    Library["Library & Synthetic Studio<br/>(library_service.py, synthetic_studio.py, synthetic_core/)"]
    Engine["Scenario & Blueprint Engine<br/>(scenario_engine.py, blueprints.py, puma_canvas/engine/)"]
    Farm["Device Manager & Providers<br/>(farm_service.py, farm_routes.py, device_provider.py, avd_manager.py)"]
    Journal["Journal, Recorder & Exports<br/>(journal_store.py, journal_query.py, session_recorder.py, export.py)"]
    DB[("workbench.sqlite3<br/>WAL mode, schema v13")]
    Runner["Child runner & Runtime Adapters<br/>(action_runner.py, compatibility/adapters.py, interruption_registry.py)"]
    PUMA["Pinned NFI PUMA 7.1.0<br/>(pumapy, Appium 127.0.0.1:4723, ADB)"]
    Targets["Android handsets & disposable AVDs"]

    Browser -->|"HTTP + X-PUMA-Token"| Server
    Server --> Library
    Server --> Engine
    Server --> Farm
    Server --> Journal
    Library --> DB
    Engine --> DB
    Farm --> DB
    Journal --> DB
    Engine -->|"OS lock + sealed dispatch"| Runner
    Farm -->|"Leases + snapshots"| Engine
    Runner --> PUMA
    PUMA --> Targets
```

## Execution and dispatch flow

```mermaid
sequenceDiagram
    participant UI as Build UI
    participant Srv as server.py
    participant Eng as scenario_engine.py
    participant Prov as DeviceProvider / OS Lock
    participant Run as action_runner.py (child)
    participant Jnl as journal_store.py & Ledger

    UI->>Srv: POST /api/scenarios/execute (X-PUMA-Token)
    Srv->>Eng: Verify saved plan revision & phone scope
    Eng->>Prov: Acquire lease & cooperative file lock
    Eng->>Run: Spawn child with canvas.owned-dispatch/1 seal
    Run->>Run: Apply in-memory compatibility adapters
    Run->>Run: Execute PUMA action (no auto-retry after start)
    Run->>Jnl: Record results.json, .gtl, SHA-256 receipts & ledger link
    Run-->>Eng: Exit status & teardown check
    Eng->>Prov: Release lock/lease (finally)
    Jnl-->>UI: Live status, diagnostics & View failure & logs jump
```

## Backend module map (122 modules)

The backend consists of 34 root Python modules and 88 modules under `puma_canvas/` (with zero unreferenced non-`__init__` modules and zero `TODO`/`FIXME` placeholders).

### Root modules (34)

| Subsystem | Modules |
| --- | --- |
| HTTP server and core state | `server.py`, `workbench.py`, `migrations.py`, `preview_seed.py`, `profile_preservation.py` |
| Scenario, blueprint, and execution | `scenario_engine.py`, `blueprints.py`, `action_catalog.py`, `presentation_catalog.py`, `action_runner.py`, `device_ownership.py`, `compatibility_execution.py`, `rehearsal.py`, `trial_queue.py`, `portable_plan.py`, `native_catalogue.py` |
| Journal, recording, and evidence | `journal_store.py`, `journal_query.py`, `session_recorder.py`, `evidence.py`, `observations.py`, `execution_ledger.py`, `run_review.py` |
| Exports and verification | `export.py`, `check_package.py`, `pumax_selected.py` |
| Devices, maps, and integrations | `farm_domain.py`, `location_provider.py`, `integration_hub.py`, `interruption_registry.py`, `interruption_classifier.py`, `upstream_snapshot.py`, `upstream_comparison.py`, `upstream_updates.py` |

### `puma_canvas/` package (88 modules)

| Package | Count | Responsibilities |
| --- | ---: | --- |
| `puma_canvas/` (top level) | 33 | `cli.py` (18 subcommands), `doctor.py`, `app_artwork.py`, `device_provider.py`, `farm_provider.py`, `farm_service.py`, `farm_routes.py`, `library_service.py`, `avd_manager.py`, `persistent_appium.py`, `synthetic_studio.py`, `synthetic_provisioner.py`, `expected_outcomes.py`, `controlled_browser_harness.py`, `prepared_file_chain.py`, `pumax.py`, `pumax_run.py`, `test_device_registry.py`, `timezones.py` (+ `iana_tz_data.json`), `virtual_regression_lab.py`, and 12 `normal_*.py` strict-bench admission, observation, lifecycle, trust, and cleanup modules |
| `puma_canvas/engine/` | 30 | `models.py`, `validator.py`, `compiler.py`, `blueprint_compiler.py`, `blueprint_readiness.py`, `planning.py`, `scheduler.py`, `executor.py`, `step_execution.py`, `bindings.py`, `variable_context.py`, `variable_resolver.py`, `phone_roles.py`, `portable.py`, `provenance.py`, `diagnostics.py`, `device_file_chain.py`, `file_input_contract.py`, `manual_checkpoint.py`, `continuation.py`, `recovery.py`, `recovery_view.py`, `result_recording.py`, `review_projection.py`, `run_history.py`, `scenario_store.py`, `parallel_timing.py`, `test_markers.py`, `evolution.py`, `__init__.py` |
| `puma_canvas/synthetic_core/` | 7 | Pure-stdlib offline generator (`spec.py`, `generator.py`, `media.py`, `importers.py`, `cli.py`, `__main__.py`, `__init__.py`) with zero device/UI/server imports |
| `puma_canvas/verification/` | 7 | Typed comparison core (`core.py`, `models.py`, `report.py`) plus `csv_generic.py` and `json_generic.py` adapters |
| `puma_canvas/compatibility/` | 4 | In-memory `adapters.py`, 9-category `diagnostics.py`, 7-state `matrix.py`, `__init__.py` |
| `puma_canvas/catalog/` | 2 | AST-only method `introspector.py` |
| `puma_canvas/ledger/` | 2 | Read-only KDL `v0.6` text hash-chain checker (`kdl_bridge.py`; `media_verification: "not_performed"`) |
| `puma_canvas/regression/` | 2 | Version comparison diff engine (`diff.py`, `canvas.verification.version-delta/1`) |

### Isolated prototype (`research_prototypes/`)

`research_prototypes/pairwise_coverage/` contains an experimental pure-stdlib constrained pairwise (`t=2`) covering-array generator (`seeded-aetg-mrv`). It is excluded from installer and archive outputs by `Install-PUMA-Canvas-Native.ps1` and `New-PUMA-Canvas-NativeArchive.ps1` and has no runtime integration.

## Frontend architecture

- **Zero build step:** 65 JavaScript files under `ui/` (nine top-level, 43 in `ui/modules/`, 12 in `ui/journal/`, and vendored Leaflet `1.9.4` in `ui/vendor/leaflet/`).
- **Stylesheets:** Nine CSS files anchored by unified design tokens (`ui/design-tokens.css`, `ui/canvas.css`, `ui/concept-shell.css`, `ui/home/home.css`, `ui/library/library.css`, `ui/farm/farm.css`, `ui/journal/tokens.css`, `ui/puma-classic.css`, and Leaflet CSS).
- **HTML entry points:** `ui/canvas.html` (served at `/`) and `ui/help.html` (served at `/help` and `/help.html`). `ui/index.html` is an unserved legacy shell.
- **Static assets:** 23 original `EUPL-1.2` app-icon SVGs + `android_settings.png` (`ui/assets/app-icons/registry.json`), three device SVGs, five workspace brand marks (`home-mark.png`, `library-mark.png`, `canvas-mark.png`, `journal-mark.png`, `device-manager-mark.png`) plus `mascot.png`, and 24 `CC0-1.0` `.mp3` UI audio cues.
- **Legacy compatibility hooks:** Hidden `.ic-legacy-shell-hooks` DOM anchors remain bound in JS, and deprecated `ui/modules/synthetic-drawer.js` remains imported in `ui/canvas.js` even though generation moved to **Library** > **Datasets & Packs**.

## SQLite persistence (`v13`)

Primary database: `workbench.sqlite3` in WAL mode (`PRAGMA journal_mode = WAL`), upgraded additively from `user_version` `1` to `13` via `migrations.py` with automatic pre-migration backups.

- **Core tables in `migrations.py` (40):** Covers runs, templates, devices, epochs, aliases, discovery snapshots, accounts, contacts, personas, reconciliations, scenarios, blueprint books/revisions, pledges, Journal entries/time index/relationships/saved filters/query history/workspace state, and entity versions.
- **Module-managed tables:** Additional tables in `workbench.sqlite3` cover `environment_lifecycle_events` and `run_expected_outcomes` (`journal_store.py`), `scenario_run_operator_notes` (`server.py`), five `canvas_recording_*` tables (`session_recorder.py`), four `trial_*_v1` tables (`trial_queue.py`), 12 `farm_*` and `device_environment_transitions` tables (`farm_service.py`), four `library_*` tables (`library_service.py`), recovery tickets, file receipts, manual checkpoints, execution receipts, planned markers, owned dispatch seals, staged cleanup reviews, and prepared test images.
- **Secondary databases:** `upstream-check.sqlite3` (`upstream_state`) and `cleanup-audit.sqlite3` (`retired`).
- **Concurrency:** Uses `BEGIN IMMEDIATE` on critical writes, optimistic concurrency (`ConflictError` → `HTTP 409`), SQLite busy mapping (`HTTP 503`), and cross-process OS file locks (`device_ownership.py`).

## HTTP API surface

`server.py` serves 84 exact static routes (plus icon, device SVG, and sound prefixes) and dispatches API endpoints across `server.py`, `puma_canvas/farm_routes.py` (24 routes: 10 GET, 14 POST), and `puma_canvas/synthetic_studio.py` (13 routes: 5 GET, 6 POST, 2 DELETE):

- **System and preflight:** `/api/bootstrap`, `/api/overview`, `/api/runtime-preflight`, `/api/upstream-updates/*`, `/api/catalog/audit`, `/api/preflight/*`.
- **Devices and Farm:** `/api/discover`, `/api/devices/*`, `/api/accounts/*`, `/api/personas/*`, `/api/reconciliations/*`, `/api/farm/*` (profiles, operational states, reset readiness, Appium, leases, AVDs, hosts, compatibility, APK install, reconnect, provisioning, screenshots).
- **Scenarios and blueprints:** `/api/scenarios/*`, `/api/scenario-runs/*`, `/api/scenario-tests/*`, `/api/blueprints/*`, `/api/blueprint-books/*`, `/api/campaigns/*`, `/api/compatibility-runs/*`, `/api/trial-queues/*`.
- **Journal, recording, and exports:** `/api/journal/*`, `/api/recording-sessions/*`, `/api/export*`, `/api/packages/check`, `/api/pumax/*`, `/api/prepared-files/*`, `/api/verification/*`.
- **Library and Synthetic Studio:** `/api/library/*`, `/api/synthetic/*`, `/api/synthetic-studio/*`.
- **Integrations, interruptions, and pickers:** `/api/integrations/*`, `/api/interruptions/*`, `/api/pickers/location/*`.

Every `POST` and `DELETE` route validates `Host`, `Origin`, and constant-time `X-PUMA-Token`.

## Integrity, provenance, and security controls

- **Hash-chained ledger (`execution_ledger.py`):** Canonical JSON SHA-256 chain from `GENESIS_HASH` with optional `fsync`. Local filesystem access allows rewriting without an external anchor.
- **Provenance and exports (`export.py`, `puma_canvas/engine/provenance.py`):** Secret scrubbing, spreadsheet formula neutralisation (`=`, `+`, `-`, `@`, and full-width equivalents; `strings_to_formulas: False`), explicit synthetic attribution, and CASE/UCO `1.4.0` / PROV / DCAT JSON-LD export.
- **Transport and CSRF:** Loopback-only bind (`127.0.0.1`), `allow_reuse_address = os.name != "nt"` to prevent Windows port shadowing, strict CSP (`script-src 'self'`, `frame-ancestors 'none'`), body-size caps (24 MiB default, 140 MiB dataset upload), reparse-point chain guards, and parameterised SQL throughout.
