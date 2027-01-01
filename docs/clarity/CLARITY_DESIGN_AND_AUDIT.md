# Operation CLARITY design rationale and UX audit (`0.9.0-rc.6`)

- **Status:** Local release candidate (`preliminary_v1_candidate`); Gate J physical acceptance pending on dedicated Apple Silicon Mac, iPhone, and Android devices
- **Branch:** `feat/clarity-0.9.0-rc6`
- **Base revision:** `0.9.0-rc.5` (`28d8ac2`)
- **Date:** 1 January 2027

## Scope and intent

Operation CLARITY addresses visual density, spatial comfort, dark-mode contrast, and cross-workspace consistency across **Home**, **Library**, **Build**, **Journal**, and **Device Manager**. It makes no changes to backend execution logic, SQLite schemas, installer allowlists, or upstream pinned `puma/` files.

## Grounded HCI principles

Operation CLARITY anchors every layout and token decision in established human-computer interaction frameworks rather than ad-hoc styling:

| Principle or system | Application in PUMA Canvas `0.9.0-rc.6` |
| --- | --- |
| **Cognitive Dimensions of Notations** (Green and Petre) | Reduces **viscosity** in Build lane assignment via inline **Assign name** buttons; improves **closeness of mapping** by presenting minimal iOS, Android, Virtual, and Unassigned device-frame silhouettes on lane headers; preserves **secondary notation** without letting heavy solid blue blocks dominate the graph; and keeps **progressive evaluation** effortless with the always-reachable header **Build** button inside Journal Inspector. |
| **Calm Technology** (Weiser and Brown) | Rescues Deep Lyons Blue (`#1C4286`) and Red Orange (`#DD4027`) for intentional focal actions and warning borders instead of flooding full swimlane headers or error toasts. Status indicators, badges, and reviewed states settle into quiet neutral surfaces until practitioner attention is needed. |
| **Instrumental Interaction** (Beaudouin-Lafon) | Turns the Journal Inspector boundary into a direct-manipulation vertical splitter (`#ov-insp-resizer`) with keyboard and double-click reset support, keeps the Open Camera normalised zoom fraction directly manipulable without horizontal overflow, and places follow-on spawn collision avoidance behind node creation. |
| **Nielsen Heuristics** | Aligns **consistency and standards** via `--puma-radius-badge: 4px` and unified bottom-right `#toast` notices; strengthens **visibility of system status** with lane connection dots and platform eyebrows; supports **match between system and the real world** through explicit `Simulated location (not physical travel)` and `Unit: km/h. 0 = paused` wording; and advances **aesthetic and minimalist design** by collapsing empty Practitioner Review notes by default. |
| **Information Hiding and Ontology Sketch Models** | Separates high-level scanning (status, platform, persona, outcome) from deep forensic provenance (JSON cleanup records, raw parameters, and review notes). Secondary data stays one click away in expandable drawers rather than crowding default views. |
| **IBM Carbon, AWS Cloudscape, and VS Code spatial budgets** | Adopts engineering tool geometry: crisp `3px` to `8px` radii rather than decorative consumer pills, dense compact inspector headers (`7px 10px` padding), draggable right-hand inspector panes (`320px` to `min(640px, 52vw)`), and restrained `1px` hairlines paired with `3px` semantic left accent rails. |

## Summary of UI changes (`0.9.0-rc.6`)

### 1. Design tokens, pill restraint, and unified toast (Worker A)

- **Tightened corner-radius scale (`ui/design-tokens.css`):** Added `--puma-radius-badge: 4px` and tightened `--puma-radius-xs` (`4px` to `3px`), `--puma-radius-sm` (`6px` to `4px`), `--puma-radius-card` (`8px` to `6px`), `--puma-radius-md` (`9px` to `6px`), `--puma-radius-panel` (`10px` to `8px`), and `--puma-radius-lg` (`12px` to `8px`).
- **Pill conversions measured across `git diff`:** `119` full-pill (`border-radius: 999px` or `radius-pill`) declarations were removed or converted across nine files (`ui/canvas.css`: `49` removed, `ui/concept-shell.css`: `19`, `ui/farm/farm.css`: `16`, `ui/library/library.css`: `11`, `ui/journal/tokens.css`: `9`, `ui/home/home.css`: `8`, `ui/design-tokens.css`: `3`, `ui/modules/graph-renderer.js`: `3`, `ui/journal/inspector.js`: `1`), with `1` intentional pill notch added for `.ic-lane-bezel-notch.is-ios` (`24px` by `4px`), giving `118` net removals.
- **Unified toast (`ui/concept-shell.css`, `ui/canvas.js`):** Positioned `#toast.ic-toast` at `inset: auto 16px 56px auto` with `border-radius: var(--puma-radius-md, 6px)`, neutral surface fill, and a `3px` semantic left border (`info` blue, `success` green, `warn` golden ochre, `error` `#DD4027`), with calibrated dark-mode accent contrast (`#6BA3F5`).
- **Remaining legacy pill radii (tracked as non-blocking follow-up):** Secondary overlays (`ui/journal/hover-peek.js`, `ui/journal/lightbox.js`, `ui/modules/journal-evidence.js`, `ui/help.html`, and the floating live-refresh indicator inside `ui/modules/journal-workspace.js`) retain legacy pill radii and are noted in [Known limitations](../../KNOWN_LIMITATIONS.md).

