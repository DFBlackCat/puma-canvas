<p align="left">
  <img src="ui/assets/canvas-mark.png" alt="PUMA Canvas" width="240">
</p>

# PUMA Canvas

> **Status:** Experimental Alpha (`0.1.0-alpha.0`) · **Licence:** [EUPL-1.2](LICENSE)  
> **Notice:** PUMA Canvas is an **independent companion project** to the Netherlands Forensic Institute's [PUMA framework](https://github.com/NetherlandsForensicInstitute/puma). It is **not** an official NFI product, endorsement, or validated forensic tool.  

---

## What PUMA Canvas Is

PUMA Canvas is a local desktop web workspace for authoring, executing, recording, inspecting, and exporting digital forensic ground-truth workflows alongside a pinned installation of **NFI PUMA (`pumapy 7.1.0`)**.

It solves a practical problem in forensic testbench workflows: constructing repeatable, multi-step handset activities with explicit parameters, separating software return codes from observed device effects, keeping manual and automated practitioner logs synchronised, and reopening historical executions with preserved evidence and configuration outside any single live recorder session.

### Relationship to Official NFI PUMA

- **Official NFI PUMA (`7.1.0`)** provides the underlying Android/iOS application automation abstractions and `StateGraph` action implementations.
- **PUMA Canvas** sits cleanly alongside an unmodified NFI PUMA checkout (`--native-only`), providing freeform workflow authoring, parameter inheritance, reusable blueprints, execution inspection, practitioner review, session recording, execution history, and tabular/ZIP evidence exports.
- Application integrations in Native mode are inspected directly from your installed `pumapy 7.1.0` source tree into `docs/puma_app_capabilities.json`; Canvas never patches official NFI PUMA silently.

---

## Visual Overview (`[SIMULATION]` Examples)

The screenshots below were captured from synthetic `[SIMULATION]` fixtures in Demonstration mode (`Device execution disabled`).

| Workflow | View |
| --- | --- |
| **1. Canvas Authoring** — Dotted pan/zoom graph workspace with typed Native actions and conditional edges | ![Canvas authoring with Native actions](docs/media/01_canvas_authoring.png) |
| **2. Natural-Language Action Configuration** — Sentence-style parameter editor with inherited profile values and inline overrides | ![Natural-language action configuration card](docs/media/02_action_configuration.png) |
| **3. Reusable Blueprints** — Blueprint library books, pinned revisions, and inline step expansion | ![Blueprint library and reusable workflow blocks](docs/media/03_blueprints.png) |
| **4. Power Automate-Style Execution Visualisation** — Floating execution status overlay and colour-coded step states (`Returned`, review indicator) | ![Power Automate style execution overlay on canvas](docs/media/04_execution_visualisation.png) |
| **5. Execution Inspector** — Step-by-step outcomes, captured artefacts, practitioner confirmation, and technical separation | ![Execution inspector modal showing step evidence and review controls](docs/media/05_execution_inspector.png) |
| **6. Ground-Truth Recorder** — Contemporaneous automated and manual timeline logging with session controls | ![Ground-truth session recorder panel](docs/media/06_ground_truth_recorder.png) |
| **7. Execution History (`Runs`)** — Cross-scenario execution browser accessible across restarts without keeping a scenario open | ![Cross-scenario execution history browser](docs/media/07_execution_history.png) |
| **8. Recorder-Independent Evidence Export** — Execution-scoped CSV, XLSX, JSONL, JSON manifest, and ZIP package with `SHA256SUMS.txt` | ![Recorder-independent execution export dialog](docs/media/08_evidence_export.png) |

---

## Supported Platforms & Prerequisites

