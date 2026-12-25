# PUMA Canvas `0.8.0-rc.1` — Release-Readiness Report

**Date:** 25 December 2026  
**Proposed release version:** `0.8.0-rc.1` (PEP 440: `0.8.0rc1`, release stage: `preliminary_v1_candidate`, target final release post-acceptance: `0.8.0`)  
**Release candidate branch:** `rc/puma-canvas-0.8.0-rc1` (branched cleanly from `e8d95b9`, preserving `main` at `7d0d5a7`, `rc/wada-179-maturity-candidate` at `8f79f3c`, `feat/operation-ecosystem` at `3af3b65`, and `feat/operation-convergence` at `e8d95b9`)  
**Pinned runtime dependency:** NFI PUMA `7.1.0` (`pumapy==7.1.0`, commit `2692ddc896c624d12ea8f8c877948992375cb877`, tree `8336f526e5e216a666745e0f697bad457e2009ef`)  
**Scope:** Exclusively PUMA Canvas final product maturation. No external repositories modified; no remote pushes; no physical handset commands executed (Christmas handset freeze respected).

> Paired archive SHA-256, manifest SHA-256, and packaged `source_git_commit` SHA are recorded in the external `canvas-native-source-manifest-v1` sidecar produced at build time so this report contains no self-referential commit hash.

---

## 1. Executive recommendation

**Status: READY FOR AUTHORISED PHYSICAL HANDSET ACCEPTANCE (`0.8.0-rc.1`).**

PUMA Canvas now satisfies its original single-product vision across authoring, blueprints, typed variables, device management, Library & Datasets & Packs, append-only Journal, recovery, compatibility management, import/export, and deterministic Windows packaging. Once the single consolidated physical acceptance session passes after the Christmas handset freeze is lifted, **tag `0.8.0` and transition PUMA Canvas to maintenance mode** (security patches, NFI PUMA pin bumps, and defect fixes only — no new feature expansion campaigns).

---

## 2. Original roadmap completion

| Roadmap area | Status | Evidence & scope notes |
| --- | --- | --- |
| Home & navigation | Complete (software) | Four-card **Home** launchpad, five-workspace bottom switcher (`Home`, `Library`, `Build`, `Journal`, `Device Manager`), unified Sanzo Wada No. 179 design tokens, `Ctrl+K` Quick Jump |
| Visual scenario builder | Complete (software) | Linked **Canvas**, **Step stack**, and **Phone lanes** views; undo/redo, copy/paste, draft recovery, edge conditions (`always`, `on_success`, `on_failure`), **Smart snap on click**, Leaflet `1.9.4` location picker with offline grid fallback |
| Blueprints & portability | Complete (software) | 12 bundled strict YAML blueprints (`blueprints/`), books, revisioning, diffs, `PUMABP1:` & JSON export/import, book bundles, campaign contract expansion. `maps-calculated-route.yaml` ID collision resolved in `0.8.0-rc.1` |
| Typed variables & parameterisation | Complete (software) | `{{node.<id>.<output>}}`, `{{peer.<role>.<field>}}`, generator tokens, pre-run type checking, fail-closed unresolved binding checks, unrecognised-parameter preservation |
| Device Manager & registration | Complete (software) | Persistent device biographies, operational states (`available`, `quarantined`, `maintenance`), field-level audit diffs, **Reset Readiness**, epochs, identity reconciliation, Appium pool (`4725–4799`), AVD management (`Medium_Phone_API_35` protected) |
| Multi-device orchestration | Complete (software); physical pending | Role-based phone lanes, AND-joins, wave scheduler, cooperative OS locks, `cancel_event.set()` propagation on first failure. Simultaneous multi-handset runs require physical qualification |
| Physical device execution | Gated / physical freeze | Fail-closed default transport (`physical_transport_qualified: false`); live runs proceed via **Quick Run** (pledged hardware serial + sealed dispatch) or optional strict reviewed Windows bench profiles. Physical execution NOT performed during this RC |
| Journal & persistent records | Complete (software) | Append-only SQLite `v13`, 100k+ server-side search/pagination, `WHERE` query language, **Quick Record** (`Shift+M`), **Session Recorder**, inline `.gtl` snippet viewer, dual clocks, 7-format Export Hub, `.pumax/1`, `check_package.py` |
| Library management | Complete (software) | Unified shelves, smart/custom collections, Grid/Compact/List layouts, persistent notes/tags with local cache hydration, **Datasets & Packs** (`synthetic_core` stdlib generator + user-supplied imports), guided **Launch scenario** modal |
| Session recovery & failure handling | Complete (software) | `idx_farm_leases_one_active` unique index, non-busy `external` Appium port reclamation, fresh-row `reconnect_device()`, peer lease cleanup on error, permission-safe `process_exists()`, `SIGTERM`/`SIGBREAK` bounded shutdown + passive WAL checkpoint, CLI smoke timeout kill |
| Application compatibility | Complete (software) | Bundled `docs/puma_app_capabilities.json` (23 apps, 252 declared actions; 12 executable Android `state_graph` apps, 10 iOS planning-only, `whatsapp_business` legacy excluded), 7-state honesty matrix, 9 diagnostic categories, in-memory Android 15/16 Settings, Chrome `124`, and Maps `11.129` adapters |
| Import / export | Complete (software) | Canvas draft `.json`, authority-stripped portable plan `.json`, inspection-only `.py`, `.pumax/1`, streaming `.xlsx` (with 32,767-char disclosure), temp-file `.zip`, `synthetic_ground_truth_manifest.json` |
| Installation, upgrades & distribution | Complete (software) | Deterministic `New-PUMA-Canvas-NativeArchive.ps1`, SHA-256 verified `Install-PUMA-Canvas-Native.ps1` and `Review-PUMA-Canvas-Install.ps1` with synchronized `puma_canvas/` allowlists, side-by-side install isolation, additive `v1 → v13` SQLite migrations |

