# PUMA Canvas User Guide

This guide describes the core workflows present in PUMA Canvas (`0.1.0-alpha.0`).

---

## 1. Workspace Layout

- **Top Toolbar:** Device switcher pill (`Devices`), Scenario title input, `New`, `Save` (shows an amber dot when unsaved changes exist), `Save as blueprint`, `Load`, `Runs` (with pending-review badge), `Device execution disabled` indicator (when active), Readiness status pill, split `Run` / `▾` mode selector, `Inspect run`, and `Record`.
- **Canvas Viewport:** Infinite dotted pan/zoom workspace (`Zoom -` / `100%` / `Zoom +`, `Compact` / `Detailed` / `Technical` density views, `Arrange`, `Undo`, `Redo`, `Clear`, and `...` Canvas menu).
- **Right-Hand Inventory Shelf (`Actions` / `Blueprints`):** Searchable Native catalogue grouped by platform (`Android`, `iOS`) and reusable blueprint books. Selecting `Manage` opens **Applications & Integrations** (package inspection, compatibility checks, JSON bundle export; Custom pack imports remain disabled in `--native-only`).

---

## 2. Authoring Scenarios & Configuring Actions

- **Adding Actions:** Click an action in the right-hand shelf, drag it onto the canvas, or double-click empty canvas space for quick search.
- **Conditional Edges:** Connect output ports (`○`) to input ports; click the condition badge on an edge to cycle `always`, `on_success`, and `on_failure`.
- **Natural-Language Configuration Card:** Double-click any action card to open the contextual editor:
  - Displays device target, account/recipient hints (manual recipient text is preserved rather than silently overwritten), primary inputs in plain English, and Magic Variables (`{x}`) linking outputs from upstream steps.
  - Expand **Execution & overrides** to override `Repeat`, `Wait before starting`, `Timeout`, `Retry count`, `Failure behaviour`, `Enforce pinned app version`, `Capture screenshot`, or `Record GTL log`.
  - Unapplied card edits trigger an amber **`Unapplied`** pill and inline prompt (`Keep editing`, `Discard edits`, `Apply & close`) before closing or switching cards.
- **Density Views:**
  - `Compact` — lightweight labels when surveying large graphs.
  - `Detailed` — natural-language action summaries.
  - `Technical` — raw app IDs, field keys, and version metadata.

---

## 3. Blueprints & Portable Scenarios

- **Creating Blueprints:** Select one or more connected actions (or the full scenario) and click **Save as blueprint**. Organise blueprints inside **Blueprint books** in the right-hand shelf.
- **Pinning & Expanding:** Placed blueprint cards execute against their pinned revision, can expand inline (**Show actions** / **Hide actions**), and can be unlinked back into standalone editable actions.
- **Portable Scenario Share (`...` menu):** `Export portable (roles)` strips local device serials, account logins, and recipient PII into abstract device roles (`role_id`). On import (`Import portable`), Canvas asks you to bind each role explicitly to your own local targets.

---

## 4. Safeguards & Preventative Controls

- **Unsaved Work Protection:** Changing the graph or scenario name illuminates the **`Save •`** dot and prefixes the browser title (`•`). `Ctrl+S` / `Cmd+S` saves directly inside Canvas. Reloading/closing the browser prompts confirmation, and `New`, `Load`, `Duplicate scenario`, or evolutionary replacement prompts `Save & continue`, `Discard changes`, or `Cancel`.
- **Confirmation on Destructive Actions:** Clearing the canvas (`Clear`) and deleting accounts, recipients, or personas (`Devices` modal) require explicit confirmation explaining what changes and reminding you that saved scenarios, historical runs, and captured evidence remain intact.
- **Mixed Workflow Prevention:** Assigning both physical handsets and synthetic fixtures within the same scenario is blocked fail-closed (`Run` and execution-mode triggers disabled with a red explanatory banner).
- **Unavailable Controls:** Unsupported block types (`Loop`, `Condition`, `Parallel` under `... -> Evolution & control flow`) remain visibly disabled with honest guidance toward supported alternatives (`Repeat`, `Run ×N`, edge conditions).

---

## 5. Executing & Inspecting Results

- **Execution Modes (`▾` next to `Run`):**
  - `Run complete scenario` — runs eligible actions sequentially in topological order.
  - `Step through scenario` — steps one action at a time with explicit confirmation per physical step.
  - `Repeat scenario ×N` — runs the entire scenario `2..50` times, retaining individual repetition outcomes and partial evidence (an earlier failure or practitioner rejection is never masked by a later pass).
  - `Run selected actions` — validates prerequisites for selected boxes.
- **Execution Overlay Lock:** When viewing a finished run on the canvas, the graph locks read-only to prevent silent editing beneath outcome badges. Click **Edit canvas** (or close the overlay) to clear badges and resume editing.
- **Execution Inspector (`Inspect run`):** Separates runner execution outcome, captured artefacts (`Screenshot`, `GTL`, `results.json`, console log), timing provenance (`Host clock (UTC)`), practitioner confirmation (`I observed the intended activity`, `The intended activity did not occur`, `Unable to confirm`), and `Independent verification`. Batch review automatically excludes failed, earlier-failed, or previously rejected items so they are reviewed deliberately one by one.

---

## 6. Execution History, Recorder & Exports

- **Execution History (`Runs`):** Filter all historical runs across scenarios (including failed, cancelled, or runs whose original scenario was later edited or deleted), reopen read-only inspection, complete pending reviews later, duplicate a historical scenario revision into a fresh editable draft, or export directly.
- **Exports (Recorder-Independent):** Choose **CSV**, **Excel workbook (.xlsx)**, **JSONL**, **Execution manifest (.json)**, individual raw artefacts, or **Complete evidence package (.zip)** containing artefacts plus `SHA256SUMS.txt`. All synthetic fixtures carry explicit `[SIMULATION]` / `is_synthetic_simulation` attribution.
- **Ground-Truth Recorder (`Record`):** Optional live log panel for mixing automated scenario steps and manual practitioner observations in chronological order.
