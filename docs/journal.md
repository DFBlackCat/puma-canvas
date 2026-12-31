# PUMA Journal

**PUMA Journal** (`journal_store.py`, `journal_query.py`, `ui/modules/journal-workspace.js`, `ui/journal/*.js`) is the append-only persistent activity record, evidence inspector, manual recording interface, and multi-phone export hub backed by SQLite `v13` (`workbench.sqlite3`).

## Interface layout and view modes

Journal opens to a single-pane **Clean** spreadsheet layout showing `Date & time`, `Phone`, `App`, `Activity`, `Evidence`, `Status`, and `Notes`, with collapsible **Sessions** tree (left) and **Forensic Inspector** (right).

Open **View ▾** to switch:

- **Sheet mode (density):** **Clean**, **Detailed**, or **Technical**.
- **Layout:** **Ledger**, **Run-Step**, or **App-Grouped**.
- **Order:** **Time order** (`physical`) or **Linked order** (`causal` via `heapq` ordering).
- **Theme:** **Light**, **Dark**, or **Auto** (shared across Home, Library, Build, and Journal via `puma.appearance.v1`).
- **Display options:** **Hover previews for evidence**, **Show system events**, **Show removed entries**, **Hide archived phone lifecycles**, and **Hide not-run (skipped) entries**.
- **Visible columns:** Show/hide columns, drag headers to reorder (or press **Alt**+**ArrowLeft** / **Alt**+**ArrowRight**), drag column borders to resize, pin columns, or **Reset columns**.

## Execution outcome versus practitioner verdict

Journal keeps automated execution outcomes strictly separate from practitioner review verdicts:

- **Execution outcome pills:** `Ran · awaiting review`, `Ran · passed`, `Attempted · failed`, `Not run (skipped)`, and `Manual entry`. Duplicate `attempted_execution` stubs are hidden by default.
- **Practitioner verdicts:** **Confirmed**, **Partial**, **Failed**, **Unable**, and **Unreviewed** (editable inline in the grid, in the Inspector, in the Lightbox, or via keyboard shortcuts `c`, `p`, `f`, and `u`).
- **Batch actions:** Selecting one or more rows opens the contextual batch bar (**Confirm all**, **Bind to Session**, **Export selected**, and **Clear**).

## Immutable history, amendments, and retractions

- **Append-only enforcement:** SQLite `v13` triggers prevent overwriting historical records in place.
- **Immutable device snapshots:** Each entry freezes the handset's alias, model, manufacturer, Android version, clock offset, timezone, and measurement timestamp inside `parameters_json`. Subsequent device renames or offset adjustments do not rewrite historical rows.
- **Revisioned edits and retractions:** Editing notes (double-click inline or **Edit…**) calls `amend_entry()` with optimistic concurrency (`ConflictError` → `HTTP 409`). Retracting (**Mark invalid…**) marks entries superseded without destroying history; toggle **Show removed entries** to inspect them.

## Server-side search, pagination, and `WHERE` queries

All search, filtering, deterministic sorting (`started_at` / `occurred_at_us`, `seq`, `id`), and pagination execute server-side (`GET /api/journal`, `POST /api/journal/query`). Nine covering/partial indexes maintain responsive paging past 100,000 rows:

- **Snapshot-pinned pagination (`max_seq`):** Prevents duplicate or shifting rows when new events arrive during live recording.
- **Honest error banners:** Backend failures display an explicit error rather than zero matches.
- **Column and toolbar filters:** Multi-select filters for phones, apps, outcomes, verdicts, triage states, evidence availability, sessions, runs, and date ranges.

Toggle **WHERE** (or press **Ctrl**+**L**) to write structured filter expressions compiled by `journal_query.py` into parameterised SQL (no literal SQL interpolation, no `eval`).

- **Built-in presets (8):** `Has Screenshot`, `Manual only`, `Unreviewed`, `Failed`, `Confirmed`, `Retracted`, `Clock Skew`, and `Chrome`.
- **Saved and recent queries:** Saved in `journal_saved_filters` / `puma.journal.wherePresets.v1` and `journal_query_history`.
- **Error recovery:** Displays inline syntax diagnostics with **Restore last valid filter**.

## Evidence inspection and inline GTL logs