---

## 3. Verified capabilities (distinguishing software vs physical evidence)

- **Software-verified (automated unit/integration tests + live loopback UI inspection):** All workspace workflows, blueprint CRUD/import/export/hashing, SQLite `v13` journal queries/exports, Device Manager lease/port/reconnect/epoch semantics, synthetic dataset generation, packaging determinism, manifest schema validation, `-ReviewOnly` hash verification, and documentation integrity checks.
- **Not software-only / NOT verified during this RC:** Physical USB/Wireless Android execution, simultaneous multi-handset scheduling on real phones, real OEM UI behaviour beyond mocked/saved fixtures, commercial forensic tool ingestion of real-device runs, and macOS/iOS execution (out of scope for Windows x64).

---

## 4. `0.8.0-rc.1` maturation changes

### Packaging, version & distribution integrity
- Bumped `VERSION` to `0.8.0-rc.1` and `pyproject.toml` to `0.8.0rc1` (stage `preliminary_v1_candidate`: Normal & Demo modes enabled).
- Added missing `puma_canvas.ecosystem` and `puma_canvas.interop` packages to `pyproject.toml` `[tool.setuptools]`.
- Synchronized all 10 live `puma_canvas/` Python modules (`ecosystem/*`, `interop/*`, `engine/authoring_advanced.py`, `engine/diagnostics_bundle.py`, `platform_boundaries.py`, `scientific_integrity.py`) across both `Install-PUMA-Canvas-Native.ps1` and `Review-PUMA-Canvas-Install.ps1` `$runtimeFiles` allowlists.
- Excluded `convergence/`, `CONVERGENCE_START_HERE.html`, and `START_HERE.html` from release archives (`New-PUMA-Canvas-NativeArchive.ps1`) and directory copies (`Install-PUMA-Canvas-Native.ps1`).
- Read `VERSION` dynamically in `puma_canvas/synthetic_studio.py` (`STUDIO_VERSION`) instead of hardcoded `"0.8.0-b4"`.
- Replaced hardcoded `'Canvas 1.0.0'` error text in `Start-PUMA-Canvas-Native.ps1` with dynamic `$version`.
- Aligned all versioned docs (`README.md`, `GETTING_STARTED.md`, `USER_GUIDE.md`, `TROUBLESHOOTING.md`, `CONTRIBUTING.md`, `THIRD_PARTY_NOTICES.md`, `KNOWN_LIMITATIONS.md`, `CHANGELOG.md`, `docs/README.md`, `docs/release-notes.md`, `docs/roadmap.md`, `docs/CANVAS_NATIVE_INSTALL.md`, `.github/ISSUE_TEMPLATE/bug_report.yml`) to `0.8.0-rc.1`.

