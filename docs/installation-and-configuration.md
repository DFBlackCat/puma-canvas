# Installation and configuration

This document is the authoritative reference for installing, launching, isolating, configuring, and verifying PUMA Canvas `0.8.0-beta.7` on Windows x64. For step-by-step archive verification and rollback commands, see [Native Windows installation](CANVAS_NATIVE_INSTALL.md).

## Supported runtime and dependencies

| Component | Requirement | Notes |
| --- | --- | --- |
| Host operating system | Windows x64 | Primary supported host for authoring, Demo mode, and Android execution |
| Python | 64-bit CPython `3.12` (`py -3.12`) | Verified by `Install-PUMA-Canvas-Native.ps1` using `-I` isolation |
| Version control | Git for Windows on `PATH` | Used to clone and verify pinned NFI PUMA `7.1.0` |
| Android transport | Android SDK Platform-Tools (`adb`) on `PATH` | Required for physical handsets, AVD control, and live screenshot capture |
| Mobile driver | Appium server on `http://127.0.0.1:4723` | Required when executing automated steps on Android devices or emulators |
| Upstream runtime | NFI PUMA `7.1.0` (`pumapy==7.1.0`) | Pinned commit `2692ddc896c624d12ea8f8c877948992375cb877`, tree `8336f526e5e216a666745e0f697bad457e2009ef` |
| Python lockfile | 33 hash-verified Windows x64 wheels | `requirements-canvas-native-win-amd64-py312.lock` |
| Optional Android SDK tools | `emulator`, `avdmanager`, `sdkmanager` | Required only for **Device Manager** > **Virtual phones** |
| Optional external binaries | `tesseract`, `ffmpeg`, macOS `xcodebuild`/`xcrun` | Checked read-only by `puma-canvas doctor`; iOS execution is unavailable on Windows |

### Direct application dependencies (`pyproject.toml`)

- `pumapy==7.1.0`
- `lxml` (locked at `6.2.1`)
- `openpyxl==3.1.5`
- `XlsxWriter==3.3.5`

The native runtime lockfile (`requirements-canvas-native-win-amd64-py312.lock`) installs 33 hash-verified binary wheels including `adb-pywrapper==1.3.0`, `appium-python-client==5.2.7`, `pillow==13.0.0`, `pytesseract==0.3.13`, `selenium==4.55.0`, `requests==2.32.5`, `urllib3==2.6.3`, `geopy==2.4.1`, and `setuptools==80.9.0`. See [Security policy](../SECURITY.md) for reachability notes on transitive advisories constrained by `pumapy==7.1.0`.

## Installation modes

### Online installation

1. Open PowerShell in the extracted PUMA Canvas source folder.
2. Select a destination directory that does not exist yet:

   ```powershell
   $dest = Join-Path $env:LOCALAPPDATA 'PumaCanvas-0.8.0-beta.7'
   .\Install-PUMA-Canvas-Native.ps1 -Online -Destination $dest
   ```

The installer checks Windows x64 CPython `3.12`, clones NFI PUMA `7.1.0`, verifies commit and tree hashes, confirms the clone has no Git alternates, creates `<dest>\puma\.venv`, installs all 33 hash-checked binary wheels, runs `pip check`, builds `<dest>\docs\puma_app_capabilities.json` via `native_catalogue.py`, and writes `<dest>\install-evidence.json` atomically.

### Offline (air-gapped) installation

Supply a non-shallow Git bundle containing NFI PUMA `7.1.0` and a local wheelhouse directory containing the 33 SHA-256-pinned wheels:

```powershell
.\Install-PUMA-Canvas-Native.ps1 `
  -CanvasArchive $archive -CanvasArchiveSha256 $archiveSha256 `
  -SourceManifest $manifest -SourceManifestSha256 $manifestSha256 `
  -PumaBundle $bundle -Wheelhouse $wheelhouse -Destination $dest
