import { createManualActivity } from "/modules/manual-activity.js";
import { bindPreparedFileChain } from "/modules/prepared-file-chain.js";
import { createPlanAuthoring } from "/modules/plan-authoring.js";
import { captureRunStatusScope, createRunStatus, rememberRunStatusCheck } from "/modules/run-status.js";
import { createRunOverlay } from "/modules/run-overlay.js";
import { createWorkbenchSettings, setWorkbenchReady, STACK_LINKS_KEY } from "/modules/workbench-settings.js";
import { createHomeLaunchpad, readShowHomePreference } from "/modules/home-launchpad.js";
import { createSyntheticDrawer } from "/modules/synthetic-drawer.js";
import { createNodeDraftControls } from "/modules/node-draft-and-variables.js";
import { createRecorderControls } from "/modules/recorder-controls.js";
import { createRunControls } from "/modules/run-controls.js";
import { bindDialogInteractions } from "/modules/dialog-interactions.js";
import { bindToolbarInteractions, bindToolbarPopup, toolbarPopupSelector } from "/modules/toolbar-interactions.js";
import { bindNodeEditorInteractions } from "/modules/node-editor-interactions.js";
import { bindInventoryInteractions } from "/modules/inventory-interactions.js";
import { createDeviceWorkspaceActions, createPhoneProfileLoader } from "/modules/device-workspace-actions.js";
import { createDeviceWorkspace } from "/modules/device-workspace.js";
import { actionOrigin, appPlatformOf, connectedDevicePlatform, createActionCatalogue, inventoryAppName, originBadge } from "/modules/action-catalogue.js";
import { createRunHistory } from "/modules/run-history.js";
import { createRunInspector } from "/modules/run-inspector.js";
import { createExecutionDiagnostics } from "/modules/execution-diagnostics.js";
import { bindBoardInteractions } from "/modules/board-interactions.js";
import { createNodeEditor } from "/modules/node-editor.js";
import { createBlueprintLibrary } from "/modules/blueprint-library.js";
import { createGraphRenderer } from "/modules/graph-renderer.js";
import { computePlanSequence } from "/modules/plan-sequence.js";
"use strict";

import { appLogo, inferUniqueAppIcons, libraryIconOptions, loadAppIconRegistry, platformLogo, renderIconSlotGrid, setAppPackages } from "/icons.js";
import { phoneSpectrumColor } from "/modules/app-colors.js";


import { openPlanRoles } from "/modules/phone-roles.js";
import { actionSequenceLabel, esc, phoneDisplayName, formatExecDuration, formatShortTimestamp, formatTimingOrNotRecorded, safeArtifactDownloadUrl, safeCaptureUrl, captureDownloadUrl } from "/modules/text.js";
import { renderIntendedActivityCard } from "/modules/trace-inspector.js";


import { formatTimestampSource, formatPractitionerTimestamp, formatIsoUtcTimestamp,
  parseRecordedTimestamp, recordedTimestampNow, recordedTimestampPrefill } from "/modules/recording-clock.js";
export { parseRecordedTimestamp, recordedTimestampNow, recordedTimestampPrefill };

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

// Mirrors action_catalog.RECIPIENT_INPUTS / ACCOUNT_INPUTS. Suggestions only; manual text stays valid.
const RECIPIENT_FIELDS = new Set([
  "conversation", "recipient", "recipients", "receiver", "to", "to_chat",
  "chat_name", "chat", "contact", "peer_display", "peer_username",
  "approved_username", "username", "user", "email", "phone", "telephone",
  "phone_number", "mobile", "msisdn", "person",
]);
const ACCOUNT_FIELDS = new Set(["own_username", "own_display"]);
const IDENTITY_SESSION_FIELDS = ["own_username", "own_display", "peer_username", "peer_display", "approved_username"];

const APPEARANCE_KEY = "puma.appearance.v1";
const JOURNAL_PREFS_KEY = "puma.journal.workspace.prefs.v1";
const JOURNAL_THEME_SELECTOR = [
  "#journal-workspace",
  ".ov-journal-root",
  ".ov-settings-popover",
  ".ov-hover-peek",
  ".ov-peek-popover",
  ".ov-lightbox-backdrop",
  ".ov-palette-backdrop",
  ".ov-cmd-backdrop",
  ".ov-multi-pop",
  ".ov-col-filter-pop",
  ".ov-filters-pop",
  "#ov-modal-root",
  ".ov-modal-backdrop",
  ".ov-dialog-backdrop",
  ".ov-modal-scrim",
  "dialog.ov-modal",
].join(", ");

let currentAppearancePref = "auto";
let lastSeenJournalLocalTheme = "";
let libraryWorkspace = null;
let journalWorkspace = null;
let farmWorkspace = null;
let libraryWorkspacePromise = null;
let journalWorkspacePromise = null;
let farmWorkspacePromise = null;
let workspaceSwitchSeq = 0;
const stylesheetPromises = new Map();
const WORKSPACE_CSS = {
  home: ["/home/home.css"],
  library: ["/library/library.css"],
  journal: ["/journal/tokens.css"],
  farm: ["/farm/farm.css"],
};

function versionedLazyAsset(route) {
  try {
    const raw = document.querySelector('meta[name="puma-asset-versions"]')?.getAttribute("content") || "{}";
    const map = JSON.parse(raw);
    return map[route] || route;
  } catch {
    return route;
  }
}

function ensureStylesheet(route) {
  if (stylesheetPromises.has(route)) return stylesheetPromises.get(route);
  const existing = document.querySelector(`link[data-puma-route="${route}"], link[href="${route}"], link[href^="${route}?"]`);
  if (existing) {
    const resolved = Promise.resolve(true);
    stylesheetPromises.set(route, resolved);
    return resolved;
  }
  const p = new Promise((resolve) => {
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.dataset.pumaRoute = route;
    link.href = versionedLazyAsset(route);
    let settled = false;
    const done = (ok) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(ok);
    };
    const timer = setTimeout(() => done(false), 3000);
    link.onload = () => done(true);
    link.onerror = () => done(false);
    document.head.appendChild(link);
  });
  stylesheetPromises.set(route, p);
  return p;
}

async function ensureWorkspaceCss(mode) {
  const routes = WORKSPACE_CSS[mode] || [];
  if (!routes.length) return;
  await Promise.all(routes.map((route) => ensureStylesheet(route)));
}

function normalizeAppearance(value) {
  const s = String(value || "auto").trim().toLowerCase();
  return s === "light" || s === "dark" || s === "auto" ? s : "auto";
}

function readJournalLocalTheme() {
  try {
    const raw = localStorage.getItem(JOURNAL_PREFS_KEY);
    if (!raw) return "";
    const parsed = JSON.parse(raw);
    const t = String(parsed?.theme || "").trim().toLowerCase();
    return t === "light" || t === "dark" || t === "auto" ? t : "";
  } catch {
    return "";
  }
}

