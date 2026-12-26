# PUMA Canvas → OpenVAL Portability & Interface Contracts

> **Campaign:** PUMA Canvas Continuous Product Maturity — Phase 6 (OpenVAL Portability)  
> **Scope:** Implementation-ready extraction contracts, decoupling boundaries, packaging specs, and phased Lean-aligned migration guidance across all 10 reusable PUMA Canvas capabilities.  
> **Grounding:** Every file path, symbol, schema version, CSS variable, DOM hook, SQLite table, and coupling point in this specification is verified directly against the live PUMA Canvas repository root.  
> **Non-Interference Boundary:** This document specifies host-agnostic contracts extracted *from* PUMA Canvas for future adoption by OpenVAL; no OpenVAL code is modified or assumed.

---

## Executive Summary: Readiness Tiers & Extraction Priorities

### Capability Readiness Matrix

| # | Capability Surface | Readiness Tier | Extraction Priority | Primary Target Package | Dominant Lean Pillars |
|---:|---|---|---|---|---|
| **6** | **Design Tokens** (Wada 179 + Dark Lab + 12-State Epistemic) | **Tier 1 — Ready Now** | **Wave 1 (P0)** | `@openval/design-tokens` (CSS) | **Andon**, **5S**, **Poka-yoke** |
| **4** | **Journal Timeline** (Playhead, Sub-row Packing, Ruler, Zoom) | **Tier 1 — Ready Now** | **Wave 1 (P0)** | `@openval/journal-timeline` (ESM + CSS) | **Flow**, **Andon**, **5S** |
| **5** | **GTL / Ground-Truth Inspection** (Inspector, Provenance, Lightbox) | **Tier 1 — Ready Now** | **Wave 1 (P0)** | `@openval/gtl-inspector` (ESM) + `openval-journal-store` (Py) | **Jidoka**, **Andon**, **Kaizen** |
| **2** | **Step Stack** (Linearized Topological Stage Projection) | **Tier 1 — Ready Now** | **Wave 1 (P1)** | `@openval/plan-sequence` + `@openval/step-stack` (ESM) | **Flow**, **Andon** |
| **7** | **Scenario Portability** (Normalized JSON + `PUMABP1` Blueprints) | **Tier 2 — Light Decoupling** | **Wave 2 (P1)** | `openval-scenario-portable` (Py wheel) | **Poka-yoke**, **Pull**, **5S** |
| **8** | **Device Management** (`DeviceProvider`, `FarmService`, Disposable AVDs) | **Tier 2 — Light Decoupling** | **Wave 2 (P1)** | `openval-device-farm` (Py wheel) | **Jidoka**, **Poka-yoke**, **5S** |
| **1** | **Phone Lanes** (Multi-Device Parallel Projection & Role Binding) | **Tier 2 — Moderate Decoupling** | **Wave 2 (P2)** | `@openval/phone-lanes` (ESM) | **Flow**, **Pull**, **Poka-yoke** |
| **9** | **Export Mechanisms** (9-Sheet XLSX, CSV, Dossier, Verified ZIP) | **Tier 2 — Moderate Decoupling** | **Wave 2 (P2)** | `openval-export-engine` (Py wheel) | **Jidoka**, **Poka-yoke**, **5S** |
| **10** | **Installation Architecture** (Offline Installer, Receipts, Tamper Review) | **Tier 2 — Parameterize** | **Wave 3 (P2)** | `OpenVAL.OfflineInstaller` (PS1 module) | **Jidoka**, **Poka-yoke**, **5S** |
| **3** | **Canvas Rendering** (Graph Renderer, Orthogonal SVG, Minimap, Camera) | **Tier 3 — Heavy Decoupling** | **Wave 3 (P3)** | `@openval/graph-canvas` (ESM) | **Flow**, **Andon**, **Kaizen** |

### Readiness Tier Definitions

- **Tier 1 (Ready Now):** Pure or near-pure ESM/CSS modules with explicit dependency injection (`renderTimelinePanel`, `renderInspector`, `createEvidenceLightbox`, `computePlanSequence`, `design-tokens.css`). Extractable in days by stripping 1–3 hardcoded DOM IDs or `/api/...` default URLs.
- **Tier 2 (Light-to-Moderate Decoupling):** Well-structured boundaries (`DeviceProvider`, `avd_manager.py`, `portable_plan.py`, `export.py` streaming writers, PowerShell receipt verifiers) whose primary blocker is direct imports of PUMA's monolith modules (`workbench as wb`, `action_catalog`, `farm_domain`) or hardcoded product constants (`$ExpectedRevision`, `#plan-projection`).
- **Tier 3 (Heavy Decoupling):** `ui/modules/graph-renderer.js` (2,682 LOC) interleaves Canvas Rendering, Phone Lanes, Step Stack, Blueprint expansion, and direct DOM queries (`#app`, `#board-tools`, `#canvas-viewport`) against a shared mutable `state` object. Split into three headless renderers driven by a single immutable `GraphProjectionModel`.

### Extraction Dependency Graph

```mermaid
flowchart LR
  T6["6. Design Tokens<br/>(@openval/design-tokens)"]
  S2["2. Step Stack &<br/>plan-sequence"]
  L1["1. Phone Lanes"]
  C3["3. Canvas Rendering"]
  JT4["4. Journal Timeline"]
  GTL5["5. GTL Inspection &<br/>Lightbox"]
  SP7["7. Scenario & PUMABP1<br/>Portability"]
  DM8["8. DeviceProvider /<br/>Farm / AVD"]
  EX9["9. Export Engine<br/>(9-Sheet XLSX / ZIP)"]
  IN10["10. Offline Installer &<br/>Receipt Review"]

  T6 --> S2
  T6 --> L1
  T6 --> C3
  T6 --> JT4
  T6 --> GTL5
  S2 --> L1
  S2 --> C3
  SP7 --> S2
  SP7 --> L1
  DM8 --> L1
  DM8 --> GTL5
  GTL5 --> JT4
  GTL5 --> EX9
  DM8 --> EX9
  SP7 --> IN10
  EX9 --> IN10
```

---

## 1. Phone Lanes

Multi-device parallel workflow projection displaying horizontal per-device tracks against vertical deterministic execution stages, with role-to-device binding, cross-track SVG dependency connectors, blueprint expansion, wait-delay handles, and per-track lock/mute controls.

### 1.1 Exact PUMA Canvas Source Files & Public Symbols

| File | Public Symbols / Key Internals | Responsibility |
|---|---|---|
| `ui/modules/plan-sequence.js` | `computePlanSequence(nodes, edges, activeRun, getNodePhones)` | Deterministic Kahn topological wave bucketing (`stages`, `byNode`, `activeStageIndex`, `orderedNodes`, `hasCycle`); mirrors `_topological_waves()` in `puma_canvas/engine/validator.py`. |
| `ui/modules/phone-roles.js` | `ROLE_COLOR_PALETTE`, `roleColorFor(roleIdOrIndex, roles)`, `assignedLaneRole(plan, deviceId)`, `phoneChoices(...)`, `readChoice(select, roles)`, `setNodeChoice(node, target, sel)`, `openPlanRoles(...)` | Logical role identity (`device_role_id`, `target_device_role_id`, `blueprint.scenario_role_ids`), deterministic 8-color role palette, role-to-device projection, 2-role swap. |
| `ui/modules/graph-renderer.js` | `expandBlueprintsForProjection(nodes, edges)`, `renderPlanProjection()`, `drawTimelineConnectors()`, `projectionPhones(node)`, `nodeTrackFlags(node)`, `renderProjectionExec(n, showExecOnProjection)` | Multi-track grid layout (`minmax(188px,212px) repeat(stageCount+1, minmax(220px,1fr))`), lane letters (`A`..`Z`), unassigned staging lane, `+ Next stage` drop column, SVG connector overlay (`.ic-timeline-links`), ripple-delete & wait-delay trim handles. |
| `ui/modules/app-colors.js` | `appColorFor(appId, apps)`, `phoneSpectrumColor(deviceId, orderedIds)` | Deterministic fallback track colors when no logical role is bound. |

### 1.2 Host-Agnostic Interface Contract

```ts
export interface LaneRole {
  role_id: string;
  label: string;
  platform: "android" | "ios" | "virtual" | "";
  device_id: string; // empty string if unbound
}

export interface TrackControl {
  locked: boolean; // prevents edits, drags, wait-delay changes, ripple delete
  muted: boolean;  // marks track skipped during execution
}

export interface LaneStepCardModel {
  id: string;                 // virtual step ID if expanded from blueprint
  sourceNodeId: string;       // parent blueprint ID or own node ID
  kind: "action" | "blueprint" | "manual" | "control";
  label: string;
  appId?: string;
  appLabel?: string;
  deviceId: string;
  targetDeviceId?: string;
  deviceRoleId?: string;
  targetDeviceRoleId?: string;
  delayBeforeMs: number;
  repeatCount: number;
  repeatDelayMs: number;
  payloadPreview: string;
  isBlueprintStep?: boolean;
  blueprintParentName?: string;
  isReceivingMirror?: boolean; // true when rendered on targetDeviceId lane
}

export interface PhoneLanesRenderInput {
  container: HTMLElement;
  nodes: LaneStepCardModel[];
  edges: Array<{ id: string; from: string; to: string; condition?: "always" | "on_success" | "on_failure" | string }>;
  devices: Array<{ id: string; displayName: string; statusLabel: string; color?: string; online: boolean }>;
  roles: LaneRole[];
  trackControls: Record<string, TrackControl>;
  executionState?: Record<string, StepExecOverlay> | null;
  activePlacement?: { deviceId: string; chainFromNodeId?: string };
  rippleMode: boolean;
  expandBlueprints: boolean;
}

export interface PhoneLanesEvents {
  onSelectStep: (payload: { nodeId: string; stepId: string; laneDeviceId: string }) => void;
  onChainNext: (payload: { fromNodeId: string; targetDeviceId: string }) => void;
  onAddStepToLane: (payload: { deviceId: string }) => void;
  onDropStepToCell: (payload: { nodeId: string; targetDeviceId: string; stageIndex: number }) => void;
  onToggleTrackControl: (payload: { deviceId: string; control: "locked" | "muted"; value: boolean }) => void;
  onEditWaitDelay: (payload: { nodeId: string; delayBeforeMs: number }) => void;
  onRippleDelete: (payload: { nodeId: string }) => void;
  onToggleBlueprintExpansion: (expanded: boolean) => void;
  onToggleRippleMode: (enabled: boolean) => void;
}
```

### 1.3 Current Coupling Points to Decouple