### 2. Journal Inspector ergonomics and dark-mode contrast (Worker B)

- **Resizable Inspector (`ui/journal/shell.js`, `ui/journal/tokens.css`, `ui/modules/journal-workspace.js`):** Added `#ov-insp-resizer` (`role="separator"`, `aria-orientation="vertical"`, `aria-valuemin="320"`, `aria-valuemax="640"`), supporting pointer drag, keyboard resizing (`ArrowLeft`, `ArrowRight`, `Home`, `End`), double-click reset to default (`380px`), and persistence in `localStorage["puma.journal.inspectorWidthPx"]`.
- **Compact header and moved Build action (`ui/journal/inspector.js`, `ui/journal/tokens.css`):** Replaced the full-width bottom **Show step in Build** CTA strip with a compact **Build** button inside `.ov-insp-head-actions`, freeing vertical height and reducing head padding from `9px 10px` to `7px 10px`.
- **Collapsible Practitioner Review (`ui/journal/inspector.js`, `ui/modules/journal-workspace.js`):** Collapsed the empty review note textarea behind **Add note** (`[data-ov-action="toggle-review-notes"]`) by default, auto-expanded entries carrying an existing practitioner note, and persisted toggle state in `localStorage["puma.journal.reviewNotesExpanded"]`. Combined header compaction, removal of the stacked Build CTA block, and collapsed empty notes reclaim substantial vertical reading room inside `.ov-insp-body` (approximately `134px` to `160px` depending on viewport and footer wrapping; exact live delta is recorded in the verification matrix below).
- **Dark-mode simulated-location panel fix (`ui/journal/tokens.css`):** Bound `#journal-workspace .ic-sim-loc-panel` explicitly to `--ov-bg-subtle` and `--ov-text-primary` (with `.ic-sim-loc-pre` on `--ov-bg-input`) so dark mode no longer renders bright white cards inside the dark inspector. The `.ic-residual-loc-warn` warning rail retains `border-left-color: rgb(221, 64, 39)` (`#DD4027`).

### 3. Build device-frame lane headers and PARITY control hardening (Worker C)

- **Minimal device-frame lane headers (`ui/modules/graph-renderer.js`, `ui/modules/board-interactions.js`, `ui/canvas.css`):** Replaced solid Deep Lyons Blue (`#1C4286`) swimlane blocks with neutral rail headers, `3px` role or device accent bars, minimal device-frame silhouettes, platform eyebrows (`iOS`, `Android`, `Virtual`, or `Unassigned`), persona or device names, connection status indicators (`Connected`, `Offline`, `Virtual`, or `Unassigned`), and inline **Assign name** buttons (`[data-assign-lane-name]`) for unnamed or unassigned lanes across both **Canvas** swimlanes (`138px` header width) and **Phone lanes**.
- **Overflow and form hardening (`ui/modules/node-editor.js`, `ui/modules/node-editor-interactions.js`, `ui/canvas.css`):** Applied `box-sizing: border-box` and `overflow-x: hidden` on `#node-config-form`, relocated Open Camera zoom source chips into `.ic-sc-zoom-meta` below the slider row so narrow editors do not scroll horizontally, improved follow-on node spawn collision detection (`16` vertical placement attempts with `24px`/`20px` clearance), and tightened route speed hint wording (`Unit: km/h. 0 = paused at the current simulated location.`).

## Multi-viewport, zoom, and theme verification matrix

