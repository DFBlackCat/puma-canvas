# PUMA Canvas User Guide

This guide covers **PUMA Canvas `0.5.0-beta.1`** on Windows x64 for generating mobile ground-truth and training data on Android devices, plus optional phone-free Demo mode. Check **Settings → Canvas version** for the installed version, or open **`/help.html`** inside Canvas for the built-in offline Help guide.

---

## 1. Workspace layout

The interface has three main areas:

- **Top toolbar:** Use **Phones**, **New**, **Save**, **Open**, **Run records**, **Export plan**, **Help**, **Sound**, and **Settings**. In **Normal** mode, click **Run** to execute via Quick Run on connected Android handsets (with an always-visible **Stop** button while a run is active). In **Demo · no phone**, click **Rehearse** to run sample fixtures without a handset. Click **Record** to open the optional live session recorder.
- **View switcher:** Switch freely between **Canvas**, **Step stack** (stage-grouped vertical list), and **Phone lanes** (DaVinci Resolve-style `Phone × Stage` timeline). All three views share the same topological execution order.
- **Canvas viewport:** An infinite dotted pan-and-zoom workspace. Bottom controls offer **-** / **100%** / **+** zoom, **Compact** / **Detailed** / **Technical** card density views, **Arrange** (automatic multi-phone Phone × Stage layout when 2+ phones are assigned), **Undo**, **Redo**, **Clear**, and **Canvas tools** (including **Select group** drag-box marquee with inline group renaming).
- **Left panel (Actions / Blueprints):** Search for actions or drop in reusable blueprints. Includes 23 original SVG app icons, persistent per-app card colours, and manual-activity inheritance (when filtered to a specific app, adding a Manual activity inherits that app name automatically).

---

## 2. Authoring scenarios and configuring actions

**Use named phone roles in reusable plans.** Open **Phones → Phone roles**, add roles such as *Sender* and *Receiver*, then click **Apply to plan**. Pick those roles in an action's **Executing phone**, its target phone, or a placed blueprint's phone slots. You can save a plan before assigning handsets. Before running, bind each role to a different registered phone and click **Save**. Nicknames, models, connection type, and ID endings help you tell identical handsets apart. Updating a role updates its linked steps in the current draft without altering past runs. A direct phone choice applies only to that card.

Portable exports keep the role names and clear local handset bindings so you can reuse the same scenario smoothly on another workstation.

### Add and connect actions

1. Select an action in the left **Actions** panel and drag it onto the canvas, or double-click empty canvas space to open quick search.
2. Pick the target handset directly from the **inline phone selector** inside any action or blueprint card (no double-click needed).
3. Drag from an action's output port (`○`) to another action's input port to create a directional edge.
4. Click the edge condition badge to cycle between `always`, `on_success`, and `on_failure`.
5. In **Phone lanes** (with 2+ phones), click **`+ Next on [Phone]`** on any card — or drop a card into **`+ Next stage`** — to chain cross-phone turns such as `Persona A → Persona B → Persona A` automatically.
6. Right-click any card during authoring or execution to log a note (for example, a dismissed prompt or notification).

### Configure an action card

1. Double-click an action card (or focus it and press `Enter`) to open its editor.
2. Set the target phone, account or recipient hints, plain-English inputs, and Magic Variables (`{x}`) referencing upstream outputs. Manually typed recipient values stay intact.
3. Expand **Execution & overrides** to adjust **Repeat**, **Wait before starting**, **Timeout**, **Retry count**, **Failure behaviour**, **Enforce pinned app version**, **Capture screenshot**, or **Record GTL log**.
4. Click **Apply** to commit your changes to the card.

> **Tip:** Unapplied edits display an amber **Unapplied** badge. Closing or switching cards before applying lets you choose **Keep editing**, **Discard edits**, or **Apply & close**.

### Switch card density views

| View | Purpose |
| --- | --- |
| **Compact** | Short labels for scanning large graphs quickly. |
| **Detailed** | Plain-English summaries of each step. |
| **Technical** | Raw application IDs, parameter keys, and version metadata. |

---

## 3. Blueprints and portable plans

- **Create a blueprint:** Select one or more connected actions (or the whole scenario) and click **Save as blueprint** in the **Blueprints** tab. Organise blueprints into books.
- **Use a blueprint:** Placed blueprint cards reference their pinned revision. Expand them inline (**Show actions** / **Hide actions**) or unlink them into standalone editable actions.
- **Export a portable plan:** Choose **Export plan → Portable plan (.json)** to replace local phone assignments with role names. Review the JSON before sharing if it contains names, URLs, messages, or identifiers.
- **Import a portable plan:** Choose **Open → Import a portable plan…**, assign each role to a local phone, review your inputs and contacts, and click **Save**. Editing an imported plan resets previous role mappings.

---

## 4. Built-in safeguards

- **Unsaved-work protection:** Any edit lights the **Save •** indicator and adds a `•` prefix to the browser tab title. Press `Ctrl+S` (or `Cmd+S`) to save inside Canvas. Closing the tab or switching scenarios prompts **Save & continue**, **Discard changes**, or **Cancel**.
- **Confirmation prompts:** **Clear plan** and deletions inside **Devices** ask for confirmation before removing items. Clearing the canvas never deletes saved scenarios, run history, or exported files.
- **Mixed-workflow guard:** Canvas blocks mixing physical handsets and `[SIMULATION]` fixtures in the same scenario and explains which card to reassign.
- **Control-flow options:** **Loop**, **Condition**, and **Parallel** blocks under **Canvas tools → Evolution & control flow** are currently disabled; use per-action **Repeat**, scenario **Repeat ×N**, and conditional edges instead.