1. **Monolithic Renderer Ownership:** Phone Lanes lives inside `renderPlanProjection()` inside `ui/modules/graph-renderer.js` and shares closure state (`planProjection`, `projectionSignature`, `projectionChoice`, `phoneDefaultUsed`) with Canvas and Step Stack.
2. **Global DOM Selectors:** Direct queries to `#plan-projection`, `#plan-projection-content`, `#phone-lane-placement`, `#phone-lane-placement-text`, `#canvas-stage`, `#canvas-viewport`, `#board-caption`, `#app`, and `#board-tools`.
3. **Auto-Default Heuristic Coupled to Host State:** Automatically switches to `"lanes"` when `ids.length >= 2 && projectionChoice === null && !phoneDefaultUsed && !state.activeRun && !state.activeConfigNodeId`; host apps must own projection-mode policy.
4. **Blueprint Expansion Inline:** `expandBlueprintsForProjection` expands `pinned_snapshot.steps`, `exposed_params`, `{{bp_in.*}}`, and `repetitions` directly inside the view layer rather than receiving pre-expanded projection graphs from a pure transform.
5. **Role Dialog Coupled to `<dialog id="aux-dialog">`:** `openPlanRoles` in `ui/modules/phone-roles.js` mutates `#aux-dialog` and calls `scheduleValidation(0)` directly.

### 1.4 Packaging Strategy & Phased OpenVAL Migration

- **Package:** `@openval/phone-lanes` (pure ES module, zero build-step required, depends only on `@openval/plan-sequence` and `@openval/design-tokens`).
- **Phased Migration:**
  - *Phase A:* Extract `expandBlueprintsForProjection` + `roleColorFor` + `assignedLaneRole` as pure functions; replace `#...` DOM lookups with `container` root and `PhoneLanesEvents` callbacks.
  - *Phase B:* Mount in OpenVAL multi-device campaign composer to visualize concurrent handset test scripts with role-based bindings (`Sender`, `Receiver`, `Observer`).
- **Lean Alignment:**
  - **Flow:** Stage columns make cross-device bottlenecks and idle wait windows immediately visible.
  - **Pull:** `+ Next on <phone>` and `+ Next stage` drop slots let operators pull the next downstream step directly into the right device lane.
  - **Poka-yoke:** Role indirection prevents binding two roles to the same handset; `locked` tracks block accidental drags/edits; receiving-phone mirror cards explicitly warn `Receiving · observation not established`.

---

## 2. Step Stack

Linearized vertical stage-by-stage projection of a DAG workflow, grouping concurrent steps inside numbered execution stage headers with full live/historical execution state overlays.

### 2.1 Exact PUMA Canvas Source Files & Public Symbols

| File | Public Symbols / Key Internals | Responsibility |
|---|---|---|
| `ui/modules/plan-sequence.js` | `computePlanSequence(nodes, edges, activeRun, getNodePhones)` | Computes deterministic topological waves (`stages`), per-phone step counters (`perPhoneStep[pid]`), `globalOrder`, `predecessors`/`successors`, cycle fallback stage (`inCycle: true`), and `activeStageIndex`. |
| `ui/modules/graph-renderer.js` | `renderPlanProjection()` (stack branch), `renderProjectionExec(n, showExecOnProjection)`, `syncBoardToolsForView("stack")`, `compactNodePayload(node)`, `delayPillHtml(node)` | Renders `<section class="ic-stage-group">` cards per stage, hides canvas zoom/arrange controls (`#density-control`, `#zoom-*`, `#fit-btn`, `#arrange-btn`), overlays live run / test / repetition / review badges. |
| `ui/modules/run-overlay.js` | `evaluateLongRunningState(startedAtIso, nowMs)`, `syncLongRunFloat(...)` | Elapsed-time thresholds for slow/critical running steps. |

### 2.2 Host-Agnostic Interface Contract

```ts
export type StepExecKey =
  | "pending" | "running" | "passed" | "returned"
  | "confirmed" | "verified" | "needs_review"
  | "failed" | "rejected" | "skipped" | "cancelled";

export interface StepExecOverlay {
  key: StepExecKey;
  label: string;            // e.g. "Running (2/4)", "Verified", "Awaiting review"
  tooltip: string;
  durationText?: string;
  liveStartedAtIso?: string; // enables live elapsed ticker
  needsConfirmDot?: boolean;
  repetition?: { current: number; total: number; isActive: boolean };
  blueprintIteration?: { active: number; total: number; awaitingReviewCount: number };
}

export interface PlanSequenceStage<TNode = unknown> {
  index: number;
  number: number;      // 1-indexed
  nodeIds: string[];
  nodes: TNode[];
  isParallel: boolean; // nodeIds.length > 1
  isActive: boolean;
  inCycle: boolean;
}

export interface PlanSequenceResult<TNode = unknown> {
  stages: PlanSequenceStage<TNode>[];
  byNode: Record<string, {
    stageIndex: number;
    stageNumber: number;
    globalOrder: number;
    inCycle: boolean;
    phones: string[];
    perPhoneStep: Record<string, number>;
    predecessors: Array<{ fromId: string; fromStage: number; fromPhones: string[]; fromLabel: string; condition: string }>;
    successors: Array<{ toId: string; toStage: number; toPhones: string[]; condition: string }>;
  }>;
  activeStageIndex: number;
  orderedNodes: TNode[];
  hasCycle: boolean;
}

export interface StepStackController {
  render(input: {
    container: HTMLElement;
    sequence: PlanSequenceResult<LaneStepCardModel>;
    execByNodeId: Record<string, StepExecOverlay>;
    expandBlueprints: boolean;
    onSelectStep: (nodeId: string, stepId: string) => void;
    onInspectExecution?: (execNodeId: string) => void;
  }): void;
}
```

### 2.3 Current Coupling Points to Decouple

1. **Shared Projection Signature & DOM Shell:** Step Stack reuses `renderPlanProjection()` and `renderCardHtml()` in `graph-renderer.js`, coupling its re-render check (`projectionSignature`) to Phone Lanes and `state.activeTest`.
2. **Host-Injected Badge Derivation:** `renderProjectionExec` depends on host callbacks `deriveExecNodeBadge`, `execBadgeIconSvg`, `parseActionRepetition`, `bpEntryRepIndex`, and `formatExecDuration` rather than accepting a normalized `StepExecOverlay` map.
3. **Toolbar Hiding Side Effect:** `syncBoardToolsForView("stack")` directly toggles `.hidden` on `#density-control`, `#zoom-out-btn`, `#fit-btn`, `#arrange-btn` inside `#board-tools`.
4. **Blueprint-Step Execution Keying:** Assumes child execution keys follow `${node.id}__${step.id}` or `${node.id}__r${rep}__${step.id}` (as expanded by `puma_canvas/engine/blueprint_compiler.py`).

### 2.4 Packaging Strategy & Phased OpenVAL Migration

- **Package:**
  - `@openval/plan-sequence` (zero-dependency pure ESM wrapping `computePlanSequence` — immediately reusable in Node/browser).
  - `@openval/step-stack` (stateless DOM renderer + CSS card styles consuming `PlanSequenceResult` + `StepExecOverlay`).
- **Phased Migration:**
  - *Phase A:* Extract `ui/modules/plan-sequence.js` verbatim (already zero-import pure ESM!).
  - *Phase B:* Extract Step Stack card renderer using normalized `StepExecOverlay` so OpenVAL can render any DAG test plan, acquisition checklist, or verification pipeline as a linear stage stack.
- **Lean Alignment:**
  - **Flow:** Linearizes 2D graphs into an unambiguous sequential reading order with explicit stage boundaries (`Stage 1`, `Stage 2 · parallel`).
  - **Andon:** Live playhead stage highlight (`.is-playhead`), running progress sliver (`.ic-node-run-sliver`), and distinction between `Returned` (runner exited 0) vs `Confirmed` (practitioner reviewed) vs `Verified` (independent check) prevent false green signals.

---

## 3. Canvas Rendering

Interactive 2D directed-acyclic workflow canvas with orthogonal SVG edge routing, edge condition/execution badges, swimlane backdrop boxes, collapsible interactive minimap, smooth zoom/pan/fit camera, automatic LOD density scaling, and HTML string memoization.

### 3.1 Exact PUMA Canvas Source Files & Public Symbols

| File | Public Symbols / Key Internals | Responsibility |
|---|---|---|
| `ui/modules/graph-renderer.js` | `createGraphRenderer(deps)` → `{ effectiveNodeDensity, rememberView, restoreView, fitPlan, zoomAround, zoomAtCentre, applyCamera, renderPlanProjection, renderCanvas, resetPlanProjection, setPlanProjection, planProjectionActive }` | Full 2D node/edge/group/swimlane/minimap rendering and camera transforms. |
| `ui/modules/graph-renderer.js` (internals) | `orthogonalEdgePath(a, b, ox=4000, oy=4000)`, `orthogonalWirePath(x1, y1, x2, y2)`, `renderEdges(rects)`, `renderMinimap(rects, swimlanes, failedIds, passedIds)`, `updateMinimapViewport()`, `measureFitBounds(boxes, includeChrome)` | 4-regime orthogonal SVG router (same-lane straight, forward 2-bend rounded, cross-lane corridor drop, same-lane bottom loop), live wire preview, SVG `176×80` minimap with pointer drag-to-pan. |
| `ui/modules/graph-renderer.js` (memoization) | `_lastGroupLayerHtml`, `_lastEdgeLayerHtml`, `_lastEdgeBadgeLayerHtml`, `existingNodeEls` reconciliation, `rememberView()` / `restoreView(scn)` (`sessionStorage` key `canvas:view:<id>`) | Suppresses redundant SVG/group DOM rewrites during 60fps drag/zoom; persists tab-local camera + selection bound to `scenario.revision`. |
| `ui/modules/board-interactions.js` | Pointer drag, rubber-band multi-select, port-to-port wiring, snap targets | Companion interaction controller (outside renderer). |

### 3.2 Host-Agnostic Interface Contract

```ts
export interface CanvasNodeModel {
  id: string;
  x: number;
  y: number;
  kind: string;
  label: string;
  laneKey?: string;         // groups node into a horizontal backdrop swimlane
  laneLabel?: string;
  stageNumber?: number;
  accentColor?: string;
  appColor?: string;
  selected?: boolean;
  snapState?: "none" | "ready" | "blocked";
  density: "compact" | "detailed" | "technical";
  statusTone?: "idle" | "running" | "pass" | "warn" | "fail" | "muted";
  badges?: Array<{ label: string; epistemic?: string; tooltip?: string }>;
  bodyHtml?: string;        // host-supplied card inner slot (escaped)
}

export interface CanvasEdgeModel {
  id: string;
  from: string;
  to: string;
  condition?: "always" | "on_success" | "on_failure" | string;
  selected?: boolean;
  execTone?: "none" | "run" | "pass" | "warn" | "fail" | "dim";
  execMarker?: "" | "tick" | "break";
}

export interface CanvasCameraState {
  zoom: number; // clamped [0.1, 2.0]; auto-compact LOD when zoom < 0.72
  panX: number;
  panY: number;
}

export interface GraphCanvasController {
  mount(viewportEl: HTMLElement): void;
  setGraph(graph: {
    nodes: CanvasNodeModel[];
    edges: CanvasEdgeModel[];
    groups: Array<{ id: string; name: string; nodeIds: string[] }>;
    draftWire?: { fromNodeId: string; toX: number; toY: number } | null;
  }): void;
  setCamera(cam: Partial<CanvasCameraState>): void;
  getCamera(): CanvasCameraState;
  fitToContent(options?: { includeChrome?: boolean; animate?: boolean }): void;
  zoomAt(clientX: number, clientY: number, factor: number): void;
  setMinimapCollapsed(collapsed: boolean): void;
  destroy(): void;
}
```

