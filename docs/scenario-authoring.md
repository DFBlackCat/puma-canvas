# Scenario authoring

This guide covers authoring single-phone and multi-phone scenarios inside the **Build** workspace of PUMA Canvas `0.8.0-beta.7`. For execution modes, monitoring, and recovery, see [Execution and recovery](execution-and-recovery.md).

## Three linked planning views

One topological stage sequence (`ui/modules/plan-sequence.js`) drives three synchronised views from the top bar switcher:

- **Canvas:** Infinite pan-and-zoom node graph with marquee selection, selection groups (**Ctrl**+**G**), drag-and-drop actions and blueprints, directional connectors with cycle detection, inline device selectors on each card, **Smart snap on click** (default on in **Settings** > **General & timezone**), and multi-phone **Arrange**.
- **Step stack:** Vertical stage-grouped list showing concurrent stages, target phone colours, `After S# · Phone` dependency badges, and collapsible blueprint expansion.
- **Phone lanes:** Horizontal `Phone × Stage` timeline with sticky stage ruler, ordered tracks, live playhead, SVG cross-track Bezier connectors, drag-to-retime, ripple delete, track **Lock** and **Mute**, `+ Next on [Phone]` cross-phone chaining, and **Add step** buttons. Vertical mouse-wheel scrolling maps to horizontal timeline panning while preserving scroll position during live run updates.

Multi-stage blueprints expand across their execution stages in **Phone lanes** and **Step stack** with a collapse toggle. Steps targeting a receiving handset carry a dashed **Receiving** badge so sender actions and receiving handsets remain visually distinct.

**Phone lanes** requires steps assigned to at least two phones before activating.

## Inventory sidebar

The left sidebar (`#inventory`, toggleable or focused with `/`) provides two tabs:

- **Actions:** Searchable catalogue of actions loaded from the pinned NFI PUMA `7.1.0` runtime (or `docs/puma_app_capabilities.json` metadata). Filter by platform (**All platforms**, **Android**, **iOS**), origin (**All origins**, **Native**, **Custom** – restricted in Native-only installs), and **Can follow this step** sequence compatibility. Includes a draggable **Manual activity** chip (`manual_checkpoint`, hidden in Demo mode) and **Manage** to inspect app compatibility and read-only upstream update status.
- **Blueprints:** Breadcrumb navigation across blueprint books, **Grid** or **List** layout, **Import** (`PUMABP1:` or JSON), **Save as blueprint**, **+ New blueprint book**, and a **Generate / Import** shortcut that opens **Library** > **Datasets & Packs**.

## Configuring action cards

Select any card on **Canvas**, **Step stack**, or **Phone lanes** to open the docked step inspector (`#node-card`):

1. Confirm or change the assigned **Phone** or abstract **Phone role**.
2. Fill sentence-style action parameters. Unrecognised keys from imported or older scenarios are preserved inside **Unavailable parameters** with original JSON types and explicit confirmation-gated removal to prevent silent parameter loss.
3. For Google Maps coordinate parameters, open the **location** contextual picker (Leaflet `1.9.4` with offline canvas grid fallback when `PUMA_MAP_OFFLINE=1` is set). Other parameter picker types (contact, media, file, date, and duration) are not implemented.
4. Expand **Overrides & run settings** to configure:
   - Per-step **Repeat** count and delay (applies under complete scenario, selected actions, and repeat scenario runs; single-step mode runs one attempt).
   - **Wait before starting** delay, **Timeout**, **Max attempts**, and backoff.
   - **Failure behaviour (`on_failure`):** **Stop scenario**, **Continue branches**, or **Skip dependents**.
   - **Enforce pinned app version**.
   - **Capture screenshot** and **Record GTL log**.
5. Select **Apply** (or press **Ctrl**+**Enter**). Unapplied edits show an amber **Unapplied** badge and prompt before closing.

## Variables, bindings, and parameterisation

Select the variable picker inside any supported field (or enter template syntax directly):

- `{{node.<node_id>.<output>}}`: Binds a downstream input to an upstream node's captured output.
- `{{peer.<role_or_device>.<field>}}`: References a peer handset's identity or contact attribute in multi-phone scenarios.
- `{{seed}}`, `{{seq}}`, `{{rand_int}}`, and `{{rand_text}}`: Deterministic or run-scoped generator tokens resolved by `action_catalog.resolve_bindings()` and `puma_canvas/engine/variable_resolver.py`.

Type compatibility is checked before execution. Unresolved bindings fail validation rather than substituting empty values.

