# Feature reference

This document provides the complete technical inventory of PUMA Canvas `0.9.0-rc.5` features, status classifications, command-line subcommands, keyboard shortcuts, theme support, audio cues, and Settings panels.

## Status definitions

| Status | Meaning |
| --- | --- |
| **Operational** | Implemented and active in standard workflows |
| **Experimental** | Implemented and runnable, outside standard release defaults or isolated as a research prototype |
| **Partial / gated** | Implemented with explicit scope limits, feature gates, or host-specific restrictions |
| **Not implemented** | Absent, disabled, or unsupported on Windows x64 |

## Capability matrix

| Area | Capability | Status | Authoritative guide |
| --- | --- | --- | --- |
| Navigation | Home launchpad, five-workspace switcher (`Home`, `Library`, `Build`, `Journal`, `Device Manager`), suite menu, and `Ctrl`+`K` Quick Jump | Operational | [User guide](../USER_GUIDE.md) |
| Authoring | Infinite **Canvas**, **Step stack**, and **Phone lanes** (`Phone × Stage` timeline, lock/mute, ripple delete, 18-stage blueprint expansion) | Operational | [Scenario authoring](scenario-authoring.md) |
| Authoring | Drag-and-drop actions and blueprints, Smart snap, marquee select, selection groups, **Arrange**, copy/paste, duplicate, undo/redo, crash-safe draft autosave | Operational | [Scenario authoring](scenario-authoring.md) |
| Authoring | Abstract phone roles, deterministic role colours, **Auto-assign connected phones**, **Swap phones**, portable plans (`.json`) | Operational | [Scenario authoring](scenario-authoring.md) |
| Authoring | Magic Variables (`{{node.*}}`, `{{peer.*}}`), generator tokens (`{{seed}}`, `{{seq}}`, `{{rand_int}}`, `{{rand_text}}`), type checking | Operational | [Scenario authoring](scenario-authoring.md) |
| Authoring | Edge conditions (`always`, `on_success`, `on_failure`) and cycle blocking | Operational | [Scenario authoring](scenario-authoring.md) |
| Authoring | `location` contextual picker (Leaflet `1.9.4` + offline canvas grid fallback), collapsible **More options** drawer, contextual **Next steps** follow-on chips (`20` curated mappings), `OpenCamera` `0.0–1.0` control-bar zoom slider, tri-state `GoogleCamera` `front_camera`, and `.gpx` filename browsing hints | Operational | [Scenario authoring](scenario-authoring.md) |
| Authoring | Five built-in inspectable visible-step workflow presets (`puma_canvas/parity/presets.py`, Android and iOS route/location flows with explicit cleanup edges and simulated-location labels) | Operational | [Practitioner parity summary](parity/PRACTITIONER_PARITY_SUMMARY.md) |
| Authoring | Other contextual pickers (`contact`, `media`, `file`, `date`, `duration`) | Not implemented | [Known limitations](../KNOWN_LIMITATIONS.md) |
| Authoring | Standalone `Loop`, `Condition`, and `Parallel` palette blocks | Not implemented | [Known limitations](../KNOWN_LIMITATIONS.md) |
| Authoring | `if_contains:` edge condition in click-to-cycle UI | Not implemented | [Known limitations](../KNOWN_LIMITATIONS.md) |
| Authoring | Workstation-local **Prepare a test image** (`prepared_file_chain.py`, 48×48 PNG + scoped receipt) | Partial / gated | [Scenario authoring](scenario-authoring.md) |
| Authoring | On-device file chain (`device_file_chain.py`, live ADB size/SHA-256 receipts) | Partial / gated | [Scenario authoring](scenario-authoring.md) |
| Authoring | Exported Python source (`.py`) execution inside Canvas | Not implemented | [Known limitations](../KNOWN_LIMITATIONS.md) |
| Authoring | Seeded evolutionary plan generation and mutation (`evolution.py`) | Experimental | [Scenario authoring](scenario-authoring.md) |
| Authoring | Constrained pairwise covering-array generator (`research_prototypes/pairwise_coverage/`) | Experimental | [Technical architecture](technical-architecture.md) |
| Blueprints | Versioned blueprint books, extract from scenario, version diffs, `PUMABP1:` sharing, campaign contracts, glyph PNG import | Operational | [Blueprint development](blueprint-development.md) |
| Blueprints | 12 bundled JSON-subset YAML blueprints (six active on pinned NFI PUMA `7.1.0`) | Operational | [Blueprint development](blueprint-development.md) |
| Library | Shelves, smart and custom collections, Grid/Compact/List views, search, notes, tags, favourites, guided launch modal | Operational | [Library and Datasets & Packs](library.md) |
| Ground truth data | **Datasets & Packs** (Synthetic Studio presets, seeds, pure-stdlib PNG/BMP/AVI/WAV/SVG/TXT/CSV/JSONL, inline previews, `.zip` download, `synthetic_core` CLI) | Operational | [Library and Datasets & Packs](library.md) |
| Ground truth data | User-supplied dataset upload and local folder import with provenance attribution | Operational | [Library and Datasets & Packs](library.md) |
| Devices | **Device Manager** persistent biographies, operational states (`available`, `quarantined`, `maintenance`), **Reset Readiness**, epochs, audit diffs, identity reconciliation | Operational | [Device management](device-management.md) |
| Devices | Appium start/stop, lease management, host node records, saved and live screenshots | Operational | [Device management](device-management.md) |
| Devices | Virtual phones (AVD discovery, create, start, stop, checkpoints, `Medium_Phone_API_35` protection, Windows RAM check) | Operational | [Device management](device-management.md) |
| Devices | Controlled disposable-emulator synthetic provisioning (`preview`, `provision`, `verify`, `remove`) | Partial / gated | [Device management](device-management.md) |
| Compatibility | 23-app / 252-action register (`docs/puma_app_capabilities.json`), `207/207` eligible `pumapy==7.1.0` parity coverage (`578` raw operations; zero unresolved eligible gaps), seven-state honesty matrix, nine diagnostic categories, non-invasive runtime adapters | Operational | [Application compatibility](application-compatibility.md) |
| Compatibility | Shared `PumaDriver` location/route APIs (`device_location` / `ios_device_location`, nine methods) and eight undecorated iOS public methods | Partial / gated (double-verified; physical Gate J pending) | [Practitioner parity summary](parity/PRACTITIONER_PARITY_SUMMARY.md) |
| Compatibility | Integration Hub custom bundle registry and onboarding kit scaffolding | Partial / gated | [Application compatibility](application-compatibility.md) |
| Compatibility | Read-only upstream NFI PUMA update checker (offline-aware; no activation API) | Partial / gated | [Application compatibility](application-compatibility.md) |
| Execution | Quick Run direct Android execution (saved plan, pledge, cooperative OS lock, sealed dispatch, non-blocking teardown warnings) | Partial / gated | [Execution and recovery](execution-and-recovery.md) |
| Execution | Strict reviewed Windows bench profiles (`-ReviewedBenchProfileSha256`, hard quarantine) | Partial / gated | [Strict bench Windows eligibility](WINDOWS-NORMAL-ELIGIBILITY.md) |
| Execution | Unscoped physical transport (`require_qualified_physical_transport()`) | Not implemented | [Execution and recovery](execution-and-recovery.md) |
| Execution | Physical Android `whatsapp_business` (`33` legacy methods deprecated since PUMA `3.0.0`) | Not implemented (`inventory_only`) | [Application compatibility](application-compatibility.md) |
| Execution | Physical iOS execution (`10` apps, `102` declared actions plus `9` `ios_device_location` driver methods; macOS, Xcode, and WebDriverAgent required) | Partial / gated (`111/111` `ok_inert_double`; `physically_observed: false` pending Gate J) | [Physical acceptance card](parity/PHYSICAL_ACCEPTANCE_CARD.md) |
| Execution | Demo rehearsal (`rehearsal.py`, two actions on `https://example.test/...`) and Trial Queue (synthetic scheduler) | Partial / gated | [Execution and recovery](execution-and-recovery.md) |
| Execution | Plain `X.Y.Z` (`offline_v1`) Normal mode execution | Not implemented | [Installation and configuration](installation-and-configuration.md) |
| Execution | Concurrent multi-phone orchestration via topological wave scheduler (not formally qualified across handsets) | Partial / gated | [Known limitations](../KNOWN_LIMITATIONS.md) |
| Execution | Persistent Appium session manager (`persistent_appium.py`), scoped persistent per-device route/location worker (`persistent_session_worker.py` with `location_cleanup.json` and `residual_location_state_possible` tracking), and controlled browser witness harness | Partial / gated (double-verified; physical Gate J pending) | [Execution and recovery](execution-and-recovery.md) |
| Execution | Virtual regression lab harness (`virtual_regression_lab.py`) | Experimental | [Technical architecture](technical-architecture.md) |
| Execution | Portable remote execution node (`remote_node.py`, `remote_client.py`, `canvas.remote-node/2` with backward compatibility for `/1`, optional TLS 1.2+ and SHA-256 certificate pinning, persisted device leases, `/qualify`, and `/v1/events`; loopback-verified, macOS and iOS physical execution unverified) | Experimental | [Distributed execution ADR](DISTRIBUTED_EXECUTION_ADR.md) |
| Runtime and diagnostics | Managed runtime probe, staged install and rollback, offline bundle verification, CycloneDX 1.5 SBOM (`runtime_manager.py`, `canvas.runtime/1`), and standalone PUMA Doctor (`doctor.py`, `doctor_remediation.py`, `canvas.doctor/2`, 43 checks, scoped approval tokens, and sanitised diagnostic export) | Partial / gated | [Technical architecture](technical-architecture.md) |
| Cross-platform readiness | Three-layer capability model (`capability_model.py`), Safari iOS smoke harness (`ios_smoke.py`), read-only macOS diagnostic probe (`macos_diag.py`), and five-stage macOS acceptance kit (physical macOS and iPhone verification pending) | Partial / gated | [macOS acceptance kit](macos-acceptance-kit.md) |
| Monitoring and recovery | Live overlay, elapsed timers, always-visible **Stop**, 60 s / 120 s long-running prompts, **Stopped · review required**, **View failure & logs** jump | Operational | [Execution and recovery](execution-and-recovery.md) |
| Monitoring and recovery | Nine-rule interruption registry with forbidden-grant guard, Phase-1 app restart (Quick Run), manual checkpoints, untouched-work recovery drafts | Operational | [Execution and recovery](execution-and-recovery.md) |
| Monitoring and recovery | Optional AI interruption classifier (`ollama` / `openai_compatible`, off by default, human-gated) | Experimental | [Execution and recovery](execution-and-recovery.md) |
| Monitoring and recovery | Automatic post-activity retries and auto-resuming lost workers | Not implemented | [Execution and recovery](execution-and-recovery.md) |
| Journal | Append-only SQLite `v13` record, **Clean** / **Detailed** / **Technical**, **Ledger** / **Run-Step** / **App-Grouped**, **Time** / **Linked** order, 100k+ server paging | Operational | [PUMA Journal](journal.md) |
| Journal | `WHERE` DSL (22 fields, eight presets, saved/recent filters), execution vs verdict separation, amendments/retractions, immutable device snapshots | Operational | [PUMA Journal](journal.md) |
| Journal | Hover Peek, four-tab Forensic Inspector, Lightbox/Split viewer, inline `.gtl` logs with 0-byte `results.json` fallback, SHA-256 verify | Operational | [PUMA Journal](journal.md) |
| Recording | **Quick Record** (`Shift`+`M`) with live ADB screenshot capture, **Duplicate previous**, retrospective timestamps, and **Session Recorder** | Operational | [PUMA Journal](journal.md) |
| Environmental observation | Manual external observation recording (`observer_store.py`, append-only tables and `DATA/observer/ledger.jsonl`, Device Manager, run overlay, stepper, and Journal > **Environment**; offline-verified, physical Case 12 pending hardware) | Partial / gated | [Operation OBSERVER architecture and review](observer/OBSERVER_ARCHITECTURE_AND_REVIEW.md) |
| Environmental observation | Opt-in targeted version checkpoint collection (`observer_collector.py`, **Settings** > **General** > **Observer checkpoint collection**, off by default, six-status taxonomy, six-tuple comparator, practitioner reviews, and companion `.zip` export; offline-verified on controlled doubles, physical Case 12 pending hardware) | Partial / gated | [Operation OBSERVER architecture and review](observer/OBSERVER_ARCHITECTURE_AND_REVIEW.md) |
| Exports and verification | 7-format Journal Export Hub (`.xlsx` with `xlsxwriter` fallback when `openpyxl` is absent, `.csv`, `.jsonl`, `.json`, HTML dossier, CASE/UCO JSON-LD, `.zip`), simulated-location provenance columns and warnings, 5-format Run History exports, `check_package.py` | Operational | [PUMA Journal](journal.md) |
| Exports and verification | `.pumax/1` single and multi-stream packages, CSV/TSV/JSON typed verification reports, version regression diff | Operational | [PUMA Journal](journal.md) |
| Exports and verification | Hash-chained `AppendOnlyLedger` (local only; no off-host signing/anchoring) | Operational | [Technical architecture](technical-architecture.md) |
| Exports and verification | KDL `v0.6` bridge (`kdl_bridge.py`, text hash-chain check only; `media_verification: "not_performed"`) | Partial / gated | [Technical architecture](technical-architecture.md) |
| Timezones and audio | 419 offline IANA timezones (`Europe/London` default) and 24 `CC0-1.0` Soft UI audio cues | Operational | This document |

