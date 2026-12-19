# PUMA Canvas User Guide

This guide covers **PUMA Canvas `0.5.0-beta.1`** on Windows x64 (**Android physical execution** + optional Demo mode). Check **Settings → Canvas version** for the installed version, or open **`/help.html`** inside Canvas for the built-in offline Help guide. A saved draft, a local rehearsal, and a physical run are distinct records.

---

## 1. Workspace layout

The interface is divided into three areas:

- **Top toolbar:** Use **Phones**, **New**, **Save**, **Open**, **Run records**, **Export plan**, **Help**, **Sound**, and **Settings**. In **Normal** mode, click **Run** to execute via Quick Run on connected Android test handsets (with an always-visible **Stop** button during active runs). In **Demo · no phone**, use **Rehearse** against synthetic fixtures. **Record** opens the optional session log panel.
- **View switcher:** Switch freely between **Canvas**, **Step stack** (stage-grouped vertical list), and **Phone lanes** (DaVinci Resolve-style `Phone × Stage` multi-phone timeline). All three views inherit the exact same topological execution order.
- **Canvas viewport:** An infinite dotted pan-and-zoom workspace. Bottom controls provide **-** / **100%** / **+** zoom, **Compact** / **Detailed** / **Technical** card density views, **Arrange** (multi-phone Phone × Stage layout when 2+ phones are assigned), **Undo**, **Redo**, **Clear**, and **Canvas tools** (including **Select group** drag-box marquee with inline group renaming).
- **Left panel (Actions / Blueprints):** Search for an action or choose a reusable blueprint. Includes 23 original SVG app cues, persistent per-app card colours, and manual-activity inheritance (when filtered to a specific app, adding a Manual activity inherits that app name automatically).

---

## 2. Authoring scenarios and configuring actions

**Use named phones in a reusable plan.** Open **Phones → Phone roles**; add roles such as *Sender* and *Receiver*, then **Apply to plan**. Choose those roles in the action’s **Executing phone**, its target phone if needed, or a placed Blueprint’s phone slots. You can save without assigning handsets. Before running, assign each role to a different registered phone and save. Use the displayed handset nickname, model, connection and ID ending to distinguish identical models. Switching a role updates its linked steps in this draft, not saved runs. A direct phone choice applies only to that step.

A portable export keeps the role names and clears local assignments. On another workstation, deliberately bind its own test phones; no previous run approval travels with the file.


### Add and connect actions

1. Select an action in the left **Actions** panel, drag it onto the canvas, or double-click empty canvas space to open quick search.
2. Pick the target handset directly from the **inline phone selector** inside any action or blueprint card (no double-click required).
3. Drag from an action's output port (`○`) to another action's input port to create a directional edge.
4. Select the edge condition badge to cycle between `always`, `on_success`, and `on_failure`.
5. In **Phone lanes** (2+ phones), use **`+ Next on [Phone]`** on any card — or drop into **`+ Next stage`** — to chain cross-phone turns (`Persona A → Persona B → Persona A`) automatically.
6. Right-click any card during authoring or execution to log an operator-reported dismissed prompt / notification note.

### Configure an action card

1. Double-click an action card or focus it and press Enter to edit it.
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

- **Create a blueprint:** Select one or more connected actions (or the entire scenario) and select **Save as blueprint** in the **Blueprints** tab. Organise saved blueprints in its books.
- **Use a blueprint:** Placed blueprint cards run against their pinned revision. You can expand them inline (**Show actions** / **Hide actions**) or unlink them into standalone editable actions.
- **Export a portable scenario:** Choose **Export plan → Portable plan (.json)** to replace local phone assignments with roles. Check the JSON for names, URLs, messages, identifiers and secrets. This is not anonymisation.
- **Import a portable scenario:** Choose **Open → Import a portable plan…** and assign each role to a local phone. Check the content, permissions, accounts and recipients again. A moved plan is a new draft: it cannot carry its author’s permission for changes on a different bench. Save it before relying on it. Editing the import invalidates previous mappings.

---

## 4. Built-in safeguards

- **Unsaved-work protection:** Any edit lights up the **Save •** dot and prefixes the browser tab title with `•`. Press `Ctrl+S` (or `Cmd+S`) to save inside Canvas. Closing the tab triggers a browser confirmation prompt; selecting **New**, another saved plan in **Open**, **Duplicate scenario**, or evolutionary replacement prompts **Save & continue**, **Discard changes**, or **Cancel**.
- **Destructive-action confirmation:** Selecting **Clear plan** or deleting accounts, recipients, or personas in the **Devices** modal requires explicit confirmation. Saved scenarios, historical runs, and captured evidence are never deleted by clearing the canvas.
- **Mixed-workflow blocking:** Assigning both physical handsets and `[SIMULATION]` fixtures in the same scenario is blocked fail-closed. Canvas disables **Run** and displays an explanatory banner.
- **Disabled controls:** Unsupported control-flow blocks (**Loop**, **Condition**, **Parallel** under **Canvas tools → Evolution & control flow**) remain visibly disabled and point to supported alternatives (**Repeat**, **Repeat ×N**, and conditional edges).

---

## 5. Running scenarios and inspecting outcomes

### Try a local exercise first

Follow [First run](GETTING_STARTED.md). **Rehearse** uses one to twelve individual actions with manual review on the supplied fixtures, no repetitions, automatic retries, extra waits, advanced overrides or physical fallbacks. It recognises only **Get brightness** and Google Chrome **Visit URL new tab** on `https://example.test` with a simple path. `/missing` is an intentional failure. No other web address is opened. You can still work on other definitions without pretending to execute them.

If a plan changes during a check, or another tab saves a newer revision, pause. Preserve your current work as a separate portable definition before loading the saved revision. Compare the two plans before resubmitting. If a save is already in progress, later edits still need saving.