```

Pass `-ReviewOnly` to validate archive, manifest, and destination paths without creating files, calling tools, or accessing the network.

### Release stage behaviour

PUMA Canvas derives its release stage from `VERSION`:

| `VERSION` pattern | Stage | Normal (live Android) mode | Demo mode |
| --- | --- | --- | --- |
| `X.Y.Z-beta.N` | `public_beta` | Enabled | Enabled |
| `X.Y.Z-rc.N` | `preliminary_v1_candidate` | Enabled | Enabled |
| `X.Y.Z` | `offline_v1` | Blocked (exit refusal) | Enabled |

## Launchers and PowerShell scripts

The repository root contains seven PowerShell scripts:

| Script | Purpose | Key parameters |
| --- | --- | --- |
| `Install-PUMA-Canvas-Native.ps1` | Provisions an isolated installation and writes `install-evidence.json` | `-CanvasArchive`, `-CanvasDir`, `-PumaBundle`, `-Wheelhouse`, `-PythonExe`, `-Online`, `-Destination`, `-CanvasArchiveSha256`, `-SourceManifest`, `-SourceManifestSha256`, `-ReviewOnly` |
| `Start-PUMA-Canvas.ps1` | Launches **Normal** mode (default port `8642`, `<root>\native-data`) | `-Port`, `-NoBrowser`, `-DataDir`, `-ReviewedBenchProfileSha256`, `-ReviewedProbeUsbSerial`, `-ReviewedProbeWifiEndpoint`, `-ReviewedProbeHardwareSerial`, `-ReviewedInputDirectory`, `-ReviewedDiscoveryOnly` |
| `Start-PUMA-Canvas-Demo.ps1` | Launches isolated **Demo** mode (default port `8643`, `<root>\demo-data`) | `-Port`, `-NoBrowser`, `-DataDir` |
| `Start-PUMA-Canvas-Native.ps1` | Compatibility wrapper delegating to Demo (default) or Normal | `-Port`, `-NoBrowser`, `-Live`, `-Mode` (`Demo` or `Normal`), `-DataDir` |
| `Review-PUMA-Canvas-Install.ps1` | Read-only verification of `install-evidence.json`, manifests, and byte hashes | `-Installation`, `-ExpectedReceiptSha256`, `-Mode` (`Demo` or `Normal`) |
| `New-PUMA-Canvas-NativeArchive.ps1` | Assembles a deterministic source ZIP and `canvas-native-source-manifest-v1` manifest | `-SourceDir`, `-OutputDir`, `-ArchiveName`, `-Stage`, `-ReviewOnly` |
| `Invoke-PUMA-Canvas-BenchReview.ps1` | Invokes strict-bench inspection and observation CLI tools | `-Tool` (`Help`, `InspectRuntime`, `StageReviewedInputs`, `ObservePhone`, `ComposeObservation`, `CompareReadbacks`, `ReviewCleanup`), `-ToolArguments` |

An eighth script, `tests/Invoke-Candidate-Windows-QA.ps1`, runs automated Windows QA verification (see [Development and contribution](development-and-contribution.md)).

### Launcher environment hygiene

`Start-PUMA-Canvas.ps1` and `Start-PUMA-Canvas-Demo.ps1` clear inherited `GIT_*`, `PYTHON*`, and `PUMA_*` environment variables before starting, set `PUMA_MAP_OFFLINE=1`, `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=NUL`, `GIT_TERMINAL_PROMPT=0`, and `PYTHONNOUSERSITE=1`, and invoke `python -m puma_canvas.cli`.

## Direct `server.py` flags

When launching directly from Python (`python server.py [flags]`):

| Flag | Default | Description |
| --- | --- | --- |
| `--port` | `PUMA_WORKBENCH_PORT` or `8642` (Normal) / `8643` (Preview) | Loopback TCP port; `0` requests an OS-assigned ephemeral port |
| `--data-dir` | `local-data` (Normal) / `local-data/preview` (Preview) | Profile directory; Preview mode refuses to write into `local-data` |
| `--no-browser` | Off | Suppresses opening the system browser on startup |
| `--preview` | Off | Starts Demonstration mode with synthetic fixtures and blocks device execution |
| `--native-only` | Off | Restricts authoring and runtime catalogue to pinned NFI PUMA `7.1.0` |
| `--standalone-provider` | Off | Forces `LocalAdbDeviceProvider` instead of `FarmDeviceProvider` |

## Default ports and data directories

| Resource | Default value | Notes |
| --- | --- | --- |
| Normal mode HTTP | `http://127.0.0.1:8642/` | Pass `-Port 0` for automatic free-port selection |
| Demo mode HTTP | `http://127.0.0.1:8643/` | Isolated from Normal mode |
| Appium server | `http://127.0.0.1:4723` | Loopback only |
| Android emulator ports | `5554`–`5682` (default `5556`) | Managed by `avd_manager.py` |
| Synthetic Studio brief host port | `18990` | Default brief reference port |
| Installed Normal profile | `<install-root>\native-data` | Marked by `.canvas-native-profile.json` |
| Installed Demo profile | `<install-root>\demo-data` | Refuses to alias `native-data` |
| Direct Python Normal profile | `<project>\local-data` | Ignored by Git |
| Direct Python Demo profile | `<project>\local-data\preview` | Ignored by Git |