function writeJournalLocalTheme(pref) {
  try {
    const raw = localStorage.getItem(JOURNAL_PREFS_KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    const next = parsed && typeof parsed === "object" ? { ...parsed, theme: pref } : { theme: pref };
    localStorage.setItem(JOURNAL_PREFS_KEY, JSON.stringify(next));
    lastSeenJournalLocalTheme = pref;
  } catch { /* ignore storage restrictions */ }
}

function resolveEffectiveTheme(pref = currentAppearancePref) {
  if (pref === "dark") return "dark";
  if (pref === "light") return "light";
  try {
    return window.matchMedia?.("(prefers-color-scheme: dark)")?.matches ? "dark" : "light";
  } catch {
    return "light";
  }
}

function syncJournalThemeAttributes(effective) {
  if (typeof document === "undefined") return;
  for (const el of document.querySelectorAll(JOURNAL_THEME_SELECTOR)) {
    el.dataset.journalTheme = effective;
  }
}

function getAppearancePreference() {
  return currentAppearancePref;
}

function applyAppearancePreference(value, { persist = true, syncJournal = true } = {}) {
  const pref = normalizeAppearance(value);
  const effective = resolveEffectiveTheme(pref);
  currentAppearancePref = pref;
  state.appearance = pref;
  state.effectiveTheme = effective;
  if (typeof document !== "undefined") {
    const root = document.documentElement;
    if (root) {
      root.dataset.theme = effective;
      root.dataset.appearance = pref;
    }
    const appEl = document.getElementById("app");
    if (appEl) {
      appEl.dataset.theme = effective;
      appEl.dataset.appearance = pref;
    }
    syncJournalThemeAttributes(effective);
  }
  if (persist) {
    try { localStorage.setItem(APPEARANCE_KEY, pref); } catch { /* ignore */ }
    writeJournalLocalTheme(pref);
  }
  if (persist && syncJournal && typeof api === "function") {
    void api("journal/workspace", { theme: pref }).catch(() => {});
  }
  try {
    const homeMount = typeof document !== "undefined" ? document.getElementById("home-workspace") : null;
    if (homeMount) homeMount.dataset.homeTheme = effective;
    const farmMount = typeof document !== "undefined" ? document.getElementById("farm-workspace") : null;
    if (farmMount) farmMount.dataset.farmTheme = effective;
    const libMount = typeof document !== "undefined" ? document.getElementById("library-workspace") : null;
    if (libMount) libMount.dataset.libraryTheme = effective;
    libraryWorkspace?.syncTheme?.();
    farmWorkspace?.syncTheme?.();
  } catch { /* ignore */ }
  if (typeof window !== "undefined" && typeof CustomEvent === "function") {
    window.dispatchEvent(new CustomEvent("puma:appearance-changed", { detail: { appearance: pref, effective } }));
  }
  return pref;
}

function restoreAppearance() {
  let saved = "";
  try { saved = localStorage.getItem(APPEARANCE_KEY) || ""; } catch { saved = ""; }
  const journalTheme = readJournalLocalTheme();
  lastSeenJournalLocalTheme = journalTheme;
  const pref = saved ? normalizeAppearance(saved) : (journalTheme || "auto");
  applyAppearancePreference(pref, { persist: false, syncJournal: false });
}

const state = {
  config: null,
  apps: {},
  stateModels: {},
  appIds: [],
  selectedAppId: "",
  platformFilter: "all",
  originFilter: "all",
  platformChosen: false,
  inventoryApplied: false,
  search: "",
  actSearch: "",
  bpSearch: "",
  devices: [],
  personas: [],
  pendingReconciliations: [],
  defaultDeviceId: "",
  workspaceMode: "build",
  nodeDensity: "detailed",
  smartSnapEnabled: true,
  appearance: currentAppearancePref,
  effectiveTheme: resolveEffectiveTheme(currentAppearancePref),
  savedScenarios: [],
  nodeConfigRequest: 0,
  savedTemplates: [],
  inventoryTab: "actions",
  blueprintBooks: [],
  blueprints: [],
  recording: null,
  recActiveId: "",
  recPanelOpen: false,
  recFormOpen: false,
  recCorrectOf: "",
  currentBookId: "",
  bpViewMode: "grid",
  bpNextCompat: null,
  bpCompatOnly: false,
  scenario: {
    id: "",
    name: "Untitled scenario",
    seed: 42,
    revision: 0,
    defaults: {
      timeout_s: 120, delay_before_ms: 0, max_attempts: 1, backoff_ms: 500,
      on_failure: "stop", capture_screenshot: true, record_gtl: true,
      require_app_version: true, writes_authorized: false,
    },
    nodes: [],
    edges: [],
    groups: [],
    metadata: { generation: 0, parent_ids: [] },
  },
  panX: 0,
  panY: 0,
  zoom: 1,
  selectedNodes: new Set(),
  selectedEdgeId: "",
  editingGroupId: "",
  selectGroupMode: false,
  phoneLaneChainFrom: "",
  timelineRippleMode: false,
  activeRunId: "",
  lastRunId: "",
  activeRun: null,
  activeTest: null,
  execPopoverNodeId: "",
  inspSelectedNodeId: "",
  inspViewLogs: false,
  inspBatchChecked: new Set(),
  bpActiveRep: {},
  cleanScenarioSnapshot: "",
  lastValidation: null,
  nextCompat: null,
  compatibleOnly: false,
  nodeIssues: {},
  nodeFixes: {},
  activeFixList: [],
  runMode: "complete",
  repeatIterations: 3,
  undoStack: [],
  redoStack: [],
  nodeClipboard: null,
};

restoreAppearance();


const pointerState = {
  dragMode: null, wireTemp: null, draggingInventory: null, snapTarget: null, inventoryGestureActive: false,
  inventoryPressId: null, inventoryRenderDeferred: false,
  quickSearchAnchor: null, quickDeviceNodeId: "", quickDeviceBpRoleId: "",
};
let toastTimer = null;
let pollTimer = null;
let runPollGen = 0;
let canvasDirty = false;
let validationTimer = null;
let validationRequest = 0;
let prevOnlinePhysicalCount = null;
const stoppedRunIds = new Set();
const announcedBlueprintComplete = new Set();
let enterSelectGroupMode = () => {};
let exitSelectGroupMode = () => {};
let homeLaunchpad = null;
const reviewValidationSnapshots = new WeakMap();
let latestAuthoringCheck = null;

const REVIEWER_PREF_KEY = "puma.canvas.reviewer.v2";
const DRAFT_AUTOSAVE_KEY = "puma_canvas_unsaved_draft_v1";
const DRAFT_AUTOSAVE_DELAY_MS = 1200;
const DRAFT_AUTOSAVE_MAX_CHARS = 1500000;
let draftAutosaveTimer = null;
let draftBootComplete = false;

function clearSavedDraft() {
  clearTimeout(draftAutosaveTimer);
  draftAutosaveTimer = null;
  try {
    localStorage.removeItem(DRAFT_AUTOSAVE_KEY);
  } catch { /* ignore storage errors */ }
}

function saveUnsavedDraftNow() {
  clearTimeout(draftAutosaveTimer);
  draftAutosaveTimer = null;
  if (!draftBootComplete || !isScenarioDirty()) return false;
  try {
    const payload = {
      schema: DRAFT_AUTOSAVE_KEY,
      saved_at: new Date().toISOString(),
      clean_snapshot: state.cleanScenarioSnapshot || "recovered-draft",
      scenario: state.scenario,
    };
    const serialized = JSON.stringify(payload);
    if (serialized.length > DRAFT_AUTOSAVE_MAX_CHARS) return false;
    localStorage.setItem(DRAFT_AUTOSAVE_KEY, serialized);
    return true;
  } catch {
    return false;
  }
}

function scheduleDraftAutosave() {
  clearTimeout(draftAutosaveTimer);
  if (!draftBootComplete || !isScenarioDirty()) return;
  draftAutosaveTimer = setTimeout(() => {
    saveUnsavedDraftNow();
  }, DRAFT_AUTOSAVE_DELAY_MS);
}

function loadRecoverableDraft() {
  try {
    const raw = localStorage.getItem(DRAFT_AUTOSAVE_KEY);
    if (!raw || raw.length > DRAFT_AUTOSAVE_MAX_CHARS) return null;
    const parsed = JSON.parse(raw);
    if (
      !parsed ||
      parsed.schema !== DRAFT_AUTOSAVE_KEY ||
      !parsed.scenario ||
      typeof parsed.scenario !== "object" ||
      !Array.isArray(parsed.scenario.nodes) ||
      !Array.isArray(parsed.scenario.edges)
    ) {
      return null;
    }
    if (parsed.clean_snapshot && parsed.clean_snapshot === scenarioDirtyFingerprint(parsed.scenario)) {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

function injectTransientUiStyles() {
  if (typeof document === "undefined" || document.getElementById("puma-transient-ui-styles")) return;
  const style = document.createElement("style");
  style.id = "puma-transient-ui-styles";
  style.textContent = `
/* ==========================================================================
   PUMA Canvas — Stream 7 Wada 179 Transient UI, Palette, Confirm & Settings
   Tokens strictly reference --puma-* from design-tokens.css (Light + Dark Lab)
   ========================================================================== */

/* P0: Centered Top-Layer Command Palette & Keyboard Shortcuts Dialog */
dialog.puma-cmd-palette {
  box-sizing: border-box;
  margin: auto;
  width: min(760px, calc(100vw - 32px));
  max-height: min(680px, calc(100dvh - 48px));
  padding: 0;
  border: 1px solid var(--puma-border-strong);
  border-radius: var(--puma-radius-lg);
  background: var(--puma-bg-surface);
  color: var(--puma-text-primary);
  box-shadow: var(--puma-shadow-lg);
  overflow: hidden;
}
dialog.puma-cmd-palette[open] {
  display: flex;
  flex-direction: column;
}
dialog.puma-cmd-palette::backdrop {
  background: var(--puma-bg-scrim);
}
.puma-cmd-palette .puma-cmd-dialog {
  display: flex;
  flex-direction: column;
  width: 100%;
  max-width: 100%;
  margin: 0;
  border: 0;
  border-radius: 0;
  box-shadow: none;
  background: transparent;
  min-height: 0;
  max-height: inherit;
  color: var(--puma-text-primary);
}
.puma-cmd-input-row {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 16px;
  background: var(--puma-bg-subtle);
  border-bottom: 1px solid var(--puma-border);
}
.puma-cmd-search-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  color: var(--puma-text-muted);
  flex-shrink: 0;
}
.puma-cmd-input {
  flex: 1 1 auto;
  min-width: 0;
  min-height: 34px;
  padding: 6px 10px;
  border: 1px solid var(--puma-border-control);
  border-radius: var(--puma-radius-sm);
  background: var(--puma-bg-input);
  color: var(--puma-text-primary);
  font: 500 13.5px/1.35 var(--puma-font-sans);
}
.puma-cmd-input::placeholder {
  color: var(--puma-text-muted);
}
input.puma-cmd-input::-webkit-search-cancel-button,
input.puma-cmd-input::-webkit-search-decoration,
input.puma-cmd-input::-webkit-search-results-button,
input.puma-cmd-input::-webkit-search-results-decoration {
  -webkit-appearance: none;
  appearance: none;
  display: none;
}
.puma-cmd-input:focus-visible {
  outline: 2px solid var(--puma-focus-ring);
  outline-offset: 1px;
  border-color: var(--puma-border-active);
}
.puma-cmd-mode-tabs {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 16px;
  background: var(--puma-bg-surface);
  border-bottom: 1px solid var(--puma-border);
}
.puma-cmd-tablist {
  display: inline-flex;
  gap: 4px;
  padding: 3px;
  border-radius: var(--puma-radius-sm);
  background: var(--puma-bg-subtle);
  border: 1px solid var(--puma-border);
}
.puma-cmd-tab {
  appearance: none;
  min-height: 26px;
  padding: 3px 12px;
  border: 1px solid transparent;
  border-radius: var(--puma-radius-xs);
  background: transparent;
  color: var(--puma-text-secondary);
  font: 600 12px/1.2 var(--puma-font-sans);
  cursor: pointer;
  white-space: nowrap;
}
.puma-cmd-tab:hover:not([aria-selected="true"]) {
  background: var(--puma-bg-hover);
  color: var(--puma-text-primary);
}
.puma-cmd-tab[aria-selected="true"] {
  background: var(--puma-accent-btn-bg);
  border-color: var(--puma-accent-btn-bg);
  color: var(--puma-accent-ink);
}
.puma-cmd-tab:focus-visible {
  outline: 2px solid var(--puma-focus-ring);
  outline-offset: 2px;
}
.puma-cmd-body {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 10px 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.puma-cmd-list {
  flex: 0 0 auto;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.puma-cmd-list[hidden],
#puma-cmd-shortcuts-host[hidden] {
  display: none !important;
}
#puma-cmd-shortcuts-host {
  flex: 0 0 auto;
}
.puma-cmd-sec {
  padding: 8px 8px 4px;
  font: 700 11px/1.2 var(--puma-font-sans);
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--puma-text-muted);
}
.puma-cmd-item {
  appearance: none;
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 10px;
  border: 1px solid transparent;
  border-left: 3px solid transparent;
  border-radius: var(--puma-radius-sm);
  background: transparent;
  color: var(--puma-text-primary);
  text-align: left;
  font-family: var(--puma-font-sans);
  cursor: pointer;
}
.puma-cmd-item:hover {
  background: var(--puma-bg-hover);
}
.puma-cmd-item.is-active {
  background: var(--puma-bg-selected);
  border-color: var(--puma-border-active);
  border-left: 3px solid var(--puma-wada-golden-yellow);
  color: var(--puma-text-primary);
}
.puma-cmd-item:focus-visible {
  outline: 2px solid var(--puma-focus-ring);
  outline-offset: -2px;
}
.puma-cmd-item-copy {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  flex: 1 1 auto;
}
.puma-cmd-item-label {
  font-size: 13px;
  font-weight: 600;
  line-height: 1.3;
  color: var(--puma-text-primary);
}
.puma-cmd-item-sub {
  font-size: 11.5px;
  line-height: 1.3;
  color: var(--puma-text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.puma-cmd-item.is-active .puma-cmd-item-sub {
  color: var(--puma-text-muted-selected);
}
.puma-cmd-kbd {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 20px;
  padding: 2px 7px;
  border-radius: var(--puma-radius-xs);
  border: 1px solid var(--puma-border-strong);
  background: var(--puma-bg-elevated);
  color: var(--puma-text-secondary);
  font: 600 11px/1.1 var(--puma-font-mono);
  font-variant-ligatures: none;
  white-space: nowrap;
  flex-shrink: 0;
}
.puma-cmd-empty {
  padding: 18px 12px;
  text-align: center;
  color: var(--puma-text-muted);
  font-size: 13px;
  border: 1px dashed var(--puma-border-strong);
  border-radius: var(--puma-radius-card);
  background: var(--puma-bg-elevated);
}
.puma-cmd-shortcuts {
  border-top: 1px solid var(--puma-border);
  padding: 10px 4px 2px;
}
.puma-cmd-shortcuts.is-solo {
  border-top: 0;
  padding-top: 2px;
}
.puma-cmd-shortcuts-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
@media (max-width: 620px) {
  .puma-cmd-shortcuts-grid {
    grid-template-columns: 1fr;
  }
}
.puma-cmd-sc-group {
  border: 1px solid var(--puma-border);
  border-radius: var(--puma-radius-card);
  background: var(--puma-bg-elevated);
  padding: 10px 12px;
}
.puma-cmd-sc-group h3 {
  margin: 0 0 8px;
  font: 700 11px/1.2 var(--puma-font-sans);
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--puma-text-secondary);
}
.puma-cmd-sc-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.puma-cmd-sc-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  font-size: 12px;
  line-height: 1.3;
  color: var(--puma-text-primary);
}
.puma-cmd-sc-desc {
  color: var(--puma-text-secondary);
  min-width: 0;
}
.puma-cmd-foot {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 16px;
  background: var(--puma-bg-subtle);
  border-top: 1px solid var(--puma-border);
  color: var(--puma-text-muted);
  font-size: 11.5px;
}

/* Reusable Wada 179 Confirmation & Security Review Dialog */
dialog.puma-confirm-dialog {
  margin: auto;
  width: min(500px, calc(100vw - 32px));
}
.puma-confirm-message {
  margin: 0 0 12px;
  color: var(--puma-text-primary);
  font-size: 13px;
  line-height: 1.5;
  white-space: pre-wrap;
}
.puma-confirm-details {
  margin: 0 0 12px;
  padding: 10px 12px;
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 6px 12px;
  border: 1px solid var(--puma-border);
  border-radius: var(--puma-radius-card);
  background: var(--puma-bg-elevated);
  font-size: 12px;
}
.puma-confirm-details dt {
  font-weight: 600;
  color: var(--puma-text-secondary);
}
.puma-confirm-details dd {
  margin: 0;
  color: var(--puma-text-primary);
  overflow-wrap: anywhere;
}
.puma-confirm-files {
  margin: 0 0 12px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.puma-confirm-files-title {
  font: 700 11px/1.2 var(--puma-font-sans);
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--puma-text-muted);
}
.puma-confirm-file-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.puma-confirm-file-chip {
  padding: 2px 8px;
  border-radius: var(--puma-radius-xs);
  border: 1px solid var(--puma-border-strong);
  background: var(--puma-bg-subtle);
  color: var(--puma-text-primary);
  font: 500 11.5px/1.3 var(--puma-font-mono);
  overflow-wrap: anywhere;
}
.puma-confirm-warning {
  margin: 0;
}
.puma-confirm-warning ul {
  margin: 0;
  padding-inline-start: 16px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

/* Draft Recovery Banner (replaces inline style.cssText hardcoded hexes) */
#draft-recovery-banner.puma-draft-banner {
  position: absolute;
  top: 12px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 45;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  max-width: min(680px, calc(100% - 24px));
  box-shadow: var(--puma-shadow-md);
}
#draft-recovery-banner.puma-draft-banner.is-global-fixed {
  position: fixed;
  top: 56px;
}
.puma-draft-banner-actions {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

/* Execution Step Context Menu Positioning (styled via .puma-ctx-menu) */
#exec-step-ctx-menu.puma-ctx-menu {
  position: fixed;
  z-index: 9900;
  min-width: min(220px, calc(100vw - 16px));
  max-width: min(320px, calc(100vw - 16px));
  max-height: calc(100dvh - 56px);
  overflow-y: auto;
}
#exec-step-ctx-menu.puma-ctx-menu[hidden] {
  display: none !important;
}
.puma-ctx-item.is-warn {
  color: var(--puma-warn);
  font-weight: 600;
}
.puma-ctx-item.is-warn:hover:not(:disabled) {
  background: var(--puma-warn-pill-bg);
  border-color: var(--puma-warn-border);
}
.puma-ctx-item.is-danger {
  font-weight: 600;
}

/* DLG-120: Visible Runtime Review Warning Badge on #about-btn */
#about-btn[data-runtime-review="true"] {
  position: relative;
  padding-inline-end: 20px;
  background: var(--puma-warn-pill-bg);
  border-color: var(--puma-warn-border);
  color: var(--puma-warn);
  box-shadow: none;
}
#about-btn[data-runtime-review="true"]::after {
  content: "";
  position: absolute;
  top: 50%;
  right: 7px;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  transform: translateY(-50%);
  background: var(--puma-bad-graphic);
  border: 1px solid var(--puma-bg-surface);
}

/* Settings Modal Wada 179 Uniformity (Fixes black vs blue controls & [Show] clutter) */
#aux-dialog.ic-settings-dock .ic-settings-tabs {
  background: var(--puma-bg-subtle);
  border: 1px solid var(--puma-border);
  border-radius: var(--puma-radius-card);
  padding: 4px;
  gap: 4px;
}
#aux-dialog.ic-settings-dock .ic-settings-tab[aria-selected="true"] {
  background: var(--puma-accent-btn-bg);
  border-color: var(--puma-accent-btn-bg);
  color: var(--puma-accent-ink);
  box-shadow: none;
}
#aux-dialog.ic-settings-dock .ic-settings-tab:focus-visible {
  outline: 2px solid var(--puma-focus-ring);
  outline-offset: 2px;
}
#aux-dialog.ic-settings-dock .ic-switch:has(input:checked) .ic-switch-ui,
.puma-dialog .ic-switch:has(input:checked) .ic-switch-ui {
  background: var(--puma-accent-btn-bg);
  border-color: var(--puma-accent-btn-bg);
}
#aux-dialog.ic-settings-dock .ic-switch:has(input:focus-visible) .ic-switch-ui,
.puma-dialog .ic-switch:has(input:focus-visible) .ic-switch-ui {
  outline: 2px solid var(--puma-focus-ring);
  outline-offset: 2px;
  box-shadow: none;
}
#aux-dialog.ic-settings-dock input[type="range"] {
  accent-color: var(--puma-accent-btn-bg);
}
#aux-dialog.ic-settings-dock .ic-sound-preset-btn[aria-pressed="true"],
#aux-dialog.ic-settings-dock .ic-sound-preset-btn.is-active {
  background: var(--puma-accent-btn-bg);
  border-color: var(--puma-accent-btn-bg);
  color: var(--puma-accent-ink);
}
#aux-dialog.ic-settings-dock .ic-layer-card {
  background: var(--puma-bg-surface);
  border: 1px solid var(--puma-border);
  border-radius: var(--puma-radius-panel);
}
#aux-dialog .ic-tab-btn[aria-pressed="true"] {
  background: var(--puma-accent-btn-bg);
  border-color: var(--puma-accent-btn-bg);
  color: var(--puma-accent-ink);
}
.puma-settings-direct-hold {
  margin-bottom: 10px;
  padding: 10px 12px;
  border: 1px solid var(--puma-border);
  border-radius: var(--puma-radius-card);
  background: var(--puma-bg-elevated);
}
.puma-settings-inline-row {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
}
.puma-settings-note {
  margin: 6px 0 0;
}
.puma-settings-runtime-alert {
  margin-bottom: 10px;
}

/* Clean Swiss Disclosures inside dialogs (replaces underlined label + [Show] pill) */
:is(#aux-dialog, #export-run-dialog, #picker-dialog, .puma-dialog) details {
  border: 1px solid var(--puma-border);
  border-radius: var(--puma-radius-card);
  background: var(--puma-bg-elevated);
  padding: 6px 10px;
  margin: 8px 0;
}
:is(#aux-dialog, #export-run-dialog, #picker-dialog, .puma-dialog) details > summary {
  display: flex;
  align-items: center;
  gap: 6px;
  list-style: none;
  text-decoration: none;
  font: 600 12.5px/1.35 var(--puma-font-sans);
  color: var(--puma-text-primary);
  padding: 3px 2px;
  cursor: pointer;
}
:is(#aux-dialog, #export-run-dialog, #picker-dialog, .puma-dialog) details > summary::-webkit-details-marker {
  display: none;
}
:is(#aux-dialog, #export-run-dialog, #picker-dialog, .puma-dialog) details > summary::before {
  content: "\\25B8";
  display: inline-flex;
  width: 12px;
  justify-content: center;
  color: var(--puma-accent);
  font-size: 11px;
  flex-shrink: 0;
}
:is(#aux-dialog, #export-run-dialog, #picker-dialog, .puma-dialog) details[open] > summary::before {
  content: "\\25BE";
}
:is(#aux-dialog, #export-run-dialog, #picker-dialog, .puma-dialog) details > summary::after {
  content: none;
}
:is(#aux-dialog, #export-run-dialog, #picker-dialog, .puma-dialog) details > summary:hover {
  color: var(--puma-accent);
}
:is(#aux-dialog, #export-run-dialog, #picker-dialog, .puma-dialog) details > summary:focus-visible {
  outline: 2px solid var(--puma-focus-ring);
  outline-offset: 2px;
  border-radius: var(--puma-radius-xs);
}

/* Styled Native File Input Rows (Settings, Verify & Compare, etc.) */
.puma-file-row {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding: 8px 10px;
  border: 1px solid var(--puma-border);
  border-radius: var(--puma-radius-card);
  background: var(--puma-bg-elevated);
}
.puma-file-row-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.puma-file-meta {
  font: 500 11px/1.2 var(--puma-font-mono);
  color: var(--puma-text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 55%;
}
.puma-file-meta.is-selected {
  color: var(--puma-good);
}
.puma-file-input,
:is(#aux-dialog, #export-run-dialog, .puma-dialog) input[type="file"] {
  width: 100%;
  min-height: 30px;
  padding: 3px 6px;
  border: 1px dashed var(--puma-border-control);
  border-radius: var(--puma-radius-sm);
  background: var(--puma-bg-input);
  color: var(--puma-text-secondary);
  font: 500 12px/1.3 var(--puma-font-sans);
  cursor: pointer;
}
.puma-file-input::file-selector-button,
:is(#aux-dialog, #export-run-dialog, .puma-dialog) input[type="file"]::file-selector-button {
  appearance: none;
  margin-inline-end: 10px;
  padding: 4px 10px;
  border: 1px solid var(--puma-border-strong);
  border-radius: var(--puma-radius-xs);
  background: var(--puma-bg-subtle);
  color: var(--puma-text-primary);
  font: 600 11.5px/1.2 var(--puma-font-sans);
  cursor: pointer;
}
.puma-file-input:hover::file-selector-button,
:is(#aux-dialog, #export-run-dialog, .puma-dialog) input[type="file"]::file-selector-button:hover {
  background: var(--puma-bg-hover);
  border-color: var(--puma-border-active);
}
.puma-file-input:focus-visible,
:is(#aux-dialog, #export-run-dialog, .puma-dialog) input[type="file"]:focus-visible {
  outline: 2px solid var(--puma-focus-ring);
  outline-offset: 2px;
}

/* Verify Workspace Structured Layout & Result Cards */
.puma-verify-view {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.puma-verify-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px;
  border: 1px solid var(--puma-border);
  border-radius: var(--puma-radius-panel);
  background: var(--puma-bg-surface);
}
.puma-verify-card h3 {
  margin: 0;
  font-size: 13.5px;
  font-weight: 700;
  color: var(--puma-text-primary);
}
.puma-verify-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
@media (max-width: 640px) {
  .puma-verify-grid {
    grid-template-columns: 1fr;
  }
}
.puma-verify-results {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.puma-verify-summary-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.puma-verify-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.puma-verify-pre {
  margin: 6px 0 0;
  padding: 8px 10px;
  border-radius: var(--puma-radius-sm);
  border: 1px solid var(--puma-border);
  background: var(--puma-bg-subtle);
  color: var(--puma-text-primary);
  font: 500 11.5px/1.4 var(--puma-font-mono);
  overflow-x: auto;
}

/* Readiness Panel Badges & Teardown Notice */
.puma-readiness-count-pill {
  margin-inline-start: 6px;
}
.puma-readiness-teardown {
  flex-direction: column;
  align-items: stretch;
  gap: 4px;
  margin: 8px 0;
}
.puma-readiness-meta-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 8px 0 12px;
}
.puma-status-banner {
  margin-top: 10px;
}
.puma-status-banner:empty {
  display: none;
}

/* Integrations Modal Spacing Helpers */
.puma-int-note {
  margin: 6px 0 8px;
}
.puma-int-list-scroll {
  margin-top: 8px;
  max-height: 240px;
  overflow-y: auto;
}
.ic-lp-status {
  padding: 6px 8px;
}
`;
  document.head.appendChild(style);
}

function hideDraftRecoveryBanner() {
  $("#draft-recovery-banner")?.remove();
}

function showDraftRecoveryBanner(draft) {
  injectTransientUiStyles();
  hideDraftRecoveryBanner();
  const host = $("#canvas-viewport") || document.body;
  if (!host) return;
  const isGlobal = host === document.body;
  const banner = document.createElement("div");
  banner.id = "draft-recovery-banner";
  banner.className = `puma-banner is-warn puma-draft-banner${isGlobal ? " is-global-fixed" : ""}`;
  banner.setAttribute("role", "status");
  banner.setAttribute("aria-live", "polite");
  const name = String(draft.scenario?.name || "Untitled scenario");
  const savedLabel = draft.saved_at ? formatShortTimestamp(draft.saved_at) : "earlier";
  banner.innerHTML =
    `<span>Unsaved draft found for <strong>${esc(name)}</strong> (saved ${esc(savedLabel)}).</span>` +
    `<span class="puma-draft-banner-actions">` +
    `<button type="button" class="puma-btn-primary puma-btn-xs" data-draft-recover>Recover unsaved draft</button>` +
    `<button type="button" class="puma-btn-secondary puma-btn-xs" data-draft-discard>Discard</button>` +
    `</span>`;
  banner.querySelector("[data-draft-recover]")?.addEventListener("click", () => {
    hideDraftRecoveryBanner();
    const scn = draft.scenario;
    if (state.workspaceMode !== "build") setWorkspaceMode("build");
    resetPlanProjection();
    state.undoStack = [];
    state.redoStack = [];
    state.scenario = scn;
    exitSelectGroupMode();
    state.editingGroupId = "";
    state.selectedNodes.clear();
    state.selectedEdgeId = "";
    state.nodeIssues = {};
    state.nodeFixes = {};
    state.lastValidation = null;
    latestAuthoringCheck = null;
    state.nextCompat = null;
    state.bpNextCompat = null;
    state.activeRun = null;
    state.activeRunId = "";
    state.lastRunId = "";
    state.activeTest = null;
    closeExecNodePopover();
    const recoveredFp = scenarioDirtyFingerprint(scn);
    state.cleanScenarioSnapshot = (draft.clean_snapshot && draft.clean_snapshot !== recoveredFp)
      ? draft.clean_snapshot
      : "recovered-draft";
    syncDirtyIndicator();
    renderInventory();
    renderCanvas();
    fitPlan();
    void validateCurrentScenario(true);
    toast(`Recovered unsaved draft "${scn.name || "Untitled scenario"}".`);
  });
  banner.querySelector("[data-draft-discard]")?.addEventListener("click", () => {
    hideDraftRecoveryBanner();
    clearSavedDraft();
    toast("Unsaved draft discarded.");
  });
  host.appendChild(banner);
}

function getStoredReviewer() {
  try {
    return sessionStorage.getItem(REVIEWER_PREF_KEY) || "";
  } catch {
    return "";
  }
}

function setStoredReviewer(val) {
  try {
    const clean = String(val || "").trim();
    if (clean) sessionStorage.setItem(REVIEWER_PREF_KEY, clean);
  } catch { /* ignore storage errors */ }
}

function normalizedTrackControls(raw) {
  const src = raw && typeof raw === "object" ? raw : {};
  const out = {};
  for (const key of Object.keys(src).sort()) {
    const entry = src[key];
    if (entry?.locked || entry?.muted) {
      out[key] = { locked: Boolean(entry.locked), muted: Boolean(entry.muted) };
    }
  }
  return out;
}

function scenarioDirtyFingerprint(scn = state.scenario) {
  const s = scn || {};
  return JSON.stringify({
    name: String(s.name || "Untitled scenario").trim() || "Untitled scenario",
    seed: Number(s.seed ?? 42),
    defaults: s.defaults || {}, defaults_overrides: s.defaults_overrides || [],
    params: s.params || {}, metadata: s.metadata || {}, phone_roles:s.phone_roles || [],
    track_controls: normalizedTrackControls(s.track_controls),
    nodes: (s.nodes || []).map((n) => ({
      id: n.id, kind: n.kind, app_id: n.app_id, action_id: n.action_id,
      label: n.label, device_id: n.device_id, target_device_id: n.target_device_id, device_role_id:n.device_role_id, target_device_role_id:n.target_device_role_id,
      x: n.x, y: n.y, inputs: n.inputs, session_inputs: n.session_inputs,
      overrides: n.overrides, timing: n.timing, preconditions: n.preconditions,
      assertions: n.assertions, retry: n.retry, repeat: n.repeat,
      on_failure: n.on_failure, ground_truth: n.ground_truth,
      advanced: n.advanced, control: n.control, blueprint: n.blueprint,
      operator_notes: n.operator_notes || [],
    })),
    edges: (s.edges || []).map((e) => ({ id: e.id, from: e.from, to: e.to, condition: e.condition || "always" })),
    groups: (s.groups || []).map((g) => ({ id: g.id, name: g.name, node_ids: g.node_ids, collapsed: g.collapsed })),
  });
}

function syncDirtyIndicator() {
  const dirty = isScenarioDirty();
  const btn = $("#save-btn");
  const dot = $("#save-dirty-dot");
  if (btn) {
    btn.classList.toggle("ic-pill-dirty", dirty);
    btn.dataset.dirty = String(dirty);
    btn.title = dirty ? "Save unsaved changes (Ctrl+S)" : "Save scenario (Ctrl+S)";
    btn.setAttribute("aria-label", dirty ? "Save scenario (unsaved changes)" : "Save scenario");
  }
  if (dot) dot.hidden = !dirty;
  const baseTitle = state.canvasTabTitle || "PUMA Canvas";
  document.title = dirty ? `• ${baseTitle}` : baseTitle;
  if (draftBootComplete) {
    if (dirty) scheduleDraftAutosave();
    else clearSavedDraft();
  }
}

function markScenarioClean() {
  state.cleanScenarioSnapshot = scenarioDirtyFingerprint(state.scenario);
  syncDirtyIndicator();
}

function isScenarioDirty() {
  if (!state.cleanScenarioSnapshot) return false;
  return scenarioDirtyFingerprint(state.scenario) !== state.cleanScenarioSnapshot;
}

function confirmUnsavedScenarioChanges(onProceed, onCancel = null) {
  if (!isScenarioDirty()) {
    void onProceed();
    return;
  }
  const dlg = $("#aux-dialog");
  dlg.classList.remove("ic-dialog-wide", "ic-dialog-wide-bp", "ic-dialog-wide-exec", "ic-dialog-wide-runs");
  const body = $("#aux-dialog-body");
  if (body) body.dataset.runInspector = "";
  $("#aux-dialog-title").textContent = "Unsaved scenario changes";
  body.innerHTML = `
    <p>You have unsaved edits to <strong>${esc(state.scenario.name || "Untitled scenario")}</strong>. Save before continuing or discard your changes?</p>
    <div id="unsaved-error" class="ic-form-error" role="alert" hidden></div>
    <div class="ic-dialog-actions">
      <button type="button" id="unsaved-cancel-btn" class="ic-pill">Cancel</button>
      <button type="button" id="unsaved-discard-btn" class="ic-pill ic-pill-danger">Discard changes</button>
      <button type="button" id="unsaved-save-btn" class="ic-pill ic-pill-run">Save &amp; continue</button>
    </div>
  `;
  dlg._onCancelCallback = () => {
    dlg._onCancelCallback = null;
    if (typeof onCancel === "function") onCancel();
  };
  if (!dlg.open) dlg.showModal();
  $("#unsaved-cancel-btn").onclick = () => {
    const cb = dlg._onCancelCallback;
    dlg._onCancelCallback = null;
    dlg.close();
    if (typeof cb === "function") cb();
  };
  $("#unsaved-discard-btn").onclick = () => {
    dlg._onCancelCallback = null;
    clearSavedDraft();
    dlg.close();
    void onProceed();
  };
  $("#unsaved-save-btn").onclick = async () => {
    const errEl = $("#unsaved-error");
    if (errEl) { errEl.textContent = ""; errEl.hidden = true; }
    try {
      const saved = await saveCurrentScenario();
      if (!saved || isScenarioDirty()) {
        if (errEl) {
          errEl.textContent = saved ? "You made another change. Save again before continuing."
            : "Could not save this version. Check for a newer revision before continuing.";
          errEl.hidden = false;
        }
        return;
      }
      dlg._onCancelCallback = null;
      dlg.close();
      void onProceed();
    } catch (err) {
      if (errEl) {
        errEl.textContent = err.message || "Failed to save scenario.";
        errEl.hidden = false;
      } else {
        toast(err.message, true);
      }
    }
  };
}

function stopRunPolling() {
  runPollGen += 1;
  clearTimeout(pollTimer);
  pollTimer = null;
}

function invalidateWorkspaceCaches() {
  try { homeLaunchpad?.invalidateCache?.(); } catch { /* ignore */ }
  try { libraryWorkspace?.invalidateCache?.(); } catch { /* ignore */ }
}

function syncEditActionButtons() {
  const undoBtn = $("#undo-btn");
  if (undoBtn) undoBtn.disabled = !(state.undoStack?.length > 0);
  const redoBtn = $("#redo-btn");
  if (redoBtn) redoBtn.disabled = !(state.redoStack?.length > 0);
  const dupBtn = $("#dup-btn");
  if (dupBtn) dupBtn.disabled = !(state.selectedNodes?.size > 0);
}

function pruneGroupsForDeletedNodes(removedIds) {
  if (!removedIds?.size || !Array.isArray(state.scenario.groups)) return;
  state.scenario.groups = state.scenario.groups
    .map((g) => ({ ...g, node_ids: (g.node_ids || []).filter((id) => !removedIds.has(id)) }))
    .filter((g) => g.node_ids.length > 0);
  if (state.editingGroupId && !state.scenario.groups.some((g) => g.id === state.editingGroupId)) {
    state.editingGroupId = "";
  }
}

function resetToBlankScenario() {
  rememberView();
  resetPlanProjection();
  state.panX = state.panY = 0;
  state.zoom = 1;
  state.undoStack = [];
  state.redoStack = [];
  state.scenario = {
    id: "", name: "Untitled scenario", seed: 42, revision: 0,
    defaults: {
      timeout_s: 120, delay_before_ms: 0, max_attempts: 1, backoff_ms: 500,
      on_failure: "stop", capture_screenshot: true, record_gtl: true,
      require_app_version: true, writes_authorized: false,
    },
    nodes: [], edges: [], groups: [], metadata: { generation: 0, parent_ids: [] },
  };
  exitSelectGroupMode();
  state.editingGroupId = "";
  state.selectedNodes.clear();
  state.selectedEdgeId = "";
  stopRunPolling();
  syncEditActionButtons();
  state.activeRun = null;
  state.activeRunId = "";
  state.lastRunId = "";
  state.bpActiveRep = {};
  state.activeTest = null;
  state.lastValidation = null;
  latestAuthoringCheck = null;
  state.nextCompat = null;
  state.bpNextCompat = null;
  state.nodeIssues = {};
  state.nodeFixes = {};
  if ($("#logs-btn")) $("#logs-btn").hidden = true;
  if ($("#run-btn")) $("#run-btn").hidden = false;
  if ($("#run-mode-btn")) $("#run-mode-btn").hidden = false;
  if ($("#cancel-btn")) $("#cancel-btn").hidden = true;
  closeNodeCard();
  closeExecNodePopover();
  markScenarioClean();
  $("#load-popover").hidden = true;
  $("#load-btn").setAttribute("aria-expanded", "false");
  renderInventory();
  renderCanvas();
}

function scheduleValidation(delay = 160) {
  clearTimeout(validationTimer);
  validationTimer = setTimeout(() => {
    void validateCurrentScenario(true);
  }, delay);
}

function playSound(category, event) {
  try {
    if (category === "execution" && event === "stop" && state.activeRunId) {
      if (stoppedRunIds.has(state.activeRunId)) return false;
      stoppedRunIds.add(state.activeRunId);
    }
    return Boolean(window.PumaSound?.play(category, event));
  } catch {
    return false;
  }
}

function toast(msg, errorOrOpts = false) {
  const el = $("#toast");
  if (!el) return;
  const opts = (errorOrOpts && typeof errorOrOpts === "object")
    ? errorOrOpts
    : { tone: errorOrOpts ? "error" : "info" };
  const rawTone = String(opts.tone || "info").toLowerCase();
  const tone = (rawTone === "success" || rawTone === "warn" || rawTone === "error")
    ? rawTone
    : "info";
  const isError = tone === "error";
  const defaultMs = isError ? 7000 : (tone === "warn" ? 5000 : 3200);
  const durationMs = Number.isFinite(opts.durationMs) && opts.durationMs > 0
    ? opts.durationMs
    : defaultMs;
  el.textContent = msg;
  el.dataset.tone = tone;
  el.classList.toggle("ic-toast-error", isError);
  el.hidden = false;
  try {
    if (el.matches?.(":popover-open")) el.hidePopover();
    el.showPopover?.();
  } catch { /* popover unsupported or already closed */ }
  if (isError) playSound("alerts", "error");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    try { el.hidePopover?.(); } catch { /* ignore */ }
    el.hidden = true;
  }, durationMs);
}

async function api(route, data) {
  const token = state.config?.token || "";
  const opts = data === undefined
    ? (token ? { headers: { "X-PUMA-Token": token } } : {})
    : {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-PUMA-Token": token },
      body: JSON.stringify(data),
    };
  const resp = await fetch("/api/" + route, opts);
  const body = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const err = new Error(body.error || `Request failed (${resp.status})`);
    err.status = resp.status;
    err.current = body.current || null;
    throw err;
  }
  if (data !== undefined && /^(blueprints\/(from-scenario|import|[^/]+\/(meta|move|duplicate|delete))|blueprint-books(\/|$)|devices(\/|$)|discover$|reconciliations\/|personas(\/|$))/.test(String(route || ""))) {
    invalidateWorkspaceCaches();
  }
  return body;
}

function draftSnapshot() {
  const { name, seed, nodes, edges, groups, defaults, defaults_overrides, metadata } = state.scenario;
  const track_controls = normalizedTrackControls(state.scenario.track_controls);
  return JSON.stringify({ name, seed, nodes, edges, groups, defaults, defaults_overrides, metadata, phone_roles:state.scenario.phone_roles || [],
    track_controls: Object.keys(track_controls).length ? track_controls : null,
    selection: Array.from(state.selectedNodes), edge: state.selectedEdgeId });
}

function snapshotHistory() {
  state.undoStack.push(draftSnapshot());
  if (state.undoStack.length > 60) state.undoStack.shift();
  state.redoStack = [];
  syncEditActionButtons();
}

function restoreSnapshot(rawJson) {
  const { selection = [], edge = "", track_controls = null, ...snap } = JSON.parse(rawJson);
  Object.assign(state.scenario, snap);
  const normTc = normalizedTrackControls(track_controls);
  if (Object.keys(normTc).length) state.scenario.track_controls = normTc;
  else delete state.scenario.track_controls;
  state.lastValidation = null;
  latestAuthoringCheck = null;
  state.selectedNodes = new Set(selection.filter((id) => snap.nodes.some((n) => n.id === id)));
  state.selectedEdgeId = snap.edges.some((e) => e.id === edge) ? edge : "";
  if (state.editingGroupId && !(snap.groups || []).some((g) => g.id === state.editingGroupId)) {
    state.editingGroupId = "";
  }
  renderCanvas();
  scheduleValidation(40);
  void refreshNextCompat();
}

function isRunActiveOrDispatching() {
  if (typeof dispatchState !== "undefined" && dispatchState?.pending) return true;
  if (state.activeRun?.pending_intervention) return true;
  const st = String(state.activeRun?.state || "").toLowerCase();
  return ["running", "cancelling", "awaiting_intervention", "paused", "starting", "dispatching", "queued"].includes(st);
}

function isMatchingRunOverlayActive() {
  return Boolean(state.activeRun && !isRunHistoricalAgainstCanvas(state.activeRun));
}

function guardMatchingRunOverlayEdit(actionName = "edit the scenario") {
  if (!isMatchingRunOverlayActive()) return false;
  const st = String(state.activeRun?.state || "").toLowerCase();
  const live = st === "running" || st === "cancelling" || st === "awaiting_intervention" || Boolean(state.activeRun?.pending_intervention);
  toast(live
    ? `Run in progress. You can scroll between stages, or wait for it to finish to ${actionName}.`
    : `Viewing run results. Select Edit canvas to ${actionName}.`);
  return true;
}

function undo() {
  if (guardMatchingRunOverlayEdit("undo changes")) return;
  if (!state.undoStack.length) return;
  state.redoStack.push(draftSnapshot());
  restoreSnapshot(state.undoStack.pop());
  syncEditActionButtons();
  playSound("ui", "undo");
}

function redo() {
  if (guardMatchingRunOverlayEdit("redo changes")) return;
  if (!state.redoStack.length) return;
  state.undoStack.push(draftSnapshot());
  restoreSnapshot(state.redoStack.pop());
  syncEditActionButtons();
  playSound("ui", "redo");
}

$("#plan-phone-roles").addEventListener("click", () => openPlanRoles({
  $, state, closePopovers, guardMatchingRunOverlayEdit, renderCanvas, snapshotHistory, scheduleValidation, toast,
}));

const LOCKED_TRACK_TOAST = "Unlock this phone track before editing or moving its steps.";

function nodePhonesForTimeline(node) {
  if (!node) return [];
  return [...new Set([node.device_id, node.target_device_id,
    ...Object.values(node.blueprint?.role_bindings || {})].filter(Boolean))];
}

function getTrackControl(phoneId) {
  if (!phoneId) return { locked: false, muted: false };
  const raw = state.scenario?.track_controls?.[phoneId];
  return {
    locked: Boolean(raw?.locked),
    muted: Boolean(raw?.muted),
  };
}

function isNodeOnLockedTrack(node) {
  return nodePhonesForTimeline(node).some((pid) => getTrackControl(pid).locked);
}

function guardLockedTrack(phoneId) {
  if (phoneId && getTrackControl(phoneId).locked) {
    toast(LOCKED_TRACK_TOAST);
    return true;
  }
  return false;
}

function guardLockedNodes(nodeIds) {
  const ids = Array.isArray(nodeIds) ? nodeIds : Array.from(nodeIds || []);
  for (const id of ids) {
    const node = (state.scenario.nodes || []).find((n) => n.id === id);
    if (node && isNodeOnLockedTrack(node)) {
      toast(LOCKED_TRACK_TOAST);
      return true;
    }
  }
  return false;
}

function toggleTrackControl(phoneId, key) {
  if (!phoneId || (key !== "locked" && key !== "muted")) return false;
  if (guardMatchingRunOverlayEdit("change track controls")) return false;
  snapshotHistory();
  const cur = getTrackControl(phoneId);
  const next = { locked: cur.locked, muted: cur.muted };
  next[key] = !next[key];
  if (!next.locked && !next.muted) {
    if (state.scenario.track_controls) {
      delete state.scenario.track_controls[phoneId];
      if (!Object.keys(state.scenario.track_controls).length) {
        delete state.scenario.track_controls;
      }
    }
  } else {
    state.scenario.track_controls = {
      ...(state.scenario.track_controls || {}),
      [phoneId]: next,
    };
  }
  syncDirtyIndicator();
  playSound("ui", "apply");
  renderCanvas();
  return true;
}

function toggleTimelineRippleMode() {
  state.timelineRippleMode = !state.timelineRippleMode;
  playSound("ui", "apply");
  renderPlanProjection();
  toast(state.timelineRippleMode
    ? "Ripple delete mode ON — Delete stitches prev → next."
    : "Ripple delete mode OFF.");
}

function formatWaitLabel(ms) {
  const v = Math.max(0, Number(ms) || 0);
  return v >= 1000 ? `${Math.round(v / 100) / 10}s` : `${Math.round(v)}ms`;
}

function adjustNodeWaitMs(nodeId, nextValue, { absolute = false, pushUndo = true, notify = false } = {}) {
  if (guardMatchingRunOverlayEdit("edit step wait delay")) return false;
  const node = (state.scenario.nodes || []).find((n) => n.id === nodeId);
  if (!node) return false;
  if (guardLockedNodes([node.id])) return false;
  const curMs = Math.max(0, Number(node.timing?.delay_before_ms || 0) || 0);
  const rawMs = absolute ? Number(nextValue) : curMs + Number(nextValue);
  const clampedMs = Math.max(0, Math.min(300000, Math.round(Number.isFinite(rawMs) ? rawMs : 0)));
  if (clampedMs === curMs) return false;
  if (pushUndo) snapshotHistory();
  node.timing = { ...(node.timing || {}), delay_before_ms: clampedMs };
  const ovrs = Array.isArray(node.overrides) ? node.overrides.filter((k) => k !== "delay_before_ms") : [];
  if (clampedMs > 0) ovrs.push("delay_before_ms");
  node.overrides = ovrs;
  syncDirtyIndicator();
  playSound("ui", "apply");
  renderCanvas();
  scheduleValidation(40);
  if (notify) {
    toast(clampedMs > 0
      ? `Set wait before "${node.label}" to ${formatWaitLabel(clampedMs)}.`
      : `Cleared wait before "${node.label}".`);
  }
  return true;
}

function hasGraphPath(edges, srcId, dstId) {
  if (srcId === dstId) return true;
  const adj = new Map();
  for (const e of edges) {
    if (!e?.from || !e?.to) continue;
    if (!adj.has(e.from)) adj.set(e.from, []);
    adj.get(e.from).push(e.to);
  }
  const seen = new Set();
  const stack = [srcId];
  while (stack.length) {
    const cur = stack.pop();
    if (cur === dstId) return true;
    if (seen.has(cur)) continue;
    seen.add(cur);
    for (const nxt of (adj.get(cur) || [])) stack.push(nxt);
  }
  return false;
}

function retimeTimelineNode(nodeId, targetLaneId, targetStageCol) {
  if (guardMatchingRunOverlayEdit("retime timeline step")) return false;
  const node = (state.scenario.nodes || []).find((n) => n.id === nodeId);
  if (!node) return false;
  if (guardLockedNodes([nodeId])) return false;
  if (guardLockedTrack(targetLaneId)) return false;

  const seqBefore = computePlanSequence(state.scenario.nodes || [], state.scenario.edges || [], null, nodePhonesForTimeline);
  const oldStageCol = seqBefore.byNode[nodeId]?.stageIndex ?? 0;
  const currentPhones = nodePhonesForTimeline(node);
  const destStageCol = Math.max(0, Math.floor(Number(targetStageCol) || 0));
  const samePhone = Boolean(targetLaneId && currentPhones.includes(targetLaneId));
  if (samePhone && oldStageCol === destStageCol) return false;

  snapshotHistory();

  if (targetLaneId && !samePhone) {
    if (node.kind === "blueprint") {
      node.blueprint = node.blueprint || {};
      node.blueprint.role_bindings = node.blueprint.role_bindings || {};
      const firstRoleId = node.blueprint.pinned_snapshot?.roles?.[0]?.id || Object.keys(node.blueprint.role_bindings)[0] || "";
      if (firstRoleId) {
        node.blueprint.role_bindings[firstRoleId] = targetLaneId;
        if (node.blueprint.scenario_role_ids) {
          delete node.blueprint.scenario_role_ids[firstRoleId];
        }
        if (node.device_id !== undefined) node.device_id = targetLaneId;
      } else {
        node.device_id = targetLaneId;
      }
    } else {
      delete node.device_role_id;
      node.device_id = targetLaneId;
    }
  }

  // Rewire edges deterministically so the node lands in destStageCol without cycles.
  const edges = (state.scenario.edges || [])
    .filter((e) => !(e.to === nodeId && (e.from === nodeId || (seqBefore.byNode[e.from]?.stageIndex ?? 0) >= destStageCol)))
    .map((e) => ({ ...e }));

  if (destStageCol > 0) {
    const hasPredInPrev = edges.some((e) => e.to === nodeId && (seqBefore.byNode[e.from]?.stageIndex ?? -1) === destStageCol - 1);
    if (!hasPredInPrev) {
      let predCandidates = [];
      for (let s = destStageCol - 1; s >= 0; s -= 1) {
        const list = (seqBefore.stages[s]?.nodes || []).filter((n) => n.id !== nodeId);
        if (list.length) { predCandidates = list; break; }
      }
      const samePhonePreds = targetLaneId
        ? predCandidates.filter((n) => nodePhonesForTimeline(n).includes(targetLaneId))
        : [];
      const chosenPool = samePhonePreds.length ? samePhonePreds : predCandidates;
      const pred = chosenPool[chosenPool.length - 1] || null;
      if (pred && !edges.some((e) => e.from === pred.id && e.to === nodeId)) {
        edges.push({ id: "e-" + Math.random().toString(36).slice(2, 7), from: pred.id, to: nodeId, condition: "always" });
      }
    }
  }

  for (let i = edges.length - 1; i >= 0; i -= 1) {
    const e = edges[i];
    if (e.from !== nodeId) continue;
    const others = edges.filter((_, idx) => idx !== i);
    if (e.to === nodeId || hasGraphPath(others, e.to, nodeId)) {
      edges.splice(i, 1);
    }
  }

  state.scenario.edges = edges;
  syncDirtyIndicator();
  playSound("interface", "connect");
  renderCanvas();
  scheduleValidation(40);
  void refreshNextCompat();
  const dev = deviceById(targetLaneId);
  const targetName = dev ? phoneDisplayName(dev, state.devices) : (targetLaneId || "track");
  toast(`Moved "${node.label}" to ${targetName} · Stage ${destStageCol + 1}.`);
  return true;
}

function rippleDeleteNodes(nodeIds) {
  const validNodeIds = new Set((state.scenario.nodes || []).map((n) => n.id));
  const targetIds = [...new Set((Array.isArray(nodeIds) ? nodeIds : Array.from(nodeIds || [])).filter((id) => validNodeIds.has(id)))];
  if (!targetIds.length) return 0;
  if (guardMatchingRunOverlayEdit("ripple delete steps")) return 0;
  if (guardLockedNodes(targetIds)) return 0;

  snapshotHistory();
  closeExecNodePopover();

  const origEdgeIds = new Set((state.scenario.edges || []).map((e) => e.id));
  let edges = (state.scenario.edges || []).map((e) => ({ ...e }));

  for (const xId of targetIds) {
    const incoming = edges.filter((e) => e.to === xId && e.from !== xId);
    const outgoing = edges.filter((e) => e.from === xId && e.to !== xId);
    edges = edges.filter((e) => e.from !== xId && e.to !== xId);
    for (const pEdge of incoming) {
      for (const sEdge of outgoing) {
        const src = pEdge.from;
        const dst = sEdge.to;
        if (src === dst) continue;
        if (edges.some((e) => e.from === src && e.to === dst)) continue;
        if (hasGraphPath(edges, dst, src)) continue;
        const pCond = pEdge.condition || "always";
        const sCond = sEdge.condition || "always";
        const condition = pCond === sCond ? pCond : "always";
        edges.push({ id: "e-" + Math.random().toString(36).slice(2, 7), from: src, to: dst, condition });
      }
    }
  }

  const delSet = new Set(targetIds);
  state.scenario.nodes = state.scenario.nodes.filter((n) => !delSet.has(n.id));
  state.scenario.edges = edges;
  for (const id of targetIds) state.selectedNodes.delete(id);
  if (state.selectedEdgeId && !edges.some((e) => e.id === state.selectedEdgeId)) {
    state.selectedEdgeId = "";
  }
  if (Array.isArray(state.scenario.groups)) {
    state.scenario.groups = state.scenario.groups
      .map((g) => ({ ...g, node_ids: (g.node_ids || []).filter((id) => !delSet.has(id)) }))
      .filter((g) => g.node_ids.length > 0);
  }
  const stitchedCount = edges.filter((e) => !origEdgeIds.has(e.id)).length;
  syncDirtyIndicator();
  playSound("ui", "delete");
  renderCanvas();
  scheduleValidation(40);
  void refreshNextCompat();
  toast(`Ripple deleted — stitched ${stitchedCount} link(s)`);
  return stitchedCount;
}

function lanePlacementView() {
  return $("#plan-projection")?.dataset.view === "lanes";
}

function placePhoneLaneItem(phoneId, item, { point, keyboard = false, connectFromId = "" } = {}) {
  const guard = () => {
    if (!lanePlacementView() || guardMatchingRunOverlayEdit("add a lane step")) return false;
    if (!phoneId) {
      toast("Choose Add step on a phone lane first.");
      return false;
    }
    if (!deviceById(phoneId) || !$(`[data-phone-lane="${CSS.escape(phoneId)}"]`)) {
      toast("That phone lane is no longer in this plan.");
      return false;
    }
    if (guardLockedTrack(phoneId)) return false;
    return true;
  };
  if (!guard()) return;
  const blueprint = item.kind === "blueprint" ? state.blueprints.find(b => b.id === item.bpId) : null;
  const roles = blueprint?.roles || [];
  if (item.kind === "blueprint" && (!blueprint || !roles[0]?.id)) {
    toast("This blueprint has no phone role to assign.");
    return;
  }
  const add = () => {
    if (!guard()) return;
    const board = $("#canvas-viewport").getBoundingClientRect();
    const offset = (state.scenario.nodes.length % 5) * 24;
    const pos = point || screenToCanvas(board.left + board.width * .42 + offset, board.top + board.height * .42 + offset);
    const chainFrom = connectFromId || state.phoneLaneChainFrom || "";
    state.phoneLanePlacement = "";
    state.phoneLaneChainFrom = "";
    const opts = { laneDeviceId: phoneId };
    const node = blueprint
      ? spawnBlueprintNode(blueprint, pos.x, pos.y, chainFrom, opts)
      : spawnActionNode(item.appId, item.actionId, pos.x, pos.y, chainFrom, null, opts);
    settlePointerDrop(node);
    if (node && keyboard) {
      $(`[data-projection-node="${CSS.escape(node.id)}"][data-projection-lane="${CSS.escape(phoneId)}"]`)?.focus();
    }
  };
  if (roles.length <= 1) { add(); return; }
  // A single destination cannot specify several roles. Ask before creating a copy.
  const dlg = $("#aux-dialog");
  if (dlg.open) return;
  const fingerprint = scenarioDirtyFingerprint();
  const roleName = role => role.label || role.id;
  const phone = phoneDisplayName(deviceById(phoneId), state.devices);
  $("#aux-dialog-title").textContent = "Assign one blueprint role";
  $("#aux-dialog-body").innerHTML = `
    <p><strong>${esc(roleName(roles[0]))}</strong> will use <strong>${esc(phone)}</strong>.</p>
    <p>Assign the remaining roles after placement: ${roles.slice(1).map(role => esc(roleName(role))).join(", ")}.</p>
    <p>The saved blueprint and other copies will not change.</p>
    <div class="ic-dialog-actions"><button type="button" class="ic-pill" id="lane-blueprint-cancel">Cancel</button>
    <button type="button" class="ic-pill ic-pill-run" id="lane-blueprint-confirm">Place draft</button></div>`;
  $("#lane-blueprint-cancel").onclick = () => dlg.close();
  $("#lane-blueprint-confirm").onclick = () => {
    dlg.close();
    if (scenarioDirtyFingerprint() !== fingerprint) {
      toast("The plan changed. Choose the phone lane again.");
      return;
    }
    add();
  };
  dlg.showModal();
  $("#lane-blueprint-cancel").focus();
}

function findSmartSnapAnchor() {
  const nodes = state.scenario.nodes || [];
  if (!nodes.length) return null;
  if (state.selectedNodes.size === 1) {
    const selId = Array.from(state.selectedNodes)[0];
    const sel = nodes.find((n) => n.id === selId);
    if (sel) return sel;
  }
  const outgoing = new Set((state.scenario.edges || []).map((e) => e?.from).filter(Boolean));
  const leaves = nodes.filter((n) => !outgoing.has(n.id));
  return leaves.length ? leaves[leaves.length - 1] : nodes[nodes.length - 1];
}

function resolveSmartSnapPlacement(item, fallbackPt) {
  const base = { x: fallbackPt.x, y: fallbackPt.y, connectFromId: "", snapped: false, anchor: null, incompatibleReason: "" };
  if (!state.smartSnapEnabled) return base;
  const anchor = findSmartSnapAnchor();
  if (!anchor) return base;
  const xOffset = anchor.kind === "blueprint" ? 280 : 240;
  const x = anchor.x + xOffset;
  let y = anchor.y;
  const nodes = state.scenario.nodes || [];
  for (let i = 0; i < 12; i++) {
    const collides = nodes.some((n) => n.id !== anchor.id && Math.abs(n.x - x) < 140 && Math.abs(n.y - y) < 70);
    if (!collides) break;
    y += 110;
  }
  if (state.nextCompat?.selected_node_id === anchor.id && state.nextCompat?.planKey === scenarioDirtyFingerprint()) {
    const compat = item?.kind === "blueprint"
      ? state.bpNextCompat?.blueprints?.[item.bpId]
      : state.nextCompat?.apps?.[item?.appId]?.[item?.actionId];
    if (compat?.status === "incompatible") {
      return { x, y, connectFromId: "", snapped: false, anchor, incompatibleReason: compat.reason || "Incompatible direct successor." };
    }
  }
  return { x, y, connectFromId: anchor.id, snapped: true, anchor, incompatibleReason: "" };
}

function screenToCanvas(clientX, clientY) {
  const rect = $("#canvas-viewport").getBoundingClientRect();
  return {
    x: (clientX - rect.left - state.panX) / state.zoom,
    y: (clientY - rect.top - state.panY) / state.zoom,
  };
}

// Keep newly dropped cards reachable without moving previously authored cards.
function settlePointerDrop(node) {
  if (!node) return;
  const board = $("#canvas-viewport").getBoundingClientRect();
  const placed = $(`.ic-node[data-node-id="${CSS.escape(node.id)}"]`);
  if (!placed) return;
  const card = placed.getBoundingClientRect();
  const pad = 12;
  const minX = board.left + pad, maxX = board.right - card.width - pad;
  const minY = board.top + pad, maxY = board.bottom - card.height - pad;
  if (maxX < minX || maxY < minY) return;
  const clamp = (v,lo,hi) => Math.max(lo,Math.min(hi,v));
  const homeX = clamp(card.left,minX,maxX), homeY = clamp(card.top,minY,maxY);
  const obstacles = [...$$(".ic-node")].filter(el => el !== placed).map(el => el.getBoundingClientRect());
  const overlap = ({x,y}) => obstacles.some(r => x + card.width + 8 > r.left && x < r.right + 8 &&
    y + card.height + 8 > r.top && y < r.bottom + 8);
  const xs = [homeX,minX,maxX], ys = [homeY,minY,maxY];
  for (const r of obstacles) {
    xs.push(clamp(r.left-card.width-pad,minX,maxX),clamp(r.right+pad,minX,maxX));
    ys.push(clamp(r.top-card.height-pad,minY,maxY),clamp(r.bottom+pad,minY,maxY));
  }
  const spots = [...new Set(xs)].flatMap(x=>[...new Set(ys)].map(y=>({x,y,d:(x-homeX)**2+(y-homeY)**2})));
  const best = spots.sort((a,b)=>a.d-b.d).find(p=>!overlap(p)) || {x:homeX,y:homeY};
  if (Math.abs(best.x-card.left)<1 && Math.abs(best.y-card.top)<1) return;
  node.x += (best.x-card.left)/state.zoom;
  node.y += (best.y-card.top)/state.zoom;
  renderCanvas();
  scheduleValidation(40);
  void refreshNextCompat();
}

function deviceById(id) {
  return state.devices.find((d) => d.id === id) || null;
}

const DEVICE_FALLBACK_COLORS = ["#2563eb", "#0d9488", "#9333ea", "#d97706", "#0284c7", "#16a34a"];
function deviceColor(idOrLabel) {
  const key = String(idOrLabel || "").trim();
  if (!key) return "#64748b";
  const match = (state.devices || []).find((d) => d.id === key || d.alias === key || d.serial === key);
  if (match?.color && /^#[a-f0-9]{3,8}$/i.test(match.color)) return match.color;
  let hash = 0;
  for (let i = 0; i < key.length; i++) hash = ((hash << 5) - hash + key.charCodeAt(i)) | 0;
  return DEVICE_FALLBACK_COLORS[Math.abs(hash) % DEVICE_FALLBACK_COLORS.length];
}

function readStackLinks() {
  try {
    const raw = JSON.parse(localStorage.getItem(STACK_LINKS_KEY) || "{}");
    const valid = (v) => {
      const s = String(v || "").trim();
      return /^https?:\/\/\S+$/i.test(s) ? s : "";
    };
    return { farmUrl: valid(raw?.farmUrl), libraryUrl: valid(raw?.libraryUrl) };
  } catch {
    return { farmUrl: "", libraryUrl: "" };
  }
}

function renderSuiteSwitcherLinks() {
  const host = $("#suite-switcher-stack-links");
  if (!host) return;
  const links = readStackLinks();
  const entries = [
    { label: "OpenVAL Farm", desc: "Device farm & lab scheduling", url: links.farmUrl },
    { label: "OpenVAL Library", desc: "Shared plans & reference packs", url: links.libraryUrl },
  ];
  host.innerHTML = entries.map((item) => {
    if (item.url) {
      return `<a class="ic-menu-item ic-suite-stack-link" role="menuitem" tabindex="-1" href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">` +
        `<strong>${esc(item.label)} <span class="ic-suite-ext" aria-hidden="true">↗</span></strong>` +
        `<span class="ic-muted">${esc(item.desc)}</span></a>`;
    }
    return `<button type="button" class="ic-menu-item ic-suite-stack-link is-unconfigured" role="menuitem" tabindex="-1" data-open-settings-tab="stack">` +
      `<strong>${esc(item.label)}</strong>` +
      `<span class="ic-muted">Configure in Settings</span></button>`;
  }).join("");
}

function syncJournalChrome() {
  const legacyBadge = $("#runs-review-badge");
  const journalBadge = $("#journal-review-badge");
  if (journalBadge && legacyBadge) {
    const text = (legacyBadge.textContent || "0").trim();
    const num = Number(text);
    journalBadge.textContent = text;
    journalBadge.hidden = legacyBadge.hidden || !Number.isFinite(num) || num <= 0;
  }
  const runLive = Boolean(state.activeRunId && ["running", "cancelling"].includes(state.activeRun?.state || ""));
  const recLive = state.recording?.status === "recording";
  const liveDot = $("#journal-live-dot");
  if (liveDot) {
    liveDot.hidden = !(runLive || recLive);
    liveDot.title = runLive && recLive
      ? "Run and recording active"
      : runLive
        ? "Run in progress"
        : recLive
          ? "Recording session active"
          : "";
  }
  const recChip = $("#build-rec-chip");
  const recLabel = $("#build-rec-chip-label");
  if (recChip) {
    recChip.hidden = !recLive;
    const recName = String(state.recording?.name || "").trim();
    if (recLabel) recLabel.textContent = recName ? `REC · ${recName.slice(0, 22)}` : "REC";
    recChip.title = recName
      ? `Recording "${recName}" — open Journal Sessions`
      : "Recording session active — open Journal Sessions";
  }
  try { journalWorkspace?.syncChrome?.(); } catch {}
}

function normalizeWorkspaceMode(mode) {
  const raw = String(mode || "").trim().toLowerCase();
  if (raw === "home") return "home";
  if (raw === "library") return "library";
  if (raw === "journal") return "journal";
  if (raw === "farm") return "farm";
  return "build";
}

function resolveInitialWorkspaceMode() {
  try {
    const params = new URLSearchParams(window.location.search || "");
    const raw = String(params.get("mode") || "").trim().toLowerCase();
    if (raw === "home") return "home";
    if (raw === "library") return "library";
    if (raw === "farm") return "farm";
    if (raw === "journal") return "journal";
    if (raw === "build" || raw === "canvas") return "build";
  } catch { /* ignore URL parsing errors */ }
  return readShowHomePreference() ? "home" : "build";
}

function setWorkspaceMode(mode) {
  const target = normalizeWorkspaceMode(mode);
  const isHome = target === "home";
  const isLibrary = target === "library";
  const isBuild = target === "build";
  const isJournal = target === "journal";
  const isFarm = target === "farm";
  state.workspaceMode = target;
  closePopovers();
  if (!isBuild && typeof window !== "undefined") {
    const intRoot = $("#intervention-panel-root");
    if (intRoot && !intRoot.hidden && intRoot.querySelector(".ic-int-panel")) {
      window.dispatchEvent(new CustomEvent("puma:minimise-intervention-panel"));
    }
  }
  const buildWorkspace = $(".ic-workspace");
  const scenarioBar = $("#scenario-top-controls") || $(".ic-top-controls");
  const boardTools = $("#board-tools") || $(".ic-board-tools");
  const homeMount = $("#home-workspace");
  const libraryMount = $("#library-workspace");
  const journalMount = $("#journal-workspace");
  const farmMount = $("#farm-workspace");
  if (buildWorkspace) buildWorkspace.hidden = !isBuild;
  if (scenarioBar) scenarioBar.hidden = !isBuild;
  if (boardTools) boardTools.hidden = !isBuild;
  if (homeMount) {
    if (!isHome) homeLaunchpad?.close?.();
    homeMount.hidden = !isHome;
    if (isHome) homeLaunchpad?.syncTheme?.();
  }
  if (libraryMount) {
    if (!isLibrary) libraryWorkspace?.close?.();
    libraryMount.hidden = !isLibrary;
    if (isLibrary) {
      libraryMount.dataset.libraryTheme = state.effectiveTheme || resolveEffectiveTheme();
      libraryWorkspace?.syncTheme?.();
    }
  }
  if (journalMount) {
    if (!isJournal) journalWorkspace?.close?.();
    journalMount.hidden = !isJournal;
    if (isJournal) syncJournalThemeAttributes(state.effectiveTheme || resolveEffectiveTheme());
  }
  if (document?.body?.dataset) {
    document.body.dataset.workspaceMode = target;
  }
  if (farmMount) {
    if (!isFarm) farmWorkspace?.close?.();
    farmMount.hidden = !isFarm;
  }
  const brandMark = $("#masthead-brand-mark");
  const brandName = $("#masthead-brand-name");
  if (brandMark) {
    const markMeta = isHome
      ? { src: "/assets/home-mark.png", w: "268", h: "112" }
      : isLibrary
        ? { src: "/assets/library-mark.png", w: "230", h: "96" }
        : isJournal
          ? { src: "/assets/journal-mark.png", w: "229", h: "96" }
          : isFarm
            ? { src: "/assets/device-manager-mark.png", w: "231", h: "96" }
            : { src: "/assets/canvas-mark.png", w: "178", h: "96" };
    brandMark.hidden = false;
    brandMark.setAttribute("src", markMeta.src);
    brandMark.setAttribute("width", markMeta.w);
    brandMark.setAttribute("height", markMeta.h);
  }
  if (brandName) {
    brandName.textContent = isHome
      ? "PUMA Home"
      : isLibrary
        ? "PUMA Library"
        : isJournal
          ? "PUMA Journal"
          : isFarm
            ? "PUMA Device Manager"
            : "PUMA Canvas";
  }
  for (const btn of $$("[data-workspace-mode]")) {
    const active = btn.dataset.workspaceMode === target;
    btn.setAttribute("aria-pressed", String(active));
    btn.classList.toggle("is-active", active);
  }
  for (const item of $$("#suite-switcher-pop [data-suite-mode]")) {
    const active = item.dataset.suiteMode === target;
    item.setAttribute("aria-current", active ? "true" : "false");
    item.classList.toggle("is-active", active);
  }
  syncJournalChrome();
  if (isBuild) {
    if (canvasDirty) {
      canvasDirty = false;
      renderCanvas();
    } else {
      requestAnimationFrame(() => {
        if (canvasDirty) {
          canvasDirty = false;
          renderCanvas();
          return;
        }
        renderCanvas();
      });
    }
  }
}

function workspaceMountEl(mode) {
  if (mode === "home") return $("#home-workspace");
  if (mode === "library") return $("#library-workspace");
  if (mode === "journal") return $("#journal-workspace");
  if (mode === "farm") return $("#farm-workspace");
  return null;
}

function openWorkspaceMode(mode, opts = {}) {
  const prevMode = state.workspaceMode || "";
  const target = normalizeWorkspaceMode(mode);
  const seq = ++workspaceSwitchSeq;
  if (prevMode && prevMode !== target) {
    if (prevMode === "farm") farmWorkspace?.close?.();
    else if (prevMode === "journal") journalWorkspace?.close?.();
    else if (prevMode === "library") libraryWorkspace?.close?.();
    else if (prevMode === "home") homeLaunchpad?.close?.();
  }
  setWorkspaceMode(target);
  if (target === "build") {
    if (canvasDirty) {
      canvasDirty = false;
      renderCanvas();
    }
    return target;
  }
  const mount = workspaceMountEl(target);
  let busyTimer = null;
  let markedBusy = false;
  if (mount) {
    busyTimer = setTimeout(() => {
      if (seq !== workspaceSwitchSeq) return;
      mount.setAttribute("aria-busy", "true");
      markedBusy = true;
    }, 200);
  }
  void (async () => {
    try {
      await ensureWorkspaceCss(target);
      if (seq !== workspaceSwitchSeq) return;
      let ws = null;
      if (target === "home") ws = homeLaunchpad;
      else if (target === "library") ws = await ensureLibraryWorkspace();
      else if (target === "journal") ws = await ensureJournalWorkspace();
      else if (target === "farm") ws = await ensureFarmWorkspace();
      if (seq !== workspaceSwitchSeq) return;
      await ws?.open?.(opts);
    } catch (err) {
      if (seq === workspaceSwitchSeq) {
        toast?.(err?.message || `Could not open ${target} workspace.`, true);
      }
    } finally {
      if (busyTimer) clearTimeout(busyTimer);
      if (markedBusy && mount && seq === workspaceSwitchSeq) {
        mount.setAttribute("aria-busy", "false");
      }
    }
  })();
  return target;
}

function matchesOrigin(app) {
  const origin = state.originFilter;
  return origin === "all" || app.integration_class === origin ||
    app.actions.some((action) => actionOrigin(app, action) === origin);
}

const INVENTORY_PREF_KEY = "puma.canvas.inventory.v1";

function readInventoryPref() {
  try {
    const raw = JSON.parse(localStorage.getItem(INVENTORY_PREF_KEY) || "null");
    if (!raw || !["all", "android", "ios"].includes(raw.platform)) return null;
    return { platform: raw.platform, apps: raw.apps && typeof raw.apps === "object" ? raw.apps : {} };
  } catch {
    return null;
  }
}

function saveInventoryPref() {
  const prev = readInventoryPref() || { platform: state.platformFilter, apps: {} };
  const apps = { ...(prev.apps || {}) };
  apps[state.platformFilter] = state.selectedAppId || "";
  localStorage.setItem(INVENTORY_PREF_KEY, JSON.stringify({ platform: state.platformFilter, apps }));
  state.platformChosen = true;
}

function appVisibleOn(plat, id) {
  if (!id) return false;
  const app = state.apps[id];
  if (!app) return false;
  return plat === "all" || appPlatformOf(app) === plat;
}

function defaultAppId(plat) {
  return "";
}

function resolveAppSelection(plat, remembered) {
  if (typeof remembered === "string") {
    if (!remembered || appVisibleOn(plat, remembered)) return remembered || "";
  }
  return defaultAppId(plat);
}

function ensureInventorySelection() {
  if (!state.inventoryApplied) {
    const pref = readInventoryPref();
    if (pref) {
      state.platformFilter = pref.platform;
      state.platformChosen = true;
      state.selectedAppId = resolveAppSelection(pref.platform, pref.apps?.[pref.platform]);
    } else {
      state.platformFilter = connectedDevicePlatform(state.devices);
      state.platformChosen = false;
      state.selectedAppId = defaultAppId(state.platformFilter);
    }
    state.inventoryApplied = true;
    return;
  }
  if (state.selectedAppId && !appVisibleOn(state.platformFilter, state.selectedAppId)) {
    const pref = readInventoryPref();
    state.selectedAppId = resolveAppSelection(state.platformFilter, pref?.apps?.[state.platformFilter]);
  }
}

function installCatalog(config) {
  state.config = config;
  const build = String(config.app_version || "");
  const versionCue = $("#canvas-build-label");
  if (build && versionCue) {
    const candidate = /\+candidate\.(\d+)$/.exec(build);
    const label = candidate ? "Candidate " + candidate[1] : (config.release_stage === "preliminary_v1_candidate" ? build + " · RC" : config.release_stage === "offline_v1" ? build + " · Offline" : build);
    const mode = config.preview ? "Demo" : "Normal";
    versionCue.textContent = label;
    versionCue.dataset.canvasBuild = build;
    versionCue.title = build + " · " + mode;
    versionCue.hidden = false;
    state.canvasTabTitle = "PUMA Canvas · " + label + " · " + mode;
    syncDirtyIndicator();
  }
  state.apps = config.action_apps || {};
  setAppPackages(state.apps);
  state.stateModels = config.state_models || {};
  state.appIds = Object.keys(state.apps).sort((a, b) => inventoryAppName(state.apps[a]).localeCompare(inventoryAppName(state.apps[b])));
  state.devices = config.devices || [];
  state.personas = config.personas || [];
  ensureInventorySelection();
}

function revealCatalogue() {
  const body = $("#inv-catalogue");
  if (body) body.hidden = false;
  const status = $("#inv-catalogue-status");
  if (status) status.hidden = true;
  $("#inv-actions-pane")?.setAttribute("aria-busy", "false");
}

function personaForDevice(dev) {
  if (!dev) return null;
  const pid = dev.profile?.persona_id || dev.persona_id || "";
  if (pid) {
    const found = (state.personas || []).find((p) => p.id === pid);
    if (found) return found;
  }
  return (state.personas || []).find((p) => p.default_device_id === dev.id) || null;
}

function appFriendlyNameByPackage(pkg) {
  if (!pkg) return "";
  for (const aid of state.appIds) {
    const a = state.apps[aid];
    if (a?.package === pkg) return inventoryAppName(a);
  }
  return pkg;
}

function appIdByPackage(pkg) {
  if (!pkg) return "";
  for (const aid of state.appIds) {
    if (state.apps[aid]?.package === pkg) return aid;
  }
  return "";
}

function isVirtualOrEmulatorDevice(d) {
  if (!d || typeof d !== "object") return false;
  const env = String(d.device_environment || d.environment_kind || "").trim().toLowerCase();
  const recKind = String(d.recorded_device_kind || "").trim().toLowerCase();
  const serial = String(d.serial || "").trim().toLowerCase();
  return env === "virtual" || recKind === "emulator" || /^emulator-\d{4,5}$/.test(serial) || serial.startsWith("emulator-");
}

function insertEditableActionsFromContent(actionSpecs, meta = {}) {
  const list = Array.isArray(actionSpecs) ? actionSpecs : [];
  if (!list.length) return;
  if (guardMatchingRunOverlayEdit("insert actions")) return;
  if (!state.scenario) return;
  if (!Array.isArray(state.scenario.nodes)) state.scenario.nodes = [];
  if (!Array.isArray(state.scenario.edges)) state.scenario.edges = [];

  snapshotHistory();

  const origin = String(meta.content_origin || list[0]?.content_origin || "user_supplied").trim().toLowerCase();
  const existingNodes = state.scenario.nodes;
  let baseX = 120;
  let baseY = 140;
  if (existingNodes.length) {
    baseX = Math.max(...existingNodes.map((n) => Number(n.x || 0))) + 340;
    baseY = Number(existingNodes[0]?.y || 140);
  }
  const createdIds = [];
  let prevId = "";
  list.forEach((spec, idx) => {
    const appId = String(spec?.app_id || "").trim();
    const actionId = String(spec?.action_id || "").trim();
    const app = appId ? state.apps?.[appId] : null;
    const matchedAction = app?.actions?.find((a) => a.id === actionId) || null;
    const useManual = !matchedAction && Boolean(spec?.as_manual_if_unsupported !== false);
    if (!matchedAction && !useManual) return;

    const nid = "n-" + Math.random().toString(36).slice(2, 8) + idx.toString(36);
    const isManual = !matchedAction;
    const inputs = {};
    if (isManual) {
      inputs.application = app?.name || appId || "Imported item";
      inputs.activity = String(spec?.label || `${appId || "item"}.${actionId || "review"}`).slice(0, 140);
      const rawInputs = spec?.inputs && typeof spec.inputs === "object" ? spec.inputs : {};
      const detailParts = Object.entries(rawInputs)
        .filter(([, v]) => v !== undefined && v !== null && String(v).trim() !== "")
        .map(([k, v]) => `${k}: ${String(v).slice(0, 120)}`);
      if (detailParts.length) inputs.details = detailParts.join("; ");
    } else if (spec?.inputs && typeof spec.inputs === "object") {
      Object.assign(inputs, spec.inputs);
    }

    const node = {
      id: nid,
      kind: "action",
      app_id: isManual ? "" : appId,
      action_id: isManual ? "manual_checkpoint" : actionId,
      label: isManual ? String(spec?.label || "Review imported item") : (matchedAction.label || spec?.label || actionId),
      device_id: isManual ? "" : (state.defaultDeviceId || ""),
      target_device_id: "",
      x: Math.round(baseX + idx * 320),
      y: Math.round(baseY),
      inputs,
      session_inputs: {},
      overrides: [],
      timing: { delay_before_ms: state.scenario.defaults?.delay_before_ms ?? 0, timeout_s: state.scenario.defaults?.timeout_s ?? 120 },
      preconditions: { require_app_version: state.scenario.defaults?.require_app_version ?? true, require_logged_in: false },
      assertions: { check: "manual", target: "", expected: "" },
      retry: { max_attempts: state.scenario.defaults?.max_attempts ?? 1, backoff_ms: state.scenario.defaults?.backoff_ms ?? 500 },
      repeat: { count: 1, delay_ms: 0 },
      on_failure: state.scenario.defaults?.on_failure || "stop",
      ground_truth: { capture_screenshot: state.scenario.defaults?.capture_screenshot ?? true, record_gtl: state.scenario.defaults?.record_gtl ?? true, tag: "" },
      advanced: {
        content_origin: origin,
        ...(spec?.source_item_id ? { source_item_id: String(spec.source_item_id) } : {}),
      },
    };
    state.scenario.nodes.push(node);
    if (prevId) {
      state.scenario.edges.push({
        id: "e-" + Math.random().toString(36).slice(2, 7) + idx.toString(36),
        from: prevId,
        to: nid,
        condition: "always",
      });
    }
    prevId = nid;
    createdIds.push(nid);
  });

  if (!createdIds.length) {
    state.undoStack.pop();
    toast("No compatible actions were added to the Canvas plan.", true);
    return;
  }

  state.selectedNodes = new Set(createdIds);
  state.selectedEdgeId = "";
  renderCanvas();
  fitPlan();
  scheduleValidation(40);
  void refreshNextCompat();
  const originLabel = origin === "generated" ? "Generated" : "User-supplied";
  const noun = createdIds.length === 1 ? "editable action" : "editable actions";
  toast(`Added ${createdIds.length} ${noun} (${originLabel}). Press Ctrl+Z to undo.`);
}

async function refreshDevicesAndReconciliations() {
  try {
    const [devs, personas, recs] = await Promise.all([
      api("devices"),
      api("personas").catch(() => state.personas || []),
      api("reconciliations?status=pending").catch(() => []),
    ]);
    state.devices = Array.isArray(devs) ? devs : [];
    state.personas = Array.isArray(personas) ? personas : [];
    state.pendingReconciliations = Array.isArray(recs) ? recs : [];
    const onlinePhysicalCount = state.devices.filter((d) =>
      d.state === "device" && !d.is_synthetic && d.recorded_device_kind !== "synthetic" && !isVirtualOrEmulatorDevice(d)
    ).length;
    if (prevOnlinePhysicalCount !== null) {
      if (onlinePhysicalCount > prevOnlinePhysicalCount) playSound("devices", "connected");
      else if (onlinePhysicalCount < prevOnlinePhysicalCount) playSound("devices", "disconnected");
    }
    prevOnlinePhysicalCount = onlinePhysicalCount;
    invalidateWorkspaceCaches();
    renderDeviceControl();
    renderCanvas();
  } catch (err) {
    toast(err.message, true);
  }
}

function renderReconcileBannerHtml(recs, scopePrefix = "pop") {
  if (!recs || !recs.length) return "";
  const devOptions = (rec) => {
    const matchedIds = new Set(rec.matched_device_ids || []);
    const matched = (rec.matched_devices || []).map((m) =>
      `<option value="${esc(m.id)}">${esc(phoneDisplayName(m, state.devices))} (matched · ${esc(m.model || m.serial || m.id)})</option>`
    );
    const others = (state.devices || []).filter((d) => !matchedIds.has(d.id)).map((d) =>
      `<option value="${esc(d.id)}">${esc(phoneDisplayName(d, state.devices))} (${esc(d.model || d.serial || d.id)})</option>`
    );
    return matched.concat(others).join("") || `<option value="">No existing profiles</option>`;
  };
  return `<div><strong>Match connected phone (${recs.length})</strong> — link this phone to a saved profile or register it as new.</div>` +
    recs.map((rec) => {
      const hasMatches = (rec.matched_devices || []).length > 0 || (state.devices || []).length > 0;
      const defaultAlias = [rec.candidate_props?.manufacturer, rec.candidate_model || rec.candidate_serial].filter(Boolean).join(" ") || "New device";
      return `<div class="ic-reconcile-item" data-rec-item="${esc(rec.id)}">` +
        `<div><strong>${esc(rec.candidate_model || "Discovered device")}</strong> · <code>${esc(rec.candidate_serial)}</code>${rec.candidate_transport ? ` · ${esc(rec.candidate_transport)}` : ""}</div>` +
        `<div class="ic-reconcile-controls">` +
          (hasMatches
            ? `<select id="${scopePrefix}-rec-sel-${esc(rec.id)}" aria-label="Target existing device profile">${devOptions(rec)}</select>` +
              `<button type="button" class="ic-btn-xs ic-btn-primary-xs" data-rec-associate="${esc(rec.id)}" data-rec-scope="${esc(scopePrefix)}">Associate with existing profile</button>`
            : "") +
          `<input id="${scopePrefix}-rec-alias-${esc(rec.id)}" type="text" value="${esc(defaultAlias)}" placeholder="New device alias" aria-label="New device friendly name">` +
          `<button type="button" class="ic-btn-xs" data-rec-new="${esc(rec.id)}" data-rec-scope="${esc(scopePrefix)}">Register as new device</button>` +
        `</div>` +
      `</div>`;
    }).join("");
}

function renderDeviceControl() {
  const active = deviceById(state.defaultDeviceId) || null;
  // The first discovered row is not a default selected by the practitioner.
  const onlineCount = state.devices.filter((d) => d.state === "device").length;
  const orderedDeviceIds = state.devices.map((d) => d.id);
  const pendingRecs = state.pendingReconciliations || [];
  const activeOnline = active ? active.state === "device" : false;
  const pillEl = $("#device-pill");
  const dotEl = $("#active-device-dot");
  if (pillEl) {
    pillEl.classList.toggle("is-disconnected", onlineCount === 0);
    pillEl.classList.toggle("is-connected", onlineCount >= 1);
  }
  if (dotEl) {
    dotEl.classList.toggle("is-disconnected", onlineCount === 0);
    dotEl.classList.toggle("is-connected", onlineCount >= 1);
    if (pendingRecs.length) {
      dotEl.style.backgroundColor = "var(--puma-warn-graphic)";
    } else {
      dotEl.style.backgroundColor = "";
    }
  }
  const synthetic = state.config?.rehearsal_available;
  $("#active-device-label").textContent = !active ? (state.devices.length ? "Choose phone" : "No phone")
    : synthetic ? phoneDisplayName(active, state.devices).replace("Synthetic Handset ", "Fixture ")
    : (activeOnline ? phoneDisplayName(active, state.devices) : `${phoneDisplayName(active, state.devices)} (offline)`);
  $("#device-pill").title = active
    ? `${phoneDisplayName(active, state.devices)} · default for new steps · ${activeOnline ? "online" : (active.state || "offline")} (${onlineCount} connected)`
    : "No default phone selected";
  $("#device-count-badge").textContent = pendingRecs.length
    ? `${onlineCount} connected · ${pendingRecs.length} to review`
    : `${onlineCount} connected`;

  if (synthetic) $("#device-count-badge").textContent = "";

  const recBanner = $("#device-reconcile-banner");
  if (recBanner) {
    if (pendingRecs.length) {
      recBanner.innerHTML = renderReconcileBannerHtml(pendingRecs, "pop");
      recBanner.hidden = false;
    } else {
      recBanner.hidden = true;
      recBanner.innerHTML = "";
    }
  }

  const listEl = $("#device-list");
  if (!listEl) return;
  const focused = listEl.contains(document.activeElement) ? document.activeElement : null;
  if (!state.devices.length) {
    listEl.innerHTML = `<div class="ic-muted" style="padding:8px;">No phones registered. Find a connected phone, register an offline phone, or close Phones and keep planning.</div>`;
    if (focused) $("#discover-btn")?.focus({ preventScroll: true });
    return;
  }

  const focusedPick = focused?.dataset.pickDevice;
  const focusedConfigure = focused?.dataset.configureDevice;
  listEl.innerHTML = state.devices.map((d) => {
    const isOnline = d.state === "device";
    const isNewly = d.state === "newly_discovered";
    const isSynthetic = Boolean(d.is_synthetic || d.transport === "Simulated fixture");
    const needsAssoc = !isSynthetic && pendingRecs.some((r) =>
      (r.matched_device_ids || []).includes(d.id) || (d.serial && r.candidate_serial === d.serial)
    );
    const platStr = d.platform === "ios"
      ? `iOS ${d.os_version || ""}`.trim()
      : (d.android || d.os_version ? `Android ${d.android || d.os_version}` : "Android");
    const hwLine = [d.manufacturer, d.model].filter(Boolean).join(" ") || (isSynthetic ? "Simulated handset" : "Registered handset");
    const connBadge = needsAssoc
      ? `<span class="ic-dev-badge ic-dev-badge-warn">Needs association</span>`
      : isSynthetic
        ? `<span class="ic-dev-badge ic-dev-badge-persona">Simulated fixture${isOnline ? " · Ready" : " · Offline"}</span>`
        : isNewly
          ? `<span class="ic-dev-badge ic-dev-badge-warn">Newly discovered</span>`
          : isOnline
            ? `<span class="ic-dev-badge ic-dev-badge-online">Connected · ${esc(isVirtualOrEmulatorDevice(d) ? "Virtual (Emulator)" : d.transport || "Transport not recorded")}</span>`
            : `<span class="ic-dev-badge ic-dev-badge-offline">Offline · ${d.last_seen ? `Last seen ${esc(formatShortTimestamp(d.last_seen))}` : "Never connected"} · unavailable for execution</span>`;
    const persona = personaForDevice(d);
    const personaBadge = persona
      ? `<span class="ic-dev-badge ic-dev-badge-persona">Persona: ${esc(persona.name)}</span>`
      : `<span class="ic-dev-badge">No persona</span>`;
    const comp = d.profile_completeness || (d.profile_configured ? "ready" : "unconfigured");
    const needsConfiguration = comp === "unconfigured";
    const compLabel = d.profile_completeness_label || (comp === "ready" ? "Profile ready" : comp === "basic" ? "Basic profile" : "Unconfigured");
    const cfgCls = comp === "ready" ? "ic-dev-badge-ok" : comp === "basic" ? "" : "ic-dev-badge-warn";
    const cfgBadge = `<span class="ic-dev-badge ${cfgCls}">${esc(compLabel)}</span>`;
    const isActive = d.id === state.defaultDeviceId;

    return `<div class="ic-dev-row${isActive ? " ic-dev-row-active" : ""}${!isOnline ? " ic-dev-row-offline" : ""}">` +
      `<button type="button" class="ic-dev-row-select" data-pick-device="${esc(d.id)}" aria-pressed="${isActive}" title="Set ${esc(phoneDisplayName(d, state.devices))} as the default phone for new steps">` +
        `<div class="ic-dev-row-top">` +
          `<span class="ic-dot" style="background-color:${esc(phoneSpectrumColor(d.id, orderedDeviceIds))}"></span>` +
          `<span class="ic-dev-row-name">${esc(phoneDisplayName(d, state.devices))}</span>` +
          (isActive ? `<span class="ic-phone-default-badge">Default</span>` : "") +
        `</div>` +
        `<div class="ic-dev-row-sub"><span>${esc(hwLine)}</span><span>·</span><span style="display:inline-flex;align-items:center;gap:4px;">${platformLogo(d.platform || "android", 12)}<span>${esc(platStr)}</span></span></div>` +
        `<div class="ic-dev-row-badges">${connBadge}${personaBadge}${cfgBadge}</div>` +
      `</button>` +
      `<div class="ic-dev-row-actions">` +
        `<button type="button" class="ic-btn-xs${needsConfiguration ? " ic-phone-config-recommended" : ""}" data-configure-device="${esc(d.id)}" aria-label="${needsConfiguration ? "Configure (recommended):" : "Edit profile:"} ${esc(phoneDisplayName(d, state.devices))}">${needsConfiguration ? "Configure (recommended)" : "Edit profile"}</button>` +
      `</div>` +
    `</div>`;
  }).join("");
  if (focusedPick || focusedConfigure) {
    const id = CSS.escape(focusedPick || focusedConfigure);
    const selector = focusedPick ? `[data-pick-device="${id}"]` : `[data-configure-device="${id}"]`;
    (listEl.querySelector(selector) || $("#device-popover-close"))?.focus({ preventScroll: true });
  }
}

let devModal = {
  mode: "device",
  deviceId: "",
  returnDeviceId: "",
  returnToTab: "",
  epochId: "",
  tab: "overview",
  workspace: null,
  personas: [],
  dirty: false,
  confirmDiscard: false,
  pendingAction: null,
  pendingDelete: null,
  conflictError: "",
  conflictCurrent: null,
  appFilter: "all",
  appSearch: "",
  showSystemPackages: false,
  recipAppFilter: "all",
  recipSearch: "",
  showAddAccountForm: false,
  showQuickRecipAccount: false,
  editingAccountId: "",
  editingPersonaId: "",
  personaHandlesDraft: [],
  draftOverview: null,
  draftDefaults: null,
  initialOverviewJson: "",
  initialDefaultsJson: "",
  defaultsTouched: false,
  loadGeneration: 0,
};

function seedDevModalDrafts(ws) {
  const ov = ws?.overview?.manual || {};
  const dev = ws?.device || {};
  const defVals = ws?.defaults?.values || {};
  const ip = defVals.interruption_policy || {};
  devModal.draftOverview = {
    alias: ov.friendly_name ?? dev.alias ?? "",
    purpose: ov.purpose ?? "",
    persona_id: ov.persona_id ?? "",
    category: dev.category ?? "Research phone",
    custodian: ov.custodian ?? "",
    location: ov.location ?? "",
    asset_tag: ov.asset_tag ?? dev.asset_tag ?? "",
    notes: ov.notes ?? dev.notes ?? "",
  };
  devModal.draftDefaults = {
    timeout_s: Number(defVals.timeout_s ?? 120),
    capture_screenshot: defVals.capture_screenshot !== false,
    record_gtl: defVals.record_gtl !== false,
    require_app_version: defVals.require_app_version !== false,
    on_failure: String(defVals.on_failure || "stop"),
    interruption_policy: {
      default_app: ip.default_app || "dismiss",
      notifications: ip.notifications || "dismiss",
      permissions: ip.permissions || "stop",
      whats_new: ip.whats_new || "dismiss",
      onboarding: ip.onboarding || "dismiss",
      updates: ip.updates || "dismiss",
      session: ip.session || "stop",
    },
  };
  devModal.initialOverviewJson = JSON.stringify(devModal.draftOverview);
  devModal.initialDefaultsJson = JSON.stringify(devModal.draftDefaults);
  devModal.dirty = false;
  devModal.defaultsTouched = false;
  devModal.confirmDiscard = false;
  devModal.pendingAction = null;
  devModal.pendingDelete = null;
  devModal.conflictError = "";
  devModal.conflictCurrent = null;
}

function recomputeDevModalDirty() {
  const ovDirty = Boolean(devModal.draftOverview) && JSON.stringify(devModal.draftOverview) !== devModal.initialOverviewJson;
  const defDirty = Boolean(devModal.draftDefaults) && JSON.stringify(devModal.draftDefaults) !== devModal.initialDefaultsJson;
  devModal.defaultsTouched = defDirty;
  devModal.dirty = ovDirty || defDirty;
  if (!devModal.dirty) devModal.confirmDiscard = false;
  const pill = $("#dev-modal-dirty-pill");
  if (pill) pill.hidden = !devModal.dirty;
  const saveBtn = $("#dev-save-profile-btn");
  if (saveBtn) saveBtn.disabled = !devModal.dirty;
  const footNote = $("#dev-modal-foot-note");
  if (footNote && devModal.workspace) {
    if (devModal.dirty) {
      footNote.textContent = "Overview & defaults have unsaved changes";
    } else if (devModal.workspace.is_historical_epoch) {
      footNote.textContent = "Viewing historical profile period · Accounts & recipients save immediately";
    } else {
      footNote.textContent = "Accounts & recipients save immediately · Overview & defaults saved";
    }
  }
}

function markDevModalDirty() {
  recomputeDevModalDirty();
}

async function openDeviceConfigModal(deviceId, initialTab = "overview", epochId = "") {
  if (!deviceId) return;
  closePopovers();
  if ($("#aux-dialog")?.open) $("#aux-dialog").close();
  devModal.mode = "device";
  devModal.workspace = null;
  devModal.dirty = false;
  devModal.confirmDiscard = false;
  devModal.deviceId = deviceId;
  devModal.tab = initialTab || "overview";
  devModal.epochId = epochId || "";
  devModal.returnToTab = "";
  devModal.showAddAccountForm = false;
  devModal.showQuickRecipAccount = false;
  devModal.editingAccountId = "";
  devModal.pendingAction = null;
  devModal.pendingDelete = null;
  const dlg = $("#device-config-modal");
  const shell = $("#dev-modal-shell");
  if (!dlg || !shell) return;
  showDeviceProfilePending(shell);
  if (!dlg.open) dlg.showModal();
  await reloadDeviceModalWorkspace({ preserveDirty: false });
}

async function openPersonasManagerModal(returnDeviceId = "", startCreate = false) {
  closePopovers();
  if ($("#aux-dialog")?.open) $("#aux-dialog").close();
  devModal.loadGeneration++;
  devModal.mode = "personas";
  devModal.returnDeviceId = returnDeviceId || "";
  devModal.editingPersonaId = "";
  devModal.dirty = false;
  devModal.confirmDiscard = false;
  devModal.conflictError = "";
  const dlg = $("#device-config-modal");
  const shell = $("#dev-modal-shell");
  if (!dlg || !shell) return;
  if (!dlg.open) dlg.showModal();
  try {
    const [personas, devs] = await Promise.all([
      api("personas"),
      api("devices").catch(() => state.devices),
    ]);
    devModal.personas = Array.isArray(personas) ? personas : [];
    state.personas = devModal.personas;
    if (Array.isArray(devs)) state.devices = devs;
    devModal.personaHandlesDraft = startCreate
      ? [{ pkg: "", login_identifier: "", display_name: "" }]
      : [];
    renderDeviceConfigModal();
    if (startCreate) $("#per-form-name")?.focus();
  } catch (err) {
    toast(err.message, true);
  }
}

async function refreshLinkedRecipientChoices() {
  const sel = $("#recip-peer-account");
  const form = $("#dev-recip-form");
  const pkg = $("#recip-app-pkg")?.value || "";
  if (!sel || !form || !pkg) return;
  const none = "No linked account";
  sel.replaceChildren(new Option(none, ""));
  sel.disabled = true;
  const note = $("#recip-peer-help");
  if (note) note.textContent = "Looking up confirmed test accounts…";
  try {
    const peers = await api(`accounts?recipient_app=${encodeURIComponent(pkg)}&exclude_device=${encodeURIComponent(devModal.deviceId)}`);
    if (!sel.isConnected || $("#recip-app-pkg")?.value !== pkg) return;
    for (const peer of peers) {
      const opt = new Option(`${peer.display_name || "Account"} · ${peer.alias || "Test phone"} (${peer.login_identifier || peer.id})`, peer.id);
      opt.dataset.phoneId = peer.device_id;
      sel.add(opt);
    }
    if (note) note.textContent = peers.length ? "Choose the matching account on the other phone. Use the name shown in the sender’s app." : "No other confirmed account for this app. You can still save an unlinked contact.";
  } catch (_) {
    if (note && note.isConnected) note.textContent = "Other accounts could not be loaded. No link will be saved.";
  } finally {
    if (sel.isConnected && $("#recip-app-pkg")?.value === pkg) sel.disabled = false;
  }
}

function attemptCloseDeviceModal() {
  const dlg = $("#device-config-modal");
  if (!dlg?.open) return;
  if (devModal.mode === "device" && devModal.dirty) {
    devModal.confirmDiscard = true;
    devModal.pendingAction = null;
    renderDeviceConfigModal();
    return;
  }
  devModal.dirty = false;
  devModal.confirmDiscard = false;
  devModal.pendingAction = null;
  devModal.pendingDelete = null;
  dlg.close();
}

async function saveDeviceModalProfile(closeAfter = false) {
  const ws = devModal.workspace;
  if (!ws || !devModal.deviceId) return false;
  const ov = devModal.draftOverview || {};
  const df = devModal.draftDefaults || {};
  const payload = {
    expected_version: ws.profile_revision,
    epoch_id: ws.selected_epoch_id || ws.active_epoch_id || "",
    alias: String(ov.alias || "").trim(),
    purpose: String(ov.purpose || "").trim(),
    persona_id: String(ov.persona_id || "").trim(),
    category: String(ov.category || "").trim(),
    custodian: String(ov.custodian || "").trim(),
    location: String(ov.location || "").trim(),
    asset_tag: String(ov.asset_tag || "").trim(),
    notes: String(ov.notes || "").trim(),
  };
  if (devModal.defaultsTouched) {
    payload.defaults = df;
  }
  try {
    const updated = await api(`devices/${encodeURIComponent(devModal.deviceId)}/update`, payload);
    devModal.workspace = updated;
    devModal.personas = updated.personas || devModal.personas;
    seedDevModalDrafts(updated);
    await refreshDevicesAndReconciliations();
    scheduleValidation(20);
    playSound("interface", "save");
    toast(`Saved profile for '${updated.device?.alias || devModal.deviceId}' (rev ${updated.profile_revision}).`);
    if (closeAfter) {
      $("#device-config-modal")?.close();
    } else {
      renderDeviceConfigModal();
    }
    return true;
  } catch (err) {
    if (err.status === 409) {
      devModal.conflictError = err.message;
      devModal.conflictCurrent = err.current || null;
      renderDeviceConfigModal();
    } else {
      toast(err.message, true);
    }
    return false;
  }
}

const renderDeviceConfigModal = createDeviceWorkspace({
  $, state, devModal, RECIPIENT_FIELDS, appFriendlyNameByPackage, appIdByPackage,
  formatShortTimestamp, inventoryAppName, renderReconcileBannerHtml,
});

const { showDeviceProfilePending, reloadDeviceModalWorkspace } = createPhoneProfileLoader({
  $, state, devModal, api, seedDevModalDrafts, renderDeviceConfigModal,
  recomputeDevModalDirty, refreshLinkedRecipientChoices
});

const { resolveReconciliationFromUi, bindDeviceConfigModal } = createDeviceWorkspaceActions({
  $, state, devModal, api, attemptCloseDeviceModal, markDevModalDirty, openDeviceConfigModal,
  openPersonasManagerModal, playSound, recomputeDevModalDirty, refreshDevicesAndReconciliations,
  refreshLinkedRecipientChoices, reloadDeviceModalWorkspace, renderDeviceConfigModal,
  saveDeviceModalProfile, scheduleValidation, seedDevModalDrafts, toast,
});

const { switchInventoryTab, renderBookOptionsHtml, canonicalFieldNumber, renderBlueprintInventory, renderInventory } = createActionCatalogue({
  $, $$, state, actionOrigin, appPlatformOf, inventoryAppName, matchesOrigin, originBadge,
  deferInventoryRender: () => {
    if (pointerState.inventoryGestureActive) return true;
    if (pointerState.inventoryPressId === null) return false;
    pointerState.inventoryRenderDeferred = true;
    return true;
  },
  revealCatalogue, scenarioDirtyFingerprint,
});

const { detectScenarioTargetMix, renderRunModeControl, syncStopButtonVisibility, renderStatusIndicators,
    stepObservedState, renderTestStepper, renderSuggestionBar } = createRunStatus({
  $, $$, state, deviceById, formatExecDuration, isRunHistoricalAgainstCanvas: (...args) => isRunHistoricalAgainstCanvas(...args),
  readDispatchPending: () => dispatchState.pending,
});

const { refreshNextCompat, spawnBlueprintNode, toggleBlueprintExpanded, expandAllBlueprints,
    insertSuggestedIntermediate, spawnActionNode, spawnControlNode } = createPlanAuthoring({
  state, api, guardMatchingRunOverlayEdit, playSound, renderCanvas: () => renderCanvas(), renderInventory, renderSuggestionBar: () => renderSuggestionBar(),
  scenarioDirtyFingerprint, scheduleValidation, snapshotHistory, toast, validateCurrentScenario,
});

function onOpenStepInJournal({ runId, stepId, nodeRunId, focusTab } = {}) {
  const resolvedRunId = runId || state.activeRun?.id || state.lastRunId || state.activeRunId || "";
  openWorkspaceMode("journal", {
    tab: "timeline",
    runId: resolvedRunId,
    stepId: stepId || "",
    nodeRunId: nodeRunId || "",
    focusInspectorTab: focusTab || "",
  });
}

const { execBadgeIconSvg, parseActionRepetition, bpEntryRepIndex, deriveExecNodeBadge, derivePractitionerReviewSummary,
    computeRunElapsedText, runDeviceAliasesText, isRunHistoricalAgainstCanvas, humanNodeLabelFromRun,
    positionRunOverlayPill, dismissExecutionOverlay, renderRunOverlayPill, closeExecNodePopover, positionExecNodePopover,
    dismissLongRunPrompt, isLongRunPromptDismissed, reopenLongRunPrompt } = createRunOverlay({
  $, $$, state, deviceById, formatExecDuration, isScenarioDirty, playSound, renderCanvas: () => renderCanvas(),
  syncStopButtonVisibility: () => syncStopButtonVisibility(),
  onOpenStepInJournal,
});

const { collectNodeEvidence, renderEvidenceBarHtml, showEvidencePreview, renderTimingGridHtml,
    buildConciseDiagnosticText, copyDiagnosticSummary, renderConfigSnapshotHtml, renderStepReviewFormHtml,
    submitStepReview, execToneClassForBadge, openExecNodePopover,
    openExecStepContextMenu, closeExecStepContextMenu } = createExecutionDiagnostics({
  $, $$, state, api, captureDownloadUrl, closeExecNodePopover, closePopovers, deriveExecNodeBadge,
  derivePractitionerReviewSummary, deviceById, formatPractitionerTimestamp, formatTimestampSource,
  formatTimingOrNotRecorded, getStoredReviewer, openExecutionInspector: (...args) => openExecutionInspector(...args),
  playSound, positionExecNodePopover,
  refreshRecording: () => refreshRecording(), refreshRunsSummaryBadge: () => refreshRunsSummaryBadge(), renderCanvas: () => renderCanvas(),
  safeCaptureUrl, setStoredReviewer, toast,
  validateCurrentScenario,
  onOpenStepInJournal,
});

const { effectiveNodeDensity, rememberView, restoreView, fitPlan, zoomAround, zoomAtCentre, applyCamera, renderPlanProjection, renderCanvas, resetPlanProjection, setPlanProjection, planProjectionActive } = createGraphRenderer({
  $, $$, state, bpEntryRepIndex, deriveExecNodeBadge, deviceById, execBadgeIconSvg, formatExecDuration,
  formatMagicVarInfo: (...args) => formatMagicVarInfo(...args), inventoryAppName, isRunHistoricalAgainstCanvas, isScenarioDirty, parseActionRepetition,
  positionExecNodePopover, renderRunOverlayPill, renderStatusIndicators, syncDirtyIndicator,
  readSnapTarget: () => pointerState.snapTarget, readWire: () => pointerState.wireTemp,
  isLongRunPromptDismissed, getTrackControl,
});

const { isNodeCardDirty, syncNodeCardDirtyIndicator, captureNodeCardCleanSnapshot, closeNodeCard,
  requestCloseNodeCard, revealEditedNode, positionInspectorPopover, setInventoryOpen,
  autosizeTokenInput, describeFieldSource, formatMagicVarInfo, syncMagicVarDisplay, openVariablePicker } = createNodeDraftControls({ $, state, RECIPIENT_FIELDS, applyCamera, deviceById });

const { refreshBlueprintLibrary, openSaveBlueprintModal, openBookModal, openInspectBlueprintModal,
    openTrialQueues, openExportBlueprintModal, openImportBlueprintModal, openBlueprintDiffModal } = createBlueprintLibrary({
  $, $$, state, api, closeNodeCard, confirmOverwriteCollision, deviceById, guardMatchingRunOverlayEdit, playSound,
  renderBookOptionsHtml, renderCanvas, renderInventory, scheduleValidation, screenToCanvas,
  snapshotHistory, spawnBlueprintNode, switchInventoryTab, lanePlacementView, placePhoneLaneItem, toast,
});

const openManualActivity = createManualActivity({
  $, state, api, closePopovers, closeNodeCard, isScenarioDirty, guardMatchingRunOverlayEdit,
  snapshotHistory, renderCanvas, scheduleValidation, renderRecorderPanel: () => renderRecorderPanel(),
});

const { getBlueprintParamMeta, _clonePreservedValue, openNodeConfig, openOverridePicker,
    openInheritedSettingsModal, openCardMoreMenu } = createNodeEditor({
  $, $$, state, api, IDENTITY_SESSION_FIELDS, RECIPIENT_FIELDS, actionOrigin, autosizeTokenInput,
  captureNodeCardCleanSnapshot, closeNodeCard, closePopovers, deleteSelected, describeFieldSource,
  deviceById, formatMagicVarInfo, inventoryAppName, isNodeCardDirty, openDefaultsModal: (...args) => openDefaultsModal(...args),
  openExportBlueprintModal, openManualActivity, originBadge, positionInspectorPopover, requestCloseNodeCard,
  renderCanvas, revealEditedNode, scheduleValidation, syncMagicVarDisplay, syncNodeCardDirtyIndicator,
});

function autoArrange() {
  if (guardMatchingRunOverlayEdit("rearrange nodes")) return;
  const nodes = state.scenario.nodes;
  if (!nodes.length) return;
  snapshotHistory();
  const density = typeof effectiveNodeDensity === "function" ? effectiveNodeDensity() : "detailed";
  const vGap = density === "technical" ? 56 : (density === "compact" ? 32 : 42);
  const hGap = density === "technical" ? 84 : 68;
  const measureNode = (n) => {
    const el = $(`.ic-node[data-node-id="${CSS.escape(n.id)}"]`);
    const fallbackW = n.kind === "blueprint"
      ? (n.blueprint?.expanded ? (density === "technical" ? 360 : 310) : 250)
      : (density === "technical" ? 280 : 200);
    const fallbackH = n.kind === "blueprint"
      ? (n.blueprint?.expanded ? (density === "technical" ? 280 : 220) : (density === "technical" ? 156 : 112))
      : (density === "technical" ? 176 : 96);
    return { w: el?.offsetWidth || fallbackW, h: el?.offsetHeight || fallbackH };
  };
  const nodePhones = (n) => n.kind === "blueprint"
    ? [...new Set(Object.values(n.blueprint?.role_bindings || {}).filter(Boolean))]
    : [...new Set([n.device_id, n.target_device_id].filter(Boolean))];
  const seq = computePlanSequence(nodes, state.scenario.edges, null, nodePhones);
  const distinctPhones = [...new Set(nodes.flatMap(nodePhones))];
  if (distinctPhones.length >= 2) {
    // Multi-phone DaVinci-style layout: Phone rows (y) × Topological Stage columns (x).
    const rowKeys = [...distinctPhones];
    if (nodes.some((n) => !nodePhones(n).length)) rowKeys.push("__unassigned__");
    const colWidths = new Map();
    const rowHeights = new Map();
    const cellStack = new Map();
    for (const n of seq.orderedNodes) {
      const col = seq.byNode[n.id]?.stageIndex ?? 0;
      const pid = nodePhones(n)[0] || "__unassigned__";
      const { w, h } = measureNode(n);
      const cellKey = `${pid}::${col}`;
      if (!cellStack.has(cellKey)) cellStack.set(cellKey, []);
      cellStack.get(cellKey).push({ n, w, h });
      colWidths.set(col, Math.max(colWidths.get(col) || (density === "technical" ? 280 : 220), w));
    }
    for (const [cellKey, items] of cellStack.entries()) {
      const pid = cellKey.split("::")[0];
      const totalH = items.reduce((acc, it) => acc + it.h, 0) + Math.max(0, items.length - 1) * 18;
      rowHeights.set(pid, Math.max(rowHeights.get(pid) || 120, totalH));
    }
    const stageCount = Math.max(1, seq.stages.length);
    const colX = new Map();
    let curX = 90;
    for (let c = 0; c < stageCount; c++) {
      colX.set(c, curX);
      curX += (colWidths.get(c) || (density === "technical" ? 280 : 220)) + hGap;
    }
    let curY = 130;
    for (const pid of rowKeys) {
      for (let c = 0; c < stageCount; c++) {
        const items = cellStack.get(`${pid}::${c}`) || [];
        let stackY = curY;
        for (const it of items) {
          it.n.x = colX.get(c);
          it.n.y = stackY;
          stackY += it.h + 18;
        }
      }
      curY += (rowHeights.get(pid) || 120) + vGap;
    }
    renderCanvas();
    return;
  }
  const cols = new Map();
  for (const n of seq.orderedNodes) {
    const col = seq.byNode[n.id]?.stageIndex ?? 0;
    if (!cols.has(col)) cols.set(col, []);
    cols.get(col).push(n);
  }
  let curX = 90;
  for (const c of Array.from(cols.keys()).sort((a, b) => a - b)) {
    let maxW = density === "technical" ? 280 : 210;
    let curY = 130;
    for (const n of cols.get(c)) {
      const { w, h } = measureNode(n);
      maxW = Math.max(maxW, w);
      n.x = curX;
      n.y = curY;
      curY += h + vGap;
    }
    curX += maxW + hGap;
  }
  renderCanvas();
}

function pumaConfirmDialog({
  title = "Confirm action",
  message = "",
  details = null,
  files = null,
  warnings = null,
  confirmLabel = "Confirm",
  cancelLabel = "Cancel",
  destructive = false,
} = {}) {
  injectTransientUiStyles();
  const returnFocus = document.activeElement;
  const dlg = document.createElement("dialog");
  const uid = `puma-confirm-${Date.now()}-${Math.floor(Math.random() * 10000)}`;
  dlg.className = "puma-dialog puma-confirm-dialog";
  dlg.setAttribute("role", destructive ? "alertdialog" : "dialog");
  dlg.setAttribute("aria-modal", "true");
  dlg.setAttribute("aria-labelledby", `${uid}-title`);
  if (message) dlg.setAttribute("aria-describedby", `${uid}-msg`);

  const detailRows = Array.isArray(details)
    ? details.filter((d) => d && d.label && d.value !== undefined && d.value !== null && String(d.value).trim() !== "")
    : [];
  const fileItems = Array.isArray(files) ? files.map((f) => String(f || "").trim()).filter(Boolean) : [];
  const warningItems = Array.isArray(warnings) ? warnings.map((w) => String(w || "").trim()).filter(Boolean) : [];

  const detailsHtml = detailRows.length
    ? `<dl class="puma-confirm-details">${detailRows.map((d) => `<dt>${esc(String(d.label))}</dt><dd class="${d.mono ? "puma-mono" : ""}">${esc(String(d.value))}</dd>`).join("")}</dl>`
    : "";
  const filesHtml = fileItems.length
    ? `<div class="puma-confirm-files"><div class="puma-confirm-files-title">Included files (${fileItems.length})</div><ul class="puma-confirm-file-list">${fileItems.map((f) => `<li class="puma-confirm-file-chip">${esc(f)}</li>`).join("")}</ul></div>`
    : "";
  const warningsHtml = warningItems.length
    ? `<div class="puma-banner ${destructive ? "is-bad" : "is-warn"} puma-confirm-warning" role="alert"><ul>${warningItems.map((w) => `<li>${esc(w)}</li>`).join("")}</ul></div>`
    : "";

  const confirmCls = destructive ? "puma-btn-danger-solid" : "puma-btn-primary";
  dlg.innerHTML = `
    <div class="puma-dialog-head">
      <h2 id="${uid}-title">${esc(title)}</h2>
      <button type="button" class="puma-dialog-close" data-confirm-close aria-label="Close">×</button>
    </div>
    <div class="puma-dialog-body">
      ${message ? `<p id="${uid}-msg" class="puma-confirm-message">${esc(message)}</p>` : ""}
      ${detailsHtml}
      ${filesHtml}
      ${warningsHtml}
    </div>
    <div class="puma-dialog-foot">
      <button type="button" class="puma-btn-secondary" data-confirm-cancel>${esc(cancelLabel)}</button>
      <button type="button" class="${confirmCls}" data-confirm-ok>${esc(confirmLabel)}</button>
    </div>
  `;
  document.body.appendChild(dlg);

  return new Promise((resolve) => {
    let settled = false;
    const finish = (accepted) => {
      if (settled) return;
      settled = true;
      dlg.removeEventListener("cancel", onCancel);
      dlg.removeEventListener("close", onClose);
      if (dlg.open) dlg.close();
      dlg.remove();
      if (returnFocus && returnFocus.isConnected && typeof returnFocus.focus === "function") {
        try { returnFocus.focus(); } catch { /* ignore */ }
      }
      resolve(Boolean(accepted));
    };
    const onCancel = (ev) => {
      ev.preventDefault();
      finish(false);
    };
    const onClose = () => finish(false);
    dlg.addEventListener("cancel", onCancel);
    dlg.addEventListener("close", onClose);
    dlg.addEventListener("click", (ev) => {
      if (ev.target === dlg) finish(false);
    });
    dlg.querySelector("[data-confirm-close]")?.addEventListener("click", () => finish(false));
    dlg.querySelector("[data-confirm-cancel]")?.addEventListener("click", () => finish(false));
    dlg.querySelector("[data-confirm-ok]")?.addEventListener("click", () => finish(true));
    dlg.showModal();
    const initialFocus = destructive
      ? dlg.querySelector("[data-confirm-cancel]")
      : dlg.querySelector("[data-confirm-ok]");
    initialFocus?.focus();
  });
}

if (typeof window !== "undefined") {
  window.pumaConfirmDialog = pumaConfirmDialog;
}

function confirmOverwriteCollision({ kind = "scenario", name = "", existing = null } = {}) {
  injectTransientUiStyles();
  let dlg = $("#overwrite-confirm-dialog");
  if (!dlg) {
    dlg = document.createElement("dialog");
    dlg.id = "overwrite-confirm-dialog";
    dlg.className = "ic-dialog puma-dialog";
    dlg.setAttribute("aria-labelledby", "overwrite-confirm-title");
    dlg.innerHTML = `
      <div class="ic-dialog-head">
        <h2 id="overwrite-confirm-title">Overwrite existing item?</h2>
        <button id="overwrite-confirm-close" type="button" class="ic-dialog-x" aria-label="Close">×</button>
      </div>
      <div id="overwrite-confirm-body" class="ic-dialog-body"></div>
    `;
    document.body.appendChild(dlg);
  } else {
    dlg.classList.add("puma-dialog");
  }
  const label = kind === "blueprint" ? "blueprint" : "scenario";
  const displayName = existing?.name || name || `Untitled ${label}`;
  const versionSuffix = kind === "blueprint"
    ? (existing?.version ? ` (v${esc(existing.version)})` : "")
    : (existing?.revision ? ` (r${esc(existing.revision)})` : "");
  const titleEl = $("#overwrite-confirm-title", dlg);
  const bodyEl = $("#overwrite-confirm-body", dlg);
  if (titleEl) titleEl.textContent = `Overwrite existing ${label}?`;
  if (bodyEl) {
    bodyEl.innerHTML = `
      <p>A ${label} named <strong>${esc(displayName)}</strong>${versionSuffix} already exists in Library. Are you sure you want to overwrite it?</p>
      <p class="ic-muted">Previous revisions remain in history.</p>
      <div class="ic-dialog-actions">
        <button type="button" id="overwrite-cancel-btn" class="ic-pill ic-pill-danger">Cancel</button>
        <button type="button" id="overwrite-yes-btn" class="ic-pill ic-pill-run">Yes</button>
      </div>
    `;
  }
  return new Promise((resolve) => {
    let settled = false;
    const finish = (confirmed) => {
      if (settled) return;
      settled = true;
      dlg.removeEventListener("cancel", onCancelEvent);
      dlg.removeEventListener("close", onCloseEvent);
      if (dlg.open) dlg.close();
      resolve(Boolean(confirmed));
    };
    const onCancelEvent = (ev) => {
      ev.preventDefault();
      finish(false);
    };
    const onCloseEvent = () => finish(false);
    dlg.addEventListener("cancel", onCancelEvent);
    dlg.addEventListener("close", onCloseEvent);
    const closeBtn = $("#overwrite-confirm-close", dlg);
    const cancelBtn = $("#overwrite-cancel-btn", dlg);
    const yesBtn = $("#overwrite-yes-btn", dlg);
    if (closeBtn) closeBtn.onclick = () => finish(false);
    if (cancelBtn) cancelBtn.onclick = () => finish(false);
    if (yesBtn) yesBtn.onclick = () => finish(true);
    if (!dlg.open) dlg.showModal();
    cancelBtn?.focus();
  });
}

async function saveCurrentScenario({ allowDuringDispatch = false } = {}) {
  const button = $("#save-btn");
  if (button.disabled) return;
  const scenario = state.scenario;
  const srun = state.activeRun;
  const activeRunState = isRunActiveOrDispatching();
  if (!allowDuringDispatch && activeRunState && (!srun?.scenario_id || srun.scenario_id === scenario.id)) {
    toast("Run in progress — changes held locally so the active run is not interrupted.");
    return null;
  }
  scenario.name = $("#scenario-name").value.trim() || "Untitled scenario";
  const snapshot = JSON.stringify(scenario);
  const submitted = scenarioDirtyFingerprint(scenario);
  const applySavedScenario = (saved, { overwrote = false } = {}) => {
    if (state.scenario === scenario) {
      if (JSON.stringify(scenario) === snapshot) {
        state.scenario = saved;
      } else {
        scenario.id = saved.id;
        scenario.revision = saved.revision;
      }
    }
    state.savedScenarios = [
      { id: saved.id, name: saved.name, revision: saved.revision, node_count: saved.nodes.length },
      ...state.savedScenarios.filter((entry) => entry.id !== saved.id),
    ];
    if (state.scenario === saved || state.scenario === scenario) {
      // The response acknowledges the submitted draft only. Keep later edits
      // (or another loaded plan) separate from the acknowledged revision.
      state.cleanScenarioSnapshot = state.scenario === saved ? scenarioDirtyFingerprint(saved) : submitted;
      invalidateWorkspaceCaches();
      syncDirtyIndicator();
      renderCanvas();
      scheduleValidation(0);
      playSound("interface", "save");
      const verb = overwrote ? "Overwrote" : "Saved";
      toast(isScenarioDirty() ? `${verb} r${saved.revision}. Newer changes still need saving.`
        : `${verb} "${saved.name}" (r${saved.revision}).`);
    }
    return saved;
  };
  button.disabled = true;
  try {
    const basePayload = (scenario.id && Number(scenario.revision) > 0)
      ? { ...scenario, expected_revision: Number(scenario.revision) }
      : { ...scenario };
    const saved = await api("scenarios", { ...basePayload, check_name_collision: true });
    return applySavedScenario(saved);
  } catch (err) {
    if (err && err.status === 409) {
      const conflict = err.current;
      if (conflict && conflict.conflict_type === "name_collision" && conflict.existing?.id) {
        const confirmed = await confirmOverwriteCollision({
          kind: "scenario",
          name: scenario.name,
          existing: conflict.existing,
        });
        if (!confirmed) {
          const nameInput = $("#scenario-name");
          nameInput?.focus();
          nameInput?.select?.();
          toast("Save cancelled. Rename this build to save it separately.");
          return null;
        }
        try {
          const saved = await api("scenarios", {
            ...scenario,
            id: conflict.existing.id,
            expected_revision: Number(conflict.existing.revision),
            confirm_overwrite: true,
            overwrite_existing_id: conflict.existing.id,
          });
          return applySavedScenario(saved, { overwrote: true });
        } catch (overwriteErr) {
          if (overwriteErr && overwriteErr.status === 409) {
            toast(overwriteErr.message || "Scenario conflict (409): reload the latest revision before saving.", true);
            return null;
          }
          throw overwriteErr;
        }
      }
      toast(err.message || "Scenario conflict (409): reload the latest revision before saving.", true);
      return null;
    }
    throw err;
  } finally {
    button.disabled = false;
  }
}

async function validateCurrentScenario(silent = false) {
  const snapshot = JSON.stringify(state.scenario);
  const readinessScope = captureRunStatusScope(state);
  const request = ++validationRequest;
  const current = () => request === validationRequest && JSON.stringify(state.scenario) === snapshot;
  let val;
  try {
    val = await api("scenarios/validate", { ...state.scenario, require_live_devices: false });
  } catch (error) {
    if (current()) {
      state.validationUnavailable = true;
      state.lastValidation = null;
      latestAuthoringCheck = null;
      state.nodeIssues = {};
      state.nodeFixes = {};
      renderCanvas();
    }
    if (!silent) throw error;
    return null;
  }
  if (!current()) return val;
  state.validationUnavailable = false;
  reviewValidationSnapshots.set(val, snapshot);
  state.lastValidation = val;
  rememberRunStatusCheck(state, val, readinessScope);
  latestAuthoringCheck = { snapshot, validation: val };
  state.nodeIssues = val.node_issues || {};
  state.nodeFixes = val.node_fixes || {};
  renderCanvas();
  if (!silent) {
    showValidationDialog(val, {plan: JSON.parse(snapshot), draft: !state.scenario.id || isScenarioDirty()});
  }
  return val;
}

async function openCurrentPlanCheck() {
  const snapshot = JSON.stringify(state.scenario);
  const checked = state.lastValidation;
  if (checked && ((reviewValidationSnapshots.get(checked) === snapshot && state.config?.preview) || (state.runStatusCheck?.value === checked && state.runStatusCheck.current()))) {
    showValidationDialog(checked, {plan: JSON.parse(snapshot), draft: !state.scenario.id || isScenarioDirty()});
    return;
  }
  await validateCurrentScenario(false);
}

const { openQuickGuide, showStartupRuntimeReview, restoreBoardSkin, restoreSmartSnap, openAboutModal, openHistoricalCleanup,
    showValidationDialog, openTestDevicePledge, openRegisterDeviceModal, applyFix, refreshBootstrapCatalog, openIntegrationsModal } = createWorkbenchSettings({
  $, state, api, autoArrange, closePopovers, insertSuggestedIntermediate, installCatalog,
  onStackLinksChanged: renderSuiteSwitcherLinks,
  openDefaultsModal: (...args) => openDefaultsModal(...args), openNodeConfig, openQuickDevicePicker, refreshNextCompat, renderCanvas,
  renderDeviceControl, renderInventory, scenarioDirtyFingerprint, scheduleValidation, snapshotHistory,
  toast, validateCurrentScenario, getAppearancePreference, applyAppearancePreference,
});

const { openStepInspectDialog, openDefaultsModal, loadProfileIntoModal, registerReviewedBundle,
    watchCompatibility, dispatchState, runScenario, openMismatchRecoveryModal } = createRunControls({
  $, state, api, closeExecNodePopover, detectScenarioTargetMix, isNodeCardDirty, isScenarioDirty, playSound,
  refreshRunsSummaryBadge: () => refreshRunsSummaryBadge(), renderCanvas, renderRunModeControl, renderTestStepper, saveCurrentScenario,
  scenarioDirtyFingerprint, showValidationDialog, openTestDevicePledge, openAboutModal, openNodeConfig, startRunPolling, stepObservedState, toast,
  applyLoadedScenario,
  syncAuthoringCheck: (validation, snapshot = "") => {
    latestAuthoringCheck = validation ? { snapshot, validation } : null;
  },
});
window.pumaOpenMismatchRecovery = (opts = {}) => openMismatchRecoveryModal(opts);

function applyLoadedScenario(scn, {draft = false} = {}) {
  if (state.workspaceMode !== "build") setWorkspaceMode("build");
  rememberView();
  resetPlanProjection();
  // Undo belongs to one draft. Never insert a prior scenario into this ID.
  state.undoStack = [];
  state.redoStack = [];
  state.scenario = draft ? {...scn, id: "", revision: 0} : scn;
  exitSelectGroupMode();
  state.editingGroupId = "";
  const hadInventoryState = state.selectedNodes.size > 0 || Boolean(state.nextCompat || state.bpNextCompat || state.compatibleOnly);
  state.selectedNodes.clear();
  state.selectedEdgeId = "";
  state.nodeIssues = {};
  state.nodeFixes = {};
  state.lastValidation = null;
  latestAuthoringCheck = null;
  state.nextCompat = null;
  state.bpNextCompat = null;
  state.activeRun = null;
  state.activeRunId = "";
  state.lastRunId = "";
  state.activeTest = null;
  stopRunPolling();
  syncEditActionButtons();
  closeExecNodePopover();
  markScenarioClean();
  if (draft) state.cleanScenarioSnapshot = "new-draft";
  const restored = !draft && restoreView(scn);
  if (hadInventoryState || state.selectedNodes.size) renderInventory();
  renderCanvas();
  if (!restored) fitPlan();
  else if (state.selectedNodes.size) void refreshNextCompat();
  void validateCurrentScenario(true);
}

const { refreshRunsSummaryBadge, duplicateRunScenario, openPackageCheck,
    openRunExportModal, openRunsHistoryModal: rawOpenRunsHistoryModal, openRunHistory: rawOpenRunHistory } = createRunHistory({
  $, $$, state, api, applyLoadedScenario, confirmUnsavedScenarioChanges, isScenarioDirty,
  getCurrentPlanCheck: () => state.runStatusCheck?.current() && latestAuthoringCheck && latestAuthoringCheck.validation === state.lastValidation &&
      latestAuthoringCheck.snapshot === JSON.stringify(state.scenario) ? latestAuthoringCheck.validation : null,
  openExecutionInspector: (...args) => rawOpenExecutionInspector(...args), openTrialQueues, playSound, toast, validateCurrentScenario,
});

const rawOpenExecutionInspector = createRunInspector({
  $, $$, state, api, buildConciseDiagnosticText, collectNodeEvidence, computeRunElapsedText,
  copyDiagnosticSummary, deriveExecNodeBadge, derivePractitionerReviewSummary, deviceById,
  duplicateRunScenario, execBadgeIconSvg, execToneClassForBadge, formatPractitionerTimestamp,
  getStoredReviewer, humanNodeLabelFromRun, isRunHistoricalAgainstCanvas, isScenarioDirty,
  openHistoricalCleanup, openRunExportModal, openRunsHistoryModal: () => openRunsHistoryModal(), playSound, refreshRecording: () => refreshRecording(), refreshRunsSummaryBadge,
  renderCanvas, renderConfigSnapshotHtml, renderEvidenceBarHtml, renderIntendedActivityCard,
  renderStepReviewFormHtml, renderTimingGridHtml, runDeviceAliasesText, safeArtifactDownloadUrl,
  setStoredReviewer, showEvidencePreview, submitStepReview, toast, validateCurrentScenario,
});

async function jumpToCanvasStep(payload = {}) {
  const { runId = "", scenarioId = "", stepId = "", entry = null } = payload && typeof payload === "object" ? payload : {};
  const cleanRunId = String(runId || entry?.scenario_run_id || "").trim();
  const cleanStepId = String(stepId || entry?.node_id || entry?.step_id || "").trim();
  openWorkspaceMode("build");

  let srun = null;
  if (cleanRunId) {
    try {
      srun = await api("scenario-runs/" + encodeURIComponent(cleanRunId));
    } catch {
      srun = null;
    }
  }

  const targetScenarioId = String(scenarioId || srun?.scenario_id || entry?.scenario_id || "").trim();
  const finishJump = async () => {
    if (targetScenarioId && targetScenarioId !== state.scenario?.id) {
      try {
        const scn = await api("scenarios/" + encodeURIComponent(targetScenarioId));
        if (scn && scn.id) applyLoadedScenario(scn);
      } catch (err) {
        toast(err.message || "Could not open target scenario.", true);
        return false;
      }
    }

    if (srun && (!state.scenario?.id || !srun.scenario_id || srun.scenario_id === state.scenario.id)) {
      state.activeRun = srun;
      state.activeRunId = srun.id;
      state.lastRunId = srun.id;
      const isActive = ["running", "cancelling", "awaiting_intervention"].includes(String(srun.state || "").toLowerCase()) || Boolean(srun.pending_intervention);
      if ($("#run-btn")) $("#run-btn").hidden = isActive;
      if ($("#run-mode-btn")) $("#run-mode-btn").hidden = isActive;
      if ($("#cancel-btn")) $("#cancel-btn").hidden = !isActive;
      syncJournalChrome();
      if (isActive) startRunPolling();
    }

    const nodes = Array.isArray(state.scenario?.nodes) ? state.scenario.nodes : [];
    let targetNode = null;
    if (cleanStepId) {
      const bpPrefix = cleanStepId.includes("::") ? cleanStepId.split("::")[0] : "";
      targetNode = nodes.find((n) => n.id === cleanStepId)
        || (bpPrefix ? nodes.find((n) => n.id === bpPrefix) : null)
        || nodes.find((n) => Array.isArray(n.blueprint?.steps) && n.blueprint.steps.some((st) => st.id === cleanStepId))
        || null;
    }

    if (targetNode) {
      state.selectedNodes = new Set([targetNode.id]);
      state.selectedEdgeId = "";
      renderCanvas();
      requestAnimationFrame(() => {
        revealEditedNode?.(targetNode.id);
        if (planProjectionActive?.()) {
          const card = document.querySelector(
            `#plan-projection-content [data-timeline-node-id="${CSS.escape(targetNode.id)}"], #plan-projection-content [data-projection-node="${CSS.escape(targetNode.id)}"]`,
          );
          card?.scrollIntoView?.({ block: "center", inline: "center", behavior: "smooth" });
        }
        if (srun && state.activeRun?.id === srun.id) {
          openExecNodePopover?.(targetNode.id);
        }
      });
      return true;
    }
    if (srun) {
      renderCanvas();
      return true;
    }
    if (cleanStepId) {
      toast("Opened Canvas. Target step was not found in the current scenario.");
    }
    return true;
  };

  if (targetScenarioId && targetScenarioId !== state.scenario?.id && isScenarioDirty()) {
    return new Promise((resolve) => {
      confirmUnsavedScenarioChanges(
        () => { void finishJump().then(resolve); },
        () => {
          toast("Save or discard changes before opening another scenario.");
          resolve(false);
        },
      );
    });
  }
  return finishJump();
}

async function ensureJournalWorkspace() {
  if (journalWorkspace) return journalWorkspace;
  if (!journalWorkspacePromise) {
    journalWorkspacePromise = import("/modules/journal-workspace.js").then(({ createJournalWorkspace }) => {
      journalWorkspace = createJournalWorkspace({
        $, $$, state, api, esc, appLogo, deviceColor,
        applyLoadedScenario, confirmUnsavedScenarioChanges,
        openExecutionInspector: rawOpenExecutionInspector,
        playSound, toast, onSwitchMode: setWorkspaceMode,
        onJumpToCanvasStep: (payload) => void jumpToCanvasStep(payload),
        onOpenMismatchRecovery: (payload) => void openMismatchRecoveryModal(payload),
      });
      return journalWorkspace;
    }).catch((err) => {
      journalWorkspacePromise = null;
      throw err;
    });
  }
  return journalWorkspacePromise;
}

async function ensureFarmWorkspace() {
  if (farmWorkspace) return farmWorkspace;
  if (!farmWorkspacePromise) {
    farmWorkspacePromise = import("/modules/farm-workspace.js").then(({ createFarmWorkspace }) => {
      farmWorkspace = createFarmWorkspace({
        $, state, api, esc, toast,
        getActiveRun: () => state.activeRun || null,
        onOpenCanvas: (opts) => {
          const scnId = typeof opts === "string" ? opts : (opts && typeof opts === "object" ? opts.scenarioId || opts.id || "" : "");
          return openScenarioInBuildGuarded(scnId);
        },
        onJumpToCanvasRun: (runId) => void jumpToCanvasStep({ runId }),
        onUseInCanvas: async (deviceId) => {
          setWorkspaceMode("build");
          if (!deviceById(deviceId)) {
            await refreshDevicesAndReconciliations();
          }
          if (deviceById(deviceId)) {
            state.defaultDeviceId = deviceId;
            renderDeviceControl();
            renderCanvas();
            toast("Default device updated for new steps.");
          } else {
            toast("Device registered in Device Manager. Run Find connected phones in Build to link ADB hardware.", false);
          }
        },
        onViewInJournal: (deviceId) => {
          openWorkspaceMode("journal", { tab: "timeline", deviceId });
        },
        onDevicesChanged: refreshDevicesAndReconciliations,
        onValidateScenario: () => void validateCurrentScenario(true),
        onOpenSyntheticStudio: () => openWorkspaceMode("library", { tab: "datasets", openGenerate: true }),
        onRoleAssigned: (deviceId, roleLabel) => {
          const cleanRole = String(roleLabel || "").trim();
          if (!cleanRole || !state.scenario) return;
          if (!Array.isArray(state.scenario.phone_roles)) state.scenario.phone_roles = [];
          const existing = state.scenario.phone_roles.find(
            (r) => String(r.label || "").trim().toLowerCase() === cleanRole.toLowerCase()
          );
          if (existing) {
            existing.device_id = deviceId;
          } else {
            state.scenario.phone_roles.push({
              role_id: "r-" + (globalThis.crypto?.randomUUID?.() || `${Date.now()}`),
              label: cleanRole,
              device_id: deviceId,
              platform: "android",
            });
          }
          if (typeof renderCanvas === "function") renderCanvas();
        },
      });
      return farmWorkspace;
    }).catch((err) => {
      farmWorkspacePromise = null;
      throw err;
    });
  }
  return farmWorkspacePromise;
}

async function loadScenarioByIdIfNeeded(scenarioId, revision = null) {
  const cleanId = String(scenarioId || "").trim();
  if (!cleanId) return false;
  const matchesLoaded = state.scenario?.id === cleanId
    && (!revision || Number(state.scenario.revision) === Number(revision));
  if (matchesLoaded) {
    openWorkspaceMode("build");
    return true;
  }
  try {
    const loaded = await api(`scenarios/${encodeURIComponent(cleanId)}`);
    if (!loaded?.id) {
      toast("Scenario could not be loaded.", true);
      return false;
    }
    applyLoadedScenario(loaded);
    return true;
  } catch (err) {
    toast(err.message || "Could not load scenario.", true);
    return false;
  }
}

function openScenarioInBuildGuarded(scnId = "") {
  const cleanId = String(scnId || "").trim();
  if (!cleanId) return Promise.resolve(openWorkspaceMode("build"));
  const runLoad = async () => {
    try {
      const ok = await loadScenarioByIdIfNeeded(cleanId);
      if (!ok) return null;
    } catch (err) {
      toast(err?.message || "Could not load scenario.", true);
      return null;
    }
    return openWorkspaceMode("build");
  };
  if (state.scenario?.id !== cleanId && isScenarioDirty()) {
    return new Promise((resolve) => {
      confirmUnsavedScenarioChanges(
        () => { void runLoad().then(resolve); },
        () => resolve(null),
      );
    });
  }
  return runLoad();
}

async function launchScenarioFromLibrary({ scenarioId, revision, deviceId, targetMode, datasetId } = {}) {
  const proceed = async () => {
    const ok = await loadScenarioByIdIfNeeded(scenarioId, revision);
    if (!ok) return;
    if (deviceId) {
      if (!deviceById(deviceId)) {
        await refreshDevicesAndReconciliations();
      }
      const targetDev = deviceById(deviceId);
      if (targetDev) {
        state.defaultDeviceId = deviceId;
        const roles = Array.isArray(state.scenario.phone_roles) ? state.scenario.phone_roles : [];
        if (roles.length === 1 && roles[0].device_id !== deviceId) {
          roles[0].device_id = deviceId;
          toast(`Selected ${phoneDisplayName(targetDev, state.devices)} — review and save before running.`);
        } else if (roles.length === 0) {
          const assignedIds = [...new Set((state.scenario.nodes || []).map((n) => n.device_id).filter(Boolean))];
          if (assignedIds.length <= 1 && assignedIds[0] !== deviceId) {
            for (const n of (state.scenario.nodes || [])) {
              if (!n.kind || n.kind === "action") n.device_id = deviceId;
            }
            toast(`Selected ${phoneDisplayName(targetDev, state.devices)} — review and save before running.`);
          }
        }
      } else {
        toast("Chosen device is not currently linked in Build. Review phone assignments before running.");
      }
    }
    if (datasetId) {
      state.pendingLaunchDatasetId = String(datasetId);
    }
    renderDeviceControl();
    renderCanvas();
    await validateCurrentScenario(true);
    if (targetMode === "dry_run") {
      if (state.config?.preview && state.config?.rehearsal_available) {
        await runScenario();
      } else {
        toast("Dry-run rehearsal is only available in preview mode. Review checks before running.");
      }
      return;
    }
    await runScenario();
  };
  const needsSwitch = scenarioId && (
    state.scenario?.id !== scenarioId
    || (Boolean(revision) && Number(state.scenario?.revision) !== Number(revision))
  );
  if (needsSwitch && isScenarioDirty()) {
    confirmUnsavedScenarioChanges(proceed);
    return;
  }
  await proceed();
}

async function ensureLibraryWorkspace() {
  if (libraryWorkspace) return libraryWorkspace;
  if (!libraryWorkspacePromise) {
    libraryWorkspacePromise = import("/modules/library-workspace.js").then(({ createLibraryWorkspace }) => {
      libraryWorkspace = createLibraryWorkspace({
        $, state, api, esc, toast,
        onOpenInBuild: ({ kind, id, item } = {}) => {
          if (kind === "scenario" && id) {
            void openScenarioInBuildGuarded(id);
            return;
          }
          if (kind === "blueprint" && id) {
            openWorkspaceMode("build");
            switchInventoryTab("blueprints");
            void openInspectBlueprintModal(id);
            return;
          }
          if (item?.scenario_id) {
            void openScenarioInBuildGuarded(item.scenario_id);
            return;
          }
          openWorkspaceMode("build");
        },
        onLaunchScenario: (payload) => launchScenarioFromLibrary(payload),
        onOpenInJournal: (payload) => onOpenStepInJournal(payload),
        onOpenDeviceManager: ({ deviceId } = {}) => openWorkspaceMode("farm", deviceId ? { deviceId } : {}),
        getOpenBuildScenarioId: () => String(state.scenario?.id || ""),
        onStageToVm: ({ bundleId, localPath, contentOrigin } = {}) => {
          openWorkspaceMode("farm", {
            tab: "devices",
            section: "provision",
            stageBundle: { bundleId, localPath, contentOrigin },
          });
        },
        onCreateScenario: () => {
          openWorkspaceMode("build");
          confirmUnsavedScenarioChanges(() => resetToBlankScenario());
        },
      });
      return libraryWorkspace;
    }).catch((err) => {
      libraryWorkspacePromise = null;
      throw err;
    });
  }
  return libraryWorkspacePromise;
}

homeLaunchpad = createHomeLaunchpad({
  $,
  state,
  api,
  esc,
  onOpenWorkspace: (mode, opts) => openWorkspaceMode(mode, opts),
  onOpenLibrary: (opts) => openWorkspaceMode("library", opts),
  onOpenFarmTab: (tab) => openWorkspaceMode("farm", tab ? { tab } : {}),
  onOpenCanvas: (opts) => {
    const scnId = typeof opts === "string" ? opts : (opts && typeof opts === "object" ? opts.scenarioId || opts.id || "" : "");
    return openScenarioInBuildGuarded(scnId);
  },
  onOpenJournal: (opts) => openWorkspaceMode("journal", opts),
  onOpenSettings: () => openAboutModal(),
});

const syntheticDrawer = createSyntheticDrawer({
  esc,
  fetchJson: async (url, options = {}) => {
    const method = String(options.method || (options.body ? "POST" : "GET")).toUpperCase();
    const headers = {
      ...(options.headers || {}),
      "Content-Type": "application/json",
      ...(state.config?.token ? { "X-PUMA-Token": state.config.token } : {}),
    };
    const res = await fetch(url, { ...options, method, headers });
    const text = await res.text();
    let data = {};
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      data = { error: text || `HTTP ${res.status}` };
    }
    if (!res.ok) {
      throw new Error(data?.error || `Request failed (${res.status})`);
    }
    return data;
  },
  getFarmDevices: () => {
    const farmDevs = farmWorkspace?.getDevices?.();
    if (Array.isArray(farmDevs) && farmDevs.length) return farmDevs;
    return state.devices || [];
  },
  getSupportedActions: () => {
    const map = {};
    for (const [appId, app] of Object.entries(state.apps || {})) {
      if (Array.isArray(app?.actions)) {
        map[appId] = app.actions.map((a) => a.id).filter(Boolean);
      }
    }
    return map;
  },
  onInsertActions: (specs, meta) => {
    insertEditableActionsFromContent(specs, meta);
  },
  onOpenFarm: () => {
    openWorkspaceMode("farm");
  },
  onScenarioImported: async (result) => {
    try {
      const list = await api("scenarios");
      if (Array.isArray(list)) state.savedScenarios = list;
      renderLoadChoices();
    } catch { /* ignore refresh failure */ }
    if (result?.scenario) {
      const openImported = () => {
        applyLoadedScenario(result.scenario);
        toast?.(`Opened generated scenario "${result?.scenario?.name || "Generated Scenario"}" in Canvas.`);
      };
      if (!isScenarioDirty()) openImported();
      else confirmUnsavedScenarioChanges(openImported);
    }
  },
});

function openExecutionInspector(run, history, focusNodeId, opts) {
  const runId = typeof run === "string" ? run : (run?.id || "");
  if (runId) {
    openWorkspaceMode("journal", { tab: "runs", runId, nodeId: focusNodeId || "" });
    return;
  }
  return rawOpenExecutionInspector(run, history, focusNodeId, opts);
}

async function openRunsHistoryModal() {
  openWorkspaceMode("journal", { tab: "runs" });
}

async function openRunHistory() {
  const targetId = state.activeRun?.id || state.lastRunId || state.activeRunId || state.lastValidation?.latest_execution?.id || "";
  openWorkspaceMode("journal", { tab: "runs", runId: targetId });
}

function countRunFinishedNodes(run) {
  return Object.values(run?.nodes || {}).filter((v) =>
    ["passed", "failed", "inconclusive", "skipped", "cancelled"].includes(v?.state)
  ).length;
}

function completedBlueprintIds(run) {
  const groups = new Map();
  for (const [rawId, entry] of Object.entries(run?.nodes || {})) {
    if (!rawId.includes("__")) continue;
    const bpId = rawId.split("__")[0];
    if (!bpId) continue;
    if (!groups.has(bpId)) groups.set(bpId, []);
    groups.get(bpId).push(entry);
  }
  const done = new Set();
  for (const [bpId, entries] of groups.entries()) {
    if (entries.length && entries.every((entry) => entry?.state === "passed")) {
      done.add(bpId);
    }
  }
  return done;
}

function startRunPolling() {
  stopRunPolling();
  const gen = runPollGen;
  const tick = async () => {
    if (gen !== runPollGen) return;
    const expectedRunId = state.activeRunId;
    if (!expectedRunId) {
      stopRunPolling();
      return;
    }
    let keepPolling = true;
    try {
      const prevFinished = countRunFinishedNodes(state.activeRun);
      const prevCurrentNodeId = state.activeRun?.current_node_id || "";
      const prevBpDone = completedBlueprintIds(state.activeRun);
      const srun = await api(`scenario-runs/${encodeURIComponent(expectedRunId)}`);
      if (gen !== runPollGen || state.activeRunId !== expectedRunId) return;
      state.activeRun = srun;
      state.lastRunId = srun.id;
      if (state.workspaceMode !== "build") canvasDirty = true;
      else renderCanvas();
      syncJournalChrome();
      if (state.workspaceMode === "build" && state.execPopoverNodeId && !$("#exec-node-popover")?.hidden) {
        const pop = $("#exec-node-popover");
        if (!pop.contains(document.activeElement)) {
          openExecNodePopover(state.execPopoverNodeId);
        }
      }
      if (state.recording?.status === "recording") void refreshRecording();
      const nextBpDone = completedBlueprintIds(srun);
      for (const bpId of nextBpDone) {
        const key = `${srun.id}:${bpId}`;
        if (!prevBpDone.has(bpId) && !announcedBlueprintComplete.has(key)) {
          announcedBlueprintComplete.add(key);
          playSound("execution", "blueprint_complete");
        }
      }
      if (!["running", "cancelling", "awaiting_intervention"].includes(srun.state) && !srun.pending_intervention) {
        keepPolling = false;
        stopRunPolling();
        invalidateWorkspaceCaches();
        $("#run-btn").hidden = false;
        $("#run-mode-btn").hidden = false;
        $("#cancel-btn").hidden = true;
        const nodesVals = Object.values(srun.nodes || {});
        const anyFailedNode = nodesVals.some((v) => v?.state === "failed" || v?.review?.practitioner_review?.verification_outcome === "contradicted");
        const hasInconc = nodesVals.some((v) =>
          v?.state === "inconclusive" || v?.review?.practitioner_review?.verification_outcome === "inconclusive"
        );
        const verStatus = srun.fitness?.verification_status || srun.verification_status;
        const summarizeProblemStep = (runObj, predicate) => {
          const entry = Object.entries(runObj.nodes || {}).find(([, nr]) => predicate(nr));
          const stepId = entry ? entry[0] : "";
          const nr = entry ? entry[1] : null;
          const stepLabel = stepId
            ? String(humanNodeLabelFromRun?.(runObj, stepId) || nr?.label || nr?.action_id || stepId).trim()
            : "";
          const rawHeadline = String(
            nr?.diagnostics?.exception_message ||
            nr?.diagnostics?.reconciliation_reason ||
            nr?.error ||
            nr?.observation ||
            nr?.message ||
            runObj.summary ||
            "",
          ).replace(/\s+/g, " ").trim();
          const headline = rawHeadline.length > 96 ? `${rawHeadline.slice(0, 93)}…` : rawHeadline;
          return { step: stepLabel, headline };
        };
        if (srun.state === "cancelled") {
          playSound("execution", "stop");
          toast(`Run cancelled: ${srun.summary || "Stopped by practitioner"}`);
        } else if (srun.state === "failed" || anyFailedNode) {
          playSound("alerts", "error");
          const info = summarizeProblemStep(srun, (v) => v?.state === "failed" || v?.review?.practitioner_review?.verification_outcome === "contradicted");
          toast(
            info.step
              ? `Run failed: ${info.step}${info.headline ? ` — ${info.headline}` : ""}`
              : `Run failed: ${info.headline || srun.summary || "Inspect run in Journal."}`,
            true,
          );
        } else if (srun.state === "completed_with_review" || hasInconc || verStatus === "needs_review") {
          playSound("execution", "review");
          const info = summarizeProblemStep(srun, (v) => v?.state === "inconclusive" || v?.review?.practitioner_review?.verification_outcome === "inconclusive");
          toast(
            info.step
              ? `Run stopped · review required: ${info.step}${info.headline ? ` — ${info.headline}` : ""}`
              : `Run stopped · review required${info.headline ? `: ${info.headline}` : ""}`,
            true,
          );
        } else if (srun.state === "completed") {
          playSound("execution", "complete");
          toast(`Scenario finished: ${srun.summary}`);
        } else {
          toast(`Run ended (${srun.state || "stopped"}): ${srun.summary || ""}`);
        }
        void validateCurrentScenario(true);
        void refreshRecording();
        void refreshRunsSummaryBadge();
        void journalWorkspace?.handleRunFinished?.(srun.id);
        syncJournalChrome();
      } else {
        if (srun.current_node_id && srun.current_node_id !== prevCurrentNodeId) {
          playSound("execution", "step_start");
        }
        if (countRunFinishedNodes(srun) > prevFinished) {
          playSound("execution", "step");
          void journalWorkspace?.handleRunStepProgress?.(srun.id);
        }
      }
      if ($("#aux-dialog").open && $("#run-log-pre")) {
        const body = $("#aux-dialog-body");
        if (body.dataset.runInspector === srun.id) {
          if (!["running", "cancelling"].includes(srun.state)) rawOpenExecutionInspector(srun, body._runHistory);
          else $("#run-log-pre").textContent = srun.log_text || "Waiting for output...";
        }
      }
    } catch { /* keep polling */ }
    if (keepPolling && gen === runPollGen && state.activeRunId === expectedRunId) {
      pollTimer = setTimeout(() => { void tick(); }, 700);
    }
  };
  pollTimer = setTimeout(() => { void tick(); }, 700);
}

function closeToolbarPopup(panel, restoreFocus = false) {
  panel.hidden = true;
  // Recording controls the activity drawer while a session is active, not the start popup.
  const trigger = $(`button[aria-controls="${CSS.escape(panel.id)}"]`);
  trigger?.setAttribute("aria-expanded", "false");
  if (restoreFocus) trigger?.focus({ preventScroll: true });
}

function closePopovers(except = "") {
  for (const panel of $$(toolbarPopupSelector)) {
    if (panel.id !== except) closeToolbarPopup(panel);
  }
  for (const id of ["quick-search-pop", "quick-device-pop", "var-picker-pop", "override-picker-pop", "card-more-pop"]) {
    if (id !== except) $(`#${id}`)?.setAttribute("hidden", "");
  }
  if (except !== "exec-node-popover") closeExecNodePopover();
  if (except !== "card-more-pop") $("#node-card-more")?.setAttribute("aria-expanded", "false");
}

function renderQuickSearchList() {
  const list = $("#quick-search-list");
  if (!list) return;
  const q = ($("#quick-search-input")?.value || "").trim().toLowerCase();
  const compatApps = state.selectedNodes.size === 1 ? state.nextCompat?.apps : null;
  const rank = { compatible: 0, prerequisite: 1, unknown: 2, incompatible: 3 };
  const items = [];
  const quickPlat = state.platformFilter || "all";
  for (const aid of state.appIds) {
    const app = state.apps[aid];
    if (quickPlat !== "all" && appPlatformOf(app) !== quickPlat) continue;
    for (const act of app.actions) {
      if (q && !act.label.toLowerCase().includes(q) && !app.name.toLowerCase().includes(q) && !act.id.includes(q)) continue;
      const compat = compatApps?.[aid]?.[act.id];
      if (state.compatibleOnly && compatApps && compat?.status !== "compatible") continue;
      items.push({ aid, appName: quickPlat === "all" ? app.name : inventoryAppName(app), act, compat });
    }
  }
  if (compatApps) {
    items.sort((a, b) => (rank[a.compat?.status] ?? 4) - (rank[b.compat?.status] ?? 4) || a.act.label.localeCompare(b.act.label));
  }
  list.innerHTML = items.slice(0, 18).map(({ aid, appName, act, compat }) => {
    const tone = compat ? (compat.tone || (compat.status === "compatible" ? "green" : compat.status === "incompatible" ? "grey" : "amber")) : "";
    const dot = tone ? `<span class="ic-compat-dot ic-dot-${tone}" aria-hidden="true"></span>` : "";
    return `<button type="button" class="ic-menu-item" data-qs-app="${esc(aid)}" data-qs-action="${esc(act.id)}" title="${esc(actionSequenceLabel(compat?.status) || act.description || "")}">` +
      `<span class="ic-with-logo">${dot}${appLogo(aid, 14)}<span>${esc(act.label)}</span></span><span class="ic-muted">${esc(appName)}</span></button>`;
  }).join("") || `<div class="ic-muted">No matching actions.</div>`;
}

function openQuickSearch(clientX, clientY) {
  closePopovers("quick-search-pop");
  const vpRect = $("#canvas-viewport").getBoundingClientRect();
  const pop = $("#quick-search-pop");
  const left = Math.max(12, Math.min(vpRect.width - 266, clientX - vpRect.left));
  const top = Math.max(54, Math.min(vpRect.height - 260, clientY - vpRect.top));
  pop.style.left = `${left}px`;
  pop.style.top = `${top}px`;
  pop.style.right = "auto";
  pop.hidden = false;
  pointerState.quickSearchAnchor = screenToCanvas(clientX, clientY);
  $("#quick-search-input").value = "";
  renderQuickSearchList();
  $("#quick-search-input").focus();
}

function openQuickDevicePicker(nodeId, anchorEl, opts = {}) {
  closePopovers("quick-device-pop");
  const node = state.scenario.nodes.find((n) => n.id === nodeId);
  if (!node) return;
  const bpRoleId = opts.bpRoleId || "";
  pointerState.quickDeviceNodeId = nodeId;
  pointerState.quickDeviceBpRoleId = bpRoleId;
  const bpRoles = node.blueprint?.pinned_snapshot?.roles || [];
  const bpRole = bpRoleId ? bpRoles.find((role) => role.id === bpRoleId) : null;
  const currentDeviceId = bpRoleId
    ? (node.blueprint?.role_bindings?.[bpRoleId] || "")
    : (node.device_id || "");
  const currentRoleId = bpRoleId
    ? (node.blueprint?.scenario_role_ids?.[bpRoleId] || "")
    : (node.device_role_id || "");
  const vpRect = $("#canvas-viewport").getBoundingClientRect();
  const r = anchorEl.getBoundingClientRect();
  const pop = $("#quick-device-pop");
  pop._returnFocusEl = anchorEl || null;
  const headerTitle = bpRole ? `Choose phone · ${bpRole.label || bpRole.id}` : "Choose phone";
  const rolesHtml = (state.scenario.phone_roles || []).map((role) => {
    const roleDev = role.device_id && deviceById(role.device_id);
    const roleDesc = roleDev ? phoneDisplayName(roleDev, state.devices) : "No assigned phone";
    const isRoleActive = currentRoleId && role.role_id === currentRoleId;
    return `<button type="button" class="ic-menu-item" role="menuitem" data-qd-pick="" data-qd-role="${esc(role.role_id)}">` +
      `<span>${esc(role.label)} · ${esc(roleDesc)}</span>` +
      (isRoleActive ? `<span class="ic-muted">active</span>` : "") +
      `</button>`;
  }).join("");
  const devicesHtml = state.devices.length
    ? state.devices.map((d) =>
        `<button type="button" class="ic-menu-item" role="menuitem" data-qd-pick="${esc(d.id)}">` +
        `<span><span class="ic-dot" style="background-color:${esc(d.color)}"></span> ${esc(phoneDisplayName(d, state.devices))}</span>` +
        `<span class="ic-muted">${d.id === currentDeviceId && !currentRoleId ? "active" : (d.state === "device" ? "online" : "offline")}</span></button>`
      ).join("")
    : `<div class="ic-muted" role="presentation">No phones registered.</div>` +
      `<button type="button" class="ic-menu-item" role="menuitem" data-qd-open-phones="1"><span>Find or register phones…</span></button>`;
  const clearHtml = (currentDeviceId || currentRoleId)
    ? `<button type="button" class="ic-menu-item" role="menuitem" data-qd-clear="1"><span>Unassign phone</span></button>`
    : "";
  pop.innerHTML = `<div class="ic-pop-head" role="presentation"><strong>${esc(headerTitle)}</strong></div>` +
    rolesHtml +
    devicesHtml +
    clearHtml;
  const topBar = $(".ic-top-controls");
  const minTop = topBar ? Math.max(58, Math.round(topBar.getBoundingClientRect().bottom - vpRect.top + 8)) : 58;
  pop.style.left = `${Math.max(12, Math.min(vpRect.width - 230, r.left - vpRect.left))}px`;
  pop.style.top = `${Math.max(minTop, Math.min(vpRect.height - 190, r.bottom - vpRect.top + 6))}px`;
  pop.style.right = "auto";
  pop.hidden = false;
  pop.querySelector("button")?.focus({ preventScroll: true });
}

function renderLoadChoices() {
  const demoExample = state.config?.rehearsal_available && state.savedScenarios.find(s => s.id === "scn-demo-native");
  $("#demo-open").hidden = !demoExample;
  $("#demo-open-label").textContent = demoExample?.revision > 1 ? "Resume example · r" + demoExample.revision : "Open example";
  const scnItems = state.savedScenarios.filter(s => !demoExample || s.id !== demoExample.id).map((s) =>
    `<button type="button" class="ic-menu-item" role="menuitem" tabindex="-1" data-load-scenario="${esc(s.id)}">` +
    `<span>${esc(s.name)}</span><span class="ic-muted">r${s.revision} · ${s.node_count} action${s.node_count === 1 ? "" : "s"}</span></button>`
  ).join("");
  const tplItems = state.savedTemplates.map((t) =>
    `<button type="button" class="ic-menu-item" role="menuitem" tabindex="-1" data-load-template="${esc(t.id)}">` +
    `<span>${esc(t.name)}</span><span class="ic-muted">template</span></button>`
  ).join("");
  $("#load-list").innerHTML = (scnItems || `<div class="ic-muted">No saved scenarios yet.</div>`) +
    (tplItems ? `<div role="group" aria-label="Convert template"><div class="ic-pop-head" aria-hidden="true"><strong>Convert template</strong></div>${tplItems}</div>` : "");
}

function openEvolutionModal() {
  $("#aux-dialog")?.classList.remove("ic-dialog-wide", "ic-dialog-wide-bp", "ic-dialog-wide-exec", "ic-dialog-wide-runs");
  $("#aux-dialog-title").textContent = "Evolution & control flow";
  $("#aux-dialog-body").innerHTML = `
    <p class="ic-muted">Evolutionary scenario generation and workspace control-flow status.</p>
    <section class="ic-form-section">
      <h3>Loops, parallel stages, and branching</h3>
      <p class="ic-capability-note">To repeat steps, use per-action <strong>Repeat</strong> or scenario <strong>Run ×N</strong>. To run phones side by side, place steps in <strong>Phone Lanes</strong> parallel stages. To branch after a step, set <strong>Edge Conditions</strong> (<code>always</code>, <code>on_success</code>, and <code>on_failure</code> cycle directly on connectors in Canvas; <code>if_contains:</code> is JSON/engine-only).</p>
    </section>
    <section class="ic-form-section">
      <h3>Evolutionary generation</h3>
      <div class="ic-field"><label>Deterministic seed</label>
        <input id="evo-seed" type="number" value="${Number(state.scenario.seed) || 42}">
      </div>
      <div class="ic-dialog-actions">
        <button type="button" id="evo-generate-btn" class="ic-pill">Generate seeded</button>
        <button type="button" id="evo-mutate-btn" class="ic-pill ic-pill-run">Mutate current</button>
      </div>
    </section>
  `;
  $("#aux-dialog").showModal();
}

// --- Global Ctrl+K Command Palette & Keyboard Shortcuts (Home, Library, Device Manager, Build; Journal keeps its own Ctrl+K) ---
const GLOBAL_SHORTCUT_GROUPS = [
  {
    title: "Global & Build Canvas",
    items: [
      { keys: "Ctrl+K", desc: "Command palette & quick jump" },
      { keys: "?", desc: "Keyboard shortcuts & commands" },
      { keys: "Escape", desc: "Close dialog, menu, or panel" },
      { keys: "Ctrl+S", desc: "Save current scenario" },
      { keys: "Ctrl+Enter", desc: "Apply step or run plan" },
      { keys: "Ctrl+Z / Ctrl+Y", desc: "Undo / Redo edit" },
      { keys: "Ctrl+D", desc: "Duplicate selected step" },
      { keys: "Ctrl+G", desc: "Group selected / Select group" },
      { keys: "Ctrl+C / Ctrl+V", desc: "Copy / Paste selected steps" },
      { keys: "/", desc: "Focus Actions catalogue search" },
    ],
  },
  {
    title: "Journal & Execution",
    items: [
      { keys: "j / k", desc: "Next / Previous Journal entry" },
      { keys: "Space", desc: "Toggle row selection" },
      { keys: "Enter", desc: "Inspect selected entry or step" },
      { keys: "Ctrl+L", desc: "Toggle Journal WHERE query drawer" },
      { keys: "\\", desc: "Toggle Entry Inspector pane" },
      { keys: "Shift+M", desc: "Toggle Quick Record bar" },
      { keys: "Delete", desc: "Delete selected step(s)" },
      { keys: "Shift+Delete", desc: "Ripple delete step(s) on lanes" },
    ],
  },
];

const globalPalette = {
  open: false,
  query: "",
  mode: "all",
  activeIdx: 0,
  el: null,
  returnFocus: null,
};

function closeGlobalPalette() {
  globalPalette.open = false;
  globalPalette.query = "";
  globalPalette.mode = "all";
  globalPalette.activeIdx = 0;
  if (globalPalette.el) {
    const dlg = globalPalette.el;
    globalPalette.el = null;
    if (dlg.open) {
      try { dlg.close(); } catch { /* ignore */ }
    }
    dlg.remove();
  }
  const ret = globalPalette.returnFocus;
  globalPalette.returnFocus = null;
  if (ret && ret.isConnected && typeof ret.focus === "function") {
    try { ret.focus(); } catch { /* ignore */ }
  }
}

function collectGlobalPaletteDevices() {
  const byId = new Map();
  const farmDevs = farmWorkspace?.getDevices?.();
  for (const d of (Array.isArray(farmDevs) ? farmDevs : [])) {
    if (d?.id) byId.set(d.id, d);
  }
  for (const d of (Array.isArray(state.devices) ? state.devices : [])) {
    if (d?.id && !byId.has(d.id)) byId.set(d.id, d);
  }
  return [...byId.values()].filter((d) => !d.archived);
}

function buildGlobalPaletteItems(rawQuery) {
  const q = String(rawQuery || "").trim().toLowerCase();
  const workspaces = [
    {
      section: "Workspaces",
      label: "Home",
      sub: "Launchpad and optional setup",
      hint: "Workspace",
      search: "home launchpad start overview",
      run: () => openWorkspaceMode("home"),
    },
    {
      section: "Workspaces",
      label: "Library",
      sub: "Scenarios, blueprints, and test datasets",
      hint: "Library",
      search: "library scenarios blueprints datasets packs generate import",
      run: () => openWorkspaceMode("library"),
    },
    {
      section: "Workspaces",
      label: "Device Manager",
      sub: "Connected phones, status, setup, and virtual phones",
      hint: "Device Manager",
      search: "device manager farm devices prep inventory physical quarantine maintenance",
      run: () => openWorkspaceMode("farm", { tab: "devices" }),
    },
    {
      section: "Workspaces",
      label: "Device Manager — Live operations",
      sub: "Active screens, Appium connections, and hosts",
      hint: "Device Manager",
      search: "device manager farm live ops screen appium hosts",
      run: () => openWorkspaceMode("farm", { tab: "live-ops" }),
    },
    {
      section: "Workspaces",
      label: "Device Manager — Virtual phones",
      sub: "Emulators, SDK tooling, and VM checkpoints",
      hint: "Device Manager",
      search: "device manager farm virtual phones avd emulator sdk",
      run: () => openWorkspaceMode("farm", { tab: "virtual" }),
    },
    {
      section: "Workspaces",
      label: "Build (Canvas)",
      sub: "Visual scenario builder and executor",
      hint: "Build",
      search: "canvas build scenario editor flow",
      run: () => openWorkspaceMode("build"),
    },
    {
      section: "Workspaces",
      label: "Journal",
      sub: "Run history, inspection, outcomes, and exports",
      hint: "Journal",
      search: "journal runs timeline history export ledger",
      run: () => openWorkspaceMode("journal", { tab: "timeline" }),
    },
  ];

  if (state.activeRun && (["running", "cancelling", "awaiting_intervention", "paused"].includes(String(state.activeRun.state || "").toLowerCase()) || Boolean(state.activeRun.pending_intervention))) {
    workspaces.unshift({
      section: "Active run",
      label: state.activeRun.scenario_name || state.scenario?.name || "Active scenario run",
      sub: `Jump to live run (${state.activeRun.state})`,
      hint: "Live",
      search: `active live run ${state.activeRun.id || ""} ${state.activeRun.scenario_name || ""}`,
      run: () => void jumpToCanvasStep({ runId: state.activeRun.id, scenarioId: state.activeRun.scenario_id }),
    });
  }

  const devices = collectGlobalPaletteDevices().map((d) => {
    const label = String(d.friendly_name || d.alias || d.model || d.id);
    const kind = String(d.device_environment || d.environment_kind || (String(d.serial || "").startsWith("emulator-") ? "virtual" : "")).trim();
    const meta = [d.model, d.serial].filter(Boolean).join(" · ");
    return {
      section: "Devices",
      label,
      sub: meta,
      hint: kind ? kind.charAt(0).toUpperCase() + kind.slice(1) : "Device",
      search: `${label} ${meta} ${kind} ${d.id}`.toLowerCase(),
      run: () => openWorkspaceMode("farm", { deviceId: d.id }),
    };
  });

  const scenarios = (Array.isArray(state.savedScenarios) ? state.savedScenarios : []).map((s) => ({
    section: "Scenarios",
    label: String(s.name || s.id || "Untitled scenario"),
    sub: `r${s.revision || 1} · ${s.node_count || 0} action${s.node_count === 1 ? "" : "s"}`,
    hint: "Canvas",
    search: `${s.name || ""} ${s.id || ""} scenario`.toLowerCase(),
    run: async () => {
      openWorkspaceMode("build");
      const doOpen = async () => {
        try {
          const loaded = await api("scenarios/" + encodeURIComponent(s.id));
          if (loaded?.id) applyLoadedScenario(loaded);
        } catch (err) {
          toast(err.message || "Could not load scenario.", true);
        }
      };
      if (state.scenario?.id !== s.id) {
        if (isScenarioDirty()) confirmUnsavedScenarioChanges(() => void doOpen());
        else await doOpen();
      }
    },
  }));

  const blueprints = (Array.isArray(state.blueprints) ? state.blueprints : []).map((bp) => ({
    section: "Blueprints",
    label: String(bp.name || bp.id || "Blueprint"),
    sub: `${Array.isArray(bp.steps) ? bp.steps.length : 0} step${bp.steps?.length === 1 ? "" : "s"}`,
    hint: "Blueprint",
    search: `${bp.name || ""} ${bp.id || ""} ${bp.description || ""} blueprint`.toLowerCase(),
    run: () => {
      openWorkspaceMode("build");
      switchInventoryTab("blueprints");
      void openInspectBlueprintModal(bp.id);
    },
  }));

  const actions = [
    {
      section: "Actions",
      label: "Generate test data",
      sub: "Open Library Datasets & Packs generator",
      hint: "Library",
      search: "generate test data synthetic dataset import fixtures packs",
      run: () => openWorkspaceMode("library", { tab: "datasets", openGenerate: true }),
    },
    {
      section: "Actions",
      label: "New blank scenario",
      sub: "Start a fresh flow in Canvas",
      hint: "Canvas",
      search: "new blank scenario reset canvas",
      run: () => {
        openWorkspaceMode("build");
        if (!isScenarioDirty()) resetToBlankScenario();
        else confirmUnsavedScenarioChanges(() => resetToBlankScenario());
      },
    },
  ];
  if (state.workspaceMode === "build") {
    actions.push({
      section: "Actions",
      label: "Save current scenario",
      sub: state.scenario?.name || "Untitled scenario",
      hint: "Ctrl+S",
      search: "save scenario",
      run: () => void saveCurrentScenario().catch((err) => toast(err.message, true)),
    });
    const runBtn = $("#run-btn");
    if (runBtn && !runBtn.hidden && !runBtn.disabled) {
      actions.push({
        section: "Actions",
        label: "Run current plan",
        sub: state.scenario?.name || "Untitled scenario",
        hint: "Ctrl+Enter",
        search: "run execute start plan scenario",
        run: () => runBtn.click(),
      });
    }
    const expBtn = $("#plan-export-btn");
    if (expBtn && !expBtn.hidden && !expBtn.disabled) {
      actions.push({
        section: "Actions",
        label: "Export current plan",
        sub: "Draft JSON, portable plan, or Python source",
        hint: "Export",
        search: "export plan json portable python download",
        run: () => expBtn.click(),
      });
    }
  }
  actions.push({
    section: "Actions",
    label: "Settings & about",
    sub: "Appearance, sound, suite links, and diagnostics",
    hint: "Settings",
    search: "settings about theme appearance version",
    run: () => openAboutModal(),
  });
  actions.push({
    section: "Actions",
    label: "Help guide",
    sub: "Quick start walkthrough and workspace overview",
    hint: "Help",
    search: "help guide quick start docs tutorial walkthrough",
    run: () => openQuickGuide(),
  });
  const nextTheme = state.effectiveTheme === "dark" ? "light" : "dark";
  actions.push({
    section: "Appearance",
    label: `Switch to ${nextTheme === "dark" ? "Dark Lab" : "Light"} theme`,
    sub: `Current theme: ${state.effectiveTheme === "dark" ? "Dark Lab" : "Light"} (Sanzo Wada 179)`,
    hint: "Theme",
    search: "theme appearance toggle dark light lab wada colour color",
    run: () => {
      applyAppearancePreference(nextTheme, { persist: true, syncJournal: true });
      toast(`Switched to ${nextTheme === "dark" ? "Dark Lab" : "Light"} theme.`);
    },
  });

  if (q) {
    const rawTrim = String(rawQuery || "").trim();
    const journalSearch = {
      section: "Journal",
      label: `Search Journal for "${rawTrim}"`,
      sub: "Open Journal timeline filtered to this query",
      hint: "Journal",
      search: rawTrim.toLowerCase(),
      run: async () => {
        setWorkspaceMode("journal");
        await ensureWorkspaceCss("journal");
        const jw = await ensureJournalWorkspace();
        await jw?.open?.({ tab: "timeline" });
        requestAnimationFrame(() => {
          const inp = $("#ov-flt-search");
          if (inp) {
            inp.value = rawTrim;
            inp.dispatchEvent(new Event("input", { bubbles: true }));
            inp.focus();
          }
        });
      },
    };
    const matched = [...workspaces, ...devices, ...scenarios, ...blueprints, ...actions].filter((item) => (
      item.label.toLowerCase().includes(q)
      || String(item.sub || "").toLowerCase().includes(q)
      || String(item.search || "").includes(q)
    )).slice(0, 28);
    return [...matched, journalSearch];
  }

  return [
    ...workspaces,
    ...devices.slice(0, 5),
    ...scenarios.slice(0, 5),
    ...blueprints.slice(0, 4),
    ...actions,
  ];
}

function renderGlobalShortcutsHtml(rawQuery = "", solo = false) {
  const q = String(rawQuery || "").trim().toLowerCase();
  const groups = GLOBAL_SHORTCUT_GROUPS.map((g) => ({
    title: g.title,
    items: q
      ? g.items.filter((it) => `${it.keys} ${it.desc} ${g.title}`.toLowerCase().includes(q))
      : g.items,
  })).filter((g) => g.items.length > 0);
  if (!groups.length) return "";
  return `<section class="puma-cmd-shortcuts${solo ? " is-solo" : ""}" aria-label="Keyboard shortcuts reference">
    ${solo ? "" : `<div class="puma-cmd-sec">Keyboard shortcuts</div>`}
    <div class="puma-cmd-shortcuts-grid">
      ${groups.map((g) => `<div class="puma-cmd-sc-group">
        <h3>${esc(g.title)}</h3>
        <ul class="puma-cmd-sc-list">
          ${g.items.map((it) => `<li class="puma-cmd-sc-row">
            <span class="puma-cmd-sc-desc">${esc(it.desc)}</span>
            <kbd class="puma-cmd-kbd">${esc(it.keys)}</kbd>
          </li>`).join("")}
        </ul>
      </div>`).join("")}
    </div>
  </section>`;
}

function renderGlobalPaletteList() {
  const list = globalPalette.el?.querySelector("#puma-cmd-list");
  const scHost = globalPalette.el?.querySelector("#puma-cmd-shortcuts-host");
  if (!list) return;
  const q = String(globalPalette.query || "").trim();
  const showShortcutsOnly = globalPalette.mode === "shortcuts";
  for (const tabBtn of globalPalette.el.querySelectorAll("[data-puma-cmd-mode]")) {
    const isSel = tabBtn.dataset.pumaCmdMode === globalPalette.mode;
    tabBtn.setAttribute("aria-selected", String(isSel));
    tabBtn.tabIndex = isSel ? 0 : -1;
  }
  if (showShortcutsOnly) {
    list.hidden = true;
    list.innerHTML = "";
    if (scHost) {
      const html = renderGlobalShortcutsHtml(q, true);
      scHost.hidden = false;
      scHost.innerHTML = html || `<div class="puma-cmd-empty">No matching keyboard shortcuts.</div>`;
    }
    return;
  }
  list.hidden = false;
  const items = buildGlobalPaletteItems(globalPalette.query);
  if (!items.length) {
    list.innerHTML = `<div class="puma-cmd-empty">No matching workspaces, devices, scenarios, or blueprints.</div>`;
  } else {
    if (globalPalette.activeIdx >= items.length) globalPalette.activeIdx = 0;
    let lastSec = "";
    list.innerHTML = items.map((item, idx) => {
      const secHead = item.section !== lastSec ? `<div class="puma-cmd-sec">${esc(item.section)}</div>` : "";
      lastSec = item.section;
      return `${secHead}<button type="button" class="puma-cmd-item${idx === globalPalette.activeIdx ? " is-active" : ""}" data-puma-cmd-idx="${idx}">
        <span class="puma-cmd-item-copy">
          <span class="puma-cmd-item-label">${esc(item.label)}</span>
          ${item.sub ? `<span class="puma-cmd-item-sub">${esc(item.sub)}</span>` : ""}
        </span>
        ${item.hint ? `<span class="puma-cmd-kbd">${esc(item.hint)}</span>` : ""}
      </button>`;
    }).join("");
    const activeEl = list.querySelector(".puma-cmd-item.is-active");
    activeEl?.scrollIntoView?.({ block: "nearest" });
  }
  if (scHost) {
    scHost.hidden = true;
    scHost.innerHTML = "";
  }
}

function openGlobalPalette({ mode = "all" } = {}) {
  injectTransientUiStyles();
  if (globalPalette.open) {
    if (mode && globalPalette.mode !== mode) {
      globalPalette.mode = mode;
      renderGlobalPaletteList();
    }
    globalPalette.el?.querySelector("#puma-cmd-input")?.focus();
    return;
  }
  globalPalette.returnFocus = document.activeElement;
  globalPalette.open = true;
  globalPalette.query = "";
  globalPalette.mode = mode === "shortcuts" ? "shortcuts" : "all";
  globalPalette.activeIdx = 0;
  const dlg = document.createElement("dialog");
  dlg.id = "puma-cmd-backdrop";
  dlg.className = "puma-dialog puma-cmd-palette";
  dlg.setAttribute("aria-modal", "true");
  dlg.setAttribute("aria-label", "Command palette and keyboard shortcuts");
  dlg.innerHTML = `
    <div class="puma-cmd-dialog">
      <div class="puma-cmd-input-row">
        <span class="puma-cmd-search-icon" aria-hidden="true">⌕</span>
        <input id="puma-cmd-input" class="puma-cmd-input" type="search" aria-label="Jump to workspace, device, scenario, blueprint, shortcut, or search Journal" placeholder="Jump to workspace, device, scenario, command, or shortcut…">
        <button type="button" class="puma-dialog-close" data-puma-cmd-close aria-label="Close">×</button>
      </div>
      <div class="puma-cmd-mode-tabs">
        <div class="puma-cmd-tablist" role="tablist" aria-label="Palette view">
          <button type="button" role="tab" class="puma-cmd-tab" data-puma-cmd-mode="all" aria-selected="${globalPalette.mode === "all"}">Commands</button>
          <button type="button" role="tab" class="puma-cmd-tab" data-puma-cmd-mode="shortcuts" aria-selected="${globalPalette.mode === "shortcuts"}">Keyboard shortcuts</button>
        </div>
        <span class="puma-cmd-kbd" aria-hidden="true">Esc to close</span>
      </div>
      <div class="puma-cmd-body">
        <div id="puma-cmd-list" class="puma-cmd-list"></div>
        <div id="puma-cmd-shortcuts-host"></div>
      </div>
      <div class="puma-cmd-foot">
        <span>Use ↑/↓ to select, Enter to open, Tab to switch controls</span>
        <span class="puma-cmd-kbd" aria-hidden="true">Ctrl+K</span>
      </div>
    </div>`;
  dlg.addEventListener("cancel", (ev) => {
    ev.preventDefault();
    closeGlobalPalette();
  });
  dlg.addEventListener("click", (ev) => {
    if (ev.target === dlg || ev.target.closest("[data-puma-cmd-close]")) {
      closeGlobalPalette();
      return;
    }
    const modeBtn = ev.target.closest("[data-puma-cmd-mode]");
    if (modeBtn) {
      globalPalette.mode = modeBtn.dataset.pumaCmdMode === "shortcuts" ? "shortcuts" : "all";
      globalPalette.activeIdx = 0;
      renderGlobalPaletteList();
      dlg.querySelector("#puma-cmd-input")?.focus();
      return;
    }
    const btn = ev.target.closest("[data-puma-cmd-idx]");
    if (btn) {
      const items = buildGlobalPaletteItems(globalPalette.query);
      const chosen = items[Number(btn.dataset.pumaCmdIdx)];
      closeGlobalPalette();
      void chosen?.run?.();
    }
  });
  dlg.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") {
      ev.preventDefault();
      ev.stopPropagation();
      closeGlobalPalette();
      return;
    }
    if (ev.key === "Tab") {
      const focusables = Array.from(
        dlg.querySelectorAll('button:not([disabled]):not([hidden]), input:not([disabled]):not([hidden]), [tabindex="0"]:not([hidden])')
      ).filter((el) => el.getClientRects().length > 0);
      if (focusables.length) {
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (ev.shiftKey && document.activeElement === first) {
          ev.preventDefault();
          last.focus();
        } else if (!ev.shiftKey && document.activeElement === last) {
          ev.preventDefault();
          first.focus();
        }
      }
      return;
    }
    if (globalPalette.mode === "shortcuts") return;
    if (ev.target?.id !== "puma-cmd-input") return;
    const items = buildGlobalPaletteItems(globalPalette.query);
    if (ev.key === "ArrowDown") {
      ev.preventDefault();
      globalPalette.activeIdx = items.length ? (globalPalette.activeIdx + 1) % items.length : 0;
      renderGlobalPaletteList();
    } else if (ev.key === "ArrowUp") {
      ev.preventDefault();
      globalPalette.activeIdx = items.length ? (globalPalette.activeIdx - 1 + items.length) % items.length : 0;
      renderGlobalPaletteList();
    } else if (ev.key === "Home" && items.length) {
      ev.preventDefault();
      globalPalette.activeIdx = 0;
      renderGlobalPaletteList();
    } else if (ev.key === "End" && items.length) {
      ev.preventDefault();
      globalPalette.activeIdx = items.length - 1;
      renderGlobalPaletteList();
    } else if (ev.key === "Enter" && items[globalPalette.activeIdx]) {
      ev.preventDefault();
      const chosen = items[globalPalette.activeIdx];
      closeGlobalPalette();
      void chosen.run?.();
    }
  });
  const input = dlg.querySelector("#puma-cmd-input");
  input?.addEventListener("input", (ev) => {
    globalPalette.query = ev.target.value || "";
    globalPalette.activeIdx = 0;
    renderGlobalPaletteList();
  });
  document.body.append(dlg);
  globalPalette.el = dlg;
  renderGlobalPaletteList();
  dlg.showModal();
  requestAnimationFrame(() => input?.focus());
}