| Component | Requirement |
| --- | --- |
| **Operating system** | Windows 10 / Windows 11 (x64) |
| **Python** | CPython **3.12** (`py -3.12`), 64-bit |
| **Git** | Git for Windows (`git` on `PATH`) |
| **Pinned NFI PUMA** | Official release `7.1.0` (commit `2692ddc896c624d12ea8f8c877948992375cb877`, tree `8336f526e5e216a666745e0f697bad457e2009ef`) |
| **Android** | Physical-device execution tested on a Motorola Moto G32 running Android 13. Wider device and application compatibility has not been established. *(Normal mode physical runs require an authorised Android handset, Android SDK Platform-Tools `adb`, and Appium on `http://127.0.0.1:4723`.)* |
| **iOS** | Action catalogue included. Physical-device execution has not been tested for this release. |

---

## Installation & Launch Modes

Unpack the recipient archive to a staging folder, then run `Install-PUMA-Canvas-Native.ps1` targeting a **new** destination directory (paths with spaces are supported).

### Offline Installation (Verified Bundle & Wheelhouse)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-PUMA-Canvas-Native.ps1 `
  -CanvasArchive .\PUMA-Canvas-0.1.0-alpha.0-recipient.zip `
  -PumaBundle .\puma-public-complete-7.1.0.bundle `
  -Wheelhouse .\wheelhouse `
  -Destination "C:\PUMA Canvas\Alpha"
```

### Online Installation (Extracted Folder + GitHub `7.1.0` + Hash-Verified PyPI Wheels)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-PUMA-Canvas-Native.ps1 `
  -Online `
  -Destination "C:\PUMA Canvas\Alpha"
```

### Startup Modes

| Mode | Launcher | Port & Data Directory | Purpose |
| --- | --- | --- | --- |
| **Normal practitioner mode** | `Start-PUMA-Canvas.ps1` | `http://127.0.0.1:8642/` · `<install>\native-data` | Supports authorised physical handset discovery, live Appium execution, synthetic fixtures, history, and exports |
| **Demonstration mode** | `Start-PUMA-Canvas-Demo.ps1` | `http://127.0.0.1:8643/` · `<install>\demo-data` | Isolated synthetic `[SIMULATION]` database pre-seeded for offline walkthroughs; live ADB discovery and physical dispatch return `HTTP 403` |
| **Development & test mode** | *(Source checkout only)* | Disposable temp directories | Reserved for engineering and regression suites (`PUMA_RUN_PHYSICAL_ACCEPTANCE=0`, `PUMA_MAP_OFFLINE=1`) |

> Note: `Start-PUMA-Canvas-Native.ps1` remains available for compatibility and defaults safely to **Demonstration mode** (`--preview`) unless `-Live` or `-Mode Normal` is explicitly supplied.

---

## First Experiment Walkthrough

1. Launch **Demonstration mode** (`Start-PUMA-Canvas-Demo.ps1`) to explore safely without hardware, or **Normal practitioner mode** (`Start-PUMA-Canvas.ps1`) with synthetic fixtures or an authorised test handset.
2. Open the **Devices** pill (top left) to confirm your active target device (for example `Synthetic Handset A [SIMULATION]`), accounts, or registered targets.
3. Click actions from the right-hand **Actions** shelf (or drag them onto the canvas) and link ports (`on_success`, `on_failure`, `always`).
4. Double-click any action card to inspect or override natural-language inputs and device selection, then press `Ctrl+S` (or click **Save**) to save the scenario.
5. Click **Run** (or open `▾` next to **Run** to choose `Complete`, `Step`, `Repeat ×N`, or `Selected`).
6. Open **Inspect run** or **Runs** (top toolbar) to examine outcomes, recorded artefacts, complete pending practitioner reviews, export `.csv` / `.xlsx` / `.jsonl` / `.json` / `.zip` packages, or duplicate a historical scenario cleanly for a new revision.

---

## Execution History, Evidence Inspection & Exports

