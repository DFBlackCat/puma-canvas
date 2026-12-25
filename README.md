<p align="center">
  <img src="ui/assets/home-mark.png" alt="PUMA Home mark" width="165" />
  &nbsp;&nbsp;
  <img src="ui/assets/library-mark.png" alt="PUMA Library mark" width="165" />
  &nbsp;&nbsp;
  <img src="ui/assets/canvas-mark.png" alt="PUMA Canvas mark" width="150" />
  &nbsp;&nbsp;
  <img src="ui/assets/journal-mark.png" alt="PUMA Journal mark" width="165" />
  &nbsp;&nbsp;
  <img src="ui/assets/device-manager-mark.png" alt="PUMA Device Manager mark" width="165" />
</p>

# PUMA Canvas `0.8.0-beta.7`

Local visual scenario workbench, device manager, synthetic dataset generator, and persistent activity journal for mobile ground-truth and training data generation on pinned Netherlands Forensic Institute [PUMA `7.1.0`](https://github.com/NetherlandsForensicInstitute/puma/tree/2692ddc896c624d12ea8f8c877948992375cb877) (`pumapy==7.1.0`).

![Version](https://img.shields.io/badge/version-0.8.0--beta.7-2563eb)
![Licence](https://img.shields.io/badge/licence-EUPL--1.2-0f766e)
![Platform](https://img.shields.io/badge/platform-Windows%20x64%20%7C%20Android-334155)
![Python](https://img.shields.io/badge/python-3.12-3776ab)
![NFI PUMA](https://img.shields.io/badge/NFI%20PUMA-7.1.0-7c3aed)

PUMA Canvas runs on loopback (`127.0.0.1`) with an offline-default architecture (`PUMA_MAP_OFFLINE=1`), an append-only SQLite `v13` backend, and a zero-build ES-module browser interface organised across five workspaces: **Home**, **Library**, **Build**, **Journal**, and **Device Manager**.

<p align="center">
  <img src="docs/media/08_home_launchpad_light.png" alt="PUMA Home launchpad displaying live counts for Device Manager, Library, Build, and Journal alongside an optional four-step setup strip" width="900" />
</p>

## Contents

- [Capabilities overview](#capabilities-overview)
- [Architecture](#architecture)
- [Platform support and status](#platform-support-and-status)
- [Quick start on Windows x64](#quick-start-on-windows-x64)
- [Configuration and CLI summary](#configuration-and-cli-summary)
- [Known limitations](#known-limitations)
- [Documentation index](#documentation-index)
- [Licence and attribution](#licence-and-attribution)

## Capabilities overview

### Visual scenario authoring and infinite Canvas

- **Three linked planning views:** Author one topological stage plan across **Canvas** (infinite pan-and-zoom node graph with marquee select, selection groups, **Arrange**, **Undo/Redo**, **Compact** / **Detailed** / **Technical** card density, and **Smart snap on click**), **Step stack** (vertical stage-grouped view with `After S# · Phone` links), and **Phone lanes** (`Phone × Stage` timeline with sticky stage ruler, SVG cross-track connectors, drag-to-retime, ripple delete, track **Lock** and **Mute**, `+ Next on [Phone]` chaining, scroll preservation, and 18-stage blueprint expansion).
- **Editing and draft protection:** Supports in-app **Ctrl**+**C** / **Ctrl**+**V** cloning (preserving internal edges), **Ctrl**+**D** duplication, crash-safe `localStorage` draft recovery (`puma_canvas_unsaved_draft_v1`), dirty indicators (`Save` dot and tab prefix), **Ctrl**+**S** interception, and Save / Discard / Cancel prompts.
- **Unrecognised-parameter preservation:** Retains unknown action, session, blueprint, and nested step parameters inside **Unavailable parameters** with original JSON types and confirmation-gated removal.
- **Edge conditions:** Cycle-checked directional connectors support `always` (**Always**), `on_success` (**If returned**), and `on_failure` (**If failed**). Dedicated `Loop`, `Condition`, and `Parallel` palette blocks are not implemented; use per-action **Repeat**, scenario **Repeat ×N**, parallel **Phone lanes**, and directional edges.
- **Contextual pickers and file chains:** Includes a **location** picker powered by vendored Leaflet `1.9.4` with offline canvas grid fallback (other picker types are not implemented), optional workstation-local 48×48 reference PNG preparation (`prepared_file_chain.py`), and fail-closed on-device file-chain receipt verification (`device_file_chain.py`) where producers supply live ADB size and SHA-256 receipts.
- **Plan export and import:** Export **Canvas draft (`.json`)**, role-based authority-stripped **Portable plan (`.json`)**, or **Python source (`.py`)** for inspection (Canvas does not execute `.py` exports).

<p align="center">
  <img src="docs/media/01_canvas_authoring.png" alt="PUMA Canvas Build workspace showing a five-step multi-phone graph with updated application icons across nodes and sidebar" width="900" />
</p>

<p align="center">
  <img src="docs/media/02_phone_lanes_stages.png" alt="Phone Lanes multi-phone timeline in 0.8.0-beta.7 displaying concurrent stages, cross-track connectors, and updated application icons" width="900" />
</p>

<p align="center">
  <img src="docs/media/12_step_stack_view.png" alt="Step Stack view grouping concurrent multi-phone actions by execution stage with updated application icons" width="900" />
</p>

Detailed guide: [Scenario authoring](docs/scenario-authoring.md).

### Reusable blueprints, variables, and parameterisation

- **Versioned blueprints and books:** 12 bundled strict JSON-subset YAML blueprints in `blueprints/` (six active on pinned NFI PUMA `7.1.0`, including `operation_wear_native.yaml` and `two-phone-multi-app-workflow.yaml`). Extract scenarios to blueprints, manage revisions, diff versions, import PNG glyph artwork, and upgrade or unlink pinned blueprint copies.
- **Sharing and campaign contracts:** Export and import single blueprints as JSON or `PUMABP1:` text, bundle entire blueprint books, and validate/expand tabular parameter campaigns (`blueprint_campaign_contract()`, `expand_campaign_row()`).
- **Variables and parameterisation:** Insert `{{node.<id>.<output>}}` upstream outputs, `{{peer.<role>.<field>}}` cross-phone references, and generator tokens (`{{seed}}`, `{{seq}}`, `{{rand_int}}`, `{{rand_text}}`) with pre-run type checking and strict failure on unresolved bindings.

Detailed guide: [Blueprint development](docs/blueprint-development.md).

### Multi-device scenarios and physical or virtual device interaction

- **Abstract phone roles:** Define role names (such as `Phone A` and `Phone B`) independently of hardware serial numbers with consistent role colours across views, **Auto-assign connected phones**, one-click **Swap phones**, and dashed **Receiving** cards for target handsets.
- **Physical and virtual execution paths:** Unscoped default physical transport fails closed (`physical_transport_qualified: false`). Live Android execution runs through two gated paths: **Quick Run** (saved plan, confirmed `hardware_serial`, operator pledge, cooperative OS file lock, and sealed `canvas.owned-dispatch/1` envelope) or optional **strict reviewed Windows bench profiles** (`-ReviewedBenchProfileSha256`). Demo mode runs an isolated static rehearsal (`rehearsal.py`, two actions on `https://example.test/...`) and synthetic **Trial Queue**.
- **Provisioning and browser witness harness:** Supports controlled synthetic provisioning strictly onto explicitly disposable emulators (`synthetic_provisioner.py`, batch tar pushes, MediaStore scans, vCard contacts) and a loopback nonce witness HTTP server (`controlled_browser_harness.py`).

Detailed guides: [Scenario authoring](docs/scenario-authoring.md) and [Execution and recovery](docs/execution-and-recovery.md).

### Device management

- **Persistent device biographies:** **Device Manager** maintains hardware/OS profiles, installed app versions, accounts, contacts, personas, state snapshots, clock offsets, and field-level audit diffs across three surfaces: **Device prep & info**, **Live operations** (**Active devices & screen**, **Appium & connections**, **Hosts & nodes**), and **Virtual phones**.
- **Operational states and Reset Readiness:** Set devices to **Available**, **Quarantine**, or **Maintenance** with persisted reasons that propagate immediately to **Library** compatibility checks and disable held devices in the launch modal. **Start fresh generation…** runs live **Reset Readiness** checks blocking on active leases or running scenarios and flagging recorded accounts (Factory Reset Protection reminders) before advancing `device_epochs`.
- **Identity reconciliation and AVD management:** Prevents silent auto-merging of ambiguous endpoints (`device_reconciliations`), manages local Appium (`127.0.0.1:4723`) and execution leases, lists/creates/starts/stops/checkpoints Android Virtual Devices (`avd_manager.py`, protecting `Medium_Phone_API_35`), and checks Windows host RAM headroom before booting emulators.

<p align="center">
  <img src="docs/media/07_device_manager_light.png" alt="PUMA Device Manager profile drill-down displaying hardware metadata, OS and primary account details, operational state controls, and Reset Readiness" width="900" />
</p>

Detailed guide: [Device management](docs/device-management.md).

### Ground truth data generation and Library

- **Unified Library workspace:** Browse saved scenarios, reusable blueprints, and **Datasets & Packs** with geometric capsule artwork, smart collections (**Favourites**, **Recently Executed**, **Scenarios**, **Blueprints**, **Datasets & Packs**), custom manual collections, **Grid** / **Compact** / **List** layouts, search, **Ready only** toggle, persistent notes and tags (with instant local-cache hydration), and a guided **Launch scenario** modal (**Physical phone**, **Virtual phone**, or **Dry-run simulation**). Inspect live and completed runs in **Journal**.
- **Datasets & Packs (Synthetic Studio):** Generate reproducible offline bundles (`puma_canvas/synthetic_core/`, pure stdlib with zero device/UI imports) using **Two-person chat**, **Web & media pack**, or **Quick smoke pack** presets, Small/Medium/Large sizes, collapsed **Reproducibility & advanced** settings, inline previews (`preview.html`, `case_brief.html`), copyable `Seed #...` badges, `.zip` download, `synthetic_ground_truth_manifest.json`, and standalone `synthetic_core` CLI. Generates PNG, BMP, AVI, WAV, SVG, TXT, CSV, and JSONL using fictional UK/RFC 2606 identifiers (`07700 900xxx`, `.example`, `ZZ99`).
- **User-supplied dataset imports:** Upload files (caps: 20 MB text, 100 MB media; 140 MiB request limit) or import local folders (`csv`, `json`, `jsonl`, `ndjson`, `txt`, `md`, `log`, `tsv`, `xml`, images, audio, video, PDF), labelled **User-supplied** alongside **Generated** packs with explicit synthetic provenance tracking through runs, Journal, and exports.

<p align="center">
  <img src="docs/media/06_library_shelves_light.png" alt="PUMA Library workspace showing the new PUMA Library logo, smart collections, Datasets and Packs, Scenarios, and Blueprints shelves" width="900" />
</p>

<p align="center">
  <img src="docs/media/09_datasets_and_packs.png" alt="Generate test data modal inside Library Datasets and Packs displaying Two-person chat, Web and media pack, and Quick smoke pack presets" width="900" />
</p>

Detailed guide: [Library and Datasets & Packs](docs/library.md).

### Application compatibility

- **Machine-readable capability register:** Bundles [`docs/puma_app_capabilities.json`](docs/puma_app_capabilities.json) covering **23 applications and 252 declared actions** from pinned NFI PUMA `7.1.0`: **13 Android apps** (12 `state_graph` executable on host; `whatsapp_business` `legacy_appium` excluded) and **10 iOS apps** (non-executable on Windows x64; requires macOS, Xcode, and WebDriverAgent).
- **Honesty matrix and diagnostics:** Tracks seven compatibility states (`demonstrated_compatible`, `partially_compatible`, `known_incompatible`, `preparation_required`, `untested`, `version_difference`, `unavailable`) and classifies failures into nine diagnostic categories attached to `results.json` and Journal.
- **Reversible runtime adapters:** Patches Android 15 and 16 Settings, Chrome `124.0.6367.219` (FRE and EEA ad-privacy preference for `No thanks` over `Turn it on`), and Google Maps `11.129.0103` in memory without modifying upstream `puma/` files.
- **Version drift, Integration Hub, and upstream tracking:** Handles one-time app-version drift acknowledgements, supports custom integration bundles outside `--native-only` mode (`integration_hub.py`), and includes read-only AST/Git upstream update inspection (`upstream_updates.py`; no install or activation API).

Detailed guide: [Application compatibility](docs/application-compatibility.md).

### Scenario execution, monitoring, and recovery

- **Execution modes and orchestration:** Run **complete scenarios**, **step through** interactively (`#test-stepper`), **repeat** 2–50 times, or run **selected actions**. A topological wave scheduler (`scheduler.py`) enforces AND-joins, edge conditions, muted tracks, `halt_all_phones`, cooperative OS file locks (`msvcrt.locking` / `fcntl.flock`), saved-plan SHA sealing, and zero automatic post-activity retries.
- **Persistent Appium and monitoring:** Reuses W3C/Appium sessions cleanly within a lease (`persistent_appium.py`), displays live elapsed timers, status borders, always-visible **Stop**, 60 s warning / 120 s critical long-running prompts, **Stopped · review required** status, and direct **View failure & logs** jumps from the overlay, step popover, and right-click context menu straight to **Journal**.
- **Interruptions and manual checkpoints:** Nine built-in multi-signal interruption rules (`interruption_registry.py`) with forbidden-grant blocking; optional human-gated AI classifier (`interruption_classifier.py`, experimental, defaults to `none`, zero ADB/Appium access); one-shot Quick Run pre-activity restart (`app_restarted_pre_activity`); and boundary-paused `manual_checkpoint` steps with constant-time single-use resume-token verification (`fresh_state_sha256` and `device_epoch_id`).
- **Failure handling and recovery:** Separates non-blocking Quick Run teardown notices from strict bench durable quarantine markers (`.pending` / `.jsonl` and `cleanup-audit.sqlite3`), projects interrupted runs strictly from saved revisions and host receipts, and creates untouched-work draft plans without auto-resuming lost workers.

Detailed guide: [Execution and recovery](docs/execution-and-recovery.md).

### Journal, recording, and multi-format exports

- **Append-only PUMA Journal:** SQLite `v13` record separating execution outcomes from practitioner verdicts (`Confirmed`, `Partial`, `Failed`, `Unable`, `Unreviewed`). Supports **Clean**, **Detailed**, and **Technical** density; **Ledger**, **Run-Step**, and **App-Grouped** layouts; **Time** or **Linked** order; column drag-reorder, resize, pin, and hide; immutable historical device snapshots; revisioned notes amendments and retractions; and snapshot-pinned server-side search and pagination past 100,000 rows.
- **Structured `WHERE` filtering:** Parameterised SQL query DSL (`journal_query.py`) with 22 fields, eight built-in presets, saved/recent queries, and syntax-error recovery.
- **Evidence viewer and inline GTL logs:** Hover Peek previews, four-tab Forensic Inspector (**Summary**, **Evidence**, **Details**, **History**), Lightbox and Split view with zoom/pan and SHA-256 verification, and inline `.gtl` rendering (`/api/journal/capture-snippet`, **Wrap**, **Copy**) with plain-English 0-byte fallback diagnostics from `results.json`.
- **Quick Record and Session Recorder:** Toggle **Quick Record** (**Shift**+**M**) to log manual or retrospective entries with **Duplicate previous**, distinct `occurred_at` and `recorded_at`, and live ADB screenshot capture without Appium. Dedicated five-table **Session Recorder** (`session_recorder.py`) captures manual sessions, checkpoints, corrections, and unresolved attempts.
- **Exports, `.pumax/1`, and offline verification:** Journal Export Hub outputs **Excel (`.xlsx`)** (streaming `xlsxwriter`, four sheets, formula-neutralised), **CSV (`.csv`)**, **JSONL (`.jsonl`)**, **Manifest (`.json`)**, **HTML dossier (`gtd-dossier.html`)**, **CASE/UCO JSON-LD (`gtd-provenance.jsonld`)**, and **Full package (`.zip`)** with `OPEN-FIRST.html` and `SHA256SUMS.txt` across 419 offline IANA timezones (`Europe/London` default). Also supports 5-format Run History exports, inert single/multi-stream `.pumax/1` packages, CSV/TSV/JSON typed verification, version regression diffs, KDL `v0.6` text hash-chain checks, and the stdlib-only `check_package.py` verifier.

<p align="center">
  <img src="docs/media/03_journal_clean_sheet.png" alt="PUMA Journal Clean Sheet view in Light mode showing the new Journal logo, five updated application icons, filters, WHERE toggle, Record activity, and Export" width="900" />
</p>

<p align="center">
  <img src="docs/media/04_journal_split_dark.png" alt="PUMA Journal in Dark mode with the Forensic Inspector open on Evidence showing inline synthetic GTL log preview, Verify SHA-256, updated application icons, and verdict controls" width="900" />
</p>

<p align="center">
  <img src="docs/media/13_journal_export_hub.png" alt="PUMA Journal Export Hub displaying eight export scopes, seven export formats, and Europe/London timezone default" width="900" />
</p>

Detailed guide: [PUMA Journal](docs/journal.md).

### Usability, accessibility, audio, and offline help

- **Sanzo Wada Combination No. 179 & Dark Lab:** Styled with the **Sanzo Wada Combination No. 179** light palette (Mist Blue `#F5F8FC`, Paper White `#FFFFFF`, Deep Lyons Blue `#1C4286`, Golden Yellow `#F3A257`, Red Orange `#DD4027`) plus a calibrated **Dark Lab** companion theme. Light, Dark, and Auto preferences (`puma.appearance.v1`) stay live-synchronised across all five workspaces — **Home**, **Library**, **Build**, **Journal**, and **Device Manager** (`ensureThemeObserver` in `ui/modules/farm-workspace.js`).
- **Unified shortcuts and safe confirmations:** Global **Ctrl**+**K** Command Palette (including switching across all five workspaces, devices, scenarios, and active runs), **`?`** Keyboard shortcuts dialog, **`/`** search focus (Journal search / Actions catalogue), overwrite collision confirmation dialog with a red **Cancel** button (`confirmOverwriteCollision`), suite switcher featuring five original pixel-art workspace marks, 23 original `EUPL-1.2` app icons + three device SVGs, 24 `CC0-1.0` Soft UI audio cues (`ui/uisfx-soft.js`), and the built-in offline `/help.html` reference.

<p align="center">
  <img src="docs/media/11_suite_switcher_logos.png" alt="PUMA Suite switcher popover displaying original pixel-art marks for Home, Library, Canvas, Journal, and Device Manager" width="900" />
</p>

<p align="center">
  <img src="docs/media/05_help_guide.png" alt="Built-in offline PUMA Canvas Help Guide displaying searchable operator reference sections" width="900" />
</p>

## Architecture

```mermaid
flowchart LR
    UI["Browser UI<br/>(Home, Library, Build, Journal, Device Manager)"]
    Srv["Loopback HTTP server<br/>(server.py · 127.0.0.1 · X-PUMA-Token)"]
    Core["Scenario, Blueprint, Library & Farm Services<br/>(122 Python modules)"]
    DB[("SQLite v13 (WAL)<br/>workbench.sqlite3")]
    Run["Child runner & Adapters<br/>(action_runner.py)"]
    PUMA["NFI PUMA 7.1.0<br/>(Appium · ADB)"]

    UI --> Srv --> Core --> DB
    Core -->|"OS lock + dispatch seal"| Run --> PUMA
```

See [Technical architecture](docs/technical-architecture.md) for sequence diagrams, the complete module map, SQLite schema, HTTP API surface, ledger, provenance, and security controls.

## Platform support and status

| Area | Status in `0.8.0-beta.7` |
| --- | --- |
| Windows x64 authoring, **Home**, **Library**, **Datasets & Packs**, **Device Manager**, **Journal**, and online/offline installer | Operational (pinned NFI PUMA `7.1.0`) |
| Android physical execution (USB and Wireless ADB + Appium `127.0.0.1:4723`) | Partial / gated (Quick Run or strict bench profile; unscoped transport fails closed) |
| Android Virtual Devices (AVDs) and disposable synthetic provisioning | Operational (`Medium_Phone_API_35` protected; provisioning restricted to disposable AVDs) |
| Concurrent multi-phone orchestration | Authorable; pending formal multi-handset qualification |
| Demo rehearsal (`rehearsal.py`) and Trial Queue | Partial / gated (static synthetic fixtures only) |
| Virtual regression lab, AI interruption classifier, evolutionary generation, pairwise prototype | Experimental |
| `whatsapp_business` Android execution (`33` actions) | Not implemented (`legacy_appium` excluded) |
| Physical iOS execution (`10` apps, `102` actions) | Not implemented on Windows (requires macOS, Xcode, and WebDriverAgent) |
| Plain `X.Y.Z` release (`offline_v1`) Normal mode | Not implemented (Demo mode only) |
| Verification baseline | 458 Python unit tests (43 `tests/test_*.py` files, incl. doc integrity; standalone detached mode with `PUMA_RESEARCH_ROOT=""`), 65 UI JS syntax checks (64 authored UI modules + 1 vendored `leaflet.js`) |

## Quick start on Windows x64

### Prerequisites

- Windows x64 with 64-bit CPython `3.12` (`py -3.12`) and Git for Windows on `PATH`
- Android SDK Platform-Tools (`adb`) on `PATH`, with your phone showing `device` in `adb devices`
- Appium listening on loopback when executing on a handset or emulator:

  ```powershell
  appium --address 127.0.0.1 --port 4723
  ```

### Install and launch

```powershell
$dest = Join-Path $env:LOCALAPPDATA 'PumaCanvas-0.8.0-beta.7'
.\Install-PUMA-Canvas-Native.ps1 -Online -Destination $dest
powershell -NoProfile -File "$dest\canvas\Start-PUMA-Canvas.ps1" -Port 0
```

Launch isolated Demo mode (no handset or Appium required) with:

```powershell
powershell -NoProfile -File "$dest\canvas\Start-PUMA-Canvas-Demo.ps1" -Port 0
```

For offline/air-gapped archive verification, `-ReviewOnly`, and rollback, see [Native Windows installation](docs/CANVAS_NATIVE_INSTALL.md).

## Configuration and CLI summary

- **Ports and profiles:** Normal mode defaults to `http://127.0.0.1:8642/` (`native-data`); Demo mode defaults to `http://127.0.0.1:8643/` (`demo-data`). Pass `-Port 0` for an OS-assigned port.
- **CLIs:** `python -m puma_canvas.cli` provides 18 subcommands (`start`, `demo`, `doctor`, strict-bench observation/cleanup tools, `.pumax` packaging, typed verification, regression diffs, and KDL text checks). `python -m puma_canvas.synthetic_core` provides `generate`, `import`, and `inspect`. `profile_preservation.py` provides six profile-archiving subcommands. `check_package.py` verifies exported ZIP bundles offline.
- **Environment variables:** 25 variables control paths, ports, strict bench scope, offline/online maps, optional AI classifier, and Android SDK/AVD discovery.

See [Installation and configuration](docs/installation-and-configuration.md) and [Feature reference](docs/feature-reference.md).

## Known limitations

Key boundaries in `0.8.0-beta.7` (full list in [Known limitations](KNOWN_LIMITATIONS.md)):

- Physical iOS execution and `whatsapp_business` Android execution are unavailable on Windows x64 / NFI PUMA `7.1.0`.
- Unscoped physical transport fails closed; live runs use Quick Run or strict reviewed bench profiles.
- Google Maps `en-GB` cycling labels (`Cycling mode` vs `Bicycling mode`, upstream [PR #362](https://github.com/NetherlandsForensicInstitute/puma/pull/362)) and version `26.49.00` `home_state` detection differ from pinned `26.47.00`.
- On-device file chaining depends on producer receipts absent from NFI PUMA `7.1.0` camera actions; workstation test images stay local.
- Only the `location` contextual picker is implemented; `Loop`, `Condition`, and `Parallel` palette blocks are absent.
- `AppendOnlyLedger` has no off-host anchor; `kdl_bridge.py` checks text chains only; `upstream_updates.py` is read-only.
- `maps-calculated-route.yaml` shares ID `bp-builtin-maps-route` with `maps-route.yaml` on `7.1.0`.

## Documentation index

| Category | Documents |
| --- | --- |
| Getting started | [Getting started](GETTING_STARTED.md) · [User guide](USER_GUIDE.md) · [Installation and configuration](docs/installation-and-configuration.md) · [Native Windows installation](docs/CANVAS_NATIVE_INSTALL.md) |
| Workspace guides | [Scenario authoring](docs/scenario-authoring.md) · [Execution and recovery](docs/execution-and-recovery.md) · [Device management](docs/device-management.md) · [PUMA Journal](docs/journal.md) · [Library and Datasets & Packs](docs/library.md) · [Blueprint development](docs/blueprint-development.md) |
| Reference | [Feature reference](docs/feature-reference.md) · [Application compatibility](docs/application-compatibility.md) · [Strict bench eligibility](docs/WINDOWS-NORMAL-ELIGIBILITY.md) · [Troubleshooting](TROUBLESHOOTING.md) · [Known limitations](KNOWN_LIMITATIONS.md) |
| Engineering and governance | [Technical architecture](docs/technical-architecture.md) · [Development and contribution](docs/development-and-contribution.md) · [Contributing](CONTRIBUTING.md) · [Release notes](docs/release-notes.md) · [Changelog](CHANGELOG.md) · [Roadmap](docs/roadmap.md) · [Security policy](SECURITY.md) · [Code of conduct](CODE_OF_CONDUCT.md) · [Agent instructions](AGENTS.md) · [Full docs index](docs/README.md) |

For OpenVAL architectural reuse and portability contracts across all 10 reusable capability domains, see [docs/openval-portability-contracts.md](docs/openval-portability-contracts.md).

### Operation Ecosystem Expansion Specifications
- [Capability Maturity Matrix](docs/capability-maturity-matrix.md) — unified readiness rollup, preserved RC `8f79f3c`, and negative findings.
- [21-App Capability Audit & Candidate Offensive](docs/application-capability-offensive.md) — audit across all 21 target Android apps plus 6 documented candidate adapters.
- [18-Domain Forensic Research Blueprint Library](docs/forensic-blueprint-library.md) — reusable blueprints covering all 18 forensic research domains with `PUMABP1:` portability.
- [PUMA Quest v3 Interoperability](docs/quest-v3-interoperability.md) — 9-surface interoperability and explicit compatibility negotiation (`hybrid-gt-v1`, `quest-replay-plan-v1`, KDL v4).
- [Scientific Integrity & SYNOD Alignment](docs/scientific-integrity-synod.md) — SYNOD `1.0.0` provenance, execution lineage DAGs, reconciliation, and uncertainty reporting.
- [Cross-Platform Automation Boundaries](docs/cross-platform-automation-boundaries.md) — mobile-first Canvas vs. OpenVAL desktop boundaries.

## Licence and attribution

PUMA Canvas is an independent open-source project built on NFI PUMA and is not affiliated with or endorsed by the Netherlands Forensic Institute.

Copyright (c) 2026 DFBlackCat · [Licence: EUPL-1.2](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
