# Library and Datasets & Packs

The **Library** workspace (`puma_canvas/library_service.py`, `ui/modules/library-workspace.js`, `ui/library/library.css`) centralises saved scenarios, reusable blueprints, operational run monitoring, and offline synthetic or user-supplied test datasets.

## Tabs and views

Library provides four tabs:

- **Library:** Shelf overview with geometric capsule artwork, **Recently Executed**, **Scenarios**, **Blueprints**, and **Datasets & Packs**.
- **Collections:** Filterable browser across all types (**All types**, **Scenarios**, **Blueprints**, **Datasets & Packs**), sorted by **Recently used**, **Name A–Z**, **Name Z–A**, or **Readiness**, with **Grid**, **Compact**, and **List** views.
- **Operations:** Summary chips (**Running**, **Queued**, **Needs review**, **Failed**, **Completed**) and a run table with **Inspect in Journal** and **Open in Build** jumps.
- **Datasets & Packs:** Preset-first offline synthetic dataset generator (`synthetic_studio.py` + `synthetic_core`) and user-supplied file/folder importer.

Top-bar actions provide **Back** / **Forward** navigation (`‹` / `›`), **+ New scenario**, **+ Generate test data**, and **+ Import dataset**.

## Smart and custom collections

The left sidebar hosts:

- Full-text search (**Search scenarios, blueprints, packs…**) and a **Ready only** toggle.
- **Smart collections:** **Favourites**, **Recently Executed**, **Scenarios**, **Blueprints**, **Datasets & Packs**, and **Ready on available devices**.
- **Your collections:** Create, expand, add or remove items, and delete custom manual collections (backed by `library_collections` and `library_collection_items`).
- Persistent **Operations** status indicator showing active runs.

## Item detail view and guided launch

Opening any scenario, blueprint, or dataset displays:

- KPI summary, persistent **Notes** and **Tags** (hydrated immediately from local cache before background refresh), and **Favourite** (`★`) toggle.
- **Device compatibility matrix:** Reflects live **Device Manager** states (**Ready**, **Quarantined**, **Maintenance**).
- **Launch scenario modal:** Explicit target selector for **Physical phone**, **Virtual phone**, or **Dry-run simulation**, disabling quarantined or maintenance devices with the recorded reason, plus optional dataset pack attachment.

## Datasets & Packs (Synthetic Studio)

Synthetic dataset generation moved from the deprecated modal drawer (`ui/modules/synthetic-drawer.js`) into **Library** > **Datasets & Packs** in `0.8.0-beta.7`.

### Generating synthetic packs

Select **+ Generate test data** to configure an offline, pure-stdlib synthetic bundle (`puma_canvas/synthetic_core/`):

- **Presets:** **Two-person chat**, **Web & media pack**, and **Quick smoke pack**.
- **Sizes:** `small`, `medium`, and `large`.
- **Reproducibility & advanced (collapsed by default):** Custom seed (plus randomise button), theme, target apps (`settings`, `google_chrome`, `open_camera`), message/media/document/video counts, relative timeline hours, editable participants table (minimum two participants), and relationships (`colleague`, `neighbour`, `friend`, `contact`, `household`).
- **Generated formats:** Pure stdlib PNG, BMP, AVI, WAV, SVG, TXT, CSV, and JSONL files plus `synthetic_ground_truth_manifest.json` (`OPENLY_SYNTHETIC` attribution). Uses non-routable fictional identifiers (Ofcom `07700 900xxx`, RFC 2606 `.example`, `ZZ99` postcodes).
- **Outputs and actions:** Instant inline preview (`preview.html`, `case_brief.html`), copyable `Seed #...` badge, **Download `.zip`**, **Copy folder path**, and delete confirmation.

### Importing user-supplied datasets

Select **+ Import dataset** to import existing data labelled **User-supplied** alongside **Generated** packs:

- **Upload mode:** Supports `csv`, `json`, `jsonl`, `ndjson`, `txt`, `md`, `log`, `tsv`, `xml`, images, audio, video, and PDF files (caps: 20 MB text, 100 MB media; `/api/synthetic/upload-dataset` body cap 140 MiB).
- **Local folder path mode:** Auto-detects or accepts explicit `CSV`, `JSON`, `JSONL`, `Plain text`, or `Media file or folder` with target role (default `device_a`) and optional file copying.
- **Provenance validation:** Bundle imports via `POST /api/synthetic/import-bundle` require explicit `is_synthetic: true` attribution and SHA-256 manifest verification. Synthetic provenance carries intact through scenarios, runs, Journal `parameters_json`, and all export formats.

### Standalone `synthetic_core` CLI

`puma_canvas/synthetic_core` has zero imports from ADB, Appium, Farm, server, or UI code and runs directly:

```powershell
py -3.12 -m puma_canvas.synthetic_core generate --seed 42 --out .\synth-pack --personas 2 --messages 20 --media 4
py -3.12 -m puma_canvas.synthetic_core import --input .\user-data --out .\imported-pack --kind auto
py -3.12 -m puma_canvas.synthetic_core inspect .\synth-pack --verify-hashes
```

All generated files reject secret-like keys via `reject_secret_keys()`.
