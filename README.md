<p align="center">
  <img src="ui/assets/canvas-mark.png" alt="PUMA Canvas" width="320" />
</p>

# PUMA Canvas `0.5.0-beta.1`

**Generate realistic mobile ground-truth and training data on real devices — without writing code.**

PUMA Canvas is an open-source visual workbench built on the Netherlands Forensic Institute [PUMA `7.1.0`](https://github.com/NetherlandsForensicInstitute/puma/tree/2692ddc896c624d12ea8f8c877948992375cb877) runtime (`pumapy`). Design multi-app and multi-phone activity scenarios visually, run them live on connected Android handsets, and export clean Excel, CSV, JSON, and ZIP datasets ready for analysis, tool testing, research, or training.

<p align="center">
  <img src="docs/media/01_canvas_authoring.png" alt="PUMA Canvas authoring view showing a blueprint and action with stage badges, original SVG icons, and inline phone selectors" width="900" />
</p>

---

## What you can do

- **Three synchronised planning views (`ui/modules/plan-sequence.js`):**
  - **Canvas:** Drag and drop actions or reusable blueprints, pick target handsets inline on each card, colour-code apps automatically with 23 original SVG icons, draw selection groups with inline renaming, inspect `S1`/`S2` stage badges, and click **Arrange** for automatic multi-phone layouts.
  - **Phone Lanes (DaVinci-style timeline):** Arrange activity across a sticky stage ruler (`Stage 1`, `Stage 2`, …, `+ Next stage`) with Phone × Stage tracks, a live playhead, SVG cross-track Bezier connectors, payload previews, `+Xs wait` delay pills, and one-click **`+ Next on [Phone]`** cross-phone chaining for multi-device flows such as `Persona A → Persona B → Persona A`.
  - **Step Stack:** Scan every step vertically in concurrent stage order with phone colour stripes and explicit `After S# · Phone` dependency badges.
- **Direct Android execution (Quick Run):** Connect an authorised Android phone over USB or Wireless ADB, start Appium on `127.0.0.1:4723`, click **Find connected phones**, build your scenario, click **Save**, and click **Run**. Built-in controls handle device locking, saved-plan approval, no automatic retry, an always-visible **Stop** button, hold recovery (**Phone checked — clear hold**), and one-click continuation when an installed app version differs from PUMA's pin.
- **Live progress and audio feedback:** Watch Power Automate-style spinners, elapsed timers, and colour-coded borders (green, orange, red, blue) across all three views. Actions running past `60s` raise a floating **`?`** prompt so you can note a dismissed prompt or stop the run. Twenty-four bundled CC0 Soft UI audio cues give instant feedback while you work.
- **Beautified exports and offline timezones:** Export pure-Python Excel (`.xlsx`) and CSV (`.csv`) files formatted with navy headers, autofilters, colour-coded status badges, key columns aligned left, UTF-8 BOM + CRLF, and formula-injection protection. Choose from 419 offline IANA timezones (default **UK `Europe/London`**, day-first dates) in **Settings** or directly in the **Export** dialog. Full `.zip` packages bundle `OPEN-FIRST.html`, canonical UTC `manifest.json` + `activities.jsonl`, captured screenshots/logs, and `SHA256SUMS.txt`.
- **Built-in offline Help (`/help.html`):** Search plain-English guides for ADB, Appium, scenario building, running plans, and exports straight inside Canvas with zero external network calls.

<p align="center">
  <img src="docs/media/02_step_stack_stages.png" alt="Step Stack view grouped by concurrent Stage 1 with phone indicators and unclipped Return to Canvas button" width="900" />
</p>

---

## Quick start (Windows x64 + Android)

### Prerequisites

- **Windows x64** with **64-bit Python `3.12`** (`py -3.12`) and **Git for Windows**
- **Android SDK Platform-Tools (`adb`)** on `PATH`, with your Android handset showing `device` in `adb devices`
- **Appium** running on loopback when executing on a phone:
  ```powershell
  appium --address 127.0.0.1 --port 4723
  ```

### Install and launch

```powershell
$dest = Join-Path $env:LOCALAPPDATA 'PumaCanvas-Beta05'
.\Install-PUMA-Canvas-Native.ps1 -Online -Destination $dest
powershell -NoProfile -File "$dest\canvas\Start-PUMA-Canvas.ps1" -Port 0
```

For offline or air-gapped setup with a pre-staged NFI PUMA `7.1.0` Git bundle and wheelhouse, see [`docs/CANVAS_NATIVE_INSTALL.md`](docs/CANVAS_NATIVE_INSTALL.md). To explore the interface and exports without plugging in a phone, launch `Start-PUMA-Canvas-Demo.ps1 -Port 0`.

---

## Platform support and roadmap

| Area | Status in `0.5.0-beta.1` |
| --- | --- |
| Windows x64 authoring, Quick Run, and installer | Available (`-Online` and offline bundle/wheelhouse) |
| Solo and concurrent 2-phone Android execution | Available over USB/Wireless ADB + Appium (expanded device matrix ongoing) |
| Multi-phone DaVinci Phone Lanes chaining | Available (`+ Next on…` and drop-to-chain); drag-to-retime and ripple delete planned for `0.6-beta` |
| Physical iOS execution | Not supported on Windows (requires macOS, Xcode, and WebDriverAgent) |
| Messaging apps (WhatsApp, Signal, Telegram) | Supported via signed-in accounts on the target phone |
| Automated checks and CI | 151 Python tests + 46 JS syntax checks + GitHub Actions workflow |
| Run Journal and extended timeline controls | Planned for `0.6-beta` – `0.8` |

<p align="center">
  <img src="docs/media/03_help_guide.png" alt="Built-in offline PUMA Canvas Help Guide" width="900" />
</p>

---

## Documentation

[Getting started](GETTING_STARTED.md) · [User guide](USER_GUIDE.md) · [Installation and offline setup](docs/CANVAS_NATIVE_INSTALL.md) · [Troubleshooting](TROUBLESHOOTING.md) · [Platform support and known limitations](KNOWN_LIMITATIONS.md) · [Security policy](SECURITY.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)

PUMA Canvas is an independent open-source project built on NFI PUMA and is not affiliated with or endorsed by NFI.

[Licence: EUPL-1.2](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
