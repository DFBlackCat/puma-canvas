# Troubleshooting

Use this reference to resolve common installation, startup, safeguard, and hardware issues in PUMA Canvas (`0.1.0-alpha.1`).

---

## 1. Installation errors

### `Installer command failed` during Python check (`py -3.12`)

- **Cause:** 64-bit CPython `3.12` is not installed, or the Windows Python Launcher (`py`) cannot find it.
- **Action:**
  1. Install official 64-bit Python `3.12` from `python.org` with the `py` launcher enabled.
  2. Run this verification command in PowerShell:
     ```powershell
     py -3.12 -c "import platform, struct, sys; assert platform.system()=='Windows' and platform.machine().upper()=='AMD64' and struct.calcsize('P')==8 and sys.version_info[:2]==(3,12)"
     ```

### `The supplied PUMA source ... does not match the verified NFI PUMA 7.1.0 release pin`

- **Cause:** The `-PumaBundle` file (or `-Online` clone) does not resolve tag `7.1.0` to commit `2692ddc896c624d12ea8f8c877948992375cb877` and tree `8336f526e5e216a666745e0f697bad457e2009ef`.
- **Action:** Rebuild the Git bundle from a clean upstream NFI PUMA clone at tag `7.1.0`, or re-run the installer with `-Online` using direct HTTPS access to GitHub.

### `Choose a new installation directory`

- **Cause:** `Install-PUMA-Canvas-Native.ps1` blocks installation into an existing folder to protect prior installations and evidence.
- **Action:** Pass a new destination path that does not yet exist (for example, `"C:\PUMA Canvas\Alpha-01"`).

---

## 2. Startup and runtime mode errors

### Live ADB discovery or `Run` returns `HTTP 403`

- **Cause:** Canvas is running in **Demonstration mode** (`Start-PUMA-Canvas-Demo.ps1`, or `Start-PUMA-Canvas-Native.ps1` without `-Live`).
- **Action:** Close Demonstration mode and launch **Normal practitioner mode** with `Start-PUMA-Canvas.ps1`.

### `Choose an empty data directory for a fresh native installation` or `belongs to a different Native pin`

- **Cause:** `-DataDir` points to a non-empty folder that lacks a matching `.canvas-native-profile.json` pin.
- **Action:** Point `-DataDir` (`--data-dir`) to a fresh folder (`native-data` for Normal mode, `demo-data` for Demonstration mode). Do not copy development SQLite databases into a pinned Native profile without explicit migration review.

### Port `8642` or `8643` already in use (`WinError 10048`)

- **Cause:** Another process is already listening on the default loopback port.
- **Action:** Pass an unused loopback port with `-Port` (for example, `-Port 8650`) to `Start-PUMA-Canvas.ps1` or `Start-PUMA-Canvas-Demo.ps1`.

---

## 3. Execution, safeguard, and hardware errors

### `Blocked: mixed physical and synthetic devices are not permitted in one workflow`

- **Cause:** The scenario assigns some steps to physical handsets and other steps to `[SIMULATION]` fixtures.
- **Action:** Reassign every step and blueprint role so the scenario targets either physical handsets only or synthetic fixtures only.

### `No online Appium session` or ADB device remains `offline`

- **Action (Normal practitioner mode):**
  1. Confirm USB debugging authorisation on the handset and verify that `adb devices` reports `device` (not `unauthorized` or `offline`).
  2. Start Appium on loopback before running a scenario:
     ```powershell
     appium --address 127.0.0.1 --port 4723
     ```
  3. Open the **Devices** popover in Canvas and select **Discover devices**.

### Export fails with `HTTP 400` (`Provide a non-empty run_ids list`)

- **Cause:** The export request contained no selected execution IDs. Canvas rejects empty selections so unrelated runs are never exported silently.
- **Action:** Select a specific run in **Runs** or **Inspect run**, then select **Export**.

### App version drift blocked on an updated handset

- **Cause:** The installed package version on the handset differs from the version pinned in NFI PUMA `7.1.0`.
- **Action:** Either confirm exploratory execution under **Step** / **Run** (if appropriate for your investigation; this does not mark the version pinned-verified) or review compatibility under **Actions** → **Manage** → **Version & Regression**.
