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

# PUMA Canvas `0.9.0-rc.7`

Local visual scenario workbench, device manager, synthetic dataset generator, and persistent activity journal for mobile ground-truth and training data generation on pinned Netherlands Forensic Institute [PUMA `7.1.0`](https://github.com/NetherlandsForensicInstitute/puma/tree/2692ddc896c624d12ea8f8c877948992375cb877) (`pumapy==7.1.0`).

![Version](https://img.shields.io/badge/version-0.9.0--rc.7-1c4286)
![Licence](https://img.shields.io/badge/licence-EUPL--1.2-0f766e)
![Platform](https://img.shields.io/badge/platform-Windows%20x64%20%7C%20Android-334155)
![Python](https://img.shields.io/badge/python-3.12-3776ab)
![NFI PUMA](https://img.shields.io/badge/NFI%20PUMA-7.1.0-7c3aed)

PUMA Canvas runs on loopback (`127.0.0.1`) with an offline-default architecture (`PUMA_MAP_OFFLINE=1`), an append-only SQLite `v13` backend, and a zero-build ES-module browser interface organised across five workspaces: **Home**, **Library**, **Build**, **Journal**, and **Device Manager**.

**Setup quick links:** [Quick start on Windows x64](#quick-start-on-windows-x64) · **Set up an iPhone on a Mac:** [iOS setup quick guide](docs/ios-setup.md) (full manual: [macOS and physical iPhone setup](docs/IOS_MACOS_SETUP.md))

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

- **Three linked planning views:** Build one scenario across **Canvas** (pan-and-zoom graph with **Arrange**, **Undo/Redo**, card density, and **Smart snap on click**), **Step stack** (stage-grouped list), and **Phone lanes** (`Phone × Stage` timeline with cross-track connectors, drag-to-retime, ripple delete, track **Lock** and **Mute**, and blueprint expansion). Select a phone lane header in **Canvas** to jump straight to that phone in **Device Manager**.
- **Editing and draft protection:** Use **Ctrl**+**C** / **Ctrl**+**V** to clone steps and edges, **Ctrl**+**D** to duplicate, and **Ctrl**+**S** to save. Drafts auto-save locally (`puma_canvas_unsaved_draft_v1`), dirty indicators flag unsaved changes, and prompts let you save, discard, or cancel.
- **Unknown-parameter preservation:** Unrecognised action, session, blueprint, and step parameters stay under **Unavailable parameters** with their original JSON types until you confirm removal.
- **Edge conditions:** Directional connectors support `always` (**Always**), `on_success` (**If returned**), and `on_failure` (**If failed**). Dedicated `Loop`, `Condition`, and `Parallel` blocks are not included. Use per-action **Repeat**, scenario **Repeat ×N**, parallel **Phone lanes**, and directional edges instead.
- **Contextual pickers, controls, and file chains:** Includes a **location** picker (vendored Leaflet `1.9.4` with offline grid fallback), a collapsible **More options** drawer for secondary optional action parameters, contextual **Next steps** follow-on chips (`20` curated mappings), an `OpenCamera` normalised `0.0 to 1.0` control-bar zoom slider, tri-state `GoogleCamera` `front_camera` (`Default (keep current)` / `True` / `False`), `.gpx` filename browsing hints, local 48×48 reference PNG preparation (`prepared_file_chain.py`), and fail-closed on-device file-chain receipt checks (`device_file_chain.py`).
- **Five inspectable visible-step workflow presets (`puma_canvas/parity/presets.py`):** Built-in editable Canvas graphs for Android place-query routes, Android GPX routes, Google Maps simulated routes, Apple Maps simulated routes, and Android search-then-directions (explicitly clarifying that `get_directions` uses current GPS rather than the prior search pin). All simulated-location presets declare `simulated_location=true` and `physical_travel_claim=false` with explicit cleanup edges.
- **Plan export and import:** Export **Canvas draft (`.json`)**, authority-stripped **Portable plan (`.json`)**, or inspection-only **Python source (`.py`)**. Canvas does not run exported `.py` files.

<p align="center">
  <img src="docs/media/01_canvas_authoring.png" alt="PUMA Canvas Build workspace showing a nine-step two-phone graph with Native NFI PUMA 7.1.0 application icons, orthogonal connectors, and minimap" width="900" />
</p>

<p align="center">
  <img src="docs/media/02_phone_lanes_stages.png" alt="Phone Lanes multi-phone timeline displaying concurrent stages, cross-track connectors, and updated application icons" width="900" />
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
  <img src="docs/media/07_device_manager_light.png" alt="PUMA Device Manager displaying the Bench connections topology diagram, capability matrix, and right-side inspector for synthetic demonstration handsets" width="900" />
</p>

Detailed guide: [Device management](docs/device-management.md).

### Ground truth data generation and Library

- **Unified Library workspace:** Browse scenarios, blueprints, and **Datasets & Packs** across smart and custom collections, **Grid** / **Compact** / **List** layouts, search, **Ready only** filtering, persistent notes and tags, and a guided **Launch scenario** modal (**Physical phone**, **Virtual phone**, or **Dry-run simulation**). Rename saved scenarios directly inside Library (if a scenario is open in **Build**, Canvas warns you to restart Canvas for the rename to appear there).
- **Datasets & Packs (Synthetic Studio):** Generate offline synthetic bundles (`puma_canvas/synthetic_core/`, pure Python standard library) with **Two-person chat**, **Web & media pack**, or **Quick smoke pack** presets, copyable `Seed #...` badges, inline previews, `.zip` downloads, and `synthetic_ground_truth_manifest.json`. Generated data uses fictional UK and RFC 2606 identifiers (`07700 900xxx`, `.example`, and `ZZ99`).
- **User-supplied dataset imports:** Upload files (20 MB text cap, 100 MB media cap, 140 MiB request cap) or import local folders. Imported packs are labelled **User-supplied** alongside **Generated** packs so provenance stays clear in runs, **Journal**, and exports.

<p align="center">
  <img src="docs/media/06_library_shelves_light.png" alt="PUMA Library workspace showing the new PUMA Library logo, smart collections, Datasets and Packs, Scenarios, and Blueprints shelves" width="900" />
</p>

<p align="center">
  <img src="docs/media/09_datasets_and_packs.png" alt="Generate test data modal inside Library Datasets and Packs displaying Two-person chat, Web and media dataset, and Quick smoke dataset presets" width="900" />
</p>

Detailed guide: [Library and Datasets & Packs](docs/library.md).

### Application compatibility

- **Machine-readable capability register and parity audit:** Bundles [`docs/puma_app_capabilities.json`](docs/puma_app_capabilities.json) covering **23 applications and 252 declared actions** from pinned NFI PUMA `7.1.0`: **13 Android apps** (12 `state_graph` executable on host; `whatsapp_business` `33` legacy methods deprecated since PUMA `3.0.0` remain `inventory_only`) and **10 iOS apps** (`102` declared actions, including eight undecorated public methods newly exposed in `0.9.0-rc.5`; non-executable on Windows x64). Exposes all nine shared `PumaDriver` location and route methods under `device_location` (Android) and `ios_device_location` (iOS). All `207` eligible operations from the 94-file `pumapy==7.1.0` parity audit (`578` raw operations) are covered with zero unresolved eligible gaps. See [Practitioner parity summary](docs/parity/PRACTITIONER_PARITY_SUMMARY.md).
- **Honesty matrix and diagnostics:** Tracks seven compatibility states (`demonstrated_compatible`, `partially_compatible`, `known_incompatible`, `preparation_required`, `untested`, `version_difference`, `unavailable`) and classifies failures into nine diagnostic categories attached to `results.json` and Journal.
- **Reversible runtime adapters:** Patches Android 15 and 16 Settings, Chrome `124.0.6367.219` (FRE and EEA ad-privacy preference for `No thanks` over `Turn it on`), and Google Maps `11.129.0103` in memory without modifying upstream `puma/` files.
- **Version drift, Integration Hub, and upstream tracking:** Handles one-time app-version drift acknowledgements, supports custom integration bundles outside `--native-only` mode (`integration_hub.py`), and includes read-only AST/Git upstream update inspection (`upstream_updates.py`; no install or activation API).

Detailed guide: [Application compatibility](docs/application-compatibility.md).

### Scenario execution, monitoring, and recovery

- **Execution modes and orchestration:** Run **complete scenarios**, **step through** interactively (`#test-stepper`), **repeat** 2 to 50 times, or run **selected actions**. A topological wave scheduler (`scheduler.py`) enforces AND-joins, edge conditions, muted tracks, `halt_all_phones`, cooperative OS file locks (`msvcrt.locking` / `fcntl.flock`), saved-plan SHA sealing, and zero automatic post-activity retries.
- **Persistent Appium, route session workers, and monitoring:** Reuses W3C/Appium sessions cleanly within a lease (`persistent_appium.py`), spawns a scoped persistent per-device session worker (`puma_canvas/engine/persistent_session_worker.py`) for stateful route, navigation, and location workflows with explicit cleanup and `location_cleanup.json` evidence, displays live elapsed timers, status borders, always-visible **Stop**, 60 s warning / 120 s critical long-running prompts, **Stopped · review required** status, and direct **View failure & logs** jumps from the overlay, step popover, and right-click context menu straight to **Journal**.
- **Interruptions and manual checkpoints:** Nine built-in multi-signal interruption rules (`interruption_registry.py`) with forbidden-grant blocking; optional human-gated AI classifier (`interruption_classifier.py`, experimental, defaults to `none`, zero ADB/Appium access); one-shot Quick Run pre-activity restart (`app_restarted_pre_activity`); and boundary-paused `manual_checkpoint` steps with constant-time single-use resume-token verification (`fresh_state_sha256` and `device_epoch_id`).
- **Failure handling and recovery:** Separates non-blocking Quick Run teardown notices from strict bench durable quarantine markers (`.pending` / `.jsonl` and `cleanup-audit.sqlite3`), projects interrupted runs strictly from saved revisions and host receipts, and creates untouched-work draft plans without auto-resuming lost workers.

Detailed guide: [Execution and recovery](docs/execution-and-recovery.md).

### Journal, recording, and multi-format exports

- **Append-only PUMA Journal:** SQLite `v13` separates execution outcomes from practitioner verdicts (`Confirmed`, `Partial`, `Failed`, `Unable`, and `Unreviewed`). Once you review a returned or uncertain step, its status pill updates from **Ran · awaiting review** to **Ran · confirmed** (or the matching verdict). In the timeline header, unreviewed failures show in solid red-orange, while fully reviewed failures calm down to an outlined **failed · reviewed** filter pill.
- **Structured `WHERE` filtering and layouts:** Switch between **Clean**, **Detailed**, and **Technical** density, **Ledger**, **Run-Step**, and **App-Grouped** layouts, and **Time** or **Linked** order. Search, paginate past 100,000 rows, and filter with a parameterised `WHERE` query bar (`journal_query.py`, 22 fields and eight presets).
- **Evidence viewer and inline GTL logs:** Open Hover Peek, the four-tab **Inspector** (**Summary**, **Evidence**, **Details**, and **History**), Lightbox, or Split view with SHA-256 verification and inline `.gtl` log viewing (**Wrap** and **Copy**). Zero-byte logs display plain-English diagnostics from `results.json`.
- **Quick Record and Session Recorder:** Press **Shift**+**M** for **Quick Record** (manual or retrospective notes, separate `occurred_at` and `recorded_at`, and ADB screenshots without Appium). Use **Session Recorder** (`session_recorder.py`) for structured manual sessions and checkpoints.
- **Environmental observations and version checkpoints (Operation OBSERVER):** Record unsolicited out-of-scenario handset events (such as an unexpected carrier Short Message Service (SMS) banner, call, or system dialogue) separately from `journal_entries` so scenario and manual-action counts stay unchanged (implemented; offline-verified; physical Case 12 pending hardware). Opt-in targeted read-only operating system (OS) and target-application version checkpoint collection (**Settings** > **General** > **Observer checkpoint collection**) is off by default, compares compatible readings without inferring causation or uninterrupted stability, renders results in Journal > **Environment**, and exports a companion `.zip` alongside optional non-breaking Journal export sections (offline-verified on controlled doubles; physical Case 12 pending hardware).
- **Exports, simulated-location provenance, and offline verification:** Export **Excel (`.xlsx`, with automatic `xlsxwriter` fallback when `openpyxl` is absent)**, **CSV (`.csv`)**, **JSONL (`.jsonl`)**, **Manifest (`.json`)**, **HTML dossier (`gtd-dossier.html`)**, **CASE/UCO JSON-LD (`gtd-provenance.jsonld`)**, or a **Full package (`.zip`)** across 419 offline IANA timezones (`Europe/London` default). Journal and exports record simulated-location provenance (`Simulated location (not physical travel)`, `physical_travel_claim: false`) and `residual_location_state_possible` warnings whenever route or mock-location cleanup is unconfirmed. Also includes `.pumax/1` packages, regression diffs, KDL `v0.6` text chain checks, and the standalone `check_package.py` verifier.

<p align="center">
  <img src="docs/media/03_journal_clean_sheet.png" alt="PUMA Journal Clean Sheet view in Light mode showing the synchronised timeline, calm failed reviewed pill, Ran confirmed and skipped status badges, filters, WHERE toggle, Record activity, and Export" width="900" />
</p>

<p align="center">
  <img src="docs/media/04_journal_split_dark.png" alt="PUMA Journal in Dark mode with the Forensic Inspector open on Evidence showing inline synthetic GTL log preview, verified SHA-256 match, Native application icons, and verdict controls" width="900" />
</p>

<p align="center">
  <img src="docs/media/13_journal_export_hub.png" alt="PUMA Journal Export Hub displaying nine matching entries, eight export scopes, seven export formats, and both synthetic demonstration phones" width="900" />
</p>

Detailed guide: [PUMA Journal](docs/journal.md).

### Usability, accessibility, audio, and offline help

- **Sanzo Wada Combination No. 179 and Dark Lab:** Uses the **Sanzo Wada Combination No. 179** light palette (Mist Blue `#F5F8FC`, Paper White `#FFFFFF`, Deep Lyons Blue `#1C4286`, Golden Yellow `#F3A257`, and Red Orange `#DD4027`) plus a **Dark Lab** theme. Light, Dark, and Auto settings (`puma.appearance.v1`) stay synchronised across all five workspaces: **Home**, **Library**, **Build**, **Journal**, and **Device Manager**.
- **Shortcuts and safe confirmations:** Press **Ctrl**+**K** for the Command Palette, **`?`** for keyboard shortcuts, and **`/`** to jump to search. Overwrite prompts use a clear red **Cancel** button (`confirmOverwriteCollision`). Includes 23 `EUPL-1.2` app icons, three device SVGs, 24 `CC0-1.0` audio cues (`ui/uisfx-soft.js`), and the offline `/help.html` guide.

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
    Core["Scenario, Blueprint, Library & Farm Services<br/>(116 package + 34 root Python modules)"]
    DB[("SQLite v13 (WAL)<br/>workbench.sqlite3")]
    Run["Child runner & Adapters<br/>(action_runner.py)"]
    PUMA["NFI PUMA 7.1.0<br/>(Appium · ADB)"]

    UI --> Srv --> Core --> DB
    Core -->|"OS lock + dispatch seal"| Run --> PUMA
```

See [Technical architecture](docs/technical-architecture.md) for sequence diagrams, the complete module map, SQLite schema, HTTP API surface, ledger, provenance, and security controls.

## Platform support and status

| Area | Status in `0.9.0-rc.7` |
| --- | --- |
| Windows x64 authoring, **Home**, **Library**, **Datasets & Packs**, **Device Manager**, **Journal**, and online/offline installer | Operational (pinned NFI PUMA `7.1.0`) |
| Android physical execution (USB and Wireless ADB + Appium `127.0.0.1:4723`) | Partial / gated (Quick Run or strict bench profile; unscoped transport fails closed; Gate J pending) |
| Android Virtual Devices (AVDs) and disposable synthetic provisioning | Operational (`Medium_Phone_API_35` protected; provisioning restricted to disposable AVDs) |
| Concurrent multi-phone orchestration | Authorable; pending formal multi-handset qualification |
| Persistent route and simulated-location worker (`persistent_session_worker.py`) | Implemented and double-verified (`207/207` eligible `pumapy==7.1.0` operations covered; physical Gate J pending) |
| Demo rehearsal (`rehearsal.py`) and Trial Queue | Partial / gated (static synthetic fixtures only) |
| Virtual regression lab, AI interruption classifier, evolutionary generation, pairwise prototype | Experimental |
| `whatsapp_business` Android execution (`33` legacy methods) | Not implemented (deprecated upstream since PUMA `3.0.0`; `inventory_only`) |
| Physical iOS execution (`10` apps, `102` declared actions plus `9` `ios_device_location` driver methods) | Not implemented on Windows; `111/111` matrix rows `ok_inert_double` (`physically_observed: false` pending Gate J on Apple Silicon Mac + iPhone) |
| Runtime, diagnostics, and remote nodes | Partial / experimental (`runtime_manager.py`, standalone `doctor.py` `canvas.doctor/2` with 43 checks, `canvas.remote-node/2` TLS, leases, and `/qualify`, `capability_model.py`, `ios_smoke.py`, and `macos_diag.py`; physical macOS/iPhone verification pending) |
| macOS acceptance kit | Experimental ([macOS acceptance kit](docs/macos-acceptance-kit.md)) |
| Operation INTERVENTION (mid-run failure recovery) | Implemented and offline-verified (`puma_canvas/engine/intervention.py`, `ui/modules/intervention-panel.js`, uncertain-effect replay refusal, blast-radius skip, manual substitution provenance; physical Gate J pending; see [INTERVENTION design and audit](docs/intervention/INTERVENTION_DESIGN_AND_AUDIT.md)) |
| Operation OBSERVER (external observations and targeted checkpoints) | Partial / gated (manual observation recording implemented and offline-verified; targeted checkpoint collection opt-in, default off, and offline-verified on controlled doubles; physical Case 12 pending hardware; see [Operation OBSERVER architecture and review](docs/observer/OBSERVER_ARCHITECTURE_AND_REVIEW.md)) |
| Plain `X.Y.Z` release (`offline_v1`) Normal mode | Not implemented (Demo mode only) |
| Verification baseline | Local release candidate (automated offline test suites including doc integrity, parity, CLARITY visual/UX, and Operation INTERVENTION backend and browser gates, run detached with `PUMA_RESEARCH_ROOT=""`; Gate J physical acceptance pending) |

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
$dest = Join-Path $env:LOCALAPPDATA 'PumaCanvas-0.9.0-rc.7'
.\Install-PUMA-Canvas-Native.ps1 -Online -Destination $dest
powershell -NoProfile -File "$dest\canvas\Start-PUMA-Canvas.ps1" -Port 0
```

Launch isolated Demo mode (no handset or Appium required) with:

```powershell
powershell -NoProfile -File "$dest\canvas\Start-PUMA-Canvas-Demo.ps1" -Port 0
```

For offline/air-gapped archive verification, `-ReviewOnly`, and rollback, see [Native Windows installation](docs/CANVAS_NATIVE_INSTALL.md).

**Set up an iPhone on a Mac:** On Apple Silicon macOS with a physical iPhone over USB, start with the concise [iOS setup quick guide](docs/ios-setup.md) or read the full [macOS and physical iPhone setup manual](docs/IOS_MACOS_SETUP.md).

## Configuration and CLI summary

- **Ports and profiles:** Normal mode defaults to `http://127.0.0.1:8642/` (`native-data`); Demo mode defaults to `http://127.0.0.1:8643/` (`demo-data`). Pass `-Port 0` for an OS-assigned port.
- **CLIs:** `python -m puma_canvas.cli` provides 20 subcommands (`start`, `demo`, `doctor`, `runtime`, `ios-smoke`, strict-bench observation/cleanup tools, `.pumax` packaging, typed verification, regression diffs, and KDL text checks). `python -m puma_canvas.synthetic_core` provides `generate`, `import`, and `inspect`. `profile_preservation.py` provides six profile-archiving subcommands. `check_package.py` verifies exported ZIP bundles offline.
- **Environment variables:** 25 variables control paths, ports, strict bench scope, offline/online maps, optional AI classifier, and Android SDK/AVD discovery.

See [Installation and configuration](docs/installation-and-configuration.md) and [Feature reference](docs/feature-reference.md).

## Known limitations

Key boundaries in `0.9.0-rc.7` (full list in [Known limitations](KNOWN_LIMITATIONS.md)):

- `0.9.0-rc.7` is a local release candidate pending Gate J physical acceptance on dedicated Apple Silicon Mac, iPhone, and Android devices.
- Physical iOS execution is unavailable on Windows x64, and `whatsapp_business` Android execution (`33` legacy methods deprecated since PUMA `3.0.0`) remains `inventory_only`.
- Simulated-location and route steps inject software coordinates (not physical travel), depend on online Nominatim and OSRM services for place-query routes, and leave emulators retaining last spoofed coordinates after `reset_location()`.
- Unscoped physical transport fails closed; live runs use Quick Run or strict reviewed bench profiles.
- Google Maps `en-GB` cycling labels (`Cycling mode` vs `Bicycling mode`, upstream [PR #362](https://github.com/NetherlandsForensicInstitute/puma/pull/362)) and version `26.49.00` `home_state` detection differ from pinned `26.47.00`.
- On-device file chaining depends on producer receipts absent from NFI PUMA `7.1.0` camera actions; workstation test images stay local.
- Only the `location` contextual picker is implemented; `Loop`, `Condition`, and `Parallel` palette blocks are absent.
- `AppendOnlyLedger` has no off-host anchor; `kdl_bridge.py` checks text chains only; `upstream_updates.py` is read-only.

## Documentation index

| Category | Documents |
| --- | --- |
| Getting started | [Getting started](GETTING_STARTED.md) · [User guide](USER_GUIDE.md) · [Installation and configuration](docs/installation-and-configuration.md) · [Native Windows installation](docs/CANVAS_NATIVE_INSTALL.md) · [Set up an iPhone on a Mac](docs/ios-setup.md) · [macOS and physical iPhone setup](docs/IOS_MACOS_SETUP.md) |
| Workspace guides | [Scenario authoring](docs/scenario-authoring.md) · [Execution and recovery](docs/execution-and-recovery.md) · [Device management](docs/device-management.md) · [PUMA Journal](docs/journal.md) · [Library and Datasets & Packs](docs/library.md) · [Blueprint development](docs/blueprint-development.md) |
| Reference | [Feature reference](docs/feature-reference.md) · [Application compatibility](docs/application-compatibility.md) · [INTERVENTION design and audit](docs/intervention/INTERVENTION_DESIGN_AND_AUDIT.md) · [PARITY and INTERVENTION reconciliation](docs/intervention/PARITY_AND_INTERVENTION_RECONCILIATION.md) · [CLARITY design and audit](docs/clarity/CLARITY_DESIGN_AND_AUDIT.md) · [Practitioner parity summary](docs/parity/PRACTITIONER_PARITY_SUMMARY.md) · [Physical acceptance card](docs/parity/PHYSICAL_ACCEPTANCE_CARD.md) · [Strict bench eligibility](docs/WINDOWS-NORMAL-ELIGIBILITY.md) · [Troubleshooting](TROUBLESHOOTING.md) · [Known limitations](KNOWN_LIMITATIONS.md) |
| Engineering and governance | [Technical architecture](docs/technical-architecture.md) · [Development and contribution](docs/development-and-contribution.md) · [Contributing](CONTRIBUTING.md) · [Release notes](docs/release-notes.md) · [Changelog](CHANGELOG.md) · [Roadmap](docs/roadmap.md) · [Security policy](SECURITY.md) · [Code of conduct](CODE_OF_CONDUCT.md) · [Agent instructions](AGENTS.md) · [Full docs index](docs/README.md) |

For OpenVAL architectural reuse and portability contracts across all 10 reusable capability domains, see [docs/openval-portability-contracts.md](docs/openval-portability-contracts.md).

### Operation Ecosystem expansion specifications
- [Capability Maturity Matrix](docs/capability-maturity-matrix.md) - unified readiness rollup, preserved RC `8f79f3c`, and negative findings.
- [21-App Capability Audit & Candidate Offensive](docs/application-capability-offensive.md) - audit across all 21 target Android apps plus six documented candidate adapters.
- [18-Domain Forensic Research Blueprint Library](docs/forensic-blueprint-library.md) - reusable blueprints covering all 18 forensic research domains with `PUMABP1:` portability.
- [PUMA Quest v3 Interoperability](docs/quest-v3-interoperability.md) - nine-surface interoperability and explicit compatibility negotiation (`hybrid-gt-v1`, `quest-replay-plan-v1`, and KDL v4).
- [Scientific Integrity & SYNOD Alignment](docs/scientific-integrity-synod.md) - SYNOD `1.0.0` provenance, execution lineage DAGs, reconciliation, and uncertainty reporting.
- [Cross-Platform Automation Boundaries](docs/cross-platform-automation-boundaries.md) - mobile-first Canvas versus OpenVAL desktop boundaries.
- [Distributed Execution ADR](docs/DISTRIBUTED_EXECUTION_ADR.md) - experimental, loopback-verified `canvas.remote-node/1` portable execution node, unified Journal attribution, and macOS acceptance procedure (no live macOS or iOS execution claimed).

## Licence and attribution

PUMA Canvas is an independent open-source project built on NFI PUMA and is not affiliated with or endorsed by the Netherlands Forensic Institute.

Copyright (c) 2026 DFBlackCat · [Licence: EUPL-1.2](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