function toggleGlobalPalette() {
  if (globalPalette.open) closeGlobalPalette();
  else openGlobalPalette();
}

// --- Event Wiring ---
function setupEvents() {
  bindInventoryInteractions({
    $, $$, state, api, closePopovers, expandAllBlueprints, guardMatchingRunOverlayEdit,
    isMatchingRunOverlayActive, matchesOrigin, openBookModal, openExecNodePopover, openImportBlueprintModal,
    openInspectBlueprintModal, openIntegrationsModal, openNodeConfig, openSaveBlueprintModal, pointerState,
    readInventoryPref, refreshBlueprintLibrary, refreshNextCompat, renderBlueprintInventory, renderInventory,
    renderQuickSearchList, resolveAppSelection, saveInventoryPref, screenToCanvas, setInventoryOpen, lanePlacementView, placePhoneLaneItem,
    findSmartSnapAnchor, resolveSmartSnapPlacement, revealEditedNode,
    onOpenSyntheticStudio: () => openWorkspaceMode("library", { tab: "datasets", openGenerate: true }),
    spawnActionNode, spawnBlueprintNode, switchInventoryTab, toast,
  });

  bindBoardInteractions({
    $, $$, pointerState, state, api, applyCamera, applyFix, closeNodeCard, closePopovers,
    enterSelectGroupMode: () => enterSelectGroupMode(), exitSelectGroupMode: () => exitSelectGroupMode(),
    guardMatchingRunOverlayEdit, isMatchingRunOverlayActive, isNodeCardDirty, openBlueprintDiffModal,
    openExecNodePopover, openNodeConfig, openQuickDevicePicker, openQuickSearch, playSound,
    positionExecNodePopover, positionRunOverlayPill, refreshNextCompat, renderCanvas, renderInventory,
    renderQuickSearchList, renderRunModeControl, requestCloseNodeCard, scenarioDirtyFingerprint,
    screenToCanvas, settlePointerDrop, lanePlacementView, placePhoneLaneItem, resolveSmartSnapPlacement, showPortableImport: (...args) => showPortableImport(...args), snapshotHistory, spawnActionNode, spawnBlueprintNode, toast,
    toggleBlueprintExpanded, validateCurrentScenario, zoomAround,
    dismissLongRunPrompt, reopenLongRunPrompt,
    getTrackControl, toggleTrackControl, retimeTimelineNode, adjustNodeWaitMs, rippleDeleteNodes, toggleTimelineRippleMode,
    onOpenDeviceManager: ({ deviceId } = {}) => openWorkspaceMode("farm", deviceId ? { deviceId } : {}),
  });

  // Delegated context menu on executed steps across Canvas, Step stack, and Phone lanes
  $("#canvas-viewport")?.addEventListener("contextmenu", (e) => {
    if (!isMatchingRunOverlayActive() || !state.activeRun?.nodes || typeof openExecStepContextMenu !== "function") return;
    const card = e.target.closest?.(
      "[data-inspect-exec-node], .ic-node[data-node-id], .ic-projection-card[data-proj-step-id], .ic-projection-card[data-projection-node]",
    );
    if (!card) return;
    const nodesMap = state.activeRun.nodes;
    let execNodeId = "";
    const directExec = card.dataset?.inspectExecNode || "";
    if (directExec && Object.prototype.hasOwnProperty.call(nodesMap, directExec)) {
      execNodeId = directExec;
    } else {
      const candidateId = card.dataset?.nodeId || card.dataset?.projStepId || card.dataset?.projectionNode || "";
      if (candidateId) {
        if (Object.prototype.hasOwnProperty.call(nodesMap, candidateId)) {
          execNodeId = candidateId;
        } else {
          const prefix = `${candidateId}__`;
          const childKeys = Object.keys(nodesMap).filter((k) => k.startsWith(prefix));
          if (childKeys.length) {
            execNodeId =
              childKeys.find((k) => nodesMap[k]?.state === "failed") ||
              childKeys.find((k) => nodesMap[k]?.state === "inconclusive") ||
              childKeys[0];
          }
        }
      }
    }
    if (!execNodeId) return;
    e.preventDefault();
    openExecStepContextMenu({ event: e, execNodeId, anchorEl: card });
  });

  window.addEventListener("beforeunload", (e) => {
    if (draftBootComplete && isScenarioDirty()) {
      saveUnsavedDraftNow();
    }
    const hasUnsavedDev = Boolean($("#device-config-modal")?.open) && devModal.mode === "device" && devModal.dirty;
    if (isScenarioDirty() || isNodeCardDirty() || hasUnsavedDev) {
      e.preventDefault();
      e.returnValue = "";
    }
  });

  // Keyboard shortcuts
  window.addEventListener("keydown", (e) => {
    const interventionRoot = $("#intervention-panel-root");
    if (interventionRoot && !interventionRoot.hidden && interventionRoot.querySelector(".ic-int-panel")) {
      return;
    }
    if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "k") {
      if (state.workspaceMode === "journal") return;
      if ($("#aux-dialog")?.open || $("#export-run-dialog")?.open || $("#picker-dialog")?.open || $("#device-config-modal")?.open) return;
      e.preventDefault();
      toggleGlobalPalette();
      return;
    }
    if (globalPalette.open) {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        closeGlobalPalette();
      }
      return;
    }
    if (e.key === "?" && !e.ctrlKey && !e.metaKey && !e.altKey) {
      const target = e.target;
      const editable = target?.isContentEditable || target?.closest?.("input,textarea,select,[contenteditable='true'],[contenteditable='']");
      if (!editable && !document.querySelector("dialog[open]")) {
        e.preventDefault();
        openGlobalPalette({ mode: "shortcuts" });
        return;
      }
    }
    const inJournal = state.workspaceMode === "journal" || state.workspaceMode === "farm" || state.workspaceMode === "home" || state.workspaceMode === "library";
    if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key === "Enter") {
      if (inJournal) return;
      if ($("#aux-dialog")?.open || $("#export-run-dialog")?.open || $("#picker-dialog")?.open || $("#device-config-modal")?.open) return;
      const card = $("#node-card");
      const form = $("#node-config-form");
      if (card && !card.hidden && form && !form.closest?.("[hidden]") && form.getClientRects?.().length > 0) {
        e.preventDefault();
        playSound("ui", "apply");
        form.requestSubmit();
        return;
      }
      const runBtn = $("#run-btn");
      if (runBtn && !runBtn.hidden && !runBtn.disabled && !runBtn.closest?.("[hidden]") && runBtn.getClientRects?.().length > 0) {
        e.preventDefault();
        runBtn.click();
        return;
      }
    }
    if (e.key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey) {
      if (inJournal) return;
      const target = e.target;
      const editable = target?.isContentEditable || target?.closest?.("input,textarea,select,[contenteditable='true'],[contenteditable='']");
      if (!editable && !$("#aux-dialog")?.open && !$("#export-run-dialog")?.open && !$("#picker-dialog")?.open && !$("#device-config-modal")?.open) {
        const invSearch = $("#inv-search");
        if (invSearch) {
          e.preventDefault();
          setInventoryOpen(true);
          invSearch.focus();
          return;
        }
      }
    }
    if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "s") {
      if (inJournal) return;
      e.preventDefault();
      if ($("#device-config-modal")?.open) {
        if (devModal.mode === "device" && devModal.dirty) void saveDeviceModalProfile(false);
        return;
      }
      if ($("#aux-dialog")?.open || $("#export-run-dialog")?.open || $("#picker-dialog")?.open) return;
      if (isRunActiveOrDispatching() && (!state.activeRun?.scenario_id || state.activeRun.scenario_id === state.scenario?.id)) {
        toast("Run in progress — changes held locally so the active run is not interrupted.");
        return;
      }
      if (!$("#node-card")?.hidden && isNodeCardDirty()) {
        const form = $("#node-config-form");
        if (form) {
          form._afterApplyCallback = () => {
            void saveCurrentScenario().catch((err) => toast(err.message, true));
          };
          form.requestSubmit();
        }
        return;
      }
      void saveCurrentScenario().catch((err) => toast(err.message, true));
      return;
    }
    if (e.key === "Escape") {
      if ($("#picker-dialog")?.open || $("#aux-dialog")?.open || $("#export-run-dialog")?.open || $("#device-config-modal")?.open) return;
      if (state.selectGroupMode) {
        e.preventDefault();
        exitSelectGroupMode();
        return;
      }
      const execPop = $("#exec-node-popover");
      if (execPop && !execPop.hidden) {
        closeExecNodePopover();
        closeExecStepContextMenu?.();
        return;
      }
      closeExecStepContextMenu?.();
      const toolbarPopup = $$(toolbarPopupSelector).find(panel => !panel.hidden);
      if (toolbarPopup) {
        e.preventDefault();
        closeToolbarPopup(toolbarPopup, true);
        return;
      }
      const popTriggerMap = {
        "var-picker-pop": () => {
          const vpop = $("#var-picker-pop");
          const ret = vpop?._returnFocusEl;
          if (ret && ret.isConnected) return ret;
          const form = $("#node-config-form");
          return form?.querySelector('[data-open-var]') || form;
        },
        "override-picker-pop": () => $("#sc-add-ovr-btn"),
        "card-more-pop": () => $("#node-card-more"),
        "quick-device-pop": () => {
          const ret = $("#quick-device-pop")?._returnFocusEl;
          pointerState.quickDeviceNodeId = "";
          pointerState.quickDeviceBpRoleId = "";
          return ret && ret.isConnected ? ret : null;
        },
        "quick-search-pop": () => null,
      };
      for (const popId of Object.keys(popTriggerMap)) {
        const p = $(`#${popId}`);
        if (p && !p.hidden) {
          p.hidden = true;
          const trig = popTriggerMap[popId]?.();
          if (trig?.hasAttribute("aria-expanded")) trig.setAttribute("aria-expanded", "false");
          trig?.focus?.();
          return;
        }
      }
      const card = $("#node-card");
      if (card && !card.hidden) {
        requestCloseNodeCard(null, { restoreFocus: true });
        return;
      }
      const recPanel = $("#rec-panel");
      if (recPanel && !recPanel.hidden) {
        hideRecordingPanel();
        return;
      }
    }
    const targetEditable = Boolean(
      e.target?.isContentEditable ||
      e.target?.closest?.(`input,textarea,select,[contenteditable='true'],[contenteditable=''],${toolbarPopupSelector}`)
    );
    if (inJournal || ($("#node-card") && !$("#node-card").hidden) || $("#aux-dialog").open || $("#export-run-dialog")?.open || $("#picker-dialog")?.open || $("#device-config-modal")?.open || targetEditable) return;
    if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "c") {
      if (state.selectedNodes.size && !(window.getSelection?.()?.toString())) {
        e.preventDefault();
        copySelected();
      }
    } else if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "v") {
      if (state.nodeClipboard?.nodes?.length) {
        e.preventDefault();
        pasteClipboard();
      }
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
      e.preventDefault();
      if (e.shiftKey) redo(); else undo();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") {
      e.preventDefault(); redo();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "d") {
      e.preventDefault(); duplicateSelected();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "g") {
      e.preventDefault();
      if (state.selectedNodes.size >= 2) groupSelected();
      else enterSelectGroupMode();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") {
      e.preventDefault();
      state.selectedNodes = new Set(state.scenario.nodes.map((n) => n.id));
      renderCanvas();
    } else if (e.key === "Delete" || e.key === "Backspace") {
      const focusedCard = e.target?.closest?.("#plan-projection-content [data-timeline-node-id], #plan-projection-content [data-projection-node]");
      const focusedNodeId = focusedCard?.dataset?.timelineNodeId || focusedCard?.dataset?.projectionNode || "";
      const rippleTargets = focusedNodeId ? [focusedNodeId] : Array.from(state.selectedNodes);
      const shouldRipple = rippleTargets.length > 0 && (
        e.shiftKey || (planProjectionActive() && lanePlacementView() && state.timelineRippleMode)
      );
      if (shouldRipple) {
        e.preventDefault();
        rippleDeleteNodes(rippleTargets);
      } else {
        deleteSelected();
      }
    } else if (e.key === "Enter" && !e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey) {
      if (!e.defaultPrevented && state.selectedNodes.size === 1 && !e.target?.closest?.("button,a,[role='button'],[role='menuitem'],.ic-node")) {
        const nid = [...state.selectedNodes][0];
        e.preventDefault();
        if (isMatchingRunOverlayActive()) {
          if (state.activeRun?.nodes?.[nid]) {
            openExecNodePopover(nid, $(`.ic-node[data-node-id="${CSS.escape(nid)}"]`));
          } else {
            void guardMatchingRunOverlayEdit("edit node configuration");
          }
        } else {
          void openNodeConfig(nid);
        }
      }
    }
  });

  bindPreparedFileChain({ $, state, api, isScenarioDirty, closePopovers });
  $("#manual-activity-chip").hidden = Boolean(state.config?.preview);

  const suiteBtn = $("#suite-switcher-btn");
  const suitePop = $("#suite-switcher-pop");
  if (suiteBtn && suitePop) {
    renderSuiteSwitcherLinks();
    const suitePopup = bindToolbarPopup({
      trigger: suiteBtn,
      panel: suitePop,
      closePopovers,
      beforeOpen: renderSuiteSwitcherLinks,
      focusTarget: () => suitePop.querySelector('[aria-current="true"], [role="menuitem"]'),
    });
    suitePop.addEventListener("click", (e) => {
      const modeBtn = e.target.closest("[data-suite-mode]");
      if (modeBtn) {
        suitePopup.dismiss(false);
        openWorkspaceMode(modeBtn.dataset.suiteMode);
        return;
      }
      const settingsBtn = e.target.closest("[data-open-settings-tab]");
      if (settingsBtn) {
        suitePopup.dismiss(false);
        openAboutModal(null, settingsBtn.dataset.openSettingsTab || "stack");
        return;
      }
      if (e.target.closest("a.ic-suite-stack-link")) {
        suitePopup.dismiss(false);
      }
    });
  }
  for (const modeBtn of $$("#workspace-mode-switch [data-workspace-mode]")) {
    modeBtn.addEventListener("click", () => {
      openWorkspaceMode(modeBtn.dataset.workspaceMode);
    });
  }
  $("#popover-open-device-manager")?.addEventListener("click", () => {
    closeToolbarPopup($("#device-popover"));
    openWorkspaceMode("farm", { tab: "devices" });
  });
  $("#shortcuts-help-btn")?.addEventListener("click", () => {
    openGlobalPalette({ mode: "shortcuts" });
  });
  // Ensure #card-more-pop items always carry menuitem/separator ARIA roles (DLG-099)
  const cardMorePop = $("#card-more-pop");
  if (cardMorePop && typeof MutationObserver === "function") {
    const syncCardMoreAria = () => {
      for (const btn of cardMorePop.querySelectorAll("button")) {
        if (!btn.hasAttribute("role")) btn.setAttribute("role", "menuitem");
      }
      for (const sep of cardMorePop.querySelectorAll(".ic-menu-sep")) {
        if (!sep.hasAttribute("role")) sep.setAttribute("role", "separator");
      }
    };
    new MutationObserver(syncCardMoreAria).observe(cardMorePop, { childList: true });
    syncCardMoreAria();
  }
  $("#build-rec-chip")?.addEventListener("click", () => {
    openWorkspaceMode("journal", { tab: "sessions" });
  });
  window.addEventListener("storage", (e) => {
    if (e.key === STACK_LINKS_KEY) renderSuiteSwitcherLinks();
    if (e.key === APPEARANCE_KEY) {
      applyAppearancePreference(e.newValue || "auto", { persist: false, syncJournal: false });
    } else if (e.key === JOURNAL_PREFS_KEY) {
      const nextTheme = readJournalLocalTheme();
      if (nextTheme && nextTheme !== lastSeenJournalLocalTheme) {
        lastSeenJournalLocalTheme = nextTheme;
        applyAppearancePreference(nextTheme, { persist: true, syncJournal: false });
      }
    }
  });
  try {
    window.matchMedia?.("(prefers-color-scheme: dark)")?.addEventListener?.("change", () => {
      if (currentAppearancePref === "auto") {
        applyAppearancePreference("auto", { persist: false, syncJournal: false });
      }
    });
  } catch { /* ignore */ }
  const journalThemeMount = $("#journal-workspace");
  if (journalThemeMount && typeof MutationObserver === "function") {
    new MutationObserver(() => {
      const jTheme = readJournalLocalTheme();
      if (jTheme && jTheme !== lastSeenJournalLocalTheme) {
        lastSeenJournalLocalTheme = jTheme;
        if (jTheme !== currentAppearancePref) {
          applyAppearancePreference(jTheme, { persist: true, syncJournal: false });
          return;
        }
      }
      const eff = state.effectiveTheme || resolveEffectiveTheme();
      if (journalThemeMount.dataset.journalTheme !== eff && !jTheme) {
        syncJournalThemeAttributes(eff);
      }
    }).observe(journalThemeMount, { attributes: true, attributeFilter: ["data-journal-theme"] });
  }

  const toolbarActions = bindToolbarInteractions({
    $, $$, state, api, applyLoadedScenario, autoArrange, closeExecNodePopover, closeNodeCard, closePopovers,
    confirmUnsavedScenarioChanges, createGroupForNodes, dismissExecutionOverlay, duplicateSelected, fitPlan, groupSelected,
    guardMatchingRunOverlayEdit, insertSuggestedIntermediate, inventoryAppName, openAboutModal, openDefaultsModal,
    openDeviceConfigModal, openEvolutionModal, openNodeConfig, openPackageCheck, openPersonasManagerModal,
    openCurrentPlanCheck, openQuickGuide, openRegisterDeviceModal, openRunHistory, openRunsHistoryModal, openStepInspectDialog, planProjectionActive,
    playSound, redo, refreshDevicesAndReconciliations, refreshRunsSummaryBadge, rememberView, renderCanvas, renderDeviceControl,
    renderInventory, renderLoadChoices, renderPlanProjection, renderRunModeControl, resetToBlankScenario, resolveReconciliationFromUi,
    runScenario, saveCurrentScenario, scheduleValidation, setInventoryOpen, setPlanProjection,
    snapshotHistory, syncDirtyIndicator, toast, undo, validateCurrentScenario, zoomAtCentre,
  });
  const { showPortableImport } = toolbarActions;
  if (typeof toolbarActions.enterSelectGroupMode === "function") enterSelectGroupMode = toolbarActions.enterSelectGroupMode;
  if (typeof toolbarActions.exitSelectGroupMode === "function") exitSelectGroupMode = toolbarActions.exitSelectGroupMode;
  bindNodeEditorInteractions({
    $, $$, state, _clonePreservedValue, api, autosizeTokenInput, canonicalFieldNumber, closeNodeCard,
    closePopovers, getBlueprintParamMeta, openBlueprintDiffModal, openCardMoreMenu, openDeviceConfigModal,
    openInheritedSettingsModal, openOverridePicker, openVariablePicker, playSound, refreshNextCompat,
    renderCanvas, requestCloseNodeCard, scenarioDirtyFingerprint, scheduleValidation, snapshotHistory,
    spawnActionNode, syncDirtyIndicator, syncNodeCardDirtyIndicator, toast, toggleBlueprintExpanded, validateCurrentScenario,
  });

  bindDialogInteractions({
    $, $$, state, api, applyFix, applyLoadedScenario, confirmUnsavedScenarioChanges, dispatchState,
    guardMatchingRunOverlayEdit, insertSuggestedIntermediate, isScenarioDirty, loadProfileIntoModal, openEvolutionModal,
    openIntegrationsModal, openStepInspectDialog, playSound, refreshBootstrapCatalog, registerReviewedBundle, renderCanvas,
    renderDeviceControl, runScenario, scheduleValidation, snapshotHistory, spawnControlNode, toast,
    validateCurrentScenario, watchCompatibility,
  });

}

