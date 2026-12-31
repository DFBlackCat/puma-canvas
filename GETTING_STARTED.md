# Getting started with PUMA Canvas

This guide takes you from a clean Windows x64 installation of PUMA Canvas `0.9.0-rc.5` to your first visual scenario, Android execution, Journal review, and exported package.

## Prerequisites

- Windows x64 with 64-bit CPython `3.12` (`py -3.12`) and Git for Windows on `PATH`
- Android SDK Platform-Tools (`adb`) on `PATH` with the target handset listed as `device` in `adb devices`
- Appium running on loopback when executing on a phone or emulator:

  ```powershell
  appium --address 127.0.0.1 --port 4723
  ```

For offline or air-gapped installation, follow [Native Windows installation](docs/CANVAS_NATIVE_INSTALL.md).

## 1. Installing and launching

From the extracted PUMA Canvas source folder, install into a new empty directory and launch **Normal** mode:

```powershell
$dest = Join-Path $env:LOCALAPPDATA 'PumaCanvas-0.9.0-rc.5'
.\Install-PUMA-Canvas-Native.ps1 -Online -Destination $dest
powershell -NoProfile -File "$dest\canvas\Start-PUMA-Canvas.ps1" -Port 0
```

Keep the launcher window open and open the printed loopback URL (for example `http://127.0.0.1:<port>/`). Pass `-NoBrowser` if you prefer to open the URL manually. To verify the installed version, open **Settings** > **Runtime & about**. For the built-in offline reference, open `/help.html` from the **Help** link in the top bar.

## 2. Running in Demo mode without a handset

To explore **Home**, **Library**, **Build**, **Journal**, and **Device Manager** with synthetic fixtures and no connected handset or Appium server, run:

```powershell
powershell -NoProfile -File "$dest\canvas\Start-PUMA-Canvas-Demo.ps1" -Port 0
```

Demo mode uses an isolated `demo-data` database and blocks ADB discovery, APK installation, provisioning, and live device dispatch server-side (`HTTP 403`).

## 3. Building, executing, and reviewing your first scenario

1. In the bottom workspace switcher, open **Device Manager**. Select **Refresh** to discover connected Android devices (or open **Virtual phones** to manage Android Virtual Devices). Assign a readable alias so similar models remain distinct.
2. Open **Library** to browse saved scenarios, reusable blueprints, and **Datasets & Packs**. To create synthetic offline data, select **Generate**, choose a preset (**Two-person chat**, **Web & media pack**, or **Quick smoke pack**), and generate a reproducible seeded pack.
3. Open **Build**. From the left inventory panel, drag actions from the **Actions** tab or a blueprint from the **Blueprints** tab onto **Canvas** (or double-click empty space to open quick search).
4. For a multi-phone blueprint such as **Two-phone multi-app workflow (18 stages)**, select the card and select **Auto-assign connected phones**. Switch between **Canvas**, **Step stack**, and **Phone lanes** from the top view switcher.
5. Select **Save** (or press **Ctrl**+**S**), then select **Run** to open **Review run**. Confirm the target device (and acknowledge any one-time app-version drift prompt if shown), then start the run.
6. Monitor progress via the live execution overlay, elapsed timers, and status borders. Select **Stop** at any time to request cancellation. If a run stops or requires review, select **View failure & logs** to jump directly to the corresponding **Journal** entry.
7. Open **Journal**. Inspect rows in **Clean** view, point to an evidence chip for a quick preview, or select it to open the inline **Lightbox** / **Split view** with `.gtl` log rendering and SHA-256 verification. Record notes and select a practitioner verdict (**Confirmed**, **Partial**, **Failed**, or **Unable**); edits save automatically.
8. Select **Export** in **Journal** to export filtered, selected, page, session, run, or all-phone records as **Excel (`.xlsx`)**, **CSV (`.csv`)**, **JSONL (`.jsonl`)**, **Manifest (`.json`)**, **GTD Dossier (`.html`)**, **CASE / UCO Provenance (`.jsonld`)**, or a **Full package (`.zip`)** containing `OPEN-FIRST.html` and `SHA256SUMS.txt`.

## Next steps

- Review all five workspaces in the [User guide](USER_GUIDE.md).
- Compare native `pumapy==7.1.0` capabilities against Canvas in [Practitioner parity summary](docs/parity/PRACTITIONER_PARITY_SUMMARY.md).
- Configure strict bench profiles, environment variables, or offline maps in [Installation and configuration](docs/installation-and-configuration.md).
- Verify exported packages offline with `py -3.12 .\check_package.py <package.zip>`.