## Edge conditions and control flow

Connect nodes by dragging from an output port to an input port. Cycle-forming edges are blocked automatically. Select an edge label to cycle its condition:

| Condition | Label | Behaviour |
| --- | --- | --- |
| `always` | **Always** | Runs downstream step regardless of upstream outcome |
| `on_success` | **If returned** | Runs only if upstream step returned without error |
| `on_failure` | **If failed** | Runs only if upstream step failed |

Standalone **Loop**, **Condition**, and **Parallel** palette blocks are not implemented in `0.8.0-beta.7`. Use per-action **Repeat**, scenario **Repeat ×N**, parallel columns in **Phone lanes**, and directional edge conditions instead.

The **Canvas tools** > **Evolution & control flow** modal also exposes **Evolutionary generation** (seeded plan generation and mutation via `puma_canvas/engine/evolution.py`). Generated candidates carry no execution authority and require standard validation and confirmation before running.

## Multi-device phone roles and portability

Open **Phones** > **Phone roles** to define abstract roles (for example `Phone A` and `Phone B`) independently of specific hardware serial numbers.

- Role colours remain consistent across **Canvas** pills, **Phone lanes** track headers, and **Step stack** badges.
- Multi-role blueprints dropped onto a blank board provide **Auto-assign connected phones** and one-click **Swap phones** (for two-role plans).
- Exporting via **Export plan** > **Portable plan (.json)** strips local hardware bindings, pledges, and execution authority so colleagues can import the plan, re-bind local devices, confirm accounts, and run without stale serial errors.

Three export formats are available from **Export plan**:

- **Canvas draft (`.json`):** Full editable local draft including current layout.
- **Portable plan (`.json`):** Role-based, authority-stripped handoff envelope (`portable_plan.py`).
- **Python source (`.py`):** Generated source listing for offline inspection (PUMA Canvas does not execute `.py` exports internally).

## Editing ergonomics and crash-safe drafts

- **Clipboard and duplication:** **Ctrl**+**C** / **Ctrl**+**V** clones single or multi-selected nodes with internal edges preserved (offset `+40, +40`). **Ctrl**+**D** duplicates selected items; **Ctrl**+**A** selects all nodes.
- **Card density:** Switch bottom toolbar density between **Compact**, **Detailed**, and **Technical**.
- **Undo and redo:** **Ctrl**+**Z** and **Ctrl**+**Shift**+**Z** (or **Ctrl**+**Y**).
- **Autosaved draft recovery:** Unsaved board edits persist to a single local browser slot (`puma_canvas_unsaved_draft_v1`), presenting a recovery banner on reload.
- **Unsaved-change guards:** **Save** displays a dirty dot and browser tab prefix (`• `) when edits are pending; **Ctrl**+**S**, `beforeunload`, and Save / Discard / Cancel prompts guard scenario switches.

## Prepared test images and on-device file chains

PUMA Canvas separates workstation-local test image preparation from on-device file chaining:

- **Workstation-local test image (`prepared_file_chain.py`, optional):** In eligible Normal mode sessions, open **Canvas tools** > **Prepare a test image**, select a saved action and phone role, enter a seed, and select **Create picture**. Canvas generates a deterministic 48×48 PNG with a scoped local receipt (`canvas.prepared-test-image/1`). Selecting **Check and download** verifies exact stored bytes, length, and SHA-256 digest and exports the PNG with its receipt. The image stays on the workstation and does not assert that a phone received or displayed the file.
- **On-device file chain (`puma_canvas/engine/device_file_chain.py`):** When an automated producer action emits an immutable on-device receipt (`canvas.device-file-receipt/1`) probed via live ADB size and SHA-256, downstream consumer steps verify the receipt fail-closed across both navigated and direct dispatch paths. Positional gallery indices and workstation markers are rejected.

> **Note:** On pinned NFI PUMA `7.1.0`, Google Camera and Open Camera `take_picture` actions do not return exact created file identifiers, and several messaging actions select media by gallery index. See [Known limitations](../KNOWN_LIMITATIONS.md) for current file-chain coverage.

## Manual checkpoints (`manual_checkpoint`)

Drag **Manual activity** onto the board to model human-assisted steps (such as biometric unlock, SMS verification code entry, or physical handover) inside a Normal mode plan. During execution, Canvas pauses safely at the boundary rather than holding an active Appium action open indefinitely, records operator notes and optional evidence, and requires explicit verification before resuming (see [Execution and recovery](execution-and-recovery.md)).