Each profile directory stores `workbench.sqlite3` (WAL mode, schema `v13`), run artefacts, uploaded/generated datasets, and optionally `upstream-check.sqlite3` and `cleanup-audit.sqlite3`.

## Environment variables

The backend reads 25 environment variables across five groups:

### Core and server

| Variable | Default | Purpose |
| --- | --- | --- |
| `PUMA_RESEARCH_ROOT` | Auto-resolved | Directory containing pinned `puma/.git` and `docs/puma_app_capabilities.json` |
| `PUMA_WORKBENCH_DATA` | Mode default | Overrides the SQLite/profile data directory |
| `PUMA_WORKBENCH_PORT` | `8642` / `8643` | Default loopback HTTP port |
| `PUMA_DISABLE_FARM_PROVIDER` | Unset | Set to `1` to bypass `FarmDeviceProvider` and use `LocalAdbDeviceProvider` |
| `PUMA_DEVICE_OWNERSHIP_DIR` | Data directory | Overrides the cooperative OS lock-file directory |

### Strict Windows bench scope

| Variable | Default | Purpose |
| --- | --- | --- |
| `PUMA_NORMAL_BENCH_PROFILE_SHA256` | Unset | Lowercase SHA-256 of `normal-bench-profile.json` for strict bench mode |
| `PUMA_NORMAL_PROBE_USB` | Unset | Exact authorised USB serial scope for discovery or strict bench runs |
| `PUMA_NORMAL_PROBE_WIFI` | Unset | Exact authorised Wireless ADB `ip:port` endpoint scope |
| `PUMA_NORMAL_PROBE_HARDWARE` | Unset | Independently confirmed hardware serial paired with Wireless ADB |
| `PUMA_NORMAL_REVIEWED_INPUT_DIRECTORY` | Unset | Staged immutable reviewed-input folder under `<data-dir>\reviewed-inputs\<sha256>` |

### Map picker and geocoding

| Variable | Default | Purpose |
| --- | --- | --- |
| `PUMA_MAP_OFFLINE` | `1` in launchers | Disables external map tile requests, geocoding, and upstream update checks |
| `PUMA_MAP_PROVIDER` | Offline / configured | Active map tile provider identifier |
| `PUMA_MAP_TILE_URL` | Unset | Tile URL template when online maps are explicitly permitted |
| `PUMA_GEOCODER_URL` | Unset | Geocoding endpoint URL (throttled to 1.02 seconds per request) |
| `PUMA_MAP_ATTRIBUTION` | Provider default | Map attribution string displayed inside Leaflet |

### Optional AI interruption classifier

| Variable | Default | Purpose |
| --- | --- | --- |
| `PUMA_AI_CLASSIFIER_PROVIDER` | `none` | `none`, `ollama`, or `openai_compatible` (off by default; human-gated) |
| `PUMA_AI_CLASSIFIER_URL` | Unset | Classifier endpoint URL |
| `PUMA_AI_CLASSIFIER_MODEL` | Unset | Model name sent to the configured classifier |
| `PUMA_AI_CLASSIFIER_API_KEY` | Unset | API key for `openai_compatible` providers (never logged or persisted) |

### Android SDK and Windows host

| Variable | Default | Purpose |
| --- | --- | --- |
| `ANDROID_HOME` | Unset | Android SDK root checked by `avd_manager.py` and `doctor.py` |
| `ANDROID_SDK_ROOT` | Unset | Alternate Android SDK root |
| `ANDROID_EMULATOR_HOME` | Unset | Overrides the default AVD home directory |
| `PUMA_FARM_AVD_DIRS` | Unset | Additional semicolon-separated AVD search directories |
| `LOCALAPPDATA` | Windows system | Standard Windows application data location |
| `USERPROFILE` | Windows system | Standard Windows user profile location for SDK/AVD discovery |

## Workstation readiness check

Run the read-only doctor check from an installed virtual environment:

```powershell
Set-Location -LiteralPath (Join-Path $dest 'canvas')
& (Join-Path $dest 'puma\.venv\Scripts\python.exe') -m puma_canvas.cli doctor --research-root $dest
```

The command reports Python version, `pumapy==7.1.0`, capability catalogue status, `adb`, Android SDK tooling, Appium loopback `/status` (bypassing proxies and redirects), optional `tesseract`/`ffmpeg`, and `physical_transport_qualified: false` (see [Execution and recovery](execution-and-recovery.md) for the gated physical paths).
