# Getting Started with PUMA Canvas

This guide walks a new practitioner through cold-start installation on Windows (x64), starting Canvas in **Demonstration** or **Normal practitioner** mode, and completing a first synthetic experiment without touching an existing development environment.

---

## 1. Prerequisites

Before installing, verify the host machine has:

1. **Windows 10 or Windows 11 (x64)**
2. **Python 3.12 (64-bit):** confirm in PowerShell:
   ```powershell
   py -3.12 -c "import platform, struct, sys; print(platform.machine(), struct.calcsize('P')*8, sys.version.split()[0])"
   ```
   Expected output starts with `AMD64 64 3.12.`.
3. **Git for Windows:** confirm `git --version` succeeds.
4. *(For physical Android runs in Normal mode only)* **Android SDK Platform-Tools** (`adb devices`) and **Appium** (`appium --address 127.0.0.1 --port 4723`).

### Tested Platform Scope

- **Android:** Physical-device execution tested on a Motorola Moto G32 running Android 13. Wider device and application compatibility has not been established.
- **iOS:** Action catalogue included. Physical-device execution has not been tested for this release.

---

## 2. Install Canvas & Verified NFI PUMA `7.1.0`

Pick an **empty / non-existent** destination directory (spaces are supported, e.g. `C:\PUMA Canvas\Alpha`).

### Option A — Offline Installation (Recommended Air-Gapped / Controlled Bench Setup)

Requires the Canvas recipient ZIP archive, the NFI PUMA `7.1.0` Git bundle, and the hash-checked wheelhouse directory:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-PUMA-Canvas-Native.ps1 `
  -CanvasArchive .\PUMA-Canvas-0.1.0-alpha.0-recipient.zip `
  -PumaBundle .\puma-public-complete-7.1.0.bundle `
  -Wheelhouse .\wheelhouse `
  -Destination "C:\PUMA Canvas\Alpha"
```

### Option B — Online Installation (Direct Archive or Extracted Folder)

Clones official NFI PUMA at tag `7.1.0`, verifies commit `2692ddc896c624d12ea8f8c877948992375cb877`, and installs only binary hash-matched PyPI wheels into an isolated virtual environment (`<Destination>\puma\.venv`):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-PUMA-Canvas-Native.ps1 `
  -CanvasArchive .\PUMA-Canvas-0.1.0-alpha.0-recipient.zip `
  -Online `
  -Destination "C:\PUMA Canvas\Alpha"
```

The installer verifies `pip check`, generates `<Destination>\docs\puma_app_capabilities.json` from the official `7.1.0` source tree, writes `<Destination>\install-evidence.json`, and prints the exact paths to your two launchers.

---

## 3. Choose Your Startup Mode

### A. Demonstration Mode (`Start-PUMA-Canvas-Demo.ps1`)

Start here if you want to learn Canvas safely or verify UI workflows with zero risk of physical handset interaction:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "C:\PUMA Canvas\Alpha\canvas\Start-PUMA-Canvas-Demo.ps1"
```

- Opens `http://127.0.0.1:8643/`
- Stores data separately under `<Destination>\demo-data`
- Pre-populates isolated `[SIMULATION]` fixtures (`Synthetic Handset A [SIMULATION]`), a starter scenario, a blueprint book, and a completed synthetic run ready for review
- Displays the amber **`Device execution disabled`** badge in the toolbar
- Blocks ADB discovery and live/compatibility dispatch server-side (`HTTP 403`)

### B. Normal Practitioner Mode (`Start-PUMA-Canvas.ps1`)

Use this for day-to-day bench research and authorised testbench workflows:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "C:\PUMA Canvas\Alpha\canvas\Start-PUMA-Canvas.ps1"
```

- Opens `http://127.0.0.1:8642/`
- Uses `<Destination>\native-data` (initialises a fresh empty SQLite database on first start and preserves scenarios, profiles, runs, and evidence across restarts)
- Enables authorised ADB device discovery and execution while keeping synthetic fixtures isolated from physical devices (mixed physical + synthetic workflows are blocked)

> Both launchers accept `-Port <number>` and `-NoBrowser`, plus `-DataDir <path>` for separate project folders. Keep `Demo` and `Normal` pointed at separate data directories.

---

## 4. First Experiment Walkthrough (Safe Synthetic Fixture)

In **Normal practitioner mode**:

1. Click the **Devices** pill -> `+ Register offline device` -> create a synthetic fixture (ensure synthetic fixture / virtual origin is selected) so no handset is touched.
2. Select **Actions** in the right-hand shelf, choose an app (e.g. **Google Chrome** or **Android Settings**), and click an action to drop it onto the canvas.
3. Add a second action and wire the output port of the first card to the input port of the second (`on_success` / `always`).
4. Double-click an action card to edit parameters in plain English sentences and click **Apply**. Notice the **`Save •`** dirty indicator if edits have not yet been saved; press `Ctrl+S` (or click **Save**) to persist your revision (`r1`).
5. Click **Runs** (top toolbar) after any execution to reopen its preserved scenario snapshot, inspect artefacts, complete practitioner review (`Confirmed` / `Rejected` / `Unable to confirm`), export `.csv` / `.xlsx` / `.jsonl` / `.zip`, or duplicate the historical scenario into a new editable draft.
