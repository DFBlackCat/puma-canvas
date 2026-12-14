# PUMA Canvas User Guide

This guide covers the core authoring, safeguard, execution, review, and export workflows in PUMA Canvas (`0.1.0-alpha.1`).

---

## 1. Workspace layout

The interface is divided into three areas:

- **Top toolbar:** Contains the **Devices** switcher pill, scenario title field, **New**, **Save** (shows an amber dot when unsaved changes exist), **Save as blueprint**, **Load**, **Runs** (with pending-review badge), **Device execution disabled** badge (in Demonstration mode), readiness indicator, split **Run** / **▾** menu, **Inspect run**, and **Record**.
- **Canvas viewport:** An infinite dotted pan-and-zoom workspace. Bottom controls provide **-** / **100%** / **+** zoom, **Compact** / **Detailed** / **Technical** card density views, **Arrange**, **Undo**, **Redo**, **Clear**, and the **...** canvas menu.
- **Right-hand shelf (`Actions` / `Blueprints`):** Lists the searchable Native action catalogue grouped by platform (**Android**, **iOS**) and your reusable blueprint books. Selecting **Manage** opens **Applications & Integrations** for package inspection, compatibility checks, and JSON bundle export. Custom pack imports remain disabled in `--native-only` mode.

---

## 2. Authoring scenarios and configuring actions

### Add and connect actions

1. Select an action in the right-hand **Actions** shelf, drag it onto the canvas, or double-click empty canvas space to open quick search.
2. Drag from an action's output port (`○`) to another action's input port to create a directional edge.
3. Select the edge condition badge to cycle between `always`, `on_success`, and `on_failure`.

### Configure an action card

1. Double-click any action card to open its contextual configuration card.
2. Set the target device, account or recipient hints, plain-English inputs, and Magic Variables (`{x}`) referencing outputs from upstream steps. Manually entered recipient text is preserved rather than overwritten.
3. Expand **Execution & overrides** to adjust `Repeat`, `Wait before starting`, `Timeout`, `Retry count`, `Failure behaviour`, `Enforce pinned app version`, `Capture screenshot`, or `Record GTL log`.
4. Select **Apply** to commit changes to the card.

> **Note:** Unapplied edits display an amber **Unapplied** badge. Closing or switching cards before applying prompts you to **Keep editing**, **Discard edits**, or **Apply & close**.

### Switch card density views

| View | Purpose |
| --- | --- |
| **Compact** | Short labels for surveying large graphs. |
| **Detailed** | Natural-language summaries of each step. |
| **Technical** | Raw application IDs, parameter keys, and version metadata. |

---

## 3. Blueprints and portable scenarios

- **Create a blueprint:** Select one or more connected actions (or the entire scenario) and select **Save as blueprint**. Organise saved blueprints inside **Blueprint books** in the right-hand shelf.
- **Use a blueprint:** Placed blueprint cards run against their pinned revision. You can expand them inline (**Show actions** / **Hide actions**) or unlink them into standalone editable actions.
- **Export a portable scenario:** Open **...** → **Export portable (roles)** to strip local device serials, account logins, and recipient PII into abstract device roles (`role_id`).
- **Import a portable scenario:** Open **...** → **Import portable** and bind each abstract role explicitly to a local target device.

---

## 4. Built-in safeguards

- **Unsaved-work protection:** Any edit lights up the **Save •** dot and prefixes the browser tab title with `•`. Press `Ctrl+S` (or `Cmd+S`) to save inside Canvas. Closing the tab triggers a browser confirmation prompt; selecting **New**, **Load**, **Duplicate scenario**, or evolutionary replacement prompts **Save & continue**, **Discard changes**, or **Cancel**.
- **Destructive-action confirmation:** Selecting **Clear** or deleting accounts, recipients, or personas in the **Devices** modal requires explicit confirmation. Saved scenarios, historical runs, and captured evidence are never deleted by clearing the canvas.
- **Mixed-workflow blocking:** Assigning both physical handsets and `[SIMULATION]` fixtures in the same scenario is blocked fail-closed. Canvas disables **Run** and displays an explanatory banner.
- **Disabled controls:** Unsupported control-flow blocks (**Loop**, **Condition**, **Parallel** under **...** → **Evolution & control flow**) remain visibly disabled and point to supported alternatives (**Repeat**, **Repeat ×N**, and conditional edges).

---

## 5. Running scenarios and inspecting outcomes

### Choose an execution mode

Open the **▾** menu beside **Run** to select a mode:

| Mode | Behaviour |
| --- | --- |
| **Run complete scenario** | Runs eligible steps sequentially in topological order. |
| **Step through scenario** | Runs one action at a time and requires explicit confirmation before each physical step. |
| **Repeat scenario ×N** | Repeats the full scenario `2` to `50` times. Retains every repetition's outcome and partial evidence; a later pass never masks an earlier failure or rejection. |
| **Run selected actions** | Validates prerequisites and runs only the selected cards. |

### Review outcomes on the canvas and in the inspector

- **Read-only execution overlay:** While displaying results from a finished run, the canvas locks read-only so you cannot accidentally edit beneath outcome badges. Select **Edit canvas** (or dismiss the overlay) to resume editing.
- **Execution inspector (`Inspect run`):** Separates runner return status, captured artefacts (`Screenshot`, `GTL`, `results.json`, console log), timing provenance (`Host clock (UTC)`), practitioner confirmation (**I observed the intended activity**, **The intended activity did not occur**, or **Unable to confirm**), and **Independent verification**.
- **Batch review safeguard:** Batch confirmation automatically excludes failed, earlier-failed, and previously rejected attempts so you review them individually.

---

## 6. Execution history, exports, and ground-truth recording

- **Execution history (`Runs`):** Browse and filter all historical runs across scenarios, including failed or cancelled runs and runs whose editable scenario was later modified or deleted. From any run, you can reopen read-only inspection, finish pending reviews, duplicate the preserved scenario revision into a new draft, or export artefacts.
- **Recorder-independent exports:** Select **Export** from **Runs** or **Inspect run** to download **CSV**, **Excel workbook (.xlsx)**, **JSONL**, **Execution manifest (.json)**, individual native artefacts, or a **Complete evidence package (.zip)** with `SHA256SUMS.txt`. Synthetic runs retain explicit `[SIMULATION]` and `is_synthetic_simulation` markers in every format.
- **Ground-truth recorder (`Record`):** Open the optional live session panel to log automated scenario steps alongside manual practitioner observations in chronological order.