### Physical Android execution (Quick Run & optional strict bench profiles)

In **Normal** mode, click **Phones → Find connected phones** with `adb` on `PATH` and Appium running on `127.0.0.1:4723`. Assign phones on your cards, **Save** the scenario, and click **Run** (**Review run**). Quick Run lets you confirm **`TEST DEVICE ONLY`** in one tick, acknowledge any one-time app-version drift warning, and start immediately — while keeping cooperative ownership locks, exact saved-plan SHA approval, single-use receipts, no automatic retry, always-visible **Stop**, and sticky quarantine (recoverable via **Phone checked — clear hold** after inspecting the handset) enforced. Strict bench-profile launches remain supported optionally via `Start-PUMA-Canvas.ps1 -ReviewedBenchProfileSha256 ...`.

| Choice | What it does in Normal with physical Android phones |
| --- | --- |
| **Run complete scenario** | Runs the whole saved plan across its assigned Android handset(s) after explicit pledge confirmation. |
| **Run selected actions** | Checks and scopes execution to the selected actions and their prerequisites. |
| **Step through scenario** / **Repeat scenario** | Use **Run complete scenario** or per-action **Repeat** for repeated physical Android steps. |

**Phone Lanes** displays the inherited `Phone × Stage` execution order (same column runs concurrently on different phones; next column right runs strictly after). Always inspect the saved run record for exact timing, receipts, and outcomes. During execution, any step taking longer than `60s` displays a floating **`?`** prompt so you can log a dismissed notification, stop the run, or dismiss and reopen via `? Slow`.

### Review outcomes on the canvas and in the inspector

- **Read-only execution overlay:** While displaying results from a finished run, the canvas locks read-only so you cannot accidentally edit beneath outcome badges. Select **Edit canvas** (or dismiss the overlay) to resume editing.
- **Execution inspector (`Inspect run`):** Separates runner return status, captured artefacts (`Screenshot`, `GTL`, `results.json`, console log), timing provenance (`Host clock (UTC)`), practitioner confirmation (**I observed the intended activity**, **The intended activity did not occur**, or **Unable to confirm**), and **Independent verification**.
- **Batch review safeguard:** Batch confirmation automatically excludes failed, earlier-failed, and previously rejected attempts so you review them individually.

---

## 6. Execution history, exports, and ground-truth recording

- **Execution history (**Run records**):** Browse and filter all historical runs across scenarios, including failed or cancelled runs and runs whose editable scenario was later modified or deleted. From any run, you can reopen read-only inspection, finish pending reviews, duplicate the preserved scenario revision into a new draft, or export artefacts.
- **Recorder-independent exports:** Choose **Export evidence** from **Run records**, or open **Inspect run** and choose its export to download beautified **CSV**, **Excel workbook (.xlsx)** (navy banners, autofilters, traffic-light badges, key columns leftmost, full `>= 27`-char date widths), **JSONL**, **Execution manifest (.json)**, individual native artefacts, or a **Complete evidence package (.zip)** with `OPEN-FIRST.html` and `SHA256SUMS.txt`. Select any of **419 offline IANA timezones** (default **UK `Europe/London`**, day-first `dd/mm/yyyy`) in **Settings** or directly inside the **Export** dialog; canonical ISO UTC remains preserved in `manifest.json` and `activities.jsonl`.
- **Ground-truth recorder (`Record`):** Open the optional live session panel to log automated scenario steps alongside manual practitioner observations in chronological order.


## 7. Check a saved run

1. Keep the original full run ZIP and its run ID, plan ID, revision and ZIP hash separately. Use **Open → Check a saved package…** for packages up to 24 MiB, or use the standalone Python checker below.
2. After checking the package and source, extract to a fresh folder. Open **OPEN-FIRST.html**. The report is a view of the recorded work, not an independent witness. Compare the action-level result, files and original frozen inputs, including failures. Do not rely on a colour or summary alone.
3. Review source and result separately. An unobserved return, a practitioner’s observation, an independent result and a forensic tool’s decoded record are different claims. A UI tick does not prove delivery or database persistence.

From the folder containing `check_package.py`, with Python 3.12 and no Canvas server:

```powershell
py -3.12 .\check_package.py .\your-run.zip
```

Add `--sha256 VALUE --run-id ID --scenario-id ID --revision NUMBER` with the values retained independently. **Exit 0** means the supported checks agree. **Exit 2** means conflict, unreadable or unsupported input. **Exit 3** means missing or incomplete material. Resolve a 2 or 3 before relying on a package. A failed exercise can be faithfully recorded and return 0.

The checker reads a full candidate run package without executing the material. It compares the files and linked event logs, IDs, revision, machine-readable activity rows and retained digests. For the two built-in exercises it also checks the fixture output against its known answer. It does not independently regenerate the spreadsheet, HTML or CSV, evaluate a live app, establish the absence of missing events, or sign the export. It has size limits (384 MiB archive, 64 MiB member and smaller per-record limits). A package that cannot be checked needs manual investigation.

To carry more than one attempt from the same checked run, open **Export several attempts from this run**, select 2–24 distinct attempts, then download a `.pumax` collection. Each carries its original ledger and separate digest, bound to the same source run ZIP and saved revision. The collection is not evidence that every planned activity happened. The attempts keep their own ledger order; Canvas does not align device clocks or merge a timeline. Screenshot and view-tree files are not included in this collection. When using `verify-chain`, compare a separately retained collection manifest digest with `--expect-manifest`; there is no single collection ledger head.

To generate and download a reproducible local reference picture, see [Prepare a test image](docs/PREPARED-TEST-IMAGE.md). It does not send anything to a phone.