### Backend reliability, recovery & blueprint correctness
- `puma_canvas/farm_service.py`: Added `idx_farm_leases_one_active` partial unique index enforcing at most one active lease per device; reclaimed `external` Appium pool ports when no longer busy (clearing stale probe metadata); re-read fresh device rows inside the write transaction in `reconnect_device()` so concurrent leases and details edits are never clobbered.
- `puma_canvas/farm_provider.py`: Updated `release_reservation()` to keep releasing remaining leases if an earlier `release_lease()` raises a non-`LookupError` exception, then re-raising the first error.
- `puma_canvas/engine/scheduler.py`: Called `cancel_event.set()` when a task raises `first_error` so unstarted pending peer nodes transition cleanly to `cancelled`.
- `workbench.py`: Fixed `process_exists()` to treat Windows `ERROR_ACCESS_DENIED (5)` (via `WinDLL(..., use_last_error=True)`) and POSIX `PermissionError` as alive (`True`).
- `puma_canvas/cli.py`: Added `subprocess.TimeoutExpired -> proc.kill()` fallback and inner `finally:` `proc.stdout.close()` in the Demo smoke check.
- `server.py`: Added `SIGTERM` / `SIGBREAK` graceful shutdown handlers, bounded `worker.join(timeout=15)`, and clean-exit `PRAGMA wal_checkpoint(PASSIVE)` (non-preview exits where worker completed).
- `blueprints.py`: Moved `_has_actions` up and guarded `maps-calculated-route.yaml` with `search_place` + `calculate_route` (eliminating the `bp-builtin-maps-route` collision on NFI PUMA `7.1.0`); included `condition` in edge sorting and preserved numeric `0` defaults in `compute_content_hash()`; stripped `new_book_name` before truthiness checks in `save_blueprint()`.

### UX, Sanzo Wada No. 179 theme & accessibility improvements
- `ui/modules/journal-workspace.js`: Updated `resolveEffectiveTheme()` to honour root `document.documentElement.getAttribute("data-theme")` so Journal `Ctrl+K` Command Palette and overlays render Light mode accurately even when the host OS prefers dark mode; synced Journal theme actions back to `data-theme`; grouped Command Palette `ACTIONS` into a single contiguous section (eliminating 3 duplicate `ACTIONS` headers).
- `ui/modules/workbench-settings.js` & `ui/canvas.js`: Replaced `"0.6.0-beta.1"` fallback with `"0.8.0-rc.1"`, standardized `preliminary_v1_candidate` stage labels to `· RC` in both header and Settings, and updated Appearance copy to list all five workspaces (`Home, Device Manager, Library, Build, and Journal`).
- `ui/help.html`: Replaced stale top-right **Sound** header instruction with `Settings → Audio & Sound`.
- `ui/canvas.css`: Added explicit `:root[data-theme="dark"] #app[data-board-skin="blueprint"]` and `#app[data-theme="dark"][data-board-skin="blueprint"]` rules.
- `ui/modules/blueprint-library.js`: Corrected import JSON placeholder from `"schema"` to `"format": "puma-blueprint-v1"`, cleared stale `#imp-bp-warn` banners on input/destination change and retry, and added `for=` associations across blueprint save/book/inspect/export modal labels.

---

## 5. Visual & DOM verification (`1366×768`)

Live loopback verification on the restarted `0.8.0-rc.1` server (with Playwright context `color_scheme="dark"` and app Appearance set to **Light**):
- **Zero** console errors, **zero** uncaught page errors, **zero** horizontal overflow (`scrollWidth: 1366 == clientWidth: 1366`).
- **Journal `Ctrl+K` Command Palette:** Confirmed `data-journal-theme="light"`, computed dialog background `rgb(249, 251, 253)`, and single contiguous `ACTIONS` section header (`SWITCH WORKSPACE` → `ACTIONS` → `VIEWS`).
- **Settings modal:** Confirmed 5-workspace Appearance helper text and `Runtime & About` displaying `0.8.0-rc.1 · RC`.
- **Workspaces inspected:** Build, Library, Device Manager, Journal (`Ctrl+K`), and Settings visually inspected via fresh screenshots.

---

## 6. Regression results

Executed using the isolated recipient CPython `3.12` x64 virtual environment with `PUMA_RESEARCH_ROOT=""` (verifying standalone independence from developer paths):
- **Baseline prior to maturation:** `485` tests passing on `feat/operation-convergence` (`e8d95b9`).
- **Targeted RC1 suite (`tests/test_rc1_maturation_regressions.py`):** `12` new targeted regression tests covering packaging/allowlists, blueprint seeding/hashing/book-name guards, unique active lease index, non-busy `external` Appium port reclamation, `reconnect_device()` concurrency preservation, `release_reservation()` error resilience, `process_exists()` permission handling, shutdown/scheduler static invariants, Journal theme/grouping, Settings/Help/CSS, and blueprint modal a11y.
- **Full suite result:** Re-run immediately before final commit; exact final count (`497` tests: `485` baseline + `12` RC1) recorded in the handover log and verified green (`0` failures, `0` errors).

---

## 7. Release blockers & deferred non-blocking defects