### 3.3 Current Coupling Points to Decouple

1. **21 Injected Host Dependencies + Mutable `state`:** `createGraphRenderer` directly mutates `state.panX`, `state.panY`, `state.zoom`, `state.selectedNodes`, `state.selectedEdgeId`, `state.phoneLanePlacement` and reads `state.apps`, `state.devices`, `state.lastValidation`, `state.activeRun`, `state.activeTest`, `state.nodeIssues`, `state.nodeFixes`.
2. **Domain-Specific Card HTML Baked In:** `renderBlueprintCanvasNode`, `renderInstructionSummaryHtml`, `renderTechnicalMetaHtml`, `renderCompactVersionBadge`, and `renderOperatorNoteBadge` are tightly coupled to PUMA action schemas, version pins, and Appium validation diagnostics.
3. **Hardcoded Stage Origin Offset (`+4000, +4000`):** `orthogonalEdgePath` and `#edge-layer` hardcode a `4000px` SVG coordinate origin offset tied to `ui/canvas.css` stage dimensions.
4. **Hardcoded Global Element IDs:** Directly addresses `#canvas-viewport`, `#canvas-stage`, `#node-layer`, `#group-layer`, `#edge-layer`, `#edge-badge-layer`, `#canvas-minimap`, `#zoom-reset-btn`, `#fit-btn`, `#clear-btn`, `#undo-btn`, `#redo-btn`, `#dup-btn`, `#scenario-name`, `#plan-caption`, `#logs-btn`, `#expand-all-bp-btn`.
5. **View Persistence Storage Keys:** Hardcodes `sessionStorage` key `canvas:view:<id>` and `localStorage` key `MINIMAP_COLLAPSED_KEY`.

### 3.4 Packaging Strategy & Phased OpenVAL Migration

- **Package:** `@openval/graph-canvas` (ESM + stylesheet) separated into two layers:
  1. `geometry.js` — pure orthogonal router (`orthogonalEdgePath`, `orthogonalWirePath`), bounding-box fitter (`measureFitBounds`), and minimap projection math (zero DOM).
  2. `canvas-renderer.js` — camera, layer memoization, SVG edge/badge layer, and minimap widget accepting pluggable `renderNodeCard(node)` callbacks.
- **Phased Migration:**
  - *Phase A:* Extract `geometry.js` (orthogonal edge router + minimap math) with unit tests.
  - *Phase B:* Split `renderPlanProjection` out into `@openval/phone-lanes` and `@openval/step-stack`.
  - *Phase C:* Replace `#...` global IDs with scoped `[data-canvas-layer="..."]` queries inside a mounted `viewportEl`, enabling OpenVAL to embed workflow/lineage/artifact-dependency graphs in any pane.
- **Lean Alignment:**
  - **Flow:** Orthogonal corridor routing (`cross-lane wrap-back drop`) eliminates spaghetti curves so cross-device causal flows read left-to-right effortlessly.
  - **Andon:** Failed nodes (`ic-node-fail-badge` triangle + red minimap block), edge `break`/`tick` markers, and automatic LOD simplification (`zoom < 0.72`) keep anomalies visible even on 50-node graphs.
  - **Kaizen:** Layer-level HTML memoization (`_lastEdgeLayerHtml`, `_lastGroupLayerHtml`) eliminates layout thrash as graphs scale.

---

## 4. Journal Timeline

Synchronized multi-device horizontal timeline with a Golden Yellow playhead scrubber, greedy sub-row interval packing (up to 3 sub-rows per device lane), 6-tick timezone-aware ruler, 0.5×–4.0× zoom, per-lane salient note chips, and bidirectional grid selection linking.

### 4.1 Exact PUMA Canvas Source Files & Public Symbols

| File | Public Symbols / Key Internals | Responsibility |
|---|---|---|
| `ui/journal/shell.js` | `renderTimelinePanel(opts)`, `renderJournalSectionBar(opts)` | Pure HTML renderers for Run Header Bar, sub-view tabs (`timeline \| steps \| messages \| artifacts`), zoom toolbar (`0.5x..4.0x`, fit, collapse), 6-tick time ruler, multi-device swimlanes with greedy sub-row packing (`MAX_SUB_ROWS = 3`, `SUB_ROW_GAP_PCT = 0.6`, min bar width `8%`, `trackHeightPx = 4 + subRowCount * 26`), per-lane Notes sub-row (max 2 chips), and `.ov-tl-playhead` Golden Yellow scrubber. |
| `ui/modules/journal-workspace.js` | `jState.{subView, timelineZoom, timelineCollapsed, timelineLinked, playheadMs}`, `entriesForSubView()`, `snapPlayheadToEntry(entry)`, delegated click/scrub handlers (`[data-ov-tl-scrub]`, `[data-ov-tl-entry]`, `[data-ov-tl-zoom]`, `[data-ov-tl-toggle]`, `[data-ov-subview]`) | Orchestrates timeline zoom, playhead scrubbing → nearest-entry grid selection when `timelineLinked === true`, and table selection → playhead snap. |
| `ui/journal/tokens.css` | `.ov-timeline-shell`, `.ov-tl-canvas`, `.ov-tl-ruler`, `.ov-tl-lane`, `.ov-tl-track`, `.ov-tl-bar.is-*`, `.ov-tl-playhead`, `.ov-tl-playhead-pill` | Styling, sticky lane headers, playhead overlay positioning, dark/light token bindings. |

### 4.2 Host-Agnostic Interface Contract

```ts
export type TimelineTone = "passed" | "failed" | "partial" | "running" | "manual" | "skipped" | "retracted";

export interface TimelineEntry {
  id: string;
  deviceId: string;
  deviceLabel: string;
  startedAtIso: string;
  durationMs: number;
  label: string;
  tone: TimelineTone;
  noteSummary?: string; // error, practitioner note, or primary payload
}

export interface TimelinePanelProps {
  mountEl: HTMLElement;
  scopeTitle: string;
  entries: TimelineEntry[];
  totalEntriesCount: number;
  focusedEntryId: string;
  subView: "timeline" | "steps" | "messages" | "artifacts";
  zoom: number;           // clamped [0.5, 4.0], step 0.5
  collapsed: boolean;
  linkedToTable: boolean;
  playheadMs: number | null;
  timezone: string;       // IANA TZ (e.g. "UTC", "Europe/London")
}

export interface TimelinePanelEvents {
  onSelectEntry: (payload: { entryId: string; timestampMs: number }) => void;
  onScrubPlayhead: (payload: { timestampMs: number; domainStartMs: number; domainEndMs: number }) => void;
  onZoomChange: (nextZoom: number) => void;
  onToggleCollapsed: (collapsed: boolean) => void;
  onSubViewChange: (subView: TimelinePanelProps["subView"]) => void;
  onToggleLinked: (linked: boolean) => void;
  onFilterFailedChecks: () => void;
}
```

**Deterministic Packing Invariants (preserve verbatim):**
- Time domain pads `[minMs, maxMs]` by `padMs = max(1000, round(max(1000, maxMs - minMs) * 0.04))`.
- Bars clamp `widthPct ∈ [8, 98.6]`, `leftPct ∈ [0.4, 99.5 - widthPct]`.
- Sub-rows pack greedily up to `MAX_SUB_ROWS = 3` with `0.6%` horizontal clearance; overflow falls back to the earliest-ending sub-row.
- Playhead pill clamps `left: clamp(42px, <playPct>%, calc(100% - 42px))` so clock labels never clip at track edges.

### 4.3 Current Coupling Points to Decouple

1. **Event Handlers Live in `journal-workspace.js`:** `renderTimelinePanel` is pure HTML emission, while scrub math (`clientX` → `domainStart..domainEnd` interpolation and nearest-entry search) is embedded inside `journal-workspace.js` lines 5604–5680.
2. **Entry Shape Assumptions:** `shell.js` reads PUMA-specific fields (`effective_action_label`, `effective_retracted`, `run_outcome`, `effective_practitioner_outcome`, `scenario_name`). Adapter mapping to `TimelineEntry` cleanly isolates this.
3. **Domain Sub-View Tabs Fixed:** Sub-view tabs (`Timeline | Steps | Messages | Artifacts`) are hardcoded inside `renderTimelinePanel`; should be configurable via `subTabs` prop for OpenVAL forensic domains (e.g. `Timeline | Artefacts | Network | Filesystem`).

### 4.4 Packaging Strategy & Phased OpenVAL Migration

- **Package:** `@openval/journal-timeline` (ES module: `timeline-layout.js` pure packer + `timeline-panel.js` DOM renderer & scrubber controller + `timeline.css` consuming `--ov-*` tokens).
- **Phased Migration:**
  - *Phase A:* Extract `renderTimelinePanel` + scrub-to-timestamp math into a self-contained controller class (`createTimelinePanel(mountEl, events)`).
  - *Phase B:* Drop directly into OpenVAL's forensic case timeline view above its main evidence grid; wire `onScrubPlayhead` to OpenVAL's synchronized timestamp cursor.
- **Lean Alignment:**
  - **Flow:** Synchronized multi-device swimlanes expose causal timing gaps and cross-handset latency without switching screens.
  - **Andon:** Golden Yellow playhead + clickable red `✕ N failed checks` header pill immediately direct analyst attention to anomalies.
  - **5S:** 3-row capped packing and collapsible tracks preserve vertical screen real estate for the primary evidence grid.

---

## 5. GTL / Ground-Truth Inspection

Forensic-grade Ground-Truth Log (GTL) & entry inspection stack: 4-tab Entry Inspector, 6-dimension epistemic provenance model, append-only SQLite revision/amendment/retraction store with optimistic concurrency, hover-peek popover, and docked-split Evidence Lightbox with SHA-256 verification and inline review autosave.

### 5.1 Exact PUMA Canvas Source Files & Public Symbols

