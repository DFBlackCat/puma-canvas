# Roadmap and capability status

This document separates released functionality in PUMA Canvas `0.8.0-beta.7` from experimental components, gated paths, and unimplemented capabilities. Do not treat items listed under **Not implemented / planned** as available features.

## Released and operational (`0.8.0-beta.7`)

- Five-workspace shell (`Home`, `Library`, `Build`, `Journal`, `Device Manager`) with unified design tokens and `Ctrl`+`K` Quick Jump.
- Visual scenario authoring across **Canvas**, **Step stack**, and **Phone lanes** with blueprints, Magic Variables, edge conditions (`always`, `on_success`, `on_failure`), phone roles, and `location` picker (Leaflet `1.9.4`).
- **Library** shelves, smart and custom collections, notes/tags, guided launch, and **Datasets & Packs** (`synthetic_core` presets, seeds, and user-supplied imports).
- **Device Manager** persistent biographies, operational states (`available`, `quarantined`, `maintenance`), epochs, **Reset Readiness**, identity reconciliations, Appium/lease management, hosts, and AVD management.
- **PUMA Journal** append-only SQLite `v13` ledger, server-side search and 100k+ paging, `WHERE` query language, **Quick Record** (`Shift`+`M`), **Session Recorder**, inline `.gtl` viewing, dual clocks, and 7-format Export Hub plus `.pumax/1` and `check_package.py`.
- 23-application / 252-action NFI PUMA `7.1.0` capability register, seven-state honesty matrix, nine diagnostic categories, and non-invasive in-memory runtime adapters.

## Experimental (implemented, outside standard defaults)

- `research_prototypes/pairwise_coverage/`: Isolated constrained pairwise (`t=2`) covering-array generator excluded from recipient archives.
- `puma_canvas/virtual_regression_lab.py`: Autonomous virtual regression lab harness for disposable AVDs.
- `interruption_classifier.py`: Optional LLM-based interruption classifier (disabled by default; human approval required; zero ADB/Appium access).
- `puma_canvas/engine/evolution.py`: Seeded evolutionary scenario generation and mutation helpers inside **Evolution & control flow**.

## Partially implemented or gated

- **Physical Android execution:** Unscoped default transport fails closed (`physical_transport_qualified: false`); execution uses either Quick Run (pledged local device + sealed dispatch) or optional strict reviewed Windows bench profiles.
- **On-device file chaining:** Infrastructure exists (`device_file_chain.py`), but pinned NFI PUMA `7.1.0` camera and messaging actions do not yet expose owned producer/consumer item receipts across all flows.
- **Workstation-local prepared test image:** Restricted to eligible Normal-mode flows (`prepared_file_chain.py`).
- **Disposable-emulator provisioning:** Restricted strictly to explicitly disposable AVDs (`synthetic_provisioner.py`).
- **Demo rehearsal and Trial Queue:** Limited to synthetic fixtures (`settings.get_brightness` and `google_chrome.visit_url_new_tab` on `https://example.test/...`).
- **KDL `v0.6` bridge:** Text hash-chain verification only (`media_verification: "not_performed"`).
- **Integration Hub and upstream tracking:** Custom bundle registry restricted in `--native-only` installs; upstream update checker is read-only.
- **Concurrent multi-phone execution:** Authorable and runnable via the wave scheduler, pending formal multi-handset qualification.

## Not implemented / planned

- **Physical iOS execution:** Requires macOS, Xcode, and WebDriverAgent host support (`10` catalogued iOS apps / `102` actions currently non-executable on Windows).
- **`whatsapp_business` Android execution:** Legacy Appium implementation excluded on pinned NFI PUMA `7.1.0`.
- **Additional contextual parameter pickers:** `contact`, `media`, `file`, `date`, and `duration` pickers beyond `location`.
- **Dedicated `Loop`, `Condition`, and `Parallel` Canvas blocks** and click-to-cycle `if_contains:` edge condition editing.
- **Qualified default physical transport** removing reliance on gated launch paths.
- **Off-host ledger signing and anchoring** for tamper-evident external verification beyond local filesystem hash chaining.
- **Authenticated cleanup retirement consumer** completing the staged dual-signature cleanup exception path.
- **Full KDL media verification and import/export conversion.**
- **Live-theme sync fix in Device Manager**, `help.html` Audio & Sound reference fix, and `maps-calculated-route.yaml` blueprint ID collision fix (tracked in [Known limitations](../KNOWN_LIMITATIONS.md)).
