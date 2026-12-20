# Getting Started with PUMA Canvas `0.6.0-beta.2`

Go from a fresh Windows x64 install to your first multi-step Android run, Journal review, and exported dataset in minutes.

## 1. Prerequisites

- **Windows x64** with **64-bit Python `3.12`** (`py -3.12`) and **Git for Windows**
- **Android SDK Platform-Tools (`adb`)** on `PATH` (run `adb devices` and confirm your phone shows `device`)
- **Appium** running on loopback when executing on a physical phone:
  ```powershell
  appium --address 127.0.0.1 --port 4723
  ```

## 2. Install and launch

From your extracted source folder, install `0.6.0-beta.2` into a new empty folder and start **Normal** mode:

```powershell
$dest = Join-Path $env:LOCALAPPDATA 'PumaCanvas-Beta062'
.\Install-PUMA-Canvas-Native.ps1 -Online -Destination $dest
powershell -NoProfile -File "$dest\canvas\Start-PUMA-Canvas.ps1" -Port 0
```

Keep the launcher window open. On first launch it builds the local action catalogue and prints an address such as `http://127.0.0.1:<port>/`. Pass `-NoBrowser` if you want to open the link yourself. Check **Settings → About & compatibility** to confirm **`0.6.0-beta.2 · Beta`**, or open **`/help.html`** for the built-in offline Help guide.

For offline installation with a pre-staged NFI PUMA `7.1.0` Git bundle and wheelhouse, see [`docs/CANVAS_NATIVE_INSTALL.md`](docs/CANVAS_NATIVE_INSTALL.md).

## 3. Build, run, and review your first scenario

1. Open **Phones** and click **Find connected phones** (give each handset a friendly alias so identical models are easy to tell apart).
2. In **Build**, drag actions or reusable blueprints from the left panel onto **Canvas**, or double-click empty space to quick-search.
3. For a multi-phone blueprint such as **Two-phone multi-app workflow (18 stages)**, click the card and choose **Auto-assign connected phones**. Switch to **Phone Lanes** or **Step Stack** at any time — every step expands into its real execution stage.
4. Click **Save**, then click **Run** to open **Review run**. Canvas refreshes connected phones automatically. Tick the confirmation for your target phone(s), acknowledge any one-time app-version drift prompt if shown, and start the run.
5. Watch live spinners, elapsed timers, and colour-coded borders. Use the mouse wheel to scroll across **Phone Lanes** horizontally without losing your place during live updates. Click **Stop** whenever you want to pause early.
6. Switch to **Journal** to scan results in **Clean** view. Hover any evidence chip for an instant preview, click it to open **Split View** or **Full View**, and type notes or pick a verdict — changes save automatically as you work.
7. Click **Export** in **Journal** to bundle one or more phones or runs into **Excel (`.xlsx`)**, **CSV (`.csv`)**, **HTML dossier**, **CASE/UCO JSON-LD**, or a complete **`.zip`** package with `OPEN-FIRST.html` and `SHA256SUMS.txt`. Exports default to **UK `Europe/London`** day-first timestamps and let you choose any of 419 offline IANA timezones.

## 4. Try Canvas without a phone (Demo mode)

Run `Start-PUMA-Canvas-Demo.ps1 -Port 0` to explore **Build** and **Journal**, rehearse sample fixtures, and inspect formatted exports without connecting a phone or starting Appium.