---

## 5. Running scenarios and inspecting outcomes

### Explore with Demo mode first

Follow [Getting started](GETTING_STARTED.md) to launch `Start-PUMA-Canvas-Demo.ps1 -Port 0`. **Rehearse** runs one to twelve actions against bundled synthetic fixtures, supporting **Get brightness** and Google Chrome **Visit URL new tab** on `https://example.test` (with `/missing` demonstrating a failed step).

If a scenario changes in another browser tab while you edit, save your current draft as a portable copy before reloading the newer revision.

### Run live on Android (Quick Run and optional strict profiles)

In **Normal** mode, open **Phones → Find connected phones** with `adb` on `PATH` and Appium running on `127.0.0.1:4723`. Assign phones on your cards, click **Save**, and click **Run** to open **Review run**.

Quick Run lets you confirm your target phone(s) in one tick, acknowledge any one-time app-version drift prompt, and launch straight away. Cooperative device locks, exact saved-plan approval, single-use receipts, no automatic retry, always-visible **Stop**, and sticky quarantine (cleared via **Phone checked — clear hold** after checking the phone) stay active behind the scenes. Optional strict bench profiles remain available via `Start-PUMA-Canvas.ps1 -ReviewedBenchProfileSha256 ...`.

| Option | What it does on Android |
| --- | --- |
| **Run complete scenario** | Runs the entire saved plan across its assigned Android handset(s). |
| **Run selected actions** | Runs only the selected actions and their prerequisites. |
| **Step through scenario** / **Repeat scenario** | Use **Run complete scenario** or per-action **Repeat** for repeated Android steps. |

**Phone Lanes** mirrors the inherited `Phone × Stage` execution order: cards in the same stage column run concurrently on different phones, and the next column right runs after that stage finishes. During execution, any step running longer than `60s` shows a floating **`?`** prompt so you can record a dismissed notification, stop the run, or dismiss the alert and reopen it via **`? Slow`**.

### Review results on the canvas and in the inspector

- **Read-only execution overlay:** When showing results from a finished run, the canvas locks read-only so you do not edit over result badges by accident. Click **Edit canvas** (or dismiss the overlay) to keep editing.
- **Execution inspector (`Inspect run`):** Shows runner status, captured artefacts (`Screenshot`, `GTL`, `results.json`, console log), timestamps (`Host clock (UTC)` plus your selected timezone), and optional human review tags (**I observed the intended activity**, **The intended activity did not occur**, or **Unable to confirm**).
- **Batch review:** Batch confirmation skips failed, earlier-failed, and previously rejected attempts so you can inspect them individually.

---

## 6. Run history, exports, and live recording

- **Run history (`Run records`):** Browse and filter every past run across scenarios, including failed or cancelled runs and runs whose original draft changed or was deleted. Reopen inspection, finish pending review notes, duplicate the preserved scenario revision into a new draft, or export files.
- **Beautified exports:** Click **Export evidence** from **Run records** or **Inspect run** to download formatted **CSV**, **Excel workbook (.xlsx)** (navy banners, autofilters, colour-coded status badges, key columns leftmost, full `>= 27`-character date widths), **JSONL**, **Execution manifest (.json)**, individual captured artefacts, or a **Complete evidence package (.zip)** containing `OPEN-FIRST.html` and `SHA256SUMS.txt`. Pick any of **419 offline IANA timezones** (default **UK `Europe/London`**, day-first `dd/mm/yyyy`) in **Settings** or inside the **Export** dialog; canonical ISO UTC stays intact in `manifest.json` and `activities.jsonl`.
- **Live session recorder (`Record`):** Open the session panel to log automated steps alongside manual notes in chronological order and export beautified session `.xlsx` / `.csv` sheets.

---

## 7. Check a saved ZIP package offline

1. Use **Open → Check a saved package…** for ZIP files up to `24 MiB`, or run the standalone Python checker below with no Canvas server running.
2. Extract to a new folder and open **OPEN-FIRST.html** for a clean browsable summary of actions, captured files, and saved inputs.

From the folder containing `check_package.py`:

```powershell
py -3.12 .\check_package.py .\your-run.zip
```

Optional flags: `--sha256 VALUE --run-id ID --scenario-id ID --revision NUMBER`.
- **Exit 0:** All supported file hashes, manifests, and event logs match.
- **Exit 2:** Mismatch, unreadable file, or unsupported input.
- **Exit 3:** Missing or incomplete archive contents.

The checker inspects archive hashes, event logs, IDs, revisions, and machine-readable activity rows without running the package contents (limits: `384 MiB` archive, `64 MiB` per member).

To export multiple attempts from the same run into a single `.pumax` bundle, click **Export several attempts from this run**, select `2–24` attempts, and download the bundle. Each attempt keeps its own event ledger and digest (screenshots and view-tree files are not included in `.pumax` bundles).

To generate a reproducible local reference picture for authoring exercises, see [Prepare a test image](docs/PREPARED-TEST-IMAGE.md).