## Command-line reference

### `puma-canvas` CLI (`python -m puma_canvas.cli`, 20 subcommands)

| Subcommand | Purpose | Key flags |
| --- | --- | --- |
| `start` | Start Normal mode HTTP server | `--research-root`, `--data-dir`, `--port`, `--no-browser` |
| `demo` | Start isolated Demo mode HTTP server | `--research-root`, `--data-dir`, `--port`, `--no-browser`, `--smoke-check` |
| `doctor` | Read-only workstation readiness diagnostics (`canvas.doctor/2` with `--full`), safe authorised remediation, and sanitised export | `--research-root`, `--recorded-locale`, `--full`, `--json`, `--data-dir`, `--platform`, `--export`, `--remediate`, `--authorize`, `--dry-run` |
| `runtime` | Inspect managed runtime identity, verify hash-locked offline bundles, or generate CycloneDX 1.5 SBOM | `status`, `probe`, `verify-bundle`, `sbom`, `--bundle`, `--lock-file`, `--output` |
| `ios-smoke` | Run the native NFI PUMA Safari smoke harness on qualified macOS hardware or emit an honest pending packet | `--udid`, `--url`, `--output`, `--appium-url`, `--xcode-org-id`, `--xcode-signing-id`, `--updated-wda-bundle-id`, `--simulator`, `--compare-canvas`, `--dry-run` |
| `observe-normal-phone` | Capture scoped one-phone readback metadata JSON | `--data-dir`, `--device-id`, `--endpoint`, `--hardware`, `--adb`, `--adb-sha256`, `--runtime-pins`, `--expect-runtime-pins-sha256`, `--output`, `--confirm-dedicated-test-phone` |
| `review-normal-cleanup` | Interactive TTY-gated cleanup review for strict bench markers | `--data-dir`, `--device-id`, `--endpoint`, `--hardware`, `--confirm` |
| `compose-normal-observation` | Combine readback, operator observation, and Appium/Node pins | `--machine`, `--expect-machine-sha256`, `--hardware`, `--visual-observation-reference`, `--observed-clean-signed-out-offline-no-prompts`, `--listener-pid`, `--listener-port`, `--appium-cli-sha256`, `--driver-port`, `--output-folder` |
| `compare-normal-readbacks` | Compare before/after readback JSON digests and metadata | `--before`, `--after`, `--expect-before-sha256`, `--expect-after-sha256` |
| `inspect-cleanup-trust` | Validate `canvas.local-cleanup-trust/1` config and SHA-256 | `--config`, `--expect-sha256` |
| `inspect-normal-runtime` | Record exact ADB, Node, Appium, and UiAutomator2 pin inventory | `--adb`, `--node`, `--appium-manifest`, `--driver-manifest`, `--output`, `--confirm-reviewed-installation` |
| `stage-normal-launch-inputs` | Stage an immutable reviewed launch input ZIP (max 200,000 B) | `--data-dir`, `--archive`, `--expect-archive-sha256` |
| `verify-chain` | Verify a run directory ledger chain or `.pumax` package | `run_dir`, `--expect-hash`, `--expect-manifest` |
| `package-ledger` | Build an inert `.pumax/1` package from ledger sources | `--source`, `--metadata`, `--workflow`, `--expect-hash`, `--output`, `--screenshot`, `--view-tree`, `--confirm-media-reviewed` |
| `package-run-attempt` | Derive a single-attempt `.pumax` package from a run ZIP | `--source`, `--expect-archive-hash`, `--execution`, `--revision`, `--node`, `--native-attempt`, `--output`, `--confirm-media-reviewed` |
| `package-run-streams` | Derive a multi-stream `.pumax` collection from a run ZIP | `--source`, `--output`, `--expect-archive-hash`, `--execution`, `--revision`, `--attempt NODE ATTEMPT` |
| `compare-typed` | Compare expected versus decoded typed verification records | `--expected`, `--decoded`, `--scope`, `--output` |
| `map-report` | Map a CSV, TSV, or JSON report into typed verification records | `--source`, `--mapping`, `--output` |
| `compare-versions` | Produce a `canvas.verification.version-delta/1` regression diff | `--expected`, `--previous`, `--current`, `--scope`, `--output`, `--previous-label`, `--current-label` |
| `check-kdl-text` | Read-only KDL `v0.6` text hash-chain check | `--manifest`, `--actions`, `--expect-head` |