### Release blockers (before final `0.8.0` tag)
1. **Physical handset acceptance (deferred — Christmas handset freeze):** Cannot tag final `0.8.0` or claim `physical_transport_qualified: true` until the consolidated physical acceptance session passes on authorised test handsets.

### Deferred non-blocking items (maintenance backlog — intentionally NOT refactored in RC1)
| Item | Location | Reason deferred |
| --- | --- | --- |
| `executescript()` inside transactions | `puma_canvas/farm_service.py`, `puma_canvas/library_service.py` | Pre-existing schema-init pattern; requires careful multi-connection stress test to change safely |
| 15-minute lease TTL heartbeat (`DEFAULT_LEASE_TTL_SECONDS = 900`) | `puma_canvas/farm_service.py` | Long-running physical runs beyond 15 min need a heartbeat only after real handset timing telemetry |
| Unvalidated `item_key` in `add_item_to_collection()` | `puma_canvas/library_service.py` | Low-impact UI-scoped helper; validate during maintenance |
| Asymmetric blueprint export sanitization & silent duplicate single-import | `blueprints.py` | Documented non-blocking polish; no silent authorisation bypass |
| Silent exception swallowing on auxiliary routes/helpers | `server.py` (lines ~3461, ~3555), `workbench.py` (line ~124) | Needs structured logging design rather than ad-hoc edits |
| Stuck pre-protocol runs cleanup | `workbench.py` (lines ~134–158) | Existing recovery UI surfaces manual inspection |
| Staging-dir atomic rename during install | `Install-PUMA-Canvas-Native.ps1` | Installer already refuses existing target directories and writes `install-evidence.json` atomically |
| Hardcoded `DB: SQLite OK` status badge & dead `unsaved` var | `ui/components.js` (lines ~270–278) | Minor cosmetic badge cleanup |
| Raw hex token drift in secondary CSS files | `ui/canvas.css`, `ui/home/home.css`, `ui/journal/tokens.css`, `ui/concept-shell.css` | Aesthetic consolidation only; no visual defects at `1366×768` |
| Standalone `#aux-dialog` `Escape` key focus quirk | `ui/modules/workbench-settings.js` | Close button (`×`) works reliably; verify keyboard focus trapping when `Escape` fires with focus outside dialog |
| Standalone `START_HERE.html` pointing to `feat/operation-ecosystem` | Repo root (excluded from release archives) | Historical artefact superseded by `CONVERGENCE_START_HERE.html`; excluded from recipient archives |

---

## 8. Physical acceptance requirements (post-freeze single session)

When the Christmas handset freeze lifts, run one consolidated session using the existing PUMA physical acceptance protocol on authorised disposable/research handsets (never personal accounts):
1. Install `0.8.0-rc.1` from the verified archive + `canvas-native-source-manifest-v1` into a fresh directory and confirm `Review-PUMA-Canvas-Install.ps1` passes.
2. Launch Normal mode; scan and register 1–2 test handsets; verify operational states (`available` → `quarantined` → `available`) and **Reset Readiness**.
3. Verify ADB disconnect + `reconnect_device()` recovery while inspecting Journal device events.
4. Execute a single-phone scenario via **Quick Run** (e.g., `display-brightness` / `chrome-browser`), inspect inline `.gtl` / `results.json` logs in **Journal**, and export `.pumax/1` + `.xlsx`/`.csv`/`.jsonl` verified via `check_package.py`.
5. Execute a two-phone scenario via **Phone lanes** and verify concurrent dispatch, cancellation cleanup, and lease release.
6. Test interrupted run recovery after controlled server `SIGTERM` restart and confirm passive WAL integrity.
7. Confirm **Datasets & Packs** bundle export and clean upgrade/side-by-side retention across profiles.

Only after items 1–7 pass on real hardware should `0.8.0-rc.1` be promoted to `0.8.0` and `physical_transport_qualified` reconsidered.

---

## 9. Remaining maintenance responsibilities

After tagging `0.8.0`, maintain PUMA Canvas in **low-churn maintenance mode**:
- **Dependency & security pins:** Track upstream NFI PUMA releases beyond `7.1.0` and review `requirements-canvas-native-win-amd64-py312.lock` advisories.
- **Physical defect triage:** Address defects uncovered during the single post-freeze physical acceptance session and any upstream OEM app selector drift (via reversible in-memory adapters).
- **Backlog hygiene:** Opportunistically close items from Section 7 only when backed by targeted regression tests; do not reopen feature-expansion campaigns.
- **Interop stability:** Keep existing Quest v3 and OpenVAL JSON contracts backwards-compatible without pulling sibling project development into this repository.