Verified live via `tests/test_clarity_visual_and_ux.py` (pure standard-library RFC 6455 loopback Chrome DevTools Protocol client; zero Playwright dependency; staging checkout and screenshot directory supplied strictly via `PUMA_RESEARCH_ROOT` and `PUMA_CLARITY_SCREENSHOT_DIR`). Result: `1/1` passed in `34.8s` with zero uncaught page or console errors and `20` AFTER screenshots captured.

| Check | Scope | Result and measured values |
| --- | --- | --- |
| **Journal Inspector overflow and overlap (Light)** | `1280x720`, `1366x768`, `1440x900`, `1920x1080`, `2560x1440` | **Pass**: zero horizontal overflow, zero header/body/footer overlap, zero `.ov-kv-key`/`.ov-kv-val` overlap, header **Build** button inside `.ov-insp-head-actions`, `.ic-residual-loc-warn` left border `rgb(221, 64, 39)` (`#DD4027`) |
| **Journal Inspector overflow, overlap, and dark luminance (Dark)** | `1280x720`, `1366x768`, `1440x900`, `1920x1080`, `2560x1440` | **Pass**: zero horizontal overflow, zero overlap, `.ic-sim-loc-panel` background `rgb(28, 43, 66)` (relative luminance `0.0237`), `.ic-residual-loc-warn` left border `rgb(235, 90, 66)` (Dark Lab `#EB5A42` token) |
| **Browser zoom checks** | `125%` (`1093x614`, scale `1.25`) and `150%` (`911x512`, scale `1.5`) | **Pass**: zero horizontal overflow and zero header/KV overlap in `#ov-inspector-pane` |
| **Resizable Inspector persistence and reset** | Keyboard `ArrowLeft` (4 steps), reload persistence, double-click reset | **Pass**: width `380px` to `444px`, persisted in `localStorage["puma.journal.inspectorWidthPx"]` (`"444"`), restored at `444px` after reload, cleared (`null`) on double-click |
| **Collapsible Practitioner Review** | Default collapsed on empty note, expand/collapse height reclaim, auto-expand on existing note | **Pass**: `.ov-insp-body` height `400px` expanded versus `455px` collapsed (`55px` reclaimed by note toggle at `1366x768` where `@media` sets `min-height: 36px`, separate from header **Build** button relocation and padding tightening); existing note auto-expands |
| **Build device-frame headers and Phone lanes** | Android long alias, iOS persona, unassigned role lane (`role:phone-c`), Canvas and Phone lanes | **Pass**: platform eyebrows (`Android`, `iOS`, `Unassigned`), device/persona names, connection indicators, **Assign name** button rendered on unnamed lane, zero solid `rgb(28, 66, 134)` (`#1C4286`) header blocks |
| **PARITY node editors** | Open Camera zoom slider and caption, Location route simulated-location callout | **Pass**: `#node-config-form` `scrollWidth <= clientWidth + 2` (zero horizontal overflow), optical-magnification caption and `Simulated location (not physical travel)` visible |
| **Home, Device Manager, Library, and unified Toast** | Light and Dark captures, `#toast` bottom-right styling | **Pass**: zero console/page errors; `#toast` rendered with `borderRadius: 6px`, `borderLeftWidth: 3px`, `rightGap: 16px`, `bottomGap: 56px` |
| **OBSERVER and manual-activity spot checks** | Journal **Environment** tab and Build DOM entry point | **Pass**: seeded carrier SMS observation rendered inside `#ov-env-pane`; `#manual-activity-chip` wired in DOM |
| **Documentation integrity** | `tests.test_docs_integrity` (`10` checks) | **Pass** (`10/10` checks green including version alignment, relative links, anchors, and privacy scan) |

### Micro-polish notes resolved during screenshot inspection

Direct visual inspection of the initial `1366x768` PNGs identified four minor cosmetic items, all resolved before the final capture pass and confirmed on refreshed PNGs:

1. **Journal Inspector `Phone` row wrapping (Resolved):** Wrapped `.ov-dev-dot` and `.ov-insp-dev-alias` inside `.ov-insp-dev-title` so the status dot stays aligned beside line 1 of long aliases (`Pixel 8 Pro Lab Primary Test Handset A`) while **Rename** and **Phone baseline** wrap cleanly underneath.
2. **Journal Inspector `App` row monogram (Resolved):** Added `.ov-insp-app-row` and `.ov-insp-app-icon` (`white-space: nowrap; overflow-wrap: normal; flex: 0 0 auto;`) so the `Location & Route` `LR` fallback glyph stays horizontal and legible in both Light and Dark themes.
3. **Build node editor long-value display (Resolved):** Added ellipsis clipping (`overflow: hidden; text-overflow: ellipsis; white-space: nowrap;`) and `4px` tag radius to `.ic-sc-phone-pill` so long phone labels inside `"Take a photograph on"` truncate cleanly, and added `white-space: nowrap; flex: 0 0 auto;` to `.ic-sc-var-btn` so `{x}` stays on one line inside `"Simulate route from"`.
4. **Phone Lanes subtitle punctuation (Resolved):** Replaced a pre-existing em dash with a colon inside the **Phone lanes** subtitle in `ui/modules/graph-renderer.js`.

