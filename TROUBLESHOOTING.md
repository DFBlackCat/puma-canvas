# Troubleshooting

Find quick fixes for common installation, startup, connection, and runtime issues in **PUMA Canvas `0.6.0-beta.2`**.

---

## 1. Installation errors

### `Installer command failed` during Python check (`py -3.12`)
- **Cause:** 64-bit CPython `3.12` is missing, or the Windows Python Launcher (`py`) cannot find it.
- **Fix:** Install official 64-bit Python `3.12` from `python.org` with the `py` launcher enabled, then confirm in PowerShell:
  ```powershell
  py -3.12 -c "import platform, struct, sys; assert platform.system()=='Windows' and platform.machine().upper()=='AMD64' and struct.calcsize('P')==8 and sys.version_info[:2]==(3,12)"
  ```

### `The supplied PUMA source ... does not match the verified NFI PUMA 7.1.0 release pin`
- **Cause:** The `-PumaBundle` file or `-Online` clone does not resolve tag `7.1.0` to commit `2692ddc896c624d12ea8f8c877948992375cb877` and tree `8336f526e5e216a666745e0f697bad457e2009ef`.
- **Fix:** Rebuild the Git bundle from a clean upstream NFI PUMA clone at tag `7.1.0`, or re-run the installer with `-Online`.

### `Choose a new installation directory`
- **Cause:** `Install-PUMA-Canvas-Native.ps1` always installs into a fresh empty folder so earlier builds and histories stay untouched.
- **Fix:** Supply a destination path that does not exist yet (for example, `Join-Path $env:LOCALAPPDATA 'PumaCanvas-Beta062'`).

---

## 2. Startup and mode errors

### Live ADB discovery or **Run** returns `HTTP 403`
- **Cause:** Canvas is running in **Demo mode** (`Start-PUMA-Canvas-Demo.ps1`), which disables device access.
- **Fix:** Start **Normal mode** with `Start-PUMA-Canvas.ps1 -Port 0` to connect Android handsets.

### `Choose an empty data directory` or profile pin mismatch
- **Cause:** `-DataDir` points to an earlier build's database or a non-empty folder.
- **Fix:** Point `-DataDir` to a fresh empty folder for the new build. Your older build and its data directory stay intact so you can open them side by side.

### Local port already in use (`WinError 10048`)
- **Cause:** Another process is already listening on that port.
- **Fix:** Re-run the launcher with `-Port 0` so Windows picks an open loopback port, then open the printed URL.

---

## 3. Phone connection and execution issues

### `ADB was not found on PATH`
- **Cause:** `adb.exe` (Android SDK Platform-Tools) is missing from Windows `PATH`.
- **Fix:** Install Android SDK Platform-Tools, add the `platform-tools` folder to `PATH`, open a fresh terminal, restart Canvas, and confirm `adb devices` shows `device`.

### `No online Appium session` or ADB device shows `offline` / `unauthorized`
- **Fix:**
  1. Accept the USB debugging prompt on the phone and confirm `adb devices` shows `device`.
  2. Start Appium on loopback:
     ```powershell
     appium --address 127.0.0.1 --port 4723
     ```
  3. Click **Run** (Quick Run rescans connected phones automatically) or **Phones → Find connected phones**.

### Teardown notice after an interrupted run
- **Standard Quick Run:** A normal action failure no longer locks your phone. If Appium ever fails to close cleanly, Canvas shows a plain-English notice pointing straight to the action so you can check the phone is idle and continue.
- **Strict bench profile (`-ReviewedBenchProfileSha256`):** Strict profiles keep pause-until-reviewed behaviour active; clear after checking the handset via **Phone checked — clear hold** in **Phones**.

### `Unknown state, cannot recover` on an app screen
- **Cause:** The app opened on a screen outside PUMA's modelled `StateGraph` (for example, a profile page).
- **Fix:** Quick Run automatically performs one logged restart of that app in Phase 1 before the action begins (`app_restarted_pre_activity`). If you are running a strict bench profile, tap Back to the app's main screen before starting the step.

### Google Maps `Bicycling mode` fails on a UK English (`en-GB`) phone
- **Cause:** Upstream NFI PUMA `7.1.0` looks for `"Bicycling mode"`, while `en-GB` Google Maps labels the tab `"Cycling mode"` (tracked upstream in [PR #362](https://github.com/NetherlandsForensicInstitute/puma/pull/362)).
- **Fix:** Set the handset language to **English (United States)** or skip the cycling-directions step until NFI merges PR `#362` and Canvas updates its pin.

### App version differs from PUMA's pin
- **Cause:** The installed app version on your phone differs from NFI PUMA `7.1.0`'s pin.
- **Fix:** Tick the one-time confirmation in **Review run** to continue with the installed version (Canvas records the actual version in **Journal** and exports). When you update an app or OS while connected, confirm the update date when prompted in **Phones**.

### Export fails with `HTTP 400`
- **Cause:** No runs or phones were selected before clicking export.
- **Fix:** Select at least one entry, phone, or run inside **Journal → Export**.