function deleteSelected() {
  if (!state.selectedNodes.size && !state.selectedEdgeId) return;
  if (guardMatchingRunOverlayEdit("delete selected items")) return;
  if (state.selectedNodes.size && guardLockedNodes(state.selectedNodes)) return;
  snapshotHistory();
  closePopovers();
  closeNodeCard();
  if (state.selectedEdgeId) {
    state.scenario.edges = state.scenario.edges.filter((e) => e.id !== state.selectedEdgeId);
    state.selectedEdgeId = "";
  }
  if (state.selectedNodes.size) {
    const removedIds = new Set(state.selectedNodes);
    state.scenario.nodes = state.scenario.nodes.filter((n) => !removedIds.has(n.id));
    state.scenario.edges = state.scenario.edges.filter((e) => !removedIds.has(e.from) && !removedIds.has(e.to));
    pruneGroupsForDeletedNodes(removedIds);
    state.selectedNodes.clear();
  }
  if (state.selectedEdgeId && !state.scenario.edges.some((e) => e.id === state.selectedEdgeId)) {
    state.selectedEdgeId = "";
  }
  syncEditActionButtons();
  playSound("ui", "delete");
  renderCanvas();
  scheduleValidation(40);
  void refreshNextCompat();
}

function makeUniqueId(prefix, usedIds) {
  let candidate = "";
  do {
    candidate = `${prefix}-${Math.random().toString(36).slice(2, 8)}`;
  } while (usedIds.has(candidate));
  usedIds.add(candidate);
  return candidate;
}