| File | Public Symbols / Key Internals | Responsibility |
|---|---|---|
| `ui/journal/inspector.js` | `renderInspector(opts)`, `pickSmartInspectorTab(requestedTab, entry)`, `createInspectorAutoSave({ onAutoSave, debounceMs = 1500 })`, `formatInspectorParamValue(v, esc)` | 4-tab inspector (`record` Summary, `evidence` Evidence, `values` Details, `lineage` History); 6 provenance dimensions; expected-outcomes SHA-256 lock (`verified \| tampered \| locked \| none`); environment lifecycle chain; inline screenshot preview; GTL auto-load + empty-file `results.json` diagnostic fallback; debounced 1500ms autosave. |
| `ui/journal/lightbox.js` | `createEvidenceLightbox(opts)` → `{ open, close, flushAutoSave, isOpen, isLightboxOpen, isSplitOpen, toggleSplit, destroy }` | Fullscreen modal + docked right split viewer (`min(760px, 56vw)`); side-by-side image + GTL/log viewer (`>= 900px`); 64KB / 200-line log preview; live SHA-256 verification banner; inline `1`–`4` verdict shortcuts + autosave; strict URL/path sanitizer rejecting `javascript:`, `data:`, `file:`, `//`. |
| `ui/journal/hover-peek.js` | `createHoverPeek(opts)` | 200ms hover-delay preview popover (24 lines / 4KB text or thumbnail image); zero new browser tabs. |
| `ui/journal/journal-ui-contract.json` | Machine-readable UI/UX contract (`chrome_budget`, `eight_user_refinements`, `row_schemas`, `aria_and_keyboard`) | Authoritative verification contract shared between UI and Playwright tests. |
| `journal_store.py` | `ensure_schema(db)`, `normalise_provenance_dimensions(...)`, `summarize_provenance_dimensions(...)`, `record_automated_action(...)`, `add_manual_entry(...)`, `amend_entry(...)`, `retract_entry(...)`, `set_practitioner_outcome(...)`, `link_entries(...)`, `analyze_causal_timeline(...)`, `get_entry_inspector_metadata(entry_id)`, `append_environment_lifecycle_event(...)`, `attach_expected_outcomes(...)`, `read_evidence_snippet(...)`, `read_evidence_image(...)`, `verify_evidence_file(...)`, `query_entries(...)` | Append-only SQLite store with `BEFORE UPDATE` / `BEFORE DELETE` abort triggers (`trg_journal_entries_no_update`, `trg_journal_entries_no_delete`, `trg_env_lifecycle_no_update`, `trg_env_lifecycle_no_delete`), SHA-256 chain ledger (`AppendOnlyLedger`), causal graph sorting, and safe evidence file reading. |

### 5.2 Host-Agnostic Interface Contract

**6-Dimension Epistemic Provenance Schema (JSON / TypeScript):**

```ts
export interface ProvenanceDimensions {
  content_origin: "generated" | "user_supplied" | "template_derived" | "real_observed" | "unknown";
  execution_method: "puma_behavioural" | "farm_provisioned" | "manual_user" | "assisted_hybrid" | "service_api" | "not_executed";
  device_environment: "physical" | "virtual" | "none" | "unknown";
  activity_outcome: "succeeded" | "failed" | "partial" | "uncertain" | "skipped" | "not_attempted" | "planned";
  observed_evidence: { count: number; types: string[]; status: "none" | "present" | "unverified" };
  practitioner_verdict: "unreviewed" | "confirmed" | "discrepancy" | "inconclusive" | "not_applicable";
}

export interface EvidenceRef {
  kind: "screenshot" | "gtl" | "log" | "ui_hierarchy" | "file" | string;
  path?: string;
  url?: string;
  downloadUrl?: string;
  label?: string;
  sha256?: string;
  byte_size?: number;
}

export interface InspectorDataProvider {
  fetchInspectorMeta(entryId: string): Promise<{
    provenance_dimensions: ProvenanceDimensions;
    expected_outcomes?: { status: "verified" | "tampered" | "locked" | "none"; manifest_sha256?: string; negative_space_json?: unknown };
    environment_lifecycle_events: Array<{ event_type: string; environment_epoch_id?: string; clock_offset_ms?: number | null; created_at: string }>;
  }>;
  fetchSnippet(target: string, opts?: { maxLines?: number; maxBytes?: number }): Promise<{
    ok: boolean; snippet?: string; is_empty?: boolean; empty_reason?: string;
    line_count?: number; byte_size?: number; truncated?: boolean;
    diagnostic_fallback?: { exception_type?: string; exception_message?: string; execution_stage?: string; outcome_status?: string; reconciliation_reason?: string };
    error?: string;
  }>;
  verifyEvidenceFile(path: string, expectedSha256?: string): Promise<{
    exists: boolean; actual_sha256?: string; hash_match: boolean | null; byte_size?: number; error?: string;
  }>;
  saveReview(payload: { entryId: string; outcome: string; note: string; expectedRevision: number }): Promise<{ revision_n: number }>;
}
```

**Python Store Protocol (`AppendOnlyJournalStore`):**

```python
class AppendOnlyJournalStore(Protocol):
    def amend_entry(self, entry_id: str, body: dict[str, Any], *, source_key: str = "") -> dict[str, Any]: ...
    def retract_entry(self, entry_id: str, body: dict[str, Any]) -> dict[str, Any]: ...
    def set_practitioner_outcome(self, entry_id: str, body: dict[str, Any]) -> dict[str, Any]: ...
    def get_entry_inspector_metadata(self, entry_id: str) -> dict[str, Any]: ...
    def verify_evidence_file(self, raw_path: str, expected_sha256: str = "") -> dict[str, Any]: ...
    def read_evidence_snippet(self, raw_path: str, max_bytes: int = 16384, max_lines: int = 80) -> dict[str, Any]: ...
```

### 5.3 Current Coupling Points to Decouple

1. **Direct `fetch()` Inside `inspector.js`:** `maybeLazyEnrichInspector` calls hardcoded `fetch('/api/journal/entries/${id}/inspector')` directly instead of calling an injected `dataProvider.fetchInspectorMeta(id)`.
2. **Hardcoded Capture/Evidence URL Regexes:** Both `inspector.js` and `lightbox.js` whitelist `/^\/api\/capture\/.../` and `/^\/api\/journal\/evidence-file\?path=.../` and `/^\/api\/runs\/...\/download$/`. Replace with an injected `urlPolicy` validator object.
3. **Workspace Theme Lookup in `lightbox.js`:** `syncThemeFromWorkspace` queries `document.getElementById("journal-workspace")` directly; should accept an optional `themeRoot` element.
4. **Backend Store Coupled to `workbench`:** `journal_store.py` imports `workbench as wb` (`wb.DATA`, `wb.transaction()`, `wb.devices()`) and `execution_ledger.AppendOnlyLedger`. Inject `db_factory` + `ledger_dir` + `evidence_roots` allowlist.
5. **Retry Logic Lives in Workspace Orchestrator:** Optimistic-concurrency `409 Conflict` retry (`postEntryOutcomeWithRetry`) lives in `journal-workspace.js` instead of inside the autosave/data-provider layer.

### 5.4 Packaging Strategy & Phased OpenVAL Migration

- **Packages:**
  - `@openval/gtl-inspector` (ESM bundle: `inspector.js`, `lightbox.js`, `hover-peek.js`, `shortcuts.js` — zero external runtime deps).
  - `openval-journal-store` (Python wheel: SQLite append-only schema + triggers + provenance normalizer + causal analyzer + evidence verifier).
- **Phased Migration:**
  - *Phase A:* Inject `InspectorDataProvider` and `urlPolicy` into `inspector.js` and `lightbox.js` (keeping PUMA `/api/...` as defaults for 100% backward compatibility).
  - *Phase B:* Adopt the 6-dimension `ProvenanceDimensions` schema and append-only revision/retraction triggers as OpenVAL's canonical Ground-Truth record layer.
  - *Phase C:* Adopt `createEvidenceLightbox` (split mode + SHA-256 verifier + `1`–`4` rapid triage shortcuts) across all OpenVAL tool-output verification workflows.
- **Lean Alignment:**
  - **Jidoka (Built-in Quality / Stop-the-Line):** SQLite `BEFORE UPDATE`/`BEFORE DELETE` triggers and `expected_outcomes` SHA-256 tamper detection make silent data alteration impossible; empty GTL files automatically surface `results.json` failure diagnostics instead of blank screens.
  - **Andon:** Separation of `Execution Outcome` vs `Practitioner Verdict` prevents unverified runner success from masquerading as ground truth.
  - **Kaizen:** `1500ms` debounced autosave + `j`/`k` stepping + `1`–`4` verdict hotkeys compress analyst review cycle time without losing auditability.

---

## 6. Design Tokens

Sanzo Wada Combination No. 179 light palette + coherent Dark Lab companion, triple-redundant 12-state epistemic badge grammar, Swiss/Bringhurst numeric/forensic monospace utilities, WCAG 2.2 AA/AAA contrast guarantees, and strict zero-CDN offline CSS delivery.

### 6.1 Exact PUMA Canvas Source Files & Public Symbols

| File | Public Symbols / CSS Contract | Responsibility |
|---|---|---|
| `ui/design-tokens.css` (1,449 LOC) | `:root`, `@media (prefers-color-scheme: dark)` (`:root:not([data-theme="light"])`), `[data-theme="light"\|"dark"]`, `--puma-wada-*`, `--puma-bg-*`, `--puma-text-*`, `--puma-ep-*` (36 epistemic tokens across 12 states), `.puma-ep-badge[data-epistemic="..."]`, `.puma-num`, `.puma-mono`, `.puma-btn*`, `.puma-pill*`, `dialog.puma-dialog`, `.puma-toast`, `.puma-banner` | Canonical token source of truth shared across Home, Device Manager, Library, Build, Journal, and Modals. |
| `ui/journal/tokens.css` (5,752 LOC) | `--ov-*` semantic aliases cascading onto `var(--puma-*, <fallback>)` across `[data-journal-theme="light"\|"dark"]` and `[data-journal-density="clean"\|"compact"\|"detailed"\|"technical"]` | Journal-scoped layout tokens (`--ov-bar-1-h: 44px`, `--ov-row-h: 30..54px`) and component styles. |
| `ui/assets/puma-classic.tokens.json` | Machine-readable JSON token export | Static reference for tooling/theme tests. |

### 6.2 Host-Agnostic Interface Contract

**Canonical Color & Contrast Contract (WCAG 2.2 AA/AAA):**

