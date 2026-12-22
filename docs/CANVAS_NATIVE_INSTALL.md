# Native Windows installation, isolation, and rollback

This guide covers archive verification, dry-run installation, air-gapped provisioning, side-by-side upgrades, and rollback for PUMA Canvas `0.8.0-beta.7` on Windows x64. For prerequisites, PowerShell flags, `server.py` options, ports, and environment variables, see [Installation and configuration](installation-and-configuration.md).

## Prerequisites

- Windows x64 with 64-bit CPython `3.12` (`py -3.12`)
- Git for Windows on `PATH`
- Android SDK Platform-Tools (`adb`) on `PATH` and Appium on `http://127.0.0.1:4723` for live Android runs

## Verify a downloaded archive and dry-run

1. Retain the archive SHA-256 and source manifest SHA-256 from a separate trusted channel.
2. Run `Install-PUMA-Canvas-Native.ps1` with `-ReviewOnly` to check paths and digests without writing files or creating a virtual environment:

   ```powershell
   $downloads = 'C:\Path\To\CanvasDownloads'
   $staging = 'C:\Path\To\ExtractedCanvas'
   $root = Join-Path $env:LOCALAPPDATA 'PumaCanvas-0.8.0-beta.7'
   $archive = Join-Path $downloads 'PUMA-Canvas-0.8.0-beta.7-Source-<commit12>.zip'
   $manifest = "$archive.manifest.json"
   $installer = Join-Path $staging 'Install-PUMA-Canvas-Native.ps1'
   $expectedArchive = Read-Host 'Enter the archive SHA-256'
   $expectedManifest = Read-Host 'Enter the source manifest SHA-256'

   & $installer -CanvasArchive $archive -CanvasArchiveSha256 $expectedArchive `
     -SourceManifest $manifest -SourceManifestSha256 $expectedManifest `
     -Online -Destination $root -ReviewOnly
   ```

The installer stops immediately if a digest mismatches, if the manifest format/version/commit disagrees, or if `$root` already exists.

## Install online or offline

- **Online:** Re-run the command without `-ReviewOnly`.
- **Offline (air-gapped):** Replace `-Online` with `-PumaBundle` (a complete, non-shallow Git bundle of NFI PUMA `7.1.0`) and `-Wheelhouse` (the 33 SHA-256-pinned Windows x64 wheels):

  ```powershell
  $bundle = Join-Path $downloads 'puma-7.1.0-full.bundle'
  $wheels = Join-Path $downloads 'wheelhouse'
  & $installer -CanvasArchive $archive -CanvasArchiveSha256 $expectedArchive `
    -SourceManifest $manifest -SourceManifestSha256 $expectedManifest `
    -PumaBundle $bundle -Wheelhouse $wheels -Destination $root
  ```

## What the installer verifies and creates

- Verifies NFI PUMA `7.1.0` resolves to commit `2692ddc896c624d12ea8f8c877948992375cb877` and tree `8336f526e5e216a666745e0f697bad457e2009ef` with no `.git/objects/info/alternates`.
- Rejects linked or reparse-point files in archive and manifest validation.
- Creates `<root>\puma\.venv`, installs `requirements-canvas-native-win-amd64-py312.lock` with `--only-binary ':all:' --require-hashes`, and runs `pip check`.
- Runs `native_catalogue.py` to generate `<root>\docs\puma_app_capabilities.json`.
- Writes `<root>\install-evidence.json` atomically containing version, stage, source commit, manifest hash, installed distributions, and runtime file hashes.

| Mode | Installed launcher | Default URL | Default data folder |
| --- | --- | --- | --- |
| Normal (Android live) | `canvas\Start-PUMA-Canvas.ps1` | `http://127.0.0.1:8642/` | `<root>\native-data` |
| Demo (isolated, no phone) | `canvas\Start-PUMA-Canvas-Demo.ps1` | `http://127.0.0.1:8643/` | `<root>\demo-data` |

Both launchers accept `-Port 0` so Windows selects an open loopback port automatically.

## Side-by-side upgrades, receipt checks, and rollback

Each release installs into its own directory with its own `.venv` and data directory.

1. Install the new version into a new empty folder.
2. Inspect the installation receipt and record its printed `receipt_sha256`:

   ```powershell
   .\Review-PUMA-Canvas-Install.ps1 -Installation $root -Mode Normal
   ```

3. Re-verify the receipt later by passing `-ExpectedReceiptSha256`:

   ```powershell
   .\Review-PUMA-Canvas-Install.ps1 -Installation $root -Mode Normal -ExpectedReceiptSha256 '<receipt-sha256>'
   ```

4. Launch the new version using the printed `launch_command` (or test Demo mode first with `Start-PUMA-Canvas-Demo.ps1 -Port 0`).
5. To roll back to an earlier release, stop the current PowerShell launcher and start the previous installation's launcher. Do not copy a newer `workbench.sqlite3` database over an older installation's profile. Transfer reusable plans using **Export plan** > **Portable plan (.json)**.

> **Note:** In `0.8.0-beta.7`, `Install-PUMA-Canvas-Native.ps1` records full non-UI coverage when installing from a paired archive and `canvas-native-source-manifest-v1` manifest. See [Known limitations](../KNOWN_LIMITATIONS.md) for details on standalone directory installs.