At the default `380px` Inspector width, **Save** and **Save & exit** wrap cleanly onto a compact secondary row below the verdict buttons and settle onto one horizontal strip when widened to `420px` or above (as seen on `1920x1080` and `2560x1440`). On the `ios_apple_maps.start_route` seeded row where cleanup evidence was omitted, displaying **Simulated location** and **Residual location possible** is intentional conservative forensic behaviour under Operation PARITY (`PAR-M01`).

## Priority 10 integration audit matrix (INTERVENTION, OBSERVER, PARITY)

This matrix records the honest repository integration status as verified against local branches, `origin` remote heads, backend modules, UI modules, and automated tests in `0.9.0-rc.6`.

| Initiative | Branch status | Integrated components | Test coverage | Honest status |
| --- | --- | --- | --- | --- |
| **INTERVENTION** | No standalone `feat/intervention-*` branch exists locally or on `origin`. | Manual-activity card and checkpoint pause, verify, and resume mechanics exist in `puma_canvas/engine/manual_checkpoint.py`, `ui/modules/manual-activity.js`, `#manual-activity-chip` (`ui/canvas.html`), and `/api/scenario-runs/*/manual-boundary/verify` (`server.py`). `journal_store.py` includes `manual_intervention` origin support. | `tests/test_v070_journal_integrity_and_manual.py`, `tests/test_v070_b2_journal_scale_and_manual.py`, plus DOM presence spot check in `tests/test_clarity_visual_and_ux.py`. | **Partially integrated** (manual-activity card and checkpoint backend are present; no standalone Operation INTERVENTION branch or campaign specification exists). |
| **OBSERVER** | Local branch `feat/observer-0.9.0` integrated into the current baseline. | `puma_canvas/observer_store.py`, `puma_canvas/observer_collector.py`, `ui/modules/observer-panel.js`, Journal **Environment** tab (`#ov-env-pane`), Record Observation modal, and companion export hooks. See [Operation OBSERVER architecture and review](../observer/OBSERVER_ARCHITECTURE_AND_REVIEW.md). | `tests/test_observer_baseline_proof.py`, `tests/test_observer_slice_a.py`, `tests/test_observer_slice_b.py`, `tests/test_observer_browser_e2e.py`, plus live **Environment** tab spot check in `tests/test_clarity_visual_and_ux.py`. | **Integrated and offline-verified** (manual observation recording and opt-in targeted checkpoint collection verified on controlled doubles; physical Case 12 acceptance pending dedicated hardware). |
| **PARITY** | Local branch `feat/parity-0.9.0-rc5` integrated into the current baseline (`Gate I` approved on `0.9.0-rc.5`). | `207/207` eligible `pumapy==7.1.0` operations covered, persistent per-device route worker (`puma_canvas/engine/persistent_session_worker.py`), five editable presets (`puma_canvas/parity/presets.py`), `More options` drawer, zoom slider, tri-state toggles, follow-on chips, simulated-location provenance and `residual_location_state_possible` warnings, and `xlsxwriter` fallback. See [Practitioner parity summary](../parity/PRACTITIONER_PARITY_SUMMARY.md). | `tests/test_parity_contracts.py`, `tests/test_parity_browser_e2e.py`, `tests/test_parity_packaging_and_stability.py`, plus overflow and header checks in `tests/test_clarity_visual_and_ux.py`. | **Integrated and Gate I approved** (offline and inert-double verification complete; physical **Gate J** acceptance pending dedicated Apple Silicon Mac, iPhone, and Android devices). |

## Release readiness boundary

`0.9.0-rc.6` remains a local release candidate (`preliminary_v1_candidate`). Do not mark this build as physically accepted or generally available until Gate J (PARITY) and Case 12 (OBSERVER) are executed on dedicated Apple Silicon macOS, iPhone, and Android hardware with sanitised evidence.