| Token Role | Light (`[data-theme="light"]`) | Dark Lab (`[data-theme="dark"]`) | Verified Contrast Contract |
|---|---|---|---|
| Canvas / Base | `#F5F8FC` (Mist Blue) | `#0E1522` (Deep Navy-Slate) | Neutral ground; zero glare |
| Surface / Panel | `#FFFFFF` (Paper White) | `#152033` | Elevated panel separation via 1px hairline border |
| Primary Anchor | `#1C4286` (Deep Lyons Blue) | `#2555A8` btn / `#8BB8F8` ink | White `#FFFFFF` on `#1C4286` ≥ 9.8:1 (AAA) |
| Spatial Beacon / Playhead | `#F3A257` (Golden Yellow) | `#F3A257` | Deep Ink `#14243B` on `#F3A257` = **7.52:1** (AAA) |
| Destructive / Failure | `#B32B16` ink / `#C4321B` solid / `#DD4027` graphic | `#FF9988` ink / `#C4321B` solid / `#EB5A42` graphic | `#B32B16` on `#FDECE9` = **5.61:1**; white on `#C4321B` = **5.50:1** |
| Verified / Pass | `#1F7A4C` on `#E6F4EC` | `#6EE0A8` on `#122B20` | **4.69:1** (AA) |
| Warning / Partial | `#8A4F08` on `#FEF4E2` | `#F5B36E` on `#2E2212` | **6.01:1** (AA) |
| Manual / Provisioned | `#5A3685` on `#F3EEFA` | `#CBB2F0` on `#231A33` | **8.01:1** (AAA) |
| Text Primary / Secondary / Muted / Disabled | `#14243B` / `#42546D` / `#5E6F87` / `#64758C` | `#EAF0F8` / `#B7C6DC` / `#8DA2BF` / `#768AA6` | Primary **15.61:1**, Secondary **7.72:1**, Muted **5.12:1** (White) / **4.81:1** (Mist), Disabled **≥ 4.6:1** |
| Control Border / Non-Text | `#7389A8` | `#5E7494` | **3.51:1** (WCAG 2.2 SC 1.4.11 ≥ 3.0:1) |

**12-State Triple-Redundant Epistemic Palette (`data-epistemic`):**

| State (`data-epistemic`) | Prefix Glyph | Border Geometry | Semantic Meaning |
|---|---|---|---|
| `verified_observed` | `✓` (`\2713`) | `1px solid` | Independently verified / observed ground truth |
| `succeeded` | `✓` (`\2713`) | `1px solid` (soft border) | Executed and returned without error |
| `failed` | `✕` (`\2715`) | `1.5px solid` | Attempted and failed |
| `discrepancy` | `≠` (`\2260`) | `3px double` | Contradiction between expected/observed or verdict |
| `partial` | `◐` (`\25D0`) | `1px dashed` | Partially completed / degraded |
| `inconclusive` | `?` | `1px dotted` | Attempted; outcome cannot be confirmed |
| `running` | `◉` (`\25C9`) | `1.5px solid` | Currently executing |
| `unreviewed` | `○` (`\25CB`) | `1px dashed` | Returned; awaiting practitioner review |
| `synthetic_generated` | `◇` (`\25C7`) | `1px dashed` | Synthetic or template-derived data |
| `manual_user` | `✎` (`\270E`) | `1px solid` | Manual practitioner observation |
| `not_attempted` | `—` (`\2014`) | `1px dotted` | Skipped / planned / never executed |
| `retracted` | `⊘` (`\2298`) | `1px dashed` + `line-through` | Superseded or marked invalid (kept for audit) |

**Zero-CDN Offline CSS Contract:**
- **Zero external fetches:** No `@import url(https://...)`, no Google Fonts, no external CDN icon sheets.
- **System font stacks:** `--ov-font-sans: "Inter", "Segoe UI Variable", "Segoe UI", system-ui, -apple-system, sans-serif`; `--ov-font-mono: "JetBrains Mono", "Cascadia Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace`.
- **Forensic typography invariants:** `.puma-num` enforces `font-variant-numeric: tabular-nums lining-nums`; `.puma-mono` enforces `font-variant-ligatures: none; font-feature-settings: "liga" 0, "calt" 0, "dlig" 0` so SHA-256 hashes, serials, and SQL WHERE operators (`!=`, `<=`, `->`) never visually mutate.
- **Motion & Hit Targets:** All interactive controls `>= 24×24px` (WCAG 2.2 SC 2.5.8); `@media (prefers-reduced-motion: reduce)` disables all transitions and spinner animations.

### 6.3 Current Coupling Points to Decouple

1. **Workspace-Specific Theme Attribute Selectors:** `ui/design-tokens.css` duplicates light/dark blocks across `[data-theme]`, `[data-home-theme]`, `[data-farm-theme]`, `[data-library-theme]`, and `[data-journal-theme]`. Consolidate to a single `[data-theme="light"|"dark"]` + optional host alias layer.
2. **PUMA Dialog ID Selectors in `design-tokens.css`:** Lines 1070–1220 style `#aux-dialog`, `#export-run-dialog`, `#picker-dialog`, `#device-config-modal`, `#overwrite-confirm-dialog`, `#overwrite-cancel-btn`, and `#overwrite-yes-btn` directly. Move ID selectors to app-level `ui/canvas.css`; keep only class primitives (`.puma-dialog` → `.ov-dialog`).
3. **Token Prefix Duplication:** `--puma-*` vs `--ov-*` aliases exist because Journal was designed for OpenVAL portability while Build used `--puma-*`. Standardize the canonical exported package on `--ov-*` (or W3C DTCG JSON generating both `--ov-*` and `--puma-*` aliases).
4. **Hardcoded Monolithic `ui/journal/tokens.css` (5,752 LOC):** Mixes pure tokens (lines 1–280) with full Journal component CSS (lines 281–5752). Split into `tokens-core.css` (~280 LOC) and per-component stylesheets.

### 6.4 Packaging Strategy & Phased OpenVAL Migration

- **Package:** `@openval/design-tokens` distributing:
  - `tokens.json` (W3C Design Tokens Community Group format — single source of truth)
  - `dist/tokens.css` (CSS custom properties + Light/Dark Lab + `prefers-color-scheme`)
  - `dist/epistemic-badges.css` (12-state triple-redundant badge system)
  - `dist/primitives.css` (buttons, pills, dialogs, banners, toasts, `.num`/`.mono` utilities)
  - `tests/contrast.test.mjs` (automated WCAG 2.2 AA/AAA contrast CI gate)
- **Phased Migration:**
  - *Phase A:* Publish `@openval/design-tokens` immediately; link in OpenVAL shell `<head>` with zero runtime JS dependency.
  - *Phase B:* Map all OpenVAL validation verdicts, tool runs, and artefact provenance states onto the 12 `data-epistemic` states.
- **Lean Alignment:**
  - **Andon:** Triple-redundant epistemic encoding (glyph + border + contrast-verified color) guarantees color-blind and grayscale-print legibility.
  - **5S:** Flat Swiss elevation (zero card shadow bloat) and tabular numerals create instant visual order across dense forensic tables.
  - **Poka-yoke:** Contrast CI gates and ligature-disabled monospace prevent misreading hashes or mistaking `Failed` for `Not attempted`.

---

## 7. Scenario Portability

Hardware-agnostic, privacy-scrubbed workflow interchange via normalized `puma-scenario-v1` graphs, `.portable.json` abstract-role envelopes, and Factorio-inspired `PUMABP1:` compressed & SHA-256-verified blueprints, blueprint books, and deterministic campaign matrices.

### 7.1 Exact PUMA Canvas Source Files & Public Symbols

| File | Public Symbols / Key Internals | Responsibility |
|---|---|---|
| `puma_canvas/engine/models.py` | `normalize_scenario(raw)` | Validates & normalizes `puma-scenario-v1` graph (`defaults`, `interruption_policy`, `nodes`, `edges`, `groups`, `phone_roles`, `track_controls`, `operator_notes`, `device_file_bindings`, `produced_file_output`, `synthetic_provenance`). |
| `puma_canvas/engine/portable.py` | `export_portable_scenario(raw_or_id)`, `import_portable_scenario(payload, role_bindings=None, save=False)` | Exports `schema_version: "1.0"` (`portable: True`, `policy: "minimised_abstract_roles"`); scrubs `_SENSITIVE_BINDING_KEYS`, `RECIPIENT_INPUTS`, `ACCOUNT_INPUTS`, `_PORTABLE_SENSITIVE_SESSION_KEYS`, `metadata.{device_serials,local_paths,operator_notes}`; rewrites peer template vars to `{{contact.display}}` / `{{contact.identifier}}`; fail-closed import (`ready_to_run: False`, never guesses local devices). |
| `portable_plan.py` | `validate_envelope(payload, bindings, devices)`, `strip_authority(graph)`, `prepare_import(...)` | Strict schema validation rejecting execution manifests/records (`puma-canvas-execution-manifest-v1`), raw local `device_id`s, unknown roles, and silent `writes_authorized: true`. |
| `blueprints.py` | `BLUEPRINT_SCHEMA_VERSION = "puma-blueprint-v1"`, `PORTABLE_STRING_PREFIX = "PUMABP1:"`, `BOOK_PACKAGE_FORMAT = "puma-blueprint-book-v1"`, `compute_content_hash(bp)`, `normalize_blueprint(...)`, `validate_blueprint(...)`, `export_blueprint_package(bp_id, revision=0)`, `decode_blueprint_payload(raw_or_string)`, `import_blueprint_package(...)`, `export_blueprint_book(book_id)`, `import_blueprint_book(...)`, `compare_blueprint_versions(...)`, `blueprint_campaign_contract(bp_id, revision=0)`, `preview_blueprint_campaign(request)`, `expand_blueprint_for_campaign_row(...)` | Compressed `PUMABP1:` codec (`zlib` level 9 + URL-safe Base64, 4 MiB decompression bomb guard), canonical SHA-256 content hash (`portable_content_sha256`), recursive-reference & cycle prevention, bounded JSON book trees (2 MiB / 32 books / 128 blueprints / depth 8), deterministic campaign trial matrix preview (`preview_sha256`). |

### 7.2 Host-Agnostic Interface Contract

**Portable Scenario Envelope (`.portable.json`):**

```json
{
  "schema_version": "1.0",
  "portable": true,
  "policy": "minimised_abstract_roles",
  "exported_at": "2026-01-01T12:00:00.000+00:00",
  "source_scenario_id": "scn-abc123",
  "roles": [
    { "role_id": "role_1", "label": "Sender", "platform": "android", "required_apps": ["whatsapp"] }
  ],
  "scenario": {
    "schema_version": "puma-scenario-v1",
    "id": "scn-abc123",
    "name": "Two-Phone Messaging Validation",
    "revision": 1,
    "seed": 42,
    "defaults": { "writes_authorized": false, "timeout_s": 120, "on_failure": "stop" },
    "nodes": [
      { "id": "n-1", "kind": "action", "role_id": "role_1", "device_id": "", "app_id": "whatsapp", "action_id": "send_message", "inputs": {} }
    ],
    "edges": []
  },
  "redacted_fields": ["defaults.writes_authorized", "n-1.device_id"]
}
```

**`PUMABP1:` Wire Format & Campaign Contract:**

