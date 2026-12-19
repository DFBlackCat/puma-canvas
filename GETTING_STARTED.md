# Getting Started with PUMA Canvas `0.5.0-beta.1`

**Functional Beta · Windows x64 + Android · dedicated test devices and invented test data only**

## 1. Prerequisites
- **Windows x64** with **64-bit Python `3.12`** (`py -3.12`) and **Git for Windows**
- **Android SDK Platform-Tools (`adb`)** on `PATH` (check with `adb devices` showing `device`, not `unauthorized` or `offline`)
- **Appium** running on loopback when executing on a physical handset:
  ```powershell
  appium --address 127.0.0.1 --port 4723
  ```

## 2. Install & Launch (Normal mode)

If `0.5.0-beta.1` is not installed yet, run from your extracted source folder into a **new** destination folder:

```powershell
$dest = Join-Path $env:LOCALAPPDATA 'PumaCanvas-Beta05'
.\Install-PUMA-Canvas-Native.ps1 -Online -Destination $dest
powershell -NoProfile -File "$dest\canvas\Start-PUMA-Canvas.ps1" -Port 0
```

Keep the launcher window open. On a cold launch it prepares the local action catalogue before printing the `http://127.0.0.1:<port>/` address. `-Port 0` asks Windows for a free loopback port; add `-NoBrowser` if you prefer to open the URL yourself. Confirm **`0.5.0-beta.1 · Beta`** in **Settings → About & compatibility** (or open `/help.html` for the built-in offline Help guide).

For offline/air-gapped installation using a pre-staged NFI PUMA `7.1.0` Git bundle and wheelhouse, see [`docs/CANVAS_NATIVE_INSTALL.md`](docs/CANVAS_NATIVE_INSTALL.md).

## 3. Your first Android run (Quick Run)

1. Open **Phones** and click **Find connected phones** (requires `adb` on `PATH`).
2. Drag actions or reusable blueprints from the left catalogue onto **Canvas** (or double-click empty space to quick-search).
3. Use the inline phone dropdown right inside each card to assign your test handset (or switch to **Phone Lanes** / **Step Stack** — all three views share the exact same execution stage order).
4. Click **Save**, then **Run** (`Review run`). Confirm the **`TEST DEVICE ONLY`** checkbox listing your target phone(s), acknowledge any one-time app-version drift warning if applicable, and start the run.
5. Watch live spinners, elapsed timers, and traffic-light borders. Use **Stop** at any time to halt safely. If an action takes longer than `60s`, a floating **`?`** prompt lets you log a dismissed prompt/notification note or stop the run.
6. After an unclean exit, inspect the phone first and use **Phone checked — clear hold** before starting another run.
7. Open **Inspect run** or **Run records → Export** to download beautified **Excel (`.xlsx`)**, **CSV (`.csv`)**, **JSONL**, **Manifest (`.json`)**, or a complete **`.zip`** evidence package with `OPEN-FIRST.html` and `SHA256SUMS.txt` (defaulting to **UK `Europe/London`** day-first timestamps, changeable to any of 419 offline IANA timezones).

## 4. Optional zero-phone software rehearsal (Demo mode)

Use `Start-PUMA-Canvas-Demo.ps1 -Port 0` only for isolated software/export regression exercises using synthetic fixtures. Demo mode never touches ADB, Appium, or physical devices and cannot be used as physical handset evidence.
