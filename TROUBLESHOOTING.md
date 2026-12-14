# Troubleshooting

## 1. Installation Checks

### `Installer command failed` during Python check (`py -3.12`)
- **Cause:** Windows 64-bit CPython `3.12` is not installed or the Python Launcher (`py`) cannot locate `3.12`.
- **Resolution:** Install official 64-bit Python 3.12 from `python.org` (include the `py` launcher) and verify:
  ```powershell
  py -3.12 -c "import platform, struct, sys; assert platform.system()=='Windows' and platform.machine().upper()=='AMD64' and struct.calcsize('P')==8 and sys.version_info[:2]==(3,12)"
  ```

### `The supplied PUMA source ... does not match the verified NFI PUMA 7.1.0 release pin`
- **Cause:** The supplied `-PumaBundle` (or `-Online` clone) does not resolve tag `7.1.0` to commit `2692ddc896c624d12ea8f8c877948992375cb877` / tree `8336f526e5e216a666745e0f697bad457e2009ef`.
- **Resolution:** Recreate the Git bundle from a clean upstream NFI PUMA clone at tag `7.1.0`, or use `-Online` with direct HTTPS access to GitHub.

### `Choose a new installation directory`
- **Cause:** `Install-PUMA-Canvas-Native.ps1` refuses to overwrite an existing destination folder to protect existing installations and evidence.
- **Resolution:** Supply a fresh destination path (for example `"C:\PUMA Canvas\Alpha-01"`).

---

## 2. Startup & Runtime Mode Issues

### Live ADB discovery or `Run` returns `HTTP 403` / disabled toast
- **Cause:** You started **Demonstration mode** (`Start-PUMA-Canvas-Demo.ps1` or `Start-PUMA-Canvas-Native.ps1` without `-Live`).
- **Resolution:** Launch Normal practitioner mode with `Start-PUMA-Canvas.ps1`.

### `Choose an empty data directory for a fresh native installation` or `belongs to a different Native pin`
- **Cause:** `-DataDir` points to a non-empty folder without a matching `.canvas-native-profile.json` pin.
- **Resolution:** Point `--data-dir` / `-DataDir` to a fresh directory (`native-data` for Normal mode, `demo-data` for Demo mode). Never mix old development SQLite databases into a pinned Native profile without explicit migration review.

### Port `8642` or `8643` already in use (`WinError 10048`)
- **Resolution:** Pass `-Port 8650` (or another unused loopback port) to `Start-PUMA-Canvas.ps1` or `Start-PUMA-Canvas-Demo.ps1`.

---

## 3. Execution, Safeguard & Hardware Errors

### `Blocked: mixed physical and synthetic devices are not permitted in one workflow`
- **Cause:** One scenario assigns some actions to physical handsets and others to `[SIMULATION]` synthetic fixtures.
- **Resolution:** Assign all actions and target/blueprint roles either to physical handsets or to synthetic fixtures.

### `No online Appium session` / ADB device stays `offline`
- **Resolution (Normal mode):**
  1. Confirm USB debugging authorisation on the handset and verify `adb devices` lists `device` (not `unauthorized` or `offline`).
  2. Start Appium on loopback (`appium --address 127.0.0.1 --port 4723`) before clicking `Run`.
  3. Re-scan devices in the **Devices** popover (`Discover devices`).

### Export fails with `HTTP 400` (`Provide a non-empty run_ids list`)
- **Cause:** An export request was submitted with an empty or invalid selection.
- **Resolution:** Select an explicit run from **Runs** or **Inspect run** before clicking **Export** (Canvas intentionally blocks empty selections so unrelated executions are never exported silently).

### Version drift blocked on an updated handset app
- **Resolution:** Either use **Step** / **Run** exploratory confirmation (if appropriate for investigation; does not mark the version pinned-verified) or verify compatibility in **Applications -> Manage -> Version & Regression**.