```text
PUMABP1:<urlsafe_base64(zlib_compress_lvl9(utf8_json({
  "format": "puma-blueprint-v1",
  "exported_at": ISO8601_UTC,
  "security_notice": string,
  "blueprint": {
    ...,
    "source_revision": { "blueprint_id", "revision", "version", "source_content_sha256" },
    "content_hash": sha256_hex,
    "portable_content_sha256": sha256_hex
  }
})))>
```

**Python Protocol (`PortableScenarioCodec`):**

```python
class ActionCatalogProvider(Protocol):
    def definitions(self) -> dict[str, dict[str, Any]]: ...
    def extract_template_vars(self, text: Any) -> list[str]: ...
    def sensitive_input_keys(self) -> frozenset[str]: ...

class PortableScenarioCodec(Protocol):
    def export_scenario(self, scenario: dict[str, Any], devices: dict[str, dict[str, Any]]) -> dict[str, Any]: ...
    def import_scenario(
        self, payload: dict[str, Any], devices: dict[str, dict[str, Any]], role_bindings: dict[str, str] | None = None
    ) -> dict[str, Any]: ...
    def encode_blueprint(self, blueprint: dict[str, Any]) -> tuple[dict[str, Any], str]: ...
    def decode_blueprint(self, raw_or_string: dict[str, Any] | str) -> dict[str, Any]: ...
```

### 7.3 Current Coupling Points to Decouple

1. **Catalogue Coupling:** `blueprints.py` and `portable.py` call `action_catalog.definitions(wb.RESEARCH)` and `action_catalog.RECIPIENT_INPUTS` / `ACCOUNT_INPUTS` / `TARGETS` directly. Inject an `ActionCatalogProvider` so OpenVAL can plug in any tool/action schema (mobile, desktop, cloud, network).
2. **Persistence & Secret Scanner Imports:** Direct imports of `workbench as wb`, `farm_domain.reject_secrets`, `scenario_engine`, and `migrations`. Extract secret scanning (`reject_secrets`) and SQLite persistence behind repository interfaces.
3. **Wire Prefix & Schema Strings:** `PUMABP1:` and `puma-blueprint-v1` / `puma-scenario-v1` are PUMA-branded. Keep `PUMABP1:` as a supported v1 compatibility codec while allowing OpenVAL to register a versioned alias (`OVBP1:` / `openval-scenario-v1`) using the exact same canonical hash & decompression-bomb safeguards.
4. **Hardcoded iOS Exception in `models.py`:** Line 154 special-cases `("ios_settings", "set_auto_lock")` `seconds: None -> "null"`; move into action-field coercion hooks provided by `ActionCatalogProvider`.

### 7.4 Packaging Strategy & Phased OpenVAL Migration

- **Package:** `openval-scenario-portable` (pure stdlib Python wheel: `models.py`, `envelope.py`, `blueprint_codec.py`, `campaign_contract.py`, `secret_guard.py`). Zero third-party dependencies.
- **Phased Migration:**
  - *Phase A:* Extract pure validation/codec/hash functions (`portable_plan.py` + `compute_content_hash` + `decode_blueprint_payload` + `preview_blueprint_campaign`) with injected `ActionCatalogProvider`.
  - *Phase B:* Enable OpenVAL to import/export PUMA Canvas `.portable.json` and `PUMABP1:` strings natively so forensic labs share reproducible validation scenarios across both tools.
- **Lean Alignment:**
  - **Poka-yoke:** Decompression-bomb cap (4 MiB), cycle detection, duplicate-role rejection, automatic `writes_authorized=False` stripping, `reject_secrets`, and `portable_content_sha256` verification make unsafe imports structurally impossible.
  - **Pull:** `blueprint_campaign_contract` + `preview_blueprint_campaign` enable parameterized dataset-driven trials (Postman-style row matrices) without hardcoding device IDs.
  - **5S:** Normalized `puma-scenario-v1` graphs keep every exported plan minimal, deterministic, and free of host-local clutter.

---

## 8. Device Management

Backend-neutral `DeviceProvider` abstraction, persistent SQLite `FarmService` (inventory, readiness prep profiles, TTL leases, Appium port pool, immutable environment snapshots, compatibility matrix), and stdlib-only disposable AVD manager with strict fail-closed host protection.

### 8.1 Exact PUMA Canvas Source Files & Public Symbols

| File | Public Symbols / Key Internals | Responsibility |
|---|---|---|
| `puma_canvas/device_provider.py` | `DeviceProvider(ABC)` (8 methods: `discover_devices`, `resolve_identity`, `check_readiness`, `get_app_inventory`, `acquire_reservation`, `release_reservation`, `capture_environment_snapshot`, `get_capabilities`), `ReservationLease` (frozen dataclass), `LocalAdbDeviceProvider`, `get_device_provider`, `set_device_provider`, `reset_device_provider` | Clean backend-neutral provider contract & thread-safe singleton registry. |
| `puma_canvas/farm_provider.py` | `FarmDeviceProvider(DeviceProvider)`, `install_farm_provider(service=farm_service)` | Adapts `farm_service` to `DeviceProvider`; implements atomic multi-device lease acquisition with `multi_device_rollback`. |
| `puma_canvas/farm_service.py` (6,391 LOC) | `ensure_schema`, `list_devices`, `register_device`, `update_device`, `archive_device`, `refresh_inventory`, `evaluate_prep_profile`, `acquire_lease`, `release_lease`, `reap_stale_leases`, `allocate_appium_port`, `start_managed_appium`, `stop_managed_appium`, `appium_status`, `capture_snapshot`, `record_environment_transition`, `record_snapshot_restored`, `list_compatibility_matrix`, `set_operational_state`, `get_reset_readiness`, `list_hosts`, `upsert_host`, `LeaseConflictError` | 11 SQLite tables (`farm_devices`, `farm_env_snapshots`, `farm_prep_profiles`, `farm_leases`, `farm_appium_pool`, `farm_device_events`, `farm_account_aliases`, `farm_screenshots`, `farm_hosts`, `farm_app_compatibility`, `device_environment_transitions`); Appium pool (`4723..4799`, managed `4725..4799`, never kills external Appium); `DEFAULT_LEASE_TTL_SECONDS = 900`; `EPOCH_MINTING_EVENTS`. |
| `puma_canvas/avd_manager.py` (2,248 LOC) | `PROTECTED_AVD_NAMES = {"Medium_Phone_API_35"}`, `FARM_MARKER_FILENAME = ".puma_farm_managed.json"`, `AvdSafetyError`, `AvdError`, `AvdStartError`, `discover_sdk`, `list_system_images`, `list_avds`, `create_disposable_avd`, `assert_disposable_avd_target`, `start_avd`, `stop_avd`, `save_snapshot`, `load_snapshot`, `delete_snapshot`, `delete_disposable_avd`, `get_virtual_device_identity`, `get_host_resources`, `recommended_max_concurrent_avds`, `get_avd_farm_overview`, `validate_emulator_port` | Stdlib-only isolated AVD lifecycle (works without `avdmanager`/`cmdline-tools` by authoring `.ini`/`config.ini` directly); fail-closed host protection (blocks protected names, host `.android/avd` overlap, symlinks/junctions, Windows reserved names, odd/out-of-range ports `5554..5682`). |

### 8.2 Host-Agnostic Interface Contract

**Python Provider Protocol (already clean in `device_provider.py`):**

```python
@dataclass(frozen=True)
class ReservationLease:
    lease_id: str
    owner: str
    device_ids: tuple[str, ...]
    serials: tuple[str, ...]
    fences: dict[str, dict[str, str]]  # device_id -> { lease_id, appium_port, expires_at }
    acquired_at: str
    provider: str = "local_adb"

class DeviceProvider(ABC):
    def discover_devices(self) -> list[dict[str, Any]]: ...
    def resolve_identity(self, device_ref: str) -> dict[str, Any]: ...
    def check_readiness(self, device_ids: Sequence[str]) -> dict[str, Any]: ...
    def get_app_inventory(self, device_id: str) -> list[dict[str, Any]]: ...
    def acquire_reservation(self, device_ids: Sequence[str], owner: str = "") -> ReservationLease: ...
    def release_reservation(self, lease: ReservationLease) -> None: ...
    def capture_environment_snapshot(self, device_id: str) -> dict[str, Any]: ...
    def get_capabilities(self, device_id: str) -> dict[str, Any]: ...
```

**Disposable AVD Safety Contract (`avd_manager.py`):**
- Every mutating call (`create_disposable_avd`, `start_avd`, `stop_avd`, `delete_disposable_avd`, `save_snapshot`, `load_snapshot`) **must** pass an explicit `avd_home` that passes `_ensure_isolated_avd_home(avd_home, host_avd_home)` (zero containment overlap with `~/.android/avd` or `$ANDROID_EMULATOR_HOME/avd`).
- Target AVD directory **must** contain `FARM_MARKER_FILENAME` (`.puma_farm_managed.json` → parameterize to configurable marker filename with legacy fallback) and **must not** match `PROTECTED_AVD_NAMES` or traverse any symlink/NTFS junction (`_is_reparse_point`).
- Port range strictly enforced to even console ports `5554..5682` (`adb` occupies `port + 1`).

### 8.3 Current Coupling Points to Decouple

1. **`farm_service.py` Bound to `workbench.sqlite3`:** `_open_db()` hardcodes `wb.DATA / "workbench.sqlite3"`, `LeaseConflictError` inherits `wb.ConflictError`, and `farm_service.py` imports `action_catalog`, `farm_domain`, `puma_canvas.synthetic_provisioner`, and `puma_canvas.compatibility`.
2. **`FarmDeviceProvider` Fallback Bridge to `wb.devices()`:** `list_devices()` and `acquire_reservation()` conditionally fall back to `import workbench as wb` when `self._service is farm_service`. Remove fallback once a single inventory store is authoritative.
3. **`LocalAdbDeviceProvider` Lazy Imports:** Imports `workbench`, `farm_domain`, `device_ownership`, `normal_readiness`, and `test_device_registry` inside methods.
4. **Hardcoded Protected AVD Set:** `PROTECTED_AVD_NAMES = frozenset({"Medium_Phone_API_35"})` is duplicated in both `farm_service.py` and `avd_manager.py`. Make protected AVD names a configurable policy list (with host-directory isolation as the structural guarantee).
5. **Single-File Weight of `farm_service.py` (6,391 LOC):** Combines SQLite schema, ADB probing, Appium pool, lease manager, synthetic provisioning hooks, screenshot capture, and compatibility matrix. Split into `inventory.py`, `leases.py`, `appium_pool.py`, `prep_profiles.py`, and `snapshots.py`.

### 8.4 Packaging Strategy & Phased OpenVAL Migration

- **Package:** `openval-device-farm` (Python wheel, stdlib-only core):
  - `openval_farm.provider` (`DeviceProvider`, `ReservationLease`)
  - `openval_farm.avd` (re-packaged `avd_manager.py` — **already 100% stdlib, zero PUMA imports!**)
  - `openval_farm.service` (decoupled SQLite store accepting `db_path: Path`, `artifact_dir: Path`, and optional `compatibility_plugin`)
