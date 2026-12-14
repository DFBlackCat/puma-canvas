# Getting Started with PUMA Canvas

This guide walks you through installing PUMA Canvas (`0.1.0-alpha.1`) on Windows (x64), starting **Demonstration** or **Normal practitioner** mode, and running a first synthetic experiment.

---

## 1. Prerequisites

Verify that the host workstation meets these requirements before installing:

1. **Operating system:** Windows 10 or Windows 11 (x64).
2. **Python 3.12 (64-bit):** Run the following check in PowerShell:
   ```powershell
   py -3.12 -c "import platform, struct, sys; print(platform.machine(), struct.calcsize('P')*8, sys.version.split()[0])"
   ```
   The output must begin with `AMD64 64 3.12.`.
3. **Git for Windows:** Confirm that `git --version` succeeds.
4. **Physical Android runs (Normal mode only):** Install Android SDK Platform-Tools (`adb devices`) and Appium (`appium --address 127.0.0.1 --port 4723`).

### Tested platform scope

- **Android:** Physical-device execution tested on a Motorola Moto G32 running Android 13. Wider device and application compatibility has not been established.
- **iOS:** Action catalogue included. Physical-device execution has not been tested for this release.

---

## 2. Install Canvas and pinned NFI PUMA `7.1.0`

> **Caution:** Choose a destination directory that does not yet exist (for example, `C:\PUMA Canvas\Alpha`). The installer blocks installation into existing directories to protect prior data. Paths with spaces are supported.

### Option A — Online installation from the extracted release folder (recommended)

1. Download `PUMA-Canvas-0.1.0-alpha.1-recipient.zip` from the [GitHub pre-release page](https://github.com/DFBlackCat/puma-canvas/releases/tag/v0.1.0-alpha.1) and extract it to a staging folder.
2. Open PowerShell in that extracted folder and run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-PUMA-Canvas-Native.ps1 -Online -Destination "C:\PUMA Canvas\Alpha"
```

This clones official NFI PUMA at tag `7.1.0` (commit `2692ddc896c624d12ea8f8c877948992375cb877`) and installs hash-verified binary wheels from PyPI into `<Destination>\puma\.venv`.

### Option B — Online installation directly from the ZIP archive

Use this alternative if you want the installer to extract `PUMA-Canvas-0.1.0-alpha.1-recipient.zip` itself. Requires `Install-PUMA-Canvas-Native.ps1` and the ZIP archive in the working folder plus HTTPS access to GitHub and PyPI:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-PUMA-Canvas-Native.ps1 `
  -CanvasArchive .\PUMA-Canvas-0.1.0-alpha.1-recipient.zip `
  -Online `
  -Destination "C:\PUMA Canvas\Alpha"
```

### Option C — Offline installation (air-gapped or controlled bench)

Use this alternative when installing without internet access. Requires the Canvas recipient ZIP archive, a verified NFI PUMA `7.1.0` Git bundle (`-PumaBundle`), and a pre-populated hash-verified wheelhouse directory (`-Wheelhouse`):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-PUMA-Canvas-Native.ps1 `
  -CanvasArchive .\PUMA-Canvas-0.1.0-alpha.1-recipient.zip `
  -PumaBundle .\puma-public-complete-7.1.0.bundle `
  -Wheelhouse .\wheelhouse `
  -Destination "C:\PUMA Canvas\Alpha"
```

### Expected result

When installation succeeds, the installer:

- Runs `pip check` with zero dependency errors.
- Generates `<Destination>\docs\puma_app_capabilities.json` from the pinned `7.1.0` source tree.
- Writes `<Destination>\install-evidence.json`.
- Prints the exact paths to your two launcher scripts.

---

## 3. Start Canvas

> **Caution:** Keep **Demonstration mode** and **Normal practitioner mode** pointed at separate data directories.

### Option A — Demonstration mode (`Start-PUMA-Canvas-Demo.ps1`)

Use **Demonstration mode** to learn the interface or explore workflows in an isolated synthetic profile (`demo-data`, `[SIMULATION]` fixtures) where live ADB discovery and physical dispatch are blocked server-side (`HTTP 403`) and the toolbar displays **Device execution disabled**:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "C:\PUMA Canvas\Alpha\canvas\Start-PUMA-Canvas-Demo.ps1"
```

In this mode, Canvas:

- Opens `http://127.0.0.1:8643/`.
- Stores data under `<Destination>\demo-data`.
- Seeds isolated `[SIMULATION]` fixtures (`Synthetic Handset A [SIMULATION]`), a starter scenario, a blueprint book, and a completed synthetic run.
- Displays the amber **Device execution disabled** badge in the top toolbar.
- Rejects ADB discovery and physical dispatch server-side (`HTTP 403`).

### Option B — Normal practitioner mode (`Start-PUMA-Canvas.ps1`)

Use **Normal practitioner mode** for bench experiments and authorised handset workflows:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "C:\PUMA Canvas\Alpha\canvas\Start-PUMA-Canvas.ps1"
```

In this mode, Canvas:

- Opens `http://127.0.0.1:8642/`.
- Stores data under `<Destination>\native-data` (creates a fresh SQLite database on first start and preserves records across restarts).
- Enables authorised ADB discovery and physical execution while blocking mixed physical-and-synthetic workflows.

> **Note:** Both launchers accept `-Port <number>`, `-NoBrowser`, and `-DataDir <path>` for project-specific folders.

---

## 4. Complete a first synthetic run

Follow these steps in **Normal practitioner mode** to test authoring, execution, and export without touching a physical handset:

1. Select the **Devices** pill in the top-left corner, then select **+ Register offline device**.
2. Create a synthetic fixture (ensure synthetic fixture / virtual origin is selected) so no handset is accessed.
3. Open **Actions** in the right-hand shelf, select an application (for example, **Google Chrome** or **Android Settings**), and select an action to place it on the canvas.
4. Add a second action, then drag from the output port of the first card to the input port of the second (`on_success` or `always`).
5. Double-click an action card, edit its plain-English parameters, and select **Apply**.
6. Press `Ctrl+S` (or select **Save**) when the **Save •** indicator appears to save revision `r1`.
7. Select **Run** to execute the synthetic scenario.
8. Select **Runs** in the top toolbar to inspect the preserved scenario snapshot, record a practitioner review (**Confirmed**, **Rejected**, or **Unable to confirm**), export CSV / XLSX / JSONL / ZIP files, or duplicate the historical revision into a new draft.
