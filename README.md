<p align="center">
  <img src="ui/assets/canvas-mark.png" alt="PUMA Canvas" width="320" />
</p>

# PUMA Canvas `0.5.0-beta.1`

**A saved plan is not a run. A run is not proof.** Design, run, reproduce, and document realistic mobile activity on dedicated Android test handsets — without writing code — while keeping planned intent, runner return, practitioner confirmation, and independent verification clearly separated.

**Functional Windows + Android Beta (`public_beta`).** Built over the pinned Netherlands Forensic Institute [PUMA `7.1.0`](https://github.com/NetherlandsForensicInstitute/puma/tree/2692ddc896c624d12ea8f8c877948992375cb877) runtime (`pumapy`). Use **dedicated test phones and invented test data only**.

<p align="center">
  <img src="docs/media/01_canvas_authoring.png" alt="PUMA Canvas authoring view showing a blueprint and action with stage badges, original SVG icons, and inline phone selectors" width="900" />
</p>

---

## Key features in `0.5.0-beta.1`

- **Three synchronised planning views (`ui/modules/plan-sequence.js`):**
  - **Canvas:** Visual drag-and-drop node editor with inline phone pickers, persistent per-app colours, 23 original SVG app cues, Select-group marquee + inline renaming, `S1`/`S2` stage badges, and multi-phone Phone × Stage **Arrange**.
  - **Phone Lanes (DaVinci-style timeline):** Sticky stage ruler (`Stage 1`, `Stage 2`, …, `+ Next stage`), Phone × Stage tracks, live playhead, SVG cross-track Bezier connectors, payload previews, `+Xs wait` delay pills, and one-click **`+ Next on [Phone]`** cross-phone chaining (for `Persona A → Persona B → Persona A` flows).
  - **Step Stack:** Vertical timeline grouped by inherited concurrent execution stage with phone colour stripes and explicit `After S# · Phone` dependency badges.
- **Quick Run on Windows + Android:** Connect an authorised Android handset over USB/Wireless ADB, start Appium on loopback (`127.0.0.1:4723`), click **Find connected phones**, drag actions or blueprints onto the board, **Save**, confirm `TEST DEVICE ONLY`, and **Run**. Cooperative device locks, exact saved-plan SHA approval, single-use receipts, no automatic retry, always-visible **Stop**, sticky quarantine with guarded **Phone checked — clear hold**, and explicit app-version drift acknowledgement stay enforced.
- **Live execution feedback & long-running prompts:** Power Automate-style spinners, elapsed counters, traffic-light status borders (green/orange/red/blue), automatic long-running detection (`60s` / `120s`) with floating `?` prompt dismissal logging, and 24 bundled CC0 Soft UI audio cues.
- **Beautified forensic exports & offline timezones:** Pure-Python `.xlsx` (`openpyxl` / `xlsxwriter`) and `.csv` exports (UTF-8 BOM, CRLF, formula-injection neutralised) with navy headers, autofilters, traffic-light badges, key operational columns leftmost, and an offline 419-zone IANA timezone engine (`Europe/London` UK day-first default). Complete `.zip` evidence packages include `OPEN-FIRST.html`, canonical UTC `manifest.json` + `activities.jsonl`, and `SHA256SUMS.txt` verified offline by `check_package.py`.
- **Built-in offline Help guide (`/help.html`):** Plain-English setup, prerequisite, authoring, and export guidance served locally with strict CSP.

<p align="center">
  <img src="docs/media/02_step_stack_stages.png" alt="Step Stack view grouped by concurrent Stage 1 with phone indicators and unclipped Return to Canvas button" width="900" />
</p>

---

## Quick start (Windows x64 · Normal Android mode)

### Prerequisites
- **Windows x64** with **64-bit Python `3.12`** (`py -3.12`) and **Git for Windows**
- **Android SDK Platform-Tools (`adb`)** on `PATH` and an authorised Android test phone (`adb devices` shows `device`)
- **Appium** running on loopback (`appium --address 127.0.0.1 --port 4723`) when executing actions on a handset

### Install & launch
```powershell
$dest = Join-Path $env:LOCALAPPDATA 'PumaCanvas-Beta05'
.\Install-PUMA-Canvas-Native.ps1 -Online -Destination $dest
powershell -NoProfile -File "$dest\canvas\Start-PUMA-Canvas.ps1" -Port 0
```

For offline / air-gapped installation with a pre-staged NFI PUMA `7.1.0` Git bundle and wheelhouse, see [`docs/CANVAS_NATIVE_INSTALL.md`](docs/CANVAS_NATIVE_INSTALL.md). For an optional zero-phone software rehearsal (fixture-only), launch `Start-PUMA-Canvas-Demo.ps1 -Port 0`.

---

## Scope & honesty matrix (`0.5.0-beta.1`)

| Area | Status in `0.5.0-beta.1` |
| --- | --- |
| Windows x64 Normal authoring, Quick Run & offline installer | **Functional** (receipt-verified offline & online install) |
| Solo & concurrent 2-phone Android execution | **Functional** (observed on Moto G32 Android 13; broader device matrix ongoing) |
| Physical iOS execution | **Not supported on Windows** (requires macOS, Xcode, and WDA) |
| Non-Chrome messaging apps (WhatsApp, Signal, Telegram) | **Requires authenticated lab test accounts**; ongoing beta soak |
| DaVinci Phone Lanes chaining | **Functional** (`+ Next on…` and drop-to-chain); drag-to-retime & ripple delete planned for `0.6-beta` |
| Automated checks & CI | **151 Python tests + 46 JS syntax checks** + GitHub Actions workflow |
| Forensic parser verification & Run Journal | Planned for `0.6-beta` – `0.8` (not in `0.5.0-beta.1`) |

<p align="center">
  <img src="docs/media/03_help_guide.png" alt="Built-in offline PUMA Canvas Help Guide" width="900" />
</p>

---

## Documentation

[First run](GETTING_STARTED.md) · [User guide](USER_GUIDE.md) · [Installation & offline setup](docs/CANVAS_NATIVE_INSTALL.md) · [Troubleshooting](TROUBLESHOOTING.md) · [Known limitations](KNOWN_LIMITATIONS.md) · [Security policy](SECURITY.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)

PUMA Canvas is an independent companion tool and is **not** an official NFI product or endorsement. Never attach account credentials, handset serials, operational records, or unreviewed captures to issues.

[Licence: EUPL-1.2](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