- **Hover Peek:** Point to an evidence chip for a non-blocking preview.
- **Forensic Inspector (`\`):** Four tabs (**Summary**, **Evidence**, **Details**, and **History**) plus auto-saving verdict and notes controls and a jump link back to the matching **Build** step.
- **Lightbox and Split view:** Inspect screenshots (zoom fit, 100%, zoom in/out, pan, `← Prev` / `Next →`, **Verify SHA-256**, **Download**) and `.gtl` logs without opening extra browser tabs.
- **Inline GTL viewer (`/api/journal/capture-snippet`):** Non-empty `.gtl` logs render inline with a `GTL log` badge, **Wrap**, and **Copy** controls. When a `.gtl` file is 0 bytes because execution stopped before the driver started, Journal explains why and renders structured `results.json` diagnostics inline.
- **Auto-save:** Typing notes or changing verdicts saves automatically and flushes on **Close split**, clicking back into the grid, or **Save & exit**.

## Quick Record and Session Recorder

- **Quick Record (**Shift**+**M**):** Log manual or retrospective activities without Appium. Remembers the last phone and app, offers six quick activity chips, provides **Duplicate previous** and **Dataset / Session** selection (including explicit `Unassigned`), stores separate `occurred_at` and `recorded_at` timestamps, flags retrospective entries, and captures live Android screenshots via `POST /api/journal/capture-screenshot` with SHA-256 verification.
- **Session Recorder (`session_recorder.py`):** Dedicated five-table recorder (`canvas_recording_*`) accessible from Build and Journal for live manual/automated sessions, manual checkpoints, activity corrections, unresolved attempt tracking, and session exports (`csv`, `jsonl`, `xlsx` in `minimised` or `authorised` mode, and `unresolved.json`).

## Environment tab and Operation OBSERVER

Select the **Environment** subview tab inside **Journal** to inspect unsolicited external observations (recorded separately from `journal_entries` so scenario and manual-action counts stay unchanged), revision histories, opt-in device and target-application version checkpoints, coverage warnings, unobserved interval gaps, and append-only practitioner review decisions:

- **Manual observation recording (implemented; offline-verified; physical Case 12 pending hardware):** Select **Record observation** in **Device Manager** (select a phone > **Actions**), the phone configuration modal, the run overlay, the test stepper, or **Journal** > **Environment** to log out-of-scenario events such as carrier Short Message Service (SMS) banners, opened messages, calls, or system dialogues. Records preserve explicit timezone offsets verbatim, enforce append-only amendments and retractions via SQLite triggers and `DATA/observer/ledger.jsonl`, and store optional SHA-256-verified attachments under `DATA/observer_attachments/`.
- **Targeted version checkpoint collection (opt-in, default off; offline-verified on controlled doubles; physical Case 12 pending hardware):** Turn on **Observer checkpoint collection** in **Settings** > **General** (or pass `PUMA_OBSERVER_CHECKPOINTS=1` for direct launches) to capture lightweight, read-only operating system (OS) and target-application version checkpoints around runs or via **Run checkpoint check**. Comparisons require identical `(device_id, device_epoch_id, platform, target_identifier, field, compatible_collection_method)` tuples, label differences as **Observed difference only**, and retain gap warnings when endpoints match ("Equal endpoints do not prove uninterrupted stability").
- **Companion export and non-breaking Journal export additions:** Select **Export environment package** to download `<stem>-environment-observations.zip` (`environment-observations.jsonl`, `observer-checkpoints.jsonl`, `observer-analysis.json`, `observer-reviews.jsonl`, `environment-manifest.json`, and `SHA256SUMS.txt`). Standard Journal exports add an `environmental_observations` manifest block, optional **Environmental Observations** and **Version Checkpoints** worksheets, HTML dossier sections, and CASE/UCO JSON-LD nodes only when observer records exist, while keeping `summary` counts unchanged.

For architecture, rollback, and physical testing details, see [Operation OBSERVER architecture and review](observer/OBSERVER_ARCHITECTURE_AND_REVIEW.md) and [Operation OBSERVER physical run card](observer/OBSERVER_PHYSICAL_RUN_CARD.md).

## Dual clocks and offline timezones

Journal displays timestamps in the active global timezone (default `Europe/London`, UK day-first `dd/mm/yyyy HH:MM:SS.mmm` for non-UTC; ISO 8601 for UTC) powered by `puma_canvas/timezones.py` and `puma_canvas/iana_tz_data.json` (419 IANA zones covering 2020–2035 with `@lru_cache(maxsize=256)`). Non-blocking drift chips highlight differences between PC and phone clocks. Both workstation and device timestamps export as separate columns.

## Export Hub and verification packages

Select **Export** in **Journal** to export across seven scopes (**selected**, **page**, **filtered**, date range, session, scenario run, or **all phones & data directions**):

| Format | Output | Key contents |
| --- | --- | --- |
| **Excel workbook** | `journal.xlsx` / `execution-report.xlsx` | Streaming `xlsxwriter` (`constant_memory=True`), four sheets (`Overview`, `Journal Activities`, `Phones & Directions`, `Amendments`), autofilters, colour badges, literal formula neutralisation, truncation notice above Excel's 32,767-character cell limit |
| **CSV** | `activities.csv` | UTF-8 BOM + CRLF, formula-neutralised, separate local and device-clock columns, UTC timestamps |
| **JSONL** | `activities.jsonl` | Canonical ISO UTC line-delimited records with full untruncated text |
| **Manifest** | `manifest.json` / `journal-manifest.json` | Scope counts (`included_count`, `excluded_count`, `total_matching_dataset`), active filters, selected devices/sessions, timezone, synthetic flags, and `export_version` |
| **HTML dossier** | `gtd-dossier.html` | Self-contained print-ready activity dossier |
| **CASE/UCO JSON-LD** | `gtd-provenance.jsonld` | Informative graph-linked export aligned with CASE/UCO `1.4.0`, PROV, and DCAT |
| **Full package** | `*.zip` | Temp-file atomic assembly containing all artefacts, `OPEN-FIRST.html`, captured evidence files, and `SHA256SUMS.txt` |

All writers apply secret scrubbing (`export._scrub_*`) and spreadsheet formula neutralisation (`=`, `+`, `-`, `@`, and full-width equivalents).

### Offline package verification and `.pumax/1`

Verify any exported ZIP offline using the stdlib-only checker (`check_package.py`):

```powershell
py -3.12 .\check_package.py .\your-run.zip
```

Exit codes: `0` (hashes and manifests match), `2` (mismatch or unreadable input), `3` (missing required files). Enforced safety limits: 384 MiB archive, 64 MiB member, 16 MiB index, 4,096 files, rejecting symlinks, encryption, case collisions, `NaN`/`Inf`, and duplicate JSON keys.

Single or multi-stream inert `.pumax/1` packages (`pumax.py`, `pumax_run.py`, `pumax_selected.py`) are available from **Build** > **Open** > **Check a saved package…** and via the `puma-canvas package-ledger`, `package-run-attempt`, and `package-run-streams` CLI subcommands (limits: 8 MiB member, 32 MiB total, 128 files).