function copySelected() {
  if (!state.selectedNodes.size) return 0;
  const selectedIds = new Set(state.selectedNodes);
  const nodes = (state.scenario.nodes || [])
    .filter((n) => selectedIds.has(n.id))
    .map((n) => {
      const cloned = structuredClone(n);
      delete cloned.operator_notes;
      return cloned;
    });
  if (!nodes.length) return 0;
  const copiedIds = new Set(nodes.map((n) => n.id));
  const edges = (state.scenario.edges || [])
    .filter((e) => copiedIds.has(e.from) && copiedIds.has(e.to))
    .map((e) => structuredClone(e));
  state.nodeClipboard = { nodes, edges, pasteCount: 0 };
  toast(`Copied ${nodes.length} ${nodes.length === 1 ? "step" : "steps"}.`);
  return nodes.length;
}

function pasteClipboard() {
  const clip = state.nodeClipboard;
  if (!clip?.nodes?.length) return 0;
  if (guardMatchingRunOverlayEdit("paste steps")) return 0;
  clip.pasteCount = (clip.pasteCount || 0) + 1;
  const offset = 40 * clip.pasteCount;
  snapshotHistory();
  const usedNodeIds = new Set((state.scenario.nodes || []).map((n) => n.id));
  const usedEdgeIds = new Set((state.scenario.edges || []).map((e) => e.id));
  const remap = {};
  const newSel = new Set();
  for (const orig of clip.nodes) {
    const copy = structuredClone(orig);
    const prefix = orig.kind === "blueprint" ? "bp" : "n";
    copy.id = makeUniqueId(prefix, usedNodeIds);
    copy.x = Math.round((Number(orig.x) || 0) + offset);
    copy.y = Math.round((Number(orig.y) || 0) + offset);
    remap[orig.id] = copy.id;
    newSel.add(copy.id);
    state.scenario.nodes.push(copy);
  }
  for (const edge of clip.edges || []) {
    if (remap[edge.from] && remap[edge.to]) {
      const edgeCopy = structuredClone(edge);
      edgeCopy.id = makeUniqueId("e", usedEdgeIds);
      edgeCopy.from = remap[edge.from];
      edgeCopy.to = remap[edge.to];
      state.scenario.edges.push(edgeCopy);
    }
  }
  state.selectedNodes = newSel;
  state.selectedEdgeId = "";
  syncEditActionButtons();
  renderCanvas();
  scheduleValidation(40);
  void refreshNextCompat();
  toast(`Pasted ${newSel.size} ${newSel.size === 1 ? "step" : "steps"}.`);
  return newSel.size;
}

