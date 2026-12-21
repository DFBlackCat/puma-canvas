<p align="center">
  <img src="ui/assets/canvas-mark.png" alt="PUMA Canvas" width="260" />
  &nbsp;&nbsp;&nbsp;
  <img src="ui/assets/journal-mark.png" alt="PUMA Journal" width="280" />
</p>

# PUMA Canvas `0.8.0-beta.7`

**Build, run, review, and export mobile activity scenarios on real or virtual Android phones — without writing code.**

![Version](https://img.shields.io/badge/version-0.8.0--beta.7-2563eb)
![Licence](https://img.shields.io/badge/licence-EUPL--1.2-0f766e)
![Platform](https://img.shields.io/badge/platform-Windows%20x64%20%7C%20Android-334155)
![Python](https://img.shields.io/badge/python-3.12-3776ab)
![PUMA](https://img.shields.io/badge/NFI%20PUMA-7.1.0-7c3aed)

PUMA Canvas is an open-source visual workbench built on the Netherlands Forensic Institute [PUMA `7.1.0`](https://github.com/NetherlandsForensicInstitute/puma/tree/2692ddc896c624d12ea8f8c877948992375cb877) runtime (`pumapy`). Start from the calm **Home** launchpad, organise reusable scenarios, blueprints, and test data in **Library**, prepare real or virtual handsets in **Device Manager**, compose and run multi-phone workflows in **Build**, and review logs, screenshots, and exports inside **PUMA Journal**.

<p align="center">
  <img src="docs/media/08_home_launchpad_light.png" alt="PUMA Workbench Home launchpad showing Device Manager, Library, Build, and Journal cards with optional setup steps" width="900" />
</p>

---

## What you can do

### Library — scenarios, blueprints, and Datasets & Packs
- **Steam-style shelves and collections:** Browse saved scenarios, reusable blueprints, and test packs with crisp geometric capsule artwork, smart collections (`Favourites`, `Recently used`, `Ready to run`), and custom manual collections. Switch between **Grid**, **Compact**, and **List** views, search across items, and persist notes and tags per item.
- **Hero detail & guided launch:** Open any scenario to inspect KPI summaries, device compatibility (`Ready`, `Quarantined`, `Maintenance`), and saved notes, then click **Launch scenario** to choose **Physical phone**, **Virtual phone**, or **Dry-run simulation** with an optional dataset pack attached.
- **Datasets & Packs (preset-first):** Generate offline synthetic packs in a couple of clicks using **Two-person chat**, **Web & media pack**, or **Quick smoke pack** presets with Small/Medium/Large sizes, immediate inline previews, copyable `Seed #...` reproducibility badges, **Download `.zip`**, and **Copy folder path**. Keep **Reproducibility & advanced** neatly collapsed until you need custom seeds, participants, or counts. Import your own CSV, JSON, JSONL, text, or media files via upload, clearly labelled **User-supplied** alongside **Generated** packs.

<p align="center">
  <img src="docs/media/06_library_shelves_light.png" alt="PUMA Library workspace showing shelves for Scenarios, Blueprints, and Datasets and Packs" width="900" />
</p>

### Device Manager — persistent phone profiles, states, and virtual phones
- **Unified phone management:** Manage physical USB/wireless Android handsets and top-level **Virtual phones** (AVDs) from one clean workspace with persistent phone profiles, recorded apps and accounts, state snapshots, and full change audit logs.
- **Quarantine & Maintenance states:** Temporarily hold any handset as **Quarantined** or **Maintenance** with an optional reason. State changes persist across restarts, record field-level audit diffs, and immediately disable that handset inside the Library **Launch scenario** modal.
- **Guided Reset Readiness:** Selecting **Start fresh generation…** runs a live readiness check flagging active reservations or running scenarios as blockers and highlighting recorded accounts (including Factory Reset Protection reminders) before advancing the generation counter.

<p align="center">
  <img src="docs/media/07_device_manager_light.png" alt="PUMA Device Manager profile view with device details, operational state controls, and Reset Readiness action" width="900" />
</p>

### Build — visual planning and live Android runs
- **Three linked planning views:**
  - **Canvas:** Drag and drop actions or reusable blueprints, pick target phones inline on each card, colour-code apps with 23 original SVG icons, draw selection groups, and click **Arrange** for clean multi-phone layouts.
  - **Phone Lanes (timeline):** Organise steps across a sticky stage ruler with Phone × Stage tracks, a live playhead, cross-track connectors, drag-to-retime, ripple delete, track lock/mute, and dashed **Receiving** cards for multi-phone blueprints.
  - **Step Stack:** Scan every step vertically in concurrent stage order with clear `After S# · Phone` links.
- **Clearer halted-run status & failure-to-Journal jumps:** Halted or review-needed runs display **Stopped · review required** with an amber indicator, inline stop reason, and a direct **View failure & logs** button on the overlay, step popover, and right-click context menu — jumping straight to the matching **Journal** entry on the **Evidence** tab.
- **Mid-run save guard & Quick Run:** Connects cleanly over USB or Wireless ADB with Appium on `127.0.0.1:4723`, guards against overwriting a saved plan mid-run, uses cooperative device locks, keeps an always-visible **Stop** button, and supports safe dry-run rehearsal without a handset.

<p align="center">
  <img src="docs/media/01_canvas_authoring.png" alt="PUMA Canvas Build view showing a visual multi-step scenario in Light mode" width="900" />
</p>

<p align="center">
  <img src="docs/media/02_phone_lanes_stages.png" alt="Phone Lanes timeline showing an 18-stage expanded two-phone blueprint with Receiving cards and cross-track connectors" width="900" />
</p>

### PUMA Journal — inline GTL logs, fast review, and exports
- **Clean Sheet default (one pane):** Opens to a calm spreadsheet view with `Date & Time`, `Phone`, `App`, `Activity`, `Evidence`, `Status`, and `Notes`, plus **Detailed** and **Technical** modes, drag-to-reorder/resize columns, `WHERE` filter queries, right-click actions, **Quick Record** (`Shift+M`), and unified Light / Dark / Auto appearance.
- **Inline GTL logs without forced downloads:** Non-empty `.gtl` logs render inline inside both the **Inspector** and **Lightbox** (`GTL log` badge, **Wrap**, and **Copy** controls). When a GTL file is empty because execution stopped before the driver started, Journal explains why in plain English and displays structured `results.json` diagnostics inline.
- **Clear execution vs verdict states:** Separates execution outcome from practitioner verdict (`Confirmed`, `Partial`, `Failed`, `Unable`, `Unreviewed`), with server-side search and snapshot-pinned pagination that scales smoothly past 100,000 rows.
- **Multi-phone Export Hub:** Export filtered, selected, page, or all-phone records as beautified **Excel (`.xlsx`)**, **CSV (`.csv`)**, **HTML dossier (`gtd-dossier.html`)**, **CASE/UCO JSON-LD (`gtd-provenance.jsonld`)**, or a complete **`.zip`** bundle with `OPEN-FIRST.html` and `SHA256SUMS.txt`. Supports 419 offline IANA timezones (default **UK `Europe/London`**, day-first dates).

<p align="center">
  <img src="docs/media/03_journal_clean_sheet.png" alt="PUMA Journal Clean Sheet view in Light mode showing app icons, phone indicators, evidence chip, and verdict selectors" width="900" />
</p>

<p align="center">
  <img src="docs/media/04_journal_split_dark.png" alt="PUMA Journal in Dark mode with Split View showing inline GTL capture preview and review controls" width="900" />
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
$dest = Join-Path $env:LOCALAPPDATA 'PumaCanvas-Beta080'
.\Install-PUMA-Canvas-Native.ps1 -Online -Destination $dest
powershell -NoProfile -File "$dest\canvas\Start-PUMA-Canvas.ps1" -Port 0
```

For offline or air-gapped setup with a pre-staged NFI PUMA `7.1.0` Git bundle and wheelhouse, see [`docs/CANVAS_NATIVE_INSTALL.md`](docs/CANVAS_NATIVE_INSTALL.md). To explore Home, Library, Build, and Journal without plugging in a phone, launch `Start-PUMA-Canvas-Demo.ps1 -Port 0`.

---

## Platform support and status

| Area | Status in `0.8.0-beta.7` |
| --- | --- |
| Windows x64 authoring, Quick Run, and offline/online installer | Available (pinned NFI PUMA `7.1.0`) |
| Home launchpad & unified workspace switcher (`Home \| Library \| Build \| Journal \| Device Manager`) | Available |
| Steam-style Library (Scenarios, Blueprints, Collections, `Datasets & Packs`, `.zip` & upload) | Available |
| Device Manager (persistent profiles, Quarantine/Maintenance, Reset Readiness, Virtual phones) | Available |
| Build (Canvas, Phone Lanes, Step Stack, halted-run clarity, failure-to-Journal jump) | Available |
| PUMA Journal (inline GTL logs, `WHERE` filters, right-click menu, 100k-row server paging) | Available |
| Multi-phone Export Hub (`.xlsx`, `.csv`, HTML dossier, CASE/UCO JSON-LD, `.zip`) | Available |
| Physical iOS execution | Not supported on Windows (requires macOS, Xcode, and WebDriverAgent) |
| Automated checks | 426 Python tests + 65 JS syntax checks |

<p align="center">
  <img src="docs/media/05_help_guide.png" alt="Built-in offline PUMA Canvas Help Guide" width="900" />
</p>

---

## Documentation

[Getting started](GETTING_STARTED.md) · [User guide](USER_GUIDE.md) · [Installation and offline setup](docs/CANVAS_NATIVE_INSTALL.md) · [Troubleshooting](TROUBLESHOOTING.md) · [Platform support and known limitations](KNOWN_LIMITATIONS.md) · [Security policy](SECURITY.md) · [Code of conduct](CODE_OF_CONDUCT.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)

PUMA Canvas is an independent open-source project built on NFI PUMA and is not affiliated with or endorsed by NFI.

[Licence: EUPL-1.2](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
