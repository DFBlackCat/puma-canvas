# Troubleshooting

Find quick fixes for common installation, startup, connection, and execution issues in **PUMA Canvas `0.5.0-beta.1`**.

---

## 1. Installation errors

### `Installer command failed` during Python check (`py -3.12`)

- **Cause:** 64-bit CPython `3.12` is missing, or the Windows Python Launcher (`py`) cannot find it.
- **Fix:**
  1. Install official 64-bit Python `3.12` from `python.org` with the `py` launcher enabled.
  2. Confirm the architecture and version in PowerShell:
     ```powershell
     py -3.12 -c "import platform, struct, sys; assert platform.system()=='Windows' and platform.machine().upper()=='AMD64' and struct.calcsize('P')==8 and sys.version_info[:2]==(3,12)"
     ```

### `The supplied PUMA source ... does not match the verified NFI PUMA 7.1.0 release pin`

- **Cause:** The `-PumaBundle` file or `-Online` clone does not resolve tag `7.1.0` to commit `2692ddc896c624d12ea8f8c877948992375cb877` and tree `8336f526e5e216a666745e0f697bad457e2009ef`.
- **Fix:** Rebuild the Git bundle from a clean upstream NFI PUMA clone at tag `7.1.0`, or re-run the installer with `-Online`.

### `Choose a new installation directory`

- **Cause:** `Install-PUMA-Canvas-Native.ps1` always installs into a new folder so earlier builds and datasets stay untouched.
- **Fix:** Supply a destination path that does not exist yet (for example, `Join-Path $env:LOCALAPPDATA 'PumaCanvas-Beta05'`).

---

## 2. Startup and mode errors

### Live ADB discovery or **Run** returns `HTTP 403`

- **Cause:** Canvas is running in **Demo mode** (`Start-PUMA-Canvas-Demo.ps1`, or `Start-PUMA-Canvas-Native.ps1` without `-Live`), which disables device access.
- **Fix:** Start **Normal mode** with `Start-PUMA-Canvas.ps1 -Port 0` to connect Android handsets.

### `Choose an empty data directory for a fresh native installation` or `belongs to a different Native pin`

- **Cause:** `-DataDir` points to a non-empty folder without a matching `.canvas-native-profile.json` pin.
- **Fix:** Point `-DataDir` (`--data-dir`) to a fresh empty folder (`demo-data` for Demo mode).

### Local port already in use (`WinError 10048`)

- **Cause:** Another process is already listening on the requested port.
- **Fix:** Re-run the launcher with `-Port 0` so Windows picks an open loopback port, then open the printed URL.
- **If Windows reports “operating system denied the bind”:** The port range may be reserved by host policy; `-Port 0` selects a free port outside reserved ranges.

---

## 3. Phone connection and execution errors

### `Blocked: mixed physical and synthetic devices are not permitted in one workflow`

- **Cause:** Some steps target physical Android phones while others target `[SIMULATION]` fixtures.
- **Fix:** Reassign all steps and blueprint roles so the scenario uses either physical phones or synthetic fixtures.

### `ADB was not found on PATH` during phone scan

- **Cause:** `adb.exe` (Android SDK Platform-Tools) is missing from the Windows `PATH` used by the launcher terminal.
- **Fix:** Install Android SDK Platform-Tools, add the `platform-tools` folder to Windows `PATH`, open a fresh terminal, restart Canvas, and confirm `adb devices` shows `device`. Step-by-step screenshots and commands are in `/help.html`.

### Handset shows a hold after an interrupted run

- **Cause:** Canvas pauses future runs on a phone after an unclean exit so you do not blindly repeat a step that already fired.
- **Fix:** Check the handset screen, then click **Phone checked — clear hold** in **Phones** (available whenever no run is active).

### `No online Appium session` or ADB device remains `offline`

- **Fix:**
  1. Accept the USB debugging prompt on the phone and confirm `adb devices` shows `device` (not `unauthorized` or `offline`).
  2. Start Appium on loopback:
     ```powershell
     appium --address 127.0.0.1 --port 4723
     ```
  3. Click **Phones → Find connected phones** inside Canvas (see `/help.html` for full setup details).

### Export fails with `HTTP 400` (`Provide a non-empty run_ids list`)

- **Cause:** No runs were selected when calling export.
- **Fix:** Select at least one run in **Run records** or open **Inspect run**, then click **Export**.

### App version differs from PUMA's pin

- **Cause:** The installed app version on the phone differs from the version pinned in NFI PUMA `7.1.0`.
- **Fix:** Click the one-time confirmation in **Review run** to continue with the installed version (Canvas records the actual version in your run output), or open **Actions → Manage → Version & Regression** to review version settings.