- **Phased Migration:**
  - *Phase A:* Extract `avd_manager.py` first — it has **zero** imports of `workbench` or `puma_canvas` and is immediately drop-in ready for OpenVAL virtual regression labs.
  - *Phase B:* Adopt `DeviceProvider` + `ReservationLease` as OpenVAL's device abstraction so OpenVAL tools can share physical lab handsets with PUMA Canvas without ADB/Appium collisions.
  - *Phase C:* Migrate `farm_service.py` tables into a shared SQLite/service daemon (`farm_hosts` already models multi-host `windows`/`ssh`/`https` endpoints).
- **Lean Alignment:**
  - **Jidoka:** `LeaseConflictError`, multi-device rollback, and `AvdSafetyError` fail-closed guards stop conflicting runs and prevent host AVD corruption before a single byte is modified.
  - **Poka-yoke:** Prep profiles (`min_battery_pct`, `min_storage_free_mb`, `max_clock_offset_ms`, `required_packages_any`) mistake-proof pre-run lab readiness; epoch-minting transitions (`wipe`, `snapshot_restored`) guarantee clock/state isolation.
  - **5S:** Immutable `farm_env_snapshots` (SHA-256 hashed) and `operational_state` (`available | quarantined | maintenance`) keep the device lab clean and auditable.

---

## 9. Export Mechanisms

Forensic-grade, streaming, secret-scrubbed reporting engine: 9-sheet constant-memory XLSX workbooks with formula neutralization and Excel 32,767-char truncation notices, beautified UTF-8-SIG CSVs, standalone offline HTML GTD dossiers, CASE/UCO JSON-LD provenance graphs, and tamper-evident ZIP packages containing `manifest.json`, `INTEGRITY_NOTES.txt`, and `SHA256SUMS.txt`.

### 9.1 Exact PUMA Canvas Source Files & Public Symbols

| File | Public Symbols / Key Internals | Responsibility |
|---|---|---|
| `export.py` (6,503 LOC) | `export_journal_bundle(scope, formats, tz_name, ...)` | Unified entrypoint supporting 7 formats (`csv`, `xlsx`, `jsonl`, `manifest`, `html_dossier`, `jsonld`, `package`) across 8 scopes (`filtered`, `phone`, `run`, `selected`, `page`, `date_range`, `session`, `all_phones`). |
| `export.py` (9-sheet streaming XLSX) | `_journal_xlsx_bytes_from_ctx(ctx)`, `_XLSX_MAX_CELL_CHARS = 32767`, `_XLSX_TRUNC_SUFFIX` | Uses `xlsxwriter.Workbook(..., {"constant_memory": True, "strings_to_formulas": False, "strings_to_urls": False, "strings_to_numbers": False})` to stream 9 sheets: `Overview`, `Journal Activities`, `Phones & Directions`, `Amendments`, `Phone Profiles`, `Installed Apps`, `Accounts`, `State Records`, `Phone Audit Logs`; pre-scans & discloses truncated cells on `Overview`. |
| `export.py` (other workbooks & CSV) | `make_workbook(...)` (5-sheet), `make_device_workbook(...)` (9-sheet Device Passport), `make_scenario_run_workbook(...)` (3-sheet), `_journal_csv_bytes_from_ctx(ctx)`, `_sanitize_formula_text(value)`, `_clean_csv_text(value)`, `_scrub_text(value)`, `_scrub_json_value(value)` | Neutralizes leading `=`, `+`, `-`, `@` and fullwidth `\uff1d`, `\uff0b`, `\uff0d`, `\uff20` (after optional whitespace/newlines); scrubs bearer tokens, KV secrets, private keys, and host paths; emits UTF-8-SIG CSV (`\r\n`, newlines flattened to ` \| `). |
| `export.py` (Dossier, JSON-LD & ZIP) | `_render_journal_gtd_dossier_html(ctx, evidence_items)`, `_render_journal_open_first_html(...)`, `_journal_case_uco_jsonld_bytes_from_ctx(ctx, evidence_items)`, `_journal_manifest_dict_from_ctx(ctx)`, `_journal_evidence_integrity_notes_bytes(skipped)`, `_integrity_notes_bytes(ctx)`, `make_scenario_run_evidence_package(...)` | Offline printable HTML dossier (zero external links, timezone & synthetic notices); informative CASE/UCO 1.4.0 + PROV + DCAT JSON-LD; streaming temp-file ZIP writer rejecting `..` and `:` paths, emitting `INTEGRITY_NOTES.txt` and sorted `SHA256SUMS.txt`. |
| `ui/journal/batch-bar.js` | `neutralizeFormulaCell(value)` | Client-side mirror of Excel/CSV formula-injection guard for TSV clipboard copies. |
| `puma_canvas/timezones.py` | `normalize_timezone`, `convert_utc_datetime`, `excel_date_number_format` | Deterministic IANA wall-time conversion using bundled `puma_canvas/iana_tz_data.json` (offline-safe). |

### 9.2 Host-Agnostic Interface Contract

```python
class ExportContext(TypedDict):
    scope: str                       # "filtered" | "phone" | "run" | "selected" | "page" | "date_range" | "session" | "all_phones"
    scope_label: str
    scope_detail: str
    export_version: str
    tz_name: str                     # canonical IANA timezone
    generated_at: str                # ISO-8601 UTC
    stem: str                        # sanitized filename stem
    entries: list[dict[str, Any]]
    amendment_rows: list[dict[str, Any]]
    summary: dict[str, int]
    phones: list[dict[str, Any]]
    directions: list[dict[str, Any]]
    phone_profiles: list[dict[str, Any]]
    environment_lifecycle_events: NotRequired[list[dict[str, Any]]]
    expected_outcomes_summary: NotRequired[dict[str, Any]]

class ExportEngine(Protocol):
    def render_xlsx(self, ctx: ExportContext) -> bytes: ...
    def render_csv(self, ctx: ExportContext) -> bytes: ...
    def render_jsonl(self, ctx: ExportContext) -> bytes: ...
    def render_html_dossier(self, ctx: ExportContext, evidence_items: list[dict[str, Any]]) -> bytes: ...
    def render_case_uco_jsonld(self, ctx: ExportContext, evidence_items: list[dict[str, Any]]) -> bytes: ...
    def render_verified_zip(
        self,
        ctx: ExportContext,
        formats: Sequence[str],
        evidence_files: Iterable[tuple[str, bytes]],
        skipped_evidence: Sequence[dict[str, Any]] = (),
    ) -> tuple[str, str, bytes]: ...  # (filename, mime_type, zip_bytes)
```

**Integrity & Safety Invariants (mandatory in extracted package):**
1. **Atomic Temp-File Materialization:** Both `xlsxwriter` and `zipfile` write to `tempfile.mkstemp(...)` and unlink in `finally`; errors never emit partial/corrupt bytes.
2. **Formula Neutralization:** Every string cell in XLSX and CSV passes `_sanitize_formula_text` AND `xlsxwriter` runs with `strings_to_formulas=False`.
3. **Transparent 32,767-Char Truncation:** Any XLSX cell exceeding 32,767 chars is sliced with `… [truncated in XLSX; full value preserved in CSV/JSONL/HTML/package]` and counted on the `Overview` sheet.
4. **Archive Integrity Trio:** Every ZIP package emits (a) `manifest.json` (with `included_count`, `excluded_count`, `provenance_summary`, `compliance_note`), (b) `INTEGRITY_NOTES.txt` whenever any evidence file is missing/unreadable/tampered, and (c) sorted POSIX-path `SHA256SUMS.txt` computed on the exact streamed bytes.

### 9.3 Current Coupling Points to Decouple

1. **Monolithic File Mixing Collectors and Renderers:** `export.py` (6,503 LOC) mixes database query collectors (`_collect_journal_export_context`, `_collect_scenario_run_export_context`, `device_workbook_sheets`) with pure format renderers (`_journal_xlsx_bytes_from_ctx`, `_journal_csv_bytes_from_ctx`, `_render_journal_gtd_dossier_html`).
2. **Direct Imports of PUMA Singletons:** Imports `workbench as wb` (`wb.CANVAS_BUILD`, `wb.CANVAS_SOURCE_COMMIT`, `wb.get_run`, `wb.CASES`), `journal_store`, `farm_domain`, `action_catalog`, `evidence`, and `run_review`.
3. **Dual Excel Libraries:** Legacy run/device workbooks use `openpyxl` (`_render_sheets_to_xlsx`), while Journal exports use streaming `xlsxwriter` (`_journal_xlsx_bytes_from_ctx`). Consolidate OpenVAL on streaming `xlsxwriter` (`constant_memory=True`) to eliminate one wheel dependency and guarantee bounded RAM.
4. **Hardcoded Branding Strings:** Titles (`PUMA Canvas · Run Journal Overview`, `puma-canvas-journal-manifest-v1`, `https://puma.local/ontology/gtd#`) should be parameterized via an `ExportBranding` config object.

### 9.4 Packaging Strategy & Phased OpenVAL Migration

- **Package:** `openval-export-engine` (Python wheel; dependencies: `xlsxwriter` + bundled `iana_tz_data.json` from `puma_canvas/timezones.py`):
  - `openval_export.sanitize` (formula guard, secret/path scrubber, archive path guard)
  - `openval_export.xlsx_stream` (9-sheet streaming workbook + 32k truncation discloser)
  - `openval_export.csv_jsonl` (beautified UTF-8-SIG CSV & NDJSON)
  - `openval_export.dossier_html` (zero-CDN printable GTD HTML dossier + `OPEN-FIRST.html`)
  - `openval_export.case_uco` (informative CASE/UCO 1.4.0 + PROV + DCAT JSON-LD)
  - `openval_export.package_zip` (streaming ZIP + `manifest.json` + `INTEGRITY_NOTES.txt` + `SHA256SUMS.txt`)
- **Phased Migration:**
  - *Phase A:* Extract `sanitize.py`, `timezones.py`, and `package_zip.py` first (zero PUMA domain coupling).
  - *Phase B:* Split `export.py` collectors from pure `ExportContext` renderers so OpenVAL feeds its own case/tool-validation records directly into the 9-sheet XLSX, HTML dossier, and CASE/UCO JSON-LD writers.
- **Lean Alignment:**
  - **Jidoka:** `SHA256SUMS.txt`, `INTEGRITY_NOTES.txt`, and explicit 32k truncation notices immediately flag any missing evidence or spreadsheet loss.
  - **Poka-yoke:** Formula neutralization, secret/host-path scrubbing, offline timezone data, and atomic temp-file writes prevent spreadsheet injection, accidental PII leakage, and half-written exports.
  - **5S:** Print-ready landscape A4 layouts, frozen headers at row 4, auto-fit date widths (preventing `######`), and `OPEN-FIRST.html` make every forensic deliverable court- and peer-review ready out of the box.