### `synthetic_core` CLI (`python -m puma_canvas.synthetic_core`, three subcommands)

- `generate` (`--seed`, `--out`, `--personas`, `--messages`, `--media`, `--audio`, `--svg`, `--documents`, `--calendar-events`, `--notes`, `--spec`, `--reference-time`, `--theme`, `--watermark`)
- `import` (`--input`, `--out`, `--kind`, `--copy-files`, `--allowed-root`)
- `inspect` (`target`, `--verify-hashes`)

### `profile_preservation.py` CLI (six subcommands)

`inspect`, `archive`, `verify`, `delete-disposable`, `prepare-preview`, and `mark-synthetic`.

### Standalone script CLIs

- `check_package.py <archive.zip>`: Stdlib-only offline export ZIP integrity checker.
- `native_catalogue.py <install-root>`: Generates `docs/puma_app_capabilities.json` from pinned NFI PUMA `7.1.0` Git objects via AST inspection.

## Keyboard shortcuts

### Global and Build

| Shortcut | Action |
| --- | --- |
| **Ctrl**+**K** / **Cmd**+**K** | Open global Quick Jump palette (outside Journal) |
| **Ctrl**+**Enter** / **Cmd**+**Enter** | Submit open step inspector form, otherwise start **Run** |
| **/** | Focus inventory search (opens sidebar if hidden) |
| **Ctrl**+**S** / **Cmd**+**S** | Save scenario or active device-profile modal |
| **Escape** | Close top-most palette, popover, inspector, or recorder panel |
| **Ctrl**+**C** / **Ctrl**+**V** | Copy / paste selected Canvas nodes |
| **Ctrl**+**Z** / **Ctrl**+**Shift**+**Z** / **Ctrl**+**Y** | Undo / redo |
| **Ctrl**+**D** | Duplicate selected nodes |
| **Ctrl**+**G** | Group selected nodes (two or more) or enter Select Group mode |
| **Ctrl**+**A** | Select all nodes |
| **Delete** / **Backspace** | Delete selected nodes (**Shift**+**Delete** for ripple delete in **Phone lanes**) |

### PUMA Journal

| Shortcut | Action |
| --- | --- |
| **Ctrl**+**K** / **Cmd**+**K** | Open Journal command palette |
| **Ctrl**+**L** / **Cmd**+**L** | Toggle `WHERE` query bar |
| **Ctrl**+**C** / **Cmd**+**C** | Copy selected or focused rows as TSV |
| **Shift**+**M** | Toggle **Quick Record** bar |
| **\\** | Toggle **Forensic Inspector** |
| **j** / **ArrowDown**, **k** / **ArrowUp** | Move focus between rows |
| **Space** | Select or clear focused row |
| **Enter** | Inspect focused row |
| **c**, **p**, **f**, **u** | Set verdict to **Confirmed**, **Partial**, **Failed**, or **Unable** |
| **Alt**+**ArrowLeft** / **Alt**+**ArrowRight** | Reorder focused column header |
| **Escape** | Close top-most popover, Hover Peek, Lightbox, palette, modal, or Inspector |

### Settings modal

**ArrowLeft**, **ArrowRight**, **Home**, and **End** navigate between the three Settings tabs.

## Theme support matrix

Shared appearance preference (`localStorage["puma.appearance.v1"]`) synchronises with `localStorage["puma.journal.workspace.prefs.v1"]` and `POST /api/journal/workspace`.

| Surface | Modes supported | Live-sync notes |
| --- | --- | --- |
| **Home** | Auto, Light, Dark | Updates immediately via `puma:appearance-changed` |
| **Library** | Auto, Light, Dark | Updates immediately via `libraryWorkspace.syncTheme()` |
| **Build** | Auto, Light, Dark | Updates immediately; adds board skins (**Standard**, **Blueprint blue**) |
| **Journal** (incl. Hover Peek and Lightbox) | Auto, Light, Dark | Updates immediately via `syncJournalThemeAttributes()` |
| **Device Manager** | Auto, Light, Dark | Known gap: does not subscribe to `puma:appearance-changed`; updates on re-render |
| **Location picker** | OS preference only | Offline grid tiles read `prefers-color-scheme: dark` directly |
| **Help guide (`/help.html`)** | Independent Light, Dark, OS | Uses its own `Dark theme` button and `puma_canvas_help_theme` key |

## Audio cues

`ui/uisfx-soft.js` bundles 24 unmodified `CC0-1.0` `.mp3` cues from `romainsimon/uisfx` (`ui/assets/sounds/soft/`): `blocked`, `cancel`, `check`, `checkpoint`, `close`, `complete`, `connect`, `delete`, `disconnect`, `drop`, `error`, `info`, `notification`, `open`, `progress-step`, `redo`, `select`, `snap`, `start`, `stop`, `success`, `uncheck`, `undo`, and `warning`. Preferences persist in `puma.canvas.sound.v2`.

## Settings modal tabs

1. **General & timezone:** Colour mode (**Auto**, **Light**, **Dark**), **Board colours**, **Smart snap on click**, and display/export timezone picker (419 offline IANA zones, default `Europe/London`).
2. **Audio & sound:** **Mute all sound**, master volume slider (default 50%), three presets (**Studio Soft**, **Runs & alerts**, **Mute all**), and four per-category toggles with volume and **Preview** (**Subtle UI clicks** 35%, **Flow & connections** 45%, **Phone events** 55%, **Runs & alerts** 60%).
3. **Runtime & about:** Mode, Canvas version, source commit, pinned NFI PUMA revision, platform summary, **Check installed versions**, **Check workstation setup**, **Open Phones & accounts**, **Installation notes**, optional **Strict bench setup review** and **Strict bench cleanup checks**, **Known limitations**, and **About Canvas & help**.
