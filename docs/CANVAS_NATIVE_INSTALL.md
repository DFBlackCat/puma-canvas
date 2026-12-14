# Canvas Native-Only Windows Installation and Launch

PUMA Canvas (`0.1.0-alpha.0`) installs an isolated Windows x64 + CPython `3.12` runtime pinned to official NFI PUMA release `7.1.0` (`commit 2692ddc896c624d12ea8f8c877948992375cb877`, `tree 8336f526e5e216a666745e0f697bad457e2009ef`).

---

## 1. Install into a new directory

> **Caution:** Supply a destination folder that does not yet exist. The installer refuses to overwrite existing folders to protect prior installations and evidence. Paths with spaces are supported.

### Online from the extracted release folder (recommended)

Unpack `PUMA-Canvas-0.1.0-alpha.0-recipient.zip` into a staging folder, open PowerShell in that folder, and run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-PUMA-Canvas-Native.ps1 -Online -Destination "C:\PUMA Canvas\Alpha"
```

This installs from the extracted directory (`-CanvasDir`, default), clones official GitHub tag `7.1.0`, and installs hash-verified PyPI wheels.

### Alternative: Online from the recipient ZIP archive

Requires `Install-PUMA-Canvas-Native.ps1` and `PUMA-Canvas-0.1.0-alpha.0-recipient.zip` in the working folder plus HTTPS access to GitHub and PyPI:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-PUMA-Canvas-Native.ps1 `
  -CanvasArchive .\PUMA-Canvas-0.1.0-alpha.0-recipient.zip `
  -Online `
  -Destination "C:\PUMA Canvas\Alpha"
```

### Alternative: Offline (verified Git bundle and wheelhouse)

Requires the recipient ZIP archive, a verified NFI PUMA `7.1.0` Git bundle (`-PumaBundle`), and a pre-populated hash-checked wheelhouse directory (`-Wheelhouse`):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-PUMA-Canvas-Native.ps1 `
  -CanvasArchive .\PUMA-Canvas-0.1.0-alpha.0-recipient.zip `
  -PumaBundle .\puma-public-complete-7.1.0.bundle `
  -Wheelhouse .\wheelhouse `
  -Destination "C:\PUMA Canvas\Alpha"
```

### What the installer verifies and creates

1. Verifies 64-bit CPython `3.12` on Windows AMD64.
2. Clones and verifies NFI PUMA `7.1.0` commit and tree hashes.
3. Creates a private virtual environment at `<Destination>\puma\.venv`.
4. Installs hash-checked binary wheels from `requirements-canvas-native-win-amd64-py312.lock` and verifies `pip check`.
5. Generates `<Destination>\docs\puma_app_capabilities.json` and writes `<Destination>\install-evidence.json`.

---

## 2. Launch Canvas

### Normal practitioner mode

URL: `http://127.0.0.1:8642/` · Data directory: `<Destination>\native-data`

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "C:\PUMA Canvas\Alpha\canvas\Start-PUMA-Canvas.ps1"
```

Enables authorised ADB device discovery and live or synthetic execution.

### Demonstration mode

URL: `http://127.0.0.1:8643/` · Data directory: `<Destination>\demo-data`

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "C:\PUMA Canvas\Alpha\canvas\Start-PUMA-Canvas-Demo.ps1"
```

Seeds isolated `[SIMULATION]` synthetic fixtures and blocks physical discovery and dispatch server-side (`HTTP 403`).

---

## 3. Tested platform scope

- **Android:** Physical-device execution tested on a Motorola Moto G32 running Android 13. Wider device and application compatibility has not been established.
- **iOS:** Action catalogue included. Physical-device execution has not been tested for this release.

See [Known limitations](../KNOWN_LIMITATIONS.md) for complete scope and platform boundaries.
