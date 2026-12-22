# Release notes

The current release of PUMA Canvas is **`0.8.0-beta.7`** (`21 December 2026`, tag `v0.8.0-beta.7`). For the complete chronological record, see [CHANGELOG.md](../CHANGELOG.md).

## Current release: `0.8.0-beta.7` (`public_beta`)

### Highlights

- **Library and Datasets & Packs:** Added the unified shelf workspace (`puma_canvas/library_service.py`, `ui/modules/library-workspace.js`) with geometric capsule artwork, smart and custom collections, Grid/Compact/List layouts, persistent notes and tags (with instant local-cache hydration), device compatibility matrix, guided **Launch scenario** modal, and preset-first **Datasets & Packs** generation (`Two-person chat`, `Web & media pack`, `Quick smoke pack`) plus **User-supplied** uploads.
- **Device Manager and Home launchpad:** Completed the transition from Farm to **Device Manager** with persistent `available`, `quarantined`, and `maintenance` operational states, field-level audit diffs, guided **Reset Readiness**, the four-card **Home** launchpad, and the five-workspace bottom switcher (`Home`, `Library`, `Build`, `Journal`, `Device Manager`).
- **Inline GTL logs and failure-to-Journal navigation:** Added `/api/journal/capture-snippet` so non-empty `.gtl` logs render inline in both the **Inspector** and **Lightbox** (with **Wrap** and **Copy**), added plain-English 0-byte fallback diagnostics sourced from `results.json`, displayed **Stopped · review required** on halted runs, and fixed right-click routing onto `#exec-step-ctx-menu` with direct **View failure & logs** jumps.
- **Security and packaging:** Applied Cycle 7 Phase 1 hardening fixes and updated `VERSION` (`0.8.0-beta.7`), `pyproject.toml` (`0.8.0b7`), and runtime allowlists in `Install-PUMA-Canvas-Native.ps1` and `Review-PUMA-Canvas-Install.ps1`.

## Tagged release history

| Tag / version | Date | Summary |
| --- | --- | --- |
| `v0.8.0-beta.7` | 21 December 2026 | Library, Datasets & Packs, Device Manager states & Reset Readiness, inline GTL viewer, halted-run failure jumps, Cycle 7 hardening |
| `0.8.0-beta.6` (branch) | 21 December 2026 | ADB refresh coalescing, Journal verdict/inspector/peek/`WHERE` fixes, context-menu clamping, Windows RAM headroom checks |
| `0.8.0-beta.5` (branch) | 21 December 2026 | Unified design tokens, Home launchpad, Farm profile/audit/live-ops rework, Journal polish |
| `0.8.0-beta.4` (branch) | 20 December 2026 | Provenance dimensions, epochs, `synthetic_core`, disposable provisioning, persistent Appium, controlled browser harness, isolated live-lab runner |
| `0.8.0-beta.3` (branch) | 20 December 2026 | Merged `0.7.0-beta.4` Journal scale with compatibility adapters, diagnostics, Farm routes, and Synthetic Studio |
| `0.7.0-beta.4` (branch) | 20 December 2026 | Server-side Journal search/pagination (past 500-row ceiling), SQL planner fixes, bounded TZ cache, streaming XLSX/ZIP |
| `0.7.0-beta.3` (branch) | 20 December 2026 | Runtime `DeviceProvider` integration, dynamic file-chain wiring, checkpoint resume token verification, synthetic provenance import |
| `0.7.0-beta.2` (branch) | 20 December 2026 | Standalone capability register, `operation_wear_native.yaml`, 100k-row Journal indexes, Quick Record polish, unified appearance |
| `0.7.0-beta.1` (branch) | 20 December 2026 | Immutable device snapshots, Quick Record (`Shift`+`M`), transparent `"filtered"` export scope, copy/paste, draft autosave |
| `v0.6.0-beta.2` | 20 December 2026 | Clean Sheet Journal default, dual clocks, Hover Peek, Lightbox, 18-stage blueprint expansion, multi-phone Export Hub |
| `v0.5.0-beta.1` | 19 December 2026 | First functional Windows x64 + Android beta: Quick Run, Phone Lanes, 31 ES modules, 23 SVGs, 24 CC0 cues, 419 IANA zones |
| `v0.1.0-alpha.1` | 14 December 2026 | Prevented silent parameter loss on Apply; added Intended activity summaries |
| `v0.1.0-alpha.0` | 14 December 2026 | Initial experimental alpha under `EUPL-1.2` with Normal and Demo launchers |

## Release-stage rules

| `VERSION` format | Stage | Normal mode | Demo mode |
| --- | --- | --- | --- |
| `X.Y.Z-beta.N` | `public_beta` | Enabled | Enabled |
| `X.Y.Z-rc.N` | `preliminary_v1_candidate` | Enabled | Enabled |
| `X.Y.Z` | `offline_v1` | Blocked | Enabled |

## Schema and upgrade notes

- SQLite `workbench.sqlite3` migrates additively from `v1` through `v13` with automatic pre-migration backup (`migrations.py`).
- Install each release into a new empty directory rather than overwriting an earlier install. Use **Export plan** > **Portable plan (.json)** to carry reusable scenarios across versions.
