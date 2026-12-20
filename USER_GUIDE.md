# PUMA Canvas User Guide

This guide covers **PUMA Canvas `0.6.0-beta.2`** on Windows x64 for building, running, reviewing, and exporting mobile activity scenarios on Android phones, plus optional phone-free Demo mode. Check **Settings → About & compatibility** for your installed version, or open **`/help.html`** inside Canvas for the built-in offline Help guide.

---

## 1. Workspace layout

Use the top bar switcher (**Build** | **Journal**) or the **PUMA Suite** menu (`▦` top-left) to move between workspaces:

- **Build** — visual planning (**Canvas**, **Step stack**, **Phone lanes**), phone/account setup, and live Android **Quick Run**.
- **Journal** — **PUMA Journal** for reviewing executed and manual entries, inspecting screenshots/logs without leaving the page, recording notes/verdicts (auto-saved), and exporting bundles.
- **Utilities** — **Phones** (with live connection indicator), **Help**, and **Settings** (global timezone, theme options, and **Smart snap** toggle).

---

## 2. Authoring in Build

### Named phone roles and shared blueprints
Open **Phones → Phone roles**, add abstract roles such as *Phone A* and *Phone B*, and assign them on cards or inside reusable blueprints. Portable exports clear local phone bindings so a colleague can drop your blueprint onto a blank canvas, click **Auto-assign connected phones** (or **Swap phones**), confirm logins inline if needed, and run right away without hunting through a wall of errors.

### Smart snap & three linked views
- **Smart snap on click** (default on in **Settings → General & Timezone → Canvas authoring**): placing an action or blueprint advances cleanly to the next slot on **Canvas**, **Step Stack**, and **Phone Lanes**.
- **Canvas:** Drag actions or blueprints, pick phones inline on each card, draw selection groups, and click **Arrange** for multi-phone layouts.
- **Phone Lanes:** DaVinci-style `Phone × Stage` timeline with sticky stage headers, SVG cross-track links, drag-to-retime, ripple delete, track lock/mute, `+ Next on [Phone]` chaining, and **18-stage blueprint expansion**. Cards on the target handset carry a dashed **Receiving** badge so sender actions and receiving phones stay unmistakable. Scroll horizontally across stages with your mouse wheel — live run updates preserve your exact scroll position.
- **Step Stack:** Vertical stage-grouped overview with `After S# · Phone` links and collapsible blueprint expansion.

### Configure an action card
1. Click an action card to open its drawer.
2. Choose the phone, accounts/recipients (with searchable package/app dropdowns and cross-phone recipient lookup), and plain-English inputs.
3. Expand **Execution & overrides** to set **Repeat**, **Wait before starting**, **Timeout**, **Failure behaviour**, **Enforce pinned app version**, **Capture screenshot**, or **Record GTL log**.
4. Click **Apply**. Unapplied edits show an amber **Unapplied** badge and prompt before closing.

---

## 3. Running live on Android (Quick Run)

1. Connect your Android handset(s) over USB or Wireless ADB (`adb devices` shows `device`) and start Appium on `127.0.0.1:4723`.
2. Click **Save**, then click **Run** to open **Review run** (Quick Run rescans connected phones automatically).
3. Tick the phone confirmation, acknowledge any one-time app-version drift prompt if shown, and start the run.
4. Watch live spinners, elapsed timers, and colour-coded status borders. Click **Stop** anytime. Steps running past `60s` display a floating **`?`** prompt so you can note a dismissed prompt or stop the run.

**Safeguards behind the scenes:** cooperative device locks, saved-plan approval, no automatic retry once an action starts, and logged one-shot Phase-1 app-restart recovery (`app_restarted_pre_activity`) if an app opens on an unrecognised screen before an action begins. Standard Quick Run shows a non-blocking notice on teardown anomalies instead of locking your phone; optional strict bench profiles (`-ReviewedBenchProfileSha256`) keep pause-until-cleared holds active.

---

## 4. Reviewing and exporting in PUMA Journal

### Calm one-pane default (**Clean** view)
**Journal** opens as a single clean table (`Date & Time`, `Phone`, `App`, `Activity`, `Evidence`, `Status`, `Notes`) with zero clutter:
- **Execution vs verdict:** Execution pills (`Ran · awaiting review`, `Ran · passed`, `Attempted · failed`, `Not run (skipped)`, `Manual entry`) stay separate from your independent verdict (`Confirmed`, `Partial`, `Failed`, `Unable`, `Unreviewed`).
- **View ▾ menu:** Switch between **Clean**, **Detailed**, and **Technical**; **Ledger**, **Run-Step**, and **App-Grouped** layouts; **Light / Dark / Auto** theme; and display toggles such as **Hide not-run (skipped) entries** or **Hide archived phone lifecycles**.
- **Columns & filtering:** Drag column headers left or right to reorder, drag column edges to resize, filter inside any column header (multi-select for Phones, Apps, and Outcomes), or click **Reset filters**.
- **Side panels on demand:** Open **Inspector** or the **Runs & Sessions** tree only when you want them; press `Esc` to close.

### Evidence without new tabs + auto-save
- **Hover-Peek:** Hover any evidence chip for a fast non-blocking preview.
- **Split View & Full View:** Click an evidence chip to inspect screenshots (zoom/pan, `Prev/Next`, SHA-256 verify) alongside scrollable **GTL logs** — no extra browser tabs needed.
- **Smart auto-save:** Typing notes or changing verdicts saves automatically in place and flushes cleanly when you click **Close split**, click back onto the Journal grid, or click **Save & exit**. Clicking **Edit…** or **Mark invalid…** opens cleanly above Split View with your latest text preserved.

### Dual clocks & version tracking
- **Journal** displays your global timezone (configured once in **Settings**, default **UK `Europe/London`**) alongside non-blocking drift chips if a phone's clock differs from PC time. Both timestamps export as separate columns.
- When an app or OS updates on a connected handset, confirm the install date in **Phones** so your record stays up to date. Archiving a phone lifecycle cleanly separates past histories before wiping or repurposing a handset.

### Multi-phone Export Hub
Click **Export** in **Journal** to select one or more phones or runs and download:
- **Excel workbook (`.xlsx`)** and **CSV (`.csv`)** with separate local Journal and device-clock columns, autofilters, colour-coded badges, and formula-injection protection.
- **HTML dossier (`gtd-dossier.html`)** — self-contained, print-ready summary.
- **CASE/UCO JSON-LD (`gtd-provenance.jsonld`)** — vendor-neutral graph-linked timeline for automated tools.
- **Full ZIP bundle (`.zip`)** — includes `OPEN-FIRST.html`, captured screenshots/logs, `manifest.json`, and `SHA256SUMS.txt`.

---

## 5. Offline Demo mode and package checks

- Launch `Start-PUMA-Canvas-Demo.ps1 -Port 0` to explore **Build** and **Journal** without a phone or Appium.
- Verify any exported ZIP package offline with:
  ```powershell
  py -3.12 .\check_package.py .\your-run.zip
  ```
  Exit `0` means hashes and manifests match; `2` flags a mismatch or unreadable input; `3` flags missing files.
