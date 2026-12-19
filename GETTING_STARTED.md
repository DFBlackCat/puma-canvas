# Getting Started with PUMA Canvas `0.5.0-beta.1`

Go from a fresh Windows x64 install to your first multi-step Android run and exported dataset in minutes.

## 1. Prerequisites

- **Windows x64** with **64-bit Python `3.12`** (`py -3.12`) and **Git for Windows**
- **Android SDK Platform-Tools (`adb`)** on `PATH` (run `adb devices` and confirm your phone shows `device`)
- **Appium** running on loopback when executing on a physical handset:
  ```powershell
  appium --address 127.0.0.1 --port 4723
  ```

## 2. Install and launch

From your extracted source folder, install `0.5.0-beta.1` into a new folder and start **Normal** mode:

```powershell
$dest = Join-Path $env:LOCALAPPDATA 'PumaCanvas-Beta05'
.\Install-PUMA-Canvas-Native.ps1 -Online -Destination $dest
powershell -NoProfile -File "$dest\canvas\Start-PUMA-Canvas.ps1" -Port 0
```

Keep the launcher window open. On first launch it builds the local action catalogue and prints an address such as `http://127.0.0.1:<port>/`. Pass `-NoBrowser` if you want to open the link yourself. Open **Settings → About & compatibility** to confirm **`0.5.0-beta.1 · Beta`**, or visit **`/help.html`** for the built-in offline Help guide.

For offline installation with a pre-staged NFI PUMA `7.1.0` Git bundle and wheelhouse, see [`docs/CANVAS_NATIVE_INSTALL.md`](docs/CANVAS_NATIVE_INSTALL.md).

## 3. Build and run your first scenario

1. Open **Phones** and click **Find connected phones**.
2. Drag actions or reusable blueprints from the left catalogue onto **Canvas**, or double-click empty space to quick-search.
3. Choose your handset using the inline phone dropdown directly inside each card. Switch to **Phone Lanes** or **Step Stack** at any time — all three views share the same execution order.
4. Click **Save**, then click **Run** to open **Review run**. Tick the confirmation listing your target phone(s), acknowledge any one-time app-version drift prompt if shown, and start the run.
5. Watch live spinners, elapsed timers, and colour-coded status borders. Click **Stop** whenever you want to halt a run. If a step runs past `60s`, click the floating **`?`** prompt to record a dismissed notification or stop the run.
6. After an interrupted exit, check the phone and click **Phone checked — clear hold** in **Phones** before starting your next run.
7. Open **Inspect run** or **Run records → Export** to download beautified **Excel (`.xlsx`)**, **CSV (`.csv`)**, **JSONL**, **Manifest (`.json`)**, or a complete **`.zip`** package with `OPEN-FIRST.html` and `SHA256SUMS.txt`. Exports default to **UK `Europe/London`** day-first timestamps and let you pick any of 419 offline IANA timezones.

## 4. Try Canvas without a phone (Demo mode)

Run `Start-PUMA-Canvas-Demo.ps1 -Port 0` to explore the workspace, author plans, rehearse sample fixtures, and inspect formatted exports without connecting a handset or starting Appium.
