# Installation, isolation, and rollback (`0.6.0-beta.2` on Windows)

**Quick start:** [Getting started](../GETTING_STARTED.md). PUMA Canvas ships as editable source installed into an isolated Python `3.12` virtual environment on Windows x64. Always pick a fresh destination folder so earlier builds and datasets stay untouched.

## Check your downloaded archive (optional)

If you have an expected SHA-256 hash for the ZIP and its `.manifest.json`, pass them to `Install-PUMA-Canvas-Native.ps1` so the installer checks both digests before unpacking and records them in `install-evidence.json`:

```powershell
$downloads = 'C:\Path\To\Canvas Downloads'
$staging = 'C:\Path\To\Extracted Canvas'
$root = Join-Path $env:LOCALAPPDATA 'PumaCanvas-Beta062'
$archive = Join-Path $downloads 'PUMA-Canvas-0.6.0-beta.2-Source-<commit>.zip'
$manifest = "$archive.manifest.json"
$installer = Join-Path $staging 'Install-PUMA-Canvas-Native.ps1'
$expected = Read-Host 'Paste the archive SHA-256'
$expectedManifest = Read-Host 'Paste the source manifest SHA-256'
& $installer -CanvasArchive $archive -CanvasArchiveSha256 $expected `
  -SourceManifest $manifest -SourceManifestSha256 $expectedManifest `
  -Online -Destination $root
```

The installer stops immediately if a digest mismatches or if the destination folder already exists.

## Dry-run an install with `-ReviewOnly`

Add `-ReviewOnly` to either the `-Online` command above or the offline command below to check the destination path and archive digests without writing files or creating a virtual environment. When you are happy with the output, re-run without `-ReviewOnly`.

## Install offline (air-gapped)

With a complete NFI PUMA `7.1.0` Git bundle (not shallow) and a pre-staged folder of 33 SHA-256-pinned Windows wheels, pass `-PumaBundle` and `-Wheelhouse` instead of `-Online`:

```powershell
$bundle = Join-Path $downloads 'puma-7.1.0-full.bundle'
$wheels = Join-Path $downloads 'wheelhouse'
& $installer -CanvasArchive $archive -CanvasArchiveSha256 $expected `
  -SourceManifest $manifest -SourceManifestSha256 $expectedManifest `
  -PumaBundle $bundle -Wheelhouse $wheels -Destination $root
```

## What the installer checks

The installer requires **Git for Windows** and **64-bit CPython `3.12`** (`py -3.12`). It checks that [NFI PUMA `7.1.0`](https://github.com/NetherlandsForensicInstitute/puma/tree/2692ddc896c624d12ea8f8c877948992375cb877) matches commit `2692ddc896c624d12ea8f8c877948992375cb877` and tree `8336f526e5e216a666745e0f697bad457e2009ef`, creates an isolated `.venv`, installs hash-checked binary wheels from `requirements-canvas-native-win-amd64-py312.lock`, runs `pip check`, and builds `docs\puma_app_capabilities.json` inside the install root.

| Mode | Installed launcher | Default URL and data folder |
| --- | --- | --- |
| **Normal** (Android live) | `canvas\Start-PUMA-Canvas.ps1` | `http://127.0.0.1:8642/` · `native-data` (override with `-DataDir`) |
| **Demo** (no phone) | `canvas\Start-PUMA-Canvas-Demo.ps1` | `http://127.0.0.1:8643/` · `demo-data` |

Both launchers accept `-Port 0` so Windows chooses an open loopback port automatically. Always open the URL printed by the running launcher window.

## Platform notes

- **Windows x64 + Android:** Runs live over USB or Wireless ADB and loopback Appium (`127.0.0.1:4723`) via Quick Run (optional strict bench profiles are also supported via `-ReviewedBenchProfileSha256`).
- **iOS:** Physical iOS execution requires macOS, Xcode, and WebDriverAgent and is unavailable on Windows.
- **App-version drift:** When an app installed on your phone differs from NFI PUMA `7.1.0`'s pin, Canvas highlights the difference and lets you confirm a one-time run with the installed version.

## Side-by-side installs and rollback

Each version lives in its own folder with its own `.venv` and data directory, making side-by-side testing and rollback simple:

1. Install the new version into a **new empty folder**.
2. Inspect the install receipt (and note its **receipt SHA-256** if you want to compare later):
   ```powershell
   .\Review-PUMA-Canvas-Install.ps1 -Installation 'C:\Canvas\Staged' -Mode Normal
   ```
3. Re-check a receipt later with `-ExpectedReceiptSha256`:
   ```powershell
   .\Review-PUMA-Canvas-Install.ps1 -Installation 'C:\Canvas\Staged' -Mode Normal -ExpectedReceiptSha256 '<receipt-sha256>'
   ```
4. Launch using the printed `launch_command` and open the new loopback URL.
5. To switch back to an earlier build, stop the current server in its PowerShell window and launch the previous folder as usual. Use **Export plan → Portable plan (.json)** to copy reusable scenarios between builds without copying databases.

If an installation stops partway through, keep the log output for troubleshooting and re-run the installer into a different empty destination folder.
