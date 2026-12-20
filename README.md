<p align="center">
  <img src="ui/assets/canvas-mark.png" alt="PUMA Canvas" width="260" />
  &nbsp;&nbsp;&nbsp;
  <img src="ui/assets/journal-mark.png" alt="PUMA Journal" width="280" />
</p>

# PUMA Canvas `0.6.0-beta.2`

**Build, run, review, and export mobile activity scenarios on real Android phones — without writing code.**

![Version](https://img.shields.io/badge/version-0.6.0--beta.2-2563eb)
![Licence](https://img.shields.io/badge/licence-EUPL--1.2-0f766e)
![Platform](https://img.shields.io/badge/platform-Windows%20x64%20%7C%20Android-334155)
![Python](https://img.shields.io/badge/python-3.12-3776ab)
![PUMA](https://img.shields.io/badge/NFI%20PUMA-7.1.0-7c3aed)

PUMA Canvas is an open-source visual workbench built on the Netherlands Forensic Institute [PUMA `7.1.0`](https://github.com/NetherlandsForensicInstitute/puma/tree/2692ddc896c624d12ea8f8c877948992375cb877) runtime (`pumapy`). Design multi-app and multi-phone flows visually in **Build**, run them on connected Android handsets, and review or export every step, screenshot, and log inside **PUMA Journal**.

<p align="center">
  <img src="docs/media/01_canvas_authoring.png" alt="PUMA Canvas Build view showing the neutral Two-phone multi-app workflow blueprint and Quick Setup drawer" width="900" />
</p>

---

## What you can do

### Build — visual planning and live Android runs
- **Three linked planning views (`ui/modules/plan-sequence.js`):**
  - **Canvas:** Drag and drop actions or reusable blueprints, pick target phones inline on each card, colour-code apps with 23 original SVG icons, draw selection groups, and click **Arrange** for clean multi-phone layouts. **Smart snap** (on by default in **Settings**) moves smoothly to the next step as you place actions.
  - **Phone Lanes (timeline):** Organise steps across a sticky stage ruler (`Stage 1`, `Stage 2`, …, `+ Next stage`) with Phone × Stage tracks, a live playhead, SVG cross-track connectors, drag-to-retime, ripple delete, track lock/mute, `+ Next on [Phone]` chaining, and dashed **Receiving** cards so you can always tell sender actions from receiving phones. Multi-stage blueprints expand across their real execution stages (for example, `18` stages across two phones) and preserve scroll position during active runs.
  - **Step Stack:** Scan every step vertically in concurrent stage order with clear `After S# · Phone` links.
- **Shared Blueprint Quick Setup:** Drop a multi-phone blueprint onto a blank canvas, click **Auto-assign connected phones** (or **Swap phones**), confirm logins inline if needed, and keep optional settings tucked neatly away until you want them.
- **Quick Run on Android:** Connect an authorised Android phone over USB or Wireless ADB, start Appium on `127.0.0.1:4723`, save your plan, and click **Run**. Canvas refreshes connected phones automatically, uses cooperative device locks, keeps an always-visible **Stop** button, notes any teardown issues without locking up standard Quick Run workflows, and recovers cleanly in Phase 1 if an app is parked on an unrecognised screen before an action begins.

<p align="center">
  <img src="docs/media/02_phone_lanes_stages.png" alt="Phone Lanes timeline showing an 18-stage expanded two-phone blueprint with Receiving cards and cross-track connectors" width="900" />
</p>

### PUMA Journal — calm review, evidence, and exports
- **Clean Sheet default (one pane):** Opens like a calm, readable spreadsheet with `Date & Time`, `Phone`, `App`, `Activity`, `Evidence`, `Status`, and `Notes`. Switch anytime to **Detailed** or **Technical**, reorder or resize columns, filter per column, toggle Light/Dark mode, and open the **Inspector** or **Runs & Sessions** tree only when you need them.
- **Clear execution vs verdict states:** See at a glance whether a step was `Not run (skipped)`, `Attempted · failed`, `Ran · awaiting review`, `Ran · passed`, or a `Manual entry` — independently of your practitioner verdict (`Confirmed`, `Partial`, `Failed`, `Unable`, `Unreviewed`).
- **Evidence without new tabs:** Hover any evidence chip for an instant preview, or click to open **Split View** or **Full View** with scrollable GTL logs, SHA-256 checks, zoom/pan, and automatic note/verdict saving.
- **Dual clocks:** View PC reference time alongside each phone's clock offset (non-blocking amber chip when drifted), and export both timestamps as separate columns.
- **Multi-phone Export Hub:** Select one or more phones or runs and export beautified **Excel (`.xlsx`)**, **CSV (`.csv`)**, **HTML dossier (`gtd-dossier.html`)**, **CASE/UCO JSON-LD (`gtd-provenance.jsonld`)**, or a complete **`.zip`** bundle with `OPEN-FIRST.html` and `SHA256SUMS.txt`. Pick any of 419 offline IANA timezones (default **UK `Europe/London`**, day-first dates).

<p align="center">
  <img src="docs/media/03_journal_clean_sheet.png" alt="PUMA Journal Clean Sheet view in Light mode showing app icons, phone indicators, evidence chip, and verdict selectors" width="900" />
</p>

<p align="center">
  <img src="docs/media/04_journal_split_dark.png" alt="PUMA Journal in Dark mode with Split View showing a sample Android chat capture, SHA-256 verification, and auto-saved review controls" width="900" />
</p>

---

## Quick start (Windows x64 + Android)

### Prerequisites
- **Windows x64** with **64-bit Python `3.12`** (`py -3.12`) and **Git for Windows**
- **Android SDK Platform-Tools (`adb`)** on `PATH`, with your phone showing `device` in `adb devices`
- **Appium** running on loopback when executing on a phone:
  ```powershell
  appium --address 127.0.0.1 --port 4723
  ```

### Install and launch
```powershell
$dest = Join-Path $env:LOCALAPPDATA 'PumaCanvas-Beta062'
.\Install-PUMA-Canvas-Native.ps1 -Online -Destination $dest
powershell -NoProfile -File "$dest\canvas\Start-PUMA-Canvas.ps1" -Port 0
```

For offline or air-gapped setup with a pre-staged NFI PUMA `7.1.0` Git bundle and wheelhouse, see [`docs/CANVAS_NATIVE_INSTALL.md`](docs/CANVAS_NATIVE_INSTALL.md). To explore Build and Journal without plugging in a phone, launch `Start-PUMA-Canvas-Demo.ps1 -Port 0`.

---

## Platform support and status

| Area | Status in `0.6.0-beta.2` |
| --- | --- |
| Windows x64 authoring, Quick Run, and installer | Available (`-Online` and offline bundle/wheelhouse) |
| Solo and concurrent 2-phone Android execution | Available over USB/Wireless ADB + Appium |
| Phone Lanes timeline (drag-to-retime, ripple, lock/mute, wheel pan, 18-stage blueprint expansion) | Available |
| PUMA Journal (Clean Sheet / Detailed / Technical, Hover-Peek, Split/Full Lightbox, auto-save) | Available |
| Multi-phone Export Hub (`.xlsx`, `.csv`, HTML dossier, CASE/UCO JSON-LD, `.zip`) | Available |
| Physical iOS execution | Not supported on Windows (requires macOS, Xcode, and WebDriverAgent) |
| Automated checks | 218 Python tests + 60 JS syntax checks |

<p align="center">
  <img src="docs/media/05_help_guide.png" alt="Built-in offline PUMA Canvas Help Guide" width="900" />
</p>

---

## Documentation

[Getting started](GETTING_STARTED.md) · [User guide](USER_GUIDE.md) · [Installation and offline setup](docs/CANVAS_NATIVE_INSTALL.md) · [Troubleshooting](TROUBLESHOOTING.md) · [Platform support and known limitations](KNOWN_LIMITATIONS.md) · [Security policy](SECURITY.md) · [Code of conduct](CODE_OF_CONDUCT.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)

PUMA Canvas is an independent open-source project built on NFI PUMA and is not affiliated with or endorsed by NFI.

[Licence: EUPL-1.2](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
