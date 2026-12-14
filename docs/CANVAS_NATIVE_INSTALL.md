# Canvas Native-Only Windows Installation & Launch

PUMA Canvas (`0.1.0-alpha.0`) packages an isolated Windows x64 + CPython 3.12 runtime paired strictly against official NFI PUMA release `7.1.0` (`commit 2692ddc896c624d12ea8f8c877948992375cb877`, `tree 8336f526e5e216a666745e0f697bad457e2009ef`).

---

## Install into a Fresh Directory

Choose a destination path that does not yet exist (paths with spaces are supported):

### Offline (Verified Git Bundle + Wheelhouse)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-PUMA-Canvas-Native.ps1 `
  -CanvasArchive .\PUMA-Canvas-0.1.0-alpha.0-recipient.zip `
  -PumaBundle .\puma-public-complete-7.1.0.bundle `
  -Wheelhouse .\wheelhouse `
  -Destination "C:\PUMA Canvas\Alpha"
```

### Online (Official GitHub Tag `7.1.0` + Hash-Verified PyPI Wheels)

You can install either from the recipient ZIP archive (`-CanvasArchive`) or directly from the extracted archive directory (`-CanvasDir`, default when omitted):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-PUMA-Canvas-Native.ps1 `
  -Online `
  -Destination "C:\PUMA Canvas\Alpha"
```

The installer verifies Python `3.12` (Windows AMD64), clones and pins NFI PUMA `7.1.0`, creates a private virtual environment at `<Destination>\puma\.venv`, installs hash-checked binary wheels (`requirements-canvas-native-win-amd64-py312.lock`), checks `pip check`, builds `<Destination>\docs\puma_app_capabilities.json`, and writes `<Destination>\install-evidence.json`.

---

## Launch Modes

- **Normal practitioner mode** (`http://127.0.0.1:8642/`, `<Destination>\native-data`):
  ```powershell
  powershell -NoProfile -ExecutionPolicy Bypass -File "C:\PUMA Canvas\Alpha\canvas\Start-PUMA-Canvas.ps1"
  ```
  Authorised ADB device discovery and live/synthetic execution are enabled.
- **Demonstration mode** (`http://127.0.0.1:8643/`, `<Destination>\demo-data`):
  ```powershell
  powershell -NoProfile -ExecutionPolicy Bypass -File "C:\PUMA Canvas\Alpha\canvas\Start-PUMA-Canvas-Demo.ps1"
  ```
  Pre-populates isolated `[SIMULATION]` synthetic fixtures with physical discovery and dispatch disabled (`HTTP 403`).

See [`KNOWN_LIMITATIONS.md`](../KNOWN_LIMITATIONS.md) for documented scope and platform boundaries.
