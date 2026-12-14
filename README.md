<p align="center">
  <img src="ui/assets/canvas-mark.png" alt="PUMA Canvas" width="372" />
</p>

# PUMA Canvas (`0.1.0-alpha.0`)

**PUMA Canvas** is an open-source, local-first visual workflow workbench for the [Netherlands Forensic Institute (NFI) PUMA framework](https://github.com/NetherlandsForensicInstitute/puma). You use it to design reproducible mobile-application test scenarios, run them through a pinned NFI PUMA `7.1.0` runtime, review captured artefacts, and export self-contained evidence packages.

> **Warning — Experimental alpha:** PUMA Canvas is an independent open-source companion project. It is not an official NFI product, is not accredited under ISO/IEC 17025, is not approved by the Forensic Science Regulator (FSR), and does not validate forensic tools or methods. Read [Known limitations](KNOWN_LIMITATIONS.md) before operational use.

> **Download release (`v0.1.0-alpha.0`):** Download the tested recipient package (`PUMA-Canvas-0.1.0-alpha.0-recipient.zip`) and its `SHA-256` checksum from the [GitHub pre-release page](https://github.com/DFBlackCat/puma-canvas/releases/tag/v0.1.0-alpha.0).

---

## Architecture and separation of responsibility

PUMA Canvas separates experiment design and record-keeping from device automation:

- **Official NFI PUMA (`7.1.0`)** provides the Android and iOS application `StateGraph` models and execution primitives.
- **PUMA Canvas (`puma-workbench`)** provides visual graph authoring, plain-English action configuration, reusable blueprints, execution overlays, practitioner review controls, persistent execution history, and evidence exports.

*All screenshots below were captured using synthetic demonstration fixtures (`[SIMULATION]`), with no physical handset data or case information.*

| Authoring canvas | Action configuration |
| :---: | :---: |
| ![Canvas authoring](docs/media/01_canvas_authoring.png) | ![Action configuration](docs/media/02_action_configuration.png) |
| **Reusable blueprints** | **Execution visualisation overlay** |
| ![Reusable blueprints](docs/media/03_blueprints.png) | ![Execution visualisation](docs/media/04_execution_visualisation.png) |
| **Execution inspector and review** | **Ground-truth recorder** |
| ![Execution inspector](docs/media/05_execution_inspector.png) | ![Ground-truth recorder](docs/media/06_ground_truth_recorder.png) |
| **Execution history (`Runs`)** | **Recorder-independent export** |
| ![Execution history](docs/media/07_execution_history.png) | ![Evidence export](docs/media/08_evidence_export.png) |

---

## Supported platforms and prerequisites

| Component | Requirement or tested scope |
| --- | --- |
| **Host operating system** | Windows 10 or Windows 11 (x64). |
| **Python** | 64-bit CPython `3.12` (`py -3.12`). |
| **Git** | Git for Windows (`git` on `PATH`). |
| **Pinned NFI PUMA** | Official release `7.1.0` (commit `2692ddc896c624d12ea8f8c877948992375cb877`, tree `8336f526e5e216a666745e0f697bad457e2009ef`). |
| **Android** | Physical-device execution tested on a Motorola Moto G32 running Android 13. Wider device and application compatibility has not been established. Normal-mode physical runs require an authorised Android handset, Android SDK Platform-Tools (`adb`), and Appium on `http://127.0.0.1:4723`. |
| **iOS** | Action catalogue included. Physical-device execution has not been tested for this release. |

---

## Installation

> **Caution:** Always target a new destination folder that does not yet exist. The installer refuses to overwrite an existing directory to protect prior installations and evidence. Paths with spaces are supported.

### Online installation from the extracted release folder (recommended)

1. Download and extract `PUMA-Canvas-0.1.0-alpha.0-recipient.zip` from the [GitHub pre-release page](https://github.com/DFBlackCat/puma-canvas/releases/tag/v0.1.0-alpha.0) into a staging folder.
2. Open PowerShell in the extracted folder and run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-PUMA-Canvas-Native.ps1 -Online -Destination "C:\PUMA Canvas\Alpha"
```

This installs from the extracted folder (`-CanvasDir`, default), clones official NFI PUMA `7.1.0` from GitHub, and installs hash-verified binary wheels from PyPI.

### Alternative: Online installation directly from the ZIP archive

Requires `Install-PUMA-Canvas-Native.ps1` and `PUMA-Canvas-0.1.0-alpha.0-recipient.zip` in the current folder plus HTTPS access to GitHub and PyPI:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-PUMA-Canvas-Native.ps1 `
  -CanvasArchive .\PUMA-Canvas-0.1.0-alpha.0-recipient.zip `
  -Online `
  -Destination "C:\PUMA Canvas\Alpha"
```

### Alternative: Offline installation (verified bundle and wheelhouse)

Requires the Canvas recipient ZIP archive, a verified NFI PUMA `7.1.0` Git bundle (`-PumaBundle`), and a pre-populated hash-checked wheelhouse directory (`-Wheelhouse`):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-PUMA-Canvas-Native.ps1 `
  -CanvasArchive .\PUMA-Canvas-0.1.0-alpha.0-recipient.zip `
  -PumaBundle .\puma-public-complete-7.1.0.bundle `
  -Wheelhouse .\wheelhouse `
  -Destination "C:\PUMA Canvas\Alpha"
```

---

## Startup modes

| Mode | Launcher | URL and data directory | Behaviour |
| --- | --- | --- | --- |
| **Normal practitioner mode** | `Start-PUMA-Canvas.ps1` | `http://127.0.0.1:8642/` · `<install>\native-data` | Enables authorised ADB device discovery, live Appium runs, synthetic fixtures, execution history, and exports. |
| **Demonstration mode** | `Start-PUMA-Canvas-Demo.ps1` | `http://127.0.0.1:8643/` · `<install>\demo-data` | Seeds an isolated synthetic `[SIMULATION]` database for offline walkthroughs. Blocks ADB discovery and physical dispatch server-side (`HTTP 403`). |
| **Development and test mode** | Source checkout only | Disposable temporary directories | Reserved for offline test suites (`PUMA_RUN_PHYSICAL_ACCEPTANCE=0`, `PUMA_MAP_OFFLINE=1`). |

> **Note:** `Start-PUMA-Canvas-Native.ps1` remains available for backwards compatibility. It starts in **Demonstration mode** (`--preview`) by default unless you pass `-Live` or `-Mode Normal`.

---

## First experiment walkthrough

1. Start **Demonstration mode** (`Start-PUMA-Canvas-Demo.ps1`) to explore without hardware, or start **Normal practitioner mode** (`Start-PUMA-Canvas.ps1`) for bench work.
2. Select the **Devices** pill in the top-left corner and verify the active target device (for example, `Synthetic Handset A [SIMULATION]`).
3. In the right-hand **Actions** shelf, select actions to add them to the canvas, then link output ports to input ports (`on_success`, `on_failure`, or `always`).
4. Double-click an action card to edit its parameters or target device, then select **Apply**.
5. Press `Ctrl+S` (or select **Save**) to save the scenario revision.
6. Select **Run** (or open the **▾** menu beside **Run** to choose **Complete**, **Step**, **Repeat ×N**, or **Selected**).
7. Select **Inspect run** or **Runs** in the top toolbar to review artefacts, record practitioner verdicts, export evidence packages, or duplicate a historical scenario into a new draft.

---

## Execution history, review, and exports

- **Persistent execution history (`Runs`):** Remains available after restarts and after the original scenario is edited or deleted.
- **Forensic status separation:** Exit code `0` indicates only reported successful runner completion, not proof that the intended activity occurred on the device. Returned steps require practitioner review (**Confirmed**, **Rejected**, or **Unable to confirm**), which remains distinct from **Independent verification**.
- **Recorder-independent exports:** From **Runs** or **Inspect run**, select **Export** to download CSV, formula-neutralised XLSX, JSONL, JSON manifest, individual raw artefacts (`results.json`, `puma_gtl.log`, console logs, screenshots), or a `.zip` package with `SHA256SUMS.txt`.
- **Ground-truth recorder (`Record`):** Optional live session panel that records automated steps and manual practitioner notes in chronological order.

---

## Key limitations

Canvas makes no claim of ISO/IEC 17025 accreditation, FSR approval, universal device compatibility, or complete application support:

- **Android:** Physical-device execution tested on a Motorola Moto G32 running Android 13. Wider device and application compatibility has not been established.
- **iOS:** Action catalogue included. Physical-device execution has not been tested for this release.
- **Google Maps version pin:** Official `pumapy 7.1.0` targets `26.47.00`. Google Maps `26.49.00` fails `home_state` detection.
- **OEM settings and messaging apps:** System settings screens vary by OEM build, and messaging actions depend on active accounts and privacy settings.
- **Sequential execution:** Scenarios run in a single sequential worker queue. Single-step mode runs one attempt per action by design.
- **Unavailable scenario parameters (`0.1.0-alpha.1` fix planned):** If a saved scenario references an action or parameter missing from the active catalogue, applying the step card form in `ui/canvas.js` can discard those unavailable keys.
- **Third-party application icons:** `33` third-party application and platform icons (`ui/assets/app-icons/*.png`, alongside locally drawn `android_settings.png`) are retained for usability and identification. They are **explicitly excluded from the `EUPL-1.2` licence grant** and carry unresolved redistribution rights; attribution does not constitute permission (see [Third-party notices](THIRD_PARTY_NOTICES.md) and [`ui/assets/app-icons/NOTICE.md`](ui/assets/app-icons/NOTICE.md)). Built-in monogram badges act as automatic fallbacks when an icon is absent.

Read [Known limitations](KNOWN_LIMITATIONS.md) in full before operational use.

---

## Documentation index and issue reporting

Open **...** → **About & compatibility** inside Canvas to view the active mode, Canvas version, and pinned Native PUMA commit.

> **Warning:** Never attach real device extractions, case data, hardware serials, LAN IP addresses, or credentials to issue reports. Include only the Canvas version, active mode, sanitised logs, and synthetic reproduction steps.

| Document | Contents |
| --- | --- |
| [Getting started](GETTING_STARTED.md) | Cold-start installation, mode selection, and first synthetic run |
| [User guide](USER_GUIDE.md) | Workspace layout, authoring, blueprints, safeguards, history, and exports |
| [Known limitations](KNOWN_LIMITATIONS.md) | Explicit non-claims, forensic truth model, and tested boundaries |
| [Troubleshooting](TROUBLESHOOTING.md) | Installation, startup, ADB/Appium, and safeguard error resolutions |
| [Security policy](SECURITY.md) | Localhost trust boundary, credential handling, and `pumapy 7.1.0` advisories |
| [Contributing](CONTRIBUTING.md) | Scope boundaries, asset rules, and offline verification checks |
| [Changelog](CHANGELOG.md) | Release history through `0.1.0-alpha.0` |
| [Third-party notices](THIRD_PARTY_NOTICES.md) | Bundled library, audio, and icon notices (`EUPL-1.2`, `BSD-2-Clause`, `CC0-1.0`) |
| [Licence](LICENSE) | Root open-source licence (`EUPL-1.2`, compatible with NFI PUMA `7.1.0`) |