function duplicateSelected() {
  if (!state.selectedNodes.size) return;
  if (guardMatchingRunOverlayEdit("duplicate selected items")) return;
  snapshotHistory();
  const usedNodeIds = new Set((state.scenario.nodes || []).map((n) => n.id));
  const usedEdgeIds = new Set((state.scenario.edges || []).map((e) => e.id));
  const remap = {};
  const newSel = new Set();
  for (const nid of state.selectedNodes) {
    const orig = state.scenario.nodes.find((n) => n.id === nid);
    if (!orig) continue;
    const copy = structuredClone(orig);
    delete copy.operator_notes;
    copy.id = makeUniqueId(orig.kind === "blueprint" ? "bp" : "n", usedNodeIds);
    copy.x += 36;
    copy.y += 36;
    remap[nid] = copy.id;
    newSel.add(copy.id);
    state.scenario.nodes.push(copy);
  }
  for (const e of [...state.scenario.edges]) {
    if (remap[e.from] && remap[e.to]) {
      const edgeCopy = structuredClone(e);
      edgeCopy.id = makeUniqueId("e", usedEdgeIds);
      edgeCopy.from = remap[e.from];
      edgeCopy.to = remap[e.to];
      state.scenario.edges.push(edgeCopy);
    }
  }
  state.selectedNodes = newSel;
  state.selectedEdgeId = "";
  syncEditActionButtons();
  renderCanvas();
  scheduleValidation(40);
  void refreshNextCompat();
}