---

## 10. Installation Architecture

Air-gapped, hash-verified Windows installation pipeline: deterministic source archive builder + paired source manifest, offline/online installer with strict git commit/tree + wheelhouse `--require-hashes` lockfile pinning, atomic `install-evidence.json` receipt emission, and zero-mutation tamper verification (`Review-PUMA-Canvas-Install.ps1`).

### 10.1 Exact PUMA Canvas Source Files & Public Symbols

| File | Parameters / Artifacts | Responsibility |
|---|---|---|
| `New-PUMA-Canvas-NativeArchive.ps1` | `-SourceDir`, `-OutputDir`, `-ArchiveName`, `-Stage`, `-ReviewOnly` → emits `<Archive>.zip` + `<Archive>.zip.manifest.json` (`canvas-native-source-manifest-v1`) | Builds deterministic ZIP (`2026-01-01T00:00:00Z` fixed mtime, ordinal-sorted POSIX paths), rejects reparse points (`Test-NoReparseChain`), excludes dev/data dirs (`.git`, `tests`, `local-data`, `.venv`, etc.), computes per-file SHA-256 for `ui_files` and `canvas_non_ui_files` (each bounded `1..2000`), atomically renames `.pending.<nonce>`. |
| `Install-PUMA-Canvas-Native.ps1` | `-CanvasArchive`, `-CanvasDir`, `-PumaBundle`, `-Wheelhouse`, `-PythonExe`, `-Online`, `-Destination`, `-CanvasArchiveSha256`, `-SourceManifest`, `-SourceManifestSha256`, `-ReviewOnly` → emits `install-evidence.json` + `canvas-source-manifest.json` | Scrubs `GIT_*`/`PIP_*`/`PYTHON*`/`PUMA_*` env vars (`GIT_ALLOW_PROTOCOL=file\|https`, `PYTHONNOUSERSITE=1`); verifies Windows AMD64 CPython 3.12 (`-I`); checks archive & manifest SHA-256 + every extracted file SHA-256; verifies pinned git commit (`$ExpectedRevision`) & tree (`$ExpectedTree`), rejects `.git/objects/info/alternates`; installs wheels via `pip --isolated --no-index --find-links --only-binary :all: --require-hashes -r requirements-canvas-native-win-amd64-py312.lock`; runs `pip check` & post-install verifier; atomically renames `install-evidence.json.pending`. |
| `Review-PUMA-Canvas-Install.ps1` | `-Installation`, `-ExpectedReceiptSha256`, `-Mode Demo\|Normal` | Zero-mutation tamper audit (`data_changed: false`, `started: false`, `qualification: "not_performed"`); rejects reparse points on root, every file, and data dirs; re-hashes `install-evidence.json`, lockfile, every `runtime_files` entry, `VERSION` vs `release_stage`, and every file in `canvas-source-manifest.json` (`coverage: "selected_runtime_and_all_manifest_canvas_bytes"`). |
| `requirements-canvas-native.in` & `requirements-canvas-native-win-amd64-py312.lock` | Hash-pinned Python 3.12 Windows AMD64 lockfile | Offline wheelhouse contract (`--only-binary :all: --require-hashes`). |

### 10.2 Host-Agnostic Interface Contract

**Source Manifest Schema (`openval-native-source-manifest-v1` — compatible with `canvas-native-source-manifest-v1`):**

```json
{
  "format": "canvas-native-source-manifest-v1",
  "stage": "public_beta | preliminary_v1_candidate | offline_v1",
  "version": "1.0.0",
  "source_git_commit": "<40-hex-sha1>",
  "archive_sha256": "<64-hex-sha256>",
  "archive_bytes": 1234567,
  "ui_files": [{ "file": "ui/...", "sha256": "<64-hex>" }],
  "canvas_non_ui_files": [{ "file": "server.py", "sha256": "<64-hex>" }]
}
```

**Product Descriptor Contract (`installer-product.json` — decouples scripts from PUMA):**

```json
{
  "schema_version": "openval-installer-product-v1",
  "product_name": "OpenVAL",
  "manifest_format": "openval-native-source-manifest-v1",
  "python_target": { "os": "Windows", "arch": "AMD64", "major": 3, "minor": 12 },
  "lockfile_relpath": "requirements-openval-win-amd64-py312.lock",
  "required_ui_files": ["ui/index.html", "ui/design-tokens.css"],
  "required_app_files": ["VERSION", "server.py", "requirements-openval-win-amd64-py312.lock"],
  "pinned_git_dependencies": [
    {
      "name": "puma",
      "repo_url": "https://github.com/NetherlandsForensicInstitute/puma.git",
      "tag": "7.1.0",
      "expected_commit": "2692ddc896c624d12ea8f8c877948992375cb877",
      "expected_tree": "8336f526e5e216a666745e0f697bad457e2009ef"
    }
  ],
  "post_install_checks": [["native_catalogue.py", "{Destination}"]],
  "modes": {
    "Demo": { "launcher": "Start-OpenVAL-Demo.ps1", "data_dir": "demo-data" },
    "Normal": { "launcher": "Start-OpenVAL.ps1", "data_dir": "native-data" }
  }
}
```

**Install Receipt Contract (`install-evidence.json`):**

```json
{
  "canvas_version": "1.0.0",
  "release_stage": "offline_v1",
  "source_git_commit": "<40-hex>",
  "source_manifest_sha256": "<64-hex>",
  "ui_receipt_scope": "source_manifest_ui_all",
  "ui_receipt_file_count": 64,
  "canvas_source_receipt_scope": "source_manifest_all_canvas_files",
  "canvas_source_receipt_file_count": 195,
  "install_mode": "offline",
  "python": "Python 3.12.x",
  "installed_distributions": [{ "name": "xlsxwriter", "version": "..." }],
  "inputs": [{ "file": "requirements-....lock", "sha256": "<64-hex>" }],
  "runtime_files": [{ "file": "canvas/server.py", "sha256": "<64-hex>" }]
}
```

### 10.3 Current Coupling Points to Decouple

1. **Duplicated 120-File Runtime Inventory List:** Both `Install-PUMA-Canvas-Native.ps1` (lines 257–367) and `Review-PUMA-Canvas-Install.ps1` (lines 51–160) duplicate an identical hardcoded array of ~120 `canvas/...` paths. Derive `runtime_files` from the paired `canvas-source-manifest.json` + product descriptor so adding a module never breaks tamper review.
2. **Hardcoded NFI PUMA 7.1.0 Pins:** `$ExpectedRevision`, `$ExpectedTree`, `$OfficialPumaRepo`, and `$puma/.venv` layout are hardcoded in both installer and reviewer. Move into `pinned_git_dependencies[]` inside `installer-product.json` (allowing 0..N pinned repos for OpenVAL).
3. **Hardcoded Stage Rules:** `offline_v1` enforces Demo-only mode (`if ($verifiedStage -eq 'offline_v1' -and $Mode -ne 'Demo')`). Express mode eligibility declaratively in `installer-product.json`.
4. **Windows-Only PowerShell:** Currently Windows x64 CPython 3.12 PS1 scripts; OpenVAL labs using Linux/macOS forensic workstations will benefit from a companion Python/POSIX verifier implementing the identical `install-evidence.json` + `canvas-native-source-manifest-v1` schema.

### 10.4 Packaging Strategy & Phased OpenVAL Migration

- **Package:** `OpenVAL.OfflineInstaller` (PowerShell module `OpenVAL.OfflineInstaller.psm1` exporting `New-VerifiedSourceArchive`, `Install-VerifiedOfflineApp`, `Test-VerifiedInstallation`) + cross-platform Python verifier `openval_verify_install.py` reading the identical JSON receipt schemas.
- **Phased Migration:**
  - *Phase A:* Extract `New-VerifiedSourceArchive`, `Install-VerifiedOfflineApp`, and `Test-VerifiedInstallation` parameterized by `installer-product.json`.
  - *Phase B:* Generate OpenVAL's Windows offline wheelhouse lockfile (`--generate-hashes`) and adopt `-ReviewOnly` + `ExpectedReceiptSha256` verification as OpenVAL's standard forensic lab deployment SOP.
- **Lean Alignment:**
  - **Jidoka:** Any single-byte tampering, symlink/junction redirection, unexpected git tree SHA, or unhashed wheel aborts installation or launch review immediately before touching user data.
  - **Poka-yoke:** `-ReviewOnly` mode guarantees zero side effects; atomic `.pending` rename ensures an interrupted install never leaves a valid `install-evidence.json`; scrubbing `GIT_*`/`PIP_*`/`PYTHON*` prevents ambient host configuration leakage.
  - **5S:** Deterministic archives (fixed UTC mtime, sorted entries, excluded caches/temp files) and reproducible receipts make lab audits repeatable down to the byte.

---

## Phased OpenVAL Adoption Roadmap

| Wave | Capabilities Extracted | Decoupling Deliverables | Verification Gate |
|---|---|---|---|
| **Wave 1 (Immediate — Tier 1)** | **6.** Design Tokens, **4.** Journal Timeline, **5.** GTL Inspection & Lightbox, **2.** Step Stack (`plan-sequence`) | Publish `@openval/design-tokens`, `@openval/plan-sequence`, `@openval/journal-timeline`, `@openval/gtl-inspector` with injected `InspectorDataProvider` & `urlPolicy`. | WCAG 2.2 AA/AAA contrast suite; zero external network requests; Playwright snapshot + keyboard-shortcut parity (`journal-ui-contract.json`). |
| **Wave 2 (Core Platform — Tier 2)** | **7.** Scenario & `PUMABP1` Portability, **8.** Device Management (`avd_manager` → `DeviceProvider` → `FarmService`), **1.** Phone Lanes, **9.** Export Engine | Publish `openval-scenario-portable`, `openval-device-farm`, `@openval/phone-lanes`, `openval-export-engine` with `ActionCatalogProvider`, injected SQLite paths, and `ExportBranding`. | Cross-tool `.portable.json` & `PUMABP1:` round-trip tests; AVD host-protection tests (`AvdSafetyError`); 9-sheet XLSX formula-injection + 32k-truncation + `SHA256SUMS.txt` verification tests. |
| **Wave 3 (Workbench & Ops — Tier 2/3)** | **10.** Offline Installer & Receipt Review, **3.** Canvas Rendering (`geometry.js` → `graph-canvas`) | Publish `OpenVAL.OfflineInstaller` driven by `installer-product.json`; split `graph-renderer.js` into headless `geometry.js` + slot-based `@openval/graph-canvas`. | Deterministic archive hash reproducibility; tamper-injection rejection in `Test-VerifiedInstallation`; 60fps drag/zoom memoization benchmark. |