- **Execution History (`Runs`):** Always accessible from the top toolbar (`Runs`) even after closing and restarting Canvas, or when the original editable scenario has since been modified or deleted.
- **Forensic Status Separation:** Canvas never treats `exit_code == 0` as proof that the intended real-world activity succeeded on a device. Returned steps require practitioner review (`Confirmed` / `Rejected` / `Unable to confirm`), which remains separate from `Independent verification`.
- **Recorder-Independent Exports:** Select any execution in **Runs** or **Inspect run** and click **Export** to download CSV, XLSX (formula-neutralised), JSONL, JSON manifest, individual native artefacts (`results.json`, `puma_gtl.log`, console logs, screenshots), or a self-contained `.zip` archive with `SHA256SUMS.txt`.
- **Ground-Truth Recorder (`Record`):** Optional live session panel for capturing timestamped automated and manual events alongside scenario runs.

---

## Known Limitations

Canvas is an **experimental alpha** and makes **no claim** of ISO/IEC 17025 accreditation, Forensic Science Regulator (FSR) approval, universal device compatibility, or complete application support. Important documented boundaries include:

- **Android:** Physical-device execution tested on a Motorola Moto G32 running Android 13. Wider device and application compatibility has not been established.
- **iOS:** Action catalogue included. Physical-device execution has not been tested for this release.
- **Google Maps (`26.49.00` vs `26.47.00` pin):** Official `pumapy 7.1.0` targets `26.47.00`; newer Maps versions fail `home_state` detection.
- **Motorola Android Settings & messaging apps:** System settings UI structure varies by OEM OS build, and messaging actions depend on account login state and privacy controls.
- **Sequential worker queue & step repetition:** Scenarios run sequentially in a single worker queue, and single-step mode executes one attempt per action by design.
- **Silent loss of unavailable inputs on form apply:** If a saved scenario references an action or parameter missing from the active catalogue, UI form application can discard unavailable keys (fix targeted for `0.1.0-alpha.1`).
- **Third-party application icons:** Application-specific icons (`ui/assets/app-icons/*.png`) are retained for usability and identification, are **explicitly excluded from the `EUPL-1.2` licence grant**, and carry unresolved redistribution rights (attribution does not constitute permission; see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) and [`ui/assets/app-icons/NOTICE.md`](ui/assets/app-icons/NOTICE.md)). Built-in monogram badges serve as automatic fallback for unmapped or removed icons.

Read [`KNOWN_LIMITATIONS.md`](KNOWN_LIMITATIONS.md) in full before operational use.

---

## Problem Reporting & Further Documentation

- Check **About & compatibility** inside Canvas (`...` menu -> `About & compatibility`) for active mode, Canvas version, and Native PUMA commit details.
- Include Canvas version, mode (`Normal` / `Demonstration`), sanitised console logs, and synthetic reproduction steps when reporting issues. **Never attach real device extractions, case data, hardware serials, LAN IPs, or credentials.**

| Document | Purpose |
| --- | --- |
| [`GETTING_STARTED.md`](GETTING_STARTED.md) | Step-by-step cold-start installation, mode selection, and first synthetic run |
| [`USER_GUIDE.md`](USER_GUIDE.md) | Authoring, Blueprints, Safeguards, Recorder, `Runs` history, and Exports |
| [`KNOWN_LIMITATIONS.md`](KNOWN_LIMITATIONS.md) | Forensic truth model, explicit non-claims, and tested compatibility boundaries |
| [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) | Common installation, startup, ADB/Appium, and safeguard prompts |
| [`SECURITY.md`](SECURITY.md) | Localhost trust boundary, credential handling, and `pumapy 7.1.0` advisories |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | Contribution rules, asset rules, and offline development checks |
| [`CHANGELOG.md`](CHANGELOG.md) | Changes through `0.1.0-alpha.0` |
| [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) | Bundled dependency and asset attributions (`EUPL-1.2`, `BSD-2-Clause`, `CC0-1.0`) |
| [`LICENSE`](LICENSE) | Root open-source licence (`EUPL-1.2`, compatible with NFI PUMA `7.1.0`) |