function nextGroupName(groups = state.scenario.groups || []) {
  const used = new Set();
  for (const g of groups) {
    const m = /^Group (\d+)$/.exec(String(g?.name || "").trim());
    if (m) used.add(Number(m[1]));
  }
  let n = 1;
  while (used.has(n)) n += 1;
  return `Group ${n}`;
}

function focusGroupTitleInput(groupId) {
  requestAnimationFrame(() => {
    const selector = groupId
      ? `.ic-group-title-input[data-group-title-input="${CSS.escape(groupId)}"]`
      : ".ic-group-title-input";
    const input = $(selector) || $(".ic-group-title-input");
    if (input) {
      input.focus({ preventScroll: true });
      input.select?.();
    }
  });
}

function createGroupForNodes(nodeIds) {
  if (guardMatchingRunOverlayEdit("group selected items")) return null;
  const validIds = Array.from(new Set(
    (nodeIds || []).filter((id) => id && state.scenario.nodes.some((n) => n.id === id))
  ));
  if (!validIds.length) return null;
  snapshotHistory();
  if (!Array.isArray(state.scenario.groups)) state.scenario.groups = [];
  const existingIds = new Set(state.scenario.groups.map((g) => g.id));
  let gid = "";
  do {
    gid = "grp-" + Math.random().toString(36).slice(2, 6);
  } while (existingIds.has(gid));
  const newGroup = {
    id: gid,
    name: nextGroupName(state.scenario.groups),
    node_ids: validIds,
    collapsed: false,
  };
  state.scenario.groups.push(newGroup);
  state.selectedNodes = new Set(validIds);
  state.editingGroupId = newGroup.id;
  renderCanvas();
  playSound("ui", "group");
  focusGroupTitleInput(newGroup.id);
  return newGroup;
}

function groupSelected() {
  if (guardMatchingRunOverlayEdit("group selected items")) return;
  if (state.selectedNodes.size < 2) {
    toast("Select at least 2 boxes (Shift+Click) to group.", true);
    return;
  }
  createGroupForNodes(Array.from(state.selectedNodes));
}

const { renderRecorderPanel, refreshRecording, bindRecorder, hideRecordingPanel,
  manualActivitySuggestions } = createRecorderControls({ $, state, api, closePopovers, toast });
export { manualActivitySuggestions };

function bindSoundControls() {
  const sfx = window.PumaSound;
  const btn = $("#sound-btn");
  const pop = $("#sound-popover");
  if (!btn || !pop) return;

  const v2Categories = ["ui", "flow", "devices", "execution"];
  const legacyCategories = ["alerts", "interface"];
  const allBoundCategories = [...v2Categories, ...legacyCategories];

  const syncUi = (cfg) => {
    if (!cfg) return;
    const muteEl = $("#sound-master-mute");
    const volEl = $("#sound-master-volume");
    const volLbl = $("#sound-master-volume-value");
    if (muteEl) muteEl.checked = Boolean(cfg.muted);
    const masterPct = Math.round(Number(cfg.masterVolume ?? 0.5) * 100);
    if (volEl) volEl.value = String(masterPct);
    if (volLbl) volLbl.textContent = `${masterPct}%`;
    btn.classList.toggle("ic-sound-muted", Boolean(cfg.muted || masterPct === 0));
    btn.textContent = cfg.muted ? "Sound (muted)" : "Sound";
    for (const cat of allBoundCategories) {
      const enEl = $(`#sound-${cat}-enabled`);
      const cVolEl = $(`#sound-${cat}-volume`);
      if (enEl && cfg[cat]) enEl.checked = Boolean(cfg[cat].enabled);
      if (cVolEl && cfg[cat]) cVolEl.value = String(Math.round(Number(cfg[cat].volume ?? 0.5) * 100));
    }
    const activePreset = sfx?.getActivePreset?.() || "";
    for (const presetBtn of $$("[data-sound-preset]", pop)) {
      const isMatch = Boolean(activePreset) && presetBtn.dataset.soundPreset === activePreset;
      presetBtn.classList.toggle("is-active", isMatch);
      presetBtn.setAttribute("aria-pressed", String(isMatch));
    }
  };

  sfx?.subscribe(syncUi);

  bindToolbarPopup({ trigger: btn, panel: pop, closePopovers,
    focusTarget: () => $("#sound-master-mute") });

  $("#sound-master-mute")?.addEventListener("change", (e) => {
    sfx?.setMuted(e.target.checked);
  });
  $("#sound-master-volume")?.addEventListener("input", (e) => {
    sfx?.setMasterVolume(Number(e.target.value) / 100);
  });
  for (const cat of allBoundCategories) {
    $(`#sound-${cat}-enabled`)?.addEventListener("change", (e) => {
      sfx?.setCategoryEnabled(cat, e.target.checked);
    });
    $(`#sound-${cat}-volume`)?.addEventListener("input", (e) => {
      sfx?.setCategoryVolume(cat, Number(e.target.value) / 100);
    });
  }
  for (const presetBtn of $$("[data-sound-preset]", pop)) {
    presetBtn.addEventListener("click", () => {
      sfx?.applyPreset?.(presetBtn.dataset.soundPreset);
    });
  }
  for (const prevBtn of $$("[data-sound-preview]", pop)) {
    prevBtn.addEventListener("click", () => {
      sfx?.preview(prevBtn.dataset.soundPreview);
    });
  }
}

function applyCatalogPayload(catalog) {
  if (!catalog || typeof catalog !== "object") return;
  const actionApps = catalog.action_apps || {};
  const stateModels = catalog.state_models || {};
  const blueprintLib = catalog.blueprint_library || {};
  if (state.config && typeof state.config === "object") {
    state.config.action_apps = actionApps;
    state.config.state_models = stateModels;
    state.config.blueprint_library = blueprintLib;
  }
  state.apps = actionApps;
  setAppPackages(state.apps);
  state.stateModels = stateModels;
  state.appIds = Object.keys(state.apps).sort((a, b) => inventoryAppName(state.apps[a]).localeCompare(inventoryAppName(state.apps[b])));
  state.blueprintBooks = blueprintLib.books || [];
  state.blueprints = blueprintLib.blueprints || [];
  ensureInventorySelection();
  window.PumaUpstreamUpdates?.bind(api, actionApps);
  const chromeStarter = state.blueprints.find(bp => bp.id === "bp-builtin-browser-activity"
    && (bp.steps || []).length > 0 && bp.steps.every(step => step.app_id === "google_chrome"
      && state.apps.google_chrome?.actions?.some(action => action.id === step.action_id)));
  const starterButton = $("#browser-starter-btn");
  if (starterButton && chromeStarter) {
    starterButton.hidden = false;
    starterButton.onclick = () => void openInspectBlueprintModal(chromeStarter.id, { starter: true });
  }
  renderInventory();
  renderCanvas();
}

async function boot() {
  try {
    const iconRegistryPromise = loadAppIconRegistry();
    const config = await api("bootstrap?part=shell");
    installCatalog(config);
    restoreAppearance();
    restoreBoardSkin();
    restoreSmartSnap();
    showStartupRuntimeReview(config.runtime_preflight);
    state.recording = config.recording_session || null;
    state.recActiveId = state.recording?.id || "";
    state.recPanelOpen = false;
    state.savedScenarios = config.scenarios || [];
    state.blueprintBooks = config.blueprint_library?.books || [];
    state.blueprints = config.blueprint_library?.blueprints || [];
    state.savedTemplates = [];

    const templatesPromise = api("templates")
      .then((rows) => {
        state.savedTemplates = Array.isArray(rows) ? rows : [];
      })
      .catch(() => {
        state.savedTemplates = [];
        toast("Could not load saved templates.", true);
      });

    setupEvents();
    bindDeviceConfigModal();
    markScenarioClean();
    $("#load-btn").disabled = false;
    bindRecorder();
    bindSoundControls();
    renderSuiteSwitcherLinks();
    openWorkspaceMode(resolveInitialWorkspaceMode());
    const legacyRunsBadge = $("#runs-review-badge");
    if (legacyRunsBadge && typeof MutationObserver === "function") {
      new MutationObserver(() => syncJournalChrome()).observe(legacyRunsBadge, {
        attributes: true, childList: true, characterData: true, subtree: true,
      });
    }
    const legacyRecBtn = $("#rec-record-btn");
    if (legacyRecBtn && typeof MutationObserver === "function") {
      new MutationObserver(() => syncJournalChrome()).observe(legacyRecBtn, {
        attributes: true, attributeFilter: ["class", "aria-expanded"],
      });
    }
    renderDeviceControl();
    injectTransientUiStyles();
    renderInventory();
    renderCanvas();
    renderRecorderPanel();
    syncJournalChrome();
    setWorkbenchReady(true);

    // Fetch full catalogue asynchronously after unlocking #app (M-06).
    if (config.action_apps) {
      void iconRegistryPromise.then(() => applyCatalogPayload(config));
    } else {
      void Promise.all([api("catalog"), iconRegistryPromise])
        .then(([catalog]) => applyCatalogPayload(catalog))
        .catch(() => toast("Could not load the action catalogue.", true));
    }
    void iconRegistryPromise.then(() => {
      renderInventory();
      renderCanvas();
    });
    void templatesPromise;
    void refreshDevicesAndReconciliations();
    void refreshRunsSummaryBadge();
    if (config.owned_compatibility_batch) {
      void api("compatibility-runs/" + encodeURIComponent(config.owned_compatibility_batch))
        .then((batch) => watchCompatibility(batch, null)).catch((error) => toast(error.message, true));
    }
    if (Array.isArray(config.active_scenario_runs) && config.active_scenario_runs.length) {
      const ar = config.active_scenario_runs[0];
      try {
        const [scn, srun] = await Promise.all([
          ar.scenario_id ? api(`scenarios/${encodeURIComponent(ar.scenario_id)}`) : Promise.resolve(null),
          api(`scenario-runs/${encodeURIComponent(ar.id)}`),
        ]);
        if (scn && scn.id) state.scenario = scn;
        state.activeRun = srun;
        state.activeRunId = srun.id;
        state.lastRunId = srun.id;
        markScenarioClean();
        const isActive = ["running", "cancelling", "awaiting_intervention"].includes(srun.state) || Boolean(srun.pending_intervention);
        if ($("#run-btn")) $("#run-btn").hidden = isActive;
        if ($("#run-mode-btn")) $("#run-mode-btn").hidden = isActive;
        if ($("#cancel-btn")) $("#cancel-btn").hidden = !isActive;
        renderCanvas();
        syncJournalChrome();
        if (isActive) {
          startRunPolling();
          toast("Reconnected to active execution.");
        }
      } catch { /* ignore stale active run reconnection failure */ }
    }
    const recoverableDraft = loadRecoverableDraft();
    draftBootComplete = true;
    if (recoverableDraft) {
      const activeFp = scenarioDirtyFingerprint(state.scenario);
      if (scenarioDirtyFingerprint(recoverableDraft.scenario) !== activeFp) {
        showDraftRecoveryBanner(recoverableDraft);
      } else {
        clearSavedDraft();
      }
    }
    if (state.config.preview) {
      const pBadge = $("#preview-mode-badge");
      if (pBadge) pBadge.hidden = false;
      if (state.config.rehearsal_available) {
        document.body.classList.add("ic-demo");
        pBadge.textContent = "Demo · no phone";
      } else {
        toast("Preview only. No physical actions will run.");
      }
    }
  } catch (err) {
    setWorkbenchReady(false, err.message || "The catalogue did not load.");
    toast(err.message || "Failed to load PUMA.", true);
  }
}

void boot();
